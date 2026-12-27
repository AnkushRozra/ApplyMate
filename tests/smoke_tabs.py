"""Offline test of the 'tabs left open for you' manager. Run: python tests/smoke_tabs.py"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from bot.db import JobDB  # noqa: E402
from bot.jobs import Job  # noqa: E402
from bot.tabs import TabDesk  # noqa: E402

tmp = Path(tempfile.mkdtemp())


class Cfg:
    dry_run = False

    def get(self, key, default=None):
        return {"behavior.max_waiting_tabs": 2}.get(key, default)

    def path(self, key, default=None):
        return tmp / "data" / "answers.json"


def main():
    db = JobDB(tmp / "data" / "jobs.db")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context()
        work = ctx.new_page()
        work.set_content("<title>Job A</title><h1>Apply</h1><form><input name=email></form>")
        desk = TabDesk(Cfg(), ctx, db)
        assert desk.enabled

        job_a = Job("naukri", "1", title="PM A", company="Acme")
        db.record(job_a.key, "naukri", "manual_required", "captcha", title="PM A", company="Acme")
        desk.park(work, job_a, "manual_required", "captcha")
        new = desk.new_work_tab()
        assert new is not work and not work.is_closed(), "parked tab must stay open"
        assert work.title().startswith("⏸"), work.title()
        saved = json.loads(desk.file.read_text(encoding="utf-8"))
        assert saved and saved[0]["key"] == job_a.key, saved

        # you submit it -> applied, tab closed
        work.set_content("<title>Done</title><p>Thank you for applying!</p>")
        desk.sweep()
        assert work.is_closed(), "submitted tab should close"
        assert db.conn.execute("select status from jobs where key=?", (job_a.key,)).fetchone()[0] == "applied"

        # marked 'skipped' in the dashboard -> tab closed
        job_b = Job("linkedin", "2", title="PM B", company="Beta")
        db.record(job_b.key, "linkedin", "needs_review", "form filled", title="PM B", company="Beta")
        pb = ctx.new_page()
        pb.set_content("<title>Job B</title><form><input name=x></form>")
        desk.park(pb, job_b, "needs_review", "form filled")
        db.record(job_b.key, "linkedin", "skipped", "updated from dashboard")
        desk.sweep()
        assert pb.is_closed() and not desk.items
        assert json.loads(desk.file.read_text(encoding="utf-8")) == []

        # you close the tab yourself -> dropped, status unchanged
        job_c = Job("naukri", "3", title="PM C", company="Gamma")
        db.record(job_c.key, "naukri", "manual_required", "captcha")
        pc = ctx.new_page()
        desk.park(pc, job_c, "manual_required", "captcha")
        pc.close()
        desk.sweep()
        assert not desk.items
        assert db.conn.execute("select status from jobs where key=?", (job_c.key,)).fetchone()[0] == "manual_required"
        browser.close()
    print("PASS")


if __name__ == "__main__":
    main()
