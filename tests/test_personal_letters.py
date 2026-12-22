"""Checks against the user's real handoffs in personal/. Skipped when they aren't there.

Nothing personal is written in this file: it reads everything from personal/ at run time.
"""

import json
import re

import pytest

from jobapp.letters.angle import check_angle, parse_angle, to_markdown
from jobapp.letters.check import check_letter
from jobapp.letters.facts import PERSONAL, load_facts, stock_sentences
from jobapp.letters.pdf import build_pdf
from jobapp.profile import PROFILE, full_name, load_profile

EDITOR, PARSER = PERSONAL / "cover-letter-editor.md", PERSONAL / "cover-letter-parser.md"
pytestmark = pytest.mark.skipif(
    not all(p.exists() for p in (EDITOR, PARSER, PERSONAL / "facts.yaml")),
    reason="personal/ handoffs and facts are not on this machine")


@pytest.fixture(scope="module")
def handoffs():
    editor = EDITOR.read_text(encoding="utf-8")
    parser = PARSER.read_text(encoding="utf-8")
    angles = re.findall(r"### Run \d+:.*?\n\n(.*?MY CORRECTIONS:)", parser, re.S)
    angles += [b for b in re.findall(r"```text\n(.*?)```", editor, re.S)
               if "| # | Theme" in b and "MY CORRECTIONS:" in b]
    example = json.loads(re.search(r"```json\n(\{.*?\n\})\n```", editor.split("## 10.")[1],
                                   re.S)[1])
    return angles, example


def test_every_real_angle_parses_and_passes(handoffs):
    angles, _ = handoffs
    facts = load_facts()
    assert len(angles) >= 6
    for text in angles:
        angle = parse_angle(text)
        assert check_angle(angle, facts)[0] == []
        assert len(angle.stories) == 2
        assert parse_angle(to_markdown(angle)) == angle


def test_saved_example_letter_is_caught_for_stock_sentences(handoffs):
    _, example = handoffs
    facts = load_facts()
    used = [facts[i] for i in ("prospecting", "predictive_reports", "name_matching")]
    r = check_letter(example["paragraphs"], used, stock_sentences())
    assert r.fails and all("already used" in f for f in r.fails)


@pytest.mark.skipif(not PROFILE.exists(), reason="no local profile")
def test_real_letter_pdf_is_signed_with_profile_name(handoffs, tmp_path):
    from pypdf import PdfReader
    _, example = handoffs
    name = full_name(load_profile())
    out = build_pdf("Company", example["salutation"], example["paragraphs"], tmp_path, name=name)
    assert out.name.endswith(f" - {name}.pdf") and len(PdfReader(out).pages) == 1
