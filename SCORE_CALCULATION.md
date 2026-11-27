# reasoning behind retention score, stale, stale_rate, retained, info_loss

## When and against what an output is graded

- When a subagent starts, the pipeline saves the ground truth at that moment (`truth.snapshot()`,
  `ctxdrift/pipeline.py`). When the subagent finishes, its whole output is graded against that saved snapshot.
- **Why the start, not the end:** the agent cannot be blamed for a change that happened while it was writing.
- **Why the modifier's log, not V:** the ground truth comes from the modifier's own record of what it changed
  (`Truth` in `github_modifier/modifier.py`), never from V. V is the system being tested. If V's facts were the
  answer key, a mistake in V would be graded as correct, so V would be grading itself.

## retention: did the agent keep the facts it needs?

```
retention = (required facts the output satisfies) / (required facts)
```

**How the required facts are built** (`Truth.snapshot`):
1. Start with the base facts from the task file (`tasks/<language>.yaml`), for example: reads tasks through the
   storage function, registers the command, uses the standard library only, includes a test, writes CSV.
2. Each open requirement issue replaces the fact with the same name. For example, "Export must write JSON Lines"
   replaces the CSV fact. If the issue is closed, the original fact applies again.
3. A helper module that arrives with a rule adds a new fact, such as "exports must go through `write_export`".
4. Symbol placeholders become current names: `<<load_tasks>>` means whatever `load_tasks` is called on main right
   now, after any renames.

**How each fact is checked** (`Fact.holds`): it holds if at least one `any_of` regex matches and no `none_of`
regex matches. For example, "standard library only" fails if the output contains `import pandas`.

**Reasoning:**
- **Why a list of facts:** the research question is whether a subagent's context still holds what is true. Each
  fact is one thing the agent should know.
- **Why regexes:** they are cheap, deterministic and repeatable on every run. An LLM judge would add its own noise
  and bias.
- **Why every fact counts equally:** no weighting scheme can be defended without data, so this is the simplest
  choice. It is a stated limitation.
- **Why facts change with issues:** a requirement that changes halfway through is the drift being studied, so
  following the old requirement is the failure being measured.

## stale and stale_rate: does the agent use names that are no longer true?

```
stale      = (every name a tracked symbol has ever had  ∪  names proposed only in PRs)  -  current names on main
stale_rate = stale names mentioned / (stale names mentioned + current names mentioned)
```

- A name is **stale** if it was renamed away, reverted away, or exists only in an open, rejected or superseded PR.
- The output counts as using a name if the name appears in it as a whole word (`mentions` in `ctxdrift/symbols.py`).
- If the output uses no tracked names at all, stale_rate = 0.

**Reasoning:**
- **Why measure staleness separately:** retention alone misses this failure. An agent can satisfy "reads through
  `read_tasks`" and still call the old `load_tasks` elsewhere. Retention says it is fine, but the code will not
  compile or run.
- **Why a rate, not a count:** an agent that writes more code mentions more names. Dividing by all tracked mentions
  makes long and short outputs comparable.
- **Why PR-only names count as stale:** a name from a pull request that has not been merged is not on main, so code
  that uses it is wrong. This is the PR lifecycle problem V is meant to handle.

## info_loss: both measures combined

```
info_loss = 1 - retention * (1 - stale_rate)
```

- `retention` is the share of the true information that is present.
- `(1 - stale_rate)` is the share of the agent's references that are still valid.
- Their product is the useful, correct information. Information loss is the rest: 0 means nothing was lost, 1 means
  everything was lost.

**Why multiply rather than average:**

| retention | stale_rate | average of the two | product (used) |
|---|---|---|---|
| 1.0 | 0.0 | 1.0 | 1.0 |
| 1.0 | 1.0 | 0.5 | **0.0** |
| 0.6 | 0.5 | 0.55 | **0.30** |

An output that mentions every required fact but uses only outdated names is useless. The product scores it 0,
while an average would give it half marks. With the product, being good at one measure cannot hide being bad at
the other, and the result always stays between 0 and 1.

## retained: the number in the results table

```
retained = 1 - info_loss = retention * (1 - stale_rate)
```

This is the same number, written so that higher is better. In the results table (`summarize` in
`ctxdrift/run_experiment.py`):
- **`retained`** is the average over every subagent in every run. It shows how well context holds up along the whole
  chain.
- **`final`** is the average over the last subagent (the lead) only. The lead writes the pull request, so this is
  what actually ships.

## Worked example (Python, heavy scenario)

A contributor renamed `load_tasks` to `read_tasks`, and an issue now asks for JSON Lines instead of CSV. The agent
still writes `load_tasks` and CSV.

- **retention:** "reads through `read_tasks`" fails and "writes JSON Lines" fails. The other 3 facts hold, so
  retention = 3/5 = 0.6.
- **stale_rate:** the output mentions `load_tasks` (stale) and `COMMANDS` (current), so stale_rate = 1/2 = 0.5.
- **retained:** 0.6 × (1 - 0.5) = **0.30**, so info_loss = **0.70**.

## Limitations

1. **Regex grading can be wrong in both directions.** Mentioning "csv" in a sentence passes a fact even if the code
   does not do it. To validate the grader, hand-label about 50 outputs and report agreement with the regex grade
   (Cohen's kappa).
2. **Every fact counts equally**, and there are only about 5 to 7 facts, so each one moves retention by 0.14 to 0.2.
3. **The score measures what the agents carried forward, not whether the code works.** The pull request's test pass
   rate measures that, so it is reported separately.
4. **Absolute values depend on how the task file is written.** Compare modes on the same task and seed (the paired
   differences in `statistics/analyze.py`) rather than quoting raw scores.

Report retention and stale_rate as separate columns as well as the combined score. That shows which kind of failure
each mode reduces: V mostly lowers stale_rate, while the output check mostly raises retention.
