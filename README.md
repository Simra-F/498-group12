# ctxdrift: keeping a multi-agent system current while people change the repository

A multi-agent system (MAS) is building one feature while other people keep changing the same repository. They
rename functions, open and close issues, and merge or reject PRs. If the agents keep working from the copy of the
repository they started with, they end up building on things that no longer exist.

The core idea is that we introduce a source of truth **V**. It reads every repository change (commit, issue, PR)
and saves it as a versioned set of facts. Around each agent, V does three things:

1. **Before the agent runs:** if the agent has missed more than `s` relevant changes, it gets short notes on them.
2. **After the agent runs:** V checks the output against the repository. Stale names are fixed in code, and anything
   else that doesn't match makes the stage run again once.
3. **Every 3 stages:** V re-reads the whole repository in case it missed something.

Results are in [RESULTS.md](RESULTS.md), and how outputs are scored is in [SCORE_CALCULATION.md](SCORE_CALCULATION.md).

## Modes

| mode | what each agent gets |
|---|---|
| `none` | the snapshot from when the task started (no synchronization) |
| `full` | the whole repository, re-read before every agent |
| `restart` | the chain starts over from the first agent on a relevant change |
| `interval` | V's updates every 2 agents |
| `commit` | every change, unfiltered, whenever the repository changes |
| `lean2` | **our protocol:** only the view its role needs, notes on relevant changes, and the output check |
| `aware` | lean2 plus a ledger of what the earlier agents said, kept up to date with V |

**The ledger (aware).** The last 2 answers are passed in full. Older answers are split into pieces and sorted by
rules into buckets (P0 core → P3 repeats). The most important pieces go in first until the budget is full. Pieces
that are no longer true aren't deleted, they are marked `[OUTDATED]`, `[DONE]`, `[CHANGED]` or
`[BEHAVIOUR CHANGED]`. An LLM is only used behind flags: `--behavior-check`, and labelling unsure pieces as a last
resort (turn off with `--no-label-fallback`).

**Prompt order.** What rarely changes comes first, so vLLM can reuse its KV cache:

```
TASK | REPOSITORY | REPOSITORY UPDATES | EARLIER STAGES | ROLE
```

## Engines and people

| flag | what it does |
|---|---|
| `--engine manual` | our own orchestrator: planner → researcher → (coder → reviewer) × 2 → lead |
| `--engine langgraph` | LangGraph's default setup, V added as graph nodes (sync → agent → check) |
| `--engine langchain` | LangChain's default setup, V added as middleware around the model call |
| `--contributors N` | N people change the repository at once, each with their own pace |
| `--lockstep` | people act between stages, so every mode faces the same changes (fair comparisons) |
| `--s N` | how many relevant changes an agent may miss before it gets notes (default 0) |

## Layout

| folder | what's inside |
|---|---|
| [`ctxdrift/`](ctxdrift/) | the experiment, scoring, V and the multi-agent system |
| [`github_modifier/`](github_modifier/) | the people changing the repository |
| [`analysis/`](analysis/) | tables and graphs from finished runs |
| [`tests/`](tests/) | offline tests (no GPU needed) |
| [`tasks/`](tasks/) | one task file per language: the feature and the facts it's graded on |
| [`repos/`](repos/) | the four sandbox repositories (JavaScript, Python, Java, C++) |
| [`scripts/`](scripts/) | setup, model server and experiment runners |
| [`presentation/`](presentation/) | project slides |

## Running

**1. Setup** (once, on a GPU machine):

```bash
bash scripts/setup.sh            # Python packages, Node, JDK, then the offline tests
bash scripts/setup_vllm.sh       # vLLM in its own environment
bash scripts/serve_vllm.sh       # Qwen/Qwen2.5-7B-Instruct on localhost:8000
```

**2. Experiments:**

```bash
bash scripts/run_keepup.sh                 # main experiments -> runs/keepup/
bash scripts/run_keepup.sh stress          # only one experiment
bash scripts/run_languages.sh              # lean2 in every language -> runs/languages/
```

Or a single run by hand. Every run uses the same command, and the flags decide the engine, the repository and the
modes. Results go to `runs/<timestamp>/`.

**Manual engine** (our own orchestrator):

```bash
python3 -m ctxdrift.run_experiment --engine manual --mas-model Qwen/Qwen2.5-7B-Instruct --temperature 0 \
  --lockstep --runs 2 --modes none,full,lean2,aware
```

**LangGraph / LangChain** (needs `pip install -r requirements-frameworks.txt`, Python 3.10 or newer):

```bash
python3 -m ctxdrift.run_experiment --engine langgraph --mas-model Qwen/Qwen2.5-7B-Instruct --temperature 0 \
  --lockstep --runs 2 --modes none,lean2,aware
python3 -m ctxdrift.run_experiment --engine langchain --mas-model Qwen/Qwen2.5-7B-Instruct --temperature 0 \
  --lockstep --runs 2 --modes none,lean2,aware
```

**Language repositories:** pick the repository with `--task` (`javascript` is the default):

```bash
python3 -m ctxdrift.run_experiment --task python --engine manual --mas-model Qwen/Qwen2.5-7B-Instruct \
  --temperature 0 --lockstep --runs 5 --modes lean2 --s 0
# --task javascript | python | java | cpp      (or a path: --task tasks/java.yaml)
```

**Options you'll use most:**

| option | default | what it does |
|---|---|---|
| `--engine` | `manual` | `manual`, `langgraph` or `langchain` |
| `--task` | `javascript` | which repository and feature: `javascript`, `python`, `java`, `cpp` |
| `--modes` | `none,lean2,aware` | any of `none, full, restart, interval, commit, lean2, aware` (comma list) |
| `--scenarios` | `moderate,heavy,churn` | how the repository changes (`stress` too) |
| `--runs` | 2 | runs per scenario |
| `--contributors` | 1 | people changing the repository at once |
| `--lockstep` | off | people act between stages, so every mode faces the same changes |
| `--s` | 0 | how many relevant changes an agent may miss before it gets notes |
| `--rounds` | 2 | coder/reviewer rounds |
| `--roles` | `default` | `default`, `short`, `long`, or your own comma list of roles |
| `--behavior-check` | off | aware: ask the LLM if a function changed while keeping its name |
| `--no-label-fallback` | off | aware: never ask the LLM to label ledger items |
| `--github` | off | use the real GitHub sandbox instead of the in-memory repository |
| `--backend` | `vllm` | `vllm` or `mock` (offline) |

All options: `python3 -m ctxdrift.run_experiment --help`.

**3. Results:**

```bash
python3 -m analysis.analyze runs/keepup/engines/<timestamp>      # one run in detail
python3 -m analysis.compare runs/keepup/*/* --csv keepup.csv     # several runs side by side
```

**Without a GPU** (mock model):

```bash
python3 -m pytest -q tests
python3 -m ctxdrift.run_experiment --backend mock --runs 1 --modes none,lean2,aware --contributors 2 --lockstep
```
