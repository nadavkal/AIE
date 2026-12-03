# SDD ledger — plan: /Users/nadavkal/repos/aie-oss/docs/PLAN_D0-D1.md
Spec: docs/DESIGN.md + docs/SPECS.md

Task 1: complete (commits 5c5ebce, done inline before SDD start)
Task 2: complete (commits 5f4b853, done inline; prefetch running in background)

Ruling: work on main of the new local-only repo aie-oss — operator approved this repo and "local only", no remote — cost if wrong: trivial, move to a branch.
Ruling: per-task review only for safety tasks 4 (proxy), 7 (workspace/sandbox), 8 (checks), 9 (pipeline); routine tasks 3, 5, 6, 10 are verified by their tests plus the D1 end-to-end gate — operator's standing "avoid over-engineering" instruction and earlier agreement overrides the skill's review-every-task default — cost if wrong: a bug in a routine file found later in Task 11.
Ruling: implementers are Claude subagents (sonnet for routine, opus for safety) rather than DeepSeek workers — wiring DeepSeek dev workers costs time the 6-day schedule doesn't have — cost if wrong: slightly higher dev spend on the subscription.
Preflight: plan Task 3 test_plan_validation uses kind field; SPECS §3 updated to match (commit c097d01 in aie repo). No other conflicts found.
Task 3: complete (commits ed157d1..dc4e9ad, no review per ruling)
Parked: role entry without "model" raises KeyError not ConfigError — minor, fix if it bites
Ruling: claude role results saved as <step>.claude.json (plan.claude.json, plan_review.claude.json, code_review.claude.json) so cost.write can sum them — names chosen at Task 5, pipeline (Task 9) must write them — cost if wrong: Claude cost reads 0.
Task 5: complete (commit 9ab348f, no review per ruling)
Task 4: complete (commits dc4e9ad..8436e95, review clean: approved, minors only)
Cannot-verify (carried to Task 7 live probe): real Claude Code via proxy — count_tokens path 404, background haiku model 403 (set ANTHROPIC_SMALL_FAST_MODEL/ANTHROPIC_DEFAULT_HAIKU_MODEL to DeepSeek), HTTP/1.0 close-delimited SSE, real 9Router bearer, read_key on real Keychain.
Task 6: complete (commit 8032fc4, no review per ruling)
Parked: prompts are short originals, not closely Spec Kit-derived — revisit on D3 tuning; THIRD_PARTY_NOTICES Spec Kit line may be removed if nothing is adapted.
Controller fix: planner prompt 'to' field = recipient, not default answer (commit 21c33da).
Task 7: review 1 — Needs fixes: I1 host env leaks to coder; I2 coder can rewrite real repo refs (shared .git); I3 coder-writable .git file trusted by later host git (escape).
Ruling (plan defect, load-bearing for Tasks 8-9): coder never touches the real repo and the host never runs git in a coder-touched dir. Coder works in a throwaway `git clone --local` at base_sha (its .git is untrusted, may be used freely by the coder). Patch = `diff -ruN --exclude=.git <snapshot> <coder_dir>` (no git). Verify dir = fresh trusted `git clone --local` of the real repo at base_sha; runtime does `git apply` + commit there, then `git -C <real repo> fetch <verify_dir> HEAD:refs/heads/aie/<id>` BEFORE any untrusted check runs; checks then run sandboxed in verify dir. — Why: closes I2 and I3 by construction, simpler than ref audits — Cost if wrong: binary file changes are dropped from the patch (diff text-only); acceptable for MVP.
Task 7: minor (deferred): /tmp writable by sandboxed Bash; --allowedTools without paths (one layer); snapshot export-ignore can hide files from Claude roles.
Task 7: fix round 1/5 (I1, I2, I3 + 2 minors addressed by implementer; new finding N1: repo under /tmp is coder-writable → host fetch would run coder hooks; commits 5607027..b663a28)
Ruling N1: refuse repos (realpath) under sandbox-writable temp roots: /tmp, /private/tmp, /var/tmp, /private/var/tmp, and realpath($TMPDIR) — simplest, no new probe needed — cost if wrong: users must keep repos outside temp dirs (normal).
Task 7: fix round 2/5 (N1 addressed; commits b663a28..9333749)
Task 7: complete (commits 21c33da..9333749, re-review: all 6 findings addressed)
Task 7: minor (carried to Task 9): verify_checkout raises CalledProcessError on empty patch → pipeline must treat as failed verify "no change".
Task 7: minor (carried to Task 9, security): extract_patch must refuse files with st_nlink > 1 (hardlink could pull a host secret into the patch) and skip non-regular files (FIFO hang).
Task 7: minor (deferred): extract_patch header rewrite ambiguity on content lines starting with "-- <abs path>"; gitfile/.git pointing into /tmp bypasses check_repo_location; no committed tests for workspace functions (3-file rule).
Ruling (Task 8, plan-mandated `bash -lc`): switch to `bash -c` — login shell reorders PATH so `python3` becomes /usr/bin/python3 3.9 without pytest; spec intent is that checks run with the configured python — cost if wrong: none.
Task 8: minor (deferred): checks can signal other user processes (kill -9 -1) — try (deny signal (target others)) later; interpreters under ~ (repo .venv) can't run in check sandbox — MVP limitation for local repos; output not size-capped.
Task 8: review 1 — Needs fixes: I1 /dev/tty regex lets checks write to operator terminals; I2 background processes outlive run() on normal path.
Task 8: minor (folded into round 1): killpg ProcessLookupError guard; network test assert exit in (6,7).
Ruling (design gap, carried to Task 9): a fails_on_base check that names a test file added by the patch "fails on base" trivially. Base clone gets the patch's TEST-file hunks applied (paths matching tests/, test_*.py, *_test.py, conftest.py), not the source hunks — like SWE-bench applying the test patch. If no test hunks exist, base clone is plain base_sha. — cost if wrong: a check counted as proving the bug when it doesn't; same as before, no worse.
Task 8: fix round 1/5 (I1, I2 + minors addressed per implementer; commits a0016cf..ccba628)
Task 8: complete (commits 338662e..ccba628, re-review: all addressed)
Task 8: minor (deferred): /dev/tty* readable (not writable).
Task 10: complete (commit be2ec47, no review per ruling; revise writes attempt-N/feedback.md which pipeline reads at line 222)
Task 9: review 1 — Needs fixes: I1 _classify flags auth on successful replies (spend lost, loop); I2 gitignored/generated files in patch enter verify dir but not commit (+ spurious code review); I3 base 126/127 counts as bug proof and skips review; I4 (plan-mandated) plan_revisions shared by ask and review; I5 ticket stuck 'running' after crash at handback.
Ruling I4: DESIGN §4.3 binds — count ask rounds separately (ask_rounds), plan_revisions only for review fails — cost if wrong: one extra planner call.
Ruling I2: after verify_checkout commits, run `git clean -fdx` in the verify dir (still trusted, before any check) so checked tree == commit; compute touched files from `git diff --name-only <base_sha> <sha>` there (trusted) instead of parsing the patch.
Folded minors: skip budget check for verify/handback; exception path writes cost + summary; RoleError → paused(operator) not blocked; validate plan field types (cmd str, goal non-empty, unknowns dicts, gaps list) → invalid counts as review fail; needs_verification when checks couldn't run (126/127/None) but none failed; CLI refuses to start a second runner when state pid is alive.
Task 9: fix round 1/5 (I1-I5 + minors addressed per implementer; commits 1a14c0f..41c1c3b)
Task 9: complete (commits ccba628..41c1c3b, re-review: all addressed)
Controller one-line fix: cli runner guard checks status == running (pid reuse) — 81dc16f
Task 9: minor (deferred): I5 fallback trusts summary.md written by exception path; base gets gitignored test hunks; numeric gaps TypeError; ask-loop operator pause is a dead end (answer finds no question, revise needs plan_review.json); cmd_stop killpg on stale pid.
Task 11 live run 1: planner $4.98 (user plugins/MCP loaded, ~100K tokens/turn) → paused(budget). Fix 3f: READ_ONLY adds --strict-mcp-config --restricted --setting-sources '' (8cd0de2). Probe: 279,657 → 6,219 tokens.
Task 11: complete — D1 gate met (ticket 20261203-163747-e355 merge_ready, $0.098, 0.8 min); commit 66c3db0
Task 11: minor (deferred): summary What-changed uses raw patch (lists .pytest_cache); use touched.json.
Final review (5f4b853..66c3db0): Needs fixes — C1 snapshot via git archive (export-subst/export-ignore → non-empty patch, apply fails on setuptools_scm repos); I1 junk files in patch, reviewer/summary read raw patch; I2 upstream outage recorded as agent failure; I3 second ask round dead-ends; I4 aie stop leaves children, overwrites done outcome; I5 pipeline untested.
Ruling I3: when ask cap is hit, re-plan with "no further questions — proceed on your best assumption, record it as proceed" (never pause in that path) — cost if wrong: an assumption the user would have answered differently.
Ruling I2: attempt with zero successful upstream responses (proxy logs HTTP status) → paused(operator) with reason text "model gateway unreachable"; bench later maps it to category harness.
Final fix wave: commits 66c3db0..229a0c7, 30 tests pass
Final fix wave re-review: all addressed; hardening 15a58df. D1 COMPLETE.
