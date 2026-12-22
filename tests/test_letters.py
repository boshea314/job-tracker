"""Letter tools, tested on made-up facts (examples/) and a made-up angle and letter (fixtures/)."""

import json
from pathlib import Path

import pytest

from jobapp.letters.angle import check_angle, parse_angle, to_markdown
from jobapp.letters.check import check_letter
from jobapp.letters.facts import EXAMPLES, load_facts, stock_sentences, usable
from jobapp.letters.pdf import build_pdf, pdf_name
from jobapp.profile import full_name

FIXTURES = Path(__file__).parent / "fixtures"
FACTS = load_facts(EXAMPLES / "facts.yaml")
STOCK = stock_sentences(EXAMPLES / "stock_sentences.yaml")
ANGLE = (FIXTURES / "angle.md").read_text(encoding="utf-8")
LETTER = json.loads((FIXTURES / "letter.json").read_text(encoding="utf-8"))
NAME = "Alex Example"


def test_angle_parses_passes_and_round_trips():
    angle = parse_angle(ANGLE)
    assert check_angle(angle, FACTS)[0] == []
    assert len(angle.stories) == 2
    assert parse_angle(to_markdown(angle)) == angle


def test_angle_reads_corrections():
    assert parse_angle(ANGLE.rstrip() + " Swap the stories").corrections == "Swap the stories"


def test_angle_rejects_bad_number_and_missing_story():
    text = ANGLE.replace("27%", "47%").replace("Story 2", "Skip")
    fails = " ".join(check_angle(parse_angle(text), FACTS)[0])
    assert "47%" in fails and "Story 2" in fails


def test_angle_hook_quote_must_be_in_posting():
    angle = parse_angle(ANGLE)
    assert check_angle(angle, FACTS, "We need you to find the signal in messy data.")[0] == []
    assert "HOOK quotes" in check_angle(angle, FACTS, "A normal job.")[0][0]


def letter(text="I keep the numbers honest here. ", n=45):
    return [text * n]


def test_example_letter_passes():
    used = [FACTS["prospecting"], FACTS["predictive_reports"]]
    r = check_letter(LETTER["paragraphs"], used, STOCK)
    assert r.fails == [] and r.ready, r.fails


def test_stock_sentence_counts_as_used():
    used = [FACTS["prospecting"], FACTS["predictive_reports"]]
    body = LETTER["paragraphs"][:-1] + [LETTER["paragraphs"][-1] + " " + STOCK[0]]
    r = check_letter(body, used, STOCK)
    assert r.fails and all("already used" in f for f in r.fails)


def test_number_must_belong_to_a_story_in_the_letter():
    body = letter()
    body[0] += "Outreach rose 27%."
    assert check_letter(body, [FACTS["prospecting"]], []).fails == []
    assert "27%" in check_letter(body, [FACTS["scheduling_app"]], []).fails[0]


@pytest.mark.parametrize("bad", ["I leveraged SQL.", "I’m excited for the opportunity.",
                                 "I built it — fast.", "Why me?", "It was 31% faster."])
def test_banned_content_fails(bad):
    assert check_letter([letter()[0] + bad], [], []).fails


def test_short_letter_asks_instead_of_failing():
    r = check_letter(["Too short."], [], [])
    assert r.needs_detail and not r.fails and not r.ready


def test_unconfirmed_and_restricted_facts_are_hidden():
    assert "pacing" not in usable(FACTS) and "clinic" not in usable(FACTS)
    assert "clinic" in usable(FACTS, "healthcare")
    assert check_letter(letter(), [FACTS["pacing"]], []).fails


def test_missing_personal_facts_stop_instead_of_using_examples(tmp_path):
    with pytest.raises(FileNotFoundError, match="examples/facts.yaml"):
        load_facts(tmp_path / "facts.yaml")


def test_pdf_is_one_page_with_readable_text(tmp_path):
    from pypdf import PdfReader
    out = build_pdf("Example Health", LETTER["salutation"], LETTER["paragraphs"], tmp_path,
                    name=NAME)
    assert out.name == "Example Health Cover Letter - Alex Example.pdf"
    text = PdfReader(out).pages[0].extract_text()
    assert len(PdfReader(out).pages) == 1 and "27%" in text and NAME in text
    assert pdf_name("A/B: Co.", NAME) == "A B Co Cover Letter - Alex Example.pdf"


def test_overlong_letter_is_refused(tmp_path):
    with pytest.raises(ValueError):
        build_pdf("X", "Hi,", ["word " * 1500], tmp_path, name=NAME)


def test_signer_name_comes_from_profile():
    assert full_name({"name": {"first": "Alex", "last": "Example"}}) == NAME
    with pytest.raises(ValueError):
        full_name({"name": {"first": "", "last": ""}})
