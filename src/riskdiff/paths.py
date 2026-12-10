"""Single source of truth for where files live. Everything hangs off $RD_ROOT."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path


def root() -> Path:
    r = os.environ.get("RD_ROOT")
    if not r:
        raise SystemExit("RD_ROOT is not set. Run `source config.env` first.")
    return Path(r)


def num_shards() -> int:
    return int(os.environ.get("RD_NUM_SHARDS", "64"))


def shard_of(accession: str, n: int | None = None) -> int:
    """Stable shard id from the accession number (never changes between runs)."""
    n = n or num_shards()
    return int(hashlib.md5(accession.encode()).hexdigest()[:8], 16) % n


def manifest_dir() -> Path:
    return root() / "manifest"


def raw_dir(shard: int) -> Path:
    return root() / "raw" / f"shard_{shard:03d}"


def parsed_rf_path(shard: int) -> Path:
    return root() / "parsed" / f"risk_factors_{shard:03d}.parquet"


def parsed_filing_path(shard: int) -> Path:
    return root() / "parsed" / f"filings_{shard:03d}.parquet"


def llm_dir(run_name: str, shard: int | str) -> Path:
    s = f"shard_{shard:03d}" if isinstance(shard, int) else str(shard)
    return root() / "llm" / run_name / s


def emb_path(model_tag: str, shard: int) -> Path:
    return root() / "emb" / model_tag / f"emb_{shard:03d}.parquet"


def samples_dir() -> Path:
    return root() / "samples"


def ensure(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p
