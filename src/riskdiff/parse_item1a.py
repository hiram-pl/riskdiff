"""Extract Item 1A (Risk Factors) from a 10-K and split it into individual risk factors.

How it works
1. Flatten the HTML into "segments" (one per visual paragraph or table row), keeping
   per-run formatting (bold / italic / underline), from <b>, <strong>, <i>, <u> tags
   and inline CSS (font-weight, font-style, text-decoration).
2. Find Item 1A: every segment that starts with "Item 1A" is a candidate start; every
   segment that starts with "Item 1B/1C/2/3" is a candidate end. The table of contents
   also matches, so keep the start whose span to the next end is longest.
3. Split: risk-factor headings are the most common emphasized style among sentence-length
   segments (usually bold, sometimes bold-italic or italic). Short emphasized lines
   without a final period ("Risks Related to Our Business") become section labels.
   Paragraphs that open with a bold sentence followed by plain text are split in two.
4. If fewer than 3 headings are found, fall back to one unit per paragraph and say so
   (seg_method = "paragraph"), so nothing is silently dropped.
5. (v2) If steps 1-2 find no usable section, retry with inline item headings split out of
   larger blocks and with bare "RISK FACTORS" headings (column `fallback` says which). Filings
   the strict pass handles are unaffected.

Run over shards:
  python -m riskdiff.parse_item1a --shards 0-63 --workers 32
"""
from __future__ import annotations

import argparse
import gzip
import os
import re
import time
import traceback
from collections import Counter
from dataclasses import dataclass, field
from multiprocessing import Pool
from pathlib import Path

import pandas as pd
from lxml import etree, html

from . import paths

PARSER_VERSION = "item1a-v2"  # v2: fallbacks for inline/bare headings; "Omitted." -> omitted_src

BLOCK_TAGS = {
    "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "center", "blockquote",
    "dt", "dd", "pre", "section", "article", "table", "ul", "ol", "br", "hr", "body",
}
SKIP_TAGS = {"script", "style", "head", "title", "noscript"}
BOLD_TAGS = {"b", "strong"}
ITAL_TAGS = {"i", "em"}
UL_TAGS = {"u"}

WS_RE = re.compile(r"\s+")
FW_RE = re.compile(r"font-weight\s*:\s*([a-z0-9]+)", re.I)
FS_RE = re.compile(r"font-style\s*:\s*([a-z]+)", re.I)
TD_RE = re.compile(r"text-decoration[a-z\-]*\s*:\s*[^;]*underline", re.I)
HIDDEN_RE = re.compile(r"display\s*:\s*none", re.I)

ITEM_START_RE = re.compile(r"^\W{0,3}item\s*1\s*a\b", re.I)
RISK_FACTORS_RE = re.compile(r"^\W{0,3}risk\s+factors\W*$", re.I)
ITEM_END_RE = re.compile(r"^\W{0,3}item\s*(1\s*b|1\s*c|2|3)\b", re.I)
ITEM1_RE = re.compile(r"^\W{0,3}item\s*1\b(?!\s*[\(\-]?\s*[abc]\b)", re.I)
PAGE_JUNK_RE = re.compile(
    r"^(\d{1,3}|[ivxlc]{1,6}|page\s+\d+|table\s+of\s+contents|index|back\s+to\s+(top|contents))$", re.I)
SECTION_HINT_RE = re.compile(r"(^risks?\b)|(\brisks?(\s+factors)?\W*$)", re.I)
BULLET_RE = re.compile(r"^[\u2022\u00b7\u25aa\u25cf\u2013\u2014*\-\s]+")


@dataclass
class Segment:
    runs: list = field(default_factory=list)  # list of (text, bold, italic, underline)

    @property
    def text(self) -> str:
        return WS_RE.sub(" ", "".join(r[0] for r in self.runs)).strip()

    def ratio(self) -> tuple[float, float, float]:
        tot = b = i = u = 0
        for t, rb, ri, ru in self.runs:
            n = sum(1 for c in t if not c.isspace())
            tot += n
            b += n * rb
            i += n * ri
            u += n * ru
        if tot == 0:
            return 0.0, 0.0, 0.0
        return b / tot, i / tot, u / tot


# ---------------------------------------------------------------- flattening
def _tag(el) -> str:
    t = el.tag
    if not isinstance(t, str):
        return ""
    t = t.lower()
    return t.split(":")[-1] if ":" in t else t


def _style_fmt(el, bold: bool, ital: bool, ul: bool) -> tuple[bool, bool, bool]:
    tag = _tag(el)
    if tag in BOLD_TAGS:
        bold = True
    if tag in ITAL_TAGS:
        ital = True
    if tag in UL_TAGS:
        ul = True
    st = el.get("style")
    if st:
        m = FW_RE.search(st)
        if m:
            v = m.group(1).lower()
            if v in ("bold", "bolder") or (v.isdigit() and int(v) >= 600):
                bold = True
            elif v in ("normal", "lighter") or (v.isdigit() and int(v) < 600):
                bold = False
        m = FS_RE.search(st)
        if m:
            ital = m.group(1).lower() in ("italic", "oblique")
        if TD_RE.search(st):
            ul = True
    return bold, ital, ul


def flatten(root) -> list[Segment]:
    segs: list[Segment] = []
    cur = Segment()

    def flush():
        nonlocal cur
        if cur.runs and cur.text:
            segs.append(cur)
        cur = Segment()

    # iterative DFS so deeply nested filings can't blow the recursion limit
    stack = [(root, False, False, False, "enter")]
    while stack:
        el, b, i, u, phase = stack.pop()
        if phase == "tail":
            # el's closing: flush if block, then emit its tail text with parent fmt
            if _tag(el) in BLOCK_TAGS:
                flush()
            if el.tail:
                cur.runs.append((el.tail, b, i, u))
            continue
        tag = _tag(el)
        if tag in SKIP_TAGS or tag == "header" and "ix" in str(el.tag).lower():
            stack.append((el, b, i, u, "tail"))
            continue
        st = el.get("style") if isinstance(el.tag, str) else None
        if st and HIDDEN_RE.search(st):
            stack.append((el, b, i, u, "tail"))
            continue
        if not isinstance(el.tag, str):  # comments, processing instructions
            if el.tail:
                cur.runs.append((el.tail, b, i, u))
            continue
        nb, ni, nu = _style_fmt(el, b, i, u)
        if tag in BLOCK_TAGS:
            flush()
        if tag in ("td", "th"):
            cur.runs.append((" ", nb, ni, nu))
        if el.text:
            cur.runs.append((el.text, nb, ni, nu))
        # push closing marker (with *parent* formatting for tail), then children reversed
        stack.append((el, b, i, u, "tail"))
        for child in reversed(list(el)):
            stack.append((child, nb, ni, nu, "enter"))
    flush()
    return [s for s in segs if not PAGE_JUNK_RE.match(s.text)]


def load_html(raw: bytes):
    raw = raw.lstrip()
    # Plain-text filings: wrap so the same code path works (paragraph = blank-line block)
    head = raw[:4000].lower()
    if b"<html" not in head and b"<div" not in raw[:200000].lower() and b"<p" not in raw[:200000].lower():
        text = raw.decode("utf-8", "replace")
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        body = "".join(f"<p>{html_escape(p)}</p>" for p in paras)
        return html.fromstring(f"<html><body>{body}</body></html>")
    try:
        return html.fromstring(raw)
    except (etree.ParserError, ValueError):
        return html.fromstring(raw.decode("utf-8", "replace").encode("utf-8"))


def html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- locating Item 1A
def find_item1a(segs: list[Segment]) -> tuple[int, int] | None:
    texts = [s.text for s in segs]
    starts = []
    for k, t in enumerate(texts):
        if ITEM_START_RE.match(t):
            # "Item 1A" alone, with "Risk Factors" in the same or next segment
            if "risk" in t.lower()[:60] or (k + 1 < len(texts) and "risk factors" in texts[k + 1].lower()[:40]):
                starts.append(k)
    if not starts:  # some filers drop the item number: bare "RISK FACTORS" heading
        starts = [k for k, t in enumerate(texts) if RISK_FACTORS_RE.match(t) and segs[k].ratio()[0] > 0.5
                  or RISK_FACTORS_RE.match(t) and t.isupper()]
    ends = [k for k, t in enumerate(texts) if ITEM_END_RE.match(t)]
    item1 = [k for k, t in enumerate(texts) if ITEM1_RE.match(t)]
    best, best_len = None, -1
    for s in starts:
        e = next((x for x in ends if x > s), len(segs))
        # A table-of-contents hit whose span swallows "Item 1. Business" is not the section.
        if any(s < k < e for k in item1):
            continue
        span = sum(len(texts[x]) for x in range(s + 1, e))
        if span > best_len:
            best, best_len = (s, e), span
    return best


# ---------------------------------------------------------------- splitting
def _style_key(seg: Segment, thr: float = 0.75) -> tuple[bool, bool, bool] | None:
    b, i, u = seg.ratio()
    key = (b >= thr, i >= thr, u >= thr)
    return key if any(key) else None


def _leading_emph(seg: Segment) -> tuple[str, str, tuple] | None:
    """A paragraph that opens with an emphasized sentence followed by plain text."""
    head, key = [], None
    for k, (t, b, i, u) in enumerate(seg.runs):
        if not t.strip():
            head.append(t)
            continue
        if b or i:
            rk = (b, i, u)
            if key is None:
                key = rk
            if rk != key:
                break
            head.append(t)
        else:
            rest = "".join(r[0] for r in seg.runs[k:])
            h = WS_RE.sub(" ", "".join(head)).strip()
            r = WS_RE.sub(" ", rest).strip()
            if 25 <= len(h) <= 1500 and len(r) >= 40 and h[-1:] in ".:!?":
                return h, r, key
            return None
    return None


def _is_section_label(t: str) -> bool:
    return len(t) <= 160 and not t.endswith(".") and (SECTION_HINT_RE.search(t) is not None or t.isupper())


def split_risk_factors(segs: list[Segment]) -> tuple[list[dict], str, str]:
    """Returns (units, seg_method, heading_style)."""
    # pass 1: find the dominant heading style among sentence-length emphasized segments
    style_counts: Counter = Counter()
    for s in segs:
        t = s.text
        key = _style_key(s)
        if key and 30 <= len(t) <= 1500 and not _is_section_label(t):
            style_counts[key] += 1
        else:
            le = _leading_emph(s)
            if le:
                style_counts[le[2]] += 1
    if not style_counts or style_counts.most_common(1)[0][1] < 3:
        return _paragraph_units(segs), "paragraph", ""
    head_key = style_counts.most_common(1)[0][0]

    units: list[dict] = []
    section, preamble = "", []
    cur: dict | None = None

    def start(heading: str):
        nonlocal cur
        if cur:
            units.append(cur)
        cur = {"section": section, "heading": BULLET_RE.sub("", heading), "body": []}

    for s in segs:
        t = s.text
        key = _style_key(s)
        if key and _is_section_label(t):
            section = t
            continue
        if key == head_key and 12 <= len(t) <= 1500:
            start(t)
            continue
        le = _leading_emph(s)
        if le and le[2] == head_key:
            start(le[0])
            cur["body"].append(le[1])
            continue
        if cur is None:
            preamble.append(t)
        else:
            cur["body"].append(t)
    if cur:
        units.append(cur)
    for u in units:
        u["body"] = "\n".join(u["body"])
    if preamble:
        units.insert(0, {"section": "", "heading": "_preamble", "body": "\n".join(preamble)})
    names = {(True, False, False): "bold", (False, True, False): "italic",
             (True, True, False): "bold_italic", (False, False, True): "underline"}
    return units, "heading", names.get(head_key, str(head_key))


def _paragraph_units(segs: list[Segment]) -> list[dict]:
    return [{"section": "", "heading": "", "body": s.text} for s in segs if len(s.text) >= 150]


# ---------------------------------------------------------------- fallbacks (item1a-v2)
# Used only when the strict pass above finds no usable section, so filings the strict pass
# parses as "ok" come out byte-identical (their rf_ids cannot move).
#
# 1. Inline items: older and plain-text-style filings put "ITEM 1A. RISK FACTORS" in the
#    middle of a block ("...personnel. 11 ITEM 1A. RISK FACTORS SOME OF THE..."). Split such
#    blocks at item headings so the normal locator sees them.
# 2. Bare headings: some filings list "Item 1A. Risk Factors" only in the table of contents and
#    head the real section "RISK FACTORS"; consider bare headings even when an item start exists.
INLINE_START_RE = re.compile(r"item\s*1\s*a\W{0,5}risk\s+factors\b", re.I)
INLINE_END_RE = re.compile(
    r"item\s*(1\s*b|1\s*c|2|3)\W{1,5}(unresolved|cybersecurity|properties|legal\s+proceedings)\b", re.I)
INLINE_ITEM1_RE = re.compile(r"item\s*1\W{1,5}business\b", re.I)
XREF_BEFORE_RE = re.compile(r"\b(see|in|under|at|refer\w*|discuss\w*|describ\w*|set\s+forth|part\s+i)\W*$", re.I)
XREF_AFTER = "\"'”’),;"
BLANK_LINE_RE = re.compile(r"\n[ \t\r\xa0]*\n")  # paragraph breaks inside <pre> text


def _split_runs(runs: list, cuts: list[int]) -> list[Segment]:
    """Split a segment's runs at character offsets of the joined text."""
    out, cur, pos, k = [], [], 0, 0
    cuts = sorted(set(c for c in cuts if c > 0))
    for t, b, i, u in runs:
        start = pos
        pos += len(t)
        while k < len(cuts) and cuts[k] < pos:
            cut = cuts[k] - start
            cur.append((t[:cut], b, i, u))
            out.append(Segment(cur))
            cur, t, start = [], t[cut:], cuts[k]
            k += 1
        cur.append((t, b, i, u))
    out.append(Segment(cur))
    return [s for s in out if s.text]


def _split_inline_items(segs: list[Segment]) -> list[Segment]:
    res: list[Segment] = []
    for seg in segs:
        raw = "".join(r[0] for r in seg.runs)
        # long blocks are usually <pre> plain text: split at blank lines into paragraphs
        cuts = [m.end() for m in BLANK_LINE_RE.finditer(raw)] if len(raw) > 2000 else []
        for rx, cut_after in ((INLINE_START_RE, True), (INLINE_END_RE, False), (INLINE_ITEM1_RE, False)):
            for m in rx.finditer(raw):
                if XREF_BEFORE_RE.search(raw[max(0, m.start() - 25):m.start()]):
                    continue  # cross-reference: 'see Item 1A, "Risk Factors"'
                nxt = raw[m.end():].lstrip()[:1]
                if nxt and nxt in XREF_AFTER:
                    continue
                cuts.append(m.start())
                if cut_after:  # keep the heading as its own segment so the body is not dropped
                    cuts.append(m.end())
        res.extend(_split_runs(seg.runs, cuts) if cuts else [seg])
    return res


def _locate_relaxed(segs: list[Segment]) -> tuple[int, int] | None:
    texts = [s.text for s in segs]
    starts = [k for k, t in enumerate(texts)
              if (ITEM_START_RE.match(t) and "risk" in t.lower()[:60])
              or (k + 1 < len(texts) and ITEM_START_RE.match(t) and "risk factors" in texts[k + 1].lower()[:40])
              or (RISK_FACTORS_RE.match(t) and (segs[k].ratio()[0] > 0.5 or t.isupper()))]
    ends = [k for k, t in enumerate(texts) if ITEM_END_RE.match(t)]
    item1 = [k for k, t in enumerate(texts) if ITEM1_RE.match(t)]
    best, best_len = None, -1
    for s in starts:
        e = next((x for x in ends if x > s), len(segs))
        if any(s < k < e for k in item1):
            continue
        span = sum(len(texts[x]) for x in range(s + 1, e))
        if span > best_len:
            best, best_len = (s, e), span
    return best


# ---------------------------------------------------------------- per-file driver
def _from_location(segs: list[Segment], loc: tuple[int, int] | None, need_end: bool = False) -> dict:
    if loc is None or (need_end and loc[1] >= len(segs)):  # fallbacks must stop at Item 1B/2/3
        return {"status": "not_found", "units": [], "item1a_text": ""}
    s, e = loc
    body = segs[s + 1:e]
    if body and RISK_FACTORS_RE.match(body[0].text):  # "Item 1A." then "Risk Factors" line
        body = body[1:]
    text = "\n".join(x.text for x in body)
    if len(text) < 1500:
        # the heading line can carry the whole answer: "Item 1A. Risk Factors. Omitted."
        low = (segs[s].text + "\n" + text).lower()
        if ("smaller reporting compan" in low or "not required" in low or "not applicable" in low
                or "omitted" in low):
            status = "omitted_src"
        elif "incorporated" in low and "reference" in low:
            status = "incorporated_by_reference"
        else:
            status = "short"
        return {"status": status, "units": [], "item1a_text": text}
    units, method, style = split_risk_factors(body)
    return {"status": "ok", "units": units, "item1a_text": text, "seg_method": method,
            "heading_style": style}


def parse_document(raw: bytes) -> dict:
    root = load_html(raw)
    segs = flatten(root)
    out = _from_location(segs, find_item1a(segs))
    if out["status"] not in ("not_found", "short"):  # ok, or an explicit omission: keep as is
        return out
    # Fallbacks, tried in order; the first "ok" wins. Otherwise keep the most informative status.
    alts = []
    for variant in ("relaxed", "inline", "inline_relaxed"):
        sg = _split_inline_items(segs) if variant.startswith("inline") else segs
        loc = _locate_relaxed(sg) if variant.endswith("relaxed") else find_item1a(sg)
        alt = _from_location(sg, loc, need_end=True)
        if alt["status"] == "ok":
            alt["fallback"] = variant
            return alt
        alts.append(alt)
    if out["status"] == "not_found":
        found = [a for a in alts if a["status"] != "not_found"]
        if found:
            return found[0]
    return out


def _parse_one(args: tuple[str, str, int]) -> tuple[dict, list[dict]]:
    path, accession, cik = args
    t0 = time.time()
    rec = {"accession": accession, "cik": cik, "parser_version": PARSER_VERSION}
    try:
        with gzip.open(path, "rb") as f:
            raw = f.read()
        out = parse_document(raw)
        units = out["units"]
        rfs = []
        n_rf = 0
        for k, u in enumerate(units):
            is_pre = u["heading"] == "_preamble"
            n_rf += not is_pre
            rfs.append({
                "rf_id": f"{accession}:{k:03d}", "accession": accession, "cik": cik, "rf_idx": k,
                "section": u["section"], "heading": "" if is_pre else u["heading"],
                "body": u["body"], "is_preamble": is_pre,
                "n_chars": len(u["heading"]) + len(u["body"]),
            })
        rec.update(status=out["status"], seg_method=out.get("seg_method", ""),
                   heading_style=out.get("heading_style", ""), fallback=out.get("fallback", ""), n_rf=n_rf,
                   item1a_chars=len(out["item1a_text"]), item1a_text=out["item1a_text"],
                   html_bytes=len(raw), error="")
    except Exception as ex:  # one bad file must not kill the shard
        rfs = []
        rec.update(status="error", seg_method="", heading_style="", fallback="", n_rf=0, item1a_chars=0,
                   item1a_text="", html_bytes=0, error=f"{type(ex).__name__}: {ex}"[:500])
        if os.environ.get("RD_DEBUG"):
            traceback.print_exc()
    rec["parse_seconds"] = round(time.time() - t0, 3)
    return rec, rfs


def parse_shard(shard: int, workers: int, force: bool = False) -> None:
    out_rf, out_f = paths.parsed_rf_path(shard), paths.parsed_filing_path(shard)
    if out_rf.exists() and out_f.exists() and not force:
        print(f"shard {shard:03d}: already parsed", flush=True)
        return
    d = paths.raw_dir(shard)
    if not (d / "_DONE").exists():
        print(f"shard {shard:03d}: download not finished, skipping", flush=True)
        return
    man = pd.read_parquet(paths.manifest_dir() / "filings_10k.parquet", columns=["accession", "cik", "shard"])
    man = man[man.shard == shard]
    jobs = [(str(d / f"{a}.html.gz"), a, int(c)) for a, c in zip(man.accession, man.cik)
            if (d / f"{a}.html.gz").exists()]
    t0 = time.time()
    with Pool(workers) as pool:
        results = pool.map(_parse_one, jobs, chunksize=4)
    recs = [r for r, _ in results]
    rfs = [x for _, xs in results for x in xs]
    paths.ensure(out_rf.parent)
    pd.DataFrame(rfs).to_parquet(out_rf.with_suffix(".tmp"), index=False, compression="zstd")
    pd.DataFrame(recs).to_parquet(out_f.with_suffix(".tmp"), index=False, compression="zstd")
    out_rf.with_suffix(".tmp").rename(out_rf)
    out_f.with_suffix(".tmp").rename(out_f)
    st = Counter(r["status"] for r in recs)
    print(f"shard {shard:03d}: {len(jobs)} files, {len(rfs):,} units, {dict(st)}, "
          f"{time.time()-t0:.0f}s", flush=True)


def main() -> None:
    from .download import parse_shards

    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", default=None)
    ap.add_argument("--workers", type=int, default=int(os.environ.get("SLURM_CPUS_ON_NODE", os.cpu_count() or 4)))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--file", type=Path, help="debug: parse one .html or .html.gz file and print a summary")
    a = ap.parse_args()
    if a.file:
        raw = gzip.open(a.file).read() if a.file.suffix == ".gz" else a.file.read_bytes()
        out = parse_document(raw)
        print(f"status={out['status']} method={out.get('seg_method')} style={out.get('heading_style')} "
              f"fallback={out.get('fallback', '')} "
              f"item1a_chars={len(out['item1a_text'])} units={len(out['units'])}")
        for u in out["units"][:15]:
            print(f"  [{u['section'][:40]}] {u['heading'][:110]}  ({len(u['body'])} chars)")
        return
    for s in parse_shards(a.shards, paths.num_shards()):
        parse_shard(s, a.workers, a.force)


if __name__ == "__main__":
    main()
