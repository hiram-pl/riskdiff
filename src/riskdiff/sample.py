"""Draw stratified samples of risk factors for the pilot, the teacher run and hand labeling.

Stratified by filing year so 2006 and 2026 are both represented.
Writes a self-contained parquet (all text included) to $RD_ROOT/samples/<name>.parquet.

Usage:
  python -m riskdiff.sample --name pilot --n 1500
  python -m riskdiff.sample --name teacher --n 50000
  python -m riskdiff.sample --name handlabel --n 600 --exclude pilot
"""
from __future__ import annotations

import argparse

import pandas as pd

from . import paths


def load_all(columns: list[str]) -> pd.DataFrame:
    parts = sorted((paths.root() / "parsed").glob("risk_factors_*.parquet"))
    if not parts:
        raise SystemExit("No parsed shards yet. Run the parse step first.")
    return pd.concat([pd.read_parquet(p, columns=columns) for p in parts], ignore_index=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--n", type=int, required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--exclude", nargs="*", default=[], help="names of earlier samples to exclude")
    a = ap.parse_args()
    df = load_all(["rf_id", "accession", "cik", "rf_idx", "section", "heading", "body", "is_preamble"])
    df = df[~df.is_preamble & (df.body.str.len() >= 50)]
    man = pd.read_parquet(paths.manifest_dir() / "filings_10k.parquet", columns=["accession", "filing_date"])
    df = df.merge(man, on="accession", how="left")
    df["year"] = df.filing_date.str[:4]
    for ex in a.exclude:
        prev = pd.read_parquet(paths.samples_dir() / f"{ex}.parquet", columns=["rf_id"])
        df = df[~df.rf_id.isin(prev.rf_id)]
    per_year = max(1, a.n // df.year.nunique())
    out = df.sample(frac=1, random_state=a.seed).groupby("year").head(per_year).reset_index(drop=True)
    dest = paths.ensure(paths.samples_dir()) / f"{a.name}.parquet"
    out.to_parquet(dest, index=False)
    print(f"wrote {len(out):,} rows ({per_year}/year across {df.year.nunique()} years) to {dest}")


if __name__ == "__main__":
    main()
