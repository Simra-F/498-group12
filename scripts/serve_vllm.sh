#!/usr/bin/env bash
# Start a local vLLM server (open source) for the experiments. It serves an open-weight model on localhost over the
# OpenAI-compatible protocol (a protocol only: no OpenAI service or key is involved). Prefix caching is on and the
# server reports how many prompt tokens came from its KV cache, so the experiments measure real cache hits.
#   bash scripts/serve_vllm.sh                                   # Qwen/Qwen2.5-7B-Instruct on port 8000
#   MODEL=Qwen/Qwen2.5-14B-Instruct bash scripts/serve_vllm.sh    # the 14B model (needs ~40 GB of GPU memory)
#   MAX_LEN=16384 bash scripts/serve_vllm.sh                      # if the KV cache still does not fit
# Startup fails with "KV cache is needed, which is larger than the available KV cache memory" when the GPU is too
# small for MAX_LEN: raise GPU_UTIL (up to ~0.95 when nothing else uses the GPU) or lower MAX_LEN.
set -euo pipefail
MODEL="${MODEL:-Qwen/Qwen2.5-7B-Instruct}"
PORT="${PORT:-8000}"
MAX_LEN="${MAX_LEN:-32768}"          # the default LangGraph/LangChain setups keep the whole history: leave room
GPU_UTIL="${GPU_UTIL:-0.95}"         # share of GPU memory vLLM may use (on a 20 GB MIG slice the 7B model needs most of it)
MAX_SEQS="${MAX_SEQS:-8}"            # the experiments send one request at a time; fewer slots leave more room for KV cache
VENV="${VLLM_VENV:-$HOME/vllm-env}"
export HF_HOME="${HF_HOME:-$HOME/hf-cache}"   # model weights; point at scratch space if $HOME is small

if [ ! -x "$VENV/bin/vllm" ]; then
  echo "vLLM is not installed in $VENV. Run: bash scripts/setup_vllm.sh"; exit 1
fi
if curl -s "localhost:$PORT/v1/models" >/dev/null; then
  echo "A server is already running on port $PORT:"; curl -s "localhost:$PORT/v1/models"; echo; exit 0
fi
if pgrep -x ollama >/dev/null; then
  echo "Ollama is running and holds GPU memory. Stop it first:  pkill -x ollama"; exit 1
fi
nohup "$VENV/bin/vllm" serve "$MODEL" --port "$PORT" --max-model-len "$MAX_LEN" --gpu-memory-utilization "$GPU_UTIL" \
  --max-num-seqs "$MAX_SEQS" --enable-prefix-caching --enable-prompt-tokens-details --seed 0 > "$HOME/vllm.log" 2>&1 &
PID=$!                               # watch the process we started (pgrep can miss it before it is renamed)
echo "Starting vLLM (pid $PID, log: ~/vllm.log). The first start downloads the model and can take several minutes..."
for _ in $(seq 900); do
  sleep 2
  curl -s "localhost:$PORT/v1/models" >/dev/null && break
  if ! kill -0 "$PID" 2>/dev/null; then echo "vLLM stopped. Last lines of ~/vllm.log:"; tail -20 "$HOME/vllm.log"; exit 1; fi
done
curl -s "localhost:$PORT/v1/models" >/dev/null || { echo "vLLM did not come up; see ~/vllm.log"; exit 1; }
echo "vLLM is up. Use:  --backend vllm --base-url http://localhost:$PORT/v1 --mas-model $MODEL"
