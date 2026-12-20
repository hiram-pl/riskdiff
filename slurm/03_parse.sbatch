#!/bin/bash
#SBATCH --job-name=rd_parse
#SBATCH --partition=savio3
#SBATCH --nodes=1
#SBATCH --time=12:00:00
# savio3 bills the whole node (32 cores x 1.00 SU = 32 SU/hour) but is the cheapest per core
# when all cores are busy. Expect 2-5 hours (~65-160 SU). Parses only shards whose download
# finished; resubmit later to pick up the rest.
set -euo pipefail
source "$SLURM_SUBMIT_DIR/config.env"
source "$RD_VENV/bin/activate"
# raw/ archived by 09_archive_raw: parsing now would find no documents. Unpack first.
if compgen -G "$RD_ROOT/raw/shard_*/_ARCHIVED" > /dev/null; then
  echo "raw/ is archived. Unpack before parsing:" >&2
  echo "  cd $RD_ROOT/raw && for t in shard_*.tar; do tar -xf \"\$t\" && rm \"\${t%.tar}/_ARCHIVED\"; done" >&2
  exit 1
fi
python -m riskdiff.parse_item1a --workers "${SLURM_CPUS_ON_NODE:-32}" ${RD_PARSE_ARGS:-}  # e.g. RD_PARSE_ARGS=--force
python -m riskdiff.report --parse-only --out "$RD_ROOT/reports/parse_report.md"
