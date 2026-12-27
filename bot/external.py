"""Applies on third-party career sites (Greenhouse, Lever, Ashby, Workday, company pages...).

Strategy: open the link, click through to the form, read every field in every
frame, answer with the AnswerEngine, upload the resume, step through
Next/Continue pages, and submit (or stop before submit for your review).
Sites that need an account / password are never signed up for: they are
listed as manual_required.
"""
from __future__ import annotations

import re
import time

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PWTimeout

from .forms import (
    fill_form, find_button, has_captcha, has_password_field, learn_from_human,
    safe_click, wait_for_human,
)
from .utils import log, short_pause

APPLY_RE = re.compile(r"^\s*(apply( now| for this (job|position|role))?|apply online|i'?m interested|start (your )?application)\s*$", re.I)
NEXT_RE = re.compile(r"^\s*(next|continue|save (and|&) continue|next step|proceed)\b", re.I)
SUBMIT_RE = re.compile(r"^\s*(submit( application| my application)?|send application|apply|complete application|finish)\s*$", re.I)
SUCCESS_RE = re.compile(
    r"thank you for (applying|your (application|interest))|application (has been |was )?(received|submitted|sent|complete)"
    r"|successfully (applied|submitted)|we('ve| have) received your application",
    re.I,
)
ACCOUNT_ATS = re.compile(r"myworkdayjobs|workday|taleo|icims|successfactors|brassring|oraclecloud", re.I)


def ats_name(url: str) -> str:
    for name in ("greenhouse", "lever", "ashby", "workday", "smartrecruiters", "icims", "taleo",
                 "workable", "bamboohr", "jobvite", "recruitee", "zohorecruit", "freshteam", "darwinbox", "keka"):
        if name in url.lower():
            return name
    return "company-site"


class ExternalApplier:
    def __init__(self, cfg, engine):
        self.cfg = cfg
        self.engine = engine
        self.human = None   # set by the platform bot: (page, message) -> bool

    def _human(self, page, message: str) -> bool:
        if self.human is not None:
            return self.human(page, message)
        return wait_for_human(self.cfg, message)

    def apply(self, page: Page, job_text: str) -> tuple[str, str]:
        """Returns (status, reason)."""
        try:
            page.wait_for_load_state("domcontentloaded", timeout=30000)
            page.wait_for_load_state("networkidle", timeout=10000)
        except PWTimeout:
            pass
        url = page.url
        log.info("  External site: %s (%s)", url[:100], ats_name(url))

        in_form, clicks_to_form, submits = False, 0, 0
        for step in range(12):
            if has_captcha(page):
                if not self._human(page, "CAPTCHA on the company site: solve it, then finish the application."):
                    return "manual_required", "captcha"
            if has_password_field(page) or (step == 0 and ACCOUNT_ATS.search(page.url) and self._login_wall(page)):
                return "manual_required", f"site requires an account ({ats_name(page.url)})"

            if not in_form:
                # Landing / job-description page: get to the actual form first.
                if self._form_present(page):
                    in_form = True
                else:
                    btn = self._find_in_frames(page, APPLY_RE)
                    if btn is not None and clicks_to_form < 3:
                        clicks_to_form += 1
                        page = self._click_maybe_new_tab(page, btn)
                        continue
                    if step > 0:
                        return "manual_required", "no application form found"
                    in_form = True  # unusual form without email/upload: try anyway

            scopes = [(f, None) for f in page.frames if not f.is_detached()]
            unanswered = fill_form(scopes, self.engine, job_text, self.cfg)

            if unanswered:
                names = ", ".join(f.label[:40] for f in unanswered[:5])
                if not self._human(page, f"fill in: {names}, then submit."):
                    return "manual_required", f"unanswered: {names}"
                learn_from_human(self.engine, unanswered)

            submit = self._find_in_frames(page, SUBMIT_RE)
            nxt = self._find_in_frames(page, NEXT_RE)
            if nxt is not None and submit is None:
                safe_click(nxt)
                self._settle(page)
                continue
            if submit is None:
                return "manual_required", "could not find a submit button"

            if self.cfg.dry_run or not self.cfg.get("behavior.external_auto_submit", False):
                if self.cfg.interactive and not self.cfg.dry_run:
                    reply = self._human(page, "form filled: review it and click Submit.")
                    return ("applied", "submitted by you after review") if reply else ("needs_review", "skipped at review")
                return "needs_review", "filled, not submitted (review mode)"

            safe_click(submit)
            self._settle(page)
            if self._succeeded(page):
                return "applied", ats_name(url)
            errors = self._visible_errors(page)
            if errors:
                if self._human(page, f"the site reported errors ({errors}): fix them and submit."):
                    return "applied", "submitted by you after fixing errors"
                return "manual_required", f"validation errors: {errors}"
            submits += 1
            if submits >= 2 or self._find_in_frames(page, SUBMIT_RE) is None:
                return "needs_review", "submitted, but no confirmation message was detected"
            # Some sites show a new page of questions after "Apply"
            continue
        return "manual_required", "too many steps"

    # ---------------------------------------------------------------- helpers
    def _settle(self, page: Page) -> None:
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except PWTimeout:
            pass
        short_pause(1.0, 2.0)

    def _click_maybe_new_tab(self, page: Page, btn) -> Page:
        try:
            with page.context.expect_page(timeout=6000) as new_page:
                safe_click(btn)
            p = new_page.value
            p.wait_for_load_state("domcontentloaded")
            return p
        except PWTimeout:
            self._settle(page)
            return page

    def _form_present(self, page: Page) -> bool:
        """An application form has a resume upload or an email field."""
        sel = 'input[type="file"], input[type="email"], input[name*="email" i], input[autocomplete="email"]'
        for frame in page.frames:
            try:
                if frame.locator(sel).count():
                    return True
            except Exception:
                continue
        return False

    def _find_in_frames(self, page: Page, pattern):
        for frame in page.frames:
            btn = find_button(frame, pattern)
            if btn is not None:
                return btn
        return None

    def _login_wall(self, page: Page) -> bool:
        body = (page.inner_text("body") or "")[:5000].lower()
        return bool(re.search(r"sign in|create (an )?account|log in", body)) and "apply manually" not in body

    def _succeeded(self, page: Page) -> bool:
        for _ in range(5):
            for frame in page.frames:
                try:
                    if SUCCESS_RE.search(frame.inner_text("body", timeout=3000)[:20000]):
                        return True
                except Exception:
                    continue
            time.sleep(1.5)
        return False

    def _visible_errors(self, page: Page) -> str:
        msgs = []
        for frame in page.frames:
            try:
                loc = frame.locator('[role="alert"], .error, .field-error, .invalid-feedback, [class*="error-message"]')
                for i in range(min(loc.count(), 8)):
                    el = loc.nth(i)
                    if el.is_visible():
                        t = el.inner_text().strip()
                        if t:
                            msgs.append(t[:80])
            except Exception:
                continue
        return "; ".join(dict.fromkeys(msgs))[:300]
