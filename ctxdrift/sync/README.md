# sync

This is the core of the project: the source of truth V and the work it does around every agent. All three engines
(manual, LangGraph, LangChain) use the same code here.

| file | what it does |
|---|---|
| `source_of_truth.py` | **V.** Turns every repository event into versioned facts and tells what changed between versions |
| `handoff.py` | **The modes.** What happens before and after each agent (notes, output check, re-run, scoring row) |
| `ledger.py` | **The aware ledger.** Keeps what earlier agents said, sorted into buckets and kept up to date with V |

## What V stores

- every top-level symbol (function, class, constant) and the file it lives in
- the contributing rules from `CONTRIBUTING.md`
- every issue with its title, body and state
- every PR with its state (open, merged, rejected, superseded) and the names it proposes

A name that only exists in an open or rejected PR is never treated as a fact, since it isn't on main.

## What changes V notices

rename, symbol added or removed, rule added or removed, issue opened or closed, PR opened, merged, rejected or
superseded.

Not tracked (yet): a function's signature or body (the ledger checks those), edits to an open issue, commit messages
and PR reviews. In C++ only header declarations are tracked.

## The ledger buckets

| bucket | what goes in | kept? |
|---|---|---|
| P0 (core) | labelled lines, open issues, rules, task requirements, feature names | always |
| P1 | latest code of the feature's files, reasons, the plan | if there's room |
| P2 | other text that names a file, function or issue | if there's room |
| P3 | repeats of the snapshot, brief or task | dropped |
| unsure | no reference found | sorted by rules, LLM only as a last resort |
