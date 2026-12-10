#!/bin/bash
#SBATCH --job-name=rd_smoke_cpu
#SBATCH --partition=savio3_htc
#SBATCH --cpus-per-task=1
#SBATCH --time=00:15:00
# Cost: ~0.7 SU. Checks that compute nodes can reach the SEC and Hugging Face.
set -uo pipefail
source "$SLURM_SUBMIT_DIR/config.env"
echo "node: $(hostname)"
for url in "https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip" \
           "https://huggingface.co/api/models/Qwen/Qwen3-0.6B" "https://pypi.org/simple/vllm/"; do
  code=$(curl -s -o /dev/null -I -m 20 -w "%{http_code}" -A "$SEC_USER_AGENT" "$url")
  echo "$code  $url"
done
source "$RD_VENV/bin/activate" 2>/dev/null && python -c "import pandas, pyarrow, lxml; print('cpu venv OK')" \
  || echo "venv missing: run setup/setup_env.sh on a login node"
echo "If the SEC line is not 200, compute nodes have no internet: run 01_manifest and 02_download"
echo "from a login node inside tmux instead (see README)."
