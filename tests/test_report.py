"""report.load_run on a full-run layout (shard_XXX/ subdirectories) with retry duplicates.

Run: PYTHONPATH=src python tests/test_report.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from riskdiff import report  # noqa: E402


def rows(ids: list[str], ok: bool, error: str = "") -> pd.DataFrame:
    n = len(ids)
    return pd.DataFrame({
        "rf_id": ids, "ok": [ok] * n, "error": [error] * n, "truncated": [False] * n,
        "prompt_tokens": [700] * n, "completion_tokens": [77] * n, "model": ["m"] * n,
        "prompt_version": ["v1"] * n, "prompt_hash": ["h"] * n,
        "category": ["cyber" if ok else ""] * n, "occurrence": ["hypothetical"] * n,
        "framing": ["neutral"] * n, "specificity": [3] * n, "quantified": [False] * n,
        "topic": ["t"] * n, "entities": ["[]"] * n,
        "raw": ["{}"] * n,  # a column the report must not need
    })


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        run = Path(tmp) / "rf-v1"
        s0, s1 = run / "shard_000", run / "shard_001"
        s0.mkdir(parents=True); s1.mkdir(parents=True)
        # a:1 fails then succeeds on retry; a:2 succeeds, then a later duplicate fails;
        # a:3 fails twice (keep the latest); b:1 appears once in another shard.
        rows(["a:1", "a:3"], ok=False, error="request: timeout").to_parquet(s0 / "part_100.parquet")
        rows(["a:2"], ok=True).to_parquet(s0 / "part_150.parquet")
        rows(["a:1"], ok=True).to_parquet(s0 / "part_200.parquet")
        rows(["a:2"], ok=False, error="schema: bad").to_parquet(s0 / "part_300.parquet")
        rows(["a:3"], ok=False, error="schema: late").to_parquet(s0 / "part_400.parquet")
        rows(["b:1"], ok=True).to_parquet(s1 / "part_100.parquet")
        (s1 / "stats_1_1.json").write_text(json.dumps({"wall_seconds": 10, "rows_this_session": 1}))
        # the pilot sits beside the shards and must not be read as part of the run
        (run / "pilot_x").mkdir()
        rows(["p:1"], ok=True).to_parquet(run / "pilot_x" / "part_1.parquet")

        df, stats, dups = report.load_run(run)
        got = df.set_index("rf_id")
        assert sorted(got.index) == ["a:1", "a:2", "a:3", "b:1"], list(got.index)
        assert dups == 3, dups
        assert got.loc["a:1", "ok"] and got.loc["a:2", "ok"], "ok rows must win over failures"
        assert got.loc["a:3", "error"] == "schema: late", "with no ok row, keep the latest"
        assert "raw" not in df.columns
        assert len(stats) == 1

        text, _ = report.run_section(run, total_rows=5)
        assert "4 unique risk factors (3 duplicate rows from retries dropped) | 80.0% of the 5 parsed" in text, text
    print("test_report: all checks passed")


if __name__ == "__main__":
    main()
