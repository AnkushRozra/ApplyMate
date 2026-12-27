"""Offline test: radio/checkbox groups get the right question and option names.
Run: python tests/smoke_radio.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import sync_playwright  # noqa: E402

from bot.forms import extract_fields  # noqa: E402

CASES = {
    "fieldset/legend": """
      <fieldset><legend>Can you start immediately?*</legend>
        <input type=radio name=a id=a1><label for=a1>Yes</label>
        <input type=radio name=a id=a2><label for=a2>No</label></fieldset>""",
    "label = question (new LinkedIn style)": """
      <div><span>We must fill this position urgently. Can you start immediately?*</span>
        <div><label for=b1>We must fill this position urgently. Can you start immediately?</label><input type=radio name=b id=b1><span>Yes</span></div>
        <div><label for=b2>We must fill this position urgently. Can you start immediately?</label><input type=radio name=b id=b2><span>No</span></div>
        <div>This field is required</div></div>""",
    "wrapping label with hidden question": """
      <div><p>Are you comfortable with an output-based compensation structure?</p>
        <label><span style="position:absolute;left:-9999px">Are you comfortable with an output-based compensation structure?</span><input type=radio name=c value=Yes></label><span>Yes</span>
        <label><span style="position:absolute;left:-9999px">Are you comfortable with an output-based compensation structure?</span><input type=radio name=c value=No></label><span>No</span></div>""",
    "radiogroup aria-labelledby": """
      <div role=radiogroup aria-labelledby=q4><div id=q4>Willing to relocate?</div>
        <label><input type=radio name=d> Yes</label><label><input type=radio name=d> No</label></div>""",
}

EXPECT = {
    "fieldset/legend": ("start immediately", ["Yes", "No"]),
    "label = question (new LinkedIn style)": ("start immediately", ["Yes", "No"]),
    "wrapping label with hidden question": ("compensation", ["Yes", "No"]),
    "radiogroup aria-labelledby": ("relocate", ["Yes", "No"]),
}


def main():
    ok = True
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page()
        for name, html in CASES.items():
            pg.set_content(f"<form>{html}</form>")
            fields = [f for f in extract_fields(pg) if f.type == "radio"]
            f = fields[0]
            want_label, want_opts = EXPECT[name]
            good = want_label in f.label.lower() and f.options == want_opts
            ok &= good
            print(f"{'PASS' if good else 'FAIL'}  {name}: label={f.label!r} options={f.options}")
        b.close()
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
