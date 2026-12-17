#!/usr/bin/env bash
# Install vLLM (open source) into its own environment, separate from the experiment's Python, so its large
# dependencies never clash with the project's. Run once on a GPU machine (e.g. iCRN). No root needed.
#   bash scripts/setup_vllm.sh                   # environment in ~/vllm-env
#   VLLM_VENV=/scratch/me/vllm-env bash scripts/setup_vllm.sh
set -euo pipefail
VENV="${VLLM_VENV:-$HOME/vllm-env}"
if [ -x "$VENV/bin/vllm" ]; then echo "vLLM already installed in $VENV"; exit 0; fi
# vLLM ships wheels for a limited range of Python versions; use conda to get Python 3.12 when it is available.
if command -v conda >/dev/null; then
  conda create -y -p "$VENV" python=3.12
else
  python3 -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install -q --upgrade pip
"$VENV/bin/python" -m pip install vllm
"$VENV/bin/vllm" --version
echo "Done. Start the server with: bash scripts/serve_vllm.sh"
