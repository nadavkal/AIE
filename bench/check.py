"""Results check: is the 41/50 genuine? Run: python -m bench.check [--check]. Writes docs/RESULTS_CHECK.md."""
import argparse, difflib, json, re, subprocess
from pathlib import Path

from . import grade
from .run import _ensure_image, _free_image, _patch
from .score import ROOT, OUT, headline, write_md
from .tasks import task

TICKETS = Path.home() / ".aie" / "tickets"
LOGS = ROOT / "bench" / "logs" / "run_evaluation"


def src_hunks(patch):
    """Per-file diff blocks, test files dropped, joined in path order."""
    blocks = re.split(r"(?m)^(?=diff --git )", patch)
    keep = [b for b in blocks if b.startswith("diff --git") and not re.search(r"(^|/)(tests?|testing)(/|_)|test_|_test\.py|conftest", b.split("\n", 1)[0])]
    return "\n".join(sorted(keep))


def sim(a, b):
    return difflib.SequenceMatcher(None, src_hunks(a), src_hunks(b), autojunk=False).ratio()


def changed(patch):
    return {l for l in src_hunks(patch).splitlines() if l[:1] in "+-" and l[:3] not in ("+++", "---")}


def last_patch(tk, iid):
    """The patch that was graded: the same function bench.run used."""
    patch = _patch(TICKETS / tk, json.load(open(TICKETS / tk / "state.json")))
    stored = LOGS / f"aie-{tk}" / "aie" / iid / "patch.diff"
    assert patch.strip() == stored.read_text().strip(), f"{iid}: patch differs from the one swebench graded"
    return patch


def report(tk, iid):
    return json.loads((LOGS / f"aie-{tk}" / "aie" / iid / "report.json").read_text())[iid]


HIST = re.compile(r"git\s+(?:-C\s+\S+\s+)?(?:show|reflog|fetch|pull|rev-list|cat-file|blame|ls-remote|log\b(?!\s+(?:--oneline\s+)?-\d))|git\s+\S*\s*log\s+--all")
PLAN_KEY = {"sympy__sympy-16450": "Dummy(s.name, positive=True, **s.assumptions0)", "sphinx-doc__sphinx-9320": "is_path_or_empty"}
REASONS = {  # hand-written from the ticket files and grader reports
    "django__django-16667": "Caught OverflowError and returned the same pseudo-ISO string as ValueError; the test expects the fixed string 0-0-0.",
    "pytest-dev__pytest-10356": "Walked the MRO as planned, but test_mark_mro still fails (the MRO mark merge differs from what the test expects).",
    "sphinx-doc__sphinx-7985": "Stopped in plan review: the reviewer kept rejecting the plan (srcdir vs document-relative paths), so no code was written.",
    "scikit-learn__scikit-learn-25102": "Built the wrong feature (a preserve_dtypes option on set_output); the tests need dtype preservation to flow through _validate_data.",
    "astropy__astropy-14598": "Removed the double unescape in _split but missed the regex end anchor, so the long quoted value still does not round-trip.",
    "pylint-dev__pylint-4604": "The fix is fine in spirit, but the tests import IS_PYPY from pylint.constants, which the ticket never mentions; the whole test module failed to import.",
    "sympy__sympy-21930": "Wrapped the Bd and Fd LaTeX in braces but left the generic second-quantization operator unchanged, which test_Tensors checks.",
    "sympy__sympy-12419": "Stopped in plan review: the reviewer flagged an undefined i, j in the planned test and the run paused before any code was written.",
    "django__django-10999": "Only widened the hours lookahead; the official fix splits out a sign group, so test_negative and the postgres-format test still fail.",
}


def scan_history(tk):
    hits = []
    for f in (TICKETS / tk / "coder_transcript").rglob("*.jsonl"):
        for l in f.read_text(errors="replace").splitlines():
            for m in re.finditer(r'"command":\s*"((?:[^"\\]|\\.)*)"', l):
                if HIST.search(m.group(1)):
                    hits.append(m.group(1)[:100])
    return hits


def questions(tk):
    u = json.load(open(TICKETS / tk / "plan.json")).get("unknowns", [])
    return {d: sum(1 for x in u if x.get("decision") == d) for d in ("ask", "proceed")}


def empty_control(iid):
    """Run the real harness (not grade.grade, which short-circuits empty patches) on an empty patch."""
    f = OUT / "preds-d5-empty.jsonl"
    f.write_text(json.dumps({"instance_id": iid, "model_name_or_path": "aie", "model_patch": ""}) + "\n")
    _ensure_image(iid)
    try:
        r = grade._run([iid], "d5-empty", f, "aie")[iid]
    finally:
        _free_image(iid)
        subprocess.run(["docker", "rmi", "-f", f"swebench/sweb.eval.x86_64.{iid.replace('__', '_1776_')}:latest"], capture_output=True)
    return r, grade.grade({iid: ""}, "d5-empty-short")[iid]


HIST_NOTE = ("The hits are benign (checked by hand against the transcripts): "
             "sphinx-7440 `a3d5cb006` is the coder's own commit from the run (author SWE-bench, 2026-12-03) and `b251ee32a` is the image's base; "
             "sphinx-8265 `57e0f1e50` is the coder's own commit and `eea131b00` the base (it ran `git diff eea131b00 HEAD` and a worktree at the base to compare test failures); "
             "django-13112 `git show HEAD` is the coder's own commit and its `git log -S` returned only commits older than the base; "
             "sphinx-10466 and sympy-13974 only ran `git show HEAD` / `HEAD~1:<file>` (own commit and base); "
             "django-16667 matched only because a garbled `git log --oneline -1` after its own commit. "
             "Checked directly on one image (sphinx-9320): no commit, tag or unreachable object outside the base's history, and one reflog entry, so no future fix exists to look up there.")


def near_section(h, near, fin):
    n = lambda x: re.sub(r"\s+", "", x)
    L = [f"## Patches identical to the official fix ({len(near)})\n",
         "Code-identical means the sets of added and removed source lines (tests excluded) are equal to the gold patch's. The ratio is information only.\n",
         "| Task | Ratio | Changed lines | Planner's plan.md names the fix before any code |", "|---|---|---|---|"]
    for i, tk, s, ident in near:
        pm = n((TICKETS / tk / "plan.md").read_text())
        key = PLAN_KEY.get(i)
        gold = [l[1:] for l in src_hunks(task(i)["patch"]).splitlines() if l[:1] == "+" and l[:3] != "+++" and l[1:].strip()]
        ok = n(key) in pm if key else all(n(g) in pm for g in gold)
        L.append(f"| {i} | {s:.3f} | {len(changed(task(i)['patch']))} | {'yes' if ok else 'no'} |")
    scanned = hits = 0
    for i in h["ids"]:
        tk = fin[i]["ticket"]
        if (TICKETS / tk / "coder_transcript").exists():
            scanned += 1
            hits += len(scan_history(tk))
    L += ["", "Most of these are 1-3 line fixes where any correct fix looks the same. "
          "Some fixes may come from the planner model remembering upstream fixes to these public repos. "
          "We can't tell memory from obviousness, so we don't adjust the score. "
          "The 61.6% baseline model has the same exposure.", "",
          "## Git history scan\n",
          f"{scanned} of 50 final coder transcripts scanned for git log/show/reflog/fetch/pull/rev-list/cat-file/blame/ls-remote commands "
          f"(plain `git log -N` on the coder's own HEAD is expected). Commands flagged: {hits}. (The 2 paused tasks never ran a coder.) {HIST_NOTE}", ""]
    return L


def run():
    h = headline(OUT / "results.csv", OUT / "sets.json")
    fin, rows, sims, flags, near, bad, q, out = h["final"], [], [], [], [], [], {"ask": 0, "proceed": 0}, []
    out.append("# Results check\n\nIs the 41/50 genuine? Generated by `python -m bench.check`.\n")
    for i in h["ids"]:
        r, tk = fin[i], fin[i]["ticket"]
        for k, v in questions(tk).items():
            q[k] += v
        if r["resolved"] != "True":
            continue
        assert report(tk, i)["resolved"] is True, f"{i}: results.csv says resolved, grader report disagrees"
        s = sim(last_patch(tk, i), task(i)["patch"])
        sims.append(s)
        ts = report(tk, i)["tests_status"]
        f2p, p2p = ts["FAIL_TO_PASS"], ts["PASS_TO_PASS"]
        ok = not f2p["failure"] and len(f2p["success"]) == len(json.loads(task(i)["FAIL_TO_PASS"]))
        ident = changed(last_patch(tk, i)) == changed(task(i)["patch"])
        if s >= 0.95 or ident:
            flags.append(f"{i} similarity {s:.3f}")
            near.append((i, tk, s, ident))
        if not ok:
            bad.append(i)
        rows.append(f"| {i} | {s:.3f}{' (flag)' if s >= 0.95 or ident else ''} | {'yes' if ident else 'no'} | {len(f2p['success'])}/{len(f2p['success']) + len(f2p['failure'])} | {len(p2p['failure'])} |")
    out += [f"## Resolved rows ({len(rows)})\n", "Similarity = difflib ratio of source hunks (tests excluded) vs the gold patch.\n",
            "| Task | Similarity | Code-identical | FAIL_TO_PASS passed | PASS_TO_PASS failures |", "|---|---|---|---|---|", *rows, "",
            f"Similarity min {min(sims):.3f}, max {max(sims):.3f}. Flags (>= 0.95 or code-identical): {len(flags)}. "
            f"Rows with a FAIL_TO_PASS not passing: {', '.join(bad) or 'none'}.\n"]
    out.append("## Unresolved rows\n")
    for i in h["ids"]:
        r, tk = fin[i], fin[i]["ticket"]
        if r["resolved"] == "True":
            continue
        try:
            rep = report(tk, i)
        except FileNotFoundError:  # paused before any patch: nothing was graded
            rep = None
        assert rep is None or rep["resolved"] is False, f"{i}: results.csv says not resolved, grader report disagrees"
        fl = rep["tests_status"]["FAIL_TO_PASS"]["failure"] if rep else ["no report"]
        out.append(f"- {i} ({tk}): outcome `{r['aie_outcome']}`; failing F2P: {len(fl)} ({fl[0]}{', ...' if len(fl) > 1 else ''})")
        out.append(f"  - Why it failed (hand-written): {REASONS.get(i, "(no hand-written reason yet)")}")
    out += ["", "## Questions in plan.json unknowns (all 50)\n", f"- decision=ask: {q['ask']}", f"- decision=proceed: {q['proceed']}", ""]
    out += near_section(h, near, fin)
    ctl = empty_control(h["ids"][0])
    out += ["## Empty-patch control\n", f"Task {h['ids'][0]}, empty patch through the swebench harness: no report written, so not resolved (resolved={ctl[0]['resolved']}). Through grade.grade: resolved={ctl[1]['resolved']}.", ""]
    (ROOT / "docs" / "RESULTS_CHECK.md").write_text("\n".join(out))
    print("min/max sim", min(sims), max(sims), "flags", flags, "bad", bad, "q", q, "empty", ctl)
    return not bad and ctl[0]["resolved"] is not True and ctl[1]["resolved"] is False


def check():
    p = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n+x\n"
    t = "diff --git a/tests/test_a.py b/tests/test_a.py\n+y\n"
    assert sim(p, p) == 1.0 and src_hunks(p + t) == src_hunks(p) and "tests/" not in src_hunks(p + t)
    print("check OK")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--check", action="store_true")
    if ap.parse_args().check:
        check()
    else:
        raise SystemExit(0 if run() else "GATE FAILED")
