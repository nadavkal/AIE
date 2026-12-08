# AIE High-Level Plan v3.1 (approved by operator 2026-12-03)

**Date:** 2026-12-03 | **Implements:** `AIE_PRD_v3.0.md`, `AIE_DESIGN_v3.1.md`, `AIE_SPECS_v3.1.md` | **Replaces:** `AIE_HIGH_LEVEL_PLAN_v2.4.md` (kept as history)

## Fixed points [decided]
- **Launch is 2026-12-09.** The operator pushes `aie-oss` to a new public GitHub repo. The README shows the score and its limits.
- **No GitHub delivery at launch.** It comes right after.
- **The Mac stays awake and plugged in overnight** on days 3–5, kept awake with `caffeinate`.
- **Who builds:** this session builds, using fresh subagents. DeepSeek workers handle routine files. The proxy, sandbox and checks get a stronger model plus a review.

## Day by day

| Day | Build | Proof at end of day (the gate) |
|---|---|---|
| **D0 (12-03, rest of day)** | Create the local repo `~/repos/aie-oss`. Write `bench/tasks.py` and commit `order.json` (seed 20261203). Start pre-pulling the first 10 images in the background. | `order.json` committed with its sha256; pulls running. |
| **D1 (12-04)** | Product core: ticket folder and `state.json`, CLI, Claude role calls, proxy, worktree + sandbox coder, check runner, pipeline. | **One real local ticket goes end to end:** a tiny change in a small Python repo, from plan to `merge_ready`, with evidence and $. |
| **D2 (12-05)** | Benchmark path: coder in the task container, reporter, gold filter, grading, `results.csv`. Gold-filter the tuning set. | **Milestone A:** one Ambig-SWE ticket through AIE, with a question to the reporter recorded, graded officially. |
| **D3 (12-06)** | Run the 20 tuning tasks; fix prompts and flow from what fails. Then Milestone B: a small feature in a local open-source Python repo, plus one review comment from you via `aie revise`. | Tuning resolve rate known. **Milestone B passed.** The `AIE.md` instructions for Claude Code are written. |
| **D4 (12-07)** | **Freeze AIE:** tag the commit and commit `sets.json`. Start the scored run, 2 at a time, overnight. For each task: pull → gold grade → if eligible, AIE run → grade → delete. It continues until 50 eligible tasks are graded. | Scored run is running; first rows are in `results.csv`. |
| **D5 (12-08)** | The scored run finishes. Re-run only tasks that failed for infra reasons (environment, harness, auth), at most once each, and record it. Analyze failures by category. | Headline: resolved / 50 against 61.6%, with every exclusion and re-run listed. |
| **D6 (12-09)** | README (install, use, score, limits), LICENSE plus third-party notices, secret and private-material scan, and a clean install test on the Mac. | Repo ready. **The operator reviews and pushes.** |

## Decision gates

The operator decides at each gate. The assistant only reports.
- **End of D2, if Milestone A fails for mechanical reasons:** cut scope. Drop Milestone B before cutting anything from the benchmark.
- **End of D3, if the tuning rate is far below 61.6%:** choose between (a) one more tuning day, which compresses D4–D5, and (b) freezing anyway and launching with an honest score.
- **D5, if the scored run won't finish by end of day:** report the partial count with a clear label, or delay launch. Never stop early because the numbers look good.

## Rules for the whole build [decided earlier]
- A real end-to-end run comes before tests. Only the 3 targeted tests from Specs §12 get written.
- After AIE is frozen on D4, nothing changes in the scored run except the infra re-runs. **[proposed]**
- Spending: DeepSeek through 9Router only, and Claude through your login only. There is no separate dollar cap beyond each ticket's budget. Benchmark spend is expected to total a few dollars. **[proposed]**
- Nothing public happens until you push.

## Biggest risk
**Image downloads.** One took about 19 minutes. The scored run needs about 60 or more. Shared layers between tasks from the same repo should help, especially Django, which has 231 of the 500 tasks.
- The D0 pre-pull measures real throughput early.
- If downloads are too slow, the D3 gate is where we decide. Starting downloads earlier is fine. Running AIE on scored tasks before the freeze is not.
