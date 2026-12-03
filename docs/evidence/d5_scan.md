# D5 secret and private-material scan

Scope: working tree (`git ls-files -co --exclude-standard`, 63 files) and full history (`git log -p --all`, 63 commits). Counts and file names only; no matched values are recorded.

## Result
| Check | Working tree | History |
|---|---|---|
| Key patterns (`sk-`, `ghp_`, `AKIA`, long `Bearer`) | 0 | 0 |
| `-----BEGIN`, `sk-ant-`, `github_pat_`, `api_key=` | 1 file each: `docs/PLAN_D5.md` (the task text naming the patterns, no values) | 1 hit each, same text |
| Local 9Router key (Keychain value, fixed-string match) | 0 | 0 |
| env files tracked or untracked-not-ignored | 0 | 0 |
| `<company>` (capitalised) | 0 | 0 |
| `<company>` / `@<company domain>` | `docs/PLAN_D5.md` only (mentions the email as scan target) | 65 lines: 63 commit author/committer lines plus 2 in `docs/PLAN_D5.md` |
| `/Users/`, `<username>` | `docs/PLAN_D5.md` only (pattern list) after the fix | 4 lines: `docs/D1_LEDGER.md`, `docs/D2_LEDGER.md`, `docs/evidence/d1_e2e.md` (since replaced with `~`), `docs/PLAN_D5.md` |

## Fixed in the working tree
Home paths replaced by `~` in `docs/D1_LEDGER.md`, `docs/D2_LEDGER.md`, `docs/evidence/d1_e2e.md`. The generators (`bench/score.py`, `bench/check.py`) emit no home paths, so `docs/RESULTS.md` and `docs/RESULTS_CHECK.md` needed no change.

## For the operator (push-time decision)
- All 63 commits have author and committer `<author email>`.
- Old home paths in the three docs above remain in earlier commits (history is not rewritten).
- Options: (1) push as-is; (2) `git filter-repo --email-callback` to change the email (can also scrub the old paths); (3) publish one squashed commit.
- `.superpowers/` is gitignored, so it is not published.
- `src/aie/` and `prompts/` are frozen and were scanned: no hits.
