# analysis

Turns finished runs into tables and graphs. Each run saves a `results.json` in its folder under `runs/`.

| file | what it does |
|---|---|
| `analyze.py` | one run in detail: scores per scenario and mode, gain over `none`, score per role, tokens, the ledger, PRs |
| `compare.py` | several runs side by side: engines, number of people, languages |
| `plots.py` | graphs of one run (drawn automatically at the end of every run) |

```bash
python3 -m analysis.analyze runs/keepup/engines/<timestamp>           # one run
python3 -m analysis.analyze runs/keepup/engines/<timestamp> --tests   # also re-run the repository tests
python3 -m analysis.compare runs/keepup/*/* --csv keepup.csv          # many runs, saved as CSV
python3 -m analysis.plots runs/<timestamp>                            # redraw the graphs
```

How each number is calculated is in [RESULTS.md](../RESULTS.md) and [`ctxdrift/scoring.py`](../ctxdrift/scoring.py).
