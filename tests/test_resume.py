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
    assert not ticket.validate_plan({"kind": "bug", "checks": [{"cmd": "t", "proves": "p", "fails_on_base": True}], "unknowns": [{"question": "q", "decision": "ask", "evidence": "e", "to": "default"}]})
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
