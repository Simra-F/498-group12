# How outputs are scored

Code: `ctxdrift/scoring.py` (`Fact`, `evaluate`) and `Truth` in `github_modifier/modifier.py`.

## What each output is graded against

Every agent output is graded against the ground truth **at the moment that agent started** (`truth.snapshot()` in
`Sync.begin`, `ctxdrift/sync/handoff.py`), so an agent is never blamed for a change made while it was writing.

The ground truth is the modifiers' own record of what they changed (`Truth`), never V. V is the system under test;
grading against V would let it grade itself.

## The two measures

**retention**: did the output keep the facts it needs?

```
retention = required facts the output satisfies / required facts
```

- The required facts start as the task file's `facts` (`tasks/<language>.yaml`).
- An open requirement issue replaces the fact with the same name; closing the issue restores it.
- A helper that arrives with a rule adds a fact.
- `<<name>>` in a fact stands for the symbol's current name on main.
- A fact holds when one of its `any_of` regexes matches and none of its `none_of` regexes match.

**stale_rate**: does the output use names that are no longer true?

```
stale      = every name a tracked symbol has had, plus names that exist only in PRs, minus the names on main now
stale_rate = stale names mentioned / (stale + current names mentioned)      (0 if none are mentioned)
```

A name counts as mentioned when it appears as a whole word.

## The combined score

```
retained  = retention × (1 − stale_rate)
info_loss = 1 − retained
```

We multiply rather than average so that one measure can't hide a failure in the other. An output with every fact
but only outdated names scores 0, where an average would give it 0.5.

| retention | stale_rate | average | product (used) |
|---|---|---|---|
| 1.0 | 0.0 | 1.0 | 1.0 |
| 1.0 | 1.0 | 0.5 | 0.0 |
| 0.6 | 0.5 | 0.55 | 0.30 |

## What the tables report

| column | meaning |
|---|---|
| `retained` | mean over every agent of every chain: how well context holds along the chain |
| `final` | mean over the last agent (the lead) only: what ships in the pull request |
| `stale` | stale names mentioned per chain |
| gain vs `none` | paired difference on the same scenario and run (the same repository changes); `*` = more than 2 standard errors |
| `merged` / `1st merge` | the MAS's PR merged onto the moving main, after at most one rebase / without one |
| `prompt` / `recomp` | prompt tokens per chain / tokens the prefix cache must recompute |

## Example

In the Python task, `load_tasks` was renamed to `read_tasks` and an issue asks for JSON Lines instead of CSV.
The agent still writes `load_tasks` and CSV.

- **retention:** 3 of 5 facts hold, so 0.6.
- **stale_rate:** it mentions `load_tasks` (stale) and `COMMANDS` (current), so 0.5.
- **retained:** 0.6 × 0.5 = **0.30**.

## Limitations

- **Regex grading can be wrong in both directions.** A sentence that mentions "csv" passes the CSV fact.
- **There are only 5–8 facts, all weighted equally.** Each one moves retention by 0.12–0.2.
- **The score measures what agents carry forward, not whether the code runs.** The merged PR's test result is
  reported separately. It needs the language toolchain on the machine; without it the result is "not measured".
- **Absolute values depend on the task file.** Compare modes with the paired differences on the same task.
