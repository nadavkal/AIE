# Using AIE from Claude Code

AIE turns a ticket into a verified, merge-ready git branch. You drive it with the `aie` command; it works in the background.

1. Start: `aie run "<ticket text>" --repo <path>` (repo defaults to the current dir, must be a git repo). It prints a ticket id.
2. Poll: `aie status <id>`. Repeat every minute or so until the status is `done` or `paused`.
3. If it prints `question N: ...`, show that question to the user word for word. Wait for their reply.
4. Pass their reply with `aie answer <id> "<their answer>"`. Never answer on the user's behalf, never guess.
5. Paused with reason `budget` or `operator`: tell the user, and ask before running `aie resume <id>`.
6. Done: read the `summary:` path from `aie status <id>` and report that file to the user. The work is on branch `aie/<id>`.
7. Outcome `needs_verification`: ask the user to check the branch, then record it with `aie verify <id> pass|fail "<note>"`.
8. Change requests from the user: `aie revise <id> "<what to change>"`. To abandon a ticket: `aie stop <id>`.

## Jira tickets
If the user started the ticket from a Jira issue, note its key (e.g. `ABC-123`) and record each question and answer on that issue as a comment, using the user's Atlassian/Jira connector. If no connector is available, say so once and skip the comments. Never post to a key you guessed, and post nothing for tickets that didn't come from Jira.
- At step 3: comment `AIE question N: <question>`, word for word.
- At step 4: comment `Answer to AIE question N (from <who answered>): <answer>`, word for word.

Exit codes: 0 ok, 2 bad input (read the message), 3 ticket not found. `aie status` with no id lists all tickets.
