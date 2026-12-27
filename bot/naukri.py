"""Naukri: one-click Apply (with its recruiter-question chatbot) and "Apply on company site"."""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from playwright.sync_api import TimeoutError as PWTimeout

from .base import PlatformBot
from .forms import Field, extract_fields, fill_field, find_button, has_captcha, safe_click
from .jobs import Job, description_filter, experience_filter, title_filter
from .utils import human_delay, log, short_pause, slugify

BASE = "https://www.naukri.com"
CHAT = ".chatbot_DrawerContentWrapper, [class*='chatbot_Drawer'], [class*='chatbot_MessageContainer']"
SUCCESS_RE = re.compile(r"successfully applied|you have (successfully )?applied|application (sent|submitted)", re.I)


class NaukriBot(PlatformBot):
    platform = "naukri"
    cap_key = "naukri_daily_cap"

    def ensure_logged_in(self) -> bool:
        self.page.goto(f"{BASE}/mnjuser/homepage", wait_until="domcontentloaded")
        short_pause(2, 3)
        if "access denied" in (self.page.title() or "").lower():
            log.error("[naukri] Naukri refused this browser (Access Denied). It blocks headless browsers: "
                      "set behavior.headless: false and use a real Chrome window.")
            return False
        signed_out = (
            "nlogin" in self.page.url
            or "login" in self.page.url.split("?")[0].split("/")[-1]
            or self.page.locator("#login_Layer").count() > 0
            or self.page.get_by_role("link", name=re.compile(r"^\s*login\s*$", re.I)).count() > 0
        )
        if signed_out:
            log.error("[naukri] Not signed in. Use 'Sign in' in the dashboard, or run:  python main.py login")
            return False
        return True

    def run(self) -> None:
        if not (self.cfg.get("behavior.naukri_onsite", True) or self.cfg.get("behavior.naukri_external", True)):
            return
        if not self.ensure_logged_in():
            return
        exp = self.cfg.get("search.experience_years")
        days = int(self.cfg.get("search.posted_within_days", 7))
        for kw in self.cfg.get("search.keywords", []):
            for loc in self.cfg.get("search.locations", [""]):
                for page_no in range(1, int(self.cfg.get("search.max_pages_per_search", 3)) + 1):
                    if not self.under_cap():
                        return
                    url = self._search_url(kw, loc, page_no, exp, days)
                    log.info("[naukri] Search '%s' in '%s' page %d", kw, loc, page_no)
                    if not self._process_results_page(url):
                        break

    def _search_url(self, kw, loc, page_no, exp, days) -> str:
        remote = loc.strip().lower() in ("remote", "work from home")
        path = f"{slugify(kw)}-jobs" + ("" if remote or not loc else f"-in-{slugify(loc)}")
        if page_no > 1:
            path += f"-{page_no}"
        q = f"k={quote_plus(kw)}" + ("" if remote or not loc else f"&l={quote_plus(loc)}")
        if exp is not None:
            q += f"&experience={int(exp)}"
        q += f"&jobAge={days}"
        if remote:
            q += "&wfhType=2"
        return f"{BASE}/{path}?{q}"

    def _process_results_page(self, url: str) -> bool:
        self.page.goto(url, wait_until="domcontentloaded")
        short_pause(2.5, 4)
        cards_sel = ".srp-jobtuple-wrapper, article.jobTuple, div.cust-job-tuple"
        try:
            self.page.wait_for_selector(cards_sel, timeout=12000)
        except PWTimeout:
            log.info("[naukri] No results.")
            return False

        listings: list[Job] = []
        cards = self.page.locator(cards_sel)
        for i in range(cards.count()):
            c = cards.nth(i)
            link = c.locator("a.title, a[class*='title']").first
            if not link.count():
                continue
            href = link.get_attribute("href") or ""
            job_id = c.get_attribute("data-job-id") or (re.search(r"-(\d{9,})", href) or [None, href])[1]
            comp = c.locator("a.comp-name, a[class*='comp-name'], .companyInfo a").first
            loc = c.locator(".locWdth, [class*='loc'] span, .location").first
            exp = c.locator(".expwdth, [class*='exp-wrap'] span, [class*='experience']").first
            listings.append(Job(
                "naukri", str(job_id), title=link.inner_text().strip(),
                company=comp.inner_text().strip() if comp.count() else "",
                location=loc.inner_text().strip() if loc.count() else "",
                experience=exp.inner_text().strip() if exp.count() else "",
                url=href if href.startswith("http") else BASE + href,
            ))

        for job in listings:
            if not self.under_cap():
                return False
            if self.db.seen(job.key):
                continue
            reason = title_filter(self.cfg, job) or experience_filter(self.cfg, job)
            if reason:
                self.record(job, "skipped", reason)
                continue
            try:
                self._handle_job(job)
            except Exception as exc:
                if "has been closed" in str(exc) or "Target closed" in str(exc):
                    raise
                log.warning("[naukri] Error on %s: %s", job.url, str(exc).splitlines()[0])
                self.record(job, "failed", str(exc).splitlines()[0])
            human_delay(self.cfg)
        return len(listings) >= 15

    def _handle_job(self, job: Job) -> None:
        self._handoff = None
        self.page.goto(job.url, wait_until="domcontentloaded")
        short_pause(2, 3)
        if has_captcha(self.page) and not self.need_human(self.page, "Naukri verification check: complete it, then apply."):
            return self.record(job, "manual_required", "verification check")

        job.description = self._text("section[class*='job-desc'], [class*='JDC'], .dang-inner-html, .job-desc")
        if not job.company:
            job.company = self._text("[class*='jd-header-comp-name'] a, [class*='comp-name']")
        reason = description_filter(self.cfg, job) or experience_filter(self.cfg, job)
        if reason:
            return self.record(job, "skipped", reason)

        if self.page.locator("#already-applied, [class*='already-applied']").count():
            return self.record(job, "already_applied")

        ext_btn = self._first_visible("#company-site-button, button:has-text('Apply on company site'), button:has-text('Apply on Company Site')")
        apply_btn = self._first_visible("#apply-button, button.apply-button, button:text-is('Apply')")

        if apply_btn is not None:
            if not self.cfg.get("behavior.naukri_onsite", True):
                return self.record(job, "skipped", "on-site apply disabled")
            if self.cfg.dry_run:
                return self.record(job, "needs_review", "dry run: did not click Apply", apply_type="onsite")
            status, why = self._apply_onsite(apply_btn, job)
            return self.record(job, status, why, apply_type="onsite")

        if ext_btn is not None:
            if not self.cfg.get("behavior.naukri_external", True):
                return self.record(job, "skipped", "external apply disabled")
            status, why, ext_url = self._external(ext_btn, job)
            return self.record(job, status, why, apply_type="external", external_url=ext_url)

        self.record(job, "skipped", "no apply button")

    # --------------------------------------------------------------- on-site
    def _apply_onsite(self, btn, job: Job) -> tuple[str, str]:
        safe_click(btn)
        last_question, stuck = "", 0
        for _ in range(25):
            short_pause(1.5, 2.5)
            if self._success():
                return "applied", "naukri apply"
            if not self.page.locator(CHAT).count() or not self.page.locator(CHAT).first.is_visible():
                continue_wait = self._success(wait=True)
                return ("applied", "naukri apply") if continue_wait else ("needs_review", "no confirmation detected")

            question = self._last_bot_message()
            if question == last_question:
                stuck += 1
                if stuck >= 3:
                    if self.need_human(self.page, f"Naukri question: '{question[:80]}'. Answer it in the chat, then finish."):
                        stuck = 0
                        continue
                    return "manual_required", f"chatbot question: {question[:120]}"
            else:
                last_question, stuck = question, 0
            self._answer_chat(question, job)
        return "manual_required", "chatbot did not finish"

    def _answer_chat(self, question: str, job: Job) -> None:
        drawer_sel = CHAT.split(",")[0].strip() if self.page.locator(CHAT.split(",")[0].strip()).count() else None
        fields = [f for f in extract_fields(self.page, drawer_sel or "body") if f.type != "file"]
        # Chat inputs rarely have labels: the bot's last message is the question.
        for f in fields:
            if not f.label or len(f.label) < 4 or f.label.lower() in ("type message here...", "type message here"):
                f.label = question
        fields = [f for f in fields if not f.value] or fields[:1]
        if not fields:
            # Chip-style answers rendered as buttons/divs
            chips = self.page.locator(f"{drawer_sel or ''} .chatbot_Chip, {drawer_sel or ''} [class*='chip']")
            opts = [chips.nth(i).inner_text().strip() for i in range(min(chips.count(), 10))]
            if opts:
                fake = Field(id="chip", type="radio", label=question, required=True, options=opts, option_ids=[], value="")
                ans = self.engine.answer([fake], job.context()).get("chip")
                if ans and ans in opts:
                    log.info("  %-55s -> %s", question[:55], ans)
                    chips.nth(opts.index(ans)).click()
                    self._send()
            return

        answers = self.engine.answer(fields, job.context())
        for f in fields:
            if f.id in answers:
                log.info("  %-55s -> %s", question[:55], str(answers[f.id])[:60])
                fill_field(f, answers[f.id], self.cfg)
        self._send()

    def _send(self) -> None:
        btn = self._first_visible(".sendMsg, [class*='sendMsg'], .send, div.send-btn")
        if btn is None:
            btn = find_button(self.page, re.compile(r"^(save|send|submit|next)$", re.I))
        if btn is not None:
            safe_click(btn)

    def _last_bot_message(self) -> str:
        loc = self.page.locator(".botMsg, li.botItem, [class*='botMsg']")
        n = loc.count()
        return loc.nth(n - 1).inner_text().strip() if n else ""

    def _success(self, wait: bool = False) -> bool:
        for _ in range(4 if wait else 1):
            if "saveApply" in self.page.url or "myapply" in self.page.url:
                return True
            try:
                body = self.page.locator("body").inner_text(timeout=3000)
            except Exception:
                body = ""
            if SUCCESS_RE.search(body[:15000]) or self.page.locator("#already-applied").count():
                return True
            if wait:
                short_pause(1.0, 1.5)
        return False

    # --------------------------------------------------------------- external
    def _external(self, btn, job: Job) -> tuple[str, str, str]:
        try:
            with self.page.context.expect_page(timeout=12000) as new_page:
                safe_click(btn)
            ext = new_page.value
        except PWTimeout:
            return "failed", "company site did not open", ""
        start_url = ext.url
        try:
            status, why = self.external.apply(ext, job.context())
        except Exception as exc:
            status, why = "failed", f"error on company site: {str(exc).splitlines()[0]}"
        self.close_extra_tabs()
        return status, why, start_url

    # ---------------------------------------------------------------- helpers
    def _first_visible(self, selector: str):
        loc = self.page.locator(selector)
        for i in range(min(loc.count(), 4)):
            el = loc.nth(i)
            try:
                if el.is_visible():
                    return el
            except Exception:
                continue
        return None

    def _text(self, selector: str) -> str:
        loc = self.page.locator(selector).first
        try:
            return loc.inner_text(timeout=4000).strip() if loc.count() else ""
        except Exception:
            return ""
