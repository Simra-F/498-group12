# ctxdrift: keeping a multi-agent system current while people change the repository

**The problem.** While one or more people keep changing a repository (renames, new issues, merged and rejected PRs),
a multi-agent system (MAS) working at the same time to build ONE feature must keep up: its reasoning, its code and its
final pull request must match the repository as it is now, not as it was when the task began.

**The approach.** A source of truth `V` watches every repository event, keeps a versioned record of the repository's
facts, refreshes an agent when it has missed more than `s` relevant changes (or one has waited `t` agent calls), checks
each agent's output against the current repository, and fixes stale names by code. Modes: `none` (no sync), `full`
(re-read everything), `hybrid`, `lean`, `lean2` (V with role-based summaries), and `aware`. Baselines from related
practice: `restart` (restart the workflow on a relevant change), `interval` (sync every k stages), `commit` (sync on
every commit, unfiltered). See `ctxdrift/pipeline.py`. KV-cache measurements: `kv_efficiency/`; CloudLab runs:
`scripts/cloudlab_run.sh`; earlier results: `RESULTS.md`.

**`aware`** (all engines, `ctxdrift/ledger.py`): lean2, plus every agent sees what the earlier stages did, brought up
to date with V before it is handed on. The 2 most recent answers go in full; older ones are split into items and
sorted by code into priority buckets (core items such as decisions, task requirements, open issues and the feature's
names are never shortened; only proven repeats are dropped). Stale names in earlier answers are fixed and outdated
items are marked in place. Notes are one line per changed thing and bounded. The role goes last. Optional LLM use:
`--behavior-check` (a function changed but kept its name) and a last-resort labelling call (off: `--no-label-fallback`).

**Engines.** The same MAS runs three ways, with the same roles, model and scoring:
`manual` (our pipeline), `langgraph` and `langchain` (each framework's default setup: one shared message history; V
enters as graph nodes or as middleware). See `ctxdrift/frameworks.py`.

## 1. Setup on iCRN (once)
```bash
git clone https://github.com/Simra-F/synchronization.git && cd synchronization
bash scripts/setup.sh            # Python packages incl. LangGraph/LangChain, Node, JDK, Ollama, offline tests
bash scripts/setup_vllm.sh       # vLLM in its own environment (~/vllm-env)
```

## 2. Every new terminal
```bash
cd ~/synchronization
export PATH="$HOME/.local/bin:$HOME/.local/node/bin:$HOME/.local/jdk/bin:$PATH"
pkill -x ollama                  # Ollama holds GPU memory; vLLM needs it
bash scripts/serve_vllm.sh       # starts Qwen/Qwen2.5-7B-Instruct on localhost:8000 (first start downloads it)
```

## 3. Experiments
```bash
tmux new -s keepup                       # keeps running if you disconnect (detach: Ctrl-b d; back: tmux attach -t keepup)
bash scripts/run_keepup.sh               # all four experiments (several hours)
bash scripts/run_keepup.sh engines       # or one at a time: engines | pressure | languages | realtime
```
| experiment | question |
|---|---|
| `baselines` | earlier methods (none, full, lean, lean2, restart, interval, commit) vs the new setup (aware), paired |
| `engines` | manual vs LangGraph vs LangChain defaults, modes none/full/hybrid/lean2/aware |
| `pressure` | 1, 2, 4 people changing the repository at once |
| `languages` | Python, Java, C++ sandboxes |
| `realtime` | people act in parallel with the agents (realistic timing) |
| `bounds` | a looser staleness bound (s = 3) for lean2 and aware |
| `behavior` | aware with `--behavior-check` |

A single run by hand:
```bash
python3 -u -m ctxdrift.run_experiment --backend vllm --mas-model Qwen/Qwen2.5-7B-Instruct --temperature 0 \
  --engine langgraph --contributors 2 --lockstep --runs 5 --s 0 --t-max -1 \
  --modes none,full,hybrid,lean2 --scenarios moderate,heavy,churn > exp.log 2>&1
```
Useful flags: `--engine manual|langgraph|langchain`, `--contributors N`, `--lockstep` (people act between agent steps:
identical changes for every mode, for fair comparison), `--no-rebase` (no rebase round when the MAS's PR conflicts
with main; reproduces older results), `--task javascript|python|java|cpp`.

## 4. Results
```bash
python3 statistics/analyze.py runs/keepup/engines/<timestamp>        # one run in detail
python3 statistics/compare.py runs/keepup/*/* --csv keepup.csv       # everything side by side
```
`retained` / `final`: share of required facts in all outputs / in the final PR (with stale names penalized).
`1st merge`: the MAS's PR merged onto the moving main without help; `merged`: after at most one rebase round.

## Offline checks (no GPU)
```bash
python3 -m pytest -q tests/                                     # 22 tests, mock model
python3 -m ctxdrift.run_experiment --backend mock --engine langchain --modes none,lean2 --scenarios heavy --runs 1
```
Live GitHub runs (`--github`) need the sandbox repositories: `bash scripts/create_sandboxes.sh`.
