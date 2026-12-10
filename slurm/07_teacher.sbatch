#!/bin/bash
#SBATCH --job-name=rd_teacher
#SBATCH --time=08:00:00
# A larger model labels a stratified sample (default 50,000). Uses: (1) agreement check on the
# main labels, (2) training data if you later distill a small classifier for the daily pipeline.
source "$SLURM_SUBMIT_DIR/slurm/lib.sh"
[[ -f "$RD_ROOT/samples/teacher.parquet" ]] || python -m riskdiff.sample --name teacher --n "$RD_TEACHER_N" --exclude pilot
OUT="llm/$RD_RUN_NAME/teacher_$(model_tag "$RD_TEACHER_MODEL")"
if [[ -f "$RD_ROOT/$OUT/_DONE" ]]; then echo "teacher labels complete"; chain_finish; exit 0; fi
start_vllm "$RD_TEACHER_MODEL"
python -m riskdiff.extract --input "$RD_ROOT/samples/teacher.parquet" --out "$RD_ROOT/$OUT" \
  --model-label "$RD_TEACHER_MODEL" --stop-after "$(budget_seconds)"
