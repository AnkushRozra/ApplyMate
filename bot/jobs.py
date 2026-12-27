from __future__ import annotations

import re
from dataclasses import dataclass

from .utils import norm


@dataclass
class Job:
    platform: str
    job_id: str
    title: str = ""
    company: str = ""
    location: str = ""
    url: str = ""
    description: str = ""
    experience: str = ""      # e.g. "3-6 Yrs" from a Naukri card

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.job_id}"

    def context(self) -> str:
        return f"Title: {self.title}\nCompany: {self.company}\nLocation: {self.location}\n\n{self.description}"

    def fields(self) -> dict:
        return {"title": self.title, "company": self.company, "location": self.location, "url": self.url}


def title_filter(cfg, job: Job) -> str | None:
    """Reason to skip based on title/company, or None to keep."""
    title, company = norm(job.title), norm(job.company)
    include = [norm(x) for x in cfg.get("filters.title_include_any", []) or []]
    if include and not any(k in title for k in include):
        return "title not in include list"
    for k in cfg.get("filters.title_exclude_any", []) or []:
        if norm(k) in title:
            return f"title contains '{k}'"
    for c in cfg.get("filters.company_blacklist", []) or []:
        if norm(c) and norm(c) in company:
            return f"company '{c}' blacklisted"
    return None


def location_filter(cfg, job: Job) -> str | None:
    """Skip jobs outside search.locations. Unknown locations are kept."""
    wanted = [norm(x) for x in cfg.get("search.locations", []) or [] if str(x).strip()]
    where = norm(job.location)
    if not wanted or not where:
        return None
    if "remote" in wanted and "remote" in where:
        return None
    for w in wanted:
        if w != "remote" and w in where:
            return None
    # Mohali is often listed under its district name (SAS Nagar)
    if "mohali" in wanted and re.search(r"sas nagar|sahibzada ajit singh", where):
        return None
    return f"location '{job.location[:40]}' not in your locations"


_YRS = r"(?:years?|yrs?)"
_RANGE = re.compile(r"(\d{1,2}(?:\.\d)?)\s*(?:-|–|—|to)\s*(\d{1,2}(?:\.\d)?)\s*\+?\s*" + _YRS)
_PLUS = re.compile(r"(\d{1,2})\s*\+\s*" + _YRS)
_MIN = re.compile(r"(?:minimum|min\.?|at ?least)\s*(?:of\s*)?(\d{1,2})\s*\+?\s*" + _YRS)
_SINGLE = re.compile(r"(\d{1,2})\s*" + _YRS + r"\s*(?:of\s*)?(?:[\w./+-]+\s*){0,5}?(?:experience|exp\b)")


def required_experience(text: str, near_word: bool = True) -> tuple[float, float | None] | None:
    """(min, max) years a posting asks for, or None. max is None for "5+ years".
    In descriptions only numbers close to the word "experience" count."""
    t = (text or "").lower()
    found = []
    for rx, kind in ((_RANGE, "range"), (_MIN, "min"), (_PLUS, "min"), (_SINGLE, "min")):
        for m in rx.finditer(t):
            if near_word and rx in (_RANGE, _PLUS):
                window = t[max(0, m.start() - 80): m.end() + 80]
                if "experienc" not in window and "exp " not in window:
                    continue
            lo = float(m.group(1))
            hi = float(m.group(2)) if kind == "range" else None
            if lo > 30 or (hi is not None and (hi < lo or hi > 40)):
                continue
            found.append((m.start(), lo, hi))
    if not found:
        return None
    found.sort()
    _, lo, hi = found[0]          # the first requirement is usually the headline one
    return lo, hi


def experience_filter(cfg, job: Job) -> str | None:
    """Skip jobs asking for more experience than the profile has (with some slack),
    or clearly junior roles. Postings that state no range are kept."""
    have = cfg.get("profile.total_experience_years") or cfg.get("search.experience_years")
    try:
        have = float(have)
    except (TypeError, ValueError):
        return None
    slack = float(cfg.get("filters.experience_tolerance_years", 1) or 0)
    over = cfg.get("filters.experience_overqualified_years", 3)
    req = required_experience(job.experience, near_word=False) if job.experience else None
    req = req or required_experience(job.description)
    if not req:
        return None
    lo, hi = req
    shown = f"{lo:g}-{hi:g}" if hi is not None else f"{lo:g}+"
    if lo > have + slack:
        return f"asks for {shown} years (you have {have:g})"
    if hi is not None and over is not None and hi + float(over) < have:
        return f"junior role: {shown} years (you have {have:g})"
    return None


def description_filter(cfg, job: Job) -> str | None:
    desc = norm(job.description)
    for k in cfg.get("filters.description_exclude_any", []) or []:
        if norm(k) in desc:
            return f"description contains '{k}'"
    return None
