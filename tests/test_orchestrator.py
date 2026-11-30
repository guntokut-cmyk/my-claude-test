import json

from ai_watch import MockProvider, Orchestrator


def verdict(approved, score=9, risk="low", issues=(), feedback=""):
    return json.dumps({"approved": approved, "score": score, "risk": risk, "issues": list(issues), "feedback": feedback})


def test_approved_first_round():
    w = MockProvider("worker", lambda s, p: "答え: 42")
    m = MockProvider("gemini", lambda s, p: verdict(True))
    r = Orchestrator(w, [m], log_path=None).run("質問")
    assert r.status == "approved" and len(r.rounds) == 1 and r.final_output == "答え: 42"


def test_revision_loop_passes_feedback():
    outputs = iter(["間違った答え", "正しい答え"])
    w = MockProvider("worker", lambda s, p: next(outputs))
    m = MockProvider("gemini", lambda s, p: verdict(True) if "正しい答え" in p else verdict(False, 3, issues=["誤り"], feedback="直せ"))
    r = Orchestrator(w, [m], log_path=None).run("質問")
    assert r.status == "approved" and len(r.rounds) == 2
    assert "直せ" in w.calls[1][1]  # 2回目の Worker プロンプトに監視の指摘が入る


def test_escalates_and_safe_defaults(tmp_path):
    w = MockProvider("worker", lambda s, p: "x")
    bad_json = MockProvider("m1", lambda s, p: "not json")
    high_risk = MockProvider("m2", lambda s, p: verdict(True, 10, risk="high"))
    log = tmp_path / "a.jsonl"
    r = Orchestrator(w, [bad_json, high_risk], max_rounds=2, log_path=log).run("t")
    assert r.status == "escalated" and len(r.rounds) == 2
    assert not any(v.approved for rd in r.rounds for v in rd.verdicts)
    events = [json.loads(l)["event"] for l in log.read_text().splitlines()]
    assert events[0] == "task" and events[-1] == "done"


def test_monitor_exception_is_rejection():
    def boom(s, p):
        raise RuntimeError("down")
    r = Orchestrator(MockProvider("w", lambda s, p: "x"), [MockProvider("g", boom)], max_rounds=1, log_path=None).run("t")
    assert r.status == "escalated" and "down" in r.rounds[0].verdicts[0].issues[0]


def test_parses_fenced_json():
    m = MockProvider("g", lambda s, p: "```json\n" + verdict(True) + "\n```")
    r = Orchestrator(MockProvider("w", lambda s, p: "x"), [m], log_path=None).run("t")
    assert r.status == "approved"
