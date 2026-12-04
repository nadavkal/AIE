# v3.2 re-run (regression check, not a new score)

24 tickets on v0.2.0 code (commits up to `2aef75d`), written to `bench/out/v32.csv`. The published `bench/out/results.csv` is unchanged: sha256 `b9e4a87d…a9a2`, the same before and after. Cost about $5. The run was stopped once by a session restart and resumed for the 16 tuning tasks still left. No ticket ran twice.

## The 4 scored tasks AIE blocked at d4-freeze (all resolved by the grader)

| Task | d4-freeze | v0.2.0 | Why |
|---|---|---|---|
| sphinx-10466 | blocked | needs_verification | Broad check failed before and after the change, so it's excused. |
| sphinx-7440 | blocked | needs_verification | Same. |
| sphinx-8265 | blocked | needs_verification | Same. |
| sympy-13974 | blocked | **blocked** | The broad doctest is now excused. But the planner marked a whole test file as the bug-proof check, and one test in that file crashed before and after the change. A bug-proof check must pass on the fix, so it blocks. Fixing this needs per-test result parsing, which is out of scope. |

## The 20 tuning tasks
- **Resolved:** 20/20. For the 17 tasks with a comparable earlier final row, 17/17 resolved then too.
- **Wrong `merge_ready`** (AIE said ready, grader rejected): 0.
- **Outcomes that changed:**
  - sympy-19637: blocked → needs_verification. This is the new rule: two broad checks failed on base too.
  - pytest-7236: blocked → merge_ready. The planner wrote cleaner checks this time; the new rule didn't fire.
  - scikit-learn-10844: merge_ready → **blocked**. Not caused by v3.2. The planner wrote a check that turns warnings into errors, and an environment warning at import (a numpy/scipy binary mismatch) fails it on both the patch and base. The old rules block this too. It's run-to-run planner variance.
  - sympy-13878: paused at budget both times.

## Verdict
The fix does what it should. 4 of the 5 tickets that hit "old failure in a broad check" now end `needs_verification`. Nothing new turned into `merge_ready`, and no new false merge-ready appeared. Both remaining blocks come from check quality, which is out of scope.
