"""Write an angle and a letter with Claude, check each in code, and retry once on failure.

POSTING is untrusted: it goes to Claude inside tags, marked as data. Whatever comes back is
checked against the user's facts before anyone sees it, and nothing in it can choose a
file, link or recipient.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .angle import NO_HOOK, Angle, Row, check_angle, to_markdown
from .check import Report, check_letter
from .claude import Backend
from .draft import Draft
from .facts import Fact, usable

PROMPTS = Path(__file__).parent / "prompts"
BRANCHES = ("healthcare", "operations", "other")


def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


ANGLE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "company", "contact", "branch", "key_terms", "themes", "hook",
                 "through_line"],
    "properties": {
        "title": {"type": ["string", "null"]},
        "company": {"type": ["string", "null"]},
        "contact": {"type": ["string", "null"]},
        "branch": {"type": "string", "enum": list(BRANCHES)},
        "key_terms": {"type": "array", "items": {"type": "string"}},
        "themes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["theme", "example", "role", "fact_ids", "use_as"],
                "properties": {
                    "theme": {"type": "string"},
                    "example": {"type": "string"},
                    "role": {"type": "string"},
                    "fact_ids": {"type": "array", "items": {"type": "string"}},
                    "use_as": {"type": "string", "enum": ["Story 1", "Story 2", "Skip"]},
                },
            },
        },
        "hook": {"type": "string"},
        "through_line": {"type": "string"},
    },
}

LETTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["salutation", "paragraphs", "fact_ids", "confirm", "questions"],
    "properties": {
        "salutation": {"type": "string"},
        "paragraphs": {"type": "array", "items": {"type": "string"}},
        "fact_ids": {"type": "array", "items": {"type": "string"}},
        "confirm": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"}},
    },
}


def _block(tag: str, text: str) -> str:
    """Wrap text in a tag it can't close early."""
    safe = re.sub(fr"</?\s*{tag}\s*>", "", text or "", flags=re.I)
    return f"<{tag}>\n{safe.strip()}\n</{tag}>"


def facts_json(facts: dict[str, Fact]) -> str:
    rows = [{"id": f.id, "kind": f.kind, "where": f.where, "text": f.text,
             "numbers": list(f.numbers), "only_for": f.only_for} for f in facts.values()]
    return json.dumps(rows, ensure_ascii=False, indent=1)


# ---------- angle ----------

@dataclass
class AngleResult:
    angle: Angle
    details: dict[str, Any]
    fails: list[str] = field(default_factory=list)
    warns: list[str] = field(default_factory=list)


def angle_from_reply(reply: dict[str, Any], company: str, role: str | None) -> tuple[Angle, dict]:
    rows = [Row(t["theme"].strip(), t["example"].strip(), t["role"].strip(), t["use_as"],
                [str(i) for i in t.get("fact_ids", [])]) for t in reply.get("themes", [])]
    angle = Angle(title=(reply.get("title") or role or "Role").strip(),
                  company=(reply.get("company") or company).strip(), rows=rows,
                  hook=(reply.get("hook") or NO_HOOK).strip(),
                  through_line=(reply.get("through_line") or "").strip())
    details = {"contact": reply.get("contact"), "branch": reply.get("branch", "other"),
               "key_terms": list(reply.get("key_terms", []))[:8]}
    if details["branch"] not in BRANCHES:
        details["branch"] = "other"
    return angle, details


def check_angle_facts(angle: Angle, facts: dict[str, Fact], branch: str) -> list[str]:
    """Every fact an example uses must be approved and allowed for this kind of job."""
    allowed = usable(facts, branch)
    fails = []
    for i, r in enumerate(angle.rows, 1):
        if r.use_as != "Skip" and not r.fact_ids:
            fails.append(f"story in row {i} names no fact ids")
        for fid in r.fact_ids:
            if fid not in allowed:
                fails.append(f"row {i} uses {fid!r}, which isn't an approved fact for a "
                             f"{branch} role")
    return fails


def write_angle(backend: Backend, posting: str, facts: dict[str, Fact], *, company: str,
                role: str | None = None) -> AngleResult:
    ok_facts = {k: f for k, f in facts.items() if f.status == "ok"}
    if not ok_facts:
        raise ValueError("You have no approved facts yet. Add them in Settings > Facts.")
    if not (posting or "").strip():
        raise ValueError("Paste the job posting first.")
    base = "\n\n".join([
        f"The applicant's tracker lists this job as: {role or 'unknown role'} at {company}.",
        "FACTS (a fact with only_for set may be used only when branch equals it):",
        _block("facts", facts_json(ok_facts)),
        "POSTING:",
        _block("posting", posting),
    ])
    result = None
    message = base
    for attempt in range(2):
        reply = backend.ask(prompt("positioning"), message, ANGLE_SCHEMA)
        angle, details = angle_from_reply(reply, company, role)
        fails, warns = check_angle(angle, usable(facts, details["branch"]), posting)
        fails += check_angle_facts(angle, facts, details["branch"])
        result = AngleResult(angle, details, fails, warns)
        if not fails or attempt == 1:
            break
        message = base + "\n\n" + _block("problems", (
            "Your previous answer failed these checks. Return a corrected answer.\n- "
            + "\n- ".join(fails) + "\n\nPrevious answer:\n" + json.dumps(reply)))
    return result


# ---------- letter ----------

@dataclass
class LetterResult:
    draft: Draft
    report: Report


def check_draft(draft: Draft, facts: dict[str, Fact], branch: str, used: list[str],
                terms: list[str] = ()) -> Report:
    allowed = usable(facts, branch)
    facts_used = [allowed[i] for i in draft.fact_ids if i in allowed]
    report = check_letter(draft.paragraphs, facts_used, used, list(terms))
    report.fails += [f"uses {i!r}, which isn't an approved fact for this job"
                     for i in draft.fact_ids if i not in allowed]
    if not draft.salutation.strip():
        report.fails.append("no greeting")
    return report


def write_letter(backend: Backend, angle: Angle, details: dict[str, Any],
                 facts: dict[str, Fact], used: list[str], *, note: str | None = None,
                 previous: Draft | None = None) -> LetterResult:
    branch = details.get("branch", "other")
    terms = details.get("key_terms", [])
    parts = [
        "ANGLE:", _block("angle", to_markdown(angle)),
        "FACTS:", _block("facts", facts_json(usable(facts, branch))),
        "RULES:", _block("rules", prompt("rules")),
        "USED:", _block("used", "\n".join(used) or "(none)"),
    ]
    if details.get("contact"):
        parts.append(f"Named contact from the posting: {details['contact']}")
    if terms:
        parts.append("Posting key terms: " + ", ".join(terms))
    if note and previous:
        parts += ["NOTE:", _block("note", note),
                  "DRAFT:", _block("draft", "\n\n".join([previous.salutation,
                                                         *previous.paragraphs]))]
    base = "\n\n".join(parts)
    message, result = base, None
    for attempt in range(2):
        reply = backend.ask(prompt("writer"), message, LETTER_SCHEMA)
        draft = Draft(salutation=reply.get("salutation", "").strip(),
                      paragraphs=[p.strip() for p in reply.get("paragraphs", []) if p.strip()],
                      fact_ids=[str(i) for i in reply.get("fact_ids", [])],
                      confirm=list(reply.get("confirm", [])),
                      questions=list(reply.get("questions", [])))
        report = check_draft(draft, facts, branch, used, terms)
        result = LetterResult(draft, report)
        if not report.fails or attempt == 1:
            break
        message = base + "\n\n" + _block("problems", (
            "Your previous letter failed these checks. Fix them and change nothing else.\n- "
            + "\n- ".join(report.fails) + "\n\nPrevious letter:\n" + json.dumps(reply)))
    return result
