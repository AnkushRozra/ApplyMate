"""Decides what to type into each form field.

Order: your custom_answers -> profile rules -> answers learned earlier
(data/answers.json) -> Claude API (if enabled) -> ask you (interactive mode).

Questions nobody could answer are written to data/questions.json. They show
up on the dashboard, where you answer them yourself or ask Claude Code to
(see CLAUDE.md); the answer goes into data/answers.json for the next run.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from .llm import LLM
from .utils import best_option, log, norm, yes_no

CHOICE_TYPES = {"select", "radio", "checkbox_group"}


class AnswerEngine:
    def __init__(self, cfg):
        self.cfg = cfg
        self.p = cfg.profile
        self.llm = LLM(cfg)
        self.cache_path: Path = cfg.path("paths.answer_cache", "data/answers.json")
        self.cache: dict[str, str] = {}
        if self.cache_path and self.cache_path.exists():
            try:
                self.cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self.cache = {}
        self.questions_path: Path = self.cache_path.parent / "questions.json"
        self.custom = [
            (re.compile(c["match"], re.I), str(c["answer"]))
            for c in cfg.get("custom_answers", []) or []
            if c.get("match")
        ]
        self.rules = self._build_rules()

    # ------------------------------------------------------------------ cache
    @staticmethod
    def _cache_key(field) -> str:
        opts = "|".join(sorted(norm(o) for o in field.options)) if field.options else ""
        return f"{norm(field.label)}##{field.type}##{opts}"

    def remember(self, field, value: str) -> None:
        if not value or not field.label:
            return
        key = self._cache_key(field)
        self.cache[key] = value
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, indent=1, ensure_ascii=False), encoding="utf-8")
        qs = self._read_questions()
        if qs.pop(key, None) is not None:
            self._write_questions(qs)

    # -------------------------------------------------- unanswered questions
    def _read_questions(self) -> dict:
        try:
            return json.loads(self.questions_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_questions(self, qs: dict) -> None:
        self.questions_path.parent.mkdir(parents=True, exist_ok=True)
        self.questions_path.write_text(json.dumps(qs, indent=1, ensure_ascii=False), encoding="utf-8")

    NOISE = re.compile(
        r"^(rec-form_)?[\w-]*\d{6,}[\w-]*$"          # machine ids instead of a label
        r"|otp|one.time (password|code)|verification code"   # never filled by the bot
        r"|^\(?\+\d+\)? ?loading|^loading"                  # country-code dropdown text
        r"|^(search|type|start typing)\b.*|press enter|^[a-z]{2}$"  # search boxes, language pickers
        r"|twitter|other website|preferred name"
        r"|newsletter|marketing|future (job )?opportunit|contact me about|talent (pool|community)"
        r"|create an? .*account|add a free .*account"
        r"|agree|consent|terms|privacy", re.I)

    def is_noise(self, f) -> bool:
        """Fields not worth asking a person about: unlabeled inputs, OTP boxes,
        search boxes, opt-ins. Optional ones of these are just left empty."""
        label = norm(f.label)
        if f.type == "checkbox" and re.search(r"agree|consent|terms|privacy|newsletter|opportunit|account|contact me", label):
            return True
        if re.search(r"otp|one.time (password|code)|verification code", label):
            return True
        return not f.required and bool(self.NOISE.search(label))

    def record_unanswered(self, fields, job_text: str) -> None:
        """Queue questions for the dashboard / Claude Code to answer."""
        fields = [f for f in fields if f.label and f.type != "file" and not self.is_noise(f)]
        if not fields:
            return
        qs = self._read_questions()
        now = dt.datetime.now().isoformat(timespec="seconds")
        head = " | ".join(line.split(":", 1)[-1].strip() for line in job_text.splitlines()[:2])
        for f in fields:
            q = qs.setdefault(self._cache_key(f), {
                "question": f.label.strip(), "type": f.type, "options": list(f.options or []),
                "required": bool(f.required), "first_seen": now, "times": 0, "jobs": [],
                "example_job": job_text[:1500],
            })
            q["times"] += 1
            q["last_seen"] = now
            if head and head not in q["jobs"]:
                q["jobs"] = (q["jobs"] + [head])[-5:]
        self._write_questions(qs)

    # ------------------------------------------------------------------ rules
    def _build_rules(self):
        p = self.p
        full_name = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        eeo = p.get("eeo", {}) or {}
        notice = int(p.get("notice_period_days", 30) or 0)

        def notice_answer(field):
            if field.type == "number":
                return str(notice)
            if field.options:
                return self._closest_notice_option(notice, field.options)
            return f"{notice} days"

        def ctc(key):
            def answer(f):
                raw = str(p.get(key, "")).replace(",", "")
                if not raw.replace(".", "").isdigit():
                    return raw
                amount = float(raw)
                label = norm(f.label)
                if re.search(r"lakh|lac\b|lpa", label):
                    amount /= 100000
                elif re.search(r"\bmonth", label):
                    amount /= 12
                elif re.search(r"\bk\b|thousand|'000", label):
                    amount /= 1000
                return f"{amount:.2f}".rstrip("0").rstrip(".")
            return answer

        R = [
            (r"\bfirst\s*name|given name", lambda f: p.get("first_name")),
            (r"last\s*name|surname|family name", lambda f: p.get("last_name")),
            (r"middle name", lambda f: ""),
            (r"full\s*name|^name$|your name|candidate name", lambda f: full_name),
            (r"e-?mail", lambda f: p.get("email")),
            (r"country code|phone.*(code|prefix)", lambda f: p.get("phone_country_code")),
            (r"phone|mobile|contact (no|number)", lambda f: p.get("phone")),
            (r"linkedin", lambda f: p.get("linkedin_url")),
            (r"github", lambda f: p.get("github_url")),
            (r"portfolio|personal (web)?site|^website", lambda f: p.get("portfolio_url")),
            # yes/no "can you join right away": only if the notice period is short
            (r"start immediately|join immediately|immediate(ly)? (join|start|availab)|immediate joiner|available to (start|join) (immediately|right away)|join (within|in) (a week|7 days|15 days)",
             lambda f: yes_no(notice <= 15)),
            (r"notice period|how soon can you join|earliest (start|joining)", notice_answer),
            (r"(expected|desired) (annual |yearly )?(ctc|salary|compensation|pay)|salary expec", ctc("expected_ctc")),
            (r"current (annual |yearly |base )?(ctc|salary|compensation|pay)|present (ctc|salary)", ctc("current_ctc")),
            (r"sponsor", lambda f: yes_no(bool(p.get("requires_sponsorship")))),
            (r"authori[sz]ed to work|legally (eligible|authori[sz]ed|allowed)|right to work|work permit|eligible to work",
             lambda f: yes_no(bool(p.get("work_authorized", True)))),
            (r"relocat", lambda f: yes_no(bool(p.get("willing_to_relocate")))),
            (r"commut|on-?site|hybrid|work from (the )?office|office location", lambda f: yes_no(bool(p.get("comfortable_onsite", True)))),
            (r"\bgender\b|\bsex\b", lambda f: eeo.get("gender", "Decline")),
            (r"\brace\b|ethnic", lambda f: eeo.get("ethnicity", "Decline")),
            (r"veteran", lambda f: eeo.get("veteran", "Decline")),
            (r"disabilit", lambda f: eeo.get("disability", "Decline")),
            (r"current (company|employer|organi[sz]ation)|present employer|most recent (company|employer)", lambda f: p.get("current_company")),
            (r"current (or most recent )?(job )?(title|designation|role|position)|most recent (job )?title", lambda f: p.get("current_title")),
            (r"graduat\w* year|year of (passing|graduation)", lambda f: str(p.get("graduation_year", ""))),
            (r"university|college|school|institut", lambda f: p.get("university")),
            (r"highest (level of )?(education|qualification)|education level|degree", lambda f: p.get("highest_education") if f.options else p.get("degree")),
            (r"\bcity\b|current location|^location$|where are you (currently )?(based|located)", lambda f: p.get("city")),
            (r"^state\b|state ?/ ?province|province|^region$", lambda f: p.get("state")),
            (r"zip|postal|pin ?code", lambda f: p.get("postal_code")),
            (r"\bcountry\b", lambda f: p.get("country")),
            (r"address", lambda f: p.get("address") or f"{p.get('city', '')}, {p.get('state', '')}"),
            (r"(years|yrs).*(experience|exp)|(experience|exp).*(years|yrs)|how (much|long).*experience", self._experience_answer),
        ]
        return [(re.compile(rx, re.I), fn) for rx, fn in R]

    def _experience_answer(self, field):
        label = norm(field.label)
        skills = {k.lower(): v for k, v in (self.p.get("skills_experience") or {}).items()}
        total = self.p.get("total_experience_years", 0)
        found = re.findall(r"\b(?:with|in|using|on)\s+([a-z0-9#+./ -]+)", label)
        topic = found[-1] if found else ""
        topic = re.sub(r"\b(experience|technolog(y|ies)|skills?|do you have|have you)\b", " ", topic).strip()
        generic = not topic or re.fullmatch(r"(the )?(total|overall|relevant|professional|work|industry|it|software)?", topic)
        if generic or re.search(r"total|overall|professional|in (the )?industry", label):
            years = total
        else:
            years = None
            for skill, yrs in skills.items():
                if re.search(rf"(?<![a-z]){re.escape(skill)}(?![a-z])", topic):
                    years = yrs
                    break
            if years is None:
                return None  # let Claude judge related skills; it falls back to default_skill_years
        return str(int(years) if float(years).is_integer() else years)

    @staticmethod
    def _closest_notice_option(days: int, options: list[str]) -> str | None:
        best, best_diff = None, 10**9
        for o in options:
            n = norm(o)
            if "immediate" in n:
                val = 0
            else:
                m = re.search(r"(\d+)\s*(day|week|month)", n)
                if not m:
                    continue
                val = int(m.group(1)) * {"day": 1, "week": 7, "month": 30}[m.group(2)]
            if "less" in n or "within" in n or "upto" in n or "up to" in n:
                diff = 0 if days <= val else days - val + 1000
            elif "more" in n or "+" in n or "above" in n:
                diff = 0 if days > val else val - days + 1000
            else:
                # Round up to the first option that covers the notice period,
                # so the answer never understates it (45 days -> "2 Months").
                diff = val - days if val >= days else days - val + 500
            if diff < best_diff:
                best, best_diff = o, diff
        return best

    def _consent(self, field) -> str | None:
        if field.type != "checkbox":
            return None
        label = norm(field.label)
        if re.search(r"follow|newsletter|marketing|job alerts|subscribe|talent (community|network)|sms|whatsapp", label):
            return "No"
        if re.search(r"agree|consent|acknowledge|confirm|certify|terms|privacy|accurate|true and correct", label):
            return "Yes" if self.cfg.get("behavior.auto_accept_consent", False) else None
        return None

    # ------------------------------------------------------------------ main
    def _finalize(self, field, value):
        """Coerce a candidate value to something the field accepts, or None."""
        if value is None:
            return None
        value = str(value).strip()
        if field.type in CHOICE_TYPES:
            if field.type == "checkbox_group":
                picks = [best_option(v, field.options) for v in re.split(r"\s*\|\s*|,\s*", value) if v]
                picks = [x for x in picks if x]
                return " | ".join(picks) if picks else None
            return best_option(value, field.options)
        if field.type == "checkbox":
            n = norm(value)
            return "Yes" if n in {"yes", "true", "1", "y"} else "No"
        if field.type == "number":
            m = re.search(r"\d+(\.\d+)?", value)
            return m.group(0) if m else None
        return value

    def answer(self, fields, job_text: str) -> dict[str, str]:
        """Returns {field.id: value}. Fields left out could not be answered."""
        out: dict[str, str] = {}
        pending = []
        for f in fields:
            if f.type == "file":
                continue
            value = None
            for rx, ans in self.custom:
                if rx.search(f.label or ""):
                    value = self._finalize(f, ans)
                    break
            if value is None:
                value = self._finalize(f, self._consent(f))
            if value is None and f.type != "checkbox":
                for rx, fn in self.rules:
                    if rx.search(f.label or ""):
                        value = self._finalize(f, fn(f))
                        break
            if value is None:
                cached = self.cache.get(self._cache_key(f))
                value = self._finalize(f, cached)
            if value is None or value == "" and f.required:
                pending.append(f)
            else:
                out[f.id] = value

        if pending:
            ask = [
                {"id": f.id, "label": f.label, "type": f.type, "options": f.options, "required": f.required}
                for f in pending
                if not (f.type == "checkbox" and re.search(r"agree|consent|terms|privacy", norm(f.label)))
            ]
            llm_answers = self.llm.answer_fields(self._profile_for_llm(), job_text, ask)
            for f in pending:
                if f.id not in llm_answers:
                    continue
                raw, conf = llm_answers[f.id]
                value = self._finalize(f, raw)
                if value in (None, ""):
                    continue
                if conf == "low" and f.required:
                    log.info("  Low-confidence answer for %r: %r", f.label, value)
                out[f.id] = value
                if conf == "high" and f.type not in {"textarea"}:
                    self.remember(f, value)
        self.record_unanswered([f for f in pending if f.id not in out], job_text)
        return out

    def _profile_for_llm(self) -> dict:
        p = dict(self.p)
        p.pop("resume_path", None)
        p.pop("cover_letter_path", None)
        return p
