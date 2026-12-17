#!/usr/bin/env bash
# Set up ctxdrift on a Linux machine without root: Python packages, Node (JavaScript sandbox), a JDK (Java sandbox),
# a C++ compiler check (C++ sandbox), then the offline tests. The model server is separate: scripts/setup_vllm.sh.
#   bash scripts/setup.sh
set -euo pipefail
PREFIX="$HOME/.local"
mkdir -p "$PREFIX/bin"
export PATH="$PREFIX/bin:$PREFIX/node/bin:$PREFIX/jdk/bin:$PATH"

echo "== GPU"; nvidia-smi --query-gpu=name,memory.total --format=csv || echo "No GPU visible: pick a GPU server"

echo "== Python packages"
python3 -m pip install -q --user -r requirements.txt
echo "== LangGraph / LangChain (only for --engine langgraph / langchain; needs Python >= 3.10)"
python3 -m pip install -q --user -r requirements-frameworks.txt \
  || echo "LangGraph/LangChain install failed: --engine manual still works."

echo "== Node (optional: only for the final node --test check)"
# Home on these servers is often a network filesystem where tar fails ("Directory renamed before its status
# could be extracted"), so unpack on local disk first and copy the result home.
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ctxdrift.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
if ! command -v node >/dev/null; then
  V=v22.11.0
  if curl -fsSL -o "$TMP/node.tar.xz" "https://nodejs.org/dist/$V/node-$V-linux-x64.tar.xz" \
     && tar -xJf "$TMP/node.tar.xz" -C "$TMP"; then
    rm -rf "$PREFIX/node" && cp -r "$TMP/node-$V-linux-x64" "$PREFIX/node"
  else
    echo "Node install failed: continuing (tests_pass will show '-')."
  fi
fi
node --version || true

echo "== JDK (optional: only for the Java sandbox's tests)"
if ! command -v javac >/dev/null; then
  if curl -fsSL -o "$TMP/jdk.tar.gz" "https://api.adoptium.net/v3/binary/latest/21/ga/linux/x64/jdk/hotspot/normal/eclipse" \
     && tar -xzf "$TMP/jdk.tar.gz" -C "$TMP"; then
    rm -rf "$PREFIX/jdk" && cp -r "$(ls -d "$TMP"/jdk-21* | head -1)" "$PREFIX/jdk"
  else
    echo "JDK install failed: continuing (Java test results will show '-')."
  fi
fi
javac -version 2>&1 || true

echo "== C++ compiler (needed only for the C++ sandbox's tests; not installable without root)"
command -v c++ >/dev/null && c++ --version | head -1 || echo "No c++ found: C++ test results will show '-' (ask for gcc, or use conda: conda install -c conda-forge gxx)"

echo "== Offline tests"
python3 -m pytest -q tests | tail -1
echo
echo "== Which sandboxes can run their tests here"
python3 -c "
import sys; sys.path.insert(0, '.')
from ctxdrift.taskspec import available, load_task
for n in available():
    t = load_task(n); print(f'  {n:<11} tests runnable: {t.tests_available()}  ({t.test_command})')
"
echo "Done. In every new terminal run:  export PATH=\"$PREFIX/bin:$PREFIX/node/bin:$PREFIX/jdk/bin:\$PATH\""
echo "Then install and start the model server: bash scripts/setup_vllm.sh && bash scripts/serve_vllm.sh"
