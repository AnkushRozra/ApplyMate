from __future__ import annotations

from .jobs import Job
from .db import DRY_RUN_TAG
from .forms import wait_for_human
from .utils import log


class RunBudget:
    """Shared across platforms in one run."""

    def __init__(self, cfg):
        self.remaining = int(cfg.get("limits.max_applications_per_run", 30))

    def take(self) -> bool:
        return self.remaining > 0

    def spend(self) -> None:
        self.remaining -= 1


class PlatformBot:
    platform = ""
    cap_key = ""

    def __init__(self, cfg, browser, db, engine, external, budget: RunBudget):
        self.cfg = cfg
        self.browser = browser
        self.page = browser.page
        self.db = db
        self.engine = engine
        self.external = external
        self.budget = budget
        self.desk = getattr(browser, "desk", None)   # tabs left open for you
        self._handoff = None                         # (page, message) for the current job
        if external is not None:
            external.human = self.need_human

    def need_human(self, page, message: str) -> bool:
        """Something only a person can do.

        With tabs kept for you (the default): remember the tab, return False so
        the job ends as 'waiting for you', and the tab is left open while the bot
        moves on. Dry run: skip the job. Otherwise: pause and ask on the dashboard.
        """
        if self.desk is not None and self.desk.enabled:
            self._handoff = (page, message)
            return False
        if self.cfg.dry_run:
            return False
        return wait_for_human(self.cfg, message)

    def handed_off(self, page=None) -> bool:
        return self._handoff is not None and (page is None or self._handoff[0] is page)

    def under_cap(self) -> bool:
        if self.desk is not None:
            self.desk.sweep()
            self.desk.wait_for_room()
        cap = int(self.cfg.get(f"limits.{self.cap_key}", 50))
        done = self.db.applied_today(self.platform)
        if done >= cap:
            log.info("[%s] daily cap reached (%d/%d).", self.platform, done, cap)
            return False
        return self.budget.take()

    def record(self, job: Job, status: str, reason: str = "", apply_type: str = "", external_url: str = "") -> None:
        icon = {"applied": "+", "needs_review": "?", "manual_required": "!", "failed": "x"}.get(status, "-")
        handoff, self._handoff = self._handoff, None
        park = handoff is not None and self.desk is not None and status in ("manual_required", "needs_review")
        if park:
            reason = f"open tab waiting for you: {handoff[1]}"
        if self.cfg.dry_run:
            # Marked so a real run tries this job again (see JobDB.seen).
            reason = DRY_RUN_TAG + (reason or "")
        log.info("[%s] %s %s | %s @ %s %s", self.platform, icon, status.upper(), job.title[:60], job.company[:40],
                 f"({reason})" if reason else "")
        self.db.record(job.key, self.platform, status, reason, apply_type=apply_type,
                       external_url=external_url, **job.fields())
        if status == "applied" or (self.cfg.dry_run and status in ("needs_review", "manual_required")):
            self.budget.spend()
        if park:
            page = handoff[0]
            self.desk.park(page, job, status, reason)
            if page is self.page:          # the bot's own tab: continue in a new one
                self.page = self.browser.page = self.desk.new_work_tab()

    def close_extra_tabs(self) -> None:
        """Close pop-up / company-site tabs, except ones left open for you."""
        for p in list(self.page.context.pages):
            if p is self.page or p.is_closed() or self.handed_off(p):
                continue
            if self.desk is not None and self.desk.is_parked(p):
                continue
            try:
                p.close()
            except Exception:
                pass

    def run(self) -> None:  # pragma: no cover - implemented by subclasses
        raise NotImplementedError
