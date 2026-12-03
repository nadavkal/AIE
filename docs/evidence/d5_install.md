# D5 clean install test (2026-12-04)

On the operator's Mac (macOS, Python 3.13 venv), following README.md word for word:

1. `git clone` of this repo into a fresh directory, new venv, `pip install .`
   - **Found a bug:** a plain (non-editable) install can't find `prompts/`. `roles.py` reads them from the checkout (`Path(__file__).parents[2] / "prompts"`), so 8 of 30 tests failed and `aie run` would fail.
   - AIE's code is frozen at `d4-freeze`, so the fix is in the README: install editable (`pip install -e .`). Packaging the prompts is a post-launch fix.
2. With `pip install -e .`: `aie --help` works and `pytest -q tests` gives 30 passed.
3. First run: copied `examples/tiny-repo` to `~/tiny-repo`, `git init`, committed, then ran the README's `aie run "slugify collapses repeated spaces…"`.
   - Result: `done (merge_ready)`, $0.12, about 2 minutes. The fix is on branch `aie/<id>`.
4. Cleanup: removed `~/tiny-repo` and the scratch clone.
