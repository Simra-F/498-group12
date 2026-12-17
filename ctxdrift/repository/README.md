# repository

The repository the agents work on, and how we read it.

| file | what it does |
|---|---|
| `repo.py` | the in-memory repository: files, commits, issues, PRs and merges. Every change sends an event, and V listens to them |
| `symbols.py` | finds the public names (functions, classes, constants) in each language, and renames them everywhere |
| `taskspec.py` | loads a task file from [`tasks/`](../../tasks/) |

## Languages

The language of each file is decided by its extension, so one repository can mix languages.

| language | where names are read from |
|---|---|
| JavaScript / TypeScript | top-level functions, classes and constants |
| Python | top-level functions, classes and constants |
| Java | public classes, methods and constants |
| C / C++ | declarations in headers (`.h`, `.hpp`) only |

To add a language, add an extractor in `symbols.py`.

The real GitHub repository (`github_modifier/github_repo.py`) uses the same interface as `repo.py`, so the
experiment works the same way on both.
