# ctxdrift: keeping a multi-agent system current while people change the repository

A multi-agent system (MAS) builds one feature while one or more people keep changing the same repository: they
rename functions, open and withdraw issues, and merge or reject PRs. The MAS's reasoning, code and final PR must
match the repository as it is now, not as it was when the task began.

A source of truth **V** records every repository event as a versioned set of facts. Around each agent it does three
things:

- It tells the agent about relevant changes it has missed, once there are more than `s` of them.
- It checks the agent's output against the repository: stale names are fixed in code, and other contradictions
  re-run the stage once.
- It re-reads the whole repository every 3 stages to catch anything it missed.

## Modes

| mode | what each agent gets |
|---|---|
| `none` | the snapshot from when the task started |
| `full` | the whole repository, re-read before every agent |
| `lean2` | V's brief (plan roles) or brief + feature files (other roles); update notes; output check |
| `aware` | lean2 plus a ledger of the earlier stages, kept up to date with V |
| `restart` / `interval` / `commit` | baselines from practice: restart on a relevant change / sync every k agents / sync on every commit |

**The aware ledger** (`ctxdrift/sync/ledger.py`):

- The 2 most recent answers are passed in full.
- Older answers are split into items and sorted by code into buckets P0–P3 plus unsure. Core items (P0) are never
  dropped; only proven repeats (P3) are.
- Stale names in earlier answers are fixed. Items that no longer hold are marked in place: `[OUTDATED]`, `[DONE]`,
  `[CHANGED]` or `[BEHAVIOUR CHANGED]`.
- An LLM is used only when asked:
  - `--behavior-check`: did a function change while keeping its name?
  - Labelling unsure items as a last resort; turn it off with `--no-label-fallback`.
- Stress-test variants: `aware@N` gives the ledger N tokens; `cut@N` uses the same budget without buckets.

**Prompt layout:** what rarely changes comes first, so vLLM's prefix cache can reuse it.

```
TASK | REPOSITORY | (CHANGE LOG) | REPOSITORY UPDATES | EARLIER STAGES or PREVIOUS STAGE | ROLE
```

## Engines and people

- `--engine manual | langgraph | langchain`: the same roles, model and scoring run in our own orchestrator, or in
  each framework's default setup (one shared message history). In the frameworks, V runs as graph nodes (LangGraph)
  or middleware (LangChain).
- `--contributors N`: N people change the repository at once, each with their own pace and seed.
- `--lockstep`: people act between agent stages, so every mode faces identical changes. Without it, they act in
  parallel in real time.

## Layout

```
ctxdrift/
  run_experiment.py      the experiment CLI: people change the repo while the MAS runs; CI, merge, results
  scoring.py             grading of each agent output (SCORE_CALCULATION.md)
  sync/                  V and what it does around each agent
    source_of_truth.py     V: versioned repository facts, diff, relevance, divergence, brief, update notes
    handoff.py             the modes: before / after each agent (updates, output check, re-run, scoring row)
    ledger.py              aware: the ledger of earlier stages (buckets, markers, budget)
  agents/                the multi-agent system
    pipeline.py            manual engine and prompt layout
    frameworks.py          LangGraph and LangChain engines
    roles.py, llm.py       roles and their instructions; vLLM / mock client
    kvcache.py             recomputed tokens per prompt section; vLLM cache metrics
  repository/            repo.py (in-memory repo, merges), symbols.py (public names per language), taskspec.py
github_modifier/         the people changing the repository: modifier.py, scenarios.py, github_repo.py
analysis/                analyze.py (one run), compare.py (several runs), plots.py
tests/                   offline tests, one folder per part of ctxdrift (mock model)
tasks/, repos/           task files and the four sandbox repositories (JavaScript, Python, Java, C++)
scripts/                 setup, vLLM server, experiment runner, GitHub sandboxes
```

## Running

Setup, once on a GPU machine:

```bash
bash scripts/setup.sh            # Python packages (incl. LangGraph/LangChain), Node, JDK; runs the offline tests
bash scripts/setup_vllm.sh       # vLLM in its own environment
bash scripts/serve_vllm.sh       # Qwen/Qwen2.5-7B-Instruct on localhost:8000
```

The experiments write to `runs/keepup/<experiment>/`:

```bash
bash scripts/run_keepup.sh                 # baselines engines pressure realtime
bash scripts/run_keepup.sh stress          # or any of: baselines engines pressure realtime bounds behavior stress
bash scripts/run_languages.sh              # separate: a full lean2 run (manual engine) per language, runs/languages/
```

A single run by hand:

```bash
python3 -m ctxdrift.run_experiment --mas-model Qwen/Qwen2.5-7B-Instruct --temperature 0 \
  --engine langgraph --contributors 2 --lockstep --runs 5 --modes none,lean2,aware
```

Analysis:

```bash
python3 -m analysis.analyze runs/keepup/engines/<timestamp>         # one run in detail (add --tests to re-run tests)
python3 -m analysis.compare runs/keepup/*/* --csv keepup.csv        # runs side by side
```

Offline (no GPU):

```bash
python3 -m pytest -q tests
python3 -m ctxdrift.run_experiment --backend mock --runs 1 --modes none,lean2,aware --contributors 2 --lockstep
```

Live GitHub runs (`--github`) need the sandbox repositories: `bash scripts/create_sandboxes.sh`.

Results are in `RESULTS.md`, and how outputs are scored is in `SCORE_CALCULATION.md`.
