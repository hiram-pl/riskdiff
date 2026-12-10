#!/bin/bash
#SBATCH --job-name=rd_download
#SBATCH --partition=savio3_htc
#SBATCH --cpus-per-task=2
#SBATCH --time=72:00:00
# Cost: ~2 cores x 2.67 SU x hours = ~5.3 SU/hour; expect 12-40 hours (~65-215 SU).
# Safe to resubmit: finished files and shards are skipped.
set -euo pipefail
source "$SLURM_SUBMIT_DIR/config.env"
source "$RD_VENV/bin/activate"
python -m riskdiff.download ${RD_DL_ARGS:-}
