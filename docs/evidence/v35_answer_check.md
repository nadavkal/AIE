# v3.5 answer check: AIE asks once more when an answer contradicts the ticket

**The rule.** When the planner re-plans with answers, it now checks each answer against the ticket and the existing tests (planner step 6). If an answer contradicts them, AIE asks one follow-up that quotes both sides. The planner marks that follow-up with `"conflict": true`.

**The cap.** Only one follow-up round is allowed, and only for conflicts. Any ask after round 2 is forced to `proceed` in code. A plain second-round ask still gets the old "no more questions" re-plan. Unit tests cover both paths.

## Targeted replay: sympy-18698 with v3.3's wrong answer
v3.3 lost this task by obeying the reporter's made-up answer: "Neither… issue says multivariate must raise `ValueError`".

**Replay setup:**
- a fresh ticket (`20261204-174831-5228`);
- v3.3's question and wrong answer pre-loaded;
- the planner re-run once, at $0.20.

**Result:** the planner raised a conflict follow-up, and `_ask` paused to ask it.

> Your answer says sqf_list(x*(x + y)) must raise ValueError because 'the issue says multivariate must raise' and 'upstream did not merge; it rejects'. But the ticket says nothing about multivariate input; it only describes inconsistent representation of factors/multiplicities. Multivariate sqf is supported and tested (test_sqfreetools.py:91-134, dmp_sqf_list). …

This is the behavior we wanted. The follow-up wasn't answered or graded; the replay stops at the pause.

## Re-run of the 6 tune2 tickets that asked in v3.3 (`bench/out/v35.csv`)

| Task | v3.3 | v3.5 | Questions | Follow-up? |
|---|---|---|---|---|
| django-16819 | pass | pass | 0 | - |
| django-14034 | pass | pass | 1 | no |
| django-16560 | pass | pass (blocked) | 2 | no |
| sphinx-9461 | pass | pass | 1 | no |
| sklearn-26194 | fail | **pass** (blocked) | 1 | no |
| sympy-18698 | fail | **pass** | 1 | no |

- 6/6 resolved, against 4/6 in v3.3. **This doesn't come from the new check:** no answer contradicted the ticket this time, so no follow-up was raised.
  - **sklearn-26194:** AIE's question recommended `np.inf` itself, and the fix used it.
  - **sympy-18698:** the reporter returned an **empty answer**, and AIE went with the ticket.
- With 6 tickets this shows behavior, not a rate.
- **Cost:** $3.54 for the re-run plus $0.20 for the replay.
- **Published files:** sha256 unchanged.
- **Docker:** clean.

## Found along the way
The simulated reporter (`bench/reporter.py`) accepts an empty model reply as an answer. In sympy-18698 the DeepSeek reporter returned "", and that went to AIE as the answer. The cause was the token limit. With `max_tokens` 800, the reasoning model spent all 800 tokens thinking and returned no text. That happened in 1 of the 16 reporter answers so far; the d4-freeze score is unaffected because it asked 0 questions.

**Fixed after v0.3.2:**
- the reporter now allows 4000 tokens;
- it retries once on an empty reply;
- if both replies are empty, it falls back to the FakeUser prompt's own "I don't have that information".

The same question, sent live, now gets a real answer. That answer again claims a `ValueError`, which the v3.5 conflict check catches.
