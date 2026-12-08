from aie.pipeline import _final, _regression_reruns

PLAN = {"checks": [{"cmd": "t1", "proves": "bug", "fails_on_base": True},
                   {"cmd": "broad", "proves": "no regression"}]}


def ev(cmd, exit, base=False, **kw):
    return {"sha": "b" if base else "s", "cmd": cmd, "exit": exit, "tail": "", "base": base, **kw}


def test_final_regression_rules():
    good = [ev("t1", 0), ev("t1", 1, base=True)]
    assert _final(good + [ev("broad", 0)], {}, PLAN) == "merge_ready"
    # broad fails on the commit and on base: an old failure, not proven clean
    assert _final(good + [ev("broad", 1), ev("broad", 1, base=True, regression=True)], {}, PLAN) == "needs_verification"
    # broad fails on the commit but passed on base: the change broke it
    assert _final(good + [ev("broad", 1), ev("broad", 0, base=True, regression=True)], {}, PLAN) == "blocked"
    # broad base run couldn't run: no proof it failed before
    assert _final(good + [ev("broad", 1), ev("broad", 126, base=True, regression=True)], {}, PLAN) == "blocked"
    # the bug check passing on base still proves nothing
    assert _final([ev("t1", 0), ev("t1", 0, base=True), ev("broad", 0)], {}, PLAN) == "blocked"
    # an old broad failure never excuses a failing bug check or a failed review
    old = [ev("broad", 1), ev("broad", 1, base=True, regression=True)]
    assert _final([ev("t1", 1), ev("t1", 1, base=True)] + old, {}, PLAN) == "blocked"
    assert _final(good + old, {"verdict": "fail"}, PLAN) == "blocked"


NEW = "--- /dev/null\n+++ b/tests/test_new.py\n@@ -0,0 +1 @@\n+x\n"
EDIT = "--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1 +1,2 @@\n x\n+y\n"


def test_regression_reruns():
    cmds = lambda plan, evidence, diff="": [c["cmd"] for c in _regression_reruns(plan, evidence, diff)]
    assert cmds(PLAN, [ev("t1", 0), ev("broad", 0)]) == []
    assert cmds(PLAN, [ev("t1", 0), ev("broad", 1)], EDIT) == ["broad"]  # never the fails_on_base check
    assert cmds(PLAN, [ev("t1", 0), ev("broad", 127)]) == []  # couldn't run on the commit
    plan = {"checks": [{"cmd": "pytest tests/test_new.py tests/test_x.py", "proves": "x"}]}
    failed = [ev("pytest tests/test_new.py tests/test_x.py", 1)]
    assert cmds(plan, failed, EDIT) == ["pytest tests/test_new.py tests/test_x.py"]
    assert cmds(plan, failed, NEW + EDIT) == []  # names a file the patch creates: missing on base, proves nothing


TSC_OUT = """src/a.ts(10,5): error TS2345: Argument of type 'x' is not assignable.
\x1b[96msrc/b.ts\x1b[0m:3:1 - error TS2304: Cannot find name 'y'.
/repo/src/c.js
  12:5  error  'z' is not defined  no-undef
   4:1  warning  Unexpected console  no-console
"""


def test_diagnostics_ignore_positions():
    from aie.checks import diagnostics
    assert diagnostics(TSC_OUT) == ["src/a.ts TS2345 Argument of type 'x' is not assignable.",
                                    "src/b.ts TS2304 Cannot find name 'y'.", "/repo/src/c.js 'z' is not defined no-undef"]
    assert diagnostics(TSC_OUT.replace("(10,5)", "(11,5)")) == diagnostics(TSC_OUT)  # lines shifted: same errors
    assert diagnostics("FAIL test/x.test.ts\nError: expect(received)") == []


def test_no_new_errors_is_a_note_only():
    from aie.pipeline import _no_new_errors
    plan = {"checks": [{"cmd": "t1", "proves": "bug", "fails_on_base": True},
                       {"cmd": "yarn tsc --noEmit", "proves": "no type errors"}]}
    good = [ev("t1", 0), ev("t1", 1, base=True)]
    old, extra = ["a.ts TS1 x"], ["a.ts TS1 x", "b.ts TS2 y"]
    tsc = lambda exit, errs, **kw: ev("yarn tsc --noEmit", exit, errors=errs, **kw)
    marked = lambda evid: [e["cmd"] for e in _no_new_errors(evid) if e.get("no_new_errors")]
    same = good + [tsc(2, old), tsc(2, old, base=True, regression=True)]
    assert marked(same) == ["yarn tsc --noEmit"]
    assert _final(_no_new_errors(same), {}, plan) == "needs_verification"  # still not merge_ready
    assert marked(good + [tsc(2, old), tsc(2, extra, base=True, regression=True)])  # the change fixed an error
    # a new error, a different exit (out of memory), or nothing parsed: no mark
    for commit, exit in ((extra, 2), (old, 134), ([], 2)):
        assert not marked(good + [tsc(exit, commit), tsc(2, old, base=True, regression=True)])
    # never a test runner, even when the same type error shows in its output
    assert not marked(good + [ev("yarn jest", 1, errors=old), ev("yarn jest", 1, errors=old, base=True, regression=True)])
