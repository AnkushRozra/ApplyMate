"""Tabs left open for you.

When a job needs a person (CAPTCHA, a question only you can answer, a filled
form waiting for your Submit), the bot leaves that tab open, marks its title
with ⏸, and carries on in a new background tab. Between jobs it checks every
waiting tab:

- you submitted it          -> recorded as applied, tab closed
- you marked it in the dashboard (applied / skipped) -> tab closed
- you closed the tab        -> noted, dropped from the list

The list is written to data/waiting.json so the dashboard can show it.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path

from .utils import log

DONE_RE = re.compile(
    r"thank you for (applying|your (application|interest))|application (has been |was )?(received|submitted|sent|complete)"
    r"|successfully (applied|submitted)|we('ve| have) received your application|your application was sent"
    r"|you('ve| have) applied|applied successfully",
    re.I,
)
MARK = "⏸ "


class TabDesk:
    def __init__(self, cfg, context, db):
        self.cfg, self.context, self.db = cfg, context, db
        self.items: list[dict] = []
        self.file: Path = cfg.path("paths.answer_cache", "data/answers.json").parent / "waiting.json"
        self.max_open = max(1, int(cfg.get("behavior.max_waiting_tabs", 6)))
        # Dry runs never leave tabs behind.
        self.enabled = bool(cfg.get("behavior.keep_tabs_for_you", True)) and not cfg.dry_run
        self._save()

    # ----------------------------------------------------------------- park
    def is_parked(self, page) -> bool:
        return any(it["page"] is page for it in self.items)

    def park(self, page, job, status: str, reason: str) -> None:
        self.items.append({
            "page": page, "key": job.key, "platform": job.platform, "title": job.title,
            "company": job.company, "reason": reason, "status": status,
            "since": dt.datetime.now().isoformat(timespec="seconds"),
        })
        self._mark(page)
        try:
            page.bring_to_front()
        except Exception:
            pass
        log.info("  ⏸ Left open for you (%d waiting): %s @ %s. %s", len(self.items), job.title[:50], job.company[:30], reason)
        self._save()

    def new_work_tab(self):
        """A fresh tab for the bot, opened in the background so the tab you
        are working in keeps focus (falls back to a normal new tab)."""
        anchor = next((p for p in self.context.pages if not p.is_closed()), None)
        if anchor is not None:
            try:
                session = self.context.new_cdp_session(anchor)
                with self.context.expect_page(timeout=6000) as info:
                    session.send("Target.createTarget", {"url": "about:blank", "background": True})
                session.detach()
                return info.value
            except Exception as exc:
                log.debug("background tab failed: %s", exc)
        return self.context.new_page()

    # ---------------------------------------------------------------- check
    def sweep(self) -> None:
        if not self.items:
            return
        keep = []
        for it in self.items:
            page = it["page"]
            row = self.db.conn.execute("SELECT status FROM jobs WHERE key=?", (it["key"],)).fetchone()
            current = row["status"] if row else it["status"]
            if page.is_closed():
                log.info("  Tab closed: %s @ %s (left as '%s')", it["title"][:50], it["company"][:30], current)
                continue
            if current != it["status"]:
                log.info("  Marked '%s' in the dashboard: %s @ %s. Closing its tab.", current, it["title"][:50], it["company"][:30])
                self._close(page)
                continue
            if self._done(page):
                self.db.record(it["key"], it["platform"], "applied", "submitted by you", title=it["title"], company=it["company"])
                log.info("[%s] + APPLIED | %s @ %s (submitted by you)", it["platform"], it["title"][:60], it["company"][:40])
                self._close(page)
                continue
            self._mark(page)
            keep.append(it)
        changed = len(keep) != len(self.items)
        self.items = keep
        if changed:
            self._save()

    def wait_for_room(self) -> None:
        """Pause while too many tabs are waiting for you."""
        told = False
        while len(self.items) >= self.max_open:
            if not told:
                log.info("%d tabs are waiting for you. The bot continues when you finish one, "
                         "or mark it in the dashboard.", len(self.items))
                told = True
            time.sleep(4)
            self.sweep()

    def finish(self) -> None:
        """At the end of a run, stay open until every waiting tab is handled."""
        self.sweep()
        if not self.items:
            return
        log.info("Run finished. %d tab(s) are still waiting for you. The browser stays open until "
                 "you finish them, mark them in the dashboard, or press Stop.", len(self.items))
        while self.items:
            time.sleep(4)
            self.sweep()
        log.info("All waiting tabs handled.")

    # -------------------------------------------------------------- helpers
    def _done(self, page) -> bool:
        try:
            text = page.evaluate("() => document.body ? document.body.innerText.slice(0, 20000) : ''")
        except Exception:
            return False
        if "saveApply" in page.url or "myapply" in page.url:
            return True
        return bool(DONE_RE.search(text or ""))

    @staticmethod
    def _mark(page) -> None:
        try:
            page.evaluate("m => { if (!document.title.startsWith(m)) document.title = m + document.title; }", MARK)
        except Exception:
            pass

    @staticmethod
    def _close(page) -> None:
        try:
            page.close()
        except Exception:
            pass

    def _save(self) -> None:
        out = []
        for it in self.items:
            url = ""
            try:
                url = it["page"].url
            except Exception:
                pass
            out.append({k: v for k, v in it.items() if k != "page"} | {"url": url})
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
