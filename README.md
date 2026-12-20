# RiskDiff — compute phase on Savio

Turns every 10-K risk-factor section since 2006 into a labeled, embedded, risk-factor-level
dataset. This repo is only the **compute phase**: it runs unattended on Savio while you take finals.
The work phase (pipeline, dbt, evals, research, app) happens on your laptop afterward.

```
EDGAR submissions.zip ─► manifest ─► download 10-Ks ─► parse Item 1A ─► LLM labels (vLLM, GPU)
                                                              │             ├► teacher labels (sample)
                                                              └─────────────└► embeddings (GPU)
```

Every step is **resumable**: rerun the same command and it skips finished work.

## 0. One-time setup (≈30 min, on a login node)

```bash
ssh YOU@hpc.brc.berkeley.edu
git clone https://github.com/hiram-pl/riskdiff.git && cd riskdiff

sacctmgr -p show associations user=$USER    # find your account (e.g. fc_mylab) and QoS names
nano config.local.env                       # git-ignored: export ACCOUNT=... and SEC_USER_AGENT="Name email"
bash setup/setup_env.sh                     # venv on scratch + CPU packages
```

Check that the GPU QoS names in `config.env` (`RD_QOS_A40`, `RD_QOS_A5K`; default `a40_gpu3_ica`,
`a5k_gpu4_ica`) appear in the `sacctmgr` output for your account. Faculty (`fc_`) accounts use
`a40_gpu3_normal` / `a5k_gpu4_normal` instead. The `_ica` QoS caps GPU jobs at 8 h, so GPU steps
are set to `--time=08:00:00` and simply get resubmitted until done.

## 1. Smoke tests (≈1 h wall, ≈35 SU)

```bash
bin/submit 00_smoke_cpu      # can compute nodes reach sec.gov / huggingface / pypi?
bin/submit 00_smoke_gpu      # installs vLLM on a GPU node, serves a tiny model, checks JSON output
squeue -u $USER              # watch; logs are in $RD_ROOT/logs/
```

Both must pass before anything else. If `00_smoke_cpu` shows the SEC is unreachable from compute
nodes, see *No internet on compute nodes* below.

## 2. Data (unattended, ≈1–2 days, ≈150–450 SU)

```bash
bin/submit 01_manifest                                   # submissions.zip -> manifest (1-3 h)
bin/submit 01b_models                                    # model weights -> $HF_HOME
bin/submit 02_download --dependency=afterok:<MANIFEST_JOBID>
bin/submit 03_parse    --dependency=afterok:<DOWNLOAD_JOBID>
```

The downloader writes `_DONE` per shard; `03_parse` parses finished shards only, so you can also
run it early and again later. **Then spend 20 minutes on the parse report**
(`$RD_ROOT/reports/parse_report.md`):

- `status` should be mostly `ok`, with `omitted_src` for small companies that skip Item 1A.
- `paragraph_fallback` share should be small (say under 15%) in most years.
- Open 10 random filings on EDGAR next to `python -m riskdiff.parse_item1a --file <path.html.gz>`
  and confirm the headings match. **Freeze the parser before the LLM run**: re-parsing changes
  `rf_id`s, which orphans labels.

## 3. Pilot: pick the model and GPU (≈1–2 h each, ≈100–200 SU total)

```bash
bin/submit 04_pilot                                         # default: A5000x2 + Qwen3.6-35B-A3B-FP8
RD_GPU_PROFILE=a5000x2 bin/submit 04_pilot                  # same model on 2x A5000
RD_MODEL=Qwen/Qwen3.6-35B-A3B-FP8 bin/submit 04_pilot       # fallback model
source config.env && source $RD_VENV/bin/activate
python -m riskdiff.report --runs llm/rf-v1/pilot_a40_qwen4-35b-a3b-fp8 llm/rf-v1/pilot_a5000x2_qwen4-35b-a3b-fp8
```

Each report gives valid-JSON rate, tokens per item, items per hour, **SU per 1,000 risk factors,
and the projected SU for the full corpus**, plus 40 random examples to read. Pick the cheapest
combo whose examples look right, then set `RD_MODEL` and `RD_GPU_PROFILE` in `config.env`.

Red flags: output tokens per item above ~120 (thinking is leaking), valid rate below 99%,
or most rows in `other`.

## 4. Full run (unattended through finals)

```bash
bin/submit 05_extract --chain 4   # 16 array tasks, at most 6 GPUs at a time
bin/submit 07_teacher --chain 3   # bigger model on a 50,000-row stratified sample
bin/submit 06_embed   --chain 2   # 8 tasks on A5000s
```

GPU jobs are capped at 8 h on `_ica` QoS. `--chain N` queues N copies of the step, each starting
when the previous ends, so the step finishes without manual resubmits. A copy with nothing left to
do exits in about a minute and cancels the rest of its chain, so extra links cost almost nothing.

Check progress any time (login node, costs nothing):

```bash
source config.env && source $RD_VENV/bin/activate && python -m riskdiff.status
```

If a chain runs out before the step is done, or a node dies, just resubmit the same step (with
`--chain` again if a lot is left).

Once extract (and teacher) are done, write the full-run label report (~5 SU on savio3_htc):

```bash
bin/submit 08_report   # -> $RD_ROOT/reports/full_report_<run>.md
```

It shows coverage, valid rate, errors, category mix, tokens per item and teacher agreement.
Read it before trusting the labels.

## 5. Copy results off scratch (before you leave for break)

Scratch is not backed up, and Savio now enforces soft quotas there. Copy the outputs (not `raw/`)
through the data transfer node:

```bash
# on your laptop (~11 GB), from the repo root (data/ is git-ignored)
rsync -av --exclude raw --exclude parsed_item1a-v1 --exclude logs YOU@dtn.brc.berkeley.edu:/global/scratch/users/YOU/riskdiff/ ./data/
```

Once parsing is frozen, pack `raw/` to free ~160,000 files from the file-count quota:

```bash
bin/submit 09_archive_raw   # raw/shard_XXX.tar per shard, verified with tar --compare before deleting
```

`_DONE` flags stay, so `02_download` never refetches. `03_parse` refuses to run on archived shards;
to re-parse, unpack first: `cd $RD_ROOT/raw && for t in shard_*.tar; do tar -xf "$t" && rm "${t%.tar}/_ARCHIVED"; done`.

## 6. Hand labels (work phase, week 1, on the laptop)

With `RD_ROOT` pointing at the local copy:

```bash
python -m riskdiff.handlabel sample --n 600   # from the teacher sample, stratified by year
python -m riskdiff.handlabel export           # -> $RD_ROOT/handlabel/tasks_handlabel.json
open tools/label.html                         # load the task file; label; Export labels
python -m riskdiff.handlabel score --labels ~/Downloads/handlabels_handlabel_600.json
```

The page shows no model labels (blind), keeps progress in the browser and needs no network.
`score` writes `reports/handlabel_eval_handlabel.md`: agreement per field with 95% intervals,
category kappa, the most common confusions and agreement by era, for the main run and the teacher.

## Outputs

| Path under `$RD_ROOT` | One row per | Key columns |
| --- | --- | --- |
| `manifest/filings_10k.parquet` | 10-K | cik, accession, form, filing_date, report_date, accepted, url, shard |
| `manifest/events_8k.parquet` | 8-K | cik, accession, filing_date, items (e.g. `1.05,9.01`) |
| `manifest/companies.parquet` | company | name, sic, tickers, exchanges, state, filer category |
| `parsed/filings_XXX.parquet` | 10-K | status, seg_method, heading_style, n_rf, item1a_text |
| `parsed/risk_factors_XXX.parquet` | risk factor | rf_id, accession, rf_idx, section, heading, body |
| `llm/<run>/shard_XXX/part_*.parquet` | risk factor × run | category, occurrence, framing, specificity, quantified, entities, topic, raw, logprob alternatives |
| `emb/<model>-d512/emb_XXX.parquet` | risk factor | rf_id, emb (512 floats) |
| `samples/*.parquet` | sampled risk factor | pilot / teacher / handlabel samples |

LLM part files can contain a retried row twice: keep the `ok = true` row, else the latest.

## Troubleshooting

- **FP8 MoE model fails to load on A40/A5000** (Ampere has no native FP8): try the BF16 weights
  on two A40s (`RD_GPU_PROFILE=a40x2 RD_MODEL=Qwen/Qwen4-35B-A3B`), a community AWQ/GPTQ
  int4 build on one A5000, or a dense ~8B model. Re-pilot whichever you pick.
- **`unrecognized arguments` / JSON error about `--limit-mm-per-prompt`**: set
  `RD_VLLM_EXTRA_ARGS='--limit-mm-per-prompt image=0,video=0'` (older vLLM) or `RD_VLLM_EXTRA_ARGS=''`.
- **torch can't see the GPU**: the vLLM/torch build is too new for the node's driver. Install an
  older vLLM (`uv pip install 'vllm<X' --torch-backend=auto`) or use Apptainer with a
  `vllm/vllm-openai` image built for CUDA 12.
- **403s from the SEC**: check `SEC_USER_AGENT`; lower `RD_REQ_PER_SEC` to 2. Other Savio users
  may be hitting EDGAR from the same outbound IP.
- **Long GPU queue**: try the other GPU profile, or add `--qos=savio_lowprio` (may be preempted;
  jobs resume).
- **No internet on compute nodes**: run the manifest and download from a login node inside
  `tmux` at a low rate, and email brc-hpc-help@berkeley.edu to ask about the preferred way to
  run long downloads (the DTN cannot run executables from scratch).

## Tests (no GPU needed)

```bash
pip install pandas pyarrow lxml requests openai aiohttp
python tests/test_parse.py     # parser on 7 synthetic 10-K layouts
bash tests/e2e_local.sh        # fake EDGAR zip -> parse -> mock vLLM -> report -> status
python tests/test_report.py    # report on a sharded run with retry duplicates
python tests/test_handlabel.py # handlabel sample -> export -> score
python tests/test_label_page.py  # labeling page in headless Chrome (skips without Chrome)
```
