"""The user's own details, from config/profile.local.yaml (gitignored)."""

from pathlib import Path
from typing import Any

import yaml

PROFILE = Path(__file__).resolve().parents[2] / "config" / "profile.local.yaml"


def load_profile(path: Path = PROFILE) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(
            f"{path} is missing. Copy config/profile.example.yaml to it and fill it in.")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def full_name(profile: dict[str, Any]) -> str:
    """The name to sign letters with."""
    name = profile.get("name") or {}
    full = " ".join(p.strip() for p in (name.get("first", ""), name.get("last", "")) if p)
    if not full:
        raise ValueError("Set name.first and name.last in config/profile.local.yaml.")
    return full
