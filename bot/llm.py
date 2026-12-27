"""Claude-backed answers for questions the rule engine can't handle."""
from __future__ import annotations

import json

from .utils import log

SYSTEM = """You fill in job application forms on behalf of a candidate.

Rules:
- Use only facts from the candidate profile. Never invent employers, degrees,
  certifications, skills or years of experience the profile does not support.
- For a question about years with a skill not in the profile, answer with the
  profile's default_skill_years unless a closely related listed skill clearly applies.
- For select / radio / checkbox_group fields, `value` must be copied exactly from
  that field's options. For checkbox_group, join several options with " | ".
- For number fields give digits only. For yes/no questions answer "Yes" or "No".
- For free-text questions (cover letter, "why this role"), write 2-4 sentences,
  first person, specific to the job description, no placeholders.
- If the honest answer cannot be determined from the profile, set confidence "low"
  and give your best truthful guess (or an empty string).
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "value": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "low"]},
                },
                "required": ["id", "value", "confidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["answers"],
    "additionalProperties": False,
}


class LLM:
    def __init__(self, cfg):
        self.enabled = bool(cfg.get("llm.enabled", True))
        self.model = cfg.get("llm.model", "claude-opus-5-5")
        self.effort = cfg.get("llm.effort", "low")
        self.use_fallbacks = bool(cfg.get("llm.use_fallbacks", True))
        self.client = None
        if self.enabled:
            try:
                import anthropic

                self.client = anthropic.Anthropic()
            except Exception as exc:  # missing package or credentials
                log.warning("Claude disabled (%s). Only rule-based answers will be used.", exc)
                self.enabled = False

    def answer_fields(self, profile: dict, job_text: str, fields: list[dict]) -> dict[str, tuple[str, str]]:
        """fields: [{id, label, type, options, required}] -> {id: (value, confidence)}"""
        if not self.enabled or not fields:
            return {}
        prompt = (
            "<candidate_profile>\n"
            + json.dumps(profile, indent=1, default=str)
            + "\n</candidate_profile>\n\n<job>\n"
            + (job_text or "")[:12000]
            + "\n</job>\n\n<fields>\n"
            + json.dumps(fields, indent=1)
            + "\n</fields>\n\nAnswer every field."
        )
        kwargs = dict(
            model=self.model,
            max_tokens=16000,
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        )
        try:
            if self.use_fallbacks:
                resp = self.client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
                )
            else:
                resp = self.client.messages.create(**kwargs)
        except Exception as exc:
            log.warning("Claude request failed: %s", exc)
            return {}

        if resp.stop_reason == "refusal":
            log.warning("Claude declined to answer these fields.")
            return {}
        text = "".join(b.text for b in resp.content if b.type == "text")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            log.warning("Claude returned unparseable output.")
            return {}
        return {a["id"]: (a["value"], a["confidence"]) for a in data.get("answers", [])}
