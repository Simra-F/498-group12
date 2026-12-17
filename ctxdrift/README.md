# ctxdrift

The main package. It runs the experiment: people change the repository while the multi-agent system builds the
feature, and every agent's output is scored.

| file / folder | what it does |
|---|---|
| `run_experiment.py` | the experiment command: runs every scenario × run × mode, then CI, merge and `results.json` + graphs |
| `scoring.py` | grades each agent output against the ground truth when that agent started ([SCORE_CALCULATION.md](../SCORE_CALCULATION.md)) |
| [`sync/`](sync/) | V and what it does around each agent |
| [`agents/`](agents/) | the multi-agent system: roles, model client, manual pipeline, LangGraph/LangChain |
| [`repository/`](repository/) | the repository, its symbols in each language, and task files |

The flow of one chain:

```
people change repo ──► repository emits event ──► V updates its facts
                                                     │
         before each agent: notes if more than s changes were missed
         after each agent:  check output, fix stale names, re-run once if needed
```

See all options with `python3 -m ctxdrift.run_experiment --help`.
