# AIE D4 Implementation Plan: scored run of 50 tasks

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** an unattended overnight run on this Mac that produces the launch headline: AIE's official resolve rate on 50 scored Ambig-SWE tasks, against the 61.6% failure line, with every exclusion and re-run listed.

**Architecture:** one new bench module, `bench/scored.py`. It walks the committed order after the tuning tasks. For each task, in one pass:
1. pull the image;
2. grade the gold patch with a fresh `run_id`;
3. if the gold patch resolves, run AIE with the existing `run.run_task` (set `scored`);
4. delete the image.

It stops once 50 eligible tasks have a final row. A second small module, `bench/score.py`, computes the headline and writes `docs/RESULTS.md`. AIE itself (`src/aie`, `prompts/`) does not change: it stays frozen at tag `d4-freeze`.

**Spec:**
- `docs/PLAN_D2.md` (Global Constraints)
- `docs/D2_LEDGER.md` ("Ruling (scoring rules" and the review's "Is results.csv safe for the headline" section)
- `docs/D3_TUNING.md`
- PRD §7 (`AIE/AIE_PRD_v3.0.md`)

## Global Constraints
- **AIE is frozen.** Before every task, `bench/scored.py` refuses to start unless `git diff --quiet d4-freeze -- src/aie prompts` succeeds. `results.csv` records `aie_commit`.
- **Scored set:**
  - Walk `bench/out/order.json` (sha `ee6d0ed8…`) in order, skipping every ID already in `bench/out/gold.csv` (the tuning walk).
  - A task is eligible when its gold patch resolves.
  - Gold harness errors are retried once with a fresh `run_id` before the task is excluded.
  - Exclusions go to `gold.csv` with a reason.
  - The first 50 eligible tasks are the scored set. No task is ever skipped for any other reason.
  - The set is written to `sets.json` under `"scored"`, with its sha, once 50 are eligible.
- **Why the scored set is fixed before the run:** the order was committed on D0, before any tuning, and the gold filter does not depend on AIE. So the scored set was already determined. It just isn't known until the walk reaches it. *(This deviates from SPECS §7's "frozen before tuning" wording, and is recorded in RESULTS.md.)*
- **Per-task run** uses the existing `bench.run.run_task(iid, "scored")`: budget $1.00, 2 workers, the re-run rule (harness/auth/grader rows re-run once, `rerun_of` set), image deleted after the task.
- **Headline:**
  - Denominator: exactly the 50 scored IDs.
  - One final row per ID: the re-run row if one exists, else the first row.
  - `resolved == "True"` counts as resolved. `False` or empty counts as not resolved, so harness failures that survive the re-run count against AIE.
  - Failure line: 61.6%.
- **Resumable:** restarting `bench/scored.py` continues where it stopped. It skips IDs that already have a gold row, and IDs that already have a final scored row.
- **Unattended:** run with `nohup caffeinate -i`, logging to `bench/out/d4_run.log`. Never wait on the operator. Auth pauses wait up to 2 h per task (existing).
- **Disk:** delete every image as soon as its task is done (operator rule). Never touch non-swebench images.
- **Commit trailer:** `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
1. **The scored walk reuses or skips a task incorrectly.** Expected: the scored IDs are exactly the first 50 gold-resolving IDs after the tuning walk's last ID, in order. Covered by the self-check in Task 1.
2. **AIE code changed after the freeze.** Expected: the run refuses to start. Covered by the freeze-guard self-check in Task 1.
3. **A crash mid-run.** Expected: a restart neither duplicates rows nor re-pays finished tasks. Covered by the resume self-check in Task 1.
4. **Headline math.** Expected: a fixed denominator of 50, re-run rows replacing their originals, and missing rows counting as not resolved. Covered by `score.py`'s self-check on synthetic rows in Task 2.
5. **Leftover containers or images after the run.** Expected: none. Covered by the final cleanup step in Task 3.

---

### Task 1: `bench/scored.py`, the gold-then-AIE walk

**Files:**
- Create: `bench/scored.py`

**Interfaces:**
- Consumes:
  - `bench.grade.gold(ids, run_id) -> {id: {"resolved", "error"}}`
  - `bench.run.run_task(iid, set_name, rerun_of="") -> row`, plus its re-run handling in `bench.run.main` (reuse it, don't copy it)
  - `bench.run._ensure_image`, `bench.run._free_image`
- Produces:
  - `bench.scored.frozen() -> bool`: the git diff guard above.
  - `bench.scored.candidates() -> list[str]`: order IDs not yet in `gold.csv`, in order.
  - `bench.scored.main(target=50, parallel=2)`. Its loop:
    1. Take the next 2 candidates.
    2. Pull them.
    3. Gold-grade both in one `gold()` call, retrying `None` results once.
    4. Append the `gold.csv` rows.
    5. Pass the eligible ones to `run_task(iid, "scored")` in a 2-worker pool, with a re-run for harness/auth/grader rows.
    6. Delete the images.
    7. Stop when 50 scored IDs have a final row; then write `sets.json["scored"]` and its sha.

- [ ] **Step 1:** Implement.
- [ ] **Step 2:** `__main__ --check` self-check with no Docker and no spend:
  - `candidates()` on the real `gold.csv` starts at the first order ID after the tuning walk;
  - `frozen()` is True at HEAD, and False after a throwaway edit to `prompts/coder.md` (restore it afterwards);
  - with a fake `gold.csv` and `results.csv` in a temp dir, a restart skips done IDs.
- [ ] **Step 3:** Commit: `D4: scored walk (gold-then-AIE, resumable, freeze-guarded)`.

### Task 2: `bench/score.py`, headline and RESULTS.md

**Files:**
- Create: `bench/score.py`

**Interfaces:**
- `bench.score.headline(results_csv: Path, sets_json: Path) -> dict`: returns `{n: 50, resolved: k, rate, failure_line: 0.616, passed: bool, by_category: {...}, reruns: [...], exclusions: [...], cost_total, cost_median, wall_median_s, merge_ready, questions_asked_total, net_flags_nonzero: [...], aie_commits: set}`.
- `bench.score.write_md(h, path=docs/RESULTS.md)`: a plain-language page covering:
  - the headline line ("AIE resolved k/50 (x%) — failure line 61.6%");
  - a table of all 50 final rows;
  - exclusions with reasons;
  - re-runs;
  - cost and time;
  - known limits: contamination, a public benchmark, ±14 points on 50 tasks, the comparability gaps from PRD §7, and the scored-set wording deviation.

- [ ] **Step 1:** Implement.
- [ ] **Step 2:** `__main__ --check` on synthetic rows: 50 IDs; one harness row with a resolved re-run counts as resolved; one ID with no row counts as not resolved; the rate is exactly k/50.
- [ ] **Step 3:** Run it on the tuning rows in report-only mode (`--set tune`, n=20) to check the page renders. Don't commit that output.
- [ ] **Step 4:** Commit: `D4: headline and RESULTS.md`.

### Task 3 (gate): launch, monitor, finish

- [ ] **Step 1:** Confirm `frozen()` is True and no swebench images or `aie-*` containers exist. Then launch: `nohup caffeinate -i .venv/bin/python -m bench.scored > bench/out/d4_run.log 2>&1 &`.
- [ ] **Step 2:** Check progress at long intervals (not polling). Restart with the same command if the process dies.
- [ ] **Step 3:** When done:
  - run `python -m bench.score`;
  - delete any leftover `aie-*` containers and swebench images;
  - commit `gold.csv`, `sets.json`, `results.csv` and `docs/RESULTS.md` with message `D4: scored run results`.
- [ ] **Step 4:** Report the headline, exclusions, re-runs and limits to the operator. **The D4 gate is met when 50 scored IDs have final rows and RESULTS.md exists**, whatever the rate.
