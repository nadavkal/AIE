# Why AIE asked 0 questions on 50 tasks

**Verdict: the ask threshold is too strict. Tune it next.** (Done in v0.3.0: [evidence/v33_ask.md](evidence/v33_ask.md).) On 3 of the 9 failures, AIE wrote down the exact question that mattered, answered it itself, and got it wrong. A question to the simulated reporter would likely have fixed those.

## Method
- `python -m bench.questions OUT.json` dumps, for each of the 50 scored tasks, three things side by side:
  - the cut-down ticket AIE saw;
  - the unknowns its planner listed, each with its own answer;
  - the full original issue and hints, which the simulated reporter answers from.
- Each unknown was labeled **should have asked** only when both held:
  - the full issue gives a different answer than AIE's;
  - that difference changes the fix.
- Each task also got a note for any key fact AIE never raised.
- The labels were made by Claude Sonnet subagents. I checked every flagged case against the ticket files and the official fix. Raw labels: [`evidence/v32_question_labels.json`](evidence/v32_question_labels.json).
- Limits:
  - The labels are model judgments.
  - "Would have fixed it" is a judgment, not a re-run.
  - n is small.

## Counts
- **105** unknowns, all marked `proceed`.
- **6** should have been asked:
  - 2 on tasks that resolved anyway (sklearn-14496, sklearn-25232). The hidden tests didn't tell the two answers apart.
  - 4 on failures.
- **5** tasks had a key fact in the full issue that AIE never raised (4 of them failures).

## The 9 failures

| Task | Question-related? | Note |
|---|---|---|
| django-10999 | **Yes, asked-worthy** | AIE took the ticket's regex tweak as the whole fix. The hints say the sign handling needs rework, which is what the tests check. |
| scikit-learn-25102 | **Yes, asked-worthy** | AIE listed "name and shape of the option?" and picked a `preserve_dtypes` flag. The issue proposes a `dtypes` path, which is the one the tests use. |
| pytest-10356 | **Yes, asked-worthy** | AIE listed "order of merged marks?" and picked the opposite of the issue's workaround. The MRO test fails on that order. |
| sympy-12419 | Partly | It stopped in plan review. The hints name the fix (`KroneckerDelta` in `Identity._entry`) and the symbolic result `n`. |
| astropy-14598 | Partly | The hints report a second quoting bug that AIE never raised. That second bug is part of what still fails. |
| sphinx-7985 | Partly | It stopped in plan review over paths. The hints say local-link checks may be opt-in and absolute paths are hard. |
| django-16667 | No | The test expects a fixed string that the issue doesn't give. |
| pylint-4604 | No | The tests import a constant that the issue never mentions. |
| sympy-21930 | No | The fix was incomplete. The issue was clear. |

## What to change (next release, not v3.2)
- The planner's rule asks only when "the repo cannot settle it". In the 3 clear cases, AIE treated a guess as settled because the code looked consistent with it.
- A direction to test on the tuning set: ask when an unknown picks between two behaviors the hidden tests could tell apart. Examples are an API name or shape, an order, or how much of a fix to do. Also ask when the ticket's own suggested fix might be partial.
- Cost of being wrong in the other direction: each question costs one reporter round trip. The cap is 3 per ticket.
