"""Label risk factors with an LLM served by a local vLLM OpenAI-compatible server.

The Slurm script starts `vllm serve` on the GPU node, then runs this client against it.
Using the OpenAI-compatible HTTP API (not vLLM's Python API) keeps this code working
across vLLM versions.

- Resumable: rows already written to <out>/part_*.parquet are skipped on rerun.
- Writes a part file every --flush-every results, and on SIGTERM (Slurm time limit).
- Keeps the raw model output, so you can re-parse later without re-running the GPU.
- Writes <out>/_DONE when every input row has a result, and stats_<jobid>.json each session.

Usage:
  python -m riskdiff.extract --input parsed/risk_factors_007.parquet --out llm/rf-v1/shard_007
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import time
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import schema


def load_rows(inp: Path, limit: int | None) -> pd.DataFrame:
    df = pd.read_parquet(inp)
    if "is_preamble" in df.columns:
        df = df[~df.is_preamble]
    df = df[(df.body.str.len() >= 50) | (df.heading.str.len() >= 30)]
    if limit:
        df = df.head(limit)
    return df.reset_index(drop=True)


OUT_SCHEMA = pa.schema([
    ("rf_id", pa.string()), ("accession", pa.string()), ("truncated", pa.bool_()),
    ("run_name", pa.string()), ("model", pa.string()), ("prompt_version", pa.string()),
    ("prompt_hash", pa.string()), ("raw", pa.string()), ("finish_reason", pa.string()),
    ("prompt_tokens", pa.int64()), ("completion_tokens", pa.int64()), ("cat_alts", pa.string()),
    ("occ_alts", pa.string()), ("mean_logprob", pa.float64()), ("error", pa.string()), ("ok", pa.bool_()),
    ("topic", pa.string()), ("category", pa.string()), ("occurrence", pa.string()), ("framing", pa.string()),
    ("specificity", pa.int64()), ("quantified", pa.bool_()), ("entities", pa.string()),
    ("latency_s", pa.float64()),
])


def done_ids(out: Path) -> set[str]:
    """Rows with a model answer (valid or not). Request failures are retried on rerun.
    Duplicates across part files are possible after retries: keep ok=True, else the latest."""
    ids: set[str] = set()
    for p in out.glob("part_*.parquet"):
        try:
            t = pq.read_table(p, columns=["rf_id", "error"]).to_pandas()
            ids.update(t.loc[~t.error.fillna("").str.startswith("request:"), "rf_id"])
        except Exception:
            print(f"warning: unreadable part {p}, ignoring (its rows will be redone)", flush=True)
    return ids


def first_token_alts(raw: str, field: str, lp) -> str:
    """Top alternatives for the first token of a JSON string field's value, as JSON."""
    try:
        key = raw.find(f'"{field}"')
        if key < 0 or lp is None:
            return ""
        pos = raw.find('"', raw.find(":", key) + 1) + 1  # first char of the value
        acc = 0
        for tok in lp.content:
            acc += len(tok.token)
            if acc > pos:
                return json.dumps({t.token: round(t.logprob, 3) for t in (tok.top_logprobs or [])})
    except Exception:
        pass
    return ""


class Runner:
    def __init__(self, a):
        from openai import AsyncOpenAI

        self.a = a
        self.client = AsyncOpenAI(base_url=a.base_url, api_key="EMPTY", timeout=600, max_retries=4)
        self.buf: list[dict] = []
        self.n_done = self.n_ok = self.tok_in = self.tok_out = 0
        self.stop = False
        self.out = Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.meta = {"run_name": a.run_name, "model": a.model_label, "prompt_version": schema.PROMPT_VERSION,
                     "prompt_hash": schema.prompt_hash()}

    def flush(self) -> None:
        if not self.buf:
            return
        rows, self.buf = self.buf, []
        tbl = pa.Table.from_pylist(rows, schema=OUT_SCHEMA)
        p = self.out / f"part_{time.time_ns()}.parquet"
        pq.write_table(tbl, p.with_suffix(".tmp"), compression="zstd")
        p.with_suffix(".tmp").rename(p)

    async def one(self, r, sem: asyncio.Semaphore) -> None:
        async with sem:
            if self.a.stop_after and time.time() - self.t_start > self.a.stop_after and not self.stop:
                print("Time budget reached: finishing in-flight requests and flushing.", flush=True)
                self.stop = True
            if self.stop:
                return
            user, truncated = schema.user_prompt(r.heading, r.body, r.section, self.a.max_chars)
            rec = {"rf_id": r.rf_id, "accession": r.accession, "truncated": truncated, **self.meta}
            t0 = time.time()
            try:
                resp = await self.client.chat.completions.create(
                    model=self.a.served_name,
                    messages=[{"role": "system", "content": schema.SYSTEM_PROMPT},
                              {"role": "user", "content": user}],
                    temperature=0.0,
                    max_tokens=self.a.max_tokens,
                    logprobs=True,
                    top_logprobs=3,
                    response_format={"type": "json_schema",
                                     "json_schema": {"name": "risk_factor_label", "schema": schema.SCHEMA}},
                    extra_body={"chat_template_kwargs": {"enable_thinking": False}},
                )
                ch = resp.choices[0]
                raw = ch.message.content or ""
                rec.update(raw=raw, finish_reason=ch.finish_reason,
                           prompt_tokens=resp.usage.prompt_tokens if resp.usage else None,
                           completion_tokens=resp.usage.completion_tokens if resp.usage else None,
                           cat_alts=first_token_alts(raw, "category", ch.logprobs),
                           occ_alts=first_token_alts(raw, "occurrence", ch.logprobs))
                lps = [t.logprob for t in (ch.logprobs.content if ch.logprobs else [])]
                rec["mean_logprob"] = round(sum(lps) / len(lps), 4) if lps else None
                try:
                    d = json.loads(raw)
                    err = schema.validate(d)
                except json.JSONDecodeError:
                    d, err = {}, "json_decode"
                rec["error"] = err or ""
                rec["ok"] = err is None
                if err is None:
                    rec.update(topic=d["topic"], category=d["category"], occurrence=d["occurrence"],
                               framing=d["framing"], specificity=d["specificity"],
                               quantified=d["quantified"], entities=json.dumps(d["entities"]))
                self.tok_in += rec["prompt_tokens"] or 0
                self.tok_out += rec["completion_tokens"] or 0
            except Exception as ex:
                rec.update(raw="", ok=False, error=f"request:{type(ex).__name__}:{str(ex)[:200]}")
            rec["latency_s"] = round(time.time() - t0, 3)
            for k in ("topic", "category", "occurrence", "framing", "entities", "finish_reason",
                      "cat_alts", "occ_alts"):
                rec.setdefault(k, None)
            for k in ("specificity", "quantified", "prompt_tokens", "completion_tokens", "mean_logprob"):
                rec.setdefault(k, None)
            self.buf.append(rec)
            self.n_done += 1
            self.n_ok += rec["ok"]
            if len(self.buf) >= self.a.flush_every:
                self.flush()
            if self.n_done % 1000 == 0:
                el = time.time() - self.t_start
                print(f"[{time.strftime('%H:%M:%S')}] {self.n_done:,}/{self.n_todo:,} done, "
                      f"{self.n_ok/self.n_done:.1%} valid, {self.n_done/el*3600:,.0f} items/h, "
                      f"{(self.tok_in+self.tok_out)/el:,.0f} tok/s", flush=True)

    async def run(self, df: pd.DataFrame) -> None:
        skip = done_ids(self.out)
        todo = df[~df.rf_id.isin(skip)]
        self.n_todo = len(todo)
        print(f"{len(df):,} rows, {len(skip):,} already done, {self.n_todo:,} to do", flush=True)
        self.t_start = time.time()
        loop = asyncio.get_running_loop()
        for s in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(s, self._on_signal)
        sem = asyncio.Semaphore(self.a.concurrency)
        # schedule in chunks so a huge shard doesn't create millions of pending tasks
        rows = list(todo.itertuples())
        for i in range(0, len(rows), 20000):
            if self.stop:
                break
            await asyncio.gather(*(self.one(r, sem) for r in rows[i:i + 20000]))
        self.flush()
        el = time.time() - self.t_start
        stats = {"rows_total": len(df), "rows_this_session": self.n_done, "valid": self.n_ok,
                 "wall_seconds": round(el, 1), "prompt_tokens": self.tok_in, "completion_tokens": self.tok_out,
                 "gpu_profile": os.environ.get("RD_GPU_PROFILE", ""), "slurm_job": os.environ.get("SLURM_JOB_ID", ""),
                 "concurrency": self.a.concurrency, **self.meta}
        (self.out / f"stats_{os.environ.get('SLURM_JOB_ID', 'local')}_{int(time.time())}.json").write_text(
            json.dumps(stats, indent=2))
        if len(done_ids(self.out)) >= len(df):
            (self.out / "_DONE").write_text(json.dumps(stats))
        print(json.dumps(stats, indent=2), flush=True)

    def _on_signal(self) -> None:
        print("Signal received: finishing in-flight requests and flushing.", flush=True)
        self.stop = True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--base-url", default=os.environ.get("RD_BASE_URL", "http://127.0.0.1:8000/v1"))
    ap.add_argument("--served-name", default="riskdiff")
    ap.add_argument("--model-label", default=os.environ.get("RD_MODEL", ""))
    ap.add_argument("--run-name", default=os.environ.get("RD_RUN_NAME", "rf-v1"))
    ap.add_argument("--concurrency", type=int, default=int(os.environ.get("RD_CONCURRENCY", 192)))
    ap.add_argument("--max-chars", type=int, default=int(os.environ.get("RD_MAX_BODY_CHARS", 6000)))
    ap.add_argument("--max-tokens", type=int, default=200)
    ap.add_argument("--flush-every", type=int, default=2000)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--stop-after", type=float, default=None,
                    help="seconds; stop taking new work after this (set by the Slurm script from time "
                         "left). Negative: no time left, exit without starting")
    a = ap.parse_args()
    if a.stop_after is not None and a.stop_after < 0:
        print(f"no time left in this job: skipping {a.input} (the next run picks it up)", flush=True)
        return
    df = load_rows(a.input, a.limit)
    asyncio.run(Runner(a).run(df))


if __name__ == "__main__":
    main()
