#!/usr/bin/env bash
# End-to-end smoke test on a laptop/CPU box: fake SEC zip -> manifest -> (fake download)
# -> parse -> sample -> extract against a mock vLLM server -> report -> status.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
export RD_ROOT="$(mktemp -d)/rd"
export RD_NUM_SHARDS=4 RD_RUN_NAME=test-run RD_GPU_PROFILE=a40 RD_MODEL=mock-model
export SEC_USER_AGENT="Test Person test@example.com"
export PYTHONPATH="$REPO/src"
cd "$REPO"

python3 - <<'EOF'
import json, os, zipfile, gzip, sys
from pathlib import Path
sys.path.insert(0, "tests")
from make_fixtures import CASES
root = Path(os.environ["RD_ROOT"]); (root / "manifest").mkdir(parents=True)
names = list(CASES)
recent = {k: [] for k in ["accessionNumber","filingDate","reportDate","acceptanceDateTime","form","items",
                          "size","isXBRL","isInlineXBRL","primaryDocument","primaryDocDescription"]}
def add(block, acc, date, form, items=""):
    for k, v in zip(recent, [acc, date, date, date+"T16:00:00.000Z", form, items, 1000, 1, 1, "doc.htm", ""]):
        block[k].append(v)
for i, n in enumerate(names):
    add(recent, f"0000000001-{10+i:02d}-000001", f"20{10+i}-03-01", "10-K")
add(recent, "0000000001-24-000099", "2024-05-01", "8-K", "1.05,9.01")
add(recent, "0000000001-24-000100", "2024-06-01", "10-K/A")
old = {k: [] for k in recent}
add(old, "0000000001-05-000001", "2005-03-01", "10-K")   # before start date: excluded
add(old, "0000000001-07-000001", "2007-03-01", "10-K405")
main = {"cik": "0000000001", "name": "Test Co", "sic": "3571", "sicDescription": "Computers",
        "tickers": ["TST"], "exchanges": ["Nasdaq"], "stateOfIncorporation": "DE", "fiscalYearEnd": "1231",
        "category": "Large accelerated filer", "entityType": "operating",
        "filings": {"recent": recent, "files": [{"name": "CIK0000000001-submissions-001.json"}]}}
with zipfile.ZipFile(root / "manifest" / "submissions.zip", "w") as z:
    z.writestr("CIK0000000001.json", json.dumps(main))
    z.writestr("CIK0000000001-submissions-001.json", json.dumps(old))
    z.writestr("CIK0000000002.json", json.dumps({"cik": "2", "filings": {"recent": {"form": ["4"]}}}))
EOF

echo "== manifest"; python3 -m riskdiff.manifest
python3 - <<'EOF'
# fake the download step: write fixture HTML where the downloader would
import os, gzip, sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, "tests")
from make_fixtures import CASES
from riskdiff import paths
man = pd.read_parquet(paths.manifest_dir() / "filings_10k.parquet")
docs = list(CASES.values())
for i, r in enumerate(man.itertuples()):
    d = paths.ensure(paths.raw_dir(r.shard))
    with gzip.open(d / f"{r.accession}.html.gz", "wb") as f:
        f.write(docs[i % len(docs)][0].encode())
for s in range(paths.num_shards()):
    paths.ensure(paths.raw_dir(s)); (paths.raw_dir(s) / "_DONE").write_text("ok\n")
print(f"faked {len(man)} downloads")
EOF
echo "== parse"; python3 -m riskdiff.parse_item1a --workers 2
echo "== sample"; python3 -m riskdiff.sample --name pilot --n 50
echo "== mock server + extract"
python3 tests/mock_vllm.py 8765 & MOCK=$!
trap 'kill $MOCK 2>/dev/null || true' EXIT
for i in $(seq 1 30); do curl -sf http://127.0.0.1:8765/health >/dev/null && break; sleep 0.5; done
python3 -m riskdiff.extract --input "$RD_ROOT/samples/pilot.parquet" --out "$RD_ROOT/llm/test-run/pilot_a40" \
  --base-url http://127.0.0.1:8765/v1 --concurrency 8 --flush-every 7
echo "== rerun (should find nothing to do)"
python3 -m riskdiff.extract --input "$RD_ROOT/samples/pilot.parquet" --out "$RD_ROOT/llm/test-run/pilot_a40" \
  --base-url http://127.0.0.1:8765/v1 --concurrency 8 > "$RD_ROOT/rerun.log"; head -1 "$RD_ROOT/rerun.log"
for s in 0 1 2 3; do
  f="$RD_ROOT/parsed/risk_factors_00$s.parquet"; [ -f "$f" ] || continue
  python3 -m riskdiff.extract --input "$f" --out "$RD_ROOT/llm/test-run/shard_00$s" \
    --base-url http://127.0.0.1:8765/v1 --concurrency 8 >/dev/null
done
echo "== report"; python3 -m riskdiff.report --runs llm/test-run/pilot_a40 --out "$RD_ROOT/report.md" | head -60
echo "== status"; python3 -m riskdiff.status
echo "E2E OK"
