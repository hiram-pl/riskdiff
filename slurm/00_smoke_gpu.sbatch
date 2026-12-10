#!/bin/bash
#SBATCH --job-name=rd_smoke_gpu
#SBATCH --time=01:00:00
# GPU flags come from bin/submit (RD_GPU_PROFILE). Cost: <= ~20-30 SU.
# 1) installs vLLM into the venv on a real GPU node (so it matches the driver),
# 2) serves a tiny model and checks structured JSON output end to end.
set -euo pipefail
source "$SLURM_SUBMIT_DIR/config.env"
source "$RD_VENV/bin/activate"
nvidia-smi
if ! python -c "import vllm" 2>/dev/null; then
  echo "Installing vLLM + sentence-transformers (torch build chosen for this node's driver)..."
  uv pip install "vllm" "sentence-transformers" "transformers>=5.27" "py-spy" --torch-backend=auto  # 5.27 adds qwen4_moe; py-spy for hang dumps
fi
python - <<'PY'
import torch, vllm
print("torch", torch.__version__, "cuda", torch.version.cuda, "available", torch.cuda.is_available())
print("vllm", vllm.__version__)
assert torch.cuda.is_available(), "torch cannot see the GPU: driver/CUDA mismatch (see README)"
PY
export RD_VLLM_EXTRA_ARGS=""          # tiny text-only model
source "$SLURM_SUBMIT_DIR/slurm/lib.sh"
start_vllm "Qwen/Qwen3-0.6B"
python -m riskdiff.smoke_llm --base-url "$RD_BASE_URL"
echo "GPU smoke test passed $(date -Is)"
