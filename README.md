# AIE

AIE is a self-hosted autonomous software engineer. You give it a ticket. It gives back a verified, merge-ready git branch in your local repo. When the ticket leaves out something it can't safely guess, it asks you.

Local only today. Delivery to GitHub comes next.

## Score

**AIE resolved 41/50 (82.0%) — failure line 61.6%**

50 tasks from Ambig-SWE, graded by the official swebench harness. Details: [docs/RESULTS.md](docs/RESULTS.md) and [docs/RESULTS_CHECK.md](docs/RESULTS_CHECK.md).

Read it with these limits in mind:

- Ambig-SWE is public. The models may have seen it.
- 50 tasks is small. The score swings about ±14 points by chance.
- The 61.6% baseline (Claude Sonnet 4 in OpenHands, Ambig-SWE Interaction setting) is not like for like. Different agent, reporter and model. Beating it does not isolate what AIE adds.
- AIE asked 0 questions on the 50 tasks. On every task it judged the gaps safe to fill itself: 105 unknowns, all marked proceed. So this score does not test the ask loop.
- The ask loop does work. [docs/evidence/d2_milestone_a.md](docs/evidence/d2_milestone_a.md) shows it on a synthetic ambiguous ticket. It asked two questions and used the answers. That test was not officially graded.
- 13 of the 41 resolved patches are identical to the official fix. Most are 1–3 line fixes. Some may come from the planner model recalling public upstream fixes. We can't tell which, so the score is not adjusted.
- AIE's own gate blocked 3 patches the grader accepted. A fix is planned.

## Requirements

- macOS. The coder runs in the Seatbelt sandbox.
- Python 3.11 or newer.
- [Claude Code](https://claude.com/claude-code), logged in with your own Claude account.
- 9Router, running locally on port 20128, for the DeepSeek models.
- Docker, only for the benchmark.

No API keys. Claude roles use your Claude Code login. DeepSeek goes through 9Router. Claude is never routed through 9Router.

## Install and first run

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e .    # editable: AIE reads prompts/ from this checkout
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

See [AIE.md](AIE.md). It tells Claude Code how to start a ticket, relay questions to you word for word, and report the result.

## How it works

1. The planner (Claude Opus 5.5) reads the repo and writes a plan: checks, files, and a list of unknowns.
2. The plan reviewer (Claude Sonnet 5.5) checks the plan. A weak plan goes back to the planner.
3. If an unknown is not safe to guess, AIE pauses and asks you. Your answer goes back into the plan.
4. The coder (DeepSeek v4.1 flash, via 9Router) works in a sandboxed clone of the repo.
5. AIE applies the patch in a fresh clone, commits it to `aie/<id>`, and runs the planned checks, also against the base commit.
6. The code reviewer (Claude Sonnet 5.5) reviews the diff. If it finds problems, the coder gets one repair attempt.
7. Handback: the outcome is `merge_ready`, `needs_verification`, `blocked` or `stopped`, with a summary file.

More in [docs/DESIGN.md](docs/DESIGN.md).

## Reproduce the benchmark

Needs the `bench` extra, Docker, and the same Claude and 9Router setup.

```sh
pip install -e '.[bench]'
python -m bench.scored    # picks the 50 tasks, runs AIE and grades it with swebench
python -m bench.score     # computes the headline and writes docs/RESULTS.md
python -m bench.check     # the results check
```

The published run cost about $13 and took about 2.5 hours on 2 workers.

## License

Apache-2.0. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES).
