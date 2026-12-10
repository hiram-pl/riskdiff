"""Synthetic 10-K snippets covering the layouts the parser must handle."""

BODY = ("Our business could be harmed in many ways that are described here at some length so the "
        "paragraph looks like a real risk factor paragraph with plenty of words in it. ") * 4

MODERN_IXBRL = f"""<html><body>
<div style="display:none"><ix:header><ix:hidden>dei stuff Item 1A Risk Factors hidden</ix:hidden></ix:header></div>
<table>
<tr><td><a href="#i1">Item 1.</a></td><td>Business</td><td>3</td></tr>
<tr><td><a href="#i1a">Item 1A.</a></td><td>Risk Factors</td><td>12</td></tr>
<tr><td>Item 1B.</td><td>Unresolved Staff Comments</td><td>30</td></tr>
<tr><td>Item 1C.</td><td>Cybersecurity</td><td>31</td></tr>
<tr><td>Item 2.</td><td>Properties</td><td>32</td></tr>
</table>
<div><span style="font-weight:700">Item 1. Business</span></div>
<div><span>We make widgets. {BODY}</span></div>
<div><span style="font-weight:700">Item 1A. Risk Factors</span></div>
<div><span>Investing in our stock involves risk. Consider the following.</span></div>
<div><span style="font-weight:700;text-decoration:underline">Risks Related to Our Business</span></div>
<div><span style="font-weight:700">We depend on a small number of customers for most of our revenue.</span></div>
<div><span>{BODY}</span></div>
<div><span>Our largest customer, Acme Corp., accounted for 42% of revenue in 2025.</span></div>
<div><span style="font-weight:bold">A cyberattack could disrupt our operations and expose customer data.</span></div>
<div><span>{BODY}</span></div>
<div><span style="font-weight:700;text-decoration:underline">General Risk Factors</span></div>
<div><span style="font-weight:700">Our stock price may be volatile.</span></div>
<div><span>{BODY}</span></div>
<div style="text-align:center"><span>17</span></div>
<div><span style="font-weight:700">Item 1B. Unresolved Staff Comments</span></div>
<div><span>None.</span></div>
<div><span style="font-weight:700">Item 1C. Cybersecurity</span></div>
<div><span>We have a program. {BODY}</span></div>
</body></html>"""

OLD_BOLD_ITALIC_TOC_PARAGRAPH = f"""<html><body>
<p>TABLE OF CONTENTS Item 1. Business 3 Item 1A. Risk Factors 10 Item 1B. Unresolved Staff Comments 20 Item 2. Properties 21</p>
<p><b>ITEM 1. BUSINESS</b></p>
<p>{BODY}</p><p>{BODY}</p><p>{BODY}</p><p>{BODY}</p>
<p><b>ITEM 1A.</b></p>
<p><b>RISK FACTORS</b></p>
<p><b><i>We have substantial indebtedness, which could limit our flexibility.</i></b></p>
<p>{BODY}</p>
<p><b><i>We may not be able to integrate the businesses we acquire.</i></b></p>
<p>{BODY}</p>
<p><b><i>We are currently subject to an SEC investigation.</i></b></p>
<p>{BODY}</p>
<p><b>ITEM 1B. UNRESOLVED STAFF COMMENTS</b></p>
<p>None.</p>
<p><b>ITEM 2. PROPERTIES</b></p>
</body></html>"""

INLINE_HEADINGS = f"""<html><body>
<p><font style="font-weight:bold">Item 1A. Risk Factors</font></p>
<p><b>Competition in our industry is intense and could reduce our margins.</b> {BODY}</p>
<p><b>We rely on third-party suppliers for key components.</b> {BODY}</p>
<p><b>Changes in tax law could increase our effective tax rate.</b> {BODY}</p>
<p>{BODY}</p>
<p><b>Item 2. Properties</b></p>
</body></html>"""

SRC_OMITTED = """<html><body>
<p><b>Item 1. Business</b></p><p>We are a shell company.</p>
<p><b>Item 1A. Risk Factors</b></p>
<p>Not required for smaller reporting companies.</p>
<p><b>Item 1B. Unresolved Staff Comments</b></p><p>None.</p>
</body></html>"""

PLAIN_TEXT = ("ANNUAL REPORT\n\nITEM 1. BUSINESS\n\n" + BODY + "\n\nITEM 1A. RISK FACTORS\n\n"
              + "\n\n".join(BODY + str(k) for k in range(5)) + "\n\nITEM 1B. UNRESOLVED STAFF COMMENTS\n\nNone.\n")

ITALIC_ONLY = f"""<html><body>
<p><b>Item 1A. Risk Factors</b></p>
<p><i>Our results fluctuate from quarter to quarter.</i></p><p>{BODY}</p>
<p><i>We may need additional capital, which may not be available.</i></p><p>{BODY}</p>
<p><i>Pandemics could disrupt our business.</i></p><p>{BODY}</p>
<p><b>Item 2. Properties</b></p>
</body></html>"""

BULLET_TABLE = f"""<html><body>
<p><b>Item 1A. Risk Factors</b></p>
<table>
<tr><td>&#8226;</td><td><b>We may lose key personnel, which could harm our business.</b></td></tr>
</table>
<p>{BODY}</p>
<table>
<tr><td>&#8226;</td><td><b>Our patents may not protect our products adequately.</b></td></tr>
</table>
<p>{BODY}</p>
<table>
<tr><td>&#8226;</td><td><b>Climate change regulation could increase our costs.</b></td></tr>
</table>
<p>{BODY}</p>
<p><b>Item 1B. Unresolved Staff Comments</b></p>
</body></html>"""

# v2 fallbacks ---------------------------------------------------------------------------
# Heading buried mid-block, as in older filings ("...personnel. 11 ITEM 1A. RISK FACTORS SOME...").
# The cross-reference in Item 1 must not be taken as the section start.
INLINE_ITEM_MIDBLOCK = f"""<html><body>
<p>TABLE OF CONTENTS Item 1. Business 1 Item 1A. Risk Factors 9 Item 1B. Unresolved Staff Comments 15 Item 2. Properties 15</p>
<p>ITEM 1. BUSINESS We make widgets. For more, see Part I, Item 1A, "Risk Factors". {BODY}</p>
<p>{BODY} 11 ITEM 1A. RISK FACTORS Some of the information in this report contains forward-looking statements. {BODY}</p>
<p>{BODY}</p>
<p>{BODY}</p>
<p>{BODY} ITEM 1B. UNRESOLVED STAFF COMMENTS None.</p>
<p>ITEM 2. PROPERTIES We lease an office.</p>
</body></html>"""

# "Item 1A" appears only in the table of contents; the section itself is headed "RISK FACTORS".
TOC_ITEM_BARE_HEADING = f"""<html><body>
<table><tr><td>Item 1.</td><td>Business</td><td>1</td></tr>
<tr><td>Item 1A. Risk Factors</td><td>9</td></tr>
<tr><td>Item 2.</td><td>Properties</td><td>16</td></tr></table>
<p><b>ITEM 1. BUSINESS</b></p>
<p>{BODY}</p>
<p><b>RISK FACTORS</b></p>
<p><b>Our customers are concentrated in one region.</b></p>
<p>{BODY}</p>
<p><b>We may need additional financing that may not be available.</b></p>
<p>{BODY}</p>
<p><b>Our officers control a majority of our stock.</b></p>
<p>{BODY}</p>
<p><b>ITEM 2. PROPERTIES</b></p>
<p>We lease an office.</p>
</body></html>"""

# Asset-backed securities trust: the whole item is one line.
ABS_OMITTED = """<html><body>
<p>PART I</p>
<p>Item 1. Business. Omitted.</p>
<p>Item 1A. Risk Factors. Omitted.</p>
<p>Item 1B. Unresolved Staff Comments. None.</p>
<p>Item 2. Properties. Omitted.</p>
</body></html>"""

# Whole filing inside one <pre> block (common 2006-2008): paragraphs are blank-line separated.
PRE_BLOCK = ("<html><body><pre>\nANNUAL REPORT\n\nITEM 1. BUSINESS\n\n" + BODY +
             "\n\n                                      11\nITEM 1A. RISK FACTORS\n\n" +
             "\n\n".join(["WE DEPEND ON KEY CUSTOMERS. " + BODY, "WE FACE COMPETITION. " + BODY,
                           "OUR STOCK IS VOLATILE. " + BODY]) +
             "\n\nITEM 1B. UNRESOLVED STAFF COMMENTS\n\nNone.\n\nITEM 2. PROPERTIES\n\nWe lease.\n</pre></body></html>")

CASES = {
    "modern_ixbrl": (MODERN_IXBRL, "ok", 3),
    "old_bold_italic_toc_paragraph": (OLD_BOLD_ITALIC_TOC_PARAGRAPH, "ok", 3),
    "inline_headings": (INLINE_HEADINGS, "ok", 3),
    "src_omitted": (SRC_OMITTED, "omitted_src", 0),
    "plain_text": (PLAIN_TEXT, "ok", None),
    "italic_only": (ITALIC_ONLY, "ok", 3),
    "bullet_table": (BULLET_TABLE, "ok", 3),
    "inline_item_midblock": (INLINE_ITEM_MIDBLOCK, "ok", None),
    "toc_item_bare_heading": (TOC_ITEM_BARE_HEADING, "ok", 3),
    "abs_omitted": (ABS_OMITTED, "omitted_src", 0),
    "pre_block": (PRE_BLOCK, "ok", 3),
}
