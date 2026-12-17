# tests/experiment

Full runs from start to end on the mock model.

| file | what it checks |
|---|---|
| `test_experiment.py` | CI catches broken names, the PR merges, a conflicting PR is rebased, several people at once, results and graphs are saved, cache measurement |
| `test_languages.py` | the same setup as `scripts/run_languages.sh` in every language: the run finishes, no stale names, the repository still passes its tests |
