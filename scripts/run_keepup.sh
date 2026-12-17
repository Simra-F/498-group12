#!/usr/bin/env bash
# The keep-up experiments: can a multi-agent system building one feature keep up while people change the repository?
# Needs a running vLLM server (bash scripts/serve_vllm.sh). Results go to runs/keepup/<experiment>/.
# The language experiment is separate: scripts/run_languages.sh.
#
#   bash scripts/run_keepup.sh                       # baselines engines pressure realtime
#   bash scripts/run_keepup.sh pressure stress       # only some experiments
#   ENGINES=langchain RUNS=3 bash scripts/run_keepup.sh engines
#
#   baselines  none, full, lean2, aware and the related-practice baselines restart / interval / commit, paired
#   engines    manual vs LangGraph vs LangChain, modes none/full/lean2/aware
#   pressure   1, 2 and 4 people changing the repository at once, modes none/lean2/aware
#   realtime   people act in parallel with the agents instead of between stages
#   bounds     lean2 and aware with s = 3
#   behavior   aware with --behavior-check
#   stress     11-stage chains under the "stress" scenario with small ledger budgets (aware@N vs cut@N);
#              results go to runs/stress/
set -uo pipefail
cd "$(dirname "$0")/.."
MODEL="${MODEL:-Qwen/Qwen2.5-7B-Instruct}"
BASE_URL="${BASE_URL:-http://localhost:8000/v1}"
RUNS="${RUNS:-5}"
SCENARIOS="${SCENARIOS:-moderate,heavy,churn}"
OUT=runs/keepup
EXPS="${*:-baselines engines pressure realtime}"
ENGINES="${ENGINES:-manual langgraph langchain}"

curl -s "${BASE_URL%/v1}/v1/models" >/dev/null || { echo "No vLLM server at $BASE_URL. Run: bash scripts/serve_vllm.sh"; exit 1; }

DONE=()
run() {   # run <experiment> <label> <args...>   (SCEN / DEST override the scenarios / results folder)
  local exp=$1 label=$2; shift 2
  local dest="${DEST:-$OUT/$exp}" log="logs/keepup_${exp}_${label}.log"
  mkdir -p "$dest" logs
  echo "== $exp / $label  ($(date +%H:%M))"
  if python3 -u -m ctxdrift.run_experiment --backend vllm --base-url "$BASE_URL" --mas-model "$MODEL" \
      --temperature 0 --runs "$RUNS" --scenarios "${SCEN:-$SCENARIOS}" --s 0 --out "$dest" "$@" > "$log" 2>&1; then
    echo "   $(tail -1 "$log")"
    DONE+=("$(tail -1 "$log" | sed 's/^Saved to //')")
  else
    echo "   FAILED: see $log"; tail -5 "$log"
  fi
}

for exp in $EXPS; do
  case $exp in
    baselines)
      run baselines manual --modes none,full,lean2,aware,restart,interval,commit --lockstep ;;
    engines)
      for e in $ENGINES; do run engines "$e" --engine "$e" --modes none,full,lean2,aware --lockstep; done ;;
    pressure)
      for n in 1 2 4; do run pressure "people$n" --contributors "$n" --modes none,lean2,aware --lockstep; done ;;
    realtime)
      run realtime people2 --contributors 2 --modes none,lean2,aware ;;
    bounds)
      for e in manual langgraph; do run bounds "${e}_s3" --engine "$e" --modes lean2,aware --lockstep --s 3; done ;;
    behavior)
      for e in manual langgraph; do run behavior "$e" --engine "$e" --modes aware --lockstep --behavior-check; done ;;
    stress)
      for e in manual langgraph; do
        DEST=runs/stress SCEN=stress run stress "$e" --engine "$e" --rounds 4 --lockstep --behavior-check \
          --ledger-llm-threshold 100 --modes lean2,aware,aware@300,aware@100,cut@300,cut@100
      done ;;
    *) echo "unknown experiment: $exp"; exit 1 ;;
  esac
done

[ ${#DONE[@]} -eq 0 ] && exit 1
echo
echo "== Comparison (this invocation only)"
csv="$OUT/keepup.csv"
[[ " $EXPS " == *" stress "* ]] && csv=runs/stress/stress.csv
python3 -m analysis.compare "${DONE[@]}" --csv "$csv"
