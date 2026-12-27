"""App-wide settings shared by all profiles (currently: the Claude API key).

Stored in .app_settings.json next to main.py (git-ignored). The key is passed
to each bot run as ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / ".app_settings.json"


def load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save(data: dict) -> None:
    FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def claude_key() -> str:
    return (load().get("anthropic_api_key") or "").strip()


def set_claude_key(key: str) -> None:
    data = load()
    if key:
        data["anthropic_api_key"] = key.strip()
    else:
        data.pop("anthropic_api_key", None)
    save(data)


def claude_status() -> dict:
    key = claude_key()
    if key:
        return {"connected": True, "source": "dashboard", "masked": key[:10] + "…" + key[-4:]}
    if os.environ.get("ANTHROPIC_API_KEY"):
        return {"connected": True, "source": "environment", "masked": ""}
    if (Path.home() / ".config" / "anthropic").exists():
        return {"connected": True, "source": "ant sign-in", "masked": ""}
    return {"connected": False, "source": "", "masked": ""}


def run_env() -> dict:
    """Environment for a bot run."""
    env = dict(os.environ)
    key = claude_key()
    if key:
        env["ANTHROPIC_API_KEY"] = key
    return env


def test_claude(key: str | None = None) -> tuple[bool, str]:
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        models = client.models.list(limit=1)
        _ = list(models.data)
        return True, "Connected to Claude."
    except Exception as exc:  # auth errors, network, missing credentials
        msg = str(exc).splitlines()[0][:200]
        if "401" in msg or "authentication" in msg.lower():
            msg = "The key was rejected. Check it in the Claude Console and paste it again."
        return False, msg
