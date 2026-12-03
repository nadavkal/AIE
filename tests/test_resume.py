import json
import subprocess

import pytest

from aie import config, ticket


def make_ticket(tmp_path, monkeypatch):
    monkeypatch.setenv("AIE_HOME", str(tmp_path / "home"))
    repo = tmp_path / "repo"
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    g("init", "-q")
    g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i")
    return ticket.new("fix it", str(repo))


def test_new_writes_ticket_and_state(tmp_path, monkeypatch):
    d = make_ticket(tmp_path, monkeypatch)
    s = ticket.load(d)
    assert (d / "ticket.md").read_text() == "fix it"
    assert len(s["base_sha"]) == 40 and s["branch"] == f"aie/{s['id']}"
    assert s["budget_usd"] == 2.0 and s["attempt"] == 1 and s["status"] == "running"
    assert d.parent == tmp_path / "home" / "tickets"


def test_resume_skips_finished_steps(tmp_path, monkeypatch):
    d = make_ticket(tmp_path, monkeypatch)
    (d / "plan.json").write_text('{"goal":"g","checks":[{"cmd":"true","proves":"x","fails_on_base":false}],"unknowns":[],"files":[],"risk":null}')
    (d / "plan_review.json").write_text('{"verdict":"pass","gaps":[]}')
    assert ticket.next_step(d, ticket.load(d)) == "implement"


def test_ask_done_when_answered(tmp_path, monkeypatch):
    d = make_ticket(tmp_path, monkeypatch)
    u = {"question": "q", "decision": "ask", "evidence": "e", "to": "default"}
    (d / "plan.json").write_text(json.dumps({"unknowns": [u]}))
    assert ticket.next_step(d, ticket.load(d)) == "ask"
    (d / "answers.jsonl").write_text('{"n":1}\n')
    assert ticket.next_step(d, ticket.load(d)) == "plan_review"


def test_plan_validation():
    assert ticket.validate_plan({"kind": "feature", "checks": [], "unknowns": []})
    assert ticket.validate_plan({"kind": "bug", "checks": [{"cmd": "t", "proves": "p", "fails_on_base": False}], "unknowns": []})
    assert not ticket.validate_plan({"kind": "bug", "goal": "g", "checks": [{"cmd": "t", "proves": "p", "fails_on_base": True}], "unknowns": [{"question": "q", "decision": "ask", "evidence": "e", "to": "default"}]})
    ok = {"kind": "feature", "goal": "g", "checks": [{"cmd": "t"}], "unknowns": []}
    for bad in ({"goal": "  "}, {"checks": [{"cmd": 3}]}, {"checks": ["t"]}, {"unknowns": ["q"]},
                {"unknowns": [{"question": "q", "evidence": "e"}]}):
        assert ticket.validate_plan({**ok, **bad}), bad
    assert ticket.validate_plan({"kind": "x", "checks": [{"cmd": "t"}], "unknowns": []})
    assert ticket.validate_plan({"kind": "feature", "checks": [{"cmd": "t"}], "unknowns": [{"question": "q"}]})


def test_config_defaults_and_budgets(tmp_path):
    c = config.load(tmp_path / "none.toml")
    assert c["budget"] == {"local_usd": 2.0, "bench_usd": 1.0}


def test_config_rejects_claude_via_proxy(tmp_path):
    p = tmp_path / "aie.toml"
    p.write_text('[roles]\ncoder = { harness="claude", model="cc/claude-sonnet-5-5", via="proxy" }\n')
    with pytest.raises(config.ConfigError):
        config.load(p)


def test_config_rejects_bad_prefix(tmp_path):
    p = tmp_path / "aie.toml"
    p.write_text('[roles]\ncoder = { harness="claude", model="openai/gpt", via="proxy" }\n')
    with pytest.raises(config.ConfigError):
        config.load(p)


def test_roles_auth():
    from aie import roles
    with pytest.raises(roles.AuthPaused):
        roles._classify({"is_error": True, "result": "OAuth access token has expired"}, "")
    with pytest.raises(roles.AuthPaused):
        roles._classify(None, "Error: usage limit reached")
    with pytest.raises(roles.RoleError):
        roles._classify({"is_error": True, "result": "boom"}, "")
    roles._classify({"is_error": False, "result": "ok"}, "")
    for r in ("planner", "plan_reviewer", "coder", "code_reviewer"):
        out = roles.render(r, ticket="T", plan="P", answers="A", budget="B", goal="G",
                           checks="C", feedback="F", diff="D", evidence="E", review_gaps="R")
        assert "{ticket}" not in out and "{plan}" not in out
    assert roles.json_block('x ```json\n{"a":1}\n``` y ```json\n{"a":2}\n```') == {"a": 2}
    assert '"verdict"' in roles.render("code_reviewer")


def test_auth_only_on_failed_calls():
    from aie import roles
    roles._classify({"is_error": False, "result": "fixed the rate limit and expired token handling"}, "", 0)
    roles._classify({"is_error": False, "result": "ok"}, "warning: usage limit soon", 1)
    with pytest.raises(roles.AuthPaused) as e:
        roles._classify({"is_error": True, "result": "rate limit", "total_cost_usd": 0.2}, "", 1)
    assert e.value.result["total_cost_usd"] == 0.2  # the pipeline saves it so the spend counts
    with pytest.raises(roles.RoleError) as e:
        roles._classify({"is_error": True, "result": "boom"}, "", 1)
    assert e.value.result["result"] == "boom"


def test_base_that_could_not_run_is_no_proof():
    from aie import pipeline
    plan = {"checks": [{"cmd": "t", "fails_on_base": True}], "files": ["a.py"], "risk": None}
    ok = {"sha": "s", "cmd": "t", "exit": 0, "tail": "", "base": False}
    for code in (126, 127, None):
        ev = [ok, {**ok, "exit": code, "base": True}]
        assert pipeline._outcome(ev, plan) != "merge_ready"
        assert pipeline._needs_review(ev, ["a.py"], plan)  # a base run that couldn't run triggers review
        assert pipeline._final(ev, {"verdict": "pass"}, plan) == "needs_verification"
    ev = [ok, {**ok, "exit": 1, "base": True}]
    assert pipeline._outcome(ev, plan) == "merge_ready" and not pipeline._needs_review(ev, ["a.py"], plan)
    assert pipeline._needs_review(ev, ["a.py", "b.py"], plan) and not pipeline._needs_review(ev, [], plan)
    assert pipeline._final([{**ok, "exit": 1}, ev[1]], {"verdict": "skipped"}, plan) == "blocked"


def test_crash_after_summary_finishes(tmp_path, monkeypatch):
    from aie import pipeline
    d = make_ticket(tmp_path, monkeypatch)
    plan = {"kind": "feature", "goal": "g", "checks": [{"cmd": "t", "fails_on_base": False}], "unknowns": [],
            "files": [], "risk": None}
    (d / "plan.json").write_text(json.dumps(plan))
    (d / "plan_review.json").write_text('{"verdict":"pass","gaps":[]}')
    (d / "attempt-1").mkdir()
    (d / "attempt-1" / "patch.diff").write_text("x")
    (d / "evidence.json").write_text(json.dumps([{"sha": "s", "cmd": "t", "exit": 0, "tail": "", "base": False}]))
    (d / "code_review.json").write_text('{"verdict":"skipped"}')
    (d / "summary.md").write_text("# done")
    pipeline.run(d)
    s = ticket.load(d)
    assert (s["status"], s["outcome"]) == ("done", "merge_ready")


def test_patch_split_and_test_files():
    from aie import pipeline
    p = ("--- a/x.sql\n+++ b/x.sql\n@@ -1,2 +1,2 @@\n--- old\n+-- new\n keep\n"
         "--- /dev/null\n+++ b/tests/test_y.py\n@@ -0,0 +1 @@\n+x\n"
         "--- a/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-y\n")
    chunks = pipeline._file_chunks(p)
    assert [c[0] for c in chunks] == ["x.sql", "tests/test_y.py", "gone.py"]
    assert "".join(c[1] for c in chunks) == p
    assert all(map(pipeline._is_test, ["tests/test_y.py", "pkg/tests/h.py", "a/conftest.py", "m_test.py", "test_m.py"]))
    assert not any(map(pipeline._is_test, ["src/x.py", "testing.py", "test_m.txt"]))
