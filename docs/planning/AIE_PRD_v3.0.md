# AIE PRD v3.0

**Date:** 2026-12-03 | **Status:** approved by operator 2026-12-03 | **Supersedes:** product direction of `AIE_PRD_v2.3.md` (kept unchanged as history)

Tags: **[decided]** = operator said so. **[proposed]** = assistant's call, open to correction.

## 1. What AIE is

AIE is an open-source (Apache 2.0), self-hosted autonomous software engineer. It takes a ticket and delivers a change that is verified and ready to merge. It handles unclear tickets by checking the repo first, then asking the right person only when the answer would change the fix. **[decided]**

It is a standalone runtime. It is not a Claude Code plugin and not a general agent framework. The runtime (plain code, not an LLM) owns state, budgets, permissions and side effects. Fresh, isolated agents do the thinking and coding. **[decided]**

## 2. Why

Coding agents misread goals, forget constraints, overbuild, and claim success without proof. AIE's bet is that two things fix much of this: resolving missing requirements before coding, and checking the result independently. **[decided, from v2.3 thesis]**

M0 (Nov to Dec 2026) taught us to ship real end-to-end slices early, not build test infrastructure first. **[decided]**

## 3. Users

- **MVP user:** the operator (Nadav), on a private local test repo. **[decided]**
- **Launch users:** any developer who self-installs it. **[decided]**

## 4. Releases

| Release | Ends with | Platform |
|---|---|---|
| **MVP** | A verified, merge-ready **local branch**. No GitHub. | macOS Apple Silicon **[decided]** |
| **GitHub delivery** | PR opened, CI passes, review comments addressed | **[decided, after MVP]** |
| **Public launch** | Self-installable, with a published Ambig-SWE score | macOS ARM + Linux x86 **[decided]** |

Order: MVP, then GitHub delivery, then public launch. **[decided]**

## 5. MVP requirements

### 5.1 Input and control
- **R1.** You give a task as plain text, or as a path to a local Markdown file. **[decided]**
- **R2.** You start and steer a run from a CLI, or from inside Claude Code. Claude Code shows progress and passes your answers back. The run continues if you close the Claude Code session. **[decided]**

### 5.2 Clarification
- **R3.** AIE checks code, tests and docs first. It asks only when two plausible answers would lead to different behavior and the repo can't settle it. **[decided]**
- **R4.** Routing exists from v1. AIE picks who to ask from a local contact list. In the MVP the list holds only the operator. In benchmark runs, the Ambig-SWE simulated reporter answers. **[decided]**
- **R5.** While waiting for an answer, AIE pauses the work that depends on it. Once answered, it resumes the same run with no new approval, as long as the answer stays within scope and budget. **[decided]**

### 5.3 Roles and models
- **R6.** Three roles: planner, implementer and reviewer. Each has its own model setting, chosen before the run. The same model may fill more than one role. **[decided]**
- **R7.** The MVP uses one model connection: the operator's Claude account through Claude Code, with no API key. **[decided]**
- **R7a. Model routes:** Claude models only through the user's own Claude account (unmodified Claude Code login). DeepSeek only through 9Router. Never Claude models through 9Router. **[decided 2026-12-03]**

### 5.4 Plan gate
- **R8.** A fresh agent, with none of the planner's conversation, reviews each plan. It sees the ticket, repo evidence, clarification answers, the plan, and the scope and budget. It judges whether the goal is clear and the plan is feasible. **[decided]**
- **R9.** If it finds a gap, the planner gets one revision, and a fresh agent reviews again. If the gap remains, AIE brings it to you. Otherwise, work starts without your approval. **[decided]**

### 5.5 Verification and "merge-ready"
- **R10.** Every candidate commit gets independent automated checks. A fresh code reviewer is added only when the checks leave an important question open, such as whether the change matches the clarified intent or might break existing behavior. **[decided]**
- **R11.** "Merge-ready" requires evidence that **this exact commit** delivers the requested behavior. Passing unrelated tests or a reviewer's approval is not enough. **[decided]**
  - For a bug, the best evidence is a check that fails on the original commit and passes on the fix. **[decided]**
  - When a behavior needs human judgment, your recorded verdict counts as "human-verified". Your time is logged. **[decided]**
  - If AIE can't verify, the branch is marked "needs verification", with exactly what remains. **[decided]**
- **R12.** Test quality beats test count. Test count is never a success metric. **[decided]**

### 5.6 Failure, budget and recovery
- **R13.** On a failed check: one targeted repair. After that, AIE retries only if it has a different approach that fits the budget. Otherwise it pauses and explains the blocker. Environment failures are handled separately from code failures. **[decided]**
- **R14.** Each ticket has a default budget you can override. AIE pauses before starting an attempt it can't afford, shows what it spent, and lets you raise the limit or stop. **[decided]**
- **R15.** Cost is shown as estimated dollars at public API list prices, for every run, including failed attempts. **[decided]**
- **R16.** If the Mac sleeps or AIE crashes, it resumes from the last finished step. It never repeats paid work or side effects that already finished. **[decided]**

### 5.7 Safety
- **R17.** Coding agents can't reach host files, secrets or the network, except the model connection. **[decided]** Benchmark tasks: the task's own Docker container, on the default Docker network (public benchmark repos only; the 9Router key never enters the container) **[decided 2026-12-03, Design v3.1]**. Local repos: a git worktree with Claude Code's sandbox. Claude planning and review roles run on the host with read-only tools and the user's own login. **[decided 2026-12-03, replaces 'always Docker']**
- **R18.** Approving a task authorizes the whole ticket, within its scope and budget, up to a merge-ready local branch. You keep merge authority. **[decided]**

### 5.8 Handback
- **R19.** At handback you see: what changed, how it was verified, anything still needing your judgment, elapsed time, and estimated cost. **[decided]**
- **R20.** You can request changes through the CLI or Claude Code. AIE revises and re-verifies the new commit under the same ticket. **[decided]**

## 6. MVP acceptance (proof it works)

1. **Milestone A.** One Ambig-SWE ticket where the reporter's answer actually changes the fix. AIE asks the simulated reporter, gets the answer, and produces a local commit that passes the task's official checks. AIE's question and the answer are recorded. **[decided]**
2. **Milestone B.** A small feature request on a local copy of a small, real open-source project. AIE delivers a merge-ready branch, gets one realistic review comment from the operator, addresses it, and verifies the revised commit. **[decided]** Python project. **[proposed]**

## 7. Launch success measure

- **Primary:** one absolute resolve rate on **50** frozen held-out Ambig-SWE tasks (cut-down ticket, simulated reporter available). **[decided]**
- **Failure line:** below **61.6%**, Claude Sonnet 4's resolve rate in Ambig-SWE's Interaction setting. **[decided 2026-12-03, replaces 41.8%]**
  - **Derivation:** paper Table 1 (arXiv 2502.13069 v3). The 12.24% of tasks that got file info resolved at 67.24%. The other 87.76% resolved at 60.82%. Weighted together, that's 61.6%.
  - **Why 41.8% was dropped:** it didn't match the Interaction setting. The authors' data files have only Sonnet 3.5, at 39.8% Interaction.
- **Simulated reporter:** Ambig-SWE's user-proxy prompt and inputs (full issue, hints, files to modify), with a cap of 3 answers. **[decided]** It runs on a Claude model through the Claude account, or DeepSeek through 9Router, instead of the original GPT-4o, because there's no API key and 9Router has no GPT-4o route. **[decided; see R7a. The exact model is chosen in design.]**
- **Tuning set:** 20 separate Ambig-SWE tasks, frozen before tuning, and never overlapping the 50. **[proposed]**
- **Where it runs:** on the operator's machine, in Docker, using x86 emulation where task images need it. Models follow R7a (Claude through the Claude account, DeepSeek through 9Router), with no API keys. **[decided]**
- **Known limits, stated in the release:**
  - On 50 tasks the score swings about ±14 points by chance.
  - AIE runs newer models than Sonnet 4, so beating 61.6% doesn't isolate what AIE adds.
  - Comparability gaps with the published baseline: it ran in OpenHands, not AIE; its reporter used GPT-4o, not Claude; and its reporter answered every time the agent paused, not only when asked.
  - Ambig-SWE is public, so models may have seen it.
  - Its authors say its missing information is harsher than in real tickets.
  - Emulated-x86 environment failures are reported separately.

  **[proposed wording]**

## 8. Tracked for every run [decided unless noted]
- Verified resolution (yes / no / needs verification), plus a failure category: agent, requirements, environment, harness, grader, authorization or accounting.
- Estimated dollars, including failed attempts.
- Elapsed time, and the operator's actual minutes (estimates are never presented as actual).
- Questions asked, who they went to, and whether the answer changed the fix. **[proposed]**

## 9. Final product (after launch, not MVP) [decided]
- Autonomous mode: runs locally or on a remote server, picks up tickets assigned to chosen users, and works them to completion.
- GitHub issues and PRs, plus Jira. Slack and Teams for questions.
- Codex and Antigravity integration, in addition to Claude Code.
- OpenRouter and 9Router as model providers.
- Estimates the impact of each change. When repo policy allows, it tests and auto-merges low- and medium-impact changes.
- Mac, Linux and Windows (WSL2); AMD64 and ARM64.

## 10. Non-goals for MVP [decided unless noted]
- No GitHub, Jira, Slack or Teams.
- No merge or deploy.
- No Linux x86 support required.
- No adaptive model routing. **[proposed]**
- No UI or dashboard. **[proposed]**
- No new benchmark corpus building. Only existing benchmarks with their own harnesses. **[proposed, from M0b lesson]**

## 11. Anti-goal
- AIE scores below the published Claude baseline (61.6%) on Ambig-SWE. **[decided]**
- Also out of bounds: claiming success without evidence, unauthorized external writes, or hiding costs or failures. **[decided, from v2.3]**

## 12. Open-source scope [decided]
- Only new product code goes public. The M0 experiment code and evidence stay private.
- Apache 2.0, with third-party notices kept.

## 13. Open items to resolve
1. **Deadline: RESOLVED.** Public launch by **2026-12-09**. **[decided]**
2. **Terms:** confirm that Anthropic's terms allow automated benchmark runs on a Claude subscription, and that usage limits can absorb about 70 tasks × 3 roles. **[design step]**
3. **Spec Kit:** decide whether to reuse its runtime, only its methodology, or neither. **[design step, via spike]**
4. **Failure-line value: RESOLVED.** 61.6% (Table 1, Interaction). **[decided]**

## 14. Risks
- **Deadline.** Launch is set for 2026-12-09, against an earlier estimate of about 14 days. To fit, the benchmark run (about 70 tasks, emulated x86) must start by about day 4. The Spec Kit spike must stay within half a day. Any slip lands first on GitHub delivery or on launch polish. **[proposed]**
- **Speed.** x86 emulation on Apple Silicon may be slow, and some task images may fail.
- **Usage limits.** Subscription limits may throttle benchmark runs.
