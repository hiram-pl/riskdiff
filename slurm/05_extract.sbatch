#!/bin/bash
#SBATCH --job-name=rd_extract
#SBATCH --time=08:00:00
# Array job (bin/submit sets --array). Task k handles shards k, k+TASKS, k+2*TASKS, ...
# One vLLM start per task, then shard after shard. Resubmit to resume anything unfinished.
source "$SLURM_SUBMIT_DIR/slurm/lib.sh"
TASK="${SLURM_ARRAY_TASK_ID:-0}"
todo=()
for s in $(seq "$TASK" "$RD_EXTRACT_TASKS" $((RD_NUM_SHARDS-1))); do
  ss=$(printf "%03d" "$s")
  [[ -f "$RD_ROOT/llm/$RD_RUN_NAME/shard_$ss/_DONE" ]] && continue
  [[ -f "$RD_ROOT/parsed/risk_factors_$ss.parquet" ]] || { echo "shard $ss not parsed yet"; continue; }
  todo+=("$ss")
done
n_done=$( (ls "$RD_ROOT/llm/$RD_RUN_NAME"/shard_*/_DONE 2>/dev/null || true) | wc -l)
if [[ ${#todo[@]} -eq 0 ]]; then
  echo "nothing to do ($n_done of $RD_NUM_SHARDS shards done)"
  (( n_done >= RD_NUM_SHARDS )) && chain_finish
  exit 0
fi
echo "shards: ${todo[*]}"
start_vllm "$RD_MODEL"
for ss in "${todo[@]}"; do
  # budget_seconds floors at 600: that means <25 min left, too little to start another shard.
  if (( $(budget_seconds) <= 600 )); then echo "time budget used up: leaving shard $ss for the next link"; break; fi
  python -m riskdiff.extract --input "$RD_ROOT/parsed/risk_factors_$ss.parquet" \
    --out "$RD_ROOT/llm/$RD_RUN_NAME/shard_$ss" --model-label "$RD_MODEL" --stop-after "$(budget_seconds)"
done
