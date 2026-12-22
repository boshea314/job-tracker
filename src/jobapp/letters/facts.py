"""Load the approved facts.

The real facts are personal and live in `personal/` (gitignored). `examples/` holds made-up
ones for tests. The app never falls back to the examples: a letter built on them would be
an invented claim.
"""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PERSONAL = ROOT / "personal"
EXAMPLES = ROOT / "examples"


def _read(path: Path):
    if not path.exists():
        raise FileNotFoundError(
            f"{path} is missing. Copy examples/{path.name} to personal/ and fill in your own.")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Fact:
    id: str
    kind: str
    status: str
    where: str
    text: str
    numbers: tuple[str, ...] = field(default=())
    only_for: str | None = None
    note: str | None = None
    question: str | None = None


def load_facts(path: Path = PERSONAL / "facts.yaml") -> dict[str, Fact]:
    rows = _read(path)
    facts = [Fact(**{**r, "numbers": tuple(r.get("numbers", ()))}) for r in rows]
    if len({f.id for f in facts}) != len(facts):
        raise ValueError("facts.yaml has a repeated id")
    return {f.id: f for f in facts}


def usable(facts: dict[str, Fact], branch: str = "other") -> dict[str, Fact]:
    """Facts the model may see. branch is 'healthcare', 'operations' or 'other'."""
    return {k: f for k, f in facts.items()
            if f.status == "ok" and f.only_for in (None, branch)}


def stock_sentences(path: Path = PERSONAL / "stock_sentences.yaml") -> list[str]:
    return _read(path)
