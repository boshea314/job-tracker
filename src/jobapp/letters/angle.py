"""The positioning angle: 3-4 themes, two stories, hook and through-line.

Reads and writes the markdown format from the Cover Letter Parser chat, so an angle made
in Claude can be pasted straight into the app.
"""

import re
from dataclasses import dataclass, field

from .facts import Fact

HEADER = ["#", "Theme (JD's words)", "Best example from my work", "Role", "Use as"]
NO_HOOK = "none found"
NUMBER = re.compile(r"\d[\d,.]*\+?%?")


@dataclass
class Row:
    theme: str
    example: str
    role: str
    use_as: str
    fact_ids: list[str] = field(default_factory=list)  # empty for pasted angles


@dataclass
class Angle:
    title: str
    company: str
    rows: list[Row]
    hook: str
    through_line: str
    corrections: str = ""

    @property
    def stories(self) -> list[Row]:
        return sorted((r for r in self.rows if r.use_as != "Skip"), key=lambda r: r.use_as)


def parse_angle(text: str) -> Angle:
    lines = [ln.strip() for ln in text.strip().splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("```")]
    if not lines or " at " not in lines[0]:
        raise ValueError("First line must be '<Job title> at <Company>'.")
    title, company = lines[0].lstrip("# ").rsplit(" at ", 1)
    cells = [[c.strip() for c in ln.strip("|").split("|")] for ln in lines if ln.startswith("|")]
    if not cells or [c.replace("’", "'") for c in cells[0]] != HEADER:
        raise ValueError(f"The table needs these columns: {', '.join(HEADER)}")
    rows = []
    for c in cells[1:]:
        if all(set(x) <= set(":- ") for x in c):
            continue
        if len(c) != 5:
            raise ValueError(f"Table row has {len(c)} cells, needs 5: {' | '.join(c)}")
        rows.append(Row(c[1], c[2], c[3], c[4]))
    tail = "\n".join(ln for ln in lines[1:] if not ln.startswith("|"))
    found = re.search(r"HOOK:(.*?)\nTHROUGH-LINE:(.*?)\nMY CORRECTIONS:(.*)", tail, re.S)
    if not found:
        raise ValueError("Needs HOOK, THROUGH-LINE and MY CORRECTIONS lines after the table.")
    hook, through, corrections = (g.strip() for g in found.groups())
    return Angle(title.strip(), company.strip(), rows, hook, through, corrections)


def to_markdown(a: Angle) -> str:
    table = ["| " + " | ".join(HEADER) + " |", "|" + "---|" * 5]
    table += [f"| {i} | {r.theme} | {r.example} | {r.role} | {r.use_as} |"
              for i, r in enumerate(a.rows, 1)]
    return "\n".join([f"{a.title} at {a.company}", "", *table, "", f"HOOK: {a.hook}",
                      f"THROUGH-LINE: {a.through_line}", f"MY CORRECTIONS: {a.corrections}".rstrip()])


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def check_angle(a: Angle, facts: dict[str, Fact], posting: str = "") -> tuple[list[str], list[str]]:
    """Return (fails, warns)."""
    fails, warns = [], []
    if not 3 <= len(a.rows) <= 4:
        fails.append(f"{len(a.rows)} themes (needs 3 or 4)")
    uses = sorted(r.use_as for r in a.rows if r.use_as != "Skip")
    if uses != ["Story 1", "Story 2"]:
        fails.append("needs exactly one Story 1 and one Story 2, the rest Skip")
    allowed = {n for f in facts.values() if f.status == "ok" for n in f.numbers}
    posting_words = set(_words(posting))
    for i, r in enumerate(a.rows, 1):
        if len(r.theme.split()) >= 15:
            fails.append(f"theme {i} is 15 words or longer")
        if len(r.example.split()) >= 35:
            fails.append(f"example {i} is 35 words or longer")
        if any("\n" in x or "|" in x for x in (r.theme, r.example, r.role)):
            fails.append(f"row {i} has a line break or | in a cell")
        for n in (m.rstrip(".,") for m in NUMBER.findall(r.example)):
            if n not in allowed:
                fails.append(f"example {i} has a number that isn't in facts.yaml: {n}")
        for fid in r.fact_ids:
            if fid not in facts or facts[fid].status != "ok":
                fails.append(f"example {i} uses {fid!r}, which isn't an approved fact")
        if len(r.fact_ids) > 1 and re.search(r"\bthen\b", r.example, re.I):
            warns.append(f"example {i} joins separate facts with 'then'")
        if posting_words:
            long_words = [w for w in _words(r.theme) if len(w) > 3]
            missing = [w for w in long_words if w not in posting_words]
            if len(missing) > len(long_words) / 2:
                warns.append(f"theme {i} may not be the posting's own words: {r.theme!r}")
    if not a.hook:
        fails.append(f"HOOK is empty (write '{NO_HOOK}' if there isn't one)")
    elif posting and a.hook.lower() != NO_HOOK:
        for q in re.findall(r"[\"“](.+?)[\"”]", a.hook):
            if " ".join(_words(q)) not in " ".join(_words(posting)):
                fails.append(f"HOOK quotes something the posting doesn't say: {q!r}")
    return fails, warns
