#!/usr/bin/env bash
# One-time setup, run on a Savio LOGIN node from the repo root:  bash setup/setup_env.sh
# Creates the Python venv on scratch with the CPU-side packages. The GPU packages (vLLM,
# sentence-transformers) are installed by the 00_smoke_gpu job on a real GPU node, so the
# PyTorch build matches that node's NVIDIA driver.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
source "$REPO/config.env"
mkdir -p "$RD_ROOT" "$HF_HOME" "$PIP_CACHE_DIR" "$UV_CACHE_DIR"

# Use the cluster's Python module, not /usr/bin/python3.x: the system Pythons lack Python.h, and
# Triton (inside vLLM) compiles a small C helper against it at startup.
module load "$RD_PYTHON_MODULE"
PY="$(command -v python3)"
echo "Using $PY ($($PY --version))"
"$PY" -c 'import sys; assert sys.version_info >= (3, 10), "need Python >= 3.10"'
"$PY" -c 'import os, sysconfig; h = os.path.join(sysconfig.get_paths()["include"], "Python.h"); assert os.path.exists(h), "no Python.h for " + h + ": pick another RD_PYTHON_MODULE"'

if [[ ! -d "$RD_VENV" ]]; then
  "$PY" -m venv "$RD_VENV"
fi
source "$RD_VENV/bin/activate"
python -m pip install -q --upgrade pip uv
uv pip install -r "$REPO/requirements.txt"
python -c "import pandas, pyarrow, lxml, requests, openai, huggingface_hub; print('CPU environment OK')"
echo
echo "Next: set ACCOUNT and SEC_USER_AGENT in config.local.env (see config.env), then:"
echo "  bin/submit 00_smoke_cpu"
echo "  bin/submit 00_smoke_gpu"
