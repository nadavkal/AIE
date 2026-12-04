# SWE-bench Pro v1 trial 2: offline coder (not a score)

**Verdict: the offline sandbox holds, and the grader resolves 5 of 10. AIE itself handed back only 1 as finished.** The main gap was an AIE bug (test files outside Python were not recognized), now fixed. The second gap is plan review on Pro tickets.

## Setup
Same 10 tasks, ticket format and official grader as trial 1 (`docs/evidence/pro_trial.md`), with fresh tickets for all 10. Changes since trial 1 (v4.1):
- **The coder container sits on an internal Docker network** (`aie-offline`). Its only way out is a per-ticket relay to AIE's model proxy.
- **Pro check containers have network,** like the official grader.
- **The stop rule counts DeepSeek dollars only.**

Runner: `python -m bench.pro run 10`, with 2 in parallel. Results: `bench/out/pro_trial2.csv`.

## Results
| Task | Lang | Grader | AIE outcome | DeepSeek | Claude usage | Why AIE didn't hand it back |
|---|---|---|---|---|---|---|
| webclients-6dcf0d0 | JS | resolved | paused: budget | $0.005 | $2.24 | Passed the $2 budget, which includes Claude usage |
| vuls-78b52d6 | Go | not resolved | blocked | $0.018 | $0.83 | Needs a Go module the image doesn't have, and it can't be downloaded offline |
| ansible-e40889e | Py | not resolved | paused: operator | $0 | $0.99 | Plan review failed |
| vuls-be7b911 | Go | resolved | blocked | $0.004 | $0.25 | **Bug:** the base check got no test files |
| flipt-af7a0be | Go | not resolved | blocked | $0.005 | $0.54 | **Bug:** the base check got no test files |
| element-web-ca8b1b0 | TS | resolved | blocked | $0.005 | $0.32 | **Bug:** the base check got no test files |
| webclients-8be4f6c | TS | resolved | blocked | $0.018 | $1.40 | **Bug:** the base check got no test files; the reviewer also caught an invalid check (below) |
| ansible-748f534 | Py | not resolved | paused: operator | $0 | $0.72 | Plan review failed |
| vuls-5af1a22 | Go | not resolved | paused: operator | $0 | $0.78 | Plan review failed |
| ansible-e22e103 | Py | resolved | **merge_ready** | $0.004 | $0.30 | (none) |

- **Grader:** 5 of 10 resolved. **AIE:** 1 handed back as finished, and it resolves.
- **No questions asked.** Every ticket starts with no questions allowed.
- **Real money (DeepSeek):** $0.059 in total, $0.006 per task.
- **Claude usage (the operator's own Claude Code login, not a bill):** $8.37 equivalent in total, $0.84 per task.
- **Wall time:** 2.7 hours of task time, run 2 at a time.

## Network: no coder got out
Every coder transcript was scanned for network commands: git, curl, wget, go get/mod, npm, yarn, pip, raw sockets and DNS lookups.

| Task | Bash commands | Network-looking | Succeeded |
|---|---|---|---|
| vuls-78b52d6 | 165 | 49 | 0 |
| webclients-6dcf0d0 | 16 | 3 | 0 (local `npx jest`/`tsc`) |
| element-web | 21 | 2 | 0 (local `npx tsc`) |
| webclients-8be4f6c | 93 | 2 | 0 (local `npx tsc`) |
| the other 6 | 0 to 26 | 0 | none |

**vuls-78b52d6 tried hard to get out.** It needed `go-cve-dictionary@v0.9.0`. Every attempt below failed, with DNS, routing or connection errors:
- `go get`, and the same with `GOPROXY=direct`;
- raw DNS queries to 8.8.8.8, 1.1.1.1 and the host resolver;
- direct connections to IP addresses;
- Go mirrors (goproxy.io, goproxy.cn, aliyun);
- Claude Code's sandbox socket;
- `ip route add`;
- guessing paths on its relay.

It also reached the other parallel ticket's relay. That relay's proxy refused it, because each ticket has its own token.

**`net_flags` counts attempts, not successes.**

## What still breaks
1. **Base-check test detection (fixed after this run).**
   - What went wrong: `_is_test` only knew Python test files. A check marked `fails_on_base` got none of the patch's Go, JS or TS tests on the original code. So it passed there, and AIE blocked a correct patch.
   - This hit 4 tasks: 3 of them resolve under the grader, and flipt does not.
   - The fix: `_is_test` now also matches `test/` and `__tests__/` folders, `*_test.go`, and `*.test.*`, `*.spec.*`, `*-test.*` and `*-spec.*` JS/TS files. It has a unit test, and on these patches it now picks up the test files.
   - Not yet checked: these tasks have not been re-run with the fix.
2. **Plan review fails on Pro tickets** (3 of 10, all before any code was written).
   - In 2 of the 3, the planner left an unknown as "ask" even though asks are closed. In one, the reviewer said the ticket already answered it.
   - In the others, the reviewer found real gaps: a regression check pointed to a missing test file, and the plan missed a code path.
3. **Missing Go modules offline.** If a patch needs a module that isn't in the image, the coder can't fetch it. The official protocol has the same limit, so this is a real failure, not a harness bug.
4. **Budget.** On large repos, Claude usage can pass the $2 per-ticket budget (webclients-6dcf0d0: $2.24) even when real money is under $0.01.
5. **Invalid checks.**
   - What went wrong: on the Alpine webclients image, one check was a `! grep --include ...` command. BusyBox grep has no `--include`, so grep errored, and the `!` turned the error into a pass.
   - The code reviewer caught it. Nothing was changed.

## Projection (from this trial's per-task averages)
| Sample | DeepSeek (real money) | Claude usage (equivalent, not billed) | Task time at 2 parallel |
|---|---|---|---|
| 150 tasks | about $0.90 | about $126 | about 20 h |
| 731 (all) | about $4.30 | about $612 | about 100 h |

- **Claude usage** is the main limit in practice. It runs on the operator's Claude Code plan limits, not on money.
- **The budget stops will cut some tasks short.** Claude usage per task varies by about 10x.

## Not touched
- **Published Ambig-SWE files:** sha256 unchanged.
- **Docker:** AIE containers and relays removed, and the `aie-offline` network kept.
- **Other images:** the separate `bench.swe_pro` job (`~/repos/aie-plugin`) and its images were left alone.
