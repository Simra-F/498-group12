# Taskbox (Python)

<!-- tagline -->A tiny task list for your terminal.<!-- /tagline -->

Plain Python 3 standard library, tasks stored in a local JSON file, no dependencies.

**Last change:** <!-- last-change -->initial import<!-- /last-change -->

## Features
- Add, complete, list and clear tasks
- Filters: all / active / done

## Project layout
| Path | What it is |
|---|---|
| `taskbox/storage.py` | storage API (all task persistence goes here) - see `docs/storage-api.md` |
| `taskbox/cli.py` | command-line interface and the `COMMANDS` registry |
| `taskbox/filters.py`, `taskbox/format.py` | filters and formatting helpers |
| `tests/` | `pytest` |
| `docs/` | architecture, storage API |

## Development
```bash
python -m taskbox add "Write the README"
python -m taskbox list
python -m pytest -q        # run the tests
```

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
