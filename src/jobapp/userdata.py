"""Each user's profile, facts and used sentences, stored in their database.

They travel with the database, so a user on two machines sees the same ones. The old YAML
files (config/profile.local.yaml, personal/facts.yaml, personal/stock_sentences.yaml) can be
imported once.
"""

import json
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .letters.facts import Fact, load_facts, stock_sentences
from .models import FactRow, Profile, StockSentence

FACT_KINDS = ("proof", "support")
FACT_STATUSES = ("ok", "confirm")
ONLY_FOR = (None, "healthcare", "operations")


# ---------- profile ----------

def get_profile(session: Session) -> dict[str, Any]:
    row = session.get(Profile, 1)
    return json.loads(row.data) if row else {}


def save_profile(session: Session, data: dict[str, Any]) -> None:
    row = session.get(Profile, 1) or Profile(id=1)
    row.data = json.dumps(data, ensure_ascii=False)
    session.add(row)


def import_profile_yaml(session: Session, path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} isn't a profile: expected keys and values.")
    save_profile(session, data)
    return data


# ---------- facts ----------

def _to_fact(row: FactRow) -> Fact:
    return Fact(id=row.id, kind=row.kind, status=row.status, where=row.source, text=row.text,
                numbers=tuple(json.loads(row.numbers or "[]")), only_for=row.only_for,
                note=row.note, question=row.question)


def get_facts(session: Session) -> dict[str, Fact]:
    rows = session.scalars(select(FactRow).order_by(FactRow.position, FactRow.id))
    return {r.id: _to_fact(r) for r in rows}


def validate_fact(f: Fact) -> list[str]:
    problems = []
    if not f.id.strip():
        problems.append("every fact needs an id")
    if f.kind not in FACT_KINDS:
        problems.append(f"{f.id}: kind must be one of {', '.join(FACT_KINDS)}")
    if f.status not in FACT_STATUSES:
        problems.append(f"{f.id}: status must be one of {', '.join(FACT_STATUSES)}")
    if f.only_for not in ONLY_FOR:
        problems.append(f"{f.id}: only_for must be blank, healthcare or operations")
    if not f.text.strip() or not f.where.strip():
        problems.append(f"{f.id}: needs both text and where")
    if f.status == "confirm" and not (f.question or "").strip():
        problems.append(f"{f.id}: a fact to confirm needs a question")
    for n in f.numbers:
        if n not in f.text:
            problems.append(f"{f.id}: number {n} isn't in its text")
    return problems


def save_facts(session: Session, facts: list[Fact]) -> None:
    """Replace all facts. Raises ValueError, changing nothing, if any is invalid."""
    problems = [p for f in facts for p in validate_fact(f)]
    ids = [f.id for f in facts]
    if len(set(ids)) != len(ids):
        problems.append("two facts share an id")
    if problems:
        raise ValueError("; ".join(problems))
    session.execute(delete(FactRow))
    for pos, f in enumerate(facts):
        session.add(FactRow(id=f.id, position=pos, kind=f.kind, status=f.status, source=f.where,
                            text=f.text, numbers=json.dumps(list(f.numbers)),
                            only_for=f.only_for, note=f.note, question=f.question))


def import_facts_yaml(session: Session, path: Path) -> int:
    facts = list(load_facts(path).values())
    save_facts(session, facts)
    return len(facts)


# ---------- used sentences ----------

def get_stock_sentences(session: Session) -> list[str]:
    return list(session.scalars(select(StockSentence.text).order_by(StockSentence.id)))


def save_stock_sentences(session: Session, sentences: list[str]) -> None:
    session.execute(delete(StockSentence))
    for s in (s.strip() for s in sentences):
        if s:
            session.add(StockSentence(text=s))


def import_stock_sentences_yaml(session: Session, path: Path) -> int:
    sentences = stock_sentences(path)
    save_stock_sentences(session, sentences)
    return len(sentences)
