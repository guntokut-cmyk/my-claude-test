"""CLI:  python -m ai_watch "タスク" --worker claude --monitors gemini"""

from __future__ import annotations

import argparse
import json
import sys

from .orchestrator import Orchestrator
from .providers import build_provider


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="AI が AI を監視するマルチエージェント実行")
    p.add_argument("task", nargs="?", help="タスク (省略時は標準入力)")
    p.add_argument("--worker", default="claude", help="作業 AI: claude | gemini (default: claude)")
    p.add_argument("--monitors", default="gemini", help="監視 AI をカンマ区切りで (default: gemini)")
    p.add_argument("--max-rounds", type=int, default=3)
    p.add_argument("--min-score", type=int, default=7)
    p.add_argument("--log", default="logs/audit.jsonl", help="監査ログ JSONL ('' で無効)")
    p.add_argument("--json", action="store_true", help="結果を JSON で出力")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)

    task = a.task or sys.stdin.read().strip()
    if not task:
        p.error("タスクを指定してください")

    orch = Orchestrator(
        build_provider(a.worker),
        [build_provider(m.strip()) for m in a.monitors.split(",") if m.strip()],
        max_rounds=a.max_rounds,
        min_score=a.min_score,
        log_path=a.log or None,
        verbose=a.verbose,
    )
    res = orch.run(task)

    if a.json:
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        for r in res.rounds:
            print(f"--- Round {r.round} ---")
            for v in r.verdicts:
                mark = "OK " if v.approved else "NG "
                print(f"  {mark}[{v.monitor}] score={v.score} risk={v.risk} issues={v.issues}")
        print(f"\n=== status: {res.status} ===\n{res.final_output}")
    return 0 if res.status == "approved" else 2


if __name__ == "__main__":
    raise SystemExit(main())
