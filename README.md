# AIE

AIE is a self-hosted autonomous software engineer. You give it a ticket. It gives back a git branch in your local repo that it has checked and judges merge-ready. You still review it. When the ticket leaves out something it can't safely guess, it asks you.

AIE delivers a local Git branch today. GitHub PR delivery is planned.

<picture>
  <source media="(min-width: 700px)" srcset="docs/assets/aie-ticket-wide.gif">
  <img src="docs/assets/aie-ticket-square.gif" alt="Walkthrough: AIE takes a ticket from plan to a checked branch">
</picture>

*A 60-second walkthrough of one ticket, from plan to branch. A real run takes longer.*

## Score

**Ambig-SWE: AIE resolved 41/50 (82.0%) in the original scored run.** The failure line was 61.6%.

50 tasks from Ambig-SWE, graded by the official swebench harness. Details: [docs/RESULTS.md](docs/RESULTS.md) and [docs/RESULTS_CHECK.md](docs/RESULTS_CHECK.md).

**SWE-bench Pro (public set): AIE resolved 92/150 (61.3%) in the original scored run.** 150 random tasks, official Pro grader, on macOS with x86 emulation. Not a leaderboard comparison.

The v4.3 follow-up resolved **11/26 selected tasks**, up from **4/26** on those same tasks in the original run. The fresh-task run has no graded results yet. See the [SWE-bench Pro report](docs/evidence/pro_run150.md) for both the original score and the targeted rerun.

Read it with these limits in mind:

- Ambig-SWE is public. The models may have seen it.
- 50 tasks is small. The score swings about ±14 points by chance.
- The 61.6% baseline (Claude Sonnet 4 in OpenHands, Ambig-SWE Interaction setting) is not like for like. Different agent, reporter and model. Beating it does not isolate what AIE adds.
- AIE asked 0 questions on the 50 tasks. On every task it judged the gaps safe to fill itself: 105 unknowns, all marked proceed. So this score does not test the ask loop. A later check found that on 3 of the 9 failures AIE listed the question that mattered and guessed wrong: the ask threshold was too strict ([docs/QUESTIONS.md](docs/QUESTIONS.md)). v0.3.0 loosens it: on 40 new tasks it asks on about 1 in 8 tickets and resolves the same 34/40 as before, so no gain is shown yet ([docs/evidence/v33_ask.md](docs/evidence/v33_ask.md)).
- The ask loop does work. [docs/evidence/d2_milestone_a.md](docs/evidence/d2_milestone_a.md) shows it on a synthetic ambiguous ticket. It asked two questions and used the answers. That test was not officially graded.
- 13 of the 41 resolved patches are identical to the official fix. Most are 1–3 line fixes. Some may come from the planner model recalling public upstream fixes. We can't tell which, so the score is not adjusted.
- AIE's own gate blocked 4 patches the grader accepted. Broad test runs that already failed before the change counted against it. Fixed in v0.2.0: they now give `needs_verification` (3 of the 4; see [docs/evidence/v32_rerun.md](docs/evidence/v32_rerun.md)). The published score is from `d4-freeze`, before that fix.
- AIE said `merge_ready` on 7 tasks the grader rejected (44 merge_ready, 41 resolved). Review the branch before merging.
- The scored set was not frozen before tuning in the usual sense. The task order was committed first, but the walk revealed the set. This differs from `docs/SPECS.md` section 7.
- Ambig-SWE's authors say its missing information is harsher than in real tickets.
- The run was on a macOS ARM host with x86 emulation. Environment failures count as not resolved.

## Requirements

- macOS. The coder runs in the Seatbelt sandbox.
- Python 3.11 or newer.
- [Claude Code](https://claude.com/claude-code), logged in with your own Claude account.
- 9Router, running locally on port 20128, for the DeepSeek reporter (benchmark only).
- Docker, only for the benchmark.

No API keys. Claude roles, the coder included, use your Claude Code login. DeepSeek goes through 9Router. Claude is never routed through 9Router.

## Install and first run

```sh
git clone <repo-url> && cd aie-oss
python3 -m venv .venv && . .venv/bin/activate
pip install .
```

Store your 9Router client key in the macOS Keychain. The command prompts for the key:

```sh
security add-generic-password -s 9router-local-client-key -a "$USER" -w
```

Config is optional. AIE has built-in defaults; to change them, create `~/.aie/aie.toml` (format in `docs/SPECS.md` section 1).

Try it on the example repo. Copy it somewhere outside any temp directory and make it a git repo:

```sh
cp -R examples/tiny-repo ~/tiny-repo && cd ~/tiny-repo
git init && git add -A && git commit -m init
aie run "slugify collapses repeated spaces into a double dash: slugify('Hello  World') returns 'hello--world'. It should produce a single dash: 'hello-world'."
aie status
```

`aie run` prints a ticket id and works in the background. `aie status <id>` shows the step, any pending question and the spend. The work lands on branch `aie/<id>`. Other commands: `aie answer`, `aie revise`, `aie verify`, `aie resume`, `aie stop`.

## Use from Claude Code

See [AIE.md](AIE.md). It tells Claude Code how to start a ticket, relay questions to you word for word, record them on the Jira issue when the ticket came from Jira, and report the result.

## How it works

1. The planner (Claude Opus 5.5) reads the repo and writes a plan: checks, files, and a list of unknowns.
2. If an unknown is not safe to guess, AIE pauses and asks you. Your answer goes back into the plan.
3. The plan reviewer (Claude Sonnet 5.5) checks the plan. A weak plan goes back to the planner.
4. The coder (Claude Haiku 5.5, on your login through AIE's proxy) works in a sandboxed clone of the repo.
5. AIE applies the patch in a fresh clone, commits it to `aie/<id>`, and runs the planned checks, also against the base commit.
6. The code reviewer (Claude Sonnet 5.5) reviews the diff. If it finds problems, the coder gets one repair attempt.
7. Handback: the outcome is `merge_ready`, `needs_verification`, `blocked` or `stopped`, with a summary file.

![How AIE works a ticket: plan, ask, review, implement, verify, hand back](docs/assets/aie-flow.gif)

*Animated overview. [Interactive version](docs/assets/aie-flow.html): download and open it to hover, step through and switch to dark mode.*

More in [docs/DESIGN.md](docs/DESIGN.md). The [product planning documents](docs/planning/README.md) cover the requirements, design, technical contracts, and delivery plans.

## Reproduce the benchmark

Needs the `bench` extra, Docker, and the same Claude and 9Router setup.

```sh
pip install -e '.[bench]'
# bench.scored resumes from committed results, so reset to before the scored run first:
git checkout d4-freeze -- bench/out/results.csv bench/out/gold.csv bench/out/sets.json
python -m bench.scored    # picks the 50 tasks, runs AIE and grades it with swebench
python -m bench.score     # computes the headline and writes docs/RESULTS.md
```

The published run cost about $13. It took about 2.5 hours of summed task time, about 2.1 hours wall-clock on 2 workers.

`python -m bench.check` (the results check) reads the AIE ticket folders in `~/.aie/tickets/`. It works only on the machine that ran the benchmark.

## License

Apache-2.0. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES).
