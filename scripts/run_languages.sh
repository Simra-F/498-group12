#!/usr/bin/env bash
# The language experiment, separate from the keep-up experiments: one full run per sandbox repository
# (JavaScript, Python, Java, C++), manual engine, modes none and lean2 (none is the no-sync baseline, so each
# language gets its own gain over none). Results go to runs/languages/<language>/.
# Needs a running vLLM server (bash scripts/serve_vllm.sh).
#
#   bash scripts/run_languages.sh                  # all four languages
#   bash scripts/run_languages.sh python cpp       # only some
#   RUNS=3 bash scripts/run_languages.sh           # fewer runs per scenario (default 5)
#   MODES=lean2 bash scripts/run_languages.sh      # lean2 only, as before
#
# Each language's own tests run on the merged result when its toolchain is installed (node, pytest, javac/java,
# c++); otherwise the tests column reads "not measured". The check below says which ones will run.
set -uo pipefail
cd "$(dirname "$0")/.."
MODEL="${MODEL:-Qwen/Qwen2.5-7B-Instruct}"
BASE_URL="${BASE_URL:-http://localhost:8000/v1}"
RUNS="${RUNS:-5}"
SCENARIOS="${SCENARIOS:-moderate,heavy,churn}"
MODES="${MODES:-none,lean2}"
LANGS="${*:-javascript python java cpp}"

curl -s "${BASE_URL%/v1}/v1/models" >/dev/null || { echo "No vLLM server at $BASE_URL. Run: bash scripts/serve_vllm.sh"; exit 1; }

echo "== Test toolchains"
python3 -c "
from ctxdrift.repository.taskspec import load_task
for n in '$LANGS'.split():
    t = load_task(n)
    print(f'  {n:<11} tests: {\"run\" if t.tests_available() else \"not measured\"}  ({t.test_command})')
"

DONE=()
mkdir -p logs
for lang in $LANGS; do
  dest="runs/languages/$lang" log="logs/languages_$lang.log"
  mkdir -p "$dest"
  echo "== $lang  ($(date +%H:%M))"
  if python3 -u -m ctxdrift.run_experiment --task "$lang" --engine manual --modes "$MODES" --lockstep \
      --backend vllm --base-url "$BASE_URL" --mas-model "$MODEL" --temperature 0 \
      --runs "$RUNS" --scenarios "$SCENARIOS" --s 0 --out "$dest" > "$log" 2>&1; then
    echo "   $(tail -1 "$log")"
    DONE+=("$(tail -1 "$log" | sed 's/^Saved to //')")
  else
    echo "   FAILED: see $log"; tail -5 "$log"
  fi
done

[ ${#DONE[@]} -eq 0 ] && exit 1
echo
echo "== Comparison across languages"
python3 -m analysis.compare "${DONE[@]}" --csv runs/languages/languages.csv
