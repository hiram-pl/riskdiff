"""Polite, resumable downloader for 10-K primary documents.

- Global rate limit (default 5 req/s) shared across threads.
- Safe to kill and rerun: files already on disk are skipped, writes are atomic.
- Stores each document gzip-compressed: $RD_ROOT/raw/shard_XXX/<accession>.html.gz
- Writes $RD_ROOT/raw/shard_XXX/_DONE when every filing in the shard was attempted,
  so the parser can start on finished shards while the rest download.
- Failures go to $RD_ROOT/raw/failures.csv; rerunning retries them.

Usage:
  python -m riskdiff.download                 # all shards, in order
  python -m riskdiff.download --shards 0-7    # a subset
"""
from __future__ import annotations

import argparse
import csv
import gzip
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter

from . import paths

MAX_BYTES = 150 * 1024 * 1024


class RateLimiter:
    def __init__(self, per_sec: float):
        self.interval = 1.0 / per_sec
        self.lock = threading.Lock()
        self.next_t = time.monotonic()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            if self.next_t > now:
                time.sleep(self.next_t - now)
            self.next_t = max(self.next_t, time.monotonic()) + self.interval


class Downloader:
    def __init__(self, per_sec: float, threads: int):
        ua = os.environ.get("SEC_USER_AGENT", "")
        if "@" not in ua or "CHANGEME" in ua or "your_email" in ua:
            sys.exit("Set SEC_USER_AGENT in config.local.env to 'Your Name you@berkeley.edu' first.")
        self.limiter = RateLimiter(per_sec)
        self.threads = threads
        self.local = threading.local()
        self.headers = {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}
        self.blocked_until = 0.0
        self.block_lock = threading.Lock()
        self.consecutive_403 = 0
        self.fail_path = paths.root() / "raw" / "failures.csv"
        self.fail_lock = threading.Lock()
        self.stats = {"ok": 0, "skip": 0, "fail": 0, "bytes": 0}

    def session(self) -> requests.Session:
        s = getattr(self.local, "s", None)
        if s is None:
            s = requests.Session()
            s.mount("https://", HTTPAdapter(pool_connections=2, pool_maxsize=2))
            s.headers.update(self.headers)
            self.local.s = s
        return s

    def _pause_if_blocked(self) -> None:
        while True:
            with self.block_lock:
                wait = self.blocked_until - time.time()
            if wait <= 0:
                return
            time.sleep(min(wait, 30))

    def fetch(self, url: str, dest: Path) -> bool:
        if dest.exists():
            self.stats["skip"] += 1
            return True
        for attempt in range(6):
            self._pause_if_blocked()
            self.limiter.wait()
            try:
                r = self.session().get(url, timeout=60)
            except requests.RequestException as e:
                time.sleep(2 ** attempt)
                err = f"conn:{type(e).__name__}"
                continue
            if r.status_code == 200:
                self.consecutive_403 = 0
                body = r.content
                if len(body) > MAX_BYTES:
                    err = f"too_big:{len(body)}"
                    break
                tmp = dest.with_suffix(".tmp")
                with gzip.open(tmp, "wb", compresslevel=6) as f:
                    f.write(body)
                tmp.rename(dest)
                self.stats["ok"] += 1
                self.stats["bytes"] += len(body)
                return True
            err = f"http:{r.status_code}"
            if r.status_code == 404:
                break
            if r.status_code in (403, 429):
                # SEC answers 403 when it thinks you are over the limit. Back off hard.
                self.consecutive_403 += 1
                pause = 600 if self.consecutive_403 >= 3 else 60
                with self.block_lock:
                    self.blocked_until = max(self.blocked_until, time.time() + pause)
                print(f"[{time.strftime('%H:%M:%S')}] {r.status_code} from SEC, pausing {pause}s",
                      flush=True)
                if self.consecutive_403 >= 30:
                    sys.exit("SEC keeps refusing requests. Check SEC_USER_AGENT and try later.")
                continue
            time.sleep(2 ** attempt)
        self.stats["fail"] += 1
        with self.fail_lock:
            new = not self.fail_path.exists()
            with open(self.fail_path, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "url", "error"])
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), url, err])
        return False

    def run_shard(self, shard: int, rows: pd.DataFrame) -> None:
        d = paths.ensure(paths.raw_dir(shard))
        done_flag = d / "_DONE"
        if done_flag.exists():
            print(f"shard {shard:03d}: already done", flush=True)
            return
        t0 = time.time()
        jobs = [(r.url, d / f"{r.accession}.html.gz") for r in rows.itertuples()]
        with ThreadPoolExecutor(self.threads) as ex:
            results = list(ex.map(lambda j: self.fetch(*j), jobs))
        n_ok = sum(results)
        done_flag.write_text(f"{n_ok}/{len(jobs)} ok\n")
        print(f"shard {shard:03d}: {n_ok}/{len(jobs)} ok in {time.time()-t0:.0f}s | "
              f"total ok={self.stats['ok']:,} skip={self.stats['skip']:,} "
              f"fail={self.stats['fail']:,} {self.stats['bytes']/1e9:.1f} GB", flush=True)


def parse_shards(spec: str | None, n: int) -> list[int]:
    if not spec:
        return list(range(n))
    out: list[int] = []
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", default=None, help="e.g. 0-7 or 3,5,9 (default: all)")
    ap.add_argument("--retry-failed", action="store_true",
                    help="clear _DONE flags of shards with failures so they are retried")
    a = ap.parse_args()
    man = pd.read_parquet(paths.manifest_dir() / "filings_10k.parquet")
    shards = parse_shards(a.shards, paths.num_shards())
    dl = Downloader(float(os.environ.get("RD_REQ_PER_SEC", 5)), int(os.environ.get("RD_DL_THREADS", 6)))
    if a.retry_failed:
        for s in shards:
            f = paths.raw_dir(s) / "_DONE"
            if f.exists() and not f.read_text().startswith(f"{(man.shard == s).sum()}/"):
                f.unlink()
    print(f"{len(man):,} filings in manifest; downloading {len(shards)} shards at "
          f"{os.environ.get('RD_REQ_PER_SEC', 5)} req/s", flush=True)
    for s in shards:
        dl.run_shard(s, man[man.shard == s])
    print("All requested shards attempted.", dl.stats, flush=True)


if __name__ == "__main__":
    main()
