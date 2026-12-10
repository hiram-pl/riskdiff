#!/bin/bash
#SBATCH --job-name=rd_embed
#SBATCH --time=08:00:00
# Array of 8 tasks on A5000s (bin/submit sets flags). Task k embeds shards k, k+8, ...
# Cost: ~18.68 SU per GPU-hour; expect ~20-60 GPU-hours total (~400-1,100 SU).
source "$SLURM_SUBMIT_DIR/slurm/lib.sh"
TASK="${SLURM_ARRAY_TASK_ID:-0}"
shards=$(seq -s, "$TASK" 8 $((RD_NUM_SHARDS-1)))
EMB_DIR="$RD_ROOT/emb/$(model_tag "$RD_EMBED_MODEL")-d$RD_EMBED_DIM"
n_emb() { (ls "$EMB_DIR"/emb_*.parquet 2>/dev/null || true) | wc -l; }
if (( $(n_emb) >= RD_NUM_SHARDS )); then echo "embeddings complete"; chain_finish; exit 0; fi
python -m riskdiff.embed --shards "$shards"
(( $(n_emb) >= RD_NUM_SHARDS )) && chain_finish
exit 0
