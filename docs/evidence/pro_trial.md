# SWE-bench Pro v1 trial: not a score

**Verdict: AIE can't run on Pro until the coder sandbox is offline.** In one trial task the coder cloned the upstream repo and searched its history for the fix. The grading harness, the git-history cleanup and the image handling all work.

## Setup
- **Tasks:** Pro v1 public set, 731 tasks.
  - Data: `ScaleAI/SWE-bench_Pro`, config `v1`, revision `2d52cb3`.
  - Order: fixed-seed shuffle (`bench/out/pro_order.json`, seed 20261204). The trial is the first 10.
- **Tickets:** `problem_statement` + `## Requirements` + `## Interface`. No questions allowed: each ticket starts in "no further questions" mode.
- **Grading:** the official `swe_bench_pro_eval.py`, vendored at `66f9276`, run with local Docker and per-task run scripts and parsers. Network is on during grading, as in the official setup.
- **Runner:** `bench/pro.py` (`python -m bench.pro sanity N` / `run N`).

## Sanity on the 10 trial tasks ($0 model spend, `bench/out/pro_sanity.csv`)
- **Official fix:** resolves 10/10.
- **Empty patch:** resolves 0/10.
- **Git history:** v1 images ship the full upstream history, including the fixing commit.
  - The cleanup (`PREP`) drops every ref, stash and reflog, then garbage-collects.
  - After it, the fixing commit and every commit newer than the base are gone on 10/10.
- **Claude binary:** 1 of the 10 images is Alpine (musl). It now uses the musl build of the same pinned Claude 2.1.335, chosen per image. With that, it starts on 10/10.

## AIE trial (`bench/out/pro_trial.csv`)
The trial stopped itself after 3 tasks: the average "cost" passed the $1 per task limit (see Cost below).

| Task | Lang | Grader | AIE outcome | Cost (Claude + DeepSeek) | Note |
|---|---|---|---|---|---|
| vuls-78b52d6 | Go | resolved, **contaminated** | blocked | $0.83 | **The coder cloned `github.com/future-architect/vuls` and searched its history for the fix.** Not counted. AIE blocked it because its own checks run offline and `go build` needed modules from the internet. |
| webclients-6dcf0d0 | JS | resolved | paused: budget | $2.83 | One plan revision and 2 coder attempts. It went past the $2 budget before the pause, but the patch from that point resolves. No network use found. |
| webclients-8be4f6c | JS | not resolved | paused: operator | $0.81 | Plan review failed twice (an unclear CSS approach), so no code was written. |

## What has to change before a Pro run
1. **An offline coder.** The coder container uses Docker's default network so it can reach AIE's model proxy on the host, which means it can reach the whole internet too.
   - On Ambig-SWE this was only audited (the `net_flags` column).
   - On Pro, Go and JS work invites `go get`/`npm` use, and one coder went straight to upstream.
   - The official Pro protocol runs agents with no network except the model endpoint. AIE has to match that, with nothing but the proxy reachable.
2. **AIE's own checks need Go/JS dependencies.** Check containers run with `--network none`. Pro images don't hold every module a patch may need, so `go build` fails offline even when the graded patch is fine. The official grader runs tests with network on.
3. **Cost.** `claude_usd` is the equivalent cost of Claude usage on the operator's own Claude Code login, not a bill. The money actually spent is DeepSeek, about $0.04 for all 3 tasks.
   - Claude usage is about 10x Ambig-SWE's per task, mostly the Opus planner and Sonnet reviewers on large repos.
   - The $1 stop rule counted Claude-equivalent cost.

## Not touched
- **Published Ambig-SWE files:** sha256 unchanged.
- **Docker:** no AIE containers or images are left.
- **Other images:** 5 `jefzda/sweap-images` images on the machine belong to a separate SWE-bench Pro job, `bench.swe_pro` in `~/repos/aie-plugin`. They were left alone.
