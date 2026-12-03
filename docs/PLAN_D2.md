# AIE D2 Implementation Plan: benchmark path → Milestone A

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** run AIE on Ambig-SWE tasks on this Mac.
- The coder runs in the task's own x86 container, and checks run in a fresh container with no network.
- The simulated reporter answers questions.
- Each task's gold patch is graded first, then AIE's last patch is graded officially.
- Ends with Milestone A: one tuning task where AIE asked the reporter a question and the result was officially graded. Plus the frozen 20-task tuning set.

**Architecture:** the product stays almost unchanged.
- **Host repo:** for each task, the bench runner copies the image's `/testbed` (a git repo at the base commit) to a host repo under `~/.aie/work/bench-repos/<instance>`. The existing snapshot, coder clone and verify clone flow then works as-is.
- **Mode branches:** only two places branch on `state["mode"] == "bench"`:
  - the coder runs in a container from the task image, with its coder dir bind-mounted at `/testbed` and the Linux Claude Code binary mounted read-only;
  - checks run in `docker run --rm --network none` with the verify dir mounted at `/testbed`.
- **The bench runner acts as the operator:**
  - `paused(answer)`: it gets reporter answers and resumes;
  - `paused(auth)`: it waits and resumes;
  - any other pause or `done`: it ends the ticket and grades the last patch.

**Tech stack:** as D1, plus Docker (linux/amd64 under emulation), `swebench==4.1.0`, `openpyxl`.

**Spec:**
- `docs/DESIGN.md` §4 (benchmark mode), §5 (benchmark row), §9
- `docs/SPECS.md` §7
- `docs/D1_LEDGER.md` ("D2 must build" list in the final review)
- `AIE/AIE_SPIKE_1_FINDINGS.md`

## Global Constraints
- **Benchmark mode never waits for the operator.** A ticket that would pause for the operator ends, and its last patch is still graded. A Claude usage limit means wait, then continue. Never switch models mid-run.
- **The coder sees only `problem_statement`.** `original_issue`, `hints_text`, `files`, `patch` and `test_patch` stay on the host and are never written into the ticket folder, the repo copy, or any container.
- **Reporter:** the Ambig-SWE FakeUser prompt, verbatim from `bench/data` (source: `interact_run_infer.py` lines 48–81, copied into `bench/reporter.py` with the MIT notice). It sees `original_issue`, `hints_text` and `files`. Cap: **3 answers**. Model: `openrouter/deepseek/deepseek-v4.1-flash-1017` via the AIE proxy. Its usage goes into the ticket's `usage.jsonl`.
- **Grading:** `swebench` 4.1.0, `--dataset_name princeton-nlp/SWE-bench_Verified --split test --namespace swebench`, timeout 1800 s, `max_workers` 2.
- **Graded patch:** the last attempt's `commit.diff` if it exists, otherwise its `patch.diff`, otherwise empty (unresolved, category `agent`).
- **Budget:** $1.00 per bench task. Parallelism: 2 tasks. At most 10 task images on disk at once.
- **Order:** the committed `bench/out/order.json` (sha `ee6d0ed8…`), walked in order. The tuning set is the first 20 tasks whose gold patch resolves. Exclusions are logged with a reason in `gold.csv`.
- **Network for benchmark containers:** default Docker network (DESIGN §5). The 9Router key never enters a container. The coder gets only the dummy token.
- **Code location:** product code in `src/aie/`, bench code in `bench/` (never imported by `src/aie`). Still exactly 3 test files. Bench code gets `__main__` self-checks, not new test files.
- **Commit trailer:** `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
1. **The coder container reaches the proxy, and nothing else holds a real credential.** Expected: the proxy is reachable at `host.docker.internal`, and the container env holds only the dummy token. Covered by the live probe in Task 1.
2. **A hidden field leaks into the ticket or a container.** Expected: grepping the ticket folder and the host repo copy for a known `original_issue` sentence and the gold-patch text finds nothing. Covered in Task 2's self-check and Task 5.
3. **A task whose gold patch fails** (network tests or an environment issue). Expected: excluded with a reason, and never scored. Covered by `gold.csv` in Task 3.
4. **The reporter is asked more than 3 times.** Expected: from the fourth question on, the canned reply "Please continue working on the task. Do NOT ask for more help." Covered by the Task 3 self-check.
5. **The usage limit is hit mid-task.** Expected: the ticket waits and resumes, and is never counted as a failure. Covered by Task 4's handling of `paused(auth)`.

---

### Task 1: Linux Claude binary, container coder, container checks (safety-critical; review follows)

**Files:**
- Create: `bench/claude_bin.py`
- Modify: `src/aie/workspace.py` (add `run_coder_container`), `src/aie/checks.py` (add `run_container`), `src/aie/pipeline.py` (the two mode branches only)

**Interfaces:**
- `bench.claude_bin.ensure(dest: Path = ~/.aie/bin/claude-linux-x64) -> Path`
  - Runs once: a `linux/amd64` `debian:bookworm-slim` container runs the official install script, then `docker cp` copies the resolved native binary out.
  - Pin and print the version, which must be ≥ 2.1.335.
- `workspace.run_coder_container(coder_dir: Path, image: str, claude_bin: Path, prompt: str, proxy_url: str, dummy: str, model: str, max_turns: int, timeout_s: int) -> dict`
  - Runs `docker run --rm -i --platform linux/amd64 -v <coder_dir>:/testbed -v <claude_bin>:/usr/local/bin/claude:ro -w /testbed -e ANTHROPIC_BASE_URL -e ANTHROPIC_AUTH_TOKEN -e ANTHROPIC_MODEL -e ANTHROPIC_SMALL_FAST_MODEL -e ANTHROPIC_DEFAULT_HAIKU_MODEL -e IS_SANDBOX=1 -e DISABLE_TELEMETRY=1 <image> claude -p --model <m> --max-turns N --output-format json --permission-mode bypassPermissions --strict-mcp-config`, with the prompt on stdin.
  - `proxy_url` uses `host.docker.internal`.
  - On timeout, it kills the container with `docker kill <name>`. Name the container `aie-<ticket>-<attempt>`.
  - Returns the parsed JSON, raising `roles.RoleError` or `roles.AuthPaused` under the same rules as `run_claude` (reuse `roles._classify`).
- `checks.run_container(wt: Path, checks: list[dict], sha: str, image: str, base: bool = False, timeout_s: int = 600) -> list[dict]`
  - Same evidence shape as `checks.run`.
  - Each check is `docker run --rm --network none --platform linux/amd64 -v <wt>:/testbed -w /testbed <image> bash -c "source /opt/miniconda3/bin/activate testbed && <cmd>"`.
  - Verify `sha` before the first check, as `checks.run` does.
- `pipeline`:
  - In `_implement`, if `state["mode"] == "bench"`, call `run_coder_container(..., image=state["bench"]["image"], claude_bin=state["bench"]["claude_bin"])`.
  - In `_verify`, if bench, call `checks.run_container` for both the head and base runs.
  - In bench mode the proxy binds so the container can reach it. Try `127.0.0.1` first; Docker Desktop forwards `host.docker.internal` to host loopback. Use `0.0.0.0` only if the probe shows that's necessary, and record which.

- [ ] **Step 1:** Implement `claude_bin.ensure`. Run it. Expected: the binary exists and `docker run --platform linux/amd64 -v bin:/c:ro debian:bookworm-slim /c --version` prints ≥ 2.1.335.
- [ ] **Step 2:** Implement `run_coder_container`, `checks.run_container` and the two pipeline branches.
- [ ] **Step 3: live probe.** Use an extracted host repo of `psf__requests-2317` (its image is already local; Task 2's `extract_repo` can be inlined temporarily).
  - (a) Proxy reachability from the container: usage lines with status 200.
  - (b) The container env has the dummy token only. `env | grep -i key` inside the container shows no 9Router key.
  - (c) The coder edits `/testbed`, and the change appears in the host coder dir.
  - (d) `checks.run_container` with `curl -m3 https://example.com` exits non-zero, and `python -c "import requests"` exits 0.

  Save the results to `docs/evidence/d2_container_probe.txt`.
- [ ] **Step 4:** `pytest -q`. Expected: still green (30).
- [ ] **Step 5:** Commit: `D2: container coder and container checks for bench mode`.

### Task 2: Bench intake (extract repo, make ticket)

**Files:**
- Modify: `bench/tasks.py`

**Interfaces:**
- `bench.tasks.task(instance_id: str) -> dict`: one row of `summ.xlsx`.
- `bench.tasks.extract_repo(instance_id: str, dest: Path) -> Path`:
  - `docker create --platform linux/amd64 <image>`, then `docker cp <cid>:/testbed <dest>`, then `docker rm`.
  - Afterwards, `rm -rf dest/.git/hooks` and check that `git -C dest rev-parse HEAD` equals the row's `base_commit`. If it doesn't, raise.
  - `dest` lives under `~/.aie/work/bench-repos/`, never under a temp dir.
- `bench.tasks.make_ticket(instance_id: str) -> Path`:
  - Calls `aie.ticket.new(problem_statement, repo, mode="bench", budget=1.0)`.
  - Then sets `state["bench"] = {"instance_id", "image", "claude_bin"}`.
  - Only `problem_statement` is written into the ticket.

- [ ] **Step 1:** Implement.
- [ ] **Step 2:** Run the `__main__` self-check on `psf__requests-2317`. Expected:
  - the ticket exists, `mode == "bench"`, `base_sha == base_commit`;
  - `grep -rF "<first 60 chars of original_issue>"` over the ticket folder and the host repo copy finds nothing;
  - the same holds for the gold-patch hunk text.
- [ ] **Step 3:** Commit: `D2: bench intake: extract /testbed, bench ticket`.

### Task 3: Reporter, gold filter, tuning set

**Files:**
- Create: `bench/reporter.py`, `bench/grade.py`, `bench/gold.py`

**Interfaces:**
- `bench.reporter.answer_pending(d: Path, row: dict, proxy_url: str, dummy: str) -> int`
  - For each unanswered entry in `questions.jsonl`, it calls DeepSeek through the proxy with the FakeUser system prompt and the conversation history kept in `d/reporter_history.json`. The history holds only Q&A, never the issue.
  - It appends `{n, text, ts}` to `answers.jsonl`.
  - After 3 answers, it replies with the canned text without calling the model.
  - Returns the number of answers written.
- `bench.grade.grade(preds: dict[str, str], run_id: str) -> dict[str, dict]`
  - Writes the predictions JSONL and runs the harness with the Global Constraints flags.
  - Parses `logs/run_evaluation/<run_id>/<model>/<id>/report.json`.
  - Returns `{id: {"resolved": bool | None, "error": str | None}}`. `None` means the harness errored, which is category `grader` or `environment`.
- `bench.grade.gold(ids: list[str], run_id: str) -> dict[str, dict]`: the same, with `-p gold`.
- `bench.gold.main(target_tune: int = 20)`
  - Walks `order.json`, pre-pulling images in batches of up to 10.
  - Grades gold for each batch and appends `instance_id, gold_resolved, reason` rows to `bench/out/gold.csv`.
  - Deletes images it no longer needs, keeping only eligible tuning tasks' images, up to the 10-image limit.
  - Stops when 20 tasks are eligible.
  - Writes `bench/out/sets.json` `{"tune": [...20], "tune_sha256": ...}`. The scored set is drawn later, on D4.

- [ ] **Step 1:** Copy the FakeUser prompt verbatim and implement the reporter. The `__main__` self-check uses a fake proxy URL and a stub HTTP server, and asks 4 questions. Expected: 3 model calls, and the 4th answer is the canned text.
- [ ] **Step 2:** Implement `grade` and `gold`. Self-check: `gold(["psf__requests-2317"])`. Expected: `resolved: False`, as the spike showed for network tests. That task is excluded with a reason.
- [ ] **Step 3:** Run `python -m bench.gold` in the background with `caffeinate`. Expected: `gold.csv` grows and `sets.json` has 20 tune IDs. Commit `gold.csv` and `sets.json` when done.
- [ ] **Step 4:** Commit: `D2: reporter, official grading, gold filter, frozen tuning set`.

### Task 4: Bench runner

**Files:**
- Create: `bench/run.py`

**Interfaces:**
- `bench.run.run_task(instance_id: str, set_name: str) -> dict`:
  1. Ensure the image.
  2. `make_ticket`.
  3. Loop: run `python -m aie.pipeline <d>` in the foreground, then read the state:
     - `paused(answer)`: start a proxy (log = `d/usage.jsonl`), call `answer_pending`, stop the proxy, loop;
     - `paused(auth)`: sleep 15 min (a usage limit), then loop. After 8 waits, end with category `auth`;
     - other `paused` or `done`: break.
  4. Pick the graded patch (Global Constraints).
  5. `grade({id: patch}, run_id=f"aie-{id}")`.
  6. Append the `results.csv` row (SPECS §7 columns).
     - `questions_asked` = lines in `questions.jsonl`.
     - Costs come from `cost.json`.
     - `failure_category`: `None` if resolved. Otherwise:
       - `auth` / `budget` from the pause reason;
       - `harness` for a gateway pause;
       - `grader` / `environment` if the harness errored;
       - `agent` otherwise.
  7. Return the row.
- `python -m bench.run --set tune [--ids a b] [--parallel 2]`: runs tasks in a 2-worker `ThreadPoolExecutor` (each worker runs its own pipeline subprocess), and frees images above the limit after grading.

- [ ] **Step 1:** Implement.
- [ ] **Step 2:** Self-check with `--ids` set to one gold-eligible tune task.
  - Expected: one `results.csv` row with `resolved` set to True or False, not None, and `wall_s` filled in.
  - This live run doubles as the integration test.
- [ ] **Step 3:** Commit: `D2: bench runner and results.csv`.

### Task 5 (gate): Milestone A

**Files:**
- Create: `docs/evidence/d2_milestone_a.md`

- [ ] **Step 1:** Pick a tune task. Prefer one where the authors' data shows interaction helped (`underspecified.csv` = 0 and `interaction.csv` = 1 for any model). Otherwise take the first tune task. Run `python -m bench.run --set tune --ids <id>`.
- [ ] **Step 2:** Expected:
  - `questions.jsonl` holds at least 1 question, and `answers.jsonl` holds the reporter's reply;
  - the official grade is recorded;
  - the leak grep from Task 2 is clean on this ticket.
  - If AIE asked nothing, run the next candidate (at most 3). Milestone A requires a recorded question.
- [ ] **Step 3:** Record the task, question, answer, grade, $, wall time and the leak-grep result in `docs/evidence/d2_milestone_a.md`. Commit: `D2 gate: Milestone A`.
- [ ] **Step 4:** Report to the operator. **The D2 gate is met only if Step 2 holds.** A resolved grade is not required. A recorded question plus an official grade is.
