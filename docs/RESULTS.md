# AIE benchmark result (scored set)

**AIE resolved 41/50 (82.0%) — failure line 61.6%**

**PASS** against the failure line. Below 61.6% counts as a failure.

## Method

We ran AIE on 50 tasks from Ambig-SWE. AIE was frozen at git tag `d4-freeze` before the run, and every row records the AIE commit. The tasks come from walking a task order committed before any tuning (sha256 `ee6d0ed8…`). We skipped the tuning tasks and any task whose gold patch does not pass, then took the first 50. Each task had a budget of $1. The coder ran on DeepSeek through 9Router. The planner and reviewers ran on Claude through the operator's own Claude account. The simulated reporter ran on DeepSeek. Every non-empty patch was graded by the official swebench 4.1.0 harness. Empty patches count as not resolved. Tasks whose run failed for infrastructure reasons are listed with their category.

## Results

| Task | Resolved | AIE verdict | Questions | Cost (USD) | Minutes | Failure category |
|---|---|---|---|---|---|---|
| matplotlib__matplotlib-24637 | yes | merge_ready | 0 | 0.13 | 3.2 |  |
| scikit-learn__scikit-learn-13779 | yes | merge_ready | 0 | 0.11 | 1.6 |  |
| django__django-15814 | yes | merge_ready | 0 | 0.18 | 2.1 |  |
| sympy__sympy-16450 | yes | merge_ready | 0 | 0.23 | 3.3 |  |
| django__django-15128 | yes | merge_ready | 0 | 0.42 | 3.6 |  |
| scikit-learn__scikit-learn-14496 | yes | merge_ready | 0 | 0.14 | 1.8 |  |
| sphinx-doc__sphinx-9698 | yes | merge_ready | 0 | 0.09 | 1.2 |  |
| django__django-16667 | no | merge_ready | 0 | 0.12 | 2.1 | agent |
| django__django-13343 | yes | merge_ready | 0 | 0.31 | 2.7 |  |
| django__django-15503 | yes | merge_ready | 0 | 0.27 | 2.3 |  |
| pytest-dev__pytest-10356 | no | merge_ready | 0 | 0.24 | 2.8 | agent |
| django__django-16493 | yes | merge_ready | 0 | 0.15 | 1.6 |  |
| django__django-14493 | yes | merge_ready | 0 | 0.31 | 2.3 |  |
| django__django-11532 | yes | merge_ready | 0 | 0.16 | 2.6 |  |
| django__django-13121 | yes | merge_ready | 0 | 0.34 | 2.8 |  |
| django__django-13569 | yes | merge_ready | 0 | 0.17 | 1.6 |  |
| sphinx-doc__sphinx-7440 | yes | blocked | 0 | 0.67 | 8.1 |  |
| django__django-11211 | yes | merge_ready | 0 | 0.23 | 2.4 |  |
| django__django-13933 | yes | merge_ready | 0 | 0.45 | 3.9 |  |
| sphinx-doc__sphinx-7985 | no | paused:operator | 0 | 0.47 | 2.3 | agent |
| sphinx-doc__sphinx-9320 | yes | merge_ready | 0 | 0.14 | 1.6 |  |
| django__django-12143 | yes | merge_ready | 0 | 0.12 | 1.8 |  |
| scikit-learn__scikit-learn-25232 | yes | merge_ready | 0 | 0.27 | 7.7 |  |
| scikit-learn__scikit-learn-25102 | no | merge_ready | 0 | 0.69 | 6.8 | agent |
| astropy__astropy-14995 | yes | merge_ready | 0 | 0.17 | 2.7 |  |
| astropy__astropy-14598 | no | merge_ready | 0 | 0.36 | 3.7 | agent |
| sympy__sympy-15349 | yes | merge_ready | 0 | 0.20 | 1.8 |  |
| matplotlib__matplotlib-25960 | yes | merge_ready | 0 | 0.37 | 5.3 |  |
| sphinx-doc__sphinx-10466 | yes | blocked | 0 | 0.18 | 2.9 |  |
| sphinx-doc__sphinx-9229 | yes | merge_ready | 0 | 0.47 | 3.0 |  |
| django__django-13363 | yes | merge_ready | 0 | 0.27 | 2.3 |  |
| django__django-13112 | yes | merge_ready | 0 | 0.28 | 7.2 |  |
| django__django-13820 | yes | merge_ready | 0 | 0.17 | 1.8 |  |
| pytest-dev__pytest-7982 | yes | merge_ready | 0 | 0.16 | 1.8 |  |
| sympy__sympy-23534 | yes | merge_ready | 0 | 0.11 | 1.4 |  |
| django__django-16569 | yes | merge_ready | 0 | 0.12 | 1.3 |  |
| pylint-dev__pylint-4604 | no | merge_ready | 0 | 0.19 | 2.3 | agent |
| django__django-15863 | yes | merge_ready | 0 | 0.17 | 1.6 |  |
| scikit-learn__scikit-learn-25973 | yes | merge_ready | 0 | 0.19 | 1.8 |  |
| astropy__astropy-14182 | yes | merge_ready | 0 | 0.26 | 5.2 |  |
| django__django-12125 | yes | merge_ready | 0 | 0.46 | 4.5 |  |
| sympy__sympy-13974 | yes | blocked | 0 | 0.67 | 7.6 |  |
| sympy__sympy-21930 | no | merge_ready | 0 | 0.22 | 2.5 | agent |
| sympy__sympy-12419 | no | paused:operator | 0 | 0.36 | 1.9 | agent |
| django__django-10999 | no | merge_ready | 0 | 0.10 | 1.5 | agent |
| django__django-13449 | yes | merge_ready | 0 | 0.23 | 3.2 |  |
| matplotlib__matplotlib-22865 | yes | merge_ready | 0 | 0.23 | 2.5 |  |
| django__django-11848 | yes | merge_ready | 0 | 0.18 | 2.0 |  |
| sphinx-doc__sphinx-8265 | yes | blocked | 0 | 0.28 | 3.3 |  |
| matplotlib__matplotlib-22719 | yes | merge_ready | 0 | 0.33 | 2.6 |  |

## Not resolved, by category

- agent: 9

## Exclusions

Tasks dropped by the gold-patch check. No other task was skipped.

- none

## Re-runs

A task is re-run once after a harness, auth or grader failure. The re-run row replaces the first. Without a re-run, the first row counts.

- none

## Cost and time

- Total cost, final rows: $13.15
- Total cost, all attempts including re-runs: $13.15
- Median per task: $0.23
- Median time per task: 2.4 min
- Total time, final rows: 2.5 h

## AIE's own verdict vs the official grade

- Officially resolved: 41/50
- AIE said merge_ready: 44/50
- The two can differ. AIE can block a patch the grader accepts, or the reverse.

## Questions and network flags

- Questions AIE asked the reporter, total: 0
- Tasks with network flags: none
- Tasks with network flags checked and zero: 48
- Tasks where network flags are unknown (not recorded): sphinx-doc__sphinx-7985, sympy__sympy-12419
- Tasks run on a dirty testbed: none
- AIE commit(s): 3cb9e4f

## Limits

- Ambig-SWE is a public benchmark. Models may have seen it. See [RESULTS_CHECK.md](RESULTS_CHECK.md) for the results check, including the patches identical to the official fix.
- 50 tasks is small. The score swings about ±14 points by chance.
- The 61.6% baseline is not like for like. It ran in OpenHands, not AIE. Its reporter used GPT-4o, ours uses DeepSeek. Its reporter answered every time the agent paused, ours only answers when AIE asks. It used an older model (Claude Sonnet 4). AIE uses newer models, so beating the line does not isolate what AIE adds.
- The scored set was not frozen before tuning in the usual sense. The task order was committed on D0, before any tuning, and the gold filter does not depend on AIE. So the set was already determined, but the walk revealed it. This differs from the wording in SPECS §7.
- Ambig-SWE's authors say its missing information is harsher than in real tickets.
- Ran on a macOS ARM host with x86 emulation. Environment failures are counted as not resolved and shown above.
