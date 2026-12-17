# repos

The four sandbox repositories the agents work on. All four are the same small task-list app (Taskbox), written in
different languages, so we can check whether the language changes how well the agents keep up.

| folder | language | tests |
|---|---|---|
| [`javascript/`](javascript/) | JavaScript (web page) | `node --test` |
| [`python/`](python/) | Python 3 (command line) | `python -m pytest -q` |
| [`java/`](java/) | Java 17 (command line) | `sh run-tests.sh` |
| [`cpp/`](cpp/) | C++17 (command line) | `sh run-tests.sh` |

The feature is the same in each: an export command for all tasks. Each repository has a `CONTRIBUTING.md` with rules
that V reads.

These are the starting point (seed) of every run. Experiments copy them, so the files here never change.
