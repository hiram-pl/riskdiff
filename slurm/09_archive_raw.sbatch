#!/bin/bash
#SBATCH --job-name=rd_archive_raw
#SBATCH --partition=savio3_htc
#SBATCH --cpus-per-task=2
#SBATCH --time=06:00:00
# Pack raw/shard_XXX/*.html.gz into raw/shard_XXX.tar (plain tar: the files are already gzip) to
# free ~160,000 files from the scratch file quota. Per shard: tar to .tmp, verify byte for byte
# against the files on disk (tar --compare), rename, and only then delete the .html.gz files and
# write _ARCHIVED. _DONE stays, so 02_download never refetches. Resumable: finished shards are
# skipped. ~23 GB: expect 1-2 h, 2 cores x 2.67 SU = ~5-10 SU.
# To re-parse later, unpack first (keeps the tars; 03_parse refuses while _ARCHIVED exists):
#   cd $RD_ROOT/raw && for t in shard_*.tar; do tar -xf "$t" && rm "${t%.tar}/_ARCHIVED"; done
set -euo pipefail
source "$SLURM_SUBMIT_DIR/config.env"
cd "$RD_ROOT/raw"
n_done=0
for d in shard_*/; do
  s="${d%/}"
  if [[ -f "$s/_ARCHIVED" ]]; then n_done=$((n_done + 1)); continue; fi
  [[ -f "$s/_DONE" ]] || { echo "$s: download not finished, skipping"; continue; }
  n_files=$(find "$s" -maxdepth 1 -name '*.html.gz' | wc -l)
  if [[ ! -f "$s.tar" ]]; then
    rm -f "$s.tar.tmp"
    tar -cf "$s.tar.tmp" --exclude=_DONE --exclude=_ARCHIVED "$s"
    mv "$s.tar.tmp" "$s.tar"
  fi
  # verify: every file in the archive matches the disk, and the archive holds every file
  if ! tar --compare -f "$s.tar" > /dev/null; then
    echo "$s: archive differs from the files on disk; NOT deleting. Remove $s.tar and rerun." >&2
    exit 1
  fi
  n_tar=$(tar -tf "$s.tar" | grep -c '\.html\.gz$' || true)
  if [[ "$n_tar" -ne "$n_files" ]]; then
    echo "$s: archive has $n_tar documents, disk has $n_files; NOT deleting. Remove $s.tar and rerun." >&2
    exit 1
  fi
  find "$s" -maxdepth 1 -name '*.html.gz' -delete
  echo "$n_files documents in ../raw/$s.tar ($(date -Is))" > "$s/_ARCHIVED"
  n_done=$((n_done + 1))
  echo "$s: archived $n_files documents, $(du -h --apparent-size "$s.tar" | cut -f1)"
done
echo "archived shards: $n_done"
