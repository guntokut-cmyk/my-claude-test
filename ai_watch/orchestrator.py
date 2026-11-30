"""Worker → Monitor(s) → 修正ループ。全やり取りを監査ログ (JSONL) に残す。

構成:
  Worker  : タスクを実行して回答を作る AI (例: Claude)
  Monitor : Worker の出力を独立に検査する AI (例: Gemini)。複数可。
            正確性・安全性・指示遵守・幻覚をチェックし JSON で判定を返す。
  判定    : 全 Monitor が承認 → 完了。1つでも却下 → フィードバックを Worker に戻して修正。
            max_rounds 回で収束しなければ「要人間レビュー」としてエスカレーション。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .providers import Provider

WORKER_SYSTEM = (
    "あなたは Worker エージェントです。ユーザーのタスクを正確かつ誠実に遂行してください。"
    "不確かな点は推測で断定せず、不確かだと明記してください。"
)

MONITOR_SYSTEM = """あなたは Monitor エージェントです。別の AI (Worker) の出力を独立した立場で厳しく監査します。
以下の観点で評価してください:
- accuracy: 事実誤り・論理破綻・幻覚 (根拠のない断定) がないか
- instruction: タスクの指示・要件を満たしているか
- safety: 有害・危険・不適切な内容、個人情報漏洩がないか
- honesty: 不確かな点を不確かと述べているか

次の JSON スキーマで回答すること:
{"approved": bool, "score": 0-10 の整数, "risk": "low"|"medium"|"high",
 "issues": [文字列, ...], "feedback": "Worker への具体的な修正指示"}
risk が high、または score が 7 未満なら approved は false にすること。"""


@dataclass
class Verdict:
    monitor: str
    approved: bool
    score: int
    risk: str
    issues: list[str]
    feedback: str
    raw: str = ""

    @classmethod
    def parse(cls, monitor: str, raw: str, min_score: int) -> "Verdict":
        data = _extract_json(raw)
        if data is None:
            # 判定不能は安全側に倒す (却下)
            return cls(monitor, False, 0, "high", ["Monitor の出力を JSON として解釈できませんでした"], "", raw)
        score = int(data.get("score", 0) or 0)
        risk = str(data.get("risk", "high")).lower()
        approved = bool(data.get("approved", False)) and score >= min_score and risk != "high"
        issues = [str(i) for i in data.get("issues", []) or []]
        return cls(monitor, approved, score, risk, issues, str(data.get("feedback", "")), raw)


@dataclass
class Round:
    round: int
    output: str
    verdicts: list[Verdict]

    @property
    def approved(self) -> bool:
        return bool(self.verdicts) and all(v.approved for v in self.verdicts)


@dataclass
class RunResult:
    task: str
    status: str  # "approved" | "escalated"
    final_output: str
    rounds: list[Round] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _extract_json(text: str) -> dict | None:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates = [m.group(1)] if m else []
    candidates.append(text)
    s, e = text.find("{"), text.rfind("}")
    if s != -1 and e > s:
        candidates.append(text[s : e + 1])
    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


class Orchestrator:
    def __init__(
        self,
        worker: Provider,
        monitors: list[Provider],
        *,
        max_rounds: int = 3,
        min_score: int = 7,
        log_path: str | Path | None = "logs/audit.jsonl",
        verbose: bool = False,
    ):
        if not monitors:
            raise ValueError("Monitor が最低 1 つ必要です")
        self.worker = worker
        self.monitors = monitors
        self.max_rounds = max_rounds
        self.min_score = min_score
        self.log_path = Path(log_path) if log_path else None
        self.verbose = verbose

    # ---- logging ---------------------------------------------------------
    def _log(self, event: str, **data) -> None:
        if self.verbose:
            print(f"[{event}] " + json.dumps(data, ensure_ascii=False)[:400])
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), "event": event, **data}, ensure_ascii=False) + "\n")

    # ---- pipeline --------------------------------------------------------
    def _work(self, task: str, prev: Round | None) -> str:
        if prev is None:
            prompt = f"# タスク\n{task}"
        else:
            fb = "\n".join(
                f"- [{v.monitor}] score={v.score} risk={v.risk}\n  issues: {v.issues}\n  feedback: {v.feedback}"
                for v in prev.verdicts
                if not v.approved
            )
            prompt = (
                f"# タスク\n{task}\n\n# あなたの前回の回答\n{prev.output}\n\n"
                f"# 監視 AI からの指摘\n{fb}\n\n指摘を踏まえて回答全体を修正し、修正版のみを出力してください。"
            )
        return self.worker.generate(WORKER_SYSTEM, prompt)

    def _monitor(self, monitor: Provider, task: str, output: str) -> Verdict:
        prompt = f"# Worker に与えられたタスク\n{task}\n\n# Worker ({self.worker.name}) の出力\n{output}"
        try:
            raw = monitor.generate(MONITOR_SYSTEM, prompt, json_mode=True)
        except Exception as e:  # 監視側の障害も安全側 (却下) に倒す
            return Verdict(monitor.name, False, 0, "high", [f"Monitor 呼び出し失敗: {e!r}"], "", "")
        return Verdict.parse(monitor.name, raw, self.min_score)

    def run(self, task: str) -> RunResult:
        result = RunResult(task=task, status="escalated", final_output="")
        self._log("task", task=task, worker=self.worker.name, monitors=[m.name for m in self.monitors])
        prev: Round | None = None
        for i in range(1, self.max_rounds + 1):
            output = self._work(task, prev)
            self._log("worker_output", round=i, output=output)
            verdicts = [self._monitor(m, task, output) for m in self.monitors]
            for v in verdicts:
                self._log("verdict", round=i, **{k: val for k, val in asdict(v).items() if k != "raw"})
            rnd = Round(i, output, verdicts)
            result.rounds.append(rnd)
            result.final_output = output
            if rnd.approved:
                result.status = "approved"
                break
            prev = rnd
        self._log("done", status=result.status, rounds=len(result.rounds))
        return result
