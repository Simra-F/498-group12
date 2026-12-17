# github_modifier

The people changing the repository while the multi-agent system works. We use these "developer agents" to recreate
the setting where several people are changing one GitHub repository at the same time.

| file | what it does |
|---|---|
| `modifier.py` | one developer agent: picks a change, makes it, and only commits if the repository's tests still pass |
| `scenarios.py` | how often changes happen and what kind |
| `github_repo.py` | a real GitHub repository, with the same interface as the in-memory one |
| `__main__.py` | runs a developer agent alone against GitHub |

## Changes it can make

rename, cosmetic edit, issue open/close, PR open/merge/reject, revert, helper added (sometimes with a new rule),
behaviour change (same name, different behaviour).

If an LLM is given, it picks the details (which function, the new name, the commit message). Otherwise a rule picks
them.

## Scenarios

| scenario | changes per stage | what it's like |
|---|---|---|
| `moderate` | 0.6 | a steady mix of renames, cosmetic edits, issues and PRs |
| `heavy` | 1.2 | mostly breaking renames and requirement changes |
| `churn` | 1.0 | reverts, withdrawn issues and rejected PRs: things that were true stop being true |
| `stress` | 1.2 | every kind of change, including behaviour changes that keep the name |

## Running it alone

```bash
python3 -m github_modifier --task python --level heavy --minutes 5 --reset --model Qwen/Qwen2.5-7B-Instruct
```

Only use sandbox repositories: `--reset` puts `main` back to the seed.
