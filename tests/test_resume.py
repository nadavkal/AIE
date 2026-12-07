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
    assert c["roles"]["coder"]["model"] == "claude-haiku-5-5"  # Haiku on the operator's login, via the proxy


def test_config_rejects_claude_via_proxy(tmp_path):
    p = tmp_path / "aie.toml"
    p.write_text('[roles]\ncoder = { harness="claude", model="cc/claude-sonnet-5-5", via="proxy" }\n')
    with pytest.raises(config.ConfigError):
        config.load(p)
    p.write_text('[roles]\ncoder = { harness="claude", model="claude-sonnet-5-5", via="proxy" }\n')
    with pytest.raises(config.ConfigError):  # only Haiku may take the login route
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
    # Pro: Go and JS/TS test files must reach base too
    assert all(map(pipeline._is_test, ["contrib/parser/v2/parser_test.go", "test/a/Body-test.tsx",
                                        "pkg/dropdown/Dropdown.test.tsx", "src/__tests__/x.js", "a/b.spec.ts"]))
    assert not any(map(pipeline._is_test, ["pkg/testutil.go", "src/latest.ts", "src/contest.tsx", "go_test.txt"]))
    git = ("diff --git a/conftest.py b/conftest.py\nnew file mode 100644\nindex 0000000..1\n--- /dev/null\n"
           "+++ b/conftest.py\n@@ -0,0 +1 @@\n+c\ndiff --git a/src/x.py b/src/x.py\nindex 1..2 100644\n"
           "--- a/src/x.py\n+++ b/src/x.py\n@@ -1 +1 @@\n-a\n+b\n")
    assert pipeline._file_chunks(git) == [("conftest.py", "--- /dev/null\n+++ b/conftest.py\n@@ -0,0 +1 @@\n+c\n"),
                                          ("src/x.py", "--- a/src/x.py\n+++ b/src/x.py\n@@ -1 +1 @@\n-a\n+b\n")]
    ff = "--- a/f.py\n+++ b/f.py\n@@ -1,2 +1,2 @@\n-a\x0c b\n+c\n z"  # form feed mid-line, no final newline
    assert pipeline._file_chunks(ff) == [("f.py", ff)] and pipeline._diffstat(ff) == "- `f.py` +1 -1"
    for gaps, want in ((5, ["5"]), ("x", ["x"]), ([1, "y"], ["1", "y"]), (None, [])):
        v = pipeline._verdict(f'```json\n{json.dumps({"verdict": "fail", "gaps": gaps})}\n```')
        assert v == {"verdict": "fail", "gaps": want}


# ---- workspace + pipeline on real git repos (repos live under ~ because temp dirs are refused) ----------------

import os
import secrets
import shutil
from pathlib import Path

from aie import workspace

macos = pytest.mark.skipif(not shutil.which("sandbox-exec"), reason="sandbox-exec is macOS only")


@pytest.fixture
def home_dir(monkeypatch):
    root = Path.home() / f".aie-test-{secrets.token_hex(4)}"
    root.mkdir()
    monkeypatch.setenv("AIE_HOME", str(root / "home"))
    yield root
    subprocess.run(["chmod", "-R", "u+w", str(root)], check=False)  # snapshots are read-only
    shutil.rmtree(root)


def git_repo(path, files):
    path.mkdir(parents=True)
    g = lambda *a: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True, text=True).stdout
    g("init", "-q", "-b", "main")
    for name, text in files.items():
        (path / name).write_text(text)
    g("add", "-A")
    g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "i")
    return g


def test_unedited_coder_dir_gives_empty_patch(home_dir):
    git_repo(home_dir / "repo", {".gitattributes": ".git_archival.txt export-subst\nhidden.txt export-ignore\n",
                                 ".git_archival.txt": "node: $Format:%H$\n", "hidden.txt": "h\n", "a.txt": "a\n"})
    sha = subprocess.run(["git", "-C", str(home_dir / "repo"), "rev-parse", "HEAD"], check=True,
                         capture_output=True, text=True).stdout.strip()
    snap = workspace.snapshot(home_dir / "repo", sha, home_dir / "w" / "snapshot")
    cdir = workspace.coder_dir(home_dir / "repo", sha, home_dir / "w" / "coder")
    assert not (snap / ".git").exists() and (snap / "hidden.txt").exists()
    assert workspace.extract_patch(snap, cdir) == ""
    for junk in (".pytest_cache/x", "pkg/__pycache__/m.pyc", "p.egg-info/PKG-INFO"):  # never reach the patch
        (cdir / junk).parent.mkdir(parents=True, exist_ok=True)
        (cdir / junk).write_text("junk\n")
    (cdir / "a.txt").write_text("b\n")
    assert workspace.extract_patch(snap, cdir) == "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-a\n+b\n"


def test_checked_out_branch_is_a_clear_error(home_dir):
    from aie import roles
    g = git_repo(home_dir / "repo", {"a.txt": "a\n"})
    sha = g("rev-parse", "HEAD").strip()
    g("checkout", "-q", "-b", "aie/x")
    with pytest.raises(roles.RoleError, match="aie/x is checked out in your repo; switch branches"):
        workspace.verify_checkout(home_dir / "repo", sha, "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-a\n+b\n", "aie/x",
                                  home_dir / "v", message="m")


PLAN = {"kind": "bug", "goal": "fix app", "files": ["app.txt"], "risk": None, "unknowns": [],
        "checks": [{"cmd": "grep -q fixed app.txt", "proves": "app is fixed", "fails_on_base": True}]}
ASK = {**PLAN, "unknowns": [{"question": "which word?", "decision": "ask", "evidence": "vague", "to": "default"}]}


def pipeline_ticket(home_dir, monkeypatch, plans, edit="fixed\n", gateway_up=True, repo_files=None, extra=None,
                    usage=None):
    """Real git, snapshot, verify, sandboxed checks and proxy; stubbed Claude roles, coder and Keychain."""
    from aie import pipeline
    git_repo(home_dir / "repo", {"app.txt": "bug\n", **(repo_files or {})})
    d = ticket.new("fix app", str(home_dir / "repo"))
    calls = []

    def run_claude(role, prompt, cwd, model, extra_args=(), *a, **k):
        calls.append((role, prompt))
        if role == "planner":
            plan = plans.pop(0) if len(plans) > 1 else plans[0]
            return {"result": f"the plan\n```json\n{json.dumps(plan)}\n```", "total_cost_usd": 0.01}
        return {"result": '```json\n{"verdict": "pass", "gaps": []}\n```', "total_cost_usd": 0.01}

    def run_coder(cdir, prompt, url, dummy, model, max_turns, timeout_s):
        calls.append(("coder", prompt))
        (cdir / "app.txt").write_text(edit)
        (cdir / ".pytest_cache").mkdir(exist_ok=True)
        (cdir / ".pytest_cache" / "junk").write_text("x\n")
        for name, text in (extra or {}).items():
            (cdir / name).parent.mkdir(parents=True, exist_ok=True)
            (cdir / name).write_text(text)
        if gateway_up:  # what the proxy logs for a 2xx upstream reply
            with open(d / "usage.jsonl", "a") as f:
                f.write(json.dumps({"ts": 0, "model": model, "status": 200, "usage": usage or {}}) + "\n")
        return {"result": "done", "is_error": False}

    monkeypatch.setattr(pipeline.roles, "run_claude", run_claude)
    monkeypatch.setattr(pipeline.workspace, "run_coder", run_coder)
    monkeypatch.setattr(pipeline.proxy, "read_key", lambda item: "k")
    return d, calls


def roles_called(calls):
    return [r for r, _ in calls]


@macos
def test_pipeline_merge_ready(home_dir, monkeypatch):
    from aie import pipeline
    d, calls = pipeline_ticket(home_dir, monkeypatch, [PLAN])
    pipeline.run(d)
    s = ticket.load(d)
    assert (s["status"], s["outcome"]) == ("done", "merge_ready"), _read_all(d)
    assert roles_called(calls) == ["planner", "plan_reviewer", "coder"]  # code review skipped: nothing to flag
    show = subprocess.run(["git", "-C", str(home_dir / "repo"), "show", f"{s['branch']}:app.txt"],
                          capture_output=True, text=True, check=True).stdout
    assert show == "fixed\n"
    assert ".pytest_cache" not in (d / "attempt-1" / "patch.diff").read_text()
    commit = (d / "attempt-1" / "commit.diff").read_text()
    assert "+fixed" in commit and ".pytest_cache" not in commit
    summary = (d / "summary.md").read_text()
    assert "`app.txt` +1 -1" in summary and ".pytest_cache" not in summary


@macos
def test_pipeline_reviewer_summary_base_use_committed_diff(home_dir, monkeypatch):
    from aie import pipeline
    plan = {**PLAN, "checks": [{"cmd": "sh tests/check.sh", "proves": "fixed", "fails_on_base": True}]}
    d, calls = pipeline_ticket(home_dir, monkeypatch, [plan], repo_files={".gitignore": "build/\n"},
                               extra={"build/out.txt": "ignored\n", "tests/check.sh": "grep -q fixed app.txt\n"})
    pipeline.run(d)
    s = ticket.load(d)
    assert (s["status"], s["outcome"]) == ("done", "merge_ready"), _read_all(d)
    assert "build/out.txt" in (d / "attempt-1" / "patch.diff").read_text()  # the raw patch carries it
    review = [p for r, p in calls if r == "code_reviewer"]
    assert len(review) == 1 and "tests/check.sh" in review[0]  # due: tests/check.sh is outside plan files
    for text in (review[0], (d / "attempt-1" / "commit.diff").read_text(), (d / "summary.md").read_text()):
        assert "build/out.txt" not in text
    base = [e for e in json.loads((d / "evidence.json").read_text()) if e["base"]]
    assert [(e["exit"], e["base_test_patch"]) for e in base] == [(1, True)]  # test hunk applied on base


@macos
def test_pipeline_repair_then_blocked(home_dir, monkeypatch):
    from aie import pipeline
    d, calls = pipeline_ticket(home_dir, monkeypatch, [PLAN], edit="nope\n")
    pipeline.run(d)
    s = ticket.load(d)
    assert (s["status"], s["outcome"], s["attempt"]) == ("done", "blocked", 2)
    assert roles_called(calls).count("coder") == 2
    assert "grep -q fixed app.txt" in (d / "attempt-2" / "feedback.md").read_text()


@macos
def test_pipeline_ask_answer_replan(home_dir, monkeypatch):
    from aie import pipeline
    d, calls = pipeline_ticket(home_dir, monkeypatch, [ASK, PLAN])
    pipeline.run(d)
    s = ticket.load(d)
    assert (s["status"], s["reason"]) == ("paused", "answer")
    assert json.loads((d / "questions.jsonl").read_text())["text"] == "which word?"
    (d / "answers.jsonl").write_text(json.dumps({"n": 1, "text": "use fixed", "ts": "t"}) + "\n")
    pipeline.run(d)
    s = ticket.load(d)
    assert (s["status"], s["outcome"]) == ("done", "merge_ready")
    planner = [p for r, p in calls if r == "planner"]
    assert len(planner) == 2 and "use fixed" in planner[1]


@macos
def test_pipeline_second_ask_round_proceeds(home_dir, monkeypatch):
    from aie import pipeline
    d, calls = pipeline_ticket(home_dir, monkeypatch, [ASK])  # the planner always asks
    pipeline.run(d)
    (d / "answers.jsonl").write_text(json.dumps({"n": 1, "text": "use fixed", "ts": "t"}) + "\n")
    pipeline.run(d)  # asks again -> told no more questions -> asks again -> proceeds on its assumption
    s = ticket.load(d)
    assert (s["status"], s["outcome"]) == ("done", "merge_ready")
    planner = [p for r, p in calls if r == "planner"]
    assert len(planner) == 3 and pipeline.NO_MORE_ASKS in planner[2] and pipeline.NO_MORE_ASKS not in planner[1]
    assert [u["decision"] for u in json.loads((d / "plan.json").read_text())["unknowns"]] == ["proceed"]
    assert len((d / "questions.jsonl").read_text().splitlines()) == 1


@macos
def test_pipeline_budget_pause_and_raise(home_dir, monkeypatch):
    from aie import cli, pipeline
    d, calls = pipeline_ticket(home_dir, monkeypatch, [PLAN], usage={"output_tokens": 1_000_000})
    s = ticket.load(d)
    ticket.save(d, {**s, "budget_usd": 0.005})
    pipeline.run(d)
    s = ticket.load(d)
    assert (s["status"], s["reason"], s["spent_usd"]) == ("paused", "budget", 0.01)
    assert roles_called(calls) == ["planner"]
    monkeypatch.setattr(cli, "_start", lambda d: None)
    cli.main(["resume", s["id"], "--budget", "0.1"])
    assert ticket.load(d)["budget_usd"] == 0.1
    pipeline.run(d)  # the coder (Haiku) spends $0.50: over budget, but verify, a skipped review and handback are free
    s = ticket.load(d)
    assert (s["outcome"], s["spent_usd"]) == ("merge_ready", 0.52)
    assert roles_called(calls) == ["planner", "plan_reviewer", "coder"]


@macos
def test_pipeline_gateway_down_pauses(home_dir, monkeypatch):
    from aie import pipeline
    d, calls = pipeline_ticket(home_dir, monkeypatch, [PLAN], gateway_up=False)
    pipeline.run(d)
    s = ticket.load(d)
    assert (s["status"], s["reason"]) == ("paused", "operator")
    assert pipeline.GATEWAY in (d / "error.txt").read_text()
    assert not (d / "attempt-1" / "patch.diff").exists() and not (d / "summary.md").exists()

    def rate_limited(*a, **k):  # every upstream reply was a 429: Claude Code fails with "rate limit"
        raise pipeline.roles.AuthPaused("api error: rate limit")
    monkeypatch.setattr(pipeline.workspace, "run_coder", rate_limited)
    pipeline.run(d)
    assert ticket.load(d)["reason"] == "operator"  # gateway outage, not auth

    def no_key(item):
        raise RuntimeError("keychain item not readable")
    monkeypatch.setattr(pipeline.proxy, "read_key", no_key)
    pipeline.run(d)
    assert ticket.load(d)["reason"] == "operator" and pipeline.GATEWAY in (d / "error.txt").read_text()


def test_stop_kills_child_and_keeps_done(tmp_path, monkeypatch):
    from aie import cli, pipeline, roles
    d = make_ticket(tmp_path, monkeypatch)
    child = subprocess.Popen(["sleep", "30"], start_new_session=True)
    monkeypatch.setattr(roles, "CHILD", child.pid)
    with pytest.raises(SystemExit):
        pipeline._on_stop(d)(15, None)
    assert child.wait(timeout=5) == -9
    s = ticket.load(d)
    assert (s["status"], s["outcome"]) == ("done", "stopped")
    ticket.save(d, {**s, "outcome": "merge_ready"})
    with pytest.raises(SystemExit):  # a finished ticket keeps its outcome
        pipeline._on_stop(d)(15, None)
    with pytest.raises(SystemExit) as e:
        cli.main(["stop", s["id"]])
    assert e.value.code == 2 and ticket.load(d)["outcome"] == "merge_ready"


def _read_all(d):
    return {p.name: p.read_text()[:500] for p in d.iterdir() if p.is_file()}


def test_summary_lists_questions_and_answers(tmp_path, monkeypatch):
    from aie import pipeline
    d = make_ticket(tmp_path, monkeypatch)
    pipeline._handback(d, ticket.load(d), {}, "merge_ready")
    assert "## Questions and answers\n(none)" in (d / "summary.md").read_text()
    (d / "questions.jsonl").write_text('{"n": 1, "to": "default", "text": "Name it x or y?"}\n')
    (d / "answers.jsonl").write_text('{"n": 1, "text": "Call it y."}\n')
    pipeline._handback(d, ticket.load(d), {}, "merge_ready")
    assert "Q1: Name it x or y?\nA: Call it y." in (d / "summary.md").read_text()


def test_conflict_follow_up_round(tmp_path, monkeypatch):
    from aie import pipeline
    d = make_ticket(tmp_path, monkeypatch)
    ask = lambda q, **kw: {"question": q, "decision": "ask", "evidence": "e", "to": "default", **kw}

    def run(*unknowns):
        plan = {"unknowns": list(unknowns)}
        (d / "plan.json").write_text(json.dumps(plan))
        return pipeline._ask(d, ticket.load(d), plan), plan

    def answer(n):
        with open(d / "answers.jsonl", "a") as f:
            f.write(json.dumps({"n": n, "text": f"a{n}"}) + "\n")

    assert run(ask("q1"))[0] == "pause"
    answer(1)
    assert run(ask("q1"))[0] == "replan" and ticket.load(d)["ask_rounds"] == 1
    # re-plan raises a conflict: only the conflict is asked, the other ask is dropped
    assert run(ask("other"), ask("answer says X, ticket shows Y?", conflict=True))[0] == "pause"
    qs = [json.loads(l)["text"] for l in (d / "questions.jsonl").read_text().splitlines()]
    assert qs == ["q1", "answer says X, ticket shows Y?"]
    answer(2)
    assert run(ask("x"))[0] == "replan" and ticket.load(d)["ask_rounds"] == 2
    # a third round never asks: forced proceed
    r, plan = run(ask("again", conflict=True))
    assert r == "ok" and plan["unknowns"][0]["decision"] == "proceed"


def test_second_round_plain_ask_unchanged(tmp_path, monkeypatch):
    from aie import pipeline
    d = make_ticket(tmp_path, monkeypatch)
    u = {"question": "q", "decision": "ask", "evidence": "e", "to": "default"}
    plan = {"unknowns": [u]}
    (d / "plan.json").write_text(json.dumps(plan))
    pipeline._ask(d, ticket.load(d), plan)
    (d / "answers.jsonl").write_text('{"n": 1, "text": "a"}\n')
    pipeline._ask(d, ticket.load(d), plan)
    (d / "plan.json").write_text(json.dumps(plan))
    assert pipeline._ask(d, ticket.load(d), plan) == "replan"
    assert pipeline.NO_MORE_ASKS in (d / "review_gaps.json").read_text()
    assert len((d / "questions.jsonl").read_text().splitlines()) == 1


def test_answer_lists_questions_still_pending(tmp_path, monkeypatch, capsys):
    from aie import cli
    d = make_ticket(tmp_path, monkeypatch)
    ticket.save(d, {**ticket.load(d), "status": "paused", "reason": "answer"})
    (d / "questions.jsonl").write_text('{"n": 1, "to": "default", "text": "Q one?"}\n'
                                       '{"n": 2, "to": "default", "text": "Q two?"}\n')
    started = []
    monkeypatch.setattr(cli, "_start", started.append)
    cli.main(["answer", d.name, "A one"])
    out = capsys.readouterr().out
    assert "1 more question(s) pending" in out and "question 2 (to default): Q two?" in out and not started
    cli.main(["answer", d.name, "A two"])
    assert capsys.readouterr().out.strip() == "ok" and started == [d]


@macos
@pytest.mark.parametrize("fails", [2, 3])
def test_pipeline_plan_review_two_revisions(home_dir, monkeypatch, fails):
    from aie import pipeline
    d, calls = pipeline_ticket(home_dir, monkeypatch, [PLAN])
    inner, n = pipeline.roles.run_claude, []

    def run_claude(role, prompt, *a, **k):
        if role == "plan_reviewer" and len(n) < fails:
            n.append(1)
            calls.append((role, prompt))
            return {"result": f'```json\n{{"verdict": "fail", "gaps": ["gap {len(n)}"]}}\n```', "total_cost_usd": 0.01}
        return inner(role, prompt, *a, **k)
    monkeypatch.setattr(pipeline.roles, "run_claude", run_claude)
    pipeline.run(d)
    s = ticket.load(d)
    planner = [p for r, p in calls if r == "planner"]
    assert len(planner) == 3 and "gap 1" in planner[2] and "gap 2" in planner[2]  # both gap lists, last revision
    if fails == 2:
        assert s["outcome"] == "merge_ready" and "coder" in roles_called(calls)
    else:
        assert (s["status"], s["reason"]) == ("paused", "operator") and "coder" not in roles_called(calls)


def test_trim_patch_leaves_out_build_output():
    from aie import pipeline
    sec = lambda p, body: f"diff --git a/{p} b/{p}\nindex 1..2 100644\n--- a/{p}\n+++ b/{p}\n@@ -1 +1 @@\n-a\n+{body}\n"
    fix, lock, bundle = sec("src/app.ts", "fixed"), sec("yarn.lock", "x"), sec("app/public/assets/s.js", "y" * 2000)
    nodebb = sec("public/src/client/topic.js", "real source")  # public/ JS with short lines is source, kept
    binary = "diff --git a/bin/tool b/bin/tool\nnew file mode 100755\nindex 0..3\nBinary files /dev/null and b/bin/tool differ\n"
    out, left = pipeline._trim_patch(fix + lock + bundle + binary + nodebb, ["src/app.ts"])
    assert out == fix + nodebb
    assert left == [{"path": "yarn.lock", "reason": "lockfile"}, {"path": "app/public/assets/s.js", "reason": "generated"},
                    {"path": "bin/tool", "reason": "binary"}]
    assert pipeline._trim_patch(fix + lock, ["yarn.lock"]) == (fix + lock, [])  # named in the plan: kept
    local = "--- a/app.txt\n+++ b/app.txt\n@@ -1 +1 @@\n-bug\n+fixed\n--- a/package-lock.json\n+++ b/package-lock.json\n@@ -1 +1 @@\n-1\n+2\n"
    out, left = pipeline._trim_patch(local, ["app.txt"])
    assert out == "--- a/app.txt\n+++ b/app.txt\n@@ -1 +1 @@\n-bug\n+fixed\n" and left[0]["reason"] == "lockfile"


@macos
def test_pipeline_lockfile_left_out_and_big_patch_blocks(home_dir, monkeypatch):
    from aie import pipeline
    d, _ = pipeline_ticket(home_dir, monkeypatch, [PLAN], repo_files={"yarn.lock": "old\n"}, extra={"yarn.lock": "new\n"})
    pipeline.run(d)
    s = ticket.load(d)
    assert s["outcome"] == "merge_ready" and "yarn.lock" not in (d / "attempt-1" / "patch.diff").read_text()
    assert "## Left out of the patch\n- `yarn.lock` (lockfile)" in (d / "summary.md").read_text()
    big = home_dir / "big"
    big.mkdir()
    d, calls = pipeline_ticket(big, monkeypatch, [PLAN], extra={"data.txt": "x" * 3_000_000 + "\n"})
    pipeline.run(d)
    s = ticket.load(d)
    assert s["outcome"] == "blocked" and "over the 2 MB limit" in (d / "summary.md").read_text()
