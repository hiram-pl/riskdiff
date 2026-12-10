#!/bin/bash
#SBATCH --job-name=rd_embed
#SBATCH --time=08:00:00
# Array of 8 tasks on A5000s (bin/submit sets flags). Task k embeds shards k, k+8, ...
# Cost: ~18.68 SU per GPU-hour; expect ~20-60 GPU-hours total (~400-1,100 SU).
source "$SLURM_SUBMIT_DIR/slurm/lib.sh"
TASK="${SLURM_ARRAY_TASK_ID:-0}"
shards=$(seq -s, "$TASK" 8 $((RD_NUM_SHARDS-1)))
python -m riskdiff.embed --shards "$shards"
