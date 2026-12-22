"""Rule checks on a letter, in code rather than by the model.

Started from check_letter.py in the cover letter editor handoff. Changes: a short letter asks
for a detail instead of failing (padding was the cause of the filler), a number must belong
to a fact used in this letter, and known stock sentences count as already used.
"""

import difflib
import re
from dataclasses import dataclass, field

from .angle import NUMBER
from .facts import Fact

MIN_WORDS, MAX_WORDS, MAX_PARAGRAPHS = 250, 350, 4
REPEAT_RATIO = 0.85
BANNED = [
    "excited to apply", "excited for the opportunity", "opportunity excites me",
    "writing to express my interest", "passionate", "leverag", "synerg", "spearhead",
    "delve", "tapestry",
]


@dataclass
class Report:
    words: int
    fails: list[str] = field(default_factory=list)
    warns: list[str] = field(default_factory=list)
    needs_detail: bool = False  # too short: ask the user, don't pad

    @property
    def ready(self) -> bool:
        return not self.fails and not self.needs_detail


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower())


def check_letter(paragraphs: list[str], facts_used: list[Fact], used_sentences: list[str],
                 terms: list[str] = ()) -> Report:
    body = " ".join(paragraphs)
    low = body.lower().replace("’", "'")
    r = Report(words=len(body.split()))
    if r.words < MIN_WORDS:
        r.needs_detail = True
    if r.words > MAX_WORDS:
        r.fails.append(f"{r.words} words (limit {MAX_WORDS})")
    if len(paragraphs) > MAX_PARAGRAPHS:
        r.fails.append(f"{len(paragraphs)} paragraphs (limit {MAX_PARAGRAPHS})")
    r.fails += [f"banned phrase: {b!r}" for b in BANNED if b in low]
    if re.search("[—–]", body):
        r.fails.append("em or en dash")
    if "?" in body:
        r.fails.append("question mark")

    allowed = {n for f in facts_used for n in f.numbers}
    for n in (m.rstrip(".,") for m in NUMBER.findall(body)):
        if n not in allowed:
            r.fails.append(f"number doesn't belong to a story in this letter: {n}")
    for f in facts_used:
        if f.status != "ok":
            r.fails.append(f"uses {f.id!r}, which the user hasn't confirmed")

    used = [_norm(s) for s in used_sentences]
    for s in sentences(body):
        mine = _norm(s)
        if any(difflib.SequenceMatcher(None, mine, u).ratio() >= REPEAT_RATIO for u in used):
            r.fails.append(f"already used in another letter: {s!r}")

    r.warns += [f"posting term not used: {t!r}" for t in terms if t.lower() not in low]
    for m in re.finditer(r"[\w\-'’ ]+, [\w\-'’ ]+, (?:and|or) [\w\-'’]+", body):
        r.warns.append(f"possible list of three: {m[0].strip()!r}")
    return r
