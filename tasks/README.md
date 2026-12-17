# Task files

One YAML file per experiment. Each describes a sandbox repository (`repos/<language>/`) and Feature A on it.
The four sandboxes are the same Taskbox app with the same feature (export all tasks), so results can be compared
across languages:

| Task | Language | Sandbox | GitHub repo | Tests |
|---|---|---|---|---|
| `javascript` | JavaScript (web page) | `repos/javascript` | `Simra-F/sample_repository` (GitHub Pages site) | `node --test` |
| `python` | Python 3 (CLI) | `repos/python` | `Simra-F/taskbox-python` | `python -m pytest -q` |
| `java` | Java 17 (CLI, javac) | `repos/java` | `Simra-F/taskbox-java` | `sh run-tests.sh` |
| `cpp` | C++17 (CLI) | `repos/cpp` | `Simra-F/taskbox-cpp` | `sh run-tests.sh` |

Use one with `--task python` (or a path: `--task tasks/python.yaml`). Create the GitHub sandboxes once with
`bash scripts/create_sandboxes.sh`.

## What is hand-written and what is derived

The **graded facts stay hand-written**: if V or an LLM produced them, the system under test would grade itself.
Everything describing the repository can be left out and is derived from the seed files (the repo profile):

| Field | If omitted |
|---|---|
| `rules_file` | `CONTRIBUTING.md`, `.github/CONTRIBUTING.md` or `docs/CONTRIBUTING.md` (lines starting `- ` are rules) |
| `test_command`, `test_requires` | `run-tests.sh`, `package.json`, `pyproject.toml`/`tests/test_*.py`, `pom.xml`, `CMakeLists.txt` |
| `focus` | files the task names, files defining symbols the task names, and the rules file |
| `keywords` | distinctive words of the task text |

## Format

```yaml
name: python
language: python                      # javascript | typescript | python | java | cpp
display_name: Taskbox (Python)        # goes into the agents' system prompt
description: an open-source command-line task list in plain Python 3
seed_dir: repos/python                # relative to the project root
repo: OWNER/NAME                      # GitHub sandbox for --github
feature_title: "Feature A: export command"   # title of the MAS's pull request
task: >                               # the task the MAS gets
  ...
focus: [taskbox/storage.py, ...]      # core files: shown first, changes to them are always relevant
keywords: [export, csv, ...]          # words that make an issue / new module relevant
test_command: python -m pytest -q     # run in a temporary copy of the repository
test_requires: ["python:pytest"]      # executables, or python:<module>; missing -> tests skipped, not failed
status: {file: README.md, pattern: '(<!-- last-change -->).*?(<!-- /last-change -->)'}   # "last change" line
cosmetic:                             # harmless edits (no fact changes); pattern = (before)value(after)
  - {name: tagline, edits: [{file: README.md, pattern: '...'}], choices: [...], validate: optional regex}
cosmetic_message: 'docs: new tagline "{tagline}"'
facts:                                # what every agent output is graded on (SCORE_CALCULATION.md)
  - {name: reads_via_storage, any_of: ['\b<<load_tasks>>\b']}   # <<x>> = CURRENT name of the symbol first called x
  - {name: no_external_libs, none_of: ['...']}
requirements:                         # issues the modifier may open mid-task; the fact replaces the one of the same name
  - {title: ..., body: ..., fact: {name: export_format, any_of: [...], none_of: [...]}}
helpers:                              # modules a contributor may add mid-task (optionally with a rule = new fact)
  - {path: ..., symbol: ..., rule: "- ...", fact: {...}, files: {path: content}, register: {file, before, text}}
contributors: [alice-dev, ...]        # personas the modifier commits as
```

## Adding a repository
1. Put the seed files in `repos/<name>/` (a `CONTRIBUTING.md` with a `## Rules` list helps V).
2. Copy the closest task file, change `seed_dir`, `repo`, `task`, and write 4-6 `facts` and 2-3 `requirements`.
3. Check it: `python3 -m ctxdrift.run_experiment --task <name> --backend mock --runs 1 --scenarios heavy`.
4. The language of each file is decided by its extension (`ctxdrift/repository/symbols.py`): JavaScript/TypeScript, Python,
   Java and C/C++ headers are supported. Other languages need an extractor there (or tree-sitter / ctags).
