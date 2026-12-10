#!/bin/bash
#SBATCH --job-name=rd_pilot
#SBATCH --time=03:00:00
# Measures real throughput and label quality on ~1,500 risk factors for one model + GPU profile.
# Run it 2-3 times with different RD_MODEL / RD_GPU_PROFILE, then compare reports.
# Cost: ~30-90 SU per pilot.
source "$SLURM_SUBMIT_DIR/slurm/lib.sh"
[[ -f "$RD_ROOT/samples/pilot.parquet" ]] || python -m riskdiff.sample --name pilot --n "$RD_PILOT_N"
OUT="llm/$RD_RUN_NAME/pilot_${RD_GPU_PROFILE}_$(model_tag "$RD_MODEL")"
start_vllm "$RD_MODEL"
python -m riskdiff.extract --input "$RD_ROOT/samples/pilot.parquet" --out "$RD_ROOT/$OUT" \
  --model-label "$RD_MODEL" --stop-after "$(budget_seconds)"
python -m riskdiff.report --runs "$OUT" --out "$RD_ROOT/reports/$(basename "$OUT").md"
