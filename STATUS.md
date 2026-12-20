# RiskDiff status

Last updated: 2026-12-20
Budget: ~34,980 SU left (165,022 of 200,000 used, Dec 19 09:49; the class shares the pool). Main run projected at ~12,100 SU (pilot).
No SU reserve: the user dropped it on Dec 12.

## Done

- [x] Ranked the project ideas and picked RiskDiff (SEC 10-K risk factors, labeled by an LLM)
- [x] Wrote the project plan doc (ranking, design, budget, schedule, work phase, risks)
- [x] Wrote the compute-phase code (`riskdiff`) and tested it locally:
  - the parser on 7 synthetic 10-K layouts;
  - the full pipeline end to end against a mock LLM server
- [x] Added `CLAUDE.md`
- [x] Pushed the code to github.com/hiram-pl/riskdiff (public)
- [x] Requested a WRDS account (Dec 9; gives CRSP stock returns)
- [ ] Nothing has run on Savio or on real EDGAR filings yet

## Next: tonight (Wed Dec 9, ~45 min)

1. - [x] Clone the code on Savio (done Dec 9, `~/riskdiff`):
     ```bash
     ssh YOU@hpc.brc.berkeley.edu
     git clone https://github.com/hiram-pl/riskdiff.git && cd riskdiff
     ```
2. - [x] Find your account name (done Dec 9; account and QoS recorded under Decisions):
     ```bash
     sacctmgr -p show associations user=$USER
     ```
     Check that the QoS in `config.env` (`RD_QOS_A40`, `RD_QOS_A5K`) appear in the output.
3. - [x] Create `config.local.env` (`nano config.local.env`; git-ignored, so it never reaches the public repo):
     - `export ACCOUNT="..."`: the account name from step 2 (done Dec 9)
     - `export SEC_USER_AGENT="..."`: your name and email, e.g. "Jane Doe jdoe@berkeley.edu"
4. - [x] Set up the environment (done Dec 9; CPU environment OK):
     ```bash
     bash setup/setup_env.sh
     ```
5. - [x] Submit everything (done Dec 9). This chains manifest -> download -> parse:
     ```bash
     bin/submit 00_smoke_cpu
     bin/submit 00_smoke_gpu
     bin/submit 01b_models
     M=$(bin/submit 01_manifest | awk '/Submitted/{print $4}')
     D=$(bin/submit 02_download --dependency=afterok:$M | awk '/Submitted/{print $4}')
     bin/submit 03_parse --dependency=afterok:$D
     squeue -u $USER
     ```
     Write the job IDs in the table at the bottom.

## Thu Dec 10 (done)

- [x] Check the two smoke-test logs:
  ```bash
  source config.env
  cat $RD_ROOT/logs/rd_smoke_cpu_*.out
  tail -20 $RD_ROOT/logs/rd_smoke_gpu_*.out
  ```
- [x] **CPU test:** (passed Dec 9) the SEC line should start with `200`. If it doesn't, compute nodes have no
  internet. Run `scancel -u $USER` and follow "No internet on compute nodes" in README.md.
- [x] **GPU test:** (failed, fixed, passed Dec 10 on A5000) the log should end with `GPU smoke test passed`. If it doesn't, downloads keep
  running regardless. Fix it before Sunday (paste the last 30 log lines to Claude).

## Parser review (planned Sat Dec 12; done Thu Dec 10)

- [x] Confirm the download and parse finished: `python -m riskdiff.status`
- [x] Read `$RD_ROOT/reports/parse_report.md`. Check two things:
  - most filings are `ok`;
  - the paragraph-fallback share is under ~15% in most years.
- [x] Spot-check 10 random filings. Run
  `python -m riskdiff.parse_item1a --file <path>` and compare the headings with the 10-K on EDGAR.
- [x] Freeze the parser. After this, a parser change means relabeling the affected filings.
  **Frozen Dec 10 at `item1a-v2`.**

## Pilots (planned for Sun Dec 13)

- [x] Run the pilots (Dec 10, done early). Qwen3.6 on a5000x2 passed; Qwen4 can't load on Savio
  yet (see job log); A40s were all in maintenance.
- [x] Compare the reports. `reports/pilot_a5000x2_qwen3.6-35b-a3b-fp8.md`: valid JSON 100.00%,
  77 output tokens per item, the 40 examples look right, 2.63 SU per 1,000 rows, projected
  11,690 SU (313 GPU-profile-hours) for 4.44 M risk factors.
- [x] Set `RD_MODEL=Qwen/Qwen3.6-35B-A3B-FP8`, `RD_GPU_PROFILE=a5000x2` in `config.env`.
- [x] Projected cost is ~12,100 SU with per-job startup (15 min); no cheaper option is available
  (A40 in maintenance), and `RD_GPU_MEM_UTIL=0.95` should beat the pilot rate. Accepted.

## Next: finals week (Dec 14–18, 5 min a day)

- [x] Submit the full run (extract Dec 10; embed and teacher Dec 16):
  ```bash
  bin/submit 05_extract --chain 4   # SUBMITTED Dec 10: 42864794-97
  bin/submit 07_teacher --chain 3
  bin/submit 06_embed   --chain 2
  ```
- [x] Once a day, run `python -m riskdiff.status`. Resubmit any step that stopped; finished work is skipped.
- [x] **Compute phase finished Dec 19:** extract 64/64 shards, embeddings 64/64, teacher 49,980/49,980 rows (100% valid)
- [x] Full-run label report (`bin/submit 08_report`, Dec 19): `reports/full_report_rf-v1.md`. 4,402,827 labeled,
  100.00% valid, 0 errors, 77 out tokens, `other` 0.7%, actual cost 9,863 SU. Teacher agreement: category
  85.4%, occurrence 87.1%, framing 82.1%, specificity within 1 96.9%. Biggest gap: framing `mixed` for
  occurrence `none` 14.1% (main) vs 3.4% (teacher). The 34,503 parsed non-preamble rows without labels are
  most likely ones extract.py skips on purpose (body <50 chars and heading <30): 20,948 have empty
  bodies. Not confirmed row by row (the check timed out on the login node); redo it in DuckDB on the laptop

## Next: after finals (Dec 19+)

- [x] Copy results to your laptop (done Dec 20: 2,655 files, 11.1 GB in the repo's git-ignored `data/`; verified in sync):
  ```bash
  rsync -av --exclude raw YOU@dtn.brc.berkeley.edu:/global/scratch/users/YOU/riskdiff/ ./riskdiff-data/
  ```
- [ ] Tar `raw/` on scratch to stay under the 1-million-file quota (`bin/submit 09_archive_raw`, running Dec 20)
- [ ] Start the work phase, week 1: load the data into DuckDB, hand-label 600 risk factors,
  and evaluate the labels.
  - [x] Hand-label tooling built Dec 20 (README section 6): `handlabel sample` draws 600 from the
    teacher sample (so main run and teacher are both scored), `export` writes a blind task file,
    `tools/label.html` is the offline labeling page, `score` reports agreement with 95% CIs, kappa,
    confusions and agreement by era. Tested, including the page in headless Chrome
  - [x] Drew the sample (600: 28-29 per year, 2006-2026, all inside the teacher sample) and exported
    `data/handlabel/tasks_handlabel.json` (Dec 20). Local venv: `.venv` (pandas 3.1, pyarrow 26, duckdb 2.0)
  - [ ] Label the 600 (roughly 6-10 h at 1-1.5 min each)
  - [ ] Score, then decide whether the labels are good enough for H1-H4

## Decisions

- Dec 9: running on a course (`ic_`) account; the user confirmed this use is allowed. Its GPU QoS are
  `a40_gpu3_ica` / `a5k_gpu4_ica` with an **8 h** cap (A5000: max 4 jobs). GPU steps now use
  `--time=08:00:00`, so `05_extract`, `06_embed` and `07_teacher` need several resubmissions.
  `bin/submit --chain N` (added Dec 9) queues those automatically.
- Dec 9: the user delegated to Claude: SU spending without a per-job cap (the 25,000 SU reserve was
  dropped Dec 12), the parser freeze (Sat) and the pilot winner (Sun). Claude records its reasoning here.
  The SU pool is shared with the class (6,666 jobs so far), so the balance can drop without us.

- Dec 9: Savio maintenance reservations (rolling reboots): savio3 incl. A40 nodes from Dec 10 09:00,
  savio2 and savio4 (A5000) from Dec 15/17. Expect longer queue waits; jobs resume where they stopped.

- Dec 10: **pilot winner: Qwen/Qwen3.6-35B-A3B-FP8 on a5000x2** (delegated to Claude). It met every
  criterion; Qwen4 OOMs under vLLM's Transformers backend (no native support yet) and no A40 was up.
  The pilot was KV-cache bound (~17 requests running, ~175 waiting at 0.90 memory share), so
  `RD_GPU_MEM_UTIL` now defaults to 0.95 (~37% more KV cache). Prefix caching gets 0% hits on this
  hybrid model (1,088-token blocks > the ~700-token system prompt), so there is no gain there.
  `bin/submit` now counts GPUs for the array cap: a5000x2 runs 3 tasks at once (6 GPUs), so the
  main run takes ~4.5 days of wall time. Teacher and embed are submitted after extract, to stay
  within 6 GPUs.

- Dec 10: parse moved to savio3_htc (`bin/submit 03_parse --partition=savio3_htc --cpus-per-task=32`)
  because savio3 is reserved for maintenance with no end time; costs ~2.5x more but keeps the schedule.

- Dec 10: parser review done early (delegated to Claude). v1 report passed both checks, but a sample
  showed real misses: Item 1A headings buried mid-block (mostly 2006-2010 `<pre>` filings) and
  table-of-contents-only "Item 1A" with a bare "RISK FACTORS" section; 83% of `short` were ABS trusts
  saying "Omitted.". Fixed in **item1a-v2** with fallbacks that run only when the strict pass fails:
  on 300-filing samples, v1-ok filings were 300/300 identical, 22% of not_found recovered
  (median ~30 risk factors each), ABS "Omitted." now `omitted_src`. 10-filing spot-check against
  the downloaded EDGAR documents: headings and boundaries correct. **Parser frozen at item1a-v2**
  (full re-parse confirmed every v1-ok filing unchanged). 91% of the 2,548 recovered filings are
  split by paragraph (`seg_method = paragraph`): plain-text filings have no bold headings.

- Dec 17: added a **watchdog** to every GPU job (`start_watchdog` in slurm/lib.sh, started before the venv
  on scratch is touched): if the job uses under 30 CPU-s in a 20-min window (a hung node), it
  scancels its own array task, so a bad node costs ~20 min (~12-25 SU) instead of 8 h. v1 fired
  twice on n0122 but hung itself on 2 other jobs there; v2 reads the job's cgroup v2 `cpu.stat`
  with bash builtins and runs only /usr/bin commands. Tested in real htc jobs: idle job cancelled
  after 1 min, busy job untouched. Tuned by `RD_WATCHDOG_MIN` / `RD_WATCHDOG_CPU`.

## Waiting on

| Item | Asked | Answer |
| --- | --- | --- |
| WRDS account | 2026-12-09 | granted 2026-12-10; CRSP access confirmed |

## Job log

| Date | Step | Job ID | Result / notes |
| --- | --- | --- | --- |
| 2026-12-09 | 00_smoke_cpu | 42814094 | passed: SEC, Hugging Face, PyPI all 200 from compute nodes |
| 2026-12-09 | 00_smoke_gpu | 42814095 | FAILED: venv on system python3.12 has no Python.h; Triton can't compile its helper. Fixed setup_env.sh (uses `RD_PYTHON_MODULE`), venv rebuilt Dec 10 |
| 2026-12-09 | 01b_models | 42814096 | done: all 5 models OK |
| 2026-12-09 | 01_manifest | 42814097 | done in 85 s: 159,237 10-Ks, 2,215,761 8-Ks, 47,835 companies |
| 2026-12-09 | 02_download | 42814098 | done in 8.9 h: 159,019 ok, 218 failed (0.14%), 340 GB |
| 2026-12-09 | 03_parse | 42814099 | cancelled Dec 10: stuck behind savio3 maintenance |
| 2026-12-10 | 00_smoke_gpu | 42842575 | **passed** on A5000: vLLM 0.35.0, torch 2.14 cu132, valid structured JSON |
| 2026-12-10 | 02_download | 42842576 | retry recovered 32; 186 still fail (0.12%), likely missing on EDGAR |
| 2026-12-10 | 03_parse | 42842577 | done (item1a-v1) in ~35 min on savio3_htc: 76.8% ok, 8.9% omitted_src, 7.3% short, 6.8% not_found; fallback <15% every year |
| 2026-12-10 | 03_parse | 42848397 | item1a-v2 re-parse done: all 122,116 v1-ok filings (4,450,373 rows) identical; +2,548 recovered (2006 ok 60.0%->68.9%); 78.4% ok overall, ~4.44M risk factors. v1 output in `parsed_item1a-v1/` |
| 2026-12-10 | 04_pilot | 42853321 | FAILED in 3 min (~2 SU): vLLM 0.35.0 (latest) has no Qwen4; transformers 5.25.1 lacks `qwen4_moe`. 5.27.0 has it: upgrade after the Qwen3.6 pilot, rerun with `--model-impl transformers` |
| 2026-12-10 | 04_pilot | 42853322 | cancelled after 37 min (~23 SU): vLLM tp=2 hung at NCCL init. Fix: `NCCL_P2P_DISABLE=1`, `NCCL_IB_DISABLE=1` in config.env |
| 2026-12-10 | 04_pilot | 42859830 | FAILED after 40 min (~25 SU): NCCL fixed, then hung 7 s into vLLM's Qwen GDN Triton warmup. Added node-local Triton cache + py-spy dump on stall |
| 2026-12-10 | 04_pilot | 42863163 | COMPLETED in 22 min (~14 SU): a5000x2, Qwen3.6-35B-A3B-FP8. vLLM ready in 15 min (hang fixed). 100% valid JSON, 77 out tokens, 2.63 SU/1k rows, projected 11,690 SU. **Winner** |
| 2026-12-10 | 05_extract | 42864794-97 | full run, chain of 4 arrays (16 tasks, 3 at a time on a5000x2). First task: 18,000 items/h (+27% vs pilot with 0.95 memory share), 100% valid, so ~2.1 SU per 1k rows: **~9,500 SU, ~3.5 days** |
| 2026-12-10 | 05_extract | 42864794_1 | FAILED after 40 min (~25 SU): vLLM startup hung on n0142, both workers stuck in Triton `_init_handles` (py-spy). Same node as the hung pilot 42859830; n0139 worked 2 of 2. Excluded n0142 (`RD_EXCLUDE_NODES`, also set on the queued links); cancelled tasks 2-3, which had just landed there. Their shards are redone by the next link |
| 2026-12-10 | 05_extract | 42864794_5 | FAILED after 40 min (~25 SU): same hang on n0145, so not one bad node. All hangs stop in Triton `load_binary` right after the first TP all-reduce: vLLM's custom all-reduce (CUDA IPC over PCIe) spins on some GPU pairs. `start_vllm` now passes `--disable-custom-all-reduce` for tp>1 (tasks 7+ pick it up) |
| 2026-12-10 | 05_extract | 42864794_6 | FAILED after 40 min: started on n0145 just before the fix, same hang |
| 2026-12-10 | 05_extract | 42864794_7 | on n0145 with the fix: PyNCCL all-reduce, started normally. **Hang fixed**; n0142 exclusion lifted. Throughput ~16,700-18,800 items/h, 100% valid |
| 2026-12-10 | 05_extract | 42864794_0 | TIMEOUT at 8 h as planned: shard 000 done, 004 at 61k/72k, 008 at 3k, all flushed. Fix: after the budget it kept opening shards for ~15 min; the loop now stops when <25 min remain |
| 2026-12-11 | 05_extract | 42864794_4,7,8 | TIMEOUT at 8 h as planned. The loop fix didn't reach queued jobs (Slurm snapshots the sbatch at submit), so the stop now lives in runtime code: `budget_seconds` prints -1 under 25 min and `extract.py` exits at once on it. 5 shards done by 08:24; tasks 9-11 running at 15,800-18,200 items/h, 100% valid |
| 2026-12-11 | 05_extract | 42864794_12 | COMPLETED in 7 h 46 min: first task with the runtime budget stop, which skipped its 2 unopened shards cleanly. Slurm's array throttle stuck twice after the cancellations (fixed with `scontrol update ArrayTaskThrottle=3`). 19:08: 1.15 M rows (26%), 8 shards done; the busy partition gives 2 of 3 slots, ~35k rows/h |
| 2026-12-12 | 05_extract | 42864794_13,14 / 42864795 | 13 and 14 COMPLETED. Overnight only task 15 ran: `afterany` holds each link until its slowest task ends, idling 2 of 3 slots for ~8 h. At 08:41, 1.39 M rows (31%), 11 shards done. Released link 2 now (throttle 2 while link-1 task 15 runs; its task 15 still waits on `42864794_15`). The watcher raises it to 3 when link 1 ends. TODO: avoid this tail in `--chain` (per-task dependencies) |
| 2026-12-12 | 05_extract | 42864794 done / 42864795 | Link 1 finished (task 15 COMPLETED); link 2 at throttle 3, tasks 0-1 COMPLETED, 2, 3 and 15 running. At 19:05, 1.82 M rows (41%), 15 shards done, ~41k rows/h. Account at 44,569 SU, but the class is drawing ~340 SU/h besides us, so it could reach the 25k reserve before we finish |
| 2026-12-13 | 05_extract | 42864795 | Link 2 tasks 0-5 and 15 COMPLETED; 6, 7 and 8 running, 9-14 queued. 24/64 shards done at 09:53. SU drew only ~1.4k overnight |
| 2026-12-14 | 05_extract | 42864795 / 42864796 | Link 2: 15/16 COMPLETED; task 14 stuck on the throttle glitch with nothing running from 03:14 to 11:51 (SSH down, watcher off). Reset the throttle, released link 3 early (dependency cleared, throttle 2). Both waiting on Priority: A5000s fully allocated, 819 jobs pending. 37/64 shards done. Maintenance reservation savio4_reboot_pt2 starts Dec 17 09:00 on n0137-n0246 |
| 2026-12-14 | 05_extract | 42864796_14 -> 43290756 | Gave link 3 task 14 a per-task dependency (afterany:42864795_14) so it can't run beside link 2 task 14 on the same shards. Pulled fa69762 on Savio: GPU jobs now reset a stuck array throttle themselves on exit (rebalance_throttle in lib.sh). At 14:20 both arrays still pending on Priority |
| 2026-12-15 | 05_extract | 42864795 done / 42864796 | Link 2 COMPLETED (task 14 ran 17:11-00:57). Link 3 tasks 0-4 COMPLETED, 14 running, rest pending on Priority (est. start 12:57). rebalance_throttle confirmed in logs (raised link 3 from 2 to 3). 47/64 shards done at 11:12 |
| 2026-12-15 | 05_extract | 42864796 | 18:40: 50/64 shards. Link 3 tasks 0-4, 14 COMPLETED; 5 running; 6-13, 15 pending on ReqNodeNotAvail (A5000s all allocated or drained, Dec 17 maintenance reservation ahead), est. start Dec 16 19:55 |
| 2026-12-16 | 05_extract | 42864796 / 42864797 | Links 3 and 4 COMPLETED except task 15 (shard 063), which FAILED both times ~14 min in, right after vLLM was ready: on an array's highest task `$SLURM_JOB_ID` is the master ID, so `budget_seconds` got one squeue line per queued task and `--stop-after` got ''. Fixed in 9f0b4ec (queries `<array>_<task>`). 63/64 shards done; shard 063 at 46,808 of 70,127 rows |
| 2026-12-16 | 05_extract | 43385313_15 | resubmitted shard 063 alone (`--array=15`), ~23k rows, ~2 h, ~65 SU. Pending on Priority at 16:50; A5000 maintenance reservation starts Dec 17 09:00 |
| 2026-12-16 | 06_embed / 07_teacher | 43385463-64 / 43385465-67 | submitted (user approved): embed chain of 2 (8 A5000 tasks, 4 at a time, est. <=150 SU); teacher chain of 3 on a5000x2, first link afterany the shard-063 job (6-GPU cap), est. 300-900 SU. 43385313_15 started 16:55 on n0125 |
| 2026-12-17 | 05_extract / 06_embed | 43385313_15, 43385463_0-2 | TIMEOUT at 8 h with 0 s CPU: all four ran on n0120/n0125 and hung on scratch I/O before doing any work (extract stopped before `shards:`, embed before loading the model). Same steps worked elsewhere. ~750 SU lost. Embed tasks 3-6 COMPLETED in ~1.6 h each (8 shards per task, ~12 min each): 32/64 embedding shards done |
| 2026-12-17 | 05_extract | 43409754_15 | resubmitted shard 063 with `RD_EXCLUDE_NODES=n0120.savio4,n0125.savio4` (full names needed). Same exclusion added to queued embed 43385463_7 / 43385464 and teacher 43385465-67; teacher link 1 now afterany:43409754 (6-GPU cap). Embed link 2 redoes tasks 0-2 (~90 SU) |
| 2026-12-17 | 05_extract / 06_embed / 07_teacher | 43409754_15, 43385463_7, 43385464_*, 43385465 | n0122 also hangs on scratch: watchdog v1 cancelled embed 63_7 and 64_0 at 20 min, but extract 43409754_15 (1.5 h) and embed 64_1 (1.1 h) hung with the watchdog stuck too; cancelled by hand (~75 SU). Embed 64_2-7 FAILED in seconds on n0141 (NHC drained it: /global/scratch not mounted), so the embed chain is used up. Teacher link 1 started on n0122 when extract was cancelled; cancelled after 16 s |
| 2026-12-17 | 05_extract / 06_embed | 43434897_15 / 43434898-99 | resubmitted with `RD_EXCLUDE_NODES=n0120.savio4,n0122.savio4,n0125.savio4,n0141.savio4`: shard 063 (~65 SU) and embed tasks 0,1,2,7 chain of 2 (32 shards, ~120 SU). Teacher 43385466 now afterany:43434897, 43385467 after it, same exclusions. Watchdog v2 picked up at start |
| 2026-12-18 | 05_extract | 43434897_15 | COMPLETED in 1 h 27 min on n0128: shard 063 done, **64/64 shards** |
| 2026-12-18 | 06_embed | 43434898_0,1,2,7 | COMPLETED (~1.6 h each): **64/64 embedding shards**; link 2 (43434899) cancelled itself, nothing left |
| 2026-12-19 | 07_teacher | 43385466 / 43385467 | COMPLETED (7 h 47 min + 1 h 34 min on n0128): 49,980/49,980 rows, 100% valid, ~5,500 items/h, Qwen3.8-27B-FP8. ~350 SU |
| 2026-12-19 | 08_report | 43535568 | COMPLETED in 3 min on savio3_htc (~0.5 SU): full-run report written. New step; report.py now reads shard_*/ runs and dedups retries |
| 2026-12-20 | 09_archive_raw | 43592573 | running: new step packs raw/shard_XXX into one verified tar per shard and deletes the .html.gz (~160k files); ~50 s per shard, ~1 h, ~3 SU. raw/ is ~23 GB of gzip files, not 340 GB |
| 2026-12-10 | 04_pilot | 42863221 | FAILED in 4 min (~2 SU): CUDA OOM. Under the Transformers backend Qwen4's per-layer n-gram embedding is a single unsharded 38 GiB tensor, more than any Savio GPU (A40 48 GB can't hold it plus the model). **Qwen4 dropped until vLLM supports it natively** |
| 2026-12-10 | 04_pilot | 42859831 | FAILED in 3 min: the model repo's own processor code must run (`--trust-remote-code`); user approved Dec 10. a5000x2, Qwen4-35B-A3B-FP8 via `--model-impl transformers` (transformers 5.27.0) |
