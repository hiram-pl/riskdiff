"""Build the filing manifest from SEC's bulk submissions.zip.

One download (~1.5 GB, rebuilt nightly by the SEC) gives every company's filing
history, including the primary document name for each filing and the item codes
for every 8-K. Outputs, all in $RD_ROOT/manifest/:

  filings_10k.parquet   one row per 10-K to download (with shard + URL)
  events_8k.parquet     every 8-K with its item codes (free outcome variables)
  companies.parquet     name, SIC, tickers, exchanges, state, filer category

Usage:
  python -m riskdiff.manifest --fetch          # download submissions.zip, then build
  python -m riskdiff.manifest --zip path.zip   # build from a zip you already have
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path

import pandas as pd

from . import paths

SUBMISSIONS_URL = "https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip"
CIK_RE = re.compile(r"CIK(\d{10})")
COLS = [
    "accessionNumber", "filingDate", "reportDate", "acceptanceDateTime", "form",
    "items", "size", "isXBRL", "isInlineXBRL", "primaryDocument", "primaryDocDescription",
]


def fetch_zip(dest: Path) -> Path:
    import requests

    ua = os.environ.get("SEC_USER_AGENT", "")
    if "@" not in ua or "CHANGEME" in ua or "your_email" in ua:
        sys.exit("Set SEC_USER_AGENT in config.local.env to 'Your Name you@berkeley.edu' first.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    print(f"Downloading {SUBMISSIONS_URL} -> {dest}", flush=True)
    with requests.get(SUBMISSIONS_URL, headers={"User-Agent": ua}, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 22):
                f.write(chunk)
    tmp.rename(dest)
    print(f"Done: {dest.stat().st_size/1e9:.2f} GB", flush=True)
    return dest


def _columns(block: dict) -> dict[str, list]:
    n = len(block.get("accessionNumber", []))
    return {c: block.get(c, [None] * n) for c in COLS}


def build(zip_path: Path, forms_10k: set[str], start: str, end: str) -> None:
    out = paths.ensure(paths.manifest_dir())
    tenk, eightk, companies = [], [], []
    t0 = time.time()
    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if n.endswith(".json")]
        print(f"{len(names):,} JSON files in zip", flush=True)
        for i, name in enumerate(names):
            raw = zf.read(name)
            # Cheap pre-filter: skip entities that never filed a 10-K or 8-K.
            if b'"10-K' not in raw and b'"8-K' not in raw:
                continue
            m = CIK_RE.search(name)
            if not m:
                continue
            cik = int(m.group(1))
            d = json.loads(raw)
            if "filings" in d:  # main file: company metadata + recent filings
                companies.append({
                    "cik": cik,
                    "name": d.get("name"),
                    "sic": d.get("sic"),
                    "sic_description": d.get("sicDescription"),
                    "tickers": ",".join(d.get("tickers") or []),
                    "exchanges": ",".join(x for x in (d.get("exchanges") or []) if x),
                    "state_of_incorporation": d.get("stateOfIncorporation"),
                    "fiscal_year_end": d.get("fiscalYearEnd"),
                    "category": d.get("category"),
                    "entity_type": d.get("entityType"),
                })
                block = d["filings"].get("recent", {})
            else:  # overflow file: same columnar layout, older filings
                block = d
            cols = _columns(block)
            for j, form in enumerate(cols["form"]):
                if form is None:
                    continue
                fdate = cols["filingDate"][j] or ""
                if form in forms_10k and start <= fdate <= end:
                    tenk.append({
                        "cik": cik,
                        "accession": cols["accessionNumber"][j],
                        "form": form,
                        "filing_date": fdate,
                        "report_date": cols["reportDate"][j],
                        "accepted": cols["acceptanceDateTime"][j],
                        "primary_document": cols["primaryDocument"][j],
                        "size": cols["size"][j],
                        "is_xbrl": cols["isXBRL"][j],
                        "is_inline_xbrl": cols["isInlineXBRL"][j],
                    })
                elif form in ("8-K", "8-K/A"):
                    eightk.append({
                        "cik": cik,
                        "accession": cols["accessionNumber"][j],
                        "form": form,
                        "filing_date": fdate,
                        "report_date": cols["reportDate"][j],
                        "items": cols["items"][j],
                    })
            if i % 50000 == 0:
                print(f"  {i:,}/{len(names):,} files, {len(tenk):,} 10-Ks, "
                      f"{len(eightk):,} 8-Ks, {time.time()-t0:.0f}s", flush=True)

    df = pd.DataFrame(tenk).drop_duplicates("accession")
    df["shard"] = [paths.shard_of(a) for a in df["accession"]]

    def url(r) -> str:
        acc = r.accession.replace("-", "")
        doc = r.primary_document if isinstance(r.primary_document, str) and r.primary_document else f"{r.accession}.txt"
        return f"https://www.sec.gov/Archives/edgar/data/{r.cik}/{acc}/{doc}"

    df["url"] = [url(r) for r in df.itertuples()]
    df = df.sort_values(["shard", "filing_date"]).reset_index(drop=True)
    df.to_parquet(out / "filings_10k.parquet", index=False)
    pd.DataFrame(eightk).drop_duplicates("accession").to_parquet(out / "events_8k.parquet", index=False)
    pd.DataFrame(companies).drop_duplicates("cik").to_parquet(out / "companies.parquet", index=False)

    print("\n10-Ks by filing year:")
    print(df.groupby(df.filing_date.str[:4]).size().to_string())
    print(f"\nTotal 10-Ks: {len(df):,}   8-Ks: {len(eightk):,}   companies: {len(companies):,}")
    print(f"Wrote manifest to {out} in {time.time()-t0:.0f}s")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true", help="download submissions.zip first")
    ap.add_argument("--zip", type=Path, default=None)
    a = ap.parse_args()
    zpath = a.zip or (paths.manifest_dir() / "submissions.zip")
    if a.fetch:
        fetch_zip(zpath)
    forms = set(os.environ.get("RD_FORMS", "10-K,10-K405,10-KT").split(","))
    build(zpath, forms, os.environ.get("RD_START_DATE", "2006-01-01"),
          os.environ.get("RD_END_DATE", "2026-12-31"))


if __name__ == "__main__":
    main()
