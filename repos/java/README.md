# Taskbox (Java)

<!-- tagline -->A tiny task list for your terminal.<!-- /tagline -->

Plain Java 17, tasks stored in a local tab-separated file, no dependencies and no build tool required.

**Last change:** <!-- last-change -->initial import<!-- /last-change -->

## Features
- Add, complete, list and clear tasks
- Filters: all / active / done

## Project layout
| Path | What it is |
|---|---|
| `src/taskbox/Storage.java` | storage API (all task persistence goes here) - see `docs/storage-api.md` |
| `src/taskbox/Commands.java` | command handlers and the `COMMANDS` registry |
| `src/taskbox/Filters.java`, `src/taskbox/Format.java` | filters and formatting helpers |
| `tests/taskbox/` | tests, run by `tests/taskbox/TestRunner.java` |
| `docs/` | architecture, storage API |

## Development
```bash
mkdir -p build && javac -d build $(find src -name '*.java')
java -cp build taskbox.Main add "Write the README"
java -cp build taskbox.Main list
./run-tests.sh            # compile everything and run the tests
```

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
