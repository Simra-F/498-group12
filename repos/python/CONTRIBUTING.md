# Contributing to Taskbox

Thanks for helping! Small, focused pull requests are easiest to review.

## Rules
- No third-party packages: the Python standard library only.
- All task persistence goes through the functions in taskbox/storage.py (load_tasks, save_tasks, add_task, toggle_task, remove_task). Never read or write the tasks file anywhere else.
- Every CLI command must be registered in COMMANDS in taskbox/cli.py.
- Tests use pytest and live in tests/ as test_*.py files; import modules with `from taskbox import storage` and use pytest's `tmp_path` for files.
- Add new tests in a new test file; never delete or rewrite existing functions or tests.

## Workflow
1. Open or pick an issue (look for `good first issue`).
2. Branch from `main`, keep the change focused, update docs/ if you change an API.
3. Run `python -m pytest -q` and open a pull request using the template.
4. A maintainer reviews; CI must be green before merge.
