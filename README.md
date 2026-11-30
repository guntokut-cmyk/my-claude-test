# ai_watch — AI が AI を監視するマルチエージェント

Claude (Worker) が作業し、Gemini (Monitor) が独立に監査する。
指摘があれば Worker が修正し、承認されるまで繰り返す。収束しなければ人間にエスカレーション。

```
 タスク ─▶ Worker (Claude) ─▶ 出力 ─▶ Monitor (Gemini) ─▶ 判定 JSON
              ▲                              │  approved / score / risk / issues / feedback
              └──── 却下: フィードバック ─────┘
   全 Monitor 承認 → approved   /   max_rounds 超過 → escalated (要人間レビュー)
   すべてのやり取りは logs/audit.jsonl に記録
```

## 安全側の設計
- Monitor の出力が JSON として読めない / API エラー → **却下** 扱い
- `risk: high` または `score < min_score` → `approved: true` でも **却下**
- Monitor は複数指定可 (全員一致で承認)。役割の入れ替えも可能

## セットアップ
```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...      # https://console.anthropic.com
export GEMINI_API_KEY=...         # https://aistudio.google.com/apikey
# 任意: export CLAUDE_MODEL=claude-sonnet-5-5  GEMINI_MODEL=gemini-2.5-flash
```

## 使い方
```bash
# Claude が作業、Gemini が監視 (デフォルト)
python -m ai_watch "日本の人口推移を3行で要約して" -v

# 逆に Gemini が作業、Claude が監視
python -m ai_watch "..." --worker gemini --monitors claude

# 相互監視: Claude が作業し、Gemini と別の Claude の 2 体で監視
python -m ai_watch "..." --monitors gemini,claude --max-rounds 4 --json
```

Python から:
```python
from ai_watch import Orchestrator, ClaudeProvider, GeminiProvider
res = Orchestrator(ClaudeProvider(), [GeminiProvider()]).run("タスク")
print(res.status, res.final_output)
```

終了コード: `0` = approved, `2` = escalated。

## テスト (API キー不要・モック使用)
```bash
pip install pytest && python -m pytest -q
```
