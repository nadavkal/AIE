# D3 tuning (2026-12-03)

Tuning set: 20 tasks frozen in bench/out/sets.json (first 20 gold-resolving in the committed order).

## Run 1 (AIE 01fac64 / ff500ae)
- 20/20 officially resolved; 0 questions asked; $4.45 total, median $0.19, max $0.84; median 3.9 min, max 58 min.
- AIE's own verdict: 12 merge_ready, 8 blocked although resolved. Causes: pytest missing in SymPy images, ASCII locale breaking Django runs, coder editing build/test config (correctly blocked).
- Sanity check: no AIE patch equals the gold patch (similarity 0.10–0.63); FAIL_TO_PASS tests pass in every report; empty patch grades False.
- First attempt hit Docker while the operator cleared it; 13 harness rows archived in bench/out/results_d3_dockerdown.csv, all rerun.

## Fixes (799dfe6)
- UTF-8 locale (LANG/LC_ALL=C.UTF-8, PYTHONIOENCODING) in coder and check containers.
- Planner: use the repo's own test runner (docs, CI, tox/setup, layout); don't assume pytest. Kept generic, no repo names.
- Coder: don't change build/CI/test-runner config unless the plan lists it.

## Recheck of the 8 self-blocked tasks (799dfe6)
- 8/8 still officially resolved; merge_ready 5/8 (was 0/8).
- Still blocked: sympy-19637 (bin/test/bin/doctest fail — likely pre-existing, DeprecationWarnings as errors), pytest-7236 (broad suite fails — likely pre-existing under emulation). sympy-13878 paused on the $1 budget ($1.04) but resolved.
- Known limitation (post-launch): broad regression checks are not compared against the base commit, so pre-existing failures read as new ones.

Freeze: tag `d4-freeze` on the commit that adds this file. Nothing in src/aie, prompts or bench changes during the scored run except infra re-runs.
