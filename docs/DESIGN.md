# AIE Design v3.1

**Date:** 2026-12-03 | **Status:** approved by operator 2026-12-03 | **Implements:** `AIE_PRD_v3.0.md` | **Evidence:** `AIE_SPIKE_1_FINDINGS.md` | **Replaces:** `AIE_DESIGN_v3.0.md` (kept as history) | **Contracts:** `AIE_SPECS_v3.1.md`

**What changed from v3.0:** applied the operator's "avoid any over-engineering" rule.
- The proxy is now a small pass-through.
- No MCP server.
- No SQLite.
- 3 ticket states instead of 13.
- No sidecar container.
- No `setup.sh`.
- `launch.py` is not ported.
- No budget pre-checks on Claude calls.

## 1. Intent
Take a ticket to a verified, merge-ready local branch (MVP). Then score at least 61.6% on 50 held-out Ambig-SWE tasks by 2026-12-09. Build nothing those two outcomes don't need.

## 2. Approach [decided]
- AIE is its own small Python runtime.
- It borrows the structure of Spec Kit's prompts (specify, clarify, plan, analyze; MIT license, notice kept).
- It does not use Spec Kit's workflow engine. That engine keeps its own run state and has no metering hook.

## 3. Shape
```
you ── aie CLI (also run by Claude Code as shell commands) ──▶ runtime ──▶ ~/.aie/tickets/<id>/ (state.json + files)
                                                               │
              ┌────────────────────────────────────────────────┼──────────────────────────┐
              ▼                                                ▼                          ▼
   Claude roles on host (your login,               Coder: Claude Code + DeepSeek      Checks: run by runtime,
   read-only tools): planner (Opus 5.5),           via the AIE proxy → 9Router        sandboxed, exact commit,
   plan reviewer + code reviewer (Sonnet 5.5)      local: git worktree + sandbox       fresh checkout
                                                   bench: task's own x86 container
```
- A run is one detached Python process.
- There is no daemon and no long-running LLM session.

## 4. Pipeline
1. **Plan.** The planner reads a read-only copy of the repo. It writes `plan.md` and a JSON block containing: the goal, the acceptance checks (commands), the unknowns (each marked `ask` or `proceed`, with evidence) and the files likely to change. **[decided]**
2. **Ask.** Each `ask` goes to the person in `[contacts]`: the operator in the MVP, the reporter in benchmark runs. The ticket pauses until the answer arrives, then the planner revises the plan. **[decided]**
3. **Plan review.** A fresh Claude session checks the plan. If it fails, the planner revises, up to two times, each time seeing every gap found so far. A third fail pauses the ticket for the operator. **[decided; two revisions since v4.3]**
4. **Implement.** The coder makes the change and commits on branch `aie/<id>`. Each attempt is capped at 60 turns and 20 minutes. **[decided]**
5. **Verify.** The runtime runs the acceptance checks on that exact commit. For a bug, it also runs them on the base commit, which must fail there. **[decided]**
6. **Code review.** This runs only if a check couldn't run, the diff touches files outside the plan, or the plan flagged a risk. **[decided]**
7. **Repair.** One targeted repair is allowed. After that, a new attempt happens only if the planner proposes a different approach that fits the budget. Otherwise the ticket ends as `blocked`. **[decided]**
8. **Handback.**
   - `merge_ready` requires passing evidence on that commit.
   - The summary covers what changed, how it was verified, what needs your judgment, time taken, and estimated $.
   - `aie revise` sends a ticket back to step 4.
   - `aie verify` records your own check.

**States** (3, with a reason or outcome field) **[proposed]**:
- `running` (current step)
- `paused` (reason: `answer`, `budget`, `auth`, `operator`)
- `done` (outcome: `merge_ready`, `needs_verification`, `blocked`, `stopped`)

**Benchmark mode** **[decided]**:
- Nothing waits for the operator. A ticket that would pause for the operator ends instead.
- The last patch is always graded.
- When the Claude usage limit is hit, the ticket pauses with reason `auth` and resumes after the limit resets.

## 5. Isolation
| Who | Where | Writes | Network | Secrets |
|---|---|---|---|---|
| Claude roles | Host, `claude -p`, your login **[decided]** | none (`--tools Read,Grep,Glob`) | Claude only | none handled by AIE |
| Coder, local | git worktree `~/.aie/work/<id>`, Claude Code sandbox **[decided, verified]** | worktree only | AIE proxy (localhost) only | dummy token |
| Coder, benchmark | the task's x86 container, Claude Code binary mounted read-only | `/testbed` | default Docker network **[proposed; relaxes R17 for public benchmark repos only]** | dummy token; the 9Router key never enters the container |
| Checks, local | same sandbox, no network | worktree only | none | none |

**AIE proxy** (~40 lines, host process) **[proposed]**:
- swaps the dummy token for the 9Router key, which it reads from Keychain;
- allows only DeepSeek model IDs to 9Router **[decided: never Claude via 9Router]**, and sends Haiku model IDs to Anthropic on the operator's Claude Code login;
- appends each response's `usage` to the ticket's `usage.jsonl`.

It does no budget reservation and no stream rewriting.

## 6. Models, cost, budget
- **Roles:**
  - planner: Opus 5.5;
  - plan reviewer and code reviewer: Sonnet 5.5;
  - coder: Haiku 5.5 via the proxy, on the operator's login (default since the v4.2 A/B; DeepSeek before);
  - reporter: DeepSeek v4.1 flash via 9Router.

  **[decided]**
- **Cost:** estimated $ at list prices for every attempt, including failed ones.
  - DeepSeek: `usage.jsonl` × price table.
  - Claude: `modelUsage.costUSD` from `claude -p --output-format json`.
- **Budget:** $2 per local ticket, $1 per benchmark task, overridable. **[decided]** It's checked **between steps**. If the next step won't fit, the ticket is `paused(budget)`.

## 7. State and resume
- Each ticket gets a folder, `~/.aie/tickets/<id>/`. It holds `state.json` plus one output file per step (`plan.md`, `answers.md`, `review.json`, `evidence.json`, `patch.diff`, `summary.md`).
- Before a paid step, `state.json` records `step: X, started`.
- **Resume:** skip every step whose output file exists, and rerun the step that started but has no output. **[proposed]**
- Writes are atomic: write a temp file, then rename it.

## 8. Interfaces
- **CLI only:**
  - `aie run`, `status`, `answer`, `revise`, `verify`, `resume`, `stop`.
- **Claude Code:** uses the same CLI through its Bash tool, guided by a short `AIE.md` instructions file. There is no MCP server for launch. **[proposed]**
- **Config:** one file, `~/.aie/aie.toml` (roles, budgets, contacts, 9Router URL). A repo can't change AIE's permissions.

## 9. Benchmark harness (`bench/`, separate from the product)
- **Tasks:** loaded from Ambig-SWE `summ.xlsx`. The coder sees only `problem_statement`.
- **Order:** shuffle the 500 tasks with seed `20261203`, then commit the order.
- **Gold filter:** walk the order and grade each task's gold patch. Take the first 20 that resolve as the tuning set, and the next 50 as the scored set. Excluded tasks are logged with a reason. **[proposed]**
- **Reporter:** the Ambig-SWE FakeUser prompt with a 3-answer cap, running on DeepSeek via the proxy.
- **Grading:** `swebench` 4.1.0, pinned. 2 tasks at a time. **[decided]**
- **Images:** pre-pulled in the committed order, at most 10 on disk at once, deleted after grading.
- **Output:** `results.csv`, one row per task. The headline is the resolve rate on the 50.

## 10. Reused from M0
- `accounting/price.py` (copied).
- The spike's FakeUser prompt and its `docker run` flags.

Nothing else is reused. The product never imports `experiments/`.

## 11. Layout (new local repo `~/repos/aie-oss`, no remote yet) [decided: local only]
```
src/aie/   cli.py  pipeline.py  roles.py  workspace.py  proxy.py  checks.py  cost.py  ticket.py
src/aie/prompts/   planner.md  plan_reviewer.md  coder.md  code_reviewer.md
bench/     tasks.py  gold.py  reporter.py  run.py
tests/     test_proxy.py  test_resume.py  test_checks.py
AIE.md  LICENSE (Apache-2.0)  THIRD_PARTY_NOTICES
```

## 12. Testing
- **Day 1:** one real end-to-end ticket.
- **Tests:** three small ones only:
  - the proxy rejects non-DeepSeek models and never leaks the key;
  - resume doesn't repeat a finished paid step;
  - check evidence is tied to the commit SHA.

## 13. Risks
| Risk | Mitigation |
|---|---|
| Claude Code with non-Claude models isn't officially supported | Worked in the spike. Fallback: another open coding harness for DeepSeek. |
| Claude usage limits | Claude handles planning and review only; on a limit, pause and resume. |
| Image pulls (~19 min, 3.8 GB each) | Pull in the committed order in the background from day 1. |
| Six days | Day-by-day schedule in the high-level plan. GitHub delivery is cut first. |
