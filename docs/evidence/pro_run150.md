# SWE-bench Pro (public set): 150-task result

**AIE resolved 92 of 150 (61.3%).** Graded by the official SWE-bench Pro grader, run locally. Every one of the 150 tasks stays in the denominator, including 4 whose official fix doesn't pass in our setup.

**When AIE says a patch is done, it is usually right.** It handed back 72 patches as `merge_ready`, and 58 of those resolve (81%).

## Setup
- **Tasks:** the first 150 IDs of `bench/out/pro_order.json`, a seeded random order of the 731 public tasks. No filtering by language or repo.
- **AIE version:** commit `b9aefdf`, the same flow as the Ambig-SWE run.
  - Opus plans. Sonnet reviews the plan and the code. DeepSeek V4.1 Flash writes the code, through 9Router.
  - Asks were closed: no tickets could ask questions, so 0 were asked.
- **Ticket:** the task's problem statement, requirements and interface, the same inputs the official Pro setup gives.
- **Sandbox:** the coder runs in a container on an internal Docker network (`aie-offline`). Its only way out is a per-ticket relay to AIE's model proxy. Check containers have network, like the official grader.
- **Limits per task:** 60 minutes, and $2 counting Claude usage.
- **Host:** macOS on Apple silicon. The Pro images are Intel-only (amd64), so Docker emulates them. This makes builds and tests several times slower.
- **Runner:** `bench.pro run_trial`, 2 tasks at a time. Results: `bench/out/pro_run150.csv`; the last row for an ID is its result.
- **Run time:** 5 Dec 17:24 to 7 Dec 03:24, including a disk-full outage and re-run (below). 63 hours of task time in total; the median task took 14 minutes.

## AIE's outcomes
| AIE outcome | Tasks | Resolve | Don't resolve |
|---|---|---|---|
| `merge_ready` (handed back as finished) | 72 | 58 | 14 |
| `needs_verification` (bug checks and review pass, but a regression check couldn't prove nothing broke) | 20 | 12 | 8 |
| `blocked` (AIE's own checks or code review stopped it) | 24 | 15 | 9 |
| Stopped before code review: plan review failed (21), or the patch-size crash (1) | 22 | 0 | 22 |
| Hit the $2 budget | 4 | 4 | 0 |
| Killed at the 60-minute cap (patch saved first) | 4 | 3 | 1 |
| Not run: the official fix fails in our setup | 4 | 0 | 4 |
| **Total** | **150** | **92** | **58** |

- **How often a `merge_ready` patch resolves:** 58 of 72 (81%).
- **Resolved but not handed back as finished:** 34 of 92. Most of these are AIE's checks being too strict or unable to run (below).

## By language
| Language | Tasks | Resolved | `merge_ready` | …of those, resolved |
|---|---|---|---|---|
| Go | 61 | 39 (64%) | 38 | 30 |
| Python | 54 | 38 (70%) | 29 | 27 |
| JS | 30 | 15 (50%) | 4 | 1 |
| TS | 5 | 0 | 1 | 0 |

- **Sample sizes:** the TS and JS figures rest on few tasks. 3 of the 5 TS tasks are tutanota tasks whose official fix fails in our setup.
- **Go and Python** do well, and AIE's `merge_ready` there is reliable: 57 of 67 resolve.
- **JS: AIE rarely hands the patch back** (4 of 30), even though the grader resolves half. The checks often can't run, see below.

## Cost
| | Total, all attempts | Per task (final rows) |
|---|---|---|
| **DeepSeek (real money, via 9Router)** | $1.33 | $0.008 |
| **Claude usage (the operator's own Claude Code login, equivalent, not a bill)** | $102.77 | $0.67 |

- Claude usage on one task ranged up to $2.62. That is over the $2 budget, because the budget is checked between steps.
- Attempts that were later re-run (disk-full outage, hung grader, caps) cost $0.18 DeepSeek and $5.40 Claude usage on top of the final rows.

## Why tasks fail
The 58 unresolved tasks:

1. **Plan review failed: 21 tasks, plus 1 crash** (22 shown as plan review in the table).
   - On Pro, the plan reviewer often finds real gaps before any code is written. Examples: a missed code path, a test ID that wouldn't resolve, a requirement the plan contradicts.
   - In about 4 of the 21, the planner left a question open even though asks were closed.
   - In normal use the operator would answer and the ticket would go on. In this run, these tasks stop there.
   - **The crash (flipt-e594593, both tries):** an AIE bug. The coder ran `go build`, which left a 50 MB program file in the repo, and AIE put it in the patch. The patch then went over Claude's 10 MB input limit at code review. The run filed it as `harness`, but it is AIE's fault, so it counts here as a failure.
2. **`merge_ready` but wrong: 14 tasks.** The hidden tests check things AIE's own checks didn't.
3. **Blocked or `needs_verification` and not resolved: 17 tasks.**
4. **Official fix fails in our setup: 4 tasks**, see "Sanity exclusions".
5. **Killed at the cap: 1 task** (vuls-5af1a22, details below).

### What keeps correct patches from being handed back (34 tasks)
- **Checks that can't run.**
  - NodeBB's tests need Redis, and AIE's checks don't start it. 6 NodeBB tasks were blocked. On all 6 tickets, every failed check shows `ECONNREFUSED 127.0.0.1:6379`, before and after the change. All 6 resolve under the grader.
  - On JS monorepos, whole-repo `tsc` or lint is already broken before the change (exit 2), or Node runs out of memory (exit 134). Either way the result is `needs_verification`.
- **Budget:** all 4 webclients tasks that hit the $2 budget resolve.
  - Their patches are about 800 KB, because the install step regenerates two copies of `sandbox.js` and rewrites `yarn.lock`, and AIE included those files.
  - The reviewers read the whole patch every round. This is the likely cause of the budget stops, not proven.
- **The 60-minute cap:** 3 of 4 capped tasks resolve. Their patches were saved before the cap.
  - Go checks recompile the project in a fresh container each time, and emulation makes this slow.

## Sanity exclusions
Before the run, each task's official fix and an empty patch were graded (`bench/out/pro_sanity.csv`). Of the 150, 4 failed this check: the official fix doesn't resolve in our setup. They count as not resolved.

| Task | Why the official fix fails here |
|---|---|
| tutanota-51818218 | A test name includes an assertion count, "(3029 assertions)", that never matches our run |
| tutanota-da4edb73 | The log parser reads the line "Error while initializing offline cache storage Error: oh no!!!" as a build error and drops all 107 suites |
| tutanota-09c2776c | Not investigated |
| element-web-8f3c8b35 | Tests time out under emulation. Grading it again resolved it, so it fails only sometimes |

## Gate: one final row per task
The v4.2 gate asks for exactly one final row for each of the 150 IDs. **This is met for 144 of them, not all 150.**

- **The 4 sanity failures have no row.** They were never run, by design.
- **2 tasks end on a `harness` row,** which the runner treats as not final:
  - vuls-5af1a22: capped twice, no third try by operator ruling;
  - flipt-e594593: the AIE patch-size crash, on both tries.

All 6 count as not resolved, so the headline already includes them.

## Incidents during the run
- **Disk full (6 Dec, about 05:10).**
  - The host ran out of disk space. Docker's storage went read-only, and 72 tasks failed at `docker pull`.
  - Fix: AIE's old work folders were deleted and Docker Desktop was restarted. All 72 tasks were re-run on the same commit.
  - The 74 rows from before the outage were checked for disk errors: none.
- **Hung graders (6 Dec).**
  - Two element-web grading runs hung, with Jest using almost no CPU for 1 and 4 hours. The grader has no time limit, so both worker slots were blocked.
  - Both were stopped. One task was re-run in full. The other (element-web-ad26925) was re-graded from its saved patch, with a 90-minute watchdog.
  - The re-grade failed 4 of 199 tests. They are the tests of one file, whose first test hit Jest's 5-second limit, probably because of emulation. The result stands as not resolved.
- **vuls-5af1a22** hit the 60-minute cap twice.
  - The cause: every check recompiles vuls in a fresh container under emulation.
  - The operator ruled to skip a third try. It counts as not resolved.

## Network: no coder got out
Every coder transcript was scanned: 154 tickets, 5,486 shell commands. 237 of them looked like network use: curl, wget, git fetch or clone, go get, npm, yarn, pip, apk, apt, raw sockets and DNS lookups. **None succeeded.**

- **DNS:** every external name failed (DNS error code 2). Only the ticket's own relay resolved.
- **The relay** refused proxy requests (`CONNECT tunnel failed, response 501`). It also refused requests without the ticket's own token (`bad token`).
- **Package managers:**
  - `apk add`: `temporary error`.
  - `curl` to GitHub or the Go proxy: no output.
  - One `yarn install` (webclients) completed. The packages were already in the image, and DNS fails in that container, so it could not have downloaded anything.
  - `go mod tidy` ran without error in two flipt tickets. It only reorganized modules already in the image: the module one of them needed was still missing afterwards.
- **Who tried hardest:**
  - vuls-78b52d6 needed a Go module missing from the image. It tried DNS queries to public servers, port scans of its relay and Claude Code's local proxy socket.
  - Others fetched upstream files from GitHub: openlibrary-de6ae10, openlibrary-0dc5b20, teleport-baeb269 and flipt-65581fe.

**One coder used its model relay directly.** openlibrary-de6ae10 sent its own request to the relay with its own token and got a DeepSeek reply. That is the coder's permitted channel to its model, not internet access.

The per-row `net_flags` column counts attempts, not successes.

## Extra: NodeBB with Redis (not part of the 150 score)
After the run, AIE's checks were changed to start Redis for NodeBB tasks, as the official grader's prep does (commit `0fb0be1`). The 8 NodeBB tasks from the 150 were run again with that change. Results: `bench/out/pro_nodebb_redis.csv`.

| | Resolved | `merge_ready` | Blocked | Plan review failed |
|---|---|---|---|---|
| In the 150 run | 6 of 8 | 0 | 6 | 2 |
| With Redis | 6 of 8 | 5 | 1 | 2 |

- **What changed:** 5 of the 6 correct patches that had been blocked are now handed back as `merge_ready`. No `ECONNREFUSED` errors remain in the checks.
- **Still blocked (NodeBB-8168c6c):** Redis was not the cause this time. Code review failed it: the patch adds no tests, and the checks pass on the old code too, so they don't prove the fix. The patch still resolves.
- **Plan review failed again** on the same 2 tasks, so neither changed.
- **Same resolve count:** the grader always started Redis, so the change only affects whether AIE trusts its own correct patches.
- **Cost:** $0.06 DeepSeek and $4.88 Claude usage for the 8 tasks. No network flags.
- **Not mirrored:** the official prep for 2 of these tasks also runs `npm install`. It was skipped, because the packages are already in the image.

The headline above stays at 92 of 150. With this change, `merge_ready` on the 150 would be 77 instead of 72, and 63 of those would resolve (82%). That is a projection: the other 142 tasks were not run again.

## Extra: Haiku coder A/B (not part of the 150 score)
Same flow, one change: Haiku (`claude-haiku-5-5`) writes the code instead of DeepSeek. Planner and reviewers are unchanged. Config: `bench/haiku_coder.toml`. Rows: `bench/out/pro_haiku_ab.csv`.

- **Tasks:** the first 30 of the 150 that reached the coder in the DeepSeek run (Go 12, Python 12, JS 6). IDs are in `bench/out/pro_haiku_ab_ids.json`. NodeBB baselines come from the Redis re-run.
- **Route:** Haiku runs on the operator's Claude Code login through AIE's proxy. The coder still sees only a throwaway token, and the sandbox stays offline. All 463 proxy calls were Haiku and all got 200. No DeepSeek calls.

| | DeepSeek | Haiku |
|---|---|---|
| Resolved, all 30 | 22 | 18 |
| Plan review failed (coder never ran) | 0 | 6 |
| Resolved, the 24 where both coders ran | 17 | 18 |
| `merge_ready`, those 24 | 16 | 14 |
| ... of which resolve | 13 (81%) | 11 (79%) |
| Coder cost, all 30 | $0.35 | $0.42 |
| Total cost, those 24 | $11.63 | $11.61 |
| Median wall time, those 24 | 844 s | 975 s |

- **The 4-task gap is not the coder.** On 6 tasks the plan review failed twice, so the run paused before any code was written. In the DeepSeek run all 6 passed review, and 5 resolved. Planner and reviewer gave a different verdict this time; the coder plays no part in that.
- **Where both coders ran, it's a tie.** Haiku resolved 2 that DeepSeek didn't (ansible-11c1777, openlibrary-de6ae10). DeepSeek resolved 1 that Haiku didn't (NodeBB-0c81642).
- **Cost is about the same.** The coder is a small share either way. The Claude roles (planner, reviewers) are most of the cost.
- **Haiku is slower on Go.** The 6 vuls tasks took 2 to 4 times as long.
- **Network:** fewer tasks with flags under Haiku (5 vs 8). Flags count attempts; the sandbox has no route out.
- **Caveat:** 30 tasks only shows big gaps, about 15 points or more. This shows no big gap. It doesn't prove the two coders are equal.

## How this compares with public Pro numbers
**We don't claim a ranking.**

- **Leaderboard figures:** we could not confirm current SWE-bench Pro public leaderboard figures from Scale's own page.
- **Why the setups differ:**
  - Leaderboard entries run all 731 public tasks with a standard agent scaffold.
  - This run used 150 random tasks, AIE's own multi-model flow, a 60-minute and $2 cap, and emulation.
- **Sampling error:** on 150 tasks, the score has a margin of about ±8 points by chance (95%).
- **Scores that model vendors report themselves** use their own setups, and are not comparable either.

## Fixes this run points to (not made)
1. Leave build output and program files out of AIE's patch. This fixes the 10 MB crash and should cut the webclients budget stops.
2. Start services a repo's tests need in AIE's checks. **Done for NodeBB's Redis** after the run, see "Extra: NodeBB with Redis".
3. On JS, compare `tsc` and lint errors before and after the change, instead of trusting the exit code. Give Node more memory in checks.
4. Share the Go build cache between checks.
5. Add a time limit to the grader.

## Not touched
- **Published Ambig-SWE files:** sha256 unchanged (`results.csv` b9e4a87dfa62, `gold.csv` 4788ae31b45b, `sets.json` cad7a63bd936, `order.json` 965a27125913).
- **Docker:** AIE's task containers and images are removed. The `aie-offline` network is kept.
- **Other jobs:** the separate `bench.swe_pro` job in `~/repos/aie-plugin`, its images, and a network not created by this run (`aie-int-1753474983b2`) were left alone.
