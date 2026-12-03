# D2 gate: Milestone A (2026-12-03)

## Real Ambig-SWE tuning tasks (official grades, swebench 4.1.0)

```
instance_id,set,resolved,aie_outcome,questions_asked,deepseek_usd,claude_usd,wall_s,failure_category,ticket
django__django-14404,tune,True,merge_ready,0,0.001737,0.149909,224,,20261203-174405-30b2
django__django-15104,tune,True,merge_ready,0,0.000753,0.118426,127,,20261203-175702-da01
django__django-14539,tune,True,merge_ready,0,0.000917,0.117039,141,,20261203-175926-783a
pytest-dev__pytest-7236,tune,True,blocked,0,0.003123,0.210567,241,,20261203-175915-6521
```

4/4 officially resolved. AIE asked **0** questions on all 4: on each, the planner listed unknowns and settled them from the repo with file:line evidence (e.g. pytest-7236). Candidates 2-4 were picked because asking helped Claude 3.5 in the authors' data. pytest-7236: AIE's code reviewer blocked its own patch (coder also edited tox.ini); the official grader still resolved it.

So Milestone A as written (a recorded question on a real task) was **not met** after the plan's 3-candidate limit. Operator decision 2026-12-03: test the ask loop only.

## Ask-loop mechanical test (synthetic ambiguous ticket, real django-15104 container; not officially graded)

Ticket 20261203-183603-ce48. Text deliberately withheld the new argument's name and default; the simulated reporter (FakeUser prompt, DeepSeek via proxy) held them.

**Bug found and fixed:** the first run paused for answers, then the reporter crashed parsing the reply — 9Router always answers as `text/event-stream`, even when streaming isn't requested. Fixed in bench/reporter.py (commit below); live reply test returned 'ok'.

### Questions
```
{"n": 1, "to": "default", "text": "What is the exact name of the new slugify() keyword argument that downstream code passes, and what is its default (e.g. '-' or None meaning '-')? The ticket says two different names are in use and behave differently. Which one should Django's slugify accept?", "ts": "2026-12-03T16:36:33+00:00"}
{"n": 2, "to": "default", "text": "Should the new argument be keyword-only, or allowed as the third positional argument?", "ts": "2026-12-03T16:36:33+00:00"}
```
### Reporter answers
```
{"n": 1, "text": "`sep`. Default `'-'` (literal string, not None). Downstream calls `slugify(x, sep='_')` \u2192 `'hello_world'`. Only `sep` in ticket; no second name. Accept `sep`.", "ts": 1796315840.2317739}
{"n": 2, "text": "Third positional allowed. Signature in ticket: `slugify(value, allow_unicode=False, sep='-')`. No `*` before `sep`.", "ts": 1796315841.433005}
```
### Re-plan used the answers
```
proceed | Keyword name and default? | Answered in Q1: `sep`, default literal '-'
proceed | Keyword-only or positional? | Answered in Q2: third positional allowed, no '*'
proceed | With a custom sep, should hyphens already in the input be converted to sep? | django/utils/text.py:398 already treats '-' and whitespace runs the same way and collapses them into the separator; the user's example 'hello_world' fits this. Converting keeps the existing rule.
proceed | Should the template filter |slugify accept a separator argument? | The ticket only covers django.utils.text.slugify; django/template/defaultfilters.py:249 calls _slugify(value) and keeps working unchanged.
```
### Evidence (head = patched, base = test hunks only)
```
0 head python -c "import sys; sys.path.insert(0,'.'); from django.utils.text import slugify; assert slugify('Hello, World!', sep='_') == 'hello_world', slugify('Hello, World!', sep='_')"
0 head python -c "import sys; sys.path.insert(0,'.'); from django.utils.text import slugify; assert slugify(' a  b- c ', False, '_') == 'a_b_c'"
0 head cd tests && python runtests.py utils_tests.test_text.TestUtilsText.test_slugify_sep
0 head cd tests && python runtests.py utils_tests.test_text template_tests.filter_tests.test_slugify
1 base python -c "import sys; sys.path.insert(0,'.'); from django.utils.text import slugify; assert slugify('Hello, World!', sep='_') == 'hello_world', slugify('Hello, World!', sep='_')"
1 base python -c "import sys; sys.path.insert(0,'.'); from django.utils.text import slugify; assert slugify(' a  b- c ', False, '_') == 'a_b_c'"
1 base cd tests && python runtests.py utils_tests.test_text.TestUtilsText.test_slugify_sep
```
Result: done / merge_ready, ask_rounds 1, $0.264 total (Claude $0.262, DeepSeek $0.0015), 83 s after resume.

Leak check: the synthetic answer lives only in the test script (host); the coder container saw only the ticket text plus the reporter's answers, by design.
