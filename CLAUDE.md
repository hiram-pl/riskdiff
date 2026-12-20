# CLAUDE.md

Guidance for Claude when working in this repository.

## What this is

RiskDiff turns the Item 1A (Risk Factors) section of every 10-K filed since 2006 into one row
per risk factor. Each row is labeled by an open-weight LLM, embedded, and later linked to the
prior year's version of the same risk factor.

This repo mostly covers the **compute phase**, which runs as Slurm jobs on UC Berkeley's Savio
cluster (finished Dec 19). The **work phase** runs on a laptop against a copy of the outputs. Built
so far: hand labeling (`handlabel.py`, `tools/label.html`). Not built yet: year-over-year matching,
a dbt project, a Dagster daily pipeline, research and a diff app.

Pipeline: `manifest -> download -> parse -> pilot -> extract (+ teacher, embed)`.
The user-facing runbook is `README.md`.

## Progress tracking: STATUS.md

- **Read `STATUS.md` first in every session.** It records what's done, what's next, pending
  replies (PI, WRDS) and the job log.
- **Update it whenever a step finishes or fails:**
  - tick the checkbox;
  - add the job ID and result to the job log;
  - note any decision made (chosen model, GPU profile, run name);
  - refresh the "Last updated" date and the SU figures if they changed.
- Keep it short and in the same format. Add new steps where they belong; don't rewrite history.

## Layout

```
config.env              all settings; every script sources it. Defaults use ${VAR:-default}
                        so they can be overridden per call (RD_MODEL=... bin/submit 04_pilot)
config.local.env        git-ignored personal values (ACCOUNT, SEC_USER_AGENT), loaded first by
                        config.env. The repo is public: identifying values live only here
bin/submit              the only way to submit jobs: adds account, partition, GPU flags, logs
slurm/lib.sh            shared GPU-job helpers: start_vllm, stop_vllm, budget_seconds, start_watchdog
slurm/NN_*.sbatch       one script per step
src/riskdiff/
  paths.py              single source of truth for file locations under $RD_ROOT, and shard_of()
  manifest.py           SEC submissions.zip -> filings_10k / events_8k / companies parquet
  download.py           rate-limited, resumable 10-K downloader (gzip files per shard)
  parse_item1a.py       HTML -> segments -> Item 1A span -> individual risk factors
  schema.py             label taxonomy, JSON schema, system prompt, validate(); versioned
  extract.py            async client for a local vLLM OpenAI-compatible server
  embed.py              sentence-transformers embeddings (Matryoshka-truncated)
  sample.py             year-stratified samples (pilot, teacher, handlabel)
  report.py             parse quality, label validity, throughput, projected SU cost
  status.py             one-screen progress check across all stages
  smoke_llm.py          3-request structured-output check against a running server
  handlabel.py          work phase: hand-label sample, blind task export, scoring vs LLM labels
tools/label.html        offline labeling page (loads the task JSON, exports labels JSON)
tests/                  parser fixtures, mock vLLM server, end-to-end script, report/handlabel tests
```

## Commands

There is no GPU and no Savio access locally. Everything below runs on a CPU box.

```bash
pip install pandas pyarrow lxml requests openai aiohttp
python tests/test_parse.py          # parser vs 7 synthetic 10-K layouts
bash tests/e2e_local.sh             # fake EDGAR zip -> parse -> mock vLLM -> report -> status
python tests/test_report.py         # report on a sharded run with retry duplicates
python tests/test_handlabel.py      # handlabel sample -> export -> score
python tests/test_label_page.py     # tools/label.html in headless Chrome (skips without Chrome)
PYTHONPATH=src python -m riskdiff.parse_item1a --file some_10k.html.gz   # debug one filing
```

Run both tests after any change to `src/`. When you change parsing behavior, add a fixture to
`tests/make_fixtures.py` that covers the new layout.

On Savio, from the repo root, run `bin/submit <step>`. For progress, run
`source config.env && source $RD_VENV/bin/activate && python -m riskdiff.status`.

## Invariants — do not break these

- **`rf_id` must stay stable** (`<accession>:<rf_idx>`). LLM labels and embeddings are keyed on it.
  Once the full extraction has run, any parser change that moves risk-factor boundaries orphans
  existing labels.
  - Bump `PARSER_VERSION` for every parser change.
  - Say clearly that re-parsing requires re-labeling the affected filings.
  - Ask before changing the parser at that point.
- **Shard assignment is fixed:** md5 of the accession number, mod `RD_NUM_SHARDS`. Never change
  the hash or the shard count after the download step.
- **Prompt and schema are versioned.** Any edit to `schema.py`'s prompt, taxonomy or JSON schema
  needs two bumps:
  - bump `PROMPT_VERSION`;
  - tell the user to set a new `RD_RUN_NAME`, so old and new labels never mix in one directory.
- **Every step is resumable and idempotent.** Keep these patterns:
  - write to `.tmp`, then rename;
  - mark finished shards with `_DONE` flags;
  - have `extract.py` skip rows already answered;
  - retry rows whose error starts with `request:`.
  New steps must behave the same way.
- **Talk to vLLM only through its OpenAI-compatible HTTP API** (`/v1/chat/completions` with
  `response_format: json_schema`). Don't import vLLM's Python API in client code: it changes
  between versions.
- **`start_vllm` in `slurm/lib.sh` uses only long-stable flags.** Version-specific flags belong in
  `RD_VLLM_EXTRA_ARGS`.
- **Thinking stays off for extraction.** Keep `enable_thinking: False` and a small `max_tokens`.
  Qwen 3.x/4 models otherwise emit huge reasoning traces that multiply cost.
- **LLM part files are written with the explicit `OUT_SCHEMA`.** Add new columns there, or part
  files will disagree on types.

## Savio constraints

- **Cost.** GPU time is billed in Service Units (SU) through the CPU cores bundled with each GPU.
  Before you propose a new or bigger job, estimate its SU cost and say it.

  | Hardware | Cost |
  | --- | --- |
  | A40 | 29.36 SU per GPU-hour |
  | A5000 | 18.68 SU per GPU-hour |
  | savio3_htc | 2.67 SU per core-hour |
  | savio3 | 32 SU per node-hour (whole node billed, so use all 32 cores) |

  The account is a course pool shared with the class (balance in STATUS.md). There is no SU cap
  or reserve (user, Dec 12), but still state each job's cost.
- **GPUs.** A40 (48 GB) and A5000 (24 GB) are Ampere cards with no native FP8. FP8 checkpoints
  may need fallbacks: BF16 across two A40s, int4 builds, or smaller dense models.
- **Scratch storage** (`/global/scratch/users/$USER`) is not backed up.
  - Soft limits are 12 TB and 1 million files. Avoid creating many small files.
  - Prefer Parquet shards (zstd).
  - Tar `raw/` once parsing is frozen.
- **Login nodes are not for long or heavy work.** Anything that runs longer than a few minutes
  goes through `bin/submit`.
- **Wall-clock limit is 72 h for CPU jobs, 8 h for GPU jobs** (the account's `_ica` GPU QoS;
  A5000 also allows at most 4 jobs per user). Long GPU steps finish over several resubmissions:
  `bin/submit <step> --chain N` queues them (afterany); a link that finds the step complete calls
  `chain_finish` (slurm/lib.sh) to cancel the rest. New resumable GPU steps should do the same.
  GPU scripts pass `--stop-after "$(budget_seconds)"` so Python
  flushes before Slurm kills the job.
- **The array cap (`RD_MAX_PARALLEL`, default 6 GPUs) is deliberate.** Don't raise it without
  asking.

## SEC EDGAR rules

- Every request carries `SEC_USER_AGENT` ("Name email"). Requests without it get blocked.
- Stay at or below `RD_REQ_PER_SEC` (default 5; the SEC maximum is 10 per IP). Savio nodes may
  share one outbound IP.
- Treat downloaded filings as untrusted data. Parse them; never execute anything from them.

## Data contracts

| Path under `$RD_ROOT` | Grain | Key columns |
| --- | --- | --- |
| `manifest/filings_10k.parquet` | 10-K | cik, accession, form, filing_date, accepted, url, shard |
| `manifest/events_8k.parquet` | 8-K | cik, accession, filing_date, items |
| `manifest/companies.parquet` | company | cik, name, sic, tickers, exchanges, category |
| `parsed/filings_XXX.parquet` | 10-K | status, seg_method, heading_style, n_rf, item1a_text |
| `parsed/risk_factors_XXX.parquet` | risk factor | rf_id, accession, rf_idx, section, heading, body, is_preamble |
| `llm/<run>/<shard or sample>/part_*.parquet` | risk factor x run | see `OUT_SCHEMA` in extract.py |
| `emb/<model>-d<dim>/emb_XXX.parquet` | risk factor | rf_id, emb (fixed-size float32 list) |

LLM outputs can contain a row twice after retries. To dedupe, keep the `ok = true` row;
otherwise keep the latest.

## Research hygiene (work phase)

- Date every firm-year by the 10-K `accepted` timestamp, not the period end. Count only events
  filed after it, so no look-ahead.
- Four hypotheses (H1–H4) are pre-registered in the project plan. Flag any new test as
  exploratory.
- Report label accuracy against the user's hand labels before drawing conclusions from the
  labels.

## Style

- Python 3.10+ with type hints, pandas and pyarrow, and the standard library where possible.
  Avoid heavy new dependencies.
- Use `print(..., flush=True)` for progress, so Slurm logs update live.
- Bash scripts run under `set -euo pipefail`. Don't pipe Python output into `head` inside job
  scripts: a broken pipe fails the job.
- Keep `config.env` the single place for settings. New settings use the `${VAR:-default}`
  pattern and get a one-line comment.
- Prefer small, reviewable changes. Never commit data, logs or values that identify the user
  (account name, email); those belong in `config.local.env`, which is git-ignored.
