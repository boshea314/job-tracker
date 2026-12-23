"""The job search: boards, the fit filter, duplicates, pasted links, the daily run.

Every board answer here is made up; nothing touches the network.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.db import get_engine
from jobapp.letters.posting import PostingError
from jobapp.models import QueueItem
from jobapp.search import daily
from jobapp.search.boards import Board, board_of, read_board, watchlist
from jobapp.search.filter import why_not
from jobapp.search.google import google_url
from jobapp.search.run import links_in, run_links, run_search
from jobapp.search.searches import (Options, Search, add_boards, get_options, get_searches,
                                    last_run, save_options, save_searches)
from jobapp.tracker import add_application

NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
DAY = timedelta(days=1)
LEAVE_OUT = ["intern", "internship", "director", "principal"]
NYC = Search("NYC", ["Data Analyst", "Operations Analyst"], ["New York", "NYC"], LEAVE_OUT, 3)
REMOTE = Search("Remote", ["Data Analyst"], ["Remote", "United States"], LEAVE_OUT, 3)
GH = "https://job-boards.greenhouse.io/examplehealth/jobs/"
LV = "https://jobs.lever.co/northwind/"
AB = "https://jobs.ashbyhq.com/contoso/"
U1, U2, U3 = ("11111111-1111-1111-1111-11111111111" + c for c in "123")


def gh_job(i, title, loc, age_days=1, pay=None):
    j = {"id": i, "title": title, "absolute_url": f"{GH}{i}", "company_name": "Example Health",
         "location": {"name": loc}, "first_published": (NOW - age_days * DAY).isoformat()}
    if pay:
        j["pay_input_ranges"] = [{"min_cents": pay[0] * 100, "max_cents": pay[1] * 100}]
    return j


BOARDS = {
    "greenhouse": {"jobs": [
        gh_job(1001, "Senior Data Analyst", "New York, NY", pay=(100000, 140000)),
        gh_job(1002, "Data Analyst Intern", "New York, NY"),
        gh_job(1003, "Director, Data Analyst Team", "New York, NY"),
        gh_job(1004, "Data Analyst", "London, UK"),
        gh_job(1005, "Data Analyst", "New York, NY", age_days=9),
        gh_job(1006, "Marketing Manager", "New York, NY"),
        gh_job(1007, "Data Analyst", "Remote - Canada"),
    ]},
    "lever": [
        {"id": U1, "text": "Data Analyst", "hostedUrl": f"{LV}{U1}", "workplaceType": "remote",
         "country": "US", "categories": {"location": "Remote"},
         "createdAt": int((NOW - DAY).timestamp() * 1000)},
        {"id": U2, "text": "Operations Analyst", "hostedUrl": f"{LV}{U2}", "country": "US",
         "categories": {"location": "Brooklyn"}, "createdAt": int(NOW.timestamp() * 1000)},
    ],
    "ashby": {"jobs": [
        {"id": U3, "title": "Data Analyst", "jobUrl": f"{AB}{U3}", "isListed": True,
         "location": "NYC", "isRemote": False, "publishedAt": (NOW - DAY).isoformat(),
         "address": {"postalAddress": {"addressCountry": "United States"}}},
    ]},
}


def fake_get(fail=()):
    asked = []

    def get(url, **_):
        asked.append(url)
        for site in fail:
            if site in url:
                raise PostingError("The job site says this posting no longer exists.")
        if "greenhouse" in url:
            return BOARDS["greenhouse"]
        if "lever" in url:
            return BOARDS["lever"] if "skip=0" in url else []
        return BOARDS["ashby"]
    return get, asked


@pytest.fixture
def engine(tmp_path):
    e = get_engine(f"sqlite:///{(tmp_path / 's.db').as_posix()}")
    with Session(e) as s, s.begin():
        save_searches(s, [NYC, REMOTE])
        add_boards(s, ["greenhouse:examplehealth", "lever:northwind", "ashby:contoso"])
    return e


def found(site):
    return {f.link: f for f in read_board(Board(site, {"greenhouse": "examplehealth",
                                                       "lever": "northwind",
                                                       "ashby": "contoso"}[site]),
                                          get_json=fake_get()[0])}


# ---------- reading boards and the filter

def test_boards_from_links():
    assert board_of(f"{GH}1001") == Board("greenhouse", "examplehealth")
    assert board_of(f"{LV}{U1}/apply") == Board("lever", "northwind")
    assert board_of(f"{AB}{U3}/application") == Board("ashby", "contoso")
    assert board_of("https://example.myworkdayjobs.com/x/job/1") is None


def test_filter_follows_the_overnight_rules():
    gh = found("greenhouse")
    reasons = {u.rsplit("/", 1)[1]: why_not(NYC, f, NOW) for u, f in gh.items()}
    assert reasons == {"1001": None, "1002": "left-out word in the title",
                       "1003": "left-out word in the title", "1004": "location",
                       "1005": "older", "1006": "title", "1007": "location"}
    assert why_not(REMOTE, gh[f"{GH}1007"], NOW) == "outside the US"
    lv = found("lever")
    assert why_not(REMOTE, lv[f"{LV}{U1}"], NOW) is None           # remote, US
    assert why_not(NYC, lv[f"{LV}{U2}"], NOW) == "location"        # Brooklyn isn't a place here
    assert why_not(NYC, found("ashby")[f"{AB}{U3}"], NOW) is None


def test_title_phrases_are_whole_words():
    f = found("greenhouse")[f"{GH}1001"]
    f.title = "Big Data Analysts Lead"
    assert why_not(NYC, f, NOW) == "title"


# ---------- a whole run

def test_run_queues_new_jobs_and_skips_known(engine):
    with Session(engine) as s, s.begin():   # already applied: same link
        add_application(s, company="Contoso", role="Data Analyst", link=f"{AB}{U3}",
                        status="Submitted - Pending Response")
    get, _ = fake_get()
    report = run_search(engine, get_json=get, now=NOW)
    with Session(engine) as s:
        queued = s.scalars(select(QueueItem)).all()
        assert {(q.company, q.role, q.status) for q in queued} == {
            ("Example Health", "Senior Data Analyst", "To do"),
            ("Northwind", "Data Analyst", "To do")}
        gh = next(q for q in queued if q.company == "Example Health")
        assert gh.type == "Found by saved search"
        assert gh.notes == ("Pay range: $100,000 - $140,000 per year (posting); New York, NY; "
                            "source: NYC. Posted 12/22/2026.")
        assert last_run(s)["summary"] == report.summary()
    assert (len(report.added), report.known) == (2, 1)
    again = run_search(engine, get_json=get, now=NOW)     # a second run adds nothing
    assert (again.added, again.known) == ([], 3)


def test_same_company_and_role_is_a_possible_duplicate(engine):
    with Session(engine) as s, s.begin():
        add_application(s, company="Example Health", role="Sr. Data Analyst",
                        link="https://examplehealth.example/careers/1", status="Ghosted")
    report = run_search(engine, get_json=fake_get()[0], now=NOW)
    with Session(engine) as s:
        dup = s.scalar(select(QueueItem).where(QueueItem.company == "Example Health"))
    assert dup.status == "Skipped" and dup.notes.startswith("Skipped: possible duplicate")
    assert report.duplicates == 1 and dup.id not in report.added


def test_a_missing_board_is_reported_not_fatal(engine):
    report = run_search(engine, get_json=fake_get(fail=("lever",))[0], now=NOW)
    assert report.board_errors == ["lever:northwind: board not found (the company may have "
                                   "moved)"]
    assert len(report.added) == 2       # the other two boards still ran


def test_watchlist_includes_tracker_boards(engine):
    with Session(engine) as s, s.begin():
        add_application(s, company="Fabrikam", role="Analyst",
                        link="https://jobs.lever.co/fabrikam/" + U1, status="Ghosted")
    with Session(engine) as s:
        assert Board("lever", "fabrikam") in watchlist(s)


def test_lever_boards_are_read_in_pages(engine):
    get, asked = fake_get()
    run_search(engine, get_json=get, now=NOW)
    lever = [u for u in asked if "lever" in u]
    assert lever == ["https://api.lever.co/v0/postings/northwind?mode=json&skip=0&limit=250"]


def test_hiringcafe_jobs_are_queued_without_a_title_match(engine):
    BOARDS["greenhouse"]["jobs"].append(gh_job(1010, "Revenue Strategy Lead", "Austin, TX"))
    try:
        report = run_search(engine, get_json=fake_get()[0], now=NOW,
                            hiringcafe=lambda: ([f"{GH}1010", f"{GH}1004",
                                                 "https://hiringcafe.com/about"], None))
    finally:
        BOARDS["greenhouse"]["jobs"].pop()
    with Session(engine) as s:
        roles = set(s.scalars(select(QueueItem.role)))
    assert "Revenue Strategy Lead" in roles                 # chosen by the user's feed
    assert report.from_feed == 2
    assert sum(r == "Data Analyst" for r in roles) == 1     # London one still dropped


def test_hiringcafe_signed_out_is_needs_you(engine):
    report = run_search(engine, get_json=fake_get()[0], now=NOW,
                        hiringcafe=lambda: ([], "Sign in to hiring.cafe in Settings."))
    assert report.needs_you == ["hiring.cafe: Sign in to hiring.cafe in Settings."]


def test_no_searches_is_a_clear_message(tmp_path):
    e = get_engine(f"sqlite:///{(tmp_path / 'e.db').as_posix()}")
    with pytest.raises(ValueError, match="Settings > Searches"):
        run_search(e, get_json=fake_get()[0], now=NOW)


# ---------- pasted links and Google

def test_links_in_a_pasted_results_page():
    text = (f"Results\n{GH}1001?gh_src=abc more {GH}1001 "
            f"https://www.google.com/url?q={LV}{U1}&sa=U "
            "https://example.myworkdayjobs.com/en-US/x/job/1 https://www.google.com/search?q=x")
    assert links_in(text) == [f"{GH}1001", f"{LV}{U1}"]


def test_pasted_links_use_the_same_rules(engine):
    report = run_links(engine, f"{GH}1001 {GH}1006 {GH}9999", get_json=fake_get()[0], now=NOW)
    assert len(report.added) == 1
    assert any("Marketing Manager: doesn't fit" in x for x in report.skipped)
    assert any("9999: no longer listed" in x for x in report.skipped)
    with pytest.raises(ValueError, match="No Greenhouse"):
        run_links(engine, "nothing here", get_json=fake_get()[0], now=NOW)


def test_google_url_matches_the_saved_search():
    url = google_url(Search("x", ["Data Analyst", "BI Analyst"], ["New York", "NYC"],
                            ["intern"], 3))
    assert url == ("https://www.google.com/search?q=%28site%3Aboards.greenhouse.io+OR+"
                   "site%3Ajob-boards.greenhouse.io+OR+site%3Ajobs.ashbyhq.com+OR+"
                   "site%3Ajobs.lever.co%29+%28%22Data+Analyst%22+OR+%22BI+Analyst%22%29+"
                   "%28%22New+York%22+OR+NYC%29+-intern&tbs=qdr%3Ad3")


# ---------- saved settings

def test_searches_and_options_round_trip(engine):
    with Session(engine) as s, s.begin():
        save_options(s, Options(daily=False, prefill=True, prefill_limit=5,
                                hiringcafe_feed="https://hiringcafe.com/saved?feed=abc"))
    with Session(engine) as s:
        assert [x.name for x in get_searches(s)] == ["NYC", "Remote"]
        assert get_options(s) == Options(False, True, 5, "https://hiringcafe.com/saved?feed=abc")
    with Session(engine) as s:
        with pytest.raises(ValueError, match="title"):
            save_searches(s, [Search("Empty", [], ["NYC"])])
        with pytest.raises(ValueError, match="same name"):
            save_searches(s, [NYC, NYC])
        with pytest.raises(ValueError, match="hiringcafe.com"):
            save_options(s, Options(hiringcafe_feed="https://evil.example/feed"))


# ---------- daily run and pre-fill

def test_daily_run_is_due_once_a_day_after_3am():
    assert daily.due(None, datetime(2026, 12, 23, 3, 5))
    assert not daily.due(None, datetime(2026, 12, 23, 2, 59))
    assert not daily.due("2026-12-23", datetime(2026, 12, 23, 9))
    assert daily.due("2026-12-22", datetime(2026, 12, 23, 9))


def test_prefill_respects_the_limit_and_keeps_going():
    filled = []

    def fill(engine, queue_item_id):
        if queue_item_id == 2:
            raise RuntimeError("Chrome closed")
        filled.append(queue_item_id)
        return queue_item_id * 10
    runs, problems = daily.prefill(None, [1, 2, 3, 4], limit=3, fill=fill)
    assert (runs, filled) == ([10, 30], [1, 3])
    assert problems == ["queue item 2: RuntimeError"]
