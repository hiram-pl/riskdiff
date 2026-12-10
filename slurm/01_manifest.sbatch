#!/bin/bash
#SBATCH --job-name=rd_manifest
#SBATCH --partition=savio3_htc
#SBATCH --cpus-per-task=4
#SBATCH --time=04:00:00
# Cost: ~5-15 SU. Downloads submissions.zip (~1.5 GB) and builds the manifest.
set -euo pipefail
source "$SLURM_SUBMIT_DIR/config.env"
source "$RD_VENV/bin/activate"
python -m riskdiff.manifest --fetch
