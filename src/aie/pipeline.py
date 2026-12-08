"""Ticket pipeline: plan -> ask -> plan review -> implement -> verify -> code review -> repair -> handback
(DESIGN section 4, SPECS sections 2-4). Never waits on a human: pauses write state and return."""
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import checks, config, cost, proxy, roles, ticket, workspace

READ_ONLY = ["--tools", "Read,Grep,Glob", "--strict-mcp-config", "--restricted", "--setting-sources", ""]  # isolate from user plugins/MCP/hooks and repo settings: ~280K→6K tokens per call
PLAN_FILES = ("plan.json", "plan.md", "plan_review.json", "plan.asked")
GATEWAY = "model gateway unreachable"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(p: Path, default=""):
    # surrogateescape: a bench patch's non-UTF-8 bytes round-trip (container_patch decodes the same way)
    return p.read_text(errors="surrogateescape") if p.exists() else default


def _jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in _read(p).splitlines() if x.strip()]


def _set(d: Path, state: dict, **kw) -> dict:
    state.update(kw)
    ticket.save(d, state)
    return state


def _pause(d, state, reason):
    _set(d, state, status="paused", reason=reason, step_started=False)


def _work(state) -> Path:
    return config.home() / "work" / state["id"]


def _snapshot(state) -> Path:
    # shortcut: a snapshot left half-extracted by a crash is reused as is; delete work/<id> to redo it
    snap = _work(state) / "snapshot"
    if not snap.exists():
        workspace.snapshot(Path(state["repo"]), state["base_sha"], snap)
    return snap


def _fresh(path: Path) -> Path:
    """A dir no check has run in: anything left from a crashed run is removed, never reused."""
    if path.exists():
        shutil.rmtree(path)
    return path


def _save_claude(d: Path, step: str, result: dict) -> None:
    """Write <step>.claude.json, carrying over the cost of earlier runs of the same step (re-plan, attempt 2):
    cost.write only sums the fixed file names, so overwriting would drop spend."""
    p = d / f"{step}.claude.json"
    prior = cost.claude_usd(json.loads(p.read_text())) if p.exists() else 0.0
    if prior:
        mu = dict(result.get("modelUsage") or {})
        if not any(m.get("costUSD") for m in mu.values()):
            mu = {"this_run": {"costUSD": float(result.get("total_cost_usd") or 0)}}
        mu["aie_prior_runs"] = {"costUSD": prior}
        result = {**result, "modelUsage": mu}
    p.write_text(json.dumps(result, indent=2))


def _answers(d: Path) -> str:
    qs = {q["n"]: q for q in _jsonl(d / "questions.jsonl")}
    out = []
    for a in _jsonl(d / "answers.jsonl"):
        q = qs.get(a.get("n"), {})
        out.append(f"Q{a.get('n')}: {q.get('text', '?')}\nA: {a.get('text', '')}")
    return "\n\n".join(out) or "(none)"


def _verdict(text: str) -> dict:
    v = roles.json_block(text)
    if not isinstance(v, dict) or v.get("verdict") not in ("pass", "fail"):
        return {"verdict": "fail", "gaps": ["reviewer gave no valid verdict JSON"]}
    gaps = v.get("gaps") or []
    return {"verdict": v["verdict"], "gaps": [str(g) for g in (gaps if isinstance(gaps, list) else [gaps])]}


def _claude_role(d, state, cfg, role, step, prompt) -> dict:
    try:
        result = roles.run_claude(role, prompt, _snapshot(state), cfg["roles"][role]["model"], READ_ONLY)
    except (roles.RoleError, roles.AuthPaused) as e:
        if e.result:  # a failed call still cost money
            _save_claude(d, step, e.result)
        raise
    _save_claude(d, step, result)
    return result


# ---- patch helpers -------------------------------------------------------------------------------------------

def _file_chunks(patch: str) -> list[tuple[str, str]]:
    """Split a unified diff (extract_patch or `git diff`) into (path, chunk) per file. Hunk line counts are tracked so
    a removed line that starts with '-- ' is never mistaken for a file header. Outside hunks only ---/+++/@@/\\ lines
    are kept: git's `diff --git`/`index`/mode lines would otherwise trail the previous file's chunk."""
    chunks, cur, old, new = [], None, 0, 0
    for line in re.split(r"(?<=\n)", patch):  # not splitlines: it also splits on \x0c, \x1c.. inside a line
        if not line:
            continue
        if old <= 0 and new <= 0 and line.startswith("--- "):
            cur = [line]
            chunks.append(cur)
            continue
        if cur is None or (old <= 0 and new <= 0 and not line.startswith(("+++ ", "@@", "\\"))):
            continue
        cur.append(line)
        m = re.match(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", line)
        if m and old <= 0 and new <= 0:
            old, new = int(m[1] or 1), int(m[2] or 1)
        elif line.startswith("-"):
            old -= 1
        elif line.startswith("+"):
            new -= 1
        elif line.startswith(" "):
            old, new = old - 1, new - 1
    out = []
    for c in chunks:
        a = c[0][4:].strip()
        b = c[1][4:].strip() if len(c) > 1 and c[1].startswith("+++ ") else "/dev/null"
        path = b[2:] if b != "/dev/null" else a[2:]
        out.append((path, "".join(c)))
    return out


LOCKFILES = {"yarn.lock", "package-lock.json", "pnpm-lock.yaml"}
BUILD_DIRS = {"public", "dist", "build"}
PATCH_MAX = 2_000_000  # bytes, after trimming: over it the ticket blocks instead of crashing at code review


def _left_out(path: str, text: str, keep: set) -> str | None:
    """Why a file's change stays out of the patch, or None. Binary: never reviewable. Lockfiles and minified or
    bundled assets in build dirs: build output, unless the plan names the file."""
    if re.search(r"(?m)^(GIT binary patch|Binary files )", text):
        return "binary"
    if path in keep:
        return None
    p = Path(path)
    if p.name in LOCKFILES:
        return "lockfile"
    if BUILD_DIRS & set(p.parts[:-1]) and p.suffix in (".js", ".css", ".map") and (
            ".min." in p.name or p.suffix == ".map" or any(len(x) > 1000 for x in text.splitlines())):
        return "generated"
    return None


def _trim_patch(patch: str, keep) -> tuple[str, list[dict]]:
    """(patch without build output, [{path, reason}] left out). Bench patches are `git diff` (split on its
    `diff --git` headers, which also carry binary files); local ones come from extract_patch (_file_chunks)."""
    keep = set(keep)
    if re.search(r"(?m)^diff --git a/", patch):
        parts = []
        for s in re.split(r"(?m)^(?=diff --git a/)", patch):
            rest = s.split("\n", 1)[0][len("diff --git a/"):] if s.startswith("diff --git a/") else ""
            parts.append((rest[:(len(rest) - 3) // 2] if rest else None, s))  # no renames: "X b/X"
    else:
        parts = _file_chunks(patch)
    left = [{"path": p, "reason": r} for p, s in parts if p and (r := _left_out(p, s, keep))]
    if not left:
        return patch, []
    gone = {x["path"] for x in left}
    return "".join(s for p, s in parts if p not in gone), left


def _is_test(path: str) -> bool:
    p = Path(path)
    js = p.suffix in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
    return (bool({"tests", "test", "__tests__"} & set(p.parts[:-1])) or p.name == "conftest.py"
            or (p.suffix == ".py" and (p.name.startswith("test_") or p.stem.endswith("_test")))
            or p.name.endswith("_test.go")
            or (js and any(t in p.stem for t in (".test", ".spec", "-test", "-spec"))))


def _diffstat(patch: str) -> str:
    rows = []
    for path, chunk in _file_chunks(patch):
        lines = chunk.split("\n")[2:]
        add = sum(1 for x in lines if x.startswith("+"))
        rem = sum(1 for x in lines if x.startswith("-"))
        rows.append(f"- `{path}` +{add} -{rem}")
    return "\n".join(rows) or "- (no change)"


# ---- steps ---------------------------------------------------------------------------------------------------

def _plan(d, state, cfg):
    prompt = roles.render("planner", ticket=_read(d / "ticket.md"), answers=_answers(d),
                          review_gaps="\n".join(f"- {g}" for g in json.loads(_read(d / "review_gaps.json", "[]"))))
    text = _claude_role(d, state, cfg, "planner", "plan", prompt).get("result") or ""
    plan = roles.json_block(text)
    (d / "plan.md").write_text(text)
    (d / "plan.json").write_text(json.dumps(plan if isinstance(plan, dict) else {}, indent=2))


PLAN_REVISIONS = 2  # v4.3: review verdicts vary run to run; one revision stopped 21 of 150 Pro tasks


def _review_fail(d, state, gaps) -> bool:
    """Up to PLAN_REVISIONS planner revisions, each with every gap so far, then the operator. True keeps looping."""
    (d / "plan_review.json").write_text(json.dumps({"verdict": "fail", "gaps": gaps}, indent=2))
    if state["plan_revisions"] >= PLAN_REVISIONS:
        _pause(d, state, "operator")
        return False
    old = json.loads(_read(d / "review_gaps.json", "[]"))  # earlier gaps (and NO_MORE_ASKS) stay in view
    (d / "review_gaps.json").write_text(json.dumps([*old, *(g for g in gaps if g not in old)]))
    for f in PLAN_FILES:
        (d / f).unlink(missing_ok=True)
    _set(d, state, plan_revisions=state["plan_revisions"] + 1)
    return True


NO_MORE_ASKS = ("No further questions are allowed. For every remaining unknown, choose your best assumption, "
                "mark it decision=proceed with that assumption as evidence.")


def _ask(d, state, plan) -> str:
    """'ok' (no asks), 'replan' (all answered) or 'pause'. Answers are matched to questions by n, not counted.
    One ask round, plus one follow-up round for asks marked conflict=true (an answer contradicts the ticket or
    tests). Any other re-ask is re-planned once with NO_MORE_ASKS; asks after round 2 become proceed in code."""
    asks = [u for u in plan.get("unknowns") or [] if u.get("decision") == "ask"]
    if not asks:
        return "ok"
    qs = _jsonl(d / "questions.jsonl")
    if not (d / "plan.asked").exists():
        if state.get("ask_rounds", 0) >= 2:  # still asking after NO_MORE_ASKS: proceed on its own assumptions
            for u in asks:
                u.update(decision="proceed", evidence=f"(no answer allowed, assumed) {u.get('evidence')}")
            (d / "plan.json").write_text(json.dumps(plan, indent=2))
            return "ok"
        conflicts = [u for u in asks if u.get("conflict") is True]
        if state.get("ask_rounds", 0) == 1 and conflicts:  # one follow-up round, only when an answer contradicts
            asks = conflicts                                # the ticket or tests; the re-plan after it is round 2
        elif state.get("ask_rounds", 0) == 1:
            gaps = json.loads(_read(d / "review_gaps.json", "[]"))
            (d / "review_gaps.json").write_text(json.dumps([*gaps, NO_MORE_ASKS]))
            for f in PLAN_FILES:
                (d / f).unlink(missing_ok=True)
            _set(d, state, ask_rounds=2)
            return "replan"
        with open(d / "questions.jsonl", "a") as f:
            for i, u in enumerate(asks, start=len(qs) + 1):
                f.write(json.dumps({"n": i, "to": u.get("to") or "default", "text": u.get("question", ""),
                                    "ts": _now()}) + "\n")
        (d / "plan.asked").write_text("")
        _pause(d, state, "answer")
        return "pause"
    answered = {a.get("n") for a in _jsonl(d / "answers.jsonl")}
    if not all(q["n"] in answered for q in qs):
        _pause(d, state, "answer")
        return "pause"
    for f in PLAN_FILES:  # plan.claude.json is kept: _save_claude carries its spend into the re-plan
        (d / f).unlink(missing_ok=True)
    _set(d, state, ask_rounds=state.get("ask_rounds", 0) + 1)  # plan_revisions counts review fails only
    return "replan"


def _plan_review(d, state, cfg) -> bool:
    prompt = roles.render("plan_reviewer", ticket=_read(d / "ticket.md"), plan=_read(d / "plan.md"),
                          answers=_answers(d),
                          budget=f"${state['budget_usd']:.2f} per ticket, ${state['spent_usd']:.2f} spent so far")
    v = _verdict(_claude_role(d, state, cfg, "plan_reviewer", "plan_review", prompt).get("result"))
    if v["verdict"] != "pass":
        return _review_fail(d, state, v["gaps"] or ["plan review failed"])
    (d / "plan_review.json").write_text(json.dumps(v, indent=2))
    return True


def _implement(d, state, cfg, plan) -> str | None:
    """Returns a block reason when the coder dir can't be trusted (extract_patch refused it)."""
    adir = d / f"attempt-{state['attempt']}"
    adir.mkdir(exist_ok=True)
    bench = state.get("mode") == "bench"
    snap = _snapshot(state)
    cdir = _work(state) / "coder"
    if not bench and not cdir.exists():  # repair attempts (and a resumed attempt) reuse it as is: no git in it
        workspace.coder_dir(Path(state["repo"]), state["base_sha"], cdir)
    pc, lim = cfg["proxy"], cfg["limits"]
    dummy = secrets.token_hex(16)
    try:
        key = proxy.read_key(pc["keychain_item"])
    except RuntimeError as e:
        raise roles.RoleError(f"{GATEWAY} ({e})") from e
    log = d / "usage.jsonl"
    before, err = len(_jsonl(log)), None
    srv = proxy.serve(0, pc["upstream"], key, dummy, pc["allowed_model_prefix"], log,
                      claude_prefix=pc.get("claude_model_prefix", ""))
    try:
        prompt = roles.render("coder", goal=plan.get("goal", ""), plan=_read(d / "plan.md"), answers=_answers(d),
                              checks="\n".join(f"- `{c['cmd']}`: {c.get('proves', '')}" for c in plan["checks"]),
                              feedback=_read(adir / "feedback.md"))
        coder_args = dict(model=cfg["roles"]["coder"]["model"], max_turns=lim["coder_max_turns"],
                          timeout_s=lim["coder_max_minutes"] * 60)
        try:
            if bench:  # offline coder: it reaches only its relay, which forwards to this proxy (DESIGN section 5)
                b = state["bench"]
                relay = workspace.start_relay(_relay(state), srv.server_address[1])
                result = workspace.run_coder_container(
                    _container(state), image=b["image"], claude_bin=Path(b["claude_bin"]), prompt=prompt,
                    dummy=dummy, proxy_url=relay, **coder_args,
                    **{k: v for k, v in _layout(state).items() if k in ("workdir", "path", "prep")})
            else:
                result = workspace.run_coder(cdir, prompt, f"http://127.0.0.1:{srv.server_address[1]}", dummy,
                                             **coder_args)
        except (roles.RoleError, roles.AuthPaused) as e:  # turn/time cap is an attempt limit: verify what it left
            err, result = e, {**(e.result or {}), "is_error": True, "aie_error": str(e)}
    finally:
        if bench:
            workspace.stop_relay(_relay(state))
        srv.shutdown()
        srv.server_close()
    (adir / "coder.json").write_text(json.dumps(result, indent=2))
    # no patch.diff on these two paths: `aie resume` redoes implement
    if not any(200 <= (r.get("status") or 0) < 300 for r in _jsonl(log)[before:]):
        raise roles.RoleError(GATEWAY)  # outage, bad key, 429s: no reply ever reached the coder, not its failure
    if isinstance(err, roles.AuthPaused):
        raise err
    try:
        patch = (workspace.container_patch(_container(state), state["bench"]["image"], _layout(state)["workdir"]) if bench
                 else workspace.extract_patch(snap, cdir))
    except ValueError as e:
        return f"coder dir refused: {e}"
    patch, left = _trim_patch(patch, plan.get("files") or [])
    (adir / "left_out.json").write_text(json.dumps(left, indent=2))
    size = len(patch.encode(errors="surrogateescape"))
    if size > PATCH_MAX:
        return f"patch is {size / 1e6:.1f} MB after leaving out build output, over the {PATCH_MAX / 1e6:.0f} MB limit"
    (adir / "patch.diff").write_text(patch, errors="surrogateescape")
    return None


def _failed(cmd, tail):
    # exit 1, not None: outcome() fails, and an empty/unappliable patch doesn't trigger a paid code review
    return {"sha": None, "cmd": cmd, "exit": 1, "tail": tail, "base": False}


def _verify(d, state, plan):
    repo, work, n = Path(state["repo"]), _work(state), state["attempt"]
    patch = _read(d / f"attempt-{n}" / "patch.diff")
    if not patch.strip():
        evidence = [_failed("(aie) apply patch", "no change produced")]
    elif state.get("mode") == "bench":
        evidence = _verify_bench(d, state, plan, patch)
    else:
        vdir = _fresh(work / f"verify-{n}")
        goal = (plan.get("goal") or "change").strip().splitlines()[0][:72]
        try:
            sha = workspace.verify_checkout(repo, state["base_sha"], patch, state["branch"], vdir,
                                            message=f"aie: {goal} (ticket {state['id']})")
        except subprocess.CalledProcessError as e:
            evidence = [_failed("(aie) git apply", (e.stderr or str(e))[-2000:])]
        else:
            # trusted dir, before any check: what the commit really changed (ignored files the patch carried excluded)
            touched = workspace._git("-C", str(vdir), "diff", "--name-only", state["base_sha"], sha).splitlines()
            (d / f"attempt-{n}" / "touched.json").write_text(json.dumps(touched))
            # the committed diff (not the raw patch): reviewer, summary and base test hunks never see ignored junk
            commit_diff = d / f"attempt-{n}" / "commit.diff"
            subprocess.run(["git", "-c", "core.quotePath=false", "-C", str(vdir), "diff", "--no-renames", "--no-ext-diff", "--no-color", "--src-prefix=a/", "--dst-prefix=b/", f"--output={commit_diff.resolve()}",
                            state["base_sha"], sha], check=True, capture_output=True)
            evidence = checks.run(vdir, plan["checks"], sha)
            on_base = [c for c in plan["checks"] if c.get("fails_on_base")]
            if on_base:
                # base gets the patch's test hunks (not source), like SWE-bench: a test file the coder added must
                # exist on base, or its check "fails on base" trivially. git runs before any check in this dir.
                test_patch = "".join(c for p, c in _file_chunks(commit_diff.read_text()) if _is_test(p))
                bdir = workspace._clone(repo, state["base_sha"], _fresh(work / f"base-{n}"))
                if test_patch:
                    workspace._git("-C", str(bdir), "apply", "--whitespace=nowarn", "-", input=test_patch)
                for e in checks.run(bdir, on_base, state["base_sha"], base=True):
                    evidence.append({**e, "base_test_patch": bool(test_patch)})
            reg = _regression_reruns(plan, evidence, commit_diff.read_text())
            if reg:  # plain base, its own clone: checks.run never runs twice in one dir
                rdir = workspace._clone(repo, state["base_sha"], _fresh(work / f"base-reg-{n}"))
                evidence += [{**e, "regression": True} for e in checks.run(rdir, reg, state["base_sha"], base=True)]
    (d / "evidence.json").write_text(json.dumps(_no_new_errors(evidence), indent=2))


def _verify_bench(d, state, plan, patch) -> list[dict]:
    """Bench mode: no host checkout or branch. Each check is a fresh task container with the patch applied inside;
    base gets only the test hunks. commit.diff is the patch itself."""
    adir, image = d / f"attempt-{state['attempt']}", state["bench"]["image"]
    # shortcut: git binary hunks have no ---/+++ lines, so binary files are missing from touched (and base hunks)
    (adir / "touched.json").write_text(json.dumps([p for p, _ in _file_chunks(patch)]))
    (adir / "commit.diff").write_text(patch, errors="surrogateescape")
    lay = {"workdir": _layout(state)["workdir"], "setup": _layout(state)["setup"],
           "network": _layout(state)["check_network"]}
    evidence = checks.run_container(patch, plan["checks"], image, **lay)
    on_base = [c for c in plan["checks"] if c.get("fails_on_base")]
    if on_base:
        test_patch = "".join(c for p, c in _file_chunks(patch) if _is_test(p))
        evidence += [{**e, "base_test_patch": bool(test_patch)}
                     for e in checks.run_container(test_patch, on_base, image, base=True, **lay)]
    reg = _regression_reruns(plan, evidence, patch)
    if reg:
        evidence += [{**e, "regression": True} for e in checks.run_container("", reg, image, base=True, **lay)]
    return evidence


def _layout(state) -> dict:
    """The task image's layout. Defaults: SWE-bench (repo in /testbed, conda env testbed)."""
    b = state.get("bench") or {}
    return {"workdir": b.get("workdir", "/testbed"), "setup": b.get("setup", checks.CONDA),
            "path": b.get("path", workspace.TESTBED_PATH), "prep": b.get("prep", ""),
            "check_network": bool(b.get("check_network"))}  # Pro: tests may fetch deps, like the official grader


def _relay(state) -> str:
    return f"aie-relay-{state['id']}"


def _container(state) -> str:
    return f"aie-{state['id']}"


def _bench_cleanup(d, state) -> None:
    if state.get("mode") == "bench":
        workspace.rm_container(_container(state), d / "coder_transcript")
        workspace.stop_relay(_relay(state))


COULD_NOT_RUN = (126, 127, None)


def _regression_reruns(plan, evidence, diff) -> list[dict]:
    """Regression checks (no fails_on_base) that failed on the commit, to re-run on plain base: did they fail before?
    Plain base, no test hunks: the patch's new tests fail there and would fake an old failure. A check naming a
    file the patch creates is skipped: on base it fails for a missing file, which proves nothing."""
    failed = {e["cmd"] for e in evidence if not e["base"] and e["exit"] not in (0, *COULD_NOT_RUN)}
    new = [p for p, c in _file_chunks(diff) if "\n--- /dev/null" in "\n" + c]
    return [c for c in plan["checks"] if not c.get("fails_on_base") and c["cmd"] in failed
            and not any(f in c["cmd"] for f in new)]


TYPECHECK = re.compile(r"\btsc\b|lint")
TEST_RUNNER = re.compile(r"jest|mocha|karma|vitest|pytest|go test|\btest\b")  # "tsc; jest": jest output isn't parsed


def _no_new_errors(evidence) -> list[dict]:
    """Mark a tsc or lint regression check that failed the same way on base, with no error the base didn't have.
    A note for the operator only: the outcome stays needs_verification. Replayed on Pro, passing these let 3 wrong
    JS patches out of 5 through, so the old failure still blocks merge_ready. Matched on parsed tsc/ESLint errors only,
    and never for a test runner, whose new failures aren't parsed."""
    base = {e["cmd"]: e for e in evidence if e["base"] and e.get("regression")}
    def same(e):
        b = base.get(e["cmd"])
        return (not e["base"] and b and TYPECHECK.search(e["cmd"]) and not TEST_RUNNER.search(e["cmd"])
                and e["exit"] not in (0, *COULD_NOT_RUN) and e["exit"] == b["exit"] and e.get("errors")
                and b.get("errors") and not Counter(e["errors"]) - Counter(b["errors"]))
    return [{**e, "no_new_errors": True} if same(e) else e for e in evidence]


def _old_failures(evidence) -> set[str]:
    """Regression checks that failed on base too: the failure predates the change, so it can't be pinned on it."""
    return {e["cmd"] for e in evidence if e["base"] and e.get("regression") and e["exit"] not in (0, *COULD_NOT_RUN)}


def _needs_review(evidence, touched, plan) -> bool:
    """A check couldn't run (on the commit or on base), files outside the plan changed, or the plan flagged risk."""
    if not touched:  # nothing committed: nothing to review
        return False
    return bool(any(e["exit"] in COULD_NOT_RUN for e in evidence)
                or set(touched) - set(plan.get("files") or []) or plan.get("risk"))


def _outcome(evidence, plan) -> str:
    """checks.outcome, but a base run that couldn't run (126/127) is no proof of the bug: it doesn't count."""
    return checks.outcome([e for e in evidence if not (e["base"] and e["exit"] in COULD_NOT_RUN)], plan)


def _final(evidence, review, plan) -> str:
    if _outcome(evidence, plan) == "merge_ready" and review.get("verdict") != "fail":
        return "merge_ready"
    old = _old_failures(evidence)
    hard = (review.get("verdict") == "fail"
            or any(e["exit"] not in (0, *COULD_NOT_RUN) for e in evidence if not e["base"] and e["cmd"] not in old)
            # a bug check passing on base proves nothing; a regression check passing on base means the change broke it
            or any(e["exit"] == 0 for e in evidence if e["base"]))
    unproven = old or any(e["exit"] in COULD_NOT_RUN for e in evidence)
    return "needs_verification" if not hard and unproven else "blocked"


def _review_due(d, state, plan) -> bool:
    adir = d / f"attempt-{state['attempt']}"
    return _needs_review(json.loads(_read(d / "evidence.json", "[]")), json.loads(_read(adir / "touched.json", "[]")),
                         plan)


def _code_review(d, state, cfg, plan):
    evidence = json.loads(_read(d / "evidence.json", "[]"))
    if not _review_due(d, state, plan):
        v = {"verdict": "skipped"}
    else:
        prompt = roles.render("code_reviewer", plan=_read(d / "plan.md"),
                              diff=_read(d / f"attempt-{state['attempt']}" / "commit.diff")
                              .encode(errors="surrogateescape").decode(errors="replace"),  # prompt must be UTF-8
                              evidence=json.dumps(evidence, indent=2))
        v = _verdict(_claude_role(d, state, cfg, "code_reviewer", "code_review", prompt).get("result"))
    (d / "code_review.json").write_text(json.dumps(v, indent=2))


def _feedback(evidence, review) -> str:
    old = _old_failures(evidence)
    out = [f"Check `{e['cmd']}`{' on base' if e['base'] else ''} exited {e['exit']}"
           f"{' (it failed before your change too)' if e['cmd'] in old and e['base'] else ''}:\n```\n{e['tail'][-1500:]}\n```"
           for e in evidence if (e["exit"] != 0) != e["base"] or e["exit"] is None or (e["base"] and e["cmd"] in old)]
    out += [f"Reviewer gap: {g}" for g in review.get("gaps") or []]
    return "\n\n".join(out) or "The last attempt did not pass verification."


def _handback(d, state, plan, outcome, note=""):
    c = cost.write(d)
    state = ticket.load(d)
    n = state["attempt"]
    patch = _read(d / f"attempt-{n}" / "commit.diff")  # what was committed; none when it didn't apply
    evidence = json.loads(_read(d / "evidence.json", "[]"))
    review = json.loads(_read(d / "code_review.json", "{}"))
    left = json.loads(_read(d / f"attempt-{n}" / "left_out.json", "[]"))
    calls = [f"- Proceeded: {u.get('question')} ({u.get('evidence')})" for u in plan.get("unknowns") or []
             if u.get("decision") == "proceed"]
    if plan.get("risk"):
        calls.append(f"- Plan risk: {plan['risk']}")
    calls += [f"- Code review gap: {g}" for g in review.get("gaps") or []]
    clean = {e["cmd"] for e in evidence if e.get("no_new_errors")}
    calls += [f"- `{c}` failed before and after the change"
              + ("; it found no new errors, but other failures aren't proven clean" if c in clean else "; not proven clean")
              for c in sorted(_old_failures(evidence))]
    rows = [f"- `{e['cmd']}`{' (base' + (', regression' if e.get('regression') else '') + (', test hunks applied' if e.get('base_test_patch') else '') + ')' if e['base'] else ''}"
            f": exit {e['exit']}" for e in evidence]
    secs = (datetime.now(timezone.utc) - datetime.fromisoformat(state["started_at"])).total_seconds()
    text = "\n".join([
        f"# Ticket {state['id']}: {outcome}", "",
        f"Branch `{state['branch']}`, attempt {n}." + (f"\n\n**Note:** {note}" if note else ""), "",
        "## What changed", _diffstat(patch), "",
        *([f"## Left out of the patch", *(f"- `{x['path']}` ({x['reason']})" for x in left), ""] if left else []),
        "## Checks", "\n".join(rows) or "- (none ran)", "",
        f"Code review: {review.get('verdict', 'not run')}", "",
        "## Questions and answers", _answers(d), "",
        "## Open judgment calls", "\n".join(calls) or "- (none)", "",
        f"## Time and cost\n- Elapsed: {secs / 60:.1f} min",
        f"- DeepSeek ${c['deepseek_usd']:.4f}, Claude ${c['claude_usd']:.4f}, total ${c['total_usd']:.4f}", ""])
    (d / "summary.md").write_text(text, errors="surrogateescape")  # the diffstat paths come from the patch
    _set(d, state, status="done", outcome=outcome, reason=None, step="handback", step_started=False)
    _bench_cleanup(d, state)


def _decide(d, state, plan) -> bool:
    """Repair or hand back after verify + code review. Returns True to keep looping."""
    evidence = json.loads(_read(d / "evidence.json"))
    review = json.loads(_read(d / "code_review.json"))
    failed = _outcome(evidence, plan) != "merge_ready" or review.get("verdict") == "fail"
    if failed and state["attempt"] == 1:
        nxt = d / "attempt-2"
        nxt.mkdir(exist_ok=True)
        (nxt / "feedback.md").write_text(_feedback(evidence, review))  # feedback first, then drop old outputs
        (d / "evidence.json").unlink()
        (d / "code_review.json").unlink()
        _set(d, state, attempt=2, step="repair", step_started=False)
        return True
    _handback(d, state, plan, _final(evidence, review, plan))
    return False


# ---- runner --------------------------------------------------------------------------------------------------

def _loop(d: Path):
    cfg = config.load()
    state = ticket.load(d)
    if state["status"] == "done":
        return
    _set(d, state, status="running", reason=None, pid=os.getpid())
    while True:
        cost.write(d)  # writes spent_usd into state.json
        state = ticket.load(d)
        step = ticket.next_step(d, state)
        plan = json.loads(_read(d / "plan.json", "{}"))
        if step is None:  # summary.md written but the state save was lost: finish, never stay 'running'
            ev, rv = d / "evidence.json", d / "code_review.json"
            out = _final(json.loads(ev.read_text()), json.loads(rv.read_text()), plan) \
                if ev.exists() and rv.exists() else "blocked"
            return _set(d, state, status="done", outcome=out, reason=None, step="handback", step_started=False)
        free = step in ("verify", "handback") or (step == "code_review" and not _review_due(d, state, plan))
        if not free and state["spent_usd"] >= state["budget_usd"]:
            return _pause(d, state, "budget")
        if step in ("ask", "plan_review"):  # ticket._done counts answers; the ask rules live here
            problems = ticket.validate_plan(plan)
            if problems:
                if _review_fail(d, state, problems):
                    continue
                return
            r = _ask(d, state, plan)
            if r == "pause":
                return
            if r == "replan":
                continue
            step = "plan_review"
        if step in ("implement", "verify", "code_review", "handback") and \
                json.loads(_read(d / "plan_review.json", "{}")).get("verdict") != "pass":
            return _pause(d, state, "operator")  # a failed review on disk never reaches the coder
        _set(d, state, step=step, step_started=True)
        if step == "plan":
            _plan(d, state, cfg)
        elif step == "plan_review":
            if not _plan_review(d, state, cfg):
                return
        elif step == "implement":
            reason = _implement(d, state, cfg, plan)
            if reason:
                return _handback(d, state, plan, "blocked", reason)
        elif step == "verify":
            _verify(d, state, plan)
        elif step == "code_review":
            _code_review(d, state, cfg, plan)
        elif step == "handback":
            if not _decide(d, state, plan):
                return
            continue
        _set(d, ticket.load(d), step_started=False)


def run(d: Path) -> None:
    try:
        _loop(d)
    except roles.AuthPaused as e:
        print(f"aie: paused (auth): {e}", file=sys.stderr)
        _pause(d, ticket.load(d), "auth")
    except roles.RoleError as e:  # retryable with `aie resume`
        (d / "error.txt").write_text(traceback.format_exc())
        print(f"aie: paused (operator): {e}", file=sys.stderr)
        _pause(d, ticket.load(d), "operator")
    except Exception as e:
        (d / "error.txt").write_text(traceback.format_exc())
        print(f"aie: ticket {d.name} blocked by an error, see {d / 'error.txt'}", file=sys.stderr)
        try:
            c = cost.write(d)
            spent = f"${c['total_usd']:.4f} (DeepSeek ${c['deepseek_usd']:.4f}, Claude ${c['claude_usd']:.4f})"
        except Exception:
            spent = "unknown (cost.write failed)"
        state = ticket.load(d)
        (d / "summary.md").write_text(f"# Ticket {state['id']}: blocked\n\nStopped by an error in step "
                                      f"`{state['step']}`: {type(e).__name__}: {str(e)[:300]}\n"
                                      f"Traceback in `error.txt`.\n\nSpent: {spent}\n", errors="surrogateescape")
        _set(d, state, status="done", outcome="blocked", reason=None, step_started=False)
        _bench_cleanup(d, state)


def _on_stop(d: Path):
    """SIGTERM from `aie stop`: kill the running child's process group (it has its own session, so the signal to the
    runner's group never reaches it), record stopped unless the ticket already finished, exit."""
    def handler(signum, frame):
        for pgid in (roles.CHILD, checks.CHILD):
            if pgid:
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        state = ticket.load(d)
        if state["status"] != "done":
            _set(d, state, status="done", outcome="stopped", reason=None, step_started=False)
        if checks.CONTAINER:  # killing the docker CLI leaves its check container running
            subprocess.run(["docker", "kill", checks.CONTAINER], capture_output=True)
        _bench_cleanup(d, state)
        sys.exit(0)
    return handler


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _on_stop(Path(sys.argv[1])))
    run(Path(sys.argv[1]))
