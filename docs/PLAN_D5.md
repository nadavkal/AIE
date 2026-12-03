# AIE D5 Implementation Plan: results check and launch polish (D5 + D6 merged)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `aie-oss` is ready for the operator to push on 2026-12-09:
- the D4 score has been checked to be genuine;
- every failure is explained;
- the README is written;
- no secrets or private material are in the tree or the history;
- a clean install works.

**Why the merge:** D4 finished on 12-03 with no re-runs needed, so D5's original work (re-runs, the headline) is already done. What remains of D5 is the results check. That is merged here with D6's launch polish. The push date stays 12-09, or earlier if the operator chooses.

**Operator rulings (2026-12-04):**
1. Merge D5 and D6. Keep 12-09 as the push date.
2. Repeat the tuning sanity check on all 41 resolved tasks, and add a one-line reason for each of the 9 failures.
3. Report "0 questions on 50 tasks" honestly, and point to the synthetic ask-loop test. Don't investigate further.
4. Fix self-blocking after launch. AIE stays frozen at `d4-freeze`, so the published score matches the shipped code.
5. Keep the internal docs public after a scan. Gitignore grader reports and run logs, but commit `d4_run.log` as evidence.

## Global Constraints
- **AIE is frozen.** `git diff --quiet d4-freeze -- src/aie prompts` must still succeed at the end. No change to `src/aie` or `prompts/`.
- **Spend:**
  - Results check: about $0. The only grader run is one empty-patch check, which uses Docker and no models.
  - Install test: one `aie run` on the example repo, about $0.10.
- **Never push, never create a remote.** The operator does that.
- **Never print secrets.** The 9Router key is compared against the history without being printed (`security … -w | grep -c -F -f -` style: counts only).
- **Never rewrite git history** without the operator's yes. The scan reports what it finds. The operator decides.
- **Docker:** delete any image or container as soon as its check is done. Never touch non-AIE images.
- **Commit trailer:** `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
1. **The results check could be fooled.** Expected:
   - it reads the patch that was actually graded, i.e. the final attempt's `patch.diff` for the final row;
   - it reads the grader report for that row's run_id.
2. **A secret or private path ships.** Expected: the scan covers the working tree and every commit, and reports counts only.
3. **The README overclaims.** Expected: it states the headline exactly as RESULTS.md does, and lists the same limits. That includes 0 questions, ±14 points, the baseline not being like for like, and self-blocking.

---

### Task 1: `bench/check.py`, the results check

**Files:**
- Create: `bench/check.py`
- Create: `docs/RESULTS_CHECK.md` (generated)

**What it does,** for the 50 final scored rows (reusing `bench.score.headline`'s final-row rule):

1. **Resolved rows (41):**
   - Find the graded patch in `~/.aie/tickets/<ticket>/attempt-<last>/patch.diff`.
   - Compare it with the gold patch from `bench.tasks`, using `difflib.SequenceMatcher` on the source hunks (test files excluded).
   - Record the similarity, and flag any row that is ≥ 0.95 or an exact match.
   - Read the swebench report for that row's run_id from `bench/logs/run_evaluation/…/report.json`.
   - Confirm every FAIL_TO_PASS test passed, and count PASS_TO_PASS failures.
2. **Unresolved rows (9):**
   - Print the ticket outcome, the failing FAIL_TO_PASS tests, and the last lines of `summary.md`.
   - These feed the hand-written one-line reasons (Step 3).
3. **Questions:** across all 50 `plan.json` files, count the unknowns with `decision=ask` and with `decision=proceed`. This shows whether AIE saw ambiguity and chose to go ahead, or saw none.
4. **Empty-patch control:**
   - Grade an empty patch on one scored task with `bench.grade`: pull the image, grade, then delete the image.
   - Expected: not resolved.

- [ ] **Step 1:** Implement. Add an assert self-check (`--check`): the similarity of a patch with itself is 1.0, and the test-file filter drops `tests/` hunks.
- [ ] **Step 2:** Run it. Write `docs/RESULTS_CHECK.md` with:
  - a 41-row similarity and FAIL_TO_PASS table;
  - any flags;
  - the question counts;
  - the empty-patch control result.
- [ ] **Step 3:** By hand, add one line per failure to `RESULTS_CHECK.md` ("why it failed"), using the Step 2 output and the ticket files.
- [ ] **Step 4:** Add one line to `bench/score.py`'s `write_md` linking to `RESULTS_CHECK.md`, then re-run `python -m bench.score`. The headline must be unchanged.
- [ ] **Step 5:** Commit: `D5: results check (similarity, FAIL_TO_PASS, failures, questions)`.
- **Gate:**
  - no flags at ≥ 0.95 similarity, and FAIL_TO_PASS passes on all 41;
  - the empty patch is not resolved.

  If any of these fails, stop and report to the operator before going on.

### Task 2: Repo hygiene

**Files:**
- Modify: `.gitignore`
- Commit: `bench/out/d4_run.log`, `uv.lock`

- [ ] **Step 1:** Add to `.gitignore`:
  - `bench/aie.*.json` and `bench/gold.*.json` (the swebench reports);
  - `bench/out/*.log`, with a `!bench/out/d4_run.log` exception;
  - `bench/out/.d3_todo` and `bench/out/pull_log.csv`.
- [ ] **Step 2:** `git status` shows only intended files. Commit: `D5: ignore grader reports and run logs; keep d4 log`.

### Task 3: Secret and private-material scan

**Files:**
- Create: `docs/evidence/d5_scan.md` (counts and file names only, never matched values)

- [ ] **Step 1:** Scan the working tree and the full history (`git log -p --all`) for:
  - key patterns: `sk-`, `sk-ant-`, `ghp_`, `github_pat_`, `AKIA`, `-----BEGIN`, `Bearer ` followed by a long token, `api_key=`;
  - the actual 9Router key, matched by piping the Keychain value into `grep -c -F` so that only a count prints;
  - private material: `<company>`, `/Users/`, `<username>`, `@<company domain>`, and `.env` files.
- [ ] **Step 2:** Fix what's in the working tree:
  - replace home paths in docs with `~`;
  - drop or neutralize company names, unless they are needed context.

  Commit: `D5: scrub private paths from docs`.
- [ ] **Step 3:** Record what's in the history in `d5_scan.md`. This includes the commit author email `<author email>` on all commits. Don't rewrite. It goes to the operator as a push-time decision, with these options:
  - push as-is;
  - change the author email with `git filter-repo --email-callback`;
  - publish one squashed commit.

### Task 4: README

**Files:**
- Create: `README.md`

Content, plain language, short:
1. **What AIE is.** It turns a ticket into a verified, merge-ready local git branch. It asks when a ticket is unclear. It's local-only for now; GitHub delivery comes next.
2. **Score.** Copy the headline line from RESULTS.md exactly. Under it:
   - the limits from RESULTS.md, in brief;
   - "0 questions on 50 tasks", with the reason;
   - the ask-loop evidence (`docs/evidence/d2_milestone_a.md`);
   - the self-blocking limit (AIE blocked 3 patches the grader accepted; fix planned);
   - links to RESULTS.md and RESULTS_CHECK.md.
3. **Requirements:**
   - macOS (the Seatbelt sandbox);
   - Python 3.11+;
   - Claude Code, logged in with your own Claude account;
   - 9Router for DeepSeek;
   - Docker only for the benchmark.

   No API keys.
4. **Install and first run:**
   - `pip install .`
   - the Keychain item
   - `aie run` on `examples/tiny-repo` (copy it outside a temp dir and `git init` first)
   - `aie status`
5. **Use from Claude Code:** point to `AIE.md`.
6. **How it works:** six lines covering planner, plan review, ask, coder in a sandbox, verify, review/repair, and handback, with the roles and models.
7. **Reproduce the benchmark:** `python -m bench.scored`, then `python -m bench.score`, with cost and time.
8. **License:** Apache-2.0, and see THIRD_PARTY_NOTICES.

- [ ] **Step 1:** Write it.
- [ ] **Step 2:** Check that every command in it is real (`aie --help`, module names). Commit: `D5: README`.

### Task 5: Clean install test

- [ ] **Step 1:** Run these in the scratch dir:
  - `git clone ~/repos/aie-oss`
  - a fresh venv
  - `pip install .`
  - `aie --help`
  - `pytest -q`

  Expected: 30 pass.
- [ ] **Step 2:** Follow the README's first-run steps exactly. Copy `examples/tiny-repo` to `~/aie-install-test/` (not under a temp dir), run `git init`, commit, and `aie run` the README's example ticket.
  - Expected: `done` with `merge_ready` or `needs_verification`.
  - Expected cost: about $0.10.
- [ ] **Step 3:** Fix any README step that didn't work as written. Delete `~/aie-install-test/` and the scratch clone. Record the result in `docs/evidence/d5_install.md`. Commit: `D5: clean install test`.

### Task 6 (gate): final review and handoff

- [ ] **Step 1:** Do a whole-branch review of the D5 commits against the Review Focus. Run one fix wave.
- [ ] **Step 2:** Confirm all of these:
  - `frozen()` is True;
  - `pytest` passes;
  - `bench.scored --check` and `bench.score --check` are ok;
  - no `aie-*` containers or swebench images remain.
- [ ] **Step 3:** Report to the operator:
  - the check results;
  - the scan findings, plus the author-email decision;
  - the push checklist:
    1. create an empty public GitHub repo;
    2. decide the email question;
    3. `git remote add origin …`, then `git push -u origin main --tags`.

**The D5 gate is met when RESULTS_CHECK.md, README.md, the scan and the install test are committed, and the Task 1 gate held.**
