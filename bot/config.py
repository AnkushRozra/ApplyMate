from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


class Config:
    """Thin wrapper over the YAML dict with dotted-key access."""

    def __init__(self, data: dict, base_dir: Path):
        self.data = data
        self.base_dir = base_dir
        # Set at runtime by the CLI
        self.dry_run = False

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return default if node is None else node

    def path(self, dotted: str, default: str = "") -> Path | None:
        value = self.get(dotted, default)
        if not value:
            return None
        p = Path(value)
        return p if p.is_absolute() else (self.base_dir / p).resolve()

    @property
    def profile(self) -> dict:
        return self.data.get("profile", {}) or {}

    @property
    def interactive(self) -> bool:
        return bool(self.get("behavior.interactive", True)) and not bool(
            self.get("behavior.headless", False)
        )


def load_config(path: str | Path, require_resume: bool = True) -> Config:
    path = Path(path).resolve()
    if not path.exists():
        raise SystemExit(
            f"Config not found: {path}\nCopy config.example.yaml to config.yaml and fill it in."
        )
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    cfg = Config(data, path.parent)

    if require_resume:
        resume = cfg.path("profile.resume_path")
        if not resume or not resume.exists():
            raise SystemExit(f"Resume not found at {resume}. Set profile.resume_path in config.yaml.")
    return cfg
