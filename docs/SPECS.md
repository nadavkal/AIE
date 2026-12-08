# AIE Specs v3.1 (approved by operator 2026-12-03)

Contracts for `AIE_DESIGN_v3.1.md`. Only what two parts must agree on is listed here. Everything else is the builder's choice.

## 1. Config: `~/.aie/aie.toml`
```toml
[roles]
planner       = { harness = "claude", model = "claude-opus-5-5" }
plan_reviewer = { harness = "claude", model = "claude-sonnet-5-5" }
code_reviewer = { harness = "claude", model = "claude-sonnet-5-5" }
coder         = { harness = "claude", model = "claude-haiku-5-5", via = "proxy" }
reporter      = { model = "openrouter/deepseek/deepseek-v4.1-flash-1017", via = "proxy" }

[budget]
local_usd = 2.0
bench_usd = 1.0

[limits]
coder_max_turns = 60
coder_max_minutes = 20

[contacts]
default = "operator"          # MVP: everyone routes to the operator; bench overrides to "reporter"

[proxy]
upstream = "http://localhost:20128"
keychain_item = "9router-local-client-key"
allowed_model_prefix = "openrouter/deepseek/"
claude_model_prefix = "claude-haiku-"   # to Anthropic on the operator's login, never 9Router
```
Rules:
- Any `via = "proxy"` model must start with `allowed_model_prefix`.
- A Claude model with `via = "proxy"` is a config error.

## 2. Ticket folder: `~/.aie/tickets/<id>/`
`<id>` = `YYYYMMDD-HHMMSS-<4 hex>`.

| File | Written by | Content |
|---|---|---|
| `ticket.md` | intake | the task text as given |
| `state.json` | runtime only | see below |
| `plan.md` + `plan.json` | planner | see §3 |
| `questions.jsonl` / `answers.jsonl` | runtime | `{n, to, text, ts}` |
| `plan_review.json` / `code_review.json` | reviewers | `{verdict: "pass"|"fail", gaps: [str]}` |
| `attempt-<n>/patch.diff`, `attempt-<n>/coder.json` | runtime | the diff, and the raw `claude -p` JSON |
| `attempt-<n>/left_out.json` | runtime | `[{path, reason}]` left out of the patch: binary, lockfile or generated (v4.3) |
| `evidence.json` | runtime | `[{sha, cmd, exit, tail, base: bool, base_test_patch: bool, regression: bool, errors: [tsc and ESLint errors, no line numbers], no_new_errors: bool (note only; outcome unchanged)}]` |
| `attempt-<n>/commit.diff`, `attempt-<n>/touched.json` | runtime | trusted `git diff base sha` and changed paths, made before any check runs |
| `usage.jsonl` | proxy | `{ts, model, status, usage}`, one line per upstream response |
| `cost.json` | runtime | `{deepseek_usd, claude_usd, total_usd}` |
| `summary.md` | runtime | the handback summary |
| `verify.json` | `aie verify` | `{sha, verdict, note, operator_minutes}` |

`state.json`:
```json
{"id": "...", "mode": "local|bench", "repo": "/abs/path", "base_sha": "...", "branch": "aie/<id>",
 "status": "running|paused|done", "step": "plan|ask|plan_review|implement|verify|code_review|repair|handback",
 "step_started": true, "reason": null, "outcome": null,
 "attempt": 1, "plan_revisions": 0, "ask_rounds": 0, "budget_usd": 2.0, "spent_usd": 0.0,
 "started_at": "...", "updated_at": "...", "pid": 12345}
```
- `reason` is one of `answer`, `budget`, `auth`, `operator`. It's set only when the status is `paused`.
- `outcome` is one of `merge_ready`, `needs_verification`, `blocked`, `stopped`. It's set only when the status is `done`.
- Writes are atomic: temp file, then `os.replace`.
- **Resume rule:** a step counts as done when its output file exists. The runtime restarts at the first step without one.

## 3. Planner output: `plan.json` (the final fenced JSON block in the planner's reply)
```json
{"kind": "bug|feature", "goal": "one paragraph",
 "checks": [{"cmd": "python -m pytest -q tests/test_x.py::test_y", "proves": "what behavior", "fails_on_base": true}],
 "unknowns": [{"question": "...", "decision": "ask|proceed", "evidence": "file:line or reason", "to": "default"}],
 "files": ["src/x.py"], "risk": null}
```
Validity:
- at least 1 check;
- `kind` is `bug` or `feature`; for a bug, at least 1 check with `fails_on_base: true`;
- every unknown has both a decision and evidence.

An invalid reply counts as a failed plan review.

## 4. Role calls
- **Prompts go on stdin**, never argv.
- **Claude roles:**
  ```
  claude -p <prompt> --model <m> --tools Read,Grep,Glob --output-format json
  ```
  - working directory: a read-only copy of the repo at `base_sha`;
  - the prompt is filled from `src/aie/prompts/<role>.md`.
- **Coder:**
  ```
  claude -p <prompt> --model <deepseek> --max-turns 60 --output-format json --settings <sandbox.json>
  ```
  - environment: `ANTHROPIC_BASE_URL=<proxy>` and `ANTHROPIC_AUTH_TOKEN=<dummy>`;
  - killed after 20 minutes;
  - local repos: working directory is the worktree;
  - benchmark: runs in the container with `-w /testbed`.
- **Sandbox settings (local):** shell sandbox on, `denyRead ~` with `allowRead` for the coder dir only, `allowedDomains` = proxy host only, `dontAsk` with allow rules for the coder dir, plus `--restricted --strict-mcp-config` and a minimal env allowlist (verified on Claude Code 2.1.335; re-probe after upgrades).
- **Repo trust rule:** the coder works in a throwaway local clone; the patch is a plain `diff` against the snapshot; the runtime applies it in a fresh trusted clone, commits, and fetches `aie/<id>` into the real repo before any check runs. The host never runs git inside a coder-touched dir.
- **A `claude` login error** pauses the ticket with reason `auth`. It is never counted as a failure.

## 5. Proxy
- Listens on `127.0.0.1:<port>`.
- Accepts only `POST /v1/messages`, with the dummy token in the bearer header.
- The `model` must start with the allowed prefix; anything else gets a 403.
- It replaces the auth header with the Keychain key and streams the response back unchanged.
- At the end of the stream, it appends the final `usage` to `usage.jsonl`.
- For benchmark containers it binds the host's Docker address, and containers reach it at `host.docker.internal:<port>`.

## 6. CLI
| Command | Effect | Output |
|---|---|---|
| `aie run "<text>" \| --file F [--repo P] [--budget X]` | creates the ticket and starts a detached runner | ticket id |
| `aie status [id]` | — | state, current step, pending question, spent $ |
| `aie answer <id> "<text>"` | records the answer; resumes the runner if it's paused for an answer | ok |
| `aie revise <id> "<text>"` | appends the change request; goes back to implement | ok |
| `aie verify <id> pass\|fail "<note>"` | writes `verify.json` against the current SHA | ok |
| `aie resume <id> [--budget X]` | starts the runner (optionally raising the budget); refuses if already running | ok |
| `aie stop <id>` | SIGTERM to the runner, which kills its current child and sets outcome `stopped`; refuses a done ticket (exit 2) | ok |

Exit codes: 0 means ok, 2 means bad input, 3 means the ticket wasn't found.

## 7. Benchmark files (`bench/out/`)
- `order.json`: the 500 instance IDs after a seed-`20261203` shuffle, plus their sha256. Committed before any run.
- `gold.csv`: `instance_id, gold_resolved, reason`.
- `sets.json`: `{"tune": [20 ids], "scored": [50 ids]}`, plus a sha256, frozen before tuning.
- `results.csv`:
  - `instance_id, set, resolved, aie_outcome, questions_asked, deepseek_usd, claude_usd, wall_s, failure_category, ticket, rerun_of, net_flags, dirty_testbed, aie_commit`;
  - `rerun_of` names the first attempt when a harness/auth/grader row was re-run once; `net_flags` counts network-ish commands in the coder transcript (0 expected);
  - `failure_category` is one of `agent`, `requirements`, `environment`, `harness`, `grader`, `auth`, `budget`.
- Headline: `resolved` count / 50 for `set=scored`, compared with 61.6%.
