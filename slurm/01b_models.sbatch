#!/bin/bash
#SBATCH --job-name=rd_models
#SBATCH --partition=savio3_htc
#SBATCH --cpus-per-task=2
#SBATCH --time=06:00:00
# Cost: ~5-30 SU. Pre-downloads model weights to $HF_HOME so GPU jobs don't wait on the network.
set -euo pipefail
source "$SLURM_SUBMIT_DIR/config.env"
source "$RD_VENV/bin/activate"
python - <<'PY'
import os
from huggingface_hub import snapshot_download
for m in dict.fromkeys([os.environ["RD_MODEL"], os.environ["RD_MODEL_FALLBACK"],
                        os.environ["RD_TEACHER_MODEL"], os.environ["RD_EMBED_MODEL"], "Qwen/Qwen3-0.6B"]):
    try:
        p = snapshot_download(m)
        print("OK  ", m, p, flush=True)
    except Exception as e:
        print("FAIL", m, type(e).__name__, e, flush=True)
PY
