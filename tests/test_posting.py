"""Fetching postings, tested on made-up feed answers, never live sites."""

import json
from pathlib import Path

import pytest

from jobapp.letters.posting import PostingError, feed_url, fetch_posting, html_to_text

FEEDS = Path(__file__).parent / "fixtures" / "postings"
GH = "https://job-boards.greenhouse.io/examplehealth/jobs/1234567?gh_src=abc"
LV = "https://jobs.lever.co/examplefreight/0f6a1b2c-3d4e-4f50-8a9b-0c1d2e3f4a5b/apply"
AB = "https://jobs.ashbyhq.com/exampleco/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee/application"


def feed(name):
    data = json.loads((FEEDS / f"{name}.json").read_text(encoding="utf-8"))
    asked = []

    def get(url):
        asked.append(url)
        return data
    return get, asked


@pytest.mark.parametrize("link,expected", [
    (GH, "https://boards-api.greenhouse.io/v1/boards/examplehealth/jobs/1234567"),
    ("https://boards.greenhouse.io/examplehealth/jobs/1234567",
     "https://boards-api.greenhouse.io/v1/boards/examplehealth/jobs/1234567"),
    ("https://boards.greenhouse.io/embed/job_app?for=examplehealth&token=1234567",
     "https://boards-api.greenhouse.io/v1/boards/examplehealth/jobs/1234567"),
    (LV, "https://api.lever.co/v0/postings/examplefreight/0f6a1b2c-3d4e-4f50-8a9b-0c1d2e3f4a5b"),
    ("https://jobs.eu.lever.co/examplefreight/0f6a1b2c-3d4e-4f50-8a9b-0c1d2e3f4a5b",
     "https://api.eu.lever.co/v0/postings/examplefreight/0f6a1b2c-3d4e-4f50-8a9b-0c1d2e3f4a5b"),
    (AB, "https://api.ashbyhq.com/posting-api/job-board/exampleco"),
])
def test_feed_address_is_built_from_the_link(link, expected):
    assert feed_url(link)[1] == expected


@pytest.mark.parametrize("link,message", [
    ("https://example.myworkdayjobs.com/en-US/careers/job/123", "Workday"),
    ("https://www.linkedin.com/jobs/view/123", "LinkedIn"),
    ("https://job-boards.greenhouse.io.evil.example/x/jobs/1", "Greenhouse, Lever and Ashby"),
    ("https://evil.example/?u=https://jobs.lever.co/a/0f6a1b2c-3d4e", "Greenhouse, Lever"),
    ("https://job-boards.greenhouse.io/x/jobs/1;rm", "Greenhouse, Lever"),
    ("https://jobs.lever.co/../../admin/0f6a1b2c-3d4e-4f50", "Greenhouse, Lever"),
    ("file:///etc/passwd", "web link"),
    ("www.example.com/job", "web link"),
])
def test_unsupported_or_odd_links_are_refused(link, message):
    with pytest.raises(PostingError, match=message):
        feed_url(link)


def test_greenhouse_text_is_clean():
    get, asked = feed("greenhouse")
    p = fetch_posting(GH, get)
    assert (p.site, p.title, p.company) == ("Greenhouse", "Data Analyst", "Example Health")
    assert "- Spot problems early with forecasting" in p.text
    assert "<" not in p.text and "alert" not in p.text


def test_lever_joins_every_section():
    get, _ = feed("lever")
    p = fetch_posting(LV, get)
    assert p.title == "Operations Analyst" and p.company is None
    assert "warehouse network" in p.text and "- Model inventory needs" in p.text


def test_ashby_picks_the_right_job_from_the_board():
    get, _ = feed("ashby")
    p = fetch_posting(AB, get)
    assert p.title == "Business Analyst" and "Not this one" not in p.text


def test_ashby_missing_job_says_so():
    get, _ = feed("ashby")
    with pytest.raises(PostingError, match="no longer exists"):
        fetch_posting(AB.replace("aaaaaaaa", "99999999"), get)


def test_almost_empty_posting_asks_for_paste():
    with pytest.raises(PostingError, match="Paste"):
        fetch_posting(GH, lambda url: {"title": "x", "content": "&lt;p&gt;Hi&lt;/p&gt;"})


def test_html_to_text():
    assert html_to_text("<p>One&nbsp;two</p><ul><li>a</li><li>b</li></ul>") == "One two\n\n- a\n\n- b"


def test_structured_pay_is_added_to_the_text():
    from jobapp.letters.posting import pay_line
    assert pay_line("Greenhouse", {"pay_input_ranges": [{"min_cents": 10000000,
                                                          "max_cents": 14000000}]}) == \
        "Pay range: $100,000 - $140,000 per year"
    assert pay_line("Lever", {"salaryRange": {"min": 45, "max": 60, "interval": "per-hour-wage"}}
                    ).startswith("Pay range: $45 - $60")
    assert pay_line("Ashby", {"compensation": {"compensationTierSummary": "$120K – $150K"}}) == \
        "$120K – $150K"
    assert pay_line("Greenhouse", {"pay_input_ranges": []}) == ""
    get, asked = feed("greenhouse")
    fetch_posting(GH, get)
    assert asked[0].endswith("?pay_transparency=true")

