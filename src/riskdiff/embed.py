"""Embed every risk factor (heading + body) for search, clustering and year-over-year matching.

Uses sentence-transformers (stable API) with Matryoshka truncation to RD_EMBED_DIM.
Output: $RD_ROOT/emb/<model_tag>/emb_XXX.parquet with columns rf_id, emb (float32 list).

Usage:
  python -m riskdiff.embed --shards 0-15
"""
from __future__ import annotations

import argparse
import os
import time

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import paths


def model_tag(name: str, dim: int) -> str:
    return name.split("/")[-1].lower() + f"-d{dim}"


def embed_shard(model, shard: int, tag: str, dim: int, batch: int) -> None:
    out = paths.emb_path(tag, shard)
    if out.exists():
        print(f"shard {shard:03d}: done already", flush=True)
        return
    src = paths.parsed_rf_path(shard)
    if not src.exists():
        print(f"shard {shard:03d}: not parsed yet, skipping", flush=True)
        return
    df = pd.read_parquet(src, columns=["rf_id", "heading", "body", "is_preamble"])
    df = df[~df.is_preamble]
    texts = (df.heading.fillna("") + "\n" + df.body.fillna("").str.slice(0, 4000)).tolist()
    order = np.argsort([len(t) for t in texts])  # length-sorted batches = less padding
    t0 = time.time()
    vecs = model.encode([texts[i] for i in order], batch_size=batch, normalize_embeddings=True,
                        convert_to_numpy=True, show_progress_bar=False)
    emb = np.empty_like(vecs)
    emb[order] = vecs
    arr = pa.FixedSizeListArray.from_arrays(pa.array(emb.astype(np.float32).ravel()), dim)
    tbl = pa.table({"rf_id": pa.array(df.rf_id.tolist()), "emb": arr})
    paths.ensure(out.parent)
    pq.write_table(tbl, out.with_suffix(".tmp"), compression="zstd")
    out.with_suffix(".tmp").rename(out)
    print(f"shard {shard:03d}: {len(df):,} rows in {time.time()-t0:.0f}s", flush=True)


def main() -> None:
    from sentence_transformers import SentenceTransformer

    from .download import parse_shards

    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", default=None)
    ap.add_argument("--batch", type=int, default=64)
    a = ap.parse_args()
    name = os.environ.get("RD_EMBED_MODEL", "Qwen/Qwen3-Embedding-0.6B")
    dim = int(os.environ.get("RD_EMBED_DIM", 512))
    model = SentenceTransformer(name, device="cuda", truncate_dim=dim,
                                model_kwargs={"torch_dtype": "float16"})
    model.max_seq_length = int(os.environ.get("RD_EMBED_MAX_TOKENS", 512))
    tag = model_tag(name, dim)
    for s in parse_shards(a.shards, paths.num_shards()):
        embed_shard(model, s, tag, dim, a.batch)


if __name__ == "__main__":
    main()
