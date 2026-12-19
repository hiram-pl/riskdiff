#!/bin/bash
#SBATCH --job-name=rd_report
#SBATCH --partition=savio3_htc
#SBATCH --cpus-per-task=4
#SBATCH --time=02:00:00
# Full-run label report: coverage, valid rate, errors, category mix, tokens per item, and
# agreement with the teacher sample. Reads ~4.4 M rows (report columns only); 4 cores bring
# ~38 GB of memory. Expect under 30 min: 4 cores x 2.67 SU/core-hour = ~11 SU/hour, ~5 SU.
set -euo pipefail
source "$SLURM_SUBMIT_DIR/config.env"
source "$RD_VENV/bin/activate"
TEACHER="llm/$RD_RUN_NAME/teacher_$(echo "$RD_TEACHER_MODEL" | awk -F/ '{print tolower($NF)}')"
runs=("llm/$RD_RUN_NAME")
[[ -d "$RD_ROOT/$TEACHER" ]] && runs+=("$TEACHER")
OUT="$RD_ROOT/reports/full_report_${RD_RUN_NAME}.md"
python -m riskdiff.report --runs "${runs[@]}" --out "$OUT.tmp"
mv "$OUT.tmp" "$OUT"
echo "report written: $OUT"
