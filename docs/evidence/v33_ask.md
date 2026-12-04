# v3.3 ask-rule test: a check that the new rule does no harm, not a new score

The planner's step 5 now says to ask when two plausible answers lead to behavior a test could tell apart, and the ticket does not settle it. Code that merely looks consistent with a guess no longer counts as settling it. The cap is still 3 questions.

## Setup
- **tune2:** 40 new tasks (`bench/out/tune2.json`).
  - They are the first 40 unused IDs in `order.json`, after the tuning and scored sets.
  - Each one's official fix passes, per `bench/out/gold2.csv`. All 40 graded IDs passed.
- **Runs:**
  - Old prompt (v0.2.0 code, commit `940a554`) on tune2 → `bench/out/v33_old.csv`.
  - New prompt (commit `2d13880`) on tune2 and on the old 20 tuning tasks → `bench/out/v33_new.csv`.
- **Reporter:** the same simulated reporter as before. It uses the Ambig-SWE FakeUser prompt and runs on DeepSeek V4.1 Flash.
- **Published files unchanged:** the sha256 of `results.csv`, `gold.csv`, `sets.json` and `order.json` matched before and after.
- **Docker:** no AIE containers or images left.
- **Cost:** $26.23 in total ($10.57 old, $15.66 new). Wall time about 7.8 h with 2 tickets in parallel.
  - The planned budget was about $20. It ran over because the real cost was about $0.26 per ticket.
- **Restarts:** the new run was stopped once by a session restart and resumed for the 9 old tuning tasks still left. No ticket ran twice.

## Results

| | Old prompt | New prompt |
|---|---|---|
| tune2 resolved | 34/40 | 34/40 |
| Old 20 resolved | (20/20 in v3.2) | 20/20 |
| Tickets that asked | 0 | 6 of 60 |
| Questions | 0 | 7 (0.12 per ticket) |
| tune2 wrong `merge_ready` | 4 | 4 |

**tune2 flips** (with 40 tasks, ±2 is noise):

| Task | Old | New | Asked? | Why |
|---|---|---|---|---|
| django-14792 | fail | pass | no | Run-to-run variance. |
| django-15916 | fail | pass | no | Run-to-run variance. |
| sympy-18698 | pass | **fail** | yes | **Wrong reporter answer.** AIE asked whether factors of the same multiplicity should merge. The issue and hints say merge. The reporter said "neither", invented a "multivariate must raise ValueError" rule, and claimed upstream rejects it. AIE followed that, and the hidden test failed. |
| sklearn-26194 | pass | **fail** | yes | **The issue points to a different fix than the tests.** AIE offered `np.inf`, clip to 1, or document only. The reporter picked clip-to-1, which is the issue's own suggested workaround. The upstream fix and the hidden test use `np.inf`, which the issue never mentions. With no question, AIE had guessed `np.inf`. |

## Every question asked

| Task | Question (short) | Answer (short) | Result |
|---|---|---|---|
| django-16560 | Name the new parameter `violation_error_code`? Does the `fields=` path use it too? | Yes; no, for backward compatibility. | pass |
| django-16819 | Cancel AddIndex+RemoveIndex pairs only, or also fold them into CreateModel and merge with RenameIndex? | Fold all of them. | pass |
| django-14034 | When all subfields are empty, should `is_valid()` fail, or only the HTML `required` attribute change? | Validation stays True; fix the attribute only. | pass |
| sphinx-9461 | Classmethod-property as `:classmethod:` property or as plain? | Doesn't know; detection is the real problem. | pass |
| sklearn-26194 | First threshold: `inf`, clip to 1, or document only? | Clip to 1, per the issue's workaround. | fail |
| sympy-18698 | Merge the factors or keep them separate, given an existing test? | Raise ValueError (wrong). | fail |

## Ship bar (operator ruling 3)
- tune2 resolved ≥ the old prompt: 34 ≥ 34. ✅
- The old 20 stay at about 20/20: 20/20. ✅
- It asks on some tickets, under 1 per ticket on average: 0.12. ✅

**Verdict: keep the new rule.** It passes the bar. The questions are good ones: real choices that tests could tell apart, asked rarely. But this test shows no gain. Both losses came from the answers, not from the questions: one wrong reporter answer, and one issue whose suggested fix differs from the tested one.

## Next, if wanted
- **Check an answer against the ticket before acting on it.** In sympy-18698 the answer contradicted the issue's own example, and AIE obeyed anyway.
- **Reporter model.** A stronger simulated reporter would make answer quality less of a variable. Changing it breaks comparison with the d4-freeze score, so it belongs with the next published number.
