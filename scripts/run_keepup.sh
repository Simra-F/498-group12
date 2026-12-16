#!/usr/bin/env bash
# The "keep up" experiments: can a multi-agent system building ONE feature keep up while people keep changing the
# repository? Needs a running vLLM server (bash scripts/serve_vllm.sh). Results go to runs/keepup/<experiment>/.
#
#   bash scripts/run_keepup.sh                 # the main five experiments (not bounds / behavior)
#   bash scripts/run_keepup.sh engines         # only some: baselines | engines | pressure | languages | realtime | bounds | behavior
#   ENGINES=langchain bash scripts/run_keepup.sh engines   # only some engines (default: manual langgraph langchain)
#   RUNS=3 bash scripts/run_keepup.sh engines  # fewer runs per setting (default 5)
#
#   baselines  the earlier methods (none, lean, lean2 and the related-practice baselines restart / interval / commit)
#              next to the new setup (aware), in ONE run, so every gain is paired on the same repository changes
#   engines    manual vs LangGraph vs LangChain (framework defaults), modes none/full/hybrid/lean2/aware, JavaScript
#   pressure   1, 2 and 4 people changing the repository at the same time, modes none/lean2/aware
#   languages  Python, Java and C++ sandboxes, modes none/full/hybrid/lean2/aware (JavaScript comes from `engines`)
#   realtime   people act in parallel with the agents (not between stages): the realistic, non-paired setting
#   bounds     a looser staleness bound: lean2 and aware with s = 3 (updates only once >3 relevant changes pile up)
#   behavior   aware with --behavior-check (an LLM judges code changes that keep a function's name), manual + LangGraph
set -uo pipefail
cd "$(dirname "$0")/.."
MODEL="${MODEL:-Qwen/Qwen2.5-7B-Instruct}"
BASE_URL="${BASE_URL:-http://localhost:8000/v1}"
RUNS="${RUNS:-5}"
SCENARIOS="${SCENARIOS:-moderate,heavy,churn}"
OUT=runs/keepup
EXPS="${*:-baselines engines pressure languages realtime}"
ENGINES="${ENGINES:-manual langgraph langchain}"

curl -s "${BASE_URL%/v1}/v1/models" >/dev/null || { echo "No vLLM server at $BASE_URL. Run: bash scripts/serve_vllm.sh"; exit 1; }

run() {   # run <experiment> <label> <args...>
  local exp=$1 label=$2; shift 2
  mkdir -p "$OUT/$exp" logs
  echo "== $exp / $label  ($(date +%H:%M))"
  python3 -u -m ctxdrift.run_experiment --backend vllm --base-url "$BASE_URL" --mas-model "$MODEL" \
    --temperature 0 --runs "$RUNS" --scenarios "$SCENARIOS" --s 0 --t-max -1 --out "$OUT/$exp" "$@" \
    > "logs/keepup_${exp}_${label}.log" 2>&1 \
    && echo "   $(tail -1 "logs/keepup_${exp}_${label}.log")" \
    || { echo "   FAILED: see logs/keepup_${exp}_${label}.log"; tail -5 "logs/keepup_${exp}_${label}.log"; }
}

for exp in $EXPS; do
  case $exp in
    baselines)
      run baselines manual --modes none,full,lean,lean2,aware,restart,interval,commit --lockstep ;;
    engines)
      for e in $ENGINES; do
        run engines "$e" --engine "$e" --modes none,full,hybrid,lean2,aware --lockstep
      done ;;
    pressure)
      for n in 1 2 4; do
        run pressure "people$n" --contributors "$n" --modes none,lean2,aware --lockstep
      done ;;
    languages)
      for t in python java cpp; do
        run languages "$t" --task "$t" --modes none,full,hybrid,lean2,aware --lockstep
      done ;;
    realtime)
      run realtime people2 --contributors 2 --modes none,lean2,aware ;;
    bounds)
      for e in manual langgraph; do
        run bounds "${e}_s3" --engine "$e" --modes lean2,aware --lockstep --s 3
      done ;;
    behavior)
      for e in manual langgraph; do
        run behavior "$e" --engine "$e" --modes aware --lockstep --behavior-check
      done ;;
    *) echo "unknown experiment: $exp (baselines | engines | pressure | languages | realtime | bounds | behavior)"; exit 1 ;;
  esac
done

echo
echo "== Comparison"
python3 statistics/compare.py "$OUT"/*/* --csv "$OUT/keepup.csv"
