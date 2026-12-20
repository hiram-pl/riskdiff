"""tools/label.html in headless Chrome: keys, saving, skip rules, persistence, no HTML injection.

Run: python tests/test_label_page.py   (skips if Chrome is not installed)
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "tools" / "label.html"
CHROME = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "", shutil.which("chromium") or "",
]

HARNESS = r'''<script>
window.addEventListener("load", () => {
  const res = [], ok = (c, m) => res.push((c ? "ok   " : "FAIL ") + m);
  window.alert = m => res.push("ALERT " + m);
  try {
    T = {sample:"t", prompt_hash:"h", prompt_version:"v", guide:"g",
         categories:{macroeconomic:"m", financing_liquidity:"f", other:"o"},
         occurrence:{none:"", past_event:"", ongoing:""}, framing:{hypothetical:"", factual:"", mixed:""},
         items:[{rf_id:"a:1", year:"2010", section:"", heading:"<b>H</b>", body:"<img src=x onerror=alert(1)> body"},
                {rf_id:"b:2", year:"2011", section:"S", heading:"", body:"two"},
                {rf_id:"c:3", year:"2012", section:"", heading:"h3", body:"three"}]};
    storeKey = "test"; localStorage.removeItem("test"); labels = {}; build();
    $("empty").hidden = true; $("app").hidden = false; show(0);
    const key = k => document.dispatchEvent(new KeyboardEvent("keydown", {key: k, bubbles: true}));
    ok($("heading").textContent === "<b>H</b>" && $("heading").children.length === 0, "heading shown as text");
    ok(document.querySelectorAll("#body img").length === 0, "body HTML not rendered");
    key("b"); key("2"); key("3"); key("4"); key("y"); key("Enter");
    const l = labels["a:1"] || {};
    ok(l.category === "financing_liquidity" && l.occurrence === "past_event" && l.framing === "mixed"
       && l.specificity === 4 && l.quantified === true, "keys label item 1: " + JSON.stringify(l));
    ok(idx === 1, "Enter moves to next unlabeled (idx " + idx + ")");
    key("a"); key("Enter");
    ok(!labels["b:2"] && idx === 1, "incomplete label not saved");
    key("Backspace"); key("Backspace");
    ok(fi === 0, "Backspace steps back to category (fi " + fi + ")");
    $("skipBtn").click();
    ok(!labels["b:2"], "skip without note refused");
    $("note").value = "bad parse"; $("skipBtn").click();
    ok(labels["b:2"] && labels["b:2"].category === "skip" && labels["b:2"].note === "bad parse", "skip with note saved");
    ok(idx === 2, "after skip, moves to item 3 (idx " + idx + ")");
    key("c"); key("1"); key("1"); key("1"); key("n");
    ok(cur.quantified === false && fi === 5, "n answers quantified=no");
    key("Enter");
    ok(nLabeled() === 3, "3 of 3 labeled");
    const stored = JSON.parse(localStorage.getItem("test"));
    ok(stored["a:1"].specificity === 4 && stored["c:3"].category === "other", "progress persisted");
    show(0); ok($("status").textContent === "Saved." && cur.category === "financing_liquidity", "revisit shows saved label");
    key("a"); ok(cur.category === "macroeconomic" && labels["a:1"].category === "financing_liquidity", "edit not saved until Enter");
  } catch (e) { res.push("FAIL exception " + e.stack); }
  const pre = document.createElement("pre"); pre.id = "RESULT"; pre.textContent = res.join("\n"); document.body.append(pre);
});
</script>'''


def main() -> None:
    chrome = next((c for c in CHROME if c and Path(c).exists()), None)
    if not chrome:
        print("test_label_page: skipped (no Chrome)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "label_test.html"
        page.write_text(PAGE.read_text().replace("</body>", HARNESS + "\n</body>", 1))
        r = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-first-run",
                            f"--user-data-dir={tmp}/profile", "--virtual-time-budget=3000",
                            "--dump-dom", page.as_uri()], capture_output=True, text=True, timeout=120)
    m = re.search(r'<pre id="RESULT">(.*?)</pre>', r.stdout, re.S)
    assert m, "harness produced no result:\n" + r.stdout[-2000:]
    out = html.unescape(m.group(1))
    print(out)
    if "FAIL" in out or "ALERT" in out:
        sys.exit("test_label_page: FAILED")
    print("test_label_page: all checks passed")


if __name__ == "__main__":
    main()
