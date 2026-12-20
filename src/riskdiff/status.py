"""One-screen progress check across every stage. Cheap: reads only file names and flags.

Usage: python -m riskdiff.status
"""
from __future__ import annotations

import os

from . import paths


def main() -> None:
    r = paths.root()
    n = paths.num_shards()
    run = os.environ.get("RD_RUN_NAME", "rf-v1")
    man = paths.manifest_dir() / "filings_10k.parquet"
    print(f"RD_ROOT = {r}")
    print(f"manifest:   {'ready' if man.exists() else 'missing'}")
    dl = sum((paths.raw_dir(s) / '_DONE').exists() for s in range(n))
    files = sum(len(list(paths.raw_dir(s).glob('*.html.gz'))) for s in range(n) if paths.raw_dir(s).exists())
    arch = sum((paths.raw_dir(s) / '_ARCHIVED').exists() for s in range(n))
    print(f"download:   {dl}/{n} shards done, {files:,} documents on disk"
          + (f", {arch} shards archived to raw/shard_XXX.tar" if arch else ""))
    parsed = sum(paths.parsed_rf_path(s).exists() for s in range(n))
    print(f"parse:      {parsed}/{n} shards")
    llm = sum((paths.llm_dir(run, s) / '_DONE').exists() for s in range(n))
    started = sum(paths.llm_dir(run, s).exists() for s in range(n))
    print(f"llm [{run}]: {llm}/{n} shards done, {started} started")
    emb_root = r / "emb"
    for tag_dir in sorted(emb_root.glob("*")) if emb_root.exists() else []:
        print(f"embed [{tag_dir.name}]: {len(list(tag_dir.glob('emb_*.parquet')))}/{n} shards")
    fails = r / "raw" / "failures.csv"
    if fails.exists():
        print(f"download failures logged: {sum(1 for _ in open(fails)) - 1:,} (see {fails})")


if __name__ == "__main__":
    main()
