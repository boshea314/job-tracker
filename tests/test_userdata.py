"""Profile, facts and used sentences stored in the user's database."""

from dataclasses import replace

import pytest
from sqlalchemy.orm import Session

from jobapp.db import get_engine
from jobapp.letters.facts import EXAMPLES, load_facts, usable
from jobapp.profile import full_name
from jobapp.userdata import (get_facts, get_profile, get_stock_sentences, import_facts_yaml,
                             import_profile_yaml, import_stock_sentences_yaml, save_facts,
                             save_profile)


@pytest.fixture
def engine(tmp_path):
    return get_engine(f"sqlite:///{(tmp_path / 'u.db').as_posix()}")


def test_profile_round_trips_and_survives_restart(engine, tmp_path):
    with Session(engine) as s, s.begin():
        save_profile(s, {"name": {"first": "Alex", "last": "Example"}, "city": "Springfield"})
    engine.dispose()
    with Session(get_engine(f"sqlite:///{(tmp_path / 'u.db').as_posix()}")) as s:
        assert full_name(get_profile(s)) == "Alex Example"


def test_empty_profile_is_empty(engine):
    with Session(engine) as s:
        assert get_profile(s) == {}


def test_profile_yaml_imports(engine, tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text("name: {first: Alex, last: Example}\nemail: alex@example.com\n")
    with Session(engine) as s, s.begin():
        import_profile_yaml(s, path)
    with Session(engine) as s:
        assert get_profile(s)["email"] == "alex@example.com"


def test_example_facts_import_keeps_order_and_rules(engine):
    with Session(engine) as s, s.begin():
        assert import_facts_yaml(s, EXAMPLES / "facts.yaml") == 7
    with Session(engine) as s:
        facts = get_facts(s)
    assert facts == load_facts(EXAMPLES / "facts.yaml")
    assert list(facts) == list(load_facts(EXAMPLES / "facts.yaml"))
    assert "clinic" not in usable(facts) and "pacing" not in usable(facts)


@pytest.mark.parametrize("change,message", [
    (dict(kind="headline"), "kind"),
    (dict(status="maybe"), "status"),
    (dict(only_for="finance"), "only_for"),
    (dict(text=""), "text"),
    (dict(numbers=("99%",)), "99%"),
    (dict(status="confirm", question=None), "question"),
])
def test_invalid_facts_change_nothing(engine, change, message):
    with Session(engine) as s, s.begin():
        import_facts_yaml(s, EXAMPLES / "facts.yaml")
    with Session(engine) as s:
        facts = list(get_facts(s).values())
    facts[0] = replace(facts[0], **change)
    with pytest.raises(ValueError, match=message), Session(engine) as s, s.begin():
        save_facts(s, facts)
    with Session(engine) as s:
        assert len(get_facts(s)) == 7


def test_duplicate_fact_ids_are_refused(engine):
    f = list(load_facts(EXAMPLES / "facts.yaml").values())
    with pytest.raises(ValueError, match="share an id"), Session(engine) as s:
        save_facts(s, [f[0], f[0]])


def test_stock_sentences_import(engine):
    with Session(engine) as s, s.begin():
        assert import_stock_sentences_yaml(s, EXAMPLES / "stock_sentences.yaml") == 2
    with Session(engine) as s:
        assert get_stock_sentences(s)[0].startswith("Thank you")
