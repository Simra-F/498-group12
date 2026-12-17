# tests

Offline tests. They use a mock model and an in-memory repository, so no GPU or GitHub is needed. Each folder tests
one part of the code.

```bash
python3 -m pytest -q tests
```

| folder | what it tests |
|---|---|
| [`sync/`](sync/) | V, the modes and the ledger |
| [`agents/`](agents/) | LangGraph and LangChain give the same scores as the manual chain |
| [`repository/`](repository/) | task files, the sandbox repositories, reading names, merging |
| [`modifier/`](modifier/) | the developer agents' changes in every language |
| [`experiment/`](experiment/) | full runs end to end: CI, merge, rebase, results, every language |

If a language's tools (Node, javac, a C++ compiler) or LangGraph aren't installed, only the tests that need them are
skipped.
