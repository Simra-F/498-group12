#!/usr/bin/env bash
# One-shot run plan for a CloudLab GPU node (run inside tmux from the repo root):
#   bash scripts/cloudlab_run.sh            # everything, most important first
#   STEPS="1 2" bash scripts/cloudlab_run.sh
# Each step writes its own log and a runs/<timestamp>/ folder, so a later step failing loses nothing.
set -uo pipefail
MODEL="${MODEL:-qwen2.5:7b}"
BIG="${BIG:-qwen2.5:14b}"
RUNS="${RUNS:-3}"
STEPS="${STEPS:-1 2 3 4}"

# CloudLab root disks are small: put models on the node's extra local disk.
if [ ! -d /mydata ] && [ -x /usr/local/etc/emulab/mkextrafs.pl ]; then
  sudo /usr/local/etc/emulab/mkextrafs.pl /mydata && sudo chown "$USER" /mydata
fi
[ -d /mydata ] && export OLLAMA_MODELS="${OLLAMA_MODELS:-/mydata/ollama-models}"
export PATH="$HOME/.local/bin:$HOME/.local/node/bin:$HOME/.local/jdk/bin:$PATH"

MODELS="$MODEL $BIG" bash scripts/setup.sh 2>&1 | tee setup.log
mkdir -p logs

step() { echo "$STEPS" | grep -qw "$1"; }

# 1. Main comparison incl. the new baselines (JavaScript, same scenarios as RESULTS.md)
step 1 && python3 -u -m ctxdrift.run_experiment --task javascript --mas-model "$MODEL" --runs "$RUNS" --s 0 --t-max -1 \
  --modes none,full,hybrid,lean,lean2,restart,interval,commit --scenarios moderate,heavy,churn > logs/1_main_js.log 2>&1

# 2. Real staleness-bound sweep (the simulated one is in s_values_testing/sim_predictions)
step 2 && python3 -u -m s_values_testing.sweep --backend ollama --task javascript --mas-model "$MODEL" --runs 2 \
  --s-values 0,1,2,inf --t-values off --v-mode lean2 --scenarios moderate,heavy,churn > logs/2_sweep.log 2>&1

# 3. A second language, to show the result is not JavaScript-specific
step 3 && python3 -u -m ctxdrift.run_experiment --task python --mas-model "$MODEL" --runs "$RUNS" --s 0 --t-max -1 \
  --modes none,full,lean2,restart,commit --scenarios moderate,heavy,churn > logs/3_main_py.log 2>&1

# 4. Larger model on the main comparison
step 4 && python3 -u -m ctxdrift.run_experiment --task javascript --mas-model "$BIG" --runs "$RUNS" --s 0 --t-max -1 \
  --modes none,full,hybrid,lean,lean2,restart,interval,commit --scenarios moderate,heavy,churn > logs/4_main_js_big.log 2>&1

echo "done: $(ls -d runs/* s_values_testing/results/* 2>/dev/null | wc -l) result folders"
