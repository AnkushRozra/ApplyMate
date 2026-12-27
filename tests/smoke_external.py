"""Offline check of the generic form filler against a local fake career site.

  .venv\\Scripts\\python tests\\smoke_external.py

No network, no Claude call, nothing is sent anywhere.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from bot.answers import AnswerEngine  # noqa: E402
from bot.config import Config  # noqa: E402
from bot.external import ExternalApplier  # noqa: E402
from bot.utils import setup_logging  # noqa: E402


def main() -> int:
    setup_logging(None)
    tmp = Path(tempfile.mkdtemp())
    (tmp / "resume.pdf").write_bytes(b"%PDF-1.4 test resume")
    data = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    data["profile"]["resume_path"] = str(tmp / "resume.pdf")
    data["llm"]["enabled"] = False
    data["behavior"].update(interactive=False, headless=True, external_auto_submit=True, auto_accept_consent=True)
    data["paths"]["answer_cache"] = str(tmp / "answers.json")
    cfg = Config(data, tmp)

    applier = ExternalApplier(cfg, AnswerEngine(cfg))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto((ROOT / "tests" / "fixtures" / "job.html").as_uri())
        status, reason = applier.apply(page, "Backend Engineer at Acme. Python, AWS.")
        submitted = json.loads(page.locator("#out").inner_text()) if page.locator("#out").count() else {}
        browser.close()

    print("\nstatus:", status, "|", reason)
    print("submitted:", json.dumps(submitted, indent=1))
    expect = {"first_name": "First", "last_name": "Last", "email": "you@example.com",
              "notice": "1 Month", "sponsor": "no", "py_years": "4", "consent": "on"}
    bad = {k: (submitted.get(k), v) for k, v in expect.items() if submitted.get(k) != v}
    if "newsletter" in submitted:
        bad["newsletter"] = ("on", "unchecked")
    if status != "applied" or bad:
        print("FAIL", bad)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
