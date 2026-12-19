"""Pilot / progress report: parse quality, label validity, throughput and projected SU cost.

Usage:
  python -m riskdiff.report --runs llm/rf-v1/pilot_a40 llm/rf-v1/pilot_a5000 --out pilot_report.md
  python -m riskdiff.report --parse-only
  python -m riskdiff.report --runs llm/rf-v1 llm/rf-v1/teacher_<model> --out full_report.md  # full run
A run directory holds part files directly (pilot, teacher) or shard_XXX/ subdirectories (full run).
Paths in --runs are relative to $RD_ROOT unless absolute.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pandas as pd

from . import paths

SU_PER_GPU_HOUR = {
    "a40": float(os.environ.get("RD_SU_PER_GPU_HOUR_A40", 29.36)),
    "a5000": float(os.environ.get("RD_SU_PER_GPU_HOUR_A5000", 18.68)),
    "a5000x2": 2 * float(os.environ.get("RD_SU_PER_GPU_HOUR_A5000", 18.68)),
}


def parse_quality() -> tuple[str, int]:
    parts = sorted((paths.root() / "parsed").glob("filings_*.parquet"))
    if not parts:
        return "No parsed shards yet.\n", 0
    f = pd.concat([pd.read_parquet(p, columns=["accession", "status", "seg_method", "heading_style", "n_rf",
                                               "item1a_chars"]) for p in parts])
    man = pd.read_parquet(paths.manifest_dir() / "filings_10k.parquet", columns=["accession", "filing_date"])
    f = f.merge(man, on="accession", how="left")
    f["year"] = f.filing_date.str[:4]
    ok = f[f.status == "ok"]
    by_year = ok.groupby("year").agg(filings=("accession", "size"), median_rf=("n_rf", "median"),
                                     paragraph_fallback=("seg_method", lambda s: (s == "paragraph").mean()))
    lines = ["## Parse quality", "",
             f"Filings parsed: {len(f):,} across {len(parts)} shards.", "",
             "Status counts:", "", "```", f.status.value_counts().to_string(), "```", "",
             "Heading style among ok filings:", "", "```", ok.heading_style.value_counts().to_string(), "```", "",
             "By filing year (ok filings): median risk factors per filing, share using paragraph fallback:",
             "", "```", by_year.to_string(float_format=lambda x: f"{x:.2f}"), "```", ""]
    return "\n".join(lines), int(ok.n_rf.sum())


# Columns the report needs: a full run has millions of rows, so skip raw text and alternatives.
REPORT_COLS = ["rf_id", "ok", "error", "truncated", "prompt_tokens", "completion_tokens", "model",
               "prompt_version", "prompt_hash", "category", "occurrence", "framing", "specificity",
               "quantified", "topic", "entities"]


def _part_time(p: Path) -> int:
    """part_<time_ns>.parquet -> time_ns, so retries sort after the rows they replace."""
    try:
        return int(p.stem.split("_", 1)[1])
    except (IndexError, ValueError):
        return 0


def load_run(d: Path) -> tuple[pd.DataFrame, list[dict], int]:
    """One run directory: either part files directly (pilot, teacher) or shard_XXX/ subdirectories
    (full run). Rows repeated by retries are deduplicated: keep the ok row, otherwise the latest.
    Returns (rows, session stats, duplicate rows dropped)."""
    parts = sorted(d.glob("part_*.parquet")) + sorted(d.glob("shard_*/part_*.parquet"))
    frames = []
    for p in parts:
        t = pd.read_parquet(p, columns=REPORT_COLS)
        t["_t"] = _part_time(p)
        frames.append(t)
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    dups = 0
    if not df.empty:
        n = len(df)
        df = (df.sort_values(["ok", "_t"]).drop_duplicates("rf_id", keep="last")
                .drop(columns="_t").reset_index(drop=True))
        dups = n - len(df)
    stats = [json.loads(p.read_text())
             for p in sorted(d.glob("stats_*.json")) + sorted(d.glob("shard_*/stats_*.json"))]
    return df, stats, dups


def run_section(d: Path, total_rows: int) -> tuple[str, pd.DataFrame]:
    df, stats, dups = load_run(d)
    if df.empty:
        return f"## {d.name}\n\nNo results yet.\n", df
    profile = (stats[0].get("gpu_profile") if stats else "") or "a40"
    wall = sum(s["wall_seconds"] for s in stats)
    n = sum(s["rows_this_session"] for s in stats)
    items_h = n / wall * 3600 if wall else float("nan")
    su_h = SU_PER_GPU_HOUR.get(profile, float("nan"))
    su_per_1k = su_h / items_h * 1000 if items_h else float("nan")
    lines = [f"## {d.name}", "",
             f"- Model: {df.model.iloc[0]} | prompt {df.prompt_version.iloc[0]} ({df.prompt_hash.iloc[0]}) | GPU profile: {profile}",
             f"- Rows: {len(df):,} unique risk factors ({dups:,} duplicate rows from retries dropped)"
             + (f" | {len(df) / total_rows:.1%} of the {total_rows:,} parsed" if total_rows else ""),
             f"- Valid JSON + schema: {df.ok.mean():.2%} | truncated inputs: {df.truncated.mean():.1%}",
             f"- Tokens per item: {df.prompt_tokens.mean():.0f} in, {df.completion_tokens.mean():.0f} out",
             f"- Throughput: {items_h:,.0f} items per GPU-profile-hour ({wall/3600:.2f} h measured)",
             f"- Cost: {su_per_1k:.2f} SU per 1,000 risk factors at {su_h:.2f} SU/h",
             f"- **Projected full run ({total_rows:,} risk factors): {su_per_1k*total_rows/1000:,.0f} SU, "
             f"{total_rows/items_h:,.0f} GPU-profile-hours**" if total_rows else "- (parse not finished: no projection)",
             "", "Errors:", "", "```", df.error.fillna("").replace("", "none").value_counts().head(8).to_string(), "```", "",
             "Category mix:", "", "```", df.category.value_counts(normalize=True).head(22).round(3).to_string(), "```", "",
             "Occurrence x framing:", "", "```",
             pd.crosstab(df.occurrence, df.framing, normalize=True).round(3).to_string(), "```", ""]
    return "\n".join(lines), df


def agreement(dfs: dict[str, pd.DataFrame]) -> str:
    names = list(dfs)
    if len(names) < 2:
        return ""
    a, b = dfs[names[0]], dfs[names[1]]
    m = a[a.ok].merge(b[b.ok], on="rf_id", suffixes=("_a", "_b"))
    if m.empty:
        return ""
    return "\n".join([f"## Agreement: {names[0]} vs {names[1]} ({len(m):,} shared rows)", "",
                      f"- category: {(m.category_a == m.category_b).mean():.1%}",
                      f"- occurrence: {(m.occurrence_a == m.occurrence_b).mean():.1%}",
                      f"- framing: {(m.framing_a == m.framing_b).mean():.1%}",
                      f"- specificity within 1: {((m.specificity_a - m.specificity_b).abs() <= 1).mean():.1%}", ""])


def examples(df: pd.DataFrame, n: int = 40) -> str:
    samp_path = paths.samples_dir() / "pilot.parquet"
    if df.empty or not samp_path.exists():
        return ""
    s = pd.read_parquet(samp_path, columns=["rf_id", "heading", "body", "year"])
    m = df[df.ok].merge(s, on="rf_id")
    m = m.sample(min(n, len(m)), random_state=1)
    out = [f"## {len(m)} random examples to eyeball", ""]
    for r in m.itertuples():
        out += [f"**{r.year} | {r.heading[:200]}**", "",
                f"> {r.body[:400].replace(chr(10), ' ')}...", "",
                f"`{r.category}` · occurrence `{r.occurrence}` · framing `{r.framing}` · "
                f"specificity {r.specificity} · quantified {r.quantified} · topic: {r.topic} · entities {r.entities}", ""]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="*", default=[])
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--parse-only", action="store_true")
    a = ap.parse_args()
    pq_text, total = parse_quality()
    sections, dfs = [pq_text], {}
    if not a.parse_only:
        for r in a.runs:
            d = Path(r) if Path(r).is_absolute() else paths.root() / r
            text, df = run_section(d, total)
            sections.append(text)
            dfs[d.name] = df
        sections.append(agreement(dfs))
        if dfs:
            sections.append(examples(next(iter(dfs.values()))))
    report = "# RiskDiff report\n\n" + "\n".join(sections)
    out = a.out or (paths.root() / "reports" / "report.md")
    paths.ensure(out.parent)
    out.write_text(report)
    print(report[:6000])
    print(f"\nFull report: {out}")


if __name__ == "__main__":
    main()
