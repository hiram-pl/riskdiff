"""handlabel sample -> export -> score on synthetic data.

Run: PYTHONPATH=src python tests/test_handlabel.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))


def run(*args: str, root: Path) -> str:
    env = {**os.environ, "RD_ROOT": str(root), "PYTHONPATH": str(SRC)}
    r = subprocess.run([sys.executable, "-m", "riskdiff.handlabel", *args], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def model_rows(ids: list[str], cat: str, ok: bool = True) -> pd.DataFrame:
    n = len(ids)
    return pd.DataFrame({"rf_id": ids, "ok": [ok] * n, "category": [cat] * n,
                         "occurrence": ["none"] * n, "framing": ["hypothetical"] * n,
                         "specificity": [2] * n, "quantified": [False] * n, "raw": ["{}"] * n})


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "samples").mkdir()
        years = [str(y) for y in range(2006, 2026)]
        teacher = pd.DataFrame([{"rf_id": f"acc{y}{i}:{i}", "accession": f"acc{y}{i}", "cik": "1", "rf_idx": i,
                                 "section": "", "heading": f"Heading {y} {i}", "body": f"Body text {y} {i} " * 5,
                                 "is_preamble": False, "filing_date": f"{y}-03-01", "year": y}
                                for y in years for i in range(10)])
        teacher.to_parquet(root / "samples" / "teacher.parquet", index=False)

        out = run("sample", "--n", "60", root=root)
        s = pd.read_parquet(root / "samples" / "handlabel.parquet")
        assert len(s) == 60 and s.year.value_counts().eq(3).all(), out
        assert set(s.rf_id) <= set(teacher.rf_id)
        # n not divisible by the number of years: still exactly n, at most one apart per year
        run("sample", "--n", "65", "--name", "odd", root=root)
        odd = pd.read_parquet(root / "samples" / "odd.parquet")
        assert len(odd) == 65 and set(odd.year.value_counts()) == {3, 4}, odd.year.value_counts()
        # refuses to overwrite a sample that labels may refer to
        env = {**os.environ, "RD_ROOT": str(root), "PYTHONPATH": str(SRC)}
        r = subprocess.run([sys.executable, "-m", "riskdiff.handlabel", "sample"], env=env, capture_output=True, text=True)
        assert r.returncode != 0 and "exists" in (r.stderr + r.stdout)

        run("export", root=root)
        tasks = json.loads((root / "handlabel" / "tasks_handlabel.json").read_text())
        assert len(tasks["items"]) == 60 and "category" not in tasks["items"][0], "tasks must be blind"
        assert "macroeconomic" in tasks["categories"] and tasks["prompt_hash"]

        ids = sorted(s.rf_id)
        # hand labels: 40 macroeconomic, 19 cybersecurity_privacy, 1 skipped
        labels = [{"rf_id": i, "category": "macroeconomic" if k < 40 else "cybersecurity_privacy",
                   "occurrence": "none", "framing": "hypothetical", "specificity": 2, "quantified": False,
                   "note": ""} for k, i in enumerate(ids[:59])]
        labels.append({"rf_id": ids[59], "category": "skip", "note": "table of contents, not a risk"})
        lp = root / "labels.json"
        lp.write_text(json.dumps({"sample": "handlabel", "labels": labels}))

        # main run in shard dirs: all macroeconomic; one failed row retried ok later
        main_run = root / "llm" / "rf-v1"
        (main_run / "shard_000").mkdir(parents=True)
        (main_run / "shard_001").mkdir(parents=True)
        model_rows(ids[:30], "macroeconomic").to_parquet(main_run / "shard_000" / "part_100.parquet")
        model_rows(ids[30:31], "", ok=False).to_parquet(main_run / "shard_001" / "part_100.parquet")
        model_rows(ids[30:], "macroeconomic").to_parquet(main_run / "shard_001" / "part_200.parquet")
        # teacher: parts directly in its dir, agrees with the hand labels everywhere
        tdir = main_run / "teacher_x"
        tdir.mkdir()
        hl = pd.DataFrame(labels[:59])
        hl[["rf_id", "category"]].assign(ok=True, occurrence="none", framing="hypothetical", specificity=2,
                                         quantified=False).to_parquet(tdir / "part_1.parquet")

        out = run("score", "--labels", str(lp), "--runs", "llm/rf-v1", "llm/rf-v1/teacher_x", root=root)
        assert "1 skipped as unusable" in out, out
        assert "## rf-v1 vs hand labels (59 items)" in out, out
        assert "| category | 67.8% |" in out, out          # 40 of 59
        assert "## teacher_x vs hand labels (59 items)" in out and "| category | 100.0% |" in out, out
        assert "cybersecurity_privacy  macroeconomic    19" in out, out
        assert (root / "reports" / "handlabel_eval_handlabel.md").exists()
    print("test_handlabel: all checks passed")


if __name__ == "__main__":
    main()
