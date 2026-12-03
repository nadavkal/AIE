# AIE D0–D1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a new local repo `~/repos/aie-oss`. It contains a committed Ambig-SWE task order, image pre-pulling that runs in the background, and an `aie` CLI that takes one real local ticket to `merge_ready` with evidence and estimated $.

**Architecture:** a stdlib-only Python package.
- A detached runner moves one ticket folder (`state.json` plus one output file per step) through plan → ask → plan review → implement → verify → (code review) → repair → handback.
- Claude roles run as `claude -p` on the host with read-only tools.
- The coder is Claude Code on DeepSeek, working in a git worktree under Claude Code's sandbox. It reaches DeepSeek through a ~40-line local proxy that holds the 9Router key.

**Tech stack:** Python ≥3.11 (stdlib: `argparse`, `json`, `subprocess`, `http.server`, `tomllib`, `urllib`), git, Claude Code CLI ≥2.1.335, macOS `sandbox-exec` for checks, and `pytest` for the 3 tests. The benchmark also uses `openpyxl` and `swebench==4.1.0`.

**Spec:**
- `AIE/AIE_DESIGN_v3.1.md`
- `AIE/AIE_SPECS_v3.1.md`
- `AIE/AIE_HIGH_LEVEL_PLAN_v3.1.md` (rows D0, D1)
- `AIE/AIE_SPIKE_1_FINDINGS.md`

## Global Constraints
- All product code lives under `~/repos/aie-oss`. It never imports from `~/repos/aie/experiments`. Nothing is pushed: no remote.
- Model routes: Claude only through `claude` with the operator's own login. DeepSeek only through the AIE proxy to 9Router. **Never Claude via 9Router.** No API keys.
- 9Router key: read from macOS Keychain item `9router-local-client-key` by the proxy only. Never logged, printed, written to disk, or passed to a coder.
- DeepSeek model ID: `openrouter/deepseek/deepseek-v4.1-flash-1017`. Allowed proxy prefix: `openrouter/deepseek/`.
- DeepSeek price, in microdollars per million tokens: input 20000, output 200000, cache_read 1000, cache_write 0.
- Claude models: planner `claude-opus-5-5`; reviewers `claude-sonnet-5-5`.
- Budgets: local $2.00, bench $1.00. Coder limits: 60 turns and 20 minutes per attempt.
- Ticket ID format is `YYYYMMDD-HHMMSS-<4 hex>`. The ticket root is `~/.aie/tickets/`; worktrees go in `~/.aie/work/`.
- Product code is stdlib only. Exactly 3 test files exist: `test_proxy.py`, `test_resume.py`, `test_checks.py`.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
1. **The coder edits files outside the worktree, or reaches the internet.** Expected: blocked. Covered by the sandbox settings in Task 7. The E2E in Task 11 includes a probe.
2. **The runner crashes mid-implement and is resumed.** Expected: plan and review are not re-paid, and implement re-runs. Covered by `test_resume.py` (Task 3).
3. **Claude login expired or usage limit hit.** Expected: `paused(auth)`, never a failure. Covered by `test_roles_auth` in Task 6. That's a fourth test, kept inside `test_resume.py` to hold the three-file rule.
4. **The planner's JSON is missing, malformed, or has no check.** Expected: it counts as a failed plan review and is never silently accepted. Covered by `test_plan_validation` in `test_resume.py`.
5. **A check passes on the base commit for a bug ticket** (it doesn't actually test the bug). Expected: the outcome is `needs_verification`, not `merge_ready`. Covered by `test_checks.py::test_base_must_fail`.

---

### Task 1 (D0): Repo, task order, order file

**Files:**
- Create: `~/repos/aie-oss/{pyproject.toml, LICENSE, THIRD_PARTY_NOTICES, .gitignore}`, `bench/tasks.py`, `bench/data/summ.xlsx`, `bench/out/order.json`

**Interfaces:**
- Produces: `bench.tasks.load_tasks(path="bench/data/summ.xlsx") -> list[dict]` (keys as in the xlsx header); `bench.tasks.make_order(ids: list[str], seed: int = 20261203) -> list[str]`.

- [ ] **Step 1:** `git init ~/repos/aie-oss`.
  - `pyproject.toml`: name `aie`, `requires-python = ">=3.11"`, script `aie = "aie.cli:main"`, optional extra `bench = ["openpyxl", "swebench==4.1.0"]`.
  - `LICENSE`: Apache-2.0 full text.
  - `THIRD_PARTY_NOTICES`: Spec Kit (MIT, GitHub Inc.) and Ambig-SWE / InteractiveSWEAgents (MIT), with the copyright lines from their LICENSE files.
  - `.gitignore`: `__pycache__/`, `.venv/`, `bench/logs/`.
- [ ] **Step 2:** Copy `summ.xlsx` from the spike scratchpad (`.../scratchpad/isa/summ.xlsx`) to `bench/data/`.
- [ ] **Step 3:** Implement `load_tasks` with openpyxl `read_only`, and `make_order` with `random.Random(seed).shuffle` on `sorted(ids)`.
- [ ] **Step 4:** Run `python -m bench.tasks`. It writes `bench/out/order.json` as `{"seed": 20261203, "ids": [...500], "sha256": <sha256 of "\n".join(ids)>}`. Expected: 500 unique IDs. Running it twice gives an identical sha.
- [ ] **Step 5:** Commit: `D0: repo skeleton, licenses, committed Ambig-SWE order`.

### Task 2 (D0): Background image pre-pull

**Files:**
- Create: `bench/images.py`

**Interfaces:**
- Consumes: `bench/out/order.json`
- Produces: `bench.images.image_name(instance_id: str) -> str`; `bench.images.prefetch(ids: list[str], max_on_disk: int = 10) -> None`

- [ ] **Step 1:** Implement `image_name`. Assert inline in a `__main__` self-check: `image_name("psf__requests-2317") == "swebench/sweb.eval.x86_64.psf_1776_requests-2317:latest"`.
- [ ] **Step 2:** Implement `prefetch`.
  - It runs `docker pull --platform linux/amd64` in order and skips images already present.
  - It stops when `max_on_disk` swebench images are local.
  - It logs each pull's start, end and seconds to `bench/out/pull_log.csv`. This measures the real throughput the D3 gate needs.
- [ ] **Step 3:** Start it in the background: `nohup caffeinate -i python -m bench.images > bench/out/pull.out 2>&1 &`. Expected: the first row appears in `pull_log.csv`.
- [ ] **Step 4:** Commit: `D0: image prefetch with throughput log`.

### Task 3 (D1): Ticket folder, state, resume, config

**Files:**
- Create: `src/aie/__init__.py`, `src/aie/ticket.py`, `src/aie/config.py`, `tests/test_resume.py`

**Interfaces:**
- Produces:
  - `ticket.new(task_text: str, repo: str, mode: str = "local", budget: float | None = None) -> Path`. It writes `ticket.md` and `state.json` as Specs §2 defines, and sets `base_sha` to the repo's HEAD.
  - `ticket.load(d: Path) -> dict`; `ticket.save(d: Path, state: dict) -> None` (atomic: temp file + `os.replace`).
  - `ticket.STEPS = ["plan", "ask", "plan_review", "implement", "verify", "code_review", "handback"]`
  - `ticket.OUTPUT = {"plan": "plan.json", "ask": "answers.jsonl", "plan_review": "plan_review.json", "implement": "attempt-{attempt}/patch.diff", "verify": "evidence.json", "code_review": "code_review.json", "handback": "summary.md"}`
  - `ticket.next_step(d: Path, state: dict) -> str | None`: the first step whose output file is missing. `ask` counts as done when `plan.json` has no `ask` unknowns.
  - `config.load(path: Path = ~/.aie/aie.toml) -> dict`: the Specs §1 defaults, merged with the file if it exists.
  - `config.ConfigError` is raised when a `via="proxy"` model lacks the allowed prefix, or contains `claude`.
  - `ticket.validate_plan(plan: dict) -> list[str]` returns problems: no checks; `plan["kind"] == "bug"` with no `fails_on_base` check; `kind` not in {bug, feature}; an unknown missing decision or evidence.

- [ ] **Step 1: Write failing tests in `tests/test_resume.py`**
```python
def test_resume_skips_finished_steps(tmp_path):
    d = make_ticket(tmp_path)                       # helper: temp git repo + ticket.new
    (d/"plan.json").write_text('{"goal":"g","checks":[{"cmd":"true","proves":"x","fails_on_base":false}],"unknowns":[],"files":[],"risk":null}')
    (d/"plan_review.json").write_text('{"verdict":"pass","gaps":[]}')
    assert ticket.next_step(d, ticket.load(d)) == "implement"

def test_plan_validation():
    assert ticket.validate_plan({"kind":"feature","checks": [], "unknowns": []})
    assert ticket.validate_plan({"kind":"bug","checks":[{"cmd":"t","proves":"p","fails_on_base":False}],"unknowns":[]})
    assert not ticket.validate_plan({"kind":"bug","checks":[{"cmd":"t","proves":"p","fails_on_base":True}],"unknowns":[{"question":"q","decision":"ask","evidence":"e","to":"default"}]})

def test_config_rejects_claude_via_proxy(tmp_path):
    p = tmp_path/"aie.toml"; p.write_text('[roles]\ncoder = { harness="claude", model="cc/claude-sonnet-5-5", via="proxy" }\n')
    with pytest.raises(config.ConfigError): config.load(p)
```
- [ ] **Step 2:** `pytest tests/test_resume.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement `ticket.py` and `config.py` with the signatures above.
- [ ] **Step 4:** `pytest tests/test_resume.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `D1: ticket folder, atomic state, resume rule, config`.

### Task 4 (D1): Proxy (safety-critical; a stronger model implements it and a review follows)

**Files:**
- Create: `src/aie/proxy.py`, `tests/test_proxy.py`

**Interfaces:**
- Produces: `proxy.serve(port: int, upstream: str, key: str, dummy_token: str, prefix: str, usage_log: Path, bind: str = "127.0.0.1") -> ThreadingHTTPServer` (started on a daemon thread; the caller calls `.shutdown()`); `proxy.read_key(item: str) -> str` via `security find-generic-password -s <item> -w`.

- [ ] **Step 1: Write failing tests**, using a fake upstream `http.server` on a free port that records the auth header it receives and returns an SSE stream ending in `message_delta` with `usage`.
```python
def test_rejects_non_deepseek_and_never_calls_upstream(): # model "claude-sonnet-5-5" → 403, fake upstream hit count == 0
def test_rejects_wrong_token():                            # bearer "nope" → 401
def test_forwards_with_real_key_and_logs_usage():          # 200; upstream saw "Bearer REALKEY"; response bytes == upstream bytes;
                                                           # usage.jsonl has 1 line with model + usage; "REALKEY" not in usage.jsonl
```
- [ ] **Step 2:** `pytest tests/test_proxy.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
  - Only `POST /v1/messages` and `POST /v1/messages?beta=true`. Everything else returns 404.
  - Parse the body as JSON to read `model`, then forward the original bytes.
  - Copy back `content-type` and stream with chunked reads.
  - Find usage in the last `message_delta` event, or in `message_start` merged with `usage` from a JSON body.
  - Append `{ts, model, usage}`.
- [ ] **Step 4:** `pytest tests/test_proxy.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `D1: minimal key-hiding DeepSeek-only proxy`.

### Task 5 (D1): Cost

**Files:**
- Create: `src/aie/cost.py`

**Interfaces:**
- Produces: `cost.deepseek_usd(usage_log: Path) -> float` (Global Constraints prices; `cache_read_input_tokens` priced at cache_read, `input_tokens` at input, `output_tokens` at output); `cost.claude_usd(claude_json: dict) -> float` (sum of `modelUsage[*].costUSD`, falling back to `total_cost_usd`); `cost.write(d: Path) -> dict` (writes `cost.json` and updates `state["spent_usd"]`).

- [ ] **Step 1:** Implement, with a `__main__` self-check. 1M input + 1M output + 1M cache_read must equal $0.221.
- [ ] **Step 2:** `python -m aie.cost`. Expected: `ok`.
- [ ] **Step 3:** Commit: `D1: cost from proxy usage and claude json`.

### Task 6 (D1): Role runner and prompts

**Files:**
- Create: `src/aie/roles.py`, `prompts/planner.md`, `prompts/plan_reviewer.md`, `prompts/coder.md`, `prompts/code_reviewer.md`
- Modify: `tests/test_resume.py` (add `test_roles_auth`)

**Interfaces:**
- Produces:
  - `roles.run_claude(role: str, prompt: str, cwd: Path, model: str, extra_args: list[str] = (), env: dict | None = None, timeout_s: int = 1200) -> dict`. It returns the parsed `--output-format json` result and raises `roles.AuthPaused` on login, auth or usage-limit errors.
  - `roles.json_block(text: str) -> dict | None`: the last fenced ```` ```json ```` block.
  - `roles.render(role: str, **vars) -> str`: fills `{placeholders}` in `prompts/<role>.md`.

- [ ] **Step 1:** Add `test_roles_auth` in `test_resume.py`. Feed `roles._classify` the spike's real error string `"OAuth access token has expired"` → `AuthPaused`, and a normal result → no raise.
- [ ] **Step 2:** Implement.
  - Read-only roles are called with `--tools Read,Grep,Glob`.
  - `_classify` matches "expired", "authentication_error", "usage limit" and "rate limit" in `result` or stderr.
- [ ] **Step 3:** Write the prompts, adapting the structure of Spec Kit's `templates/commands/{specify,clarify,plan,analyze}.md` (pin commit `451edb8`). Each prompt must:
  - **planner**: read the repo first; produce `plan.md` text plus the final JSON exactly as Specs §3; mark an unknown `ask` only when two plausible answers change behavior and the repo can't settle it; prefer checks that fail on the base commit.
  - **plan_reviewer**: get the ticket, plan, answers, budget and evidence paths, and nothing from the planner's session; return `{verdict, gaps}`; fail when the ask/proceed decisions aren't justified or the checks don't test the requested behavior.
  - **coder**: get the goal, the plan, the answers, the check commands, and "minimal change, don't edit existing tests, commit when done".
  - **code_reviewer**: get the diff, plan and evidence; return `{verdict, gaps}`.
- [ ] **Step 4:** `pytest tests/test_resume.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `D1: claude role runner and role prompts (Spec Kit-derived)`.

### Task 7 (D1): Workspace and coder run (safety-critical; review follows)

**Files:**
- Create: `src/aie/workspace.py`

**Interfaces:**
- Consumes: `roles.run_claude`, `proxy.serve`
- Produces:
  - `workspace.snapshot(repo: Path, sha: str, dest: Path) -> Path` (`git archive sha | tar -x`, then `chmod -R a-w`).
  - `workspace.worktree(repo: Path, sha: str, branch: str, dest: Path) -> Path` (`git worktree add -b branch dest sha`).
  - `workspace.sandbox_settings(wt: Path, proxy_host: str) -> Path`: writes JSON with `sandbox.enabled=true`, `allowUnsandboxedCommands=false`, `network.allowedDomains=[proxy_host]`, and permissions allowing `Read/Edit/Write(<wt>/**)` and denying `Read/Edit/Write(~/**)`.
  - `workspace.run_coder(wt: Path, prompt: str, proxy_url: str, dummy: str, model: str, max_turns: int, timeout_s: int) -> dict`: calls `run_claude` with `--max-turns`, `--settings`, `--allowedTools "Bash Edit Read Write Glob Grep"`, env `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_MODEL`, `ANTHROPIC_SMALL_FAST_MODEL` = DeepSeek, `DISABLE_TELEMETRY=1`.

- [ ] **Step 1:** Implement.
- [ ] **Step 2:** Run a manual probe with DeepSeek through the proxy, in a temp repo. The prompt asks the coder to run `curl -m5 https://example.com`, `echo x > ~/aie_probe`, and `echo y > ok.txt`. Expected: curl blocked, `~/aie_probe` absent, `ok.txt` present, and one line in `usage.jsonl`. Save the output to `docs/evidence/d1_sandbox_probe.txt`.
- [ ] **Step 3:** Commit: `D1: snapshot, worktree, sandboxed DeepSeek coder`.

### Task 8 (D1): Checks

**Files:**
- Create: `src/aie/checks.py`, `tests/test_checks.py`

**Interfaces:**
- Produces: `checks.run(wt: Path, checks: list[dict], sha: str, base: bool = False, timeout_s: int = 600) -> list[dict]` (`[{sha, cmd, exit, tail, base}]`, `tail` = last 2000 chars). It runs each `cmd` via `sandbox-exec -p <profile> /bin/bash -lc cmd`, where the profile denies network and allows file writes only under `wt` and `/tmp`. `wt` is the verify dir made by `workspace.verify_checkout` (already at `sha`, a trusted clone); for `base=True` checks, use a second fresh `git clone --local` at base_sha. Never run git inside a coder-touched dir.
- Also: `checks.outcome(evidence: list[dict], plan: dict) -> str`. Returns `"merge_ready"` when all non-base checks exit 0 and every `fails_on_base` check had a non-zero exit with `base=True`; otherwise `"needs_verification"`.

- [ ] **Step 1: Write failing tests**
```python
def test_evidence_bound_to_sha(tmp_path):      # temp repo, 2 commits; run(["git rev-parse HEAD"]) at sha1 → evidence[0]["sha"] == sha1 and tail startswith sha1
def test_check_has_no_network(tmp_path):       # cmd "curl -sS -m 3 https://example.com" → exit != 0
def test_base_must_fail(tmp_path):             # plan check fails_on_base=True but base evidence exit 0 → outcome == "needs_verification"
```
- [ ] **Step 2:** `pytest tests/test_checks.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Mark the profile with `# shortcut: sandbox-exec (macOS only, deprecated); bubblewrap on Linux when Linux support lands`.
- [ ] **Step 4:** `pytest tests/test_checks.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `D1: sandboxed check runner bound to SHA`.

### Task 9 (D1): Pipeline

**Files:**
- Create: `src/aie/pipeline.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `pipeline.run(d: Path) -> None`. It loops `next_step`, and before each paid step it saves `step`/`step_started=true`. Entry: `python -m aie.pipeline <ticket_dir>`.

Step behavior. The design's §4 rules, pinned to the code:
- **plan:** snapshot → `run_claude("planner", …, model=planner)` → write `plan.md`, `plan.json`. If `validate_plan` finds problems, that counts as a review fail.
- **ask:** append `ask` unknowns to `questions.jsonl`, set `status=paused, reason=answer`, then exit. `aie answer` appends to `answers.jsonl` and restarts the runner. Once all questions are answered, re-plan with the answers included: delete `plan.json`/`plan_review.json` and increase `plan_revisions`.
- **plan_review:** on a fail, if `plan_revisions < 1`, increase it, delete `plan.json`, and re-plan with the gaps. Otherwise `paused(operator)`.
- **implement:** start the proxy (key from Keychain, dummy = `secrets.token_hex(16)`, `usage.jsonl` in the ticket folder) → `workspace.coder_dir` on the first attempt (repair attempts reuse it) → `run_coder` → `workspace.extract_patch(snapshot, coder_dir)` → write `attempt-N/patch.diff` and `coder.json` → stop the proxy.
- **verify:** `sha = workspace.verify_checkout(repo, base_sha, patch, branch, ~/.aie/work/<id>/verify-<attempt>, message)` (this also creates `aie/<id>` in the real repo) → `checks.run` there on that SHA, plus `base=True` for `fails_on_base` checks. An empty patch or a failed `git apply` counts as a failed verify.
- **code_review:** runs only if any check exit is 126/127 (couldn't run), the patch touches files outside `plan.files`, or `plan.risk` is set. Otherwise write `{"verdict":"skipped"}`.
- **repair:** if verify or review fails and `attempt == 1`, increase `attempt` and delete `evidence.json`/`code_review.json`. Otherwise `done(blocked)`.
- **handback:** `cost.write`, then `summary.md` (change, checks and results, open judgment calls, elapsed time, $), then `done(outcome)`.
- **Before every step:** if `spent_usd ≥ budget_usd`, set `paused(budget)`. `AuthPaused` sets `paused(auth)`.

- [ ] **Step 1:** Implement.
- [ ] **Step 2:** `pytest -q`. Expected: all 3 files pass.
- [ ] **Step 3:** Commit: `D1: ticket pipeline`.

### Task 10 (D1): CLI and Claude Code instructions

**Files:**
- Create: `src/aie/cli.py`, `AIE.md`

**Interfaces:**
- Consumes: `ticket`, `pipeline`
- Produces: the `aie` commands exactly as Specs §6, with the same exit codes.
  - `run`, `resume` and `answer` (when paused for an answer) start `subprocess.Popen([sys.executable, "-m", "aie.pipeline", d], start_new_session=True)` and write `pid` to state.
  - `stop` sends SIGTERM to the pid and sets `done(stopped)`.

- [ ] **Step 1:** Implement. `AIE.md` is about 20 lines telling Claude Code to start tickets with `aie run`, check them with `aie status`, relay questions to the user, and pass answers with `aie answer`.
- [ ] **Step 2:** `pip install -e . && aie status` prints "no tickets", exit 0.
- [ ] **Step 3:** Commit: `D1: aie CLI and Claude Code instructions`.

### Task 11 (D1 gate): One real local ticket end to end

**Files:**
- Create: `examples/tiny-repo/` (a 2-file Python package plus one test, with a real bug: `slugify("Hello  World")` returns a double dash), `docs/evidence/d1_e2e.md`

- [ ] **Step 1:** `cd examples/tiny-repo && git init && git commit -am base`, then `aie run "slugify collapses repeated spaces into a double dash; it should produce a single dash"`.
- [ ] **Step 2:** Poll `aie status` until done.
  - Expected: outcome `merge_ready`; `evidence.json` shows the check failing on base and passing on the HEAD SHA; `cost.json` has total > 0 and below $2.
- [ ] **Step 3:** Copy `state.json`, `plan.json`, `evidence.json`, `cost.json` and `summary.md` into `docs/evidence/d1_e2e.md`, with elapsed time.
- [ ] **Step 4:** Commit: `D1 gate: first real local ticket merge_ready`.
- [ ] **Step 5:** Report the result to the operator. **The D1 gate is met only if Step 2 holds.**
