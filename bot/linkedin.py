"""LinkedIn: Easy Apply in the dialog, plus "Apply" jobs that go to a company site.

Works with both LinkedIn layouts:
- classic (/jobs/search/, li[data-occludable-job-id] cards, .jobs-easy-apply-modal)
- new AI search (/jobs/search-results/, obfuscated classes, <dialog> Easy Apply)

To survive layout changes it relies on things that rarely change: job ids in
links (currentJobId=..., /jobs/view/<id>), the page <title> ("Title | Company |
LinkedIn"), and accessible button names ("Easy Apply to this job", "Next",
"Submit application", "Dismiss", "Discard").
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from playwright.sync_api import TimeoutError as PWTimeout

from .base import PlatformBot
from .forms import fill_form, find_button, has_captcha, learn_from_human, safe_click
from .jobs import Job, description_filter, experience_filter, location_filter, title_filter
from .utils import human_delay, log, short_pause

BASE = "https://www.linkedin.com"
DATE_FILTER = {1: "r86400", 7: "r604800", 30: "r2592000"}

# Collects job cards from a results page: id + the card's text lines.
CARDS_JS = r"""
() => {
  const out = new Map();
  const idOf = a => {
    const h = a.getAttribute('href') || '';
    let m = h.match(/currentJobId=(\d+)/) || h.match(/\/jobs\/view\/(\d+)/);
    return m ? m[1] : null;
  };
  const add = (id, el) => {
    if (!id || out.has(id)) return;
    // climb to the smallest ancestor that looks like a whole card
    let card = el;
    for (let i = 0; i < 8 && card.parentElement; i++) {
      const lines = card.innerText.split('\n').map(s => s.trim()).filter(Boolean);
      if (lines.length >= 3) break;
      card = card.parentElement;
    }
    const lines = card.innerText.split('\n').map(s => s.trim()).filter(Boolean).slice(0, 8);
    out.set(id, lines);
  };
  // new layout: <div componentkey="job-card-component-ref-<id>">
  for (const el of document.querySelectorAll('[componentkey^="job-card-component-ref-"]')) {
    const id = el.getAttribute('componentkey').replace('job-card-component-ref-', '');
    if (/^\d+$/.test(id) && !out.has(id))
      out.set(id, el.innerText.split('\n').map(s => s.trim()).filter(Boolean).slice(0, 10));
  }
  // classic layout
  for (const el of document.querySelectorAll('[data-occludable-job-id],[data-job-id]'))
    add(el.getAttribute('data-occludable-job-id') || el.getAttribute('data-job-id'), el);
  if (!out.size)
    for (const a of document.querySelectorAll('a[href*="/jobs/view/"]')) add(idOf(a), a);
  return [...out.entries()];
}
"""

# Scrolls every scrollable list on the page so lazy cards load.
SCROLL_JS = r"""
() => {
  let moved = false;
  for (const el of document.querySelectorAll('ul, div, main, section')) {
    const s = getComputedStyle(el);
    if (/(auto|scroll)/.test(s.overflowY) && el.scrollHeight > el.clientHeight + 50) {
      const before = el.scrollTop; el.scrollTop += 1200; moved = moved || el.scrollTop !== before;
    }
  }
  window.scrollBy(0, 1200);
  return moved;
}
"""

JOB_PAGE_JS = r"""
() => {
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const h = [...document.querySelectorAll('h2,h3')].find(h => /about the job/i.test(h.innerText));
  let d = h; while (d && d.innerText.length < 300 && d.parentElement) d = d.parentElement;
  const classic = document.querySelector('#job-details, .jobs-description__content');
  const applied = /application submitted|applied \d+ (minute|hour|day|week|month)s? ago|you applied/i.test(document.body.innerText.slice(0, 20000));
  return { title: document.title, desc: clean((classic || d || {}).innerText).slice(0, 8000), applied };
}
"""

APPLY_NAME = re.compile(r"^\s*(easy apply|apply)\b", re.I)


class LinkedInBot(PlatformBot):
    platform = "linkedin"
    cap_key = "linkedin_daily_cap"

    # ------------------------------------------------------------------ flow
    def ensure_logged_in(self) -> bool:
        self.page.goto(f"{BASE}/feed/", wait_until="domcontentloaded")
        short_pause(2, 3)
        if "/login" in self.page.url or "/checkpoint" in self.page.url or "/authwall" in self.page.url:
            log.error("[linkedin] Not signed in. Use 'Sign in' in the dashboard, or run:  python main.py login")
            return False
        return True

    def run(self) -> None:
        easy = self.cfg.get("behavior.linkedin_easy_apply", True)
        ext = self.cfg.get("behavior.linkedin_external", True)
        if not (easy or ext) or not self.ensure_logged_in():
            return
        days = int(self.cfg.get("search.posted_within_days", 7))
        tpr = DATE_FILTER.get(days) or f"r{days * 86400}"
        for kw in self.cfg.get("search.keywords", []):
            for loc in self.cfg.get("search.locations", [""]) or [""]:
                if not self.under_cap():
                    return
                # The new LinkedIn search ignores &location= and reads the
                # keywords as plain language, so the place goes in the query too.
                remote = loc.strip().lower() == "remote"
                query = f"remote {kw}" if remote else (f"{kw} in {loc}" if loc else kw)
                url = f"{BASE}/jobs/search/?keywords={quote_plus(query)}&f_TPR={tpr}"
                url += "&f_WT=2" if remote else (f"&location={quote_plus(loc)}" if loc else "")
                if easy and not ext:
                    url += "&f_AL=true"
                log.info("[linkedin] Search '%s'%s", kw, f" in '{loc}'" if loc else "")
                self._search(url)

    def _search(self, url: str) -> None:
        self.page.goto(url, wait_until="domcontentloaded")
        short_pause(3, 4.5)
        cards: dict[str, list[str]] = {}
        pages = int(self.cfg.get("search.max_pages_per_search", 2))
        for _ in range(3 + 3 * pages):            # roughly 25 cards per "page"
            for jid, lines in self.page.evaluate(CARDS_JS):
                cards.setdefault(jid, lines)
            if len(cards) >= 25 * pages:
                break
            if not self.page.evaluate(SCROLL_JS) and len(cards):
                short_pause(0.8, 1.2)
            short_pause(0.8, 1.4)
        if not cards:
            log.info("[linkedin] No results.")
            return
        log.info("[linkedin] %d jobs in results", len(cards))
        for jid, lines in cards.items():
            if not self.under_cap():
                return
            if self.db.seen(f"linkedin:{jid}"):
                continue
            try:
                self._handle_job(jid, lines)
            except Exception as exc:
                if "has been closed" in str(exc) or "Target closed" in str(exc):
                    raise
                log.warning("[linkedin] Error on job %s: %s", jid, str(exc).splitlines()[0][:200])
                self._close_modal(discard=True)
            human_delay(self.cfg)

    def _handle_job(self, jid: str, lines: list[str]) -> None:
        self._handoff = None
        job = Job("linkedin", jid, url=f"{BASE}/jobs/view/{jid}/")
        # Card lines are usually: title, (title again), company, location, ...
        clean = []
        for line in lines:
            line = re.sub(r"^selected,\s*", "", line, flags=re.I)
            line = re.sub(r"\s*\((verified job|with verification)\)\s*$|\s*with verification\s*$", "", line, flags=re.I).strip()
            if not line or (clean and line == clean[-1]):
                continue
            if re.fullmatch(r"(promoted|viewed|easy apply|applied|actively reviewing.*|be an early applicant|\d+ connections? works? here|.*\bago|\d+ applicants?.*)", line, re.I):
                continue
            clean.append(line)
        if clean:
            job.title = clean[0]
            job.company = clean[1] if len(clean) > 1 else ""
            job.location = clean[2][:80] if len(clean) > 2 else ""
        reason = title_filter(self.cfg, job) or location_filter(self.cfg, job)
        if reason:
            return self.record(job, "skipped", reason)

        self.page.goto(job.url, wait_until="domcontentloaded")
        short_pause(2.5, 3.5)
        info = self.page.evaluate(JOB_PAGE_JS)
        parts = [p.strip() for p in (info.get("title") or "").split("|")]
        if len(parts) >= 3 and parts[-1].lower() == "linkedin":
            job.title, job.company = parts[0] or job.title, parts[1] or job.company
        job.description = info.get("desc") or ""
        reason = title_filter(self.cfg, job) or description_filter(self.cfg, job) or experience_filter(self.cfg, job)
        if reason:
            return self.record(job, "skipped", reason)

        btn = self._apply_button()
        if btn is None:
            if info.get("applied"):
                return self.record(job, "already_applied")
            return self.record(job, "skipped", "no apply button (closed or already applied)")

        label = ((btn.get_attribute("aria-label") or "") + " " + (btn.inner_text() or "")).lower()
        if "easy apply" in label:
            if not self.cfg.get("behavior.linkedin_easy_apply", True):
                return self.record(job, "skipped", "easy apply disabled")
            status, why = self._easy_apply(btn, job)
            return self.record(job, status, why, apply_type="easy_apply")

        if not self.cfg.get("behavior.linkedin_external", True):
            return self.record(job, "skipped", "external apply disabled")
        status, why, ext_url = self._external(btn, job)
        self.record(job, status, why, apply_type="external", external_url=ext_url)

    # ------------------------------------------------------------ easy apply
    def _dialog_root(self) -> str | None:
        """Tag the open Easy Apply dialog so forms can be scoped to it."""
        return self.page.evaluate(r"""() => {
          document.querySelectorAll('[data-jb-modal]').forEach(e => e.removeAttribute('data-jb-modal'));
          const cands = [...document.querySelectorAll('.jobs-easy-apply-modal, dialog[open], [role=dialog], [aria-modal=true]')]
            .filter(d => d.getBoundingClientRect().height > 100);
          const d = cands.find(d => /apply to|easy apply|contact info|resume|additional questions|review your application/i.test(d.innerText.slice(0, 400)))
                 || cands[0];
          if (!d) return null;
          d.setAttribute('data-jb-modal', '1');
          return '[data-jb-modal]';
        }""")

    def _easy_apply(self, btn, job: Job) -> tuple[str, str]:
        safe_click(btn)
        root = None
        for _ in range(10):
            short_pause(0.8, 1.0)
            root = self._dialog_root()
            if root:
                break
        if not root:
            return "failed", "Easy Apply dialog did not open"
        last_signature, repeats = None, 0

        for _ in range(15):
            short_pause(1.0, 1.8)
            root = self._dialog_root()
            if not root:
                return "failed", "Easy Apply dialog closed unexpectedly"
            modal = self.page.locator(root).first
            if has_captcha(self.page) and not self.need_human(self.page, "LinkedIn verification check: complete it, then finish Easy Apply."):
                self._abandon()
                return "manual_required", "verification check"

            text = modal.inner_text()
            has_saved_resume = bool(re.search(r"\.pdf|\.docx?|uploaded on|last used", text, re.I))
            unanswered = fill_form([(self.page, root)], self.engine, job.context(), self.cfg,
                                   upload_files=not has_saved_resume)
            if unanswered:
                names = ", ".join(f.label[:40] for f in unanswered[:5])
                if not self.need_human(self.page, f"Easy Apply: answer {names}, then submit."):
                    self._abandon()
                    return "manual_required", f"unanswered: {names}"
                learn_from_human(self.engine, unanswered)

            if self.cfg.get("behavior.unfollow_company_on_linkedin", True):
                self._unfollow(modal)

            submit = self._dialog_button(modal, r"^submit( application)?$")
            if submit is not None:
                if self.cfg.dry_run:
                    self._close_modal(discard=True)
                    return "needs_review", "dry run: stopped before submit"
                safe_click(submit)
                return self._after_submit()

            nxt = self._dialog_button(modal, r"^(next|review( your application)?|continue( to next step)?)$")
            if nxt is None:
                self._close_modal(discard=True)
                return "failed", "no Next/Submit button in dialog"
            safe_click(nxt)
            short_pause(1.0, 1.5)

            errors = modal.locator(".artdeco-inline-feedback--error, [role=alert], [aria-invalid=true]")
            n_err = errors.count()
            heading = modal.locator("h2, h3").first
            signature = (heading.inner_text() if heading.count() else "") + str(n_err)
            if n_err:
                repeats = repeats + 1 if signature == last_signature else 1
                last_signature = signature
                if repeats >= 2:
                    msg = "; ".join((errors.nth(i).inner_text() or errors.nth(i).get_attribute("aria-label") or "").strip()
                                    for i in range(min(n_err, 3))) or "required field"
                    if self.need_human(self.page, f"Easy Apply errors ({msg}): fix them, then submit."):
                        continue
                    self._abandon()
                    return "manual_required", f"validation: {msg[:150]}"
        self._close_modal(discard=True)
        return "failed", "too many steps"

    @staticmethod
    def _dialog_button(modal, pattern: str):
        rx = re.compile(pattern, re.I)
        loc = modal.locator("button")
        for i in range(min(loc.count(), 30)):
            b = loc.nth(i)
            try:
                name = (b.get_attribute("aria-label") or b.inner_text() or "").strip()
                if (rx.search(name) or rx.search((b.inner_text() or "").strip())) and b.is_visible() and b.is_enabled():
                    return b
            except Exception:
                continue
        return None

    def _unfollow(self, modal) -> None:
        try:
            boxes = modal.locator("input[type=checkbox]")
            for i in range(boxes.count()):
                cb = boxes.nth(i)
                cid = cb.get_attribute("id") or ""
                lab = modal.locator(f"label[for='{cid}']") if cid else None
                text = (lab.inner_text() if lab is not None and lab.count() else "") + (cb.get_attribute("aria-label") or "")
                if "follow" in text.lower() and cb.is_checked():
                    safe_click(lab if lab is not None and lab.count() else cb)
        except Exception:
            pass

    def _after_submit(self) -> tuple[str, str]:
        ok = False
        for _ in range(8):
            short_pause(1.0, 1.5)
            text = self.page.evaluate("() => [...document.querySelectorAll('dialog[open],[role=dialog]')].map(d => d.innerText).join(' ')")
            if re.search(r"application (was )?sent|your application was sent|applied", text or "", re.I):
                ok = True
                break
            if self.page.locator(".artdeco-inline-feedback--success").filter(has_text=re.compile("applied", re.I)).count():
                ok = True
                break
        self._close_modal(discard=False)
        return ("applied", "easy apply") if ok else ("needs_review", "submitted, confirmation not detected")

    def _abandon(self) -> None:
        """Close the dialog, unless it is being left open for you."""
        if not self.handed_off(self.page):
            self._close_modal(discard=True)

    def _close_modal(self, discard: bool) -> None:
        try:
            for _ in range(3):
                dismiss = self.page.get_by_role("button", name=re.compile(r"^(dismiss|close)$", re.I))
                vis = [dismiss.nth(i) for i in range(dismiss.count()) if dismiss.nth(i).is_visible()]
                if not vis:
                    break
                vis[-1].click()
                short_pause(0.6, 1.0)
                follow_up = find_button(self.page, re.compile(r"^(discard|done|not now)$" if discard else r"^(done|not now)$", re.I))
                if follow_up is not None:
                    follow_up.click()
                    short_pause(0.5, 0.8)
        except Exception:
            pass

    # ------------------------------------------------------------- external
    def _external(self, btn, job: Job) -> tuple[str, str, str]:
        try:
            with self.page.context.expect_page(timeout=12000) as new_page:
                safe_click(btn)
                short_pause(1.5, 2.0)
                cont = find_button(self.page, re.compile(r"^continue( to apply)?$", re.I))
                if cont is not None:
                    safe_click(cont)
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

    # ------------------------------------------------------------- helpers
    def _apply_button(self):
        classic = self.page.locator(".jobs-apply-button--top-card button, button.jobs-apply-button, .jobs-s-apply button")
        for i in range(min(classic.count(), 4)):
            el = classic.nth(i)
            if el.is_visible() and el.is_enabled():
                return el
        for role in ("button", "link"):
            loc = self.page.get_by_role(role, name=APPLY_NAME)
            for i in range(min(loc.count(), 6)):
                el = loc.nth(i)
                try:
                    if el.is_visible() and el.is_enabled():
                        return el
                except Exception:
                    continue
        return None
