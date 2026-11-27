# Contributing to Taskbox

Thanks for helping! Small, focused pull requests are easiest to review.

## Rules
- No third-party libraries: the Java standard library only.
- All task persistence goes through the static methods in src/taskbox/Storage.java (loadTasks, saveTasks, addTask, toggleTask, removeTask). Never read or write the tasks file anywhere else.
- Every CLI command must be registered in COMMANDS in src/taskbox/Commands.java.
- Tests live in tests/taskbox/ as classes named *Test with `public static void test...()` methods that use `Check.equal` / `Check.isTrue`; `./run-tests.sh` compiles everything and runs every test class.
- Add new tests in a new test class; never delete or rewrite existing methods or tests.

## Workflow
1. Open or pick an issue (look for `good first issue`).
2. Branch from `main`, keep the change focused, update docs/ if you change an API.
3. Run `./run-tests.sh` and open a pull request using the template.
4. A maintainer reviews; CI must be green before merge.
