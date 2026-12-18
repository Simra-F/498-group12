# scripts

Everything needed to set up a GPU machine and run the experiments. Run them from the project root.

| script | what it does |
|---|---|
| `setup.sh` | installs the Python packages, Node and a JDK, then runs the offline tests |
| `setup_vllm.sh` | installs vLLM in its own environment |
| `serve_vllm.sh` | starts the model server (Qwen2.5-7B-Instruct on localhost:8000, prefix caching on) |
| `run_keepup.sh` | the main experiments, results go to `runs/keepup/` |
| `run_languages.sh` | none and lean2 in every language repository, results go to `runs/languages/` |
| `create_sandboxes.sh` | creates the GitHub sandbox repositories (only needed for `--github`) |

## Experiments in `run_keepup.sh`

| name | what it compares |
|---|---|
| `baselines` | all modes against each other |
| `engines` | manual vs LangGraph vs LangChain |
| `pressure` | 1, 2 and 4 people changing the repository |
| `realtime` | people acting at the same time as the agents |
| `bounds` | lean2 and aware with `s = 3` |
| `behavior` | aware with the LLM behaviour check |
| `stress` | 11-stage chains with small ledger budgets (results in `runs/stress/`) |

```bash
bash scripts/run_keepup.sh                     # baselines engines pressure realtime
bash scripts/run_keepup.sh bounds stress       # only some
RUNS=3 bash scripts/run_languages.sh python    # fewer runs, one language
```

Output goes to `logs/`, so the terminal can look quiet while a run is going.
