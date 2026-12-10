"""Run with: PYTHONPATH=src python -m pytest -q tests   (or python tests/test_parse.py)"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from make_fixtures import CASES  # noqa: E402
from riskdiff.parse_item1a import parse_document  # noqa: E402


def rf_units(out):
    return [u for u in out["units"] if u["heading"] != "_preamble"]


def test_cases():
    for name, (doc, status, n_rf) in CASES.items():
        out = parse_document(doc.encode())
        assert out["status"] == status, (name, out["status"])
        if n_rf is not None:
            got = rf_units(out)
            assert len(got) == n_rf, (name, [u["heading"] for u in got])
            assert all(len(u["body"]) > 100 for u in got), name


def test_modern_details():
    out = parse_document(CASES["modern_ixbrl"][0].encode())
    rfs = rf_units(out)
    assert rfs[0]["section"] == "Risks Related to Our Business"
    assert rfs[2]["section"] == "General Risk Factors"
    assert "Acme Corp." in rfs[0]["body"]
    assert "hidden" not in out["item1a_text"]          # ix:header content skipped
    assert "Unresolved" not in out["item1a_text"]      # stops at Item 1B
    assert out["heading_style"] == "bold"


def test_toc_paragraph_not_chosen():
    out = parse_document(CASES["old_bold_italic_toc_paragraph"][0].encode())
    assert out["heading_style"] == "bold_italic"
    assert "BUSINESS" not in out["item1a_text"]


def test_inline_split():
    out = parse_document(CASES["inline_headings"][0].encode())
    rfs = rf_units(out)
    assert rfs[0]["heading"].startswith("Competition in our industry")
    assert rfs[0]["body"].startswith("Our business could be harmed")


def test_v2_fallbacks():
    out = parse_document(CASES["inline_item_midblock"][0].encode())
    assert out.get("fallback", "").startswith("inline"), out.get("fallback")
    assert out["item1a_text"].startswith("Some of the information"), out["item1a_text"][:80]
    assert "UNRESOLVED" not in out["item1a_text"] and "We make widgets" not in out["item1a_text"]
    out = parse_document(CASES["toc_item_bare_heading"][0].encode())
    assert out.get("fallback") == "relaxed", out.get("fallback")
    assert rf_units(out)[0]["heading"].startswith("Our customers are concentrated")
    out = parse_document(CASES["pre_block"][0].encode())
    assert out.get("fallback", "").startswith("inline"), out.get("fallback")
    assert rf_units(out)[0]["body"].startswith("WE DEPEND ON KEY CUSTOMERS")
    # strict-pass layouts must not touch the fallbacks (keeps v1 rf_ids stable)
    for name in ("modern_ixbrl", "old_bold_italic_toc_paragraph", "inline_headings", "italic_only", "bullet_table"):
        assert "fallback" not in parse_document(CASES[name][0].encode()), name


if __name__ == "__main__":
    for name, (doc, _, _) in CASES.items():
        out = parse_document(doc.encode())
        print(f"{name:32s} status={out['status']:12s} method={out.get('seg_method', ''):9s} "
              f"style={out.get('heading_style', ''):12s} units={len(out['units'])}")
        for u in out["units"]:
            print(f"    [{u['section'][:30]:30s}] {u['heading'][:70]!r} body={len(u['body'])}")
    test_cases()
    test_modern_details()
    test_toc_paragraph_not_chosen()
    test_inline_split()
    test_v2_fallbacks()
    print("all parse tests passed")
