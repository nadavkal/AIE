# AIE v4.3 Implementation Plan: three reliability fixes (approved by operator 2026-12-08; DONE 2026-12-08)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the three AIE problems the v4.2 work found that cost the most, then measure the change on Pro without touching the published 92/150.

**Why (evidence, all in `aie-oss/docs/evidence/pro_run150.md`):**
1. **Plan review ends tickets.** 21 of the 150 tasks stopped at plan review, the biggest single loss. In the Haiku A/B, 6 of 30 stopped there although the same tasks passed review in the 150 run: the verdict is not stable from run to run.
2. **Patches carry build output.**
   - flipt-e594593: `go build` left a 50 MB program in the repo, and the bench patch took it (`git diff --binary`). Code review then crashed on Claude's 10 MB input limit, on both tries.
   - webclients: about 95% of a typical patch is two 345 KB `public/assets/sandbox.js` files and `yarn.lock`, rewritten by the build, not by the coder's fix. The reviewers read all of it every round. This is the likely cause of the 4 budget stops (not proven).
3. **`aie answer` leaves a ticket stuck without saying so.** Each answer covers one question. On 2026-12-07 a ticket with 2 questions sat paused for 90 minutes after the first answer: the CLI printed only "ok".

**Code base:** `aie-oss` at `743515a` (Haiku default coder).

**Operator decisions (2026-12-08: approved as drafted, recommended options):**
1. **Plan review:** a second revision round (recommended, below), or keep one round and accept the loss.
2. **Patch rule:** the thresholds below (drop binary and generated files; stop at 2 MB), or other numbers.
3. **Measurement:** re-run only the tasks these fixes target (recommended, about $25 of Claude usage), or the full 150 again (about 20 hours, about $130).

## Design
- **A. `aie answer` says what is still pending.**
  - After saving an answer, if questions remain, print `ok, N more question(s) pending:` and each remaining question with its number.
  - The ticket still starts only when all are answered. No change to the answer format.
- **B. Plan review gets a second revision.**
  - `_review_fail` in `pipeline.py` pauses once `plan_revisions >= 1`. Raise the cap to 2 (a constant, not config).
  - The second revision gets the gaps from both failed reviews, so the planner doesn't undo the first fix.
  - The $2 ticket budget still applies, so a costly ticket stops at the budget instead.
- **C. Build output stays out of the patch.**
  - **Binary files:** never in the patch. The bench path (`container_patch`) drops `--binary` and leaves out any file git reports as binary. The local path (`extract_patch`) already does this.
  - **Generated files:** a file is left out if the plan doesn't name it and it is a lockfile (`yarn.lock`, `package-lock.json`, `pnpm-lock.yaml`) or a minified or bundled asset under `public/`, `dist/` or `build/`.
  - **Size stop:** if the patch is still over 2 MB, the ticket is blocked with a clear reason instead of crashing at code review.
  - Every left-out file is listed in `summary.md` under "Left out of the patch", so nothing disappears quietly.
- **Nothing else changes:** prompts, checks, models and budget stay the same.

## Global Constraints
- **Published results are read-only:** the Ambig-SWE files and `bench/out/pro_run150.csv`. New rows go to new `bench/out/pro_v43_*` files.
- **The 92/150 headline does not change.** Re-runs are reported as their own labelled lines.
- **Never push** and never add a remote unless the operator says so. Never print secrets.
- **Models:** Claude only through the operator's login; DeepSeek only through 9Router; never Claude through 9Router.
- **Docker:** delete each task image once graded. Keep images that were on disk before. Never touch non-AIE images.
- **Commit trailer:** `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
1. **B tunes on the test set.** The re-run tasks are the ones that failed, so any gain there is an upper bound. Expected: the report says so, and reports precision (how many `merge_ready` resolve) next to the resolve count.
2. **C drops a real change.** A fix that edits a lockfile or a bundled file on purpose would lose it. Expected: files named in the plan are always kept, and the "left out" list shows the rest.
3. **A changes when a ticket starts.** Expected: only the printout changes.

---

### Task 1: `aie answer` lists pending questions (no model spend)
**Files:** modify `src/aie/cli.py` (`cmd_answer`). Test: one case in `tests/` with 2 questions; the first answer prints the second question, and the ticket doesn't start.

- [x] **Step 1:** Implement. Run `pytest -q`.
- [x] **Step 2:** Commit: `v4.3: aie answer lists the questions still pending`.

### Task 2: second plan-review revision (no model spend)
**Files:** modify `src/aie/pipeline.py` (`_review_fail`, the revision prompt input). Test: a fake reviewer that fails twice then passes reaches the coder; one that fails 3 times pauses as `operator`, with both earlier gap lists given to the planner.

- [x] **Step 1:** Implement. Run `pytest -q`.
- [x] **Step 2:** Commit: `v4.3: plan review allows a second revision`.

### Task 3: build output out of the patch (no model spend)
**Files:** modify `src/aie/workspace.py` (`container_patch`, `extract_patch`, the junk rules) and `src/aie/pipeline.py` (size stop, "left out" list in the summary). Tests:
- a binary file, a lockfile and a bundled asset are left out and listed;
- a lockfile named in the plan is kept;
- a 3 MB text patch blocks with a reason.

- [x] **Step 1:** Implement. Run `pytest -q` and `python -m bench.pro --check`.
- [x] **Step 2:** Re-extract the saved flipt-e594593 and webclients patches from `bench/logs/pro/` with the new rules, and report before and after sizes. $0.
- [x] **Step 3:** Commit: `v4.3: binary and generated files stay out of the patch`.

### Task 4: measure on Pro (model spend; needs decision 3)
- [x] **Step 1:** Run the targeted set with the new code: the 21 plan-review stops, flipt-e594593 and the 4 webclients budget stops from the 150. That's 26 tasks, about $25 of Claude usage, about 4 hours, 2 at a time, resumable. Output: `bench/out/pro_v43_rerun.csv`.
- [x] **Step 2:** Add a section "Extra: v4.3 fixes on the tasks they target (not part of the 150 score)" to `pro_run150.md`, covering:
  - how many now reach the coder;
  - resolved, `merge_ready` and precision;
  - cost and patch sizes;
  - the caveat from Review Focus 1.
- [x] **Step 3:** Commit: `v4.3: targeted Pro re-run`. Ask the operator before pushing.

**Gate:**
- All tests and `bench.pro --check` pass.
- Every re-run ID has exactly one final row.
- No coder got network access.
- Published files are unchanged (sha256).
- Docker is clean.

Then the operator decides whether a fresh-task run (tasks 151 to 300 of the Pro order) is worth it, for a number that isn't tuned on its own failures.
