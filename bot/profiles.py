"""Profiles: one folder per person/role under profiles/.

profiles/<id>/
    config.yaml        settings + candidate profile
    resume.pdf
    data/jobs.db       this profile's job history
    data/answers.json  answers learned for this profile
    logs/
    (Chrome sign-in lives in ~/.jobbot/<id>, see browser_dir)

Every path in config.yaml is relative to its own folder, so profiles never
share data and can run at the same time.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROFILES_DIR = ROOT / "profiles"
EXAMPLE = ROOT / "config.example.yaml"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

# A run refuses to start while any of these is empty, so the bot never has to
# guess facts like salary or notice period.
IMPORTANT_FIELDS = ["first_name", "email", "phone", "total_experience_years",
                    "notice_period_days", "current_ctc", "expected_ctc"]


def missing_fields(profile: dict) -> list[str]:
    return [
        f for f in IMPORTANT_FIELDS
        if profile.get(f) in (None, "") or str(profile.get(f)).upper().startswith("FILL")
        or (f == "email" and profile.get(f) == "you@example.com")
    ]


def validate_id(pid: str) -> str:
    pid = (pid or "").strip().lower()
    if not ID_RE.match(pid):
        raise ValueError("Profile name: lowercase letters, digits, - or _, up to 40 characters.")
    return pid


def config_path(pid: str, base: Path = PROFILES_DIR) -> Path:
    return base / validate_id(pid) / "config.yaml"


def read_config(path: Path) -> dict:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def list_profiles(base: Path = PROFILES_DIR) -> list[dict]:
    out = []
    if not base.exists():
        return out
    for d in sorted(base.iterdir()):
        cfg_file = d / "config.yaml"
        if d.is_dir() and cfg_file.exists() and ID_RE.match(d.name):
            data = read_config(cfg_file)
            out.append({"id": d.name, "label": data.get("label") or d.name, "path": str(cfg_file)})
    return out


SHORT_HOME = Path.home() / ".jobbot"
MAX_BROWSER_PATH = 100   # Chrome's own files add ~70 chars; Windows stops at 260


def browser_dir(configured: Path) -> Path:
    """Where Chrome keeps this profile's LinkedIn/Naukri sign-in.

    The default (profiles/<id>/.browser_profile) lives at ~/.jobbot/<id>,
    outside the project, so the sign-in survives moving or copying the
    project folder, and the path stays short enough for Chrome on Windows.
    A custom paths.browser_profile is used as given, unless it is too long.
    """
    configured = configured.resolve()
    if configured.name == ".browser_profile" and configured.parent.parent.name == "profiles":
        pid = configured.parent.name
        if ID_RE.match(pid):
            return SHORT_HOME / pid
    if len(str(configured)) <= MAX_BROWSER_PATH:
        return configured
    tag = hashlib.sha1(str(configured).lower().encode()).hexdigest()[:8]
    return SHORT_HOME / f"{configured.parent.name[:30]}-{tag}"


def delete_profile(pid: str, base: Path = PROFILES_DIR) -> Path:
    """Move the profile folder to profiles/.trash/ (recoverable, not wiped).

    To restore, move it back out of .trash and rename it. To free the space,
    delete the .trash folder yourself.
    """
    import datetime as dt

    pid = validate_id(pid)
    folder = base / pid
    if not (folder / "config.yaml").exists():
        raise ValueError(f"Profile '{pid}' not found.")
    trash = base / ".trash"
    trash.mkdir(parents=True, exist_ok=True)
    stamp = f"{dt.datetime.now():%Y%m%d-%H%M%S}"
    target = trash / f"{pid}-{stamp}"
    short = browser_dir(folder / ".browser_profile")
    folder.rename(target)
    if short.exists() and SHORT_HOME in short.parents:
        (SHORT_HOME / ".trash").mkdir(parents=True, exist_ok=True)
        short.rename(SHORT_HOME / ".trash" / f"{short.name}-{stamp}")
    return target


def create_profile(pid: str, label: str = "", copy_from: str | None = None, base: Path = PROFILES_DIR) -> Path:
    pid = validate_id(pid)
    folder = base / pid
    if (folder / "config.yaml").exists():
        raise ValueError(f"Profile '{pid}' already exists.")
    folder.mkdir(parents=True, exist_ok=True)
    source = config_path(copy_from, base) if copy_from else EXAMPLE
    if not source.exists():
        raise ValueError(f"Profile '{copy_from}' not found.")
    text = source.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^label:.*\n", "", text)
    text = f'label: "{(label or pid).replace(chr(34), "")}"\n' + text
    (folder / "config.yaml").write_text(text, encoding="utf-8")
    return folder / "config.yaml"
