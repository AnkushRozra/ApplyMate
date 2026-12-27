"""Generic form reading and filling, shared by LinkedIn, Naukri and company sites."""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from typing import Any

from playwright.sync_api import Frame, Page
from playwright.sync_api import TimeoutError as PWTimeout

from .utils import ask_user, log, norm, short_pause

_counter = itertools.count(1)

# Reads every fillable control under `root` (or the whole document), tags each
# with data-jb-id so Python can find it again, and works out a human label.
EXTRACT_JS = r"""
([rootSel, prefix]) => {
  const root = rootSel ? document.querySelector(rootSel) : document;
  if (!root) return [];
  const txt = s => (s || '').replace(/\s+/g, ' ').trim();
  const dedupe = t => { const h = Math.floor(t.length / 2);
    if (t.length > 8 && t.slice(0, h).trim() === t.slice(h).trim()) return t.slice(0, h).trim(); return t; };
  const visible = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return (r.width > 0 || r.height > 0) && s.visibility !== 'hidden' && s.display !== 'none'; };
  const byId = id => { try { return document.getElementById(id); } catch (e) { return null; } };
  const ownText = node => { const c = node.cloneNode(true);
    c.querySelectorAll('input,select,textarea,option,button,script,style').forEach(n => n.remove());
    return txt(c.innerText || c.textContent); };
  const labelOf = el => {
    let t = '';
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = ownText(l); }
    if (!t && el.getAttribute('aria-labelledby'))
      t = txt(el.getAttribute('aria-labelledby').split(/\s+/).map(i => { const n = byId(i); return n ? n.innerText : ''; }).join(' '));
    if (!t) t = txt(el.getAttribute('aria-label'));
    if (!t) { const l = el.closest('label'); if (l) t = ownText(l); }
    if (!t) { const fs = el.closest('fieldset'); const lg = fs && fs.querySelector('legend'); if (lg) t = txt(lg.innerText); }
    if (!t) t = txt(el.getAttribute('placeholder'));
    if (!t) { let p = el.parentElement;
      for (let i = 0; i < 4 && p && !t; i++) { t = ownText(p).slice(0, 250); p = p.parentElement; } }
    if (!t) t = txt(el.name);
    return dedupe(t);
  };
  const groupLabel = (el, members, opts) => {
    const strip = t => { let r = ' ' + t + ' '; for (const o of (opts || [])) if (o) r = r.split(o).join(' '); return txt(r); };
    const fs = el.closest('fieldset'); const lg = fs && fs.querySelector('legend');
    if (lg && strip(txt(lg.innerText))) return dedupe(txt(lg.innerText));
    const lb = el.closest('[role=radiogroup],[role=group]');
    if (lb && lb.getAttribute('aria-labelledby')) { const n = byId(lb.getAttribute('aria-labelledby').split(' ')[0]); if (n && strip(txt(n.innerText))) return dedupe(txt(n.innerText)); }
    if (lb && lb.getAttribute('aria-label') && strip(txt(lb.getAttribute('aria-label')))) return dedupe(txt(lb.getAttribute('aria-label')));
    let p = el.parentElement;
    while (p && !members.every(m => p.contains(m))) p = p.parentElement;
    for (let i = 0; i < 4 && p; i++) {
      const c = p.cloneNode(true);
      c.querySelectorAll('input,option,select,textarea,button').forEach(n => n.remove());
      // option labels are not the question; drop them, keep other labels
      const t = strip(txt(c.innerText || c.textContent)).replace(/this field is required/ig, '').trim();
      if (t) return dedupe(t.slice(0, 300));
      p = p.parentElement;
    }
    return txt(el.name);
  };
  const optionLabel = el => {
    let t = '';
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = txt(l.innerText); }
    if (!t) { const l = el.closest('label'); if (l) t = txt(l.innerText); }
    if (!t) t = txt(el.getAttribute('aria-label'));
    if (!t && el.nextElementSibling) t = txt(el.nextElementSibling.innerText);
    return dedupe(t || el.value);
  };
  // Text right next to one option: climb from the input while the ancestor
  // holds no other option of the same group.
  const ownSlotText = (el, members) => {
    let node = el, best = '';
    for (let i = 0; i < 5 && node.parentElement; i++) {
      const p = node.parentElement;
      if (members.some(m => m !== el && p.contains(m))) break;
      node = p;
      const t = ownText(node);
      if (t) { best = t; break; }
    }
    return dedupe(best);
  };
  // Several ways to name each option; use the first way that gives every
  // option a different, short name. Text shared by all options is the question.
  const groupNames = (members) => {
    const ways = [
      optionLabel,
      el => ownSlotText(el, members),
      el => txt(el.getAttribute('aria-label')),
      el => (el.nextElementSibling ? txt(el.nextElementSibling.innerText) : ''),
      el => txt(el.value),
    ];
    const table = ways.map(w => members.map(m => { try { return w(m) || ''; } catch (e) { return ''; } }));
    let shared = '';
    for (const row of table)
      if (members.length > 1 && row[0] && row.every(v => v === row[0]) && row[0].length > 3) { shared = row[0]; break; }
    const clean = v => shared ? txt(v.split(shared).join(' ')) : v;
    for (const raw of table) {
      const row = raw.map(clean);
      if (row.every(v => v && v.length <= 120) && new Set(row).size === row.length) return { opts: row, shared };
    }
    return { opts: table[0].map((v, i) => clean(v) || txt(members[i].value) || `Option ${i + 1}`), shared };
  };
  const isRequired = (el, label) => el.required || el.getAttribute('aria-required') === 'true' || /\*\s*$|\(required\)/i.test(label || '');

  const out = []; const groups = {}; let n = 0;
  const els = root.querySelectorAll('input, select, textarea, [contenteditable="true"]');
  for (const el of els) {
    if (el.closest('[aria-hidden="true"]') && el.type !== 'file') continue;
    const tag = el.tagName.toLowerCase();
    let type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase()
             : tag === 'select' ? 'select' : tag === 'textarea' ? 'textarea' : 'text';
    if (['hidden', 'submit', 'button', 'image', 'reset', 'password', 'search'].includes(type)) continue;
    if (el.disabled || el.readOnly) continue;
    const isChoice = type === 'radio' || type === 'checkbox';
    if (type !== 'file' && !isChoice && !visible(el)) continue;
    if (isChoice && !visible(el)) {
      const lab = el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (!(lab && visible(lab)) && !(el.closest('label') && visible(el.closest('label')))) continue;
    }
    if (tag === 'input' && (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-autocomplete') === 'list')) type = 'typeahead';
    if (el.isContentEditable && tag !== 'input' && tag !== 'textarea') type = 'contenteditable';

    const id = `${prefix}-${n++}`;
    el.setAttribute('data-jb-id', id);
    if (isChoice) {
      const key = (el.name || el.id || id) + '|' + type;
      (groups[key] = groups[key] || { type, members: [] }).members.push(el);
      continue;
    }
    const label = labelOf(el);
    let options = [], value = el.value || '';
    if (type === 'select') {
      options = [...el.options].map(o => txt(o.text));
      value = el.selectedIndex >= 0 && el.value ? txt(el.options[el.selectedIndex].text) : '';
      if (/^(select|choose|please select|--)/i.test(value)) value = '';
    }
    if (type === 'contenteditable') value = txt(el.innerText);
    out.push({ id, type, label, required: isRequired(el, label), options, option_ids: [], value,
               accept: el.getAttribute('accept') || '' });
  }
  for (const key in groups) {
    const g = groups[key]; const first = g.members[0];
    const opts = g.members.map(optionLabel);
    if (g.type === 'checkbox' && g.members.length === 1) {
      const label = labelOf(first) || opts[0];
      out.push({ id: first.getAttribute('data-jb-id'), type: 'checkbox', label, required: isRequired(first, label),
                 options: [], option_ids: [], value: first.checked ? 'Yes' : '' });
      continue;
    }
    const names = g.members.length > 1 ? groupNames(g.members) : { opts, shared: '' };
    const around = groupLabel(first, g.members, names.opts);
    // the required '*' often sits right after the question text; look for it once the question is removed
    const rest = names.shared ? txt(around.split(names.shared).join(' ')) : '';
    const star = /\*\s*$/.test(around) || /(^|\s)\*(\s|$)/.test(rest);
    const label = names.shared ? names.shared + (star && !/\*\s*$/.test(names.shared) ? '*' : '') : around;
    const checked = g.members.map((m, i) => m.checked ? names.opts[i] : null).filter(Boolean);
    out.push({ id: first.getAttribute('data-jb-id'), type: g.type === 'radio' ? 'radio' : 'checkbox_group',
               label, required: g.members.some(m => m.required) || isRequired(first, label),
               options: names.opts, option_ids: g.members.map(m => m.getAttribute('data-jb-id')), value: checked.join(' | ') });
  }
  return out;
}
"""


@dataclass
class Field:
    id: str
    type: str
    label: str
    required: bool
    options: list[str]
    option_ids: list[str]
    value: str
    accept: str = ""
    frame: Any = field(default=None, repr=False)


def extract_fields(frame: Page | Frame, root_selector: str | None = None) -> list[Field]:
    prefix = f"jb{next(_counter)}"
    try:
        raw = frame.evaluate(EXTRACT_JS, [root_selector, prefix])
    except Exception as exc:
        log.debug("extract failed in frame: %s", exc)
        return []
    return [Field(frame=frame, **r) for r in raw]


def _loc(f: Field, jb_id: str | None = None):
    return f.frame.locator(f'[data-jb-id="{jb_id or f.id}"]').first


def fill_field(f: Field, value: str, cfg) -> bool:
    try:
        if f.type in ("text", "email", "tel", "url", "number", "textarea", "date", "month"):
            loc = _loc(f)
            loc.fill("")
            loc.fill(str(value))
        elif f.type == "contenteditable":
            loc = _loc(f)
            loc.click()
            loc.press("Control+A")
            loc.type(str(value), delay=20)
        elif f.type == "typeahead":
            loc = _loc(f)
            loc.fill("")
            loc.type(str(value), delay=60)
            short_pause(1.2, 2.0)
            page = f.frame.page if hasattr(f.frame, "page") else f.frame
            opt = page.locator('[role="option"], [role="listbox"] li, .basic-typeahead__selectable').first
            if opt.count() and opt.is_visible():
                opt.click()
            else:
                loc.press("ArrowDown")
                loc.press("Enter")
        elif f.type == "select":
            _loc(f).select_option(label=value)
        elif f.type in ("radio", "checkbox_group"):
            wanted = [v.strip() for v in str(value).split(" | ")] if f.type == "checkbox_group" else [value]
            for opt_label, opt_id in zip(f.options, f.option_ids):
                if opt_label in wanted:
                    _check(f, opt_id)
        elif f.type == "checkbox":
            loc = _loc(f)
            want = value == "Yes"
            if loc.is_checked() != want:
                _check(f, f.id, uncheck=not want)
        elif f.type == "file":
            _loc(f).set_input_files(str(value))
        else:
            _loc(f).fill(str(value))
        short_pause(0.2, 0.6)
        return True
    except Exception as exc:
        log.warning("  Could not fill %r (%s): %s", f.label[:60], f.type, str(exc).splitlines()[0])
        return False


def _check(f: Field, jb_id: str, uncheck: bool = False) -> None:
    loc = _loc(f, jb_id)
    try:
        loc.uncheck(timeout=3000) if uncheck else loc.check(timeout=3000)
        return
    except Exception:
        pass
    # Styled controls hide the input; click its label instead.
    el_id = loc.get_attribute("id")
    if el_id:
        lab = f.frame.locator(f'label[for="{el_id}"]').first
        if lab.count():
            lab.click()
            return
    loc.click(force=True)


def resume_for(f: Field, cfg) -> str | None:
    label = norm(f.label)
    cover = cfg.path("profile.cover_letter_path")
    if re.search(r"cover", label):
        return str(cover) if cover and cover.exists() else None
    return str(cfg.path("profile.resume_path"))


def fill_form(scopes, engine, job_text: str, cfg, upload_files: bool = True) -> list[Field]:
    """Fill every field found in `scopes` ([(frame, root_selector), ...]).

    Returns required fields that are still empty after filling.
    """
    fields: list[Field] = []
    for frame, root in scopes:
        fields.extend(extract_fields(frame, root))
    if not fields:
        return []

    todo = [f for f in fields if f.type != "file" and not (f.value and f.value.strip())]
    answers = engine.answer(todo, job_text) if todo else {}
    for f in todo:
        if f.id in answers:
            log.info("  %-55s -> %s", (f.label or f.type)[:55], str(answers[f.id])[:60])
            fill_field(f, answers[f.id], cfg)

    if upload_files:
        for f in fields:
            if f.type == "file" and not f.value:
                path = resume_for(f, cfg)
                if path:
                    log.info("  Uploading %s", path)
                    fill_field(f, path, cfg)

    unanswered = [
        f for f in todo
        if f.required and f.id not in answers and f.type != "file"
    ]
    return unanswered


def wait_for_human(cfg, message: str) -> bool:
    """Ask the user to do something in the browser. True if they did it."""
    reply = ask_user(cfg, message + "\nPress Enter when done, or type 's' to skip this job.")
    return reply is not None and reply.lower() != "s"


def learn_from_human(engine, fields: list[Field]) -> None:
    """After the user filled fields by hand, remember their answers."""
    wanted = {norm(f.label) for f in fields if f.label}
    frames = {id(f.frame): f.frame for f in fields}
    for frame in frames.values():
        for nf in extract_fields(frame):
            if norm(nf.label) in wanted and nf.value:
                engine.remember(nf, nf.value)


# Only challenges a person must solve count. The invisible reCAPTCHA v3 /
# "protected by reCAPTCHA" badge that many career sites load does not.
CAPTCHA_JS = r"""
() => {
  const shown = (el, minW = 30, minH = 30) => {
    const r = el.getBoundingClientRect(), st = getComputedStyle(el);
    return r.width >= minW && r.height >= minH && st.visibility !== "hidden" && st.display !== "none" && +st.opacity !== 0;
  };
  for (const f of document.querySelectorAll("iframe")) {
    const src = f.src || "";
    if (/recaptcha\/(api2|enterprise)\/anchor/.test(src) && !/size=invisible/.test(src) && shown(f, 150, 50)) return "recaptcha";
    if (/recaptcha\/(api2|enterprise)\/bframe/.test(src) && shown(f, 200, 200)) return "recaptcha challenge";
    if (/hcaptcha\.com/.test(src) && !/size=invisible/.test(src) && shown(f, 150, 50)) return "hcaptcha";
    if (/challenges\.cloudflare\.com/.test(src) && shown(f, 150, 50)) return "turnstile";
  }
  for (const el of document.querySelectorAll('#captcha, img[src*="captcha" i], input[name*="captcha" i], input[id*="captcha" i]')) {
    if (shown(el, 20, 15)) return "image captcha";
  }
  return "";
}
"""


def has_captcha(page: Page) -> bool:
    try:
        kind = page.evaluate(CAPTCHA_JS)
    except Exception:
        return False
    if kind:
        log.info("  CAPTCHA found (%s)", kind)
    return bool(kind)


def has_password_field(page: Page) -> bool:
    for frame in page.frames:
        try:
            loc = frame.locator('input[type="password"]')
            for i in range(loc.count()):
                if loc.nth(i).is_visible():
                    return True
        except Exception:
            continue
    return False


def find_button(scope, pattern: re.Pattern) -> Any | None:
    """First visible button/link whose text matches."""
    for role in ("button", "link"):
        try:
            loc = scope.get_by_role(role, name=pattern)
            for i in range(min(loc.count(), 6)):
                el = loc.nth(i)
                if el.is_visible() and el.is_enabled():
                    return el
        except Exception:
            continue
    try:
        loc = scope.locator('input[type="submit"], input[type="button"]')
        for i in range(min(loc.count(), 6)):
            el = loc.nth(i)
            if el.is_visible() and pattern.search(el.get_attribute("value") or ""):
                return el
    except Exception:
        pass
    return None


def safe_click(loc, timeout: int = 8000) -> bool:
    try:
        loc.scroll_into_view_if_needed(timeout=timeout)
        loc.click(timeout=timeout)
        return True
    except PWTimeout:
        try:
            loc.click(force=True, timeout=timeout)
            return True
        except Exception:
            return False
    except Exception:
        return False
