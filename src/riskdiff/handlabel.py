"""Hand labels: draw the sample, export it for the labeling page, score LLM labels against it.

Work phase, week 1. Runs on the laptop against the copied data ($RD_ROOT = local copy).

  python -m riskdiff.handlabel sample --n 600          # samples/handlabel.parquet, drawn from the teacher sample
  python -m riskdiff.handlabel export                   # handlabel/tasks.json -> open tools/label.html
  python -m riskdiff.handlabel score --labels ~/Downloads/handlabels.json

The sample is drawn from inside the teacher sample (stratified by filing year), so both the main
run and the teacher can be scored on the same items. The task file carries the taxonomy from
schema.py and no model output, so labeling is blind.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds

from . import paths, schema

FIELDS = ["category", "occurrence", "framing", "specificity", "quantified"]


def handlabel_dir() -> Path:
    return paths.root() / "handlabel"


def cmd_sample(a: argparse.Namespace) -> None:
    dest = paths.samples_dir() / f"{a.name}.parquet"
    if dest.exists() and not a.force:
        raise SystemExit(f"{dest} exists; labels may already refer to it. Use --force to redraw.")
    src = pd.read_parquet(paths.samples_dir() / f"{a.source}.parquet")
    years = sorted(src.year.unique())
    per_year = max(1, a.n // len(years))
    # the remainder goes to randomly chosen years, one extra each, so exactly n are drawn
    extra = set(pd.Series(years).sample(n=max(0, a.n - per_year * len(years)), random_state=a.seed))
    quota = {y: per_year + (y in extra) for y in years}
    shuffled = src.sample(frac=1, random_state=a.seed)
    rank = shuffled.groupby("year").cumcount()
    out = (shuffled[rank < shuffled.year.map(quota)]
              .sort_values(["year", "rf_id"]).reset_index(drop=True))
    tmp = dest.with_suffix(".tmp")
    out.to_parquet(tmp, index=False)
    tmp.rename(dest)
    lo, hi = min(quota.values()), max(quota.values())
    print(f"wrote {len(out):,} rows ({lo}{'-' + str(hi) if hi > lo else ''}/year, {out.year.nunique()} years) "
          f"from {a.source} to {dest}", flush=True)


def cmd_export(a: argparse.Namespace) -> None:
    s = pd.read_parquet(paths.samples_dir() / f"{a.name}.parquet",
                        columns=["rf_id", "year", "section", "heading", "body"])
    s = s.sample(frac=1, random_state=a.seed).reset_index(drop=True)  # shuffled: no year order effects
    tasks = {
        "sample": a.name,
        "prompt_version": schema.PROMPT_VERSION,
        "prompt_hash": schema.prompt_hash(),
        "categories": schema.CATEGORIES,
        "occurrence": schema.OCCURRENCE,
        "framing": schema.FRAMING,
        "guide": schema.SYSTEM_PROMPT,
        "items": s.fillna("").to_dict(orient="records"),
    }
    dest = paths.ensure(handlabel_dir()) / f"tasks_{a.name}.json"
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(tasks, ensure_ascii=False))
    tmp.rename(dest)
    print(f"wrote {len(s):,} items to {dest}\nOpen tools/label.html in a browser and load that file.", flush=True)


def load_human(path: Path) -> pd.DataFrame:
    d = json.loads(path.read_text())
    h = pd.DataFrame(d["labels"] if isinstance(d, dict) else d)
    bad = h[~h.category.isin(list(schema.CATEGORIES) + ["skip"])]
    if len(bad):
        raise SystemExit(f"{len(bad)} labels have an unknown category, e.g. {bad.category.iloc[0]!r}")
    return h


def load_model(run_dir: Path, ids: set[str]) -> pd.DataFrame:
    """Model rows for these rf_ids from a run directory (part files directly or in shard_XXX/).
    Duplicates from retries: keep the ok row, otherwise the latest part file."""
    files = sorted(run_dir.glob("part_*.parquet")) + sorted(run_dir.glob("shard_*/part_*.parquet"))
    if not files:
        return pd.DataFrame()
    cols = ["rf_id", "ok"] + FIELDS
    frames = []
    for f in files:
        t = ds.dataset(f).to_table(columns=cols, filter=ds.field("rf_id").isin(pa.array(sorted(ids))))
        if t.num_rows:
            t = t.to_pandas()
            t["_t"] = int(f.stem.split("_", 1)[1]) if f.stem.split("_", 1)[1].isdigit() else 0
            frames.append(t)
    if not frames:
        return pd.DataFrame()
    m = pd.concat(frames, ignore_index=True)
    return m.sort_values(["ok", "_t"]).drop_duplicates("rf_id", keep="last").drop(columns="_t")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    w = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return c - w, c + w


def kappa(a: pd.Series, b: pd.Series) -> float:
    po = (a == b).mean()
    pa_, pb = a.value_counts(normalize=True), b.value_counts(normalize=True)
    pe = sum(pa_.get(k, 0) * pb.get(k, 0) for k in set(pa_.index) | set(pb.index))
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def score_one(name: str, h: pd.DataFrame, m: pd.DataFrame) -> list[str]:
    out = [f"## {name} vs hand labels", ""]
    if m.empty:
        return out + ["No model rows for these items.", ""]
    j = h.merge(m[m.ok], on="rf_id", suffixes=("_h", "_m"))
    out[0] += f" ({len(j)} items)"
    if j.empty:
        return out + ["No overlapping items.", ""]
    out += ["| Field | Agreement | 95% CI | Note |", "| --- | --- | --- | --- |"]
    for f in FIELDS:
        a, b = j[f + "_h"], j[f + "_m"]
        if f == "specificity":
            a, b = a.astype(int), b.astype(int)
        if f == "quantified":
            a, b = a.astype(bool), b.astype(bool)
        k = int((a == b).sum())
        lo, hi = wilson(k, len(j))
        note = ""
        if f == "category":
            note = f"kappa {kappa(a, b):.2f}"
        elif f == "specificity":
            note = f"within 1: {((a - b).abs() <= 1).mean():.1%}, mean diff (model - human) {(b - a).mean():+.2f}"
        out.append(f"| {f} | {k / len(j):.1%} | {lo:.1%}-{hi:.1%} | {note} |")
    conf = j[j.category_h != j.category_m].groupby(["category_h", "category_m"]).size()
    conf = conf.sort_values(ascending=False).head(10)
    out += ["", "Most common category disagreements (hand -> model):", "", "```",
            conf.to_string() if len(conf) else "none", "```", ""]
    era = pd.cut(j.year.astype(int), [2005, 2010, 2015, 2020, 2030], labels=["2006-10", "2011-15", "2016-20", "2021+"])
    by = j.assign(era=era, hit=j.category_h == j.category_m).groupby("era", observed=True).hit.agg(["mean", "size"])
    out += ["Category agreement by era:", "", "```", by.to_string(float_format=lambda x: f"{x:.2f}"), "```", ""]
    return out


def cmd_score(a: argparse.Namespace) -> None:
    h = load_human(Path(a.labels).expanduser())
    s = pd.read_parquet(paths.samples_dir() / f"{a.name}.parquet", columns=["rf_id", "year"])
    h = h.merge(s, on="rf_id", how="inner")
    skipped = h[h.category == "skip"]
    h = h[h.category != "skip"]
    lines = ["# Hand-label evaluation", "",
             f"- Hand labels: {len(h) + len(skipped)} of {len(s)} sampled items; "
             f"{len(skipped)} skipped as unusable (bad parse or not a risk factor)",
             f"- Prompt: {schema.PROMPT_VERSION} ({schema.prompt_hash()})", ""]
    if len(skipped) and "note" in skipped:
        lines += ["Skip notes:", ""] + [f"- `{r.rf_id}`: {r.note}" for r in skipped.itertuples() if r.note] + [""]
    ids = set(h.rf_id)
    for run in a.runs:
        d = Path(run) if Path(run).is_absolute() else paths.root() / run
        lines += score_one(d.name, h, load_model(d, ids))
    text = "\n".join(lines)
    dest = paths.ensure(paths.root() / "reports") / f"handlabel_eval_{a.name}.md"
    dest.with_suffix(".tmp").write_text(text)
    dest.with_suffix(".tmp").rename(dest)
    print(text, flush=True)
    print(f"\nWritten: {dest}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sample")
    p.add_argument("--n", type=int, default=600)
    p.add_argument("--name", default="handlabel")
    p.add_argument("--source", default="teacher", help="sample to draw from (samples/<source>.parquet)")
    p.add_argument("--seed", type=int, default=11)
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_sample)
    p = sub.add_parser("export")
    p.add_argument("--name", default="handlabel")
    p.add_argument("--seed", type=int, default=3)
    p.set_defaults(fn=cmd_export)
    p = sub.add_parser("score")
    p.add_argument("--labels", required=True, help="JSON exported from tools/label.html")
    p.add_argument("--name", default="handlabel")
    p.add_argument("--runs", nargs="+", default=["llm/rf-v1", "llm/rf-v1/teacher_qwen3.8-27b-fp8"])
    p.set_defaults(fn=cmd_score)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
