"""Milestone 2: edits persist, tiles match the import, duplicates, app edits survive re-import."""

import csv
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp import stats
from jobapp.boards import board, role_family
from jobapp.constants import RESPONSE_STATUSES, TRACKER_HEADER
from jobapp.importer import import_tracker
from jobapp.db import get_engine
from jobapp.models import Application, StatusHistory
from jobapp.quality import match_key, shared_links
from jobapp.tracker import (add_application, find_duplicates, load_frame, save_grid_edits,
                            update_application)

TODAY = date(2026, 12, 22)
LINK = "https://job-boards.greenhouse.io/acme/jobs/1234567"


def row(company, status, role="Data Analyst", days_ago=10, link="", reason="N/A",
        low="$100,000.00", high="$120,000.00", notes=""):
    d = TODAY - timedelta(days=days_ago or 0)
    when = f"{d.month}/{d.day}/{d.year}" if days_ago is not None else ""  # no %-m on Windows
    return [company, status, role, low, high, when, link, reason, notes]


ROWS = [
    row("Acme", "Submitted - Pending Response", link=LINK, days_ago=3),
    row("Beta", "Ghosted", days_ago=50),
    row("Gamma", "Rejected", reason="1st Round Rejection - No Feedback Provided", days_ago=40),
    row("Dune", "Rejected", reason="Auto-Reject: No Feedback Provided", days_ago=20),
    row("Echo", "Interviewing", days_ago=60),
    row("Fox", "Sent Follow Up Email", days_ago=36),
    row("Golf", "Job Rec Removed/Deactivated", days_ago=5),
    row("Hotel", "Submitted - Pending Response", days_ago=None),
]


def path_for(tmp_path, rows):
    p = tmp_path / "t.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows([TRACKER_HEADER, *rows])
    return p


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{(tmp_path / 'app.db').as_posix()}"


@pytest.fixture
def engine(db_url, tmp_path):
    e = get_engine(db_url)
    import_tracker(e, path_for(tmp_path, ROWS))
    return e


def app_id(engine, company):
    with Session(engine) as s:
        return s.scalar(select(Application.id).where(Application.company == company))


def test_edit_survives_restart(engine, db_url):
    with Session(engine) as s, s.begin():
        update_application(s, app_id(engine, "Acme"),
                           {"status": "Interviewing", "notes": "Call Tue", "low_salary": 105000.0,
                            "date_submitted": "2026-12-01"})
    engine.dispose()
    fresh = get_engine(db_url)  # what a restart does
    with Session(fresh) as s:
        a = s.get(Application, app_id(fresh, "Acme"))
        assert (a.status, a.notes, a.low_salary, a.date_submitted) == (
            "Interviewing", "Call Tue", Decimal("105000.00"), date(2026, 12, 1))
        assert a.edited_in_app
        history = s.scalars(select(StatusHistory).where(StatusHistory.application_id == a.id)
                            .order_by(StatusHistory.id)).all()
        assert [(h.old_status, h.new_status) for h in history] == [
            (None, "Submitted - Pending Response"), ("Submitted - Pending Response", "Interviewing")]


def test_invalid_edit_changes_nothing(engine):
    acme = app_id(engine, "Acme")
    for bad in ({"status": "Hired!"}, {"company": " "}, {"low_salary": "lots"},
                {"rejection_reason": "Bad vibes"}, {"job_key": "x"}):
        with pytest.raises(ValueError), Session(engine) as s, s.begin():
            update_application(s, acme, {"notes": "should not stick", **bad})
    with Session(engine) as s:
        a = s.get(Application, acme)
        assert a.notes is None and not a.edited_in_app


def test_unchanged_edit_is_not_marked(engine):
    acme = app_id(engine, "Acme")
    with Session(engine) as s, s.begin():
        update_application(s, acme, {"status": "Submitted - Pending Response"})
    with Session(engine) as s:
        assert not s.get(Application, acme).edited_in_app


def test_tiles_match_imported_counts(engine):
    with Session(engine) as s:
        df = load_frame(s)
        imported = s.scalar(select(func.count()).select_from(Application))
    t = stats.tiles(df, TODAY)
    assert t.applied == imported == len(ROWS)
    assert t.responses == sum(r[1] in RESPONSE_STATUSES for r in ROWS) == 3
    assert t.interviews == 2  # Echo interviewing, Gamma rejected after a 1st round
    assert t.awaiting == 3  # Acme, Fox, Hotel
    assert t.last_7_days == 2  # Acme, Golf


def test_not_applied_rows_are_left_out_of_totals(engine):
    with Session(engine) as s, s.begin():
        add_application(s, company="Zulu", role="Analyst", status="Have Not Applied")
    with Session(engine) as s:
        assert stats.tiles(load_frame(s), TODAY).applied == len(ROWS)


def test_rates_show_their_counts(engine):
    with Session(engine) as s:
        table = stats.rate_table(load_frame(s), "family")
    data = table.set_index("family").loc["Data"]
    assert data["interview rate"] == "25% (2 of 8)"
    assert data["few"]  # 8 applications is under the threshold


def test_stale_means_old_with_no_response():
    old = TODAY - timedelta(days=35)
    assert stats.is_stale("Ghosted", old, TODAY)
    assert stats.is_stale("Sent Follow Up Email", old, TODAY)
    assert not stats.is_stale("Interviewing", old, TODAY)
    assert not stats.is_stale("Rejected", old, TODAY)
    assert not stats.is_stale("Have Not Applied", old, TODAY)
    assert not stats.is_stale("Ghosted", old + timedelta(days=1), TODAY)
    assert not stats.is_stale("Ghosted", None, TODAY)


def test_age_buckets_and_follow_ups(engine):
    with Session(engine) as s:
        df = load_frame(s)
    buckets = dict(zip(*stats.age_buckets(df, TODAY).to_dict("list").values()))
    assert buckets == {"0-7 days": 1, "8-14 days": 0, "15-34 days": 0, "35+ days": 1}
    assert list(stats.follow_ups(df, TODAY)["company"]) == []  # Fox already followed up


def test_duplicate_check_uses_job_key_first(engine):
    with Session(engine) as s:
        by_key = find_duplicates(s, LINK + "?gh_src=abc", "Someone Else", "Other Role")
        assert [(d.reason, d.app.company) for d in by_key] == [("same job link", "Acme")]
        by_name = find_duplicates(s, "https://example.com/new", "BETA", "Sr. Data Analyst")
        assert [(d.reason, d.app.company) for d in by_name] == [("same company and role", "Beta")]
        assert find_duplicates(s, "", "Beta", "Product Analyst") == []


def test_add_job_needs_a_chosen_status(engine):
    with pytest.raises(ValueError), Session(engine) as s:
        add_application(s, company="Zulu", role="Analyst")


def test_add_job_records_history_and_period(engine):
    with Session(engine) as s, s.begin():
        a = add_application(s, company="Zulu", role="Analyst", status="Have Not Applied",
                            link=LINK + "?gh_src=z", low_salary=40.0, high_salary=55.0)
        assert (a.job_key, a.salary_period, a.edited_in_app) == ("greenhouse:1234567", "hour",
                                                                 True)
        assert s.scalar(select(StatusHistory.new_status)
                        .where(StatusHistory.application_id == a.id)) == "Have Not Applied"


def test_reimport_keeps_app_edits(engine, tmp_path):
    with Session(engine) as s, s.begin():
        update_application(s, app_id(engine, "Beta"), {"status": "Interviewing"})
    r = import_tracker(engine, path_for(tmp_path, ROWS))
    assert (r.added, r.updated, r.kept) == (0, 0, 1)
    assert any("Beta" in w and "status" in w for w in r.warnings)
    with Session(engine) as s:
        assert s.get(Application, app_id(engine, "Beta")).status == "Interviewing"


def test_reimport_matches_job_added_in_app(engine, tmp_path):
    with Session(engine) as s, s.begin():
        add_application(s, company="India", role="Senior Data Analyst", status="Interviewing",
                        link="https://jobs.lever.co/india/0b6a2f8e-1111-4c2d-9e3f-123456789abc")
    sheet = ROWS + [row("India", "Submitted - Pending Response", role="Sr. Data Analyst",
                        link="https://jobs.lever.co/india/0b6a2f8e-1111-4c2d-9e3f-123456789abc")]
    r = import_tracker(engine, path_for(tmp_path, sheet))
    assert (r.added, r.kept) == (0, 1)
    with Session(engine) as s:
        rows = s.scalars(select(Application).where(Application.company == "India")).all()
        assert [a.status for a in rows] == ["Interviewing"]


def test_edited_row_missing_from_sheet_stays_visible(engine, tmp_path):
    with Session(engine) as s, s.begin():
        update_application(s, app_id(engine, "Beta"), {"notes": "keep"})
    r = import_tracker(engine, path_for(tmp_path, [x for x in ROWS if x[0] != "Beta"]))
    assert r.missing == 0
    with Session(engine) as s:
        assert "Beta" in set(load_frame(s)["company"])


@pytest.mark.parametrize("link,name", [
    ("https://job-boards.greenhouse.io/a/jobs/123456", "Greenhouse"),
    ("https://acme.com/careers?gh_jid=123456", "Greenhouse"),
    ("https://www.linkedin.com/jobs/view/123456789", "LinkedIn"),
    ("https://capitalone.wd12.myworkdayjobs.com/x", "Workday"),
    ("https://www.kforce.com/job/1", "Recruiter"),
    ("https://careers.acme.com/job/1", "Company site"),
    ("Recrutier", "No link"),
    (None, "No link"),
])
def test_board(link, name):
    assert board(link) == name


@pytest.mark.parametrize("role,family", [
    ("Senior Data Analyst", "Data"),
    ("Business Systems Analyst", "Business"),
    ("Product Data Analyst", "Product"),
    ("Senior Business Intelligence Analyst", "BI / Insights"),
    ("Strategy & Operations Analyst / Sr Analyst", "Operations / Strategy"),
    ("Analytics Engineer", "Data Science / Analytics Eng"),
    ("Measurement Partner II", "Other"),
    (None, "No role"),
])
def test_role_family(role, family):
    assert role_family(role) == family


def test_match_key_ignores_senior_and_punctuation():
    assert match_key("Acme, Inc.", "Sr. Data Analyst") == match_key("acme inc", "Data Analyst")


def test_shared_links_are_listed_not_merged():
    class R:
        def __init__(self, id, company, role, job_key):
            self.id, self.company, self.role, self.job_key = id, company, role, job_key
    found = shared_links([R(1, "Quill", "Analyst", "ashby:1"), R(2, "Rowan", "Analyst", "ashby:1"),
                          R(3, "Sable", "DA", "gh:2"), R(4, "Sable", "DA", "gh:2"),
                          R(5, "Acme", "DA", "gh:3"), R(6, "Acme", "Staff DA", "gh:3")])
    assert "Rowan" in found[1] and "Quill" in found[2]
    assert found[3] == found[4] == "same posting appears more than once"
    assert 5 not in found and 6 not in found  # two roles sharing one link is normal


def test_grid_edits_in_streamlit_shape_are_saved(engine):
    """Values as st.data_editor sends them: ISO date strings, floats, None for a cleared cell."""
    from functools import partial
    with Session(engine) as s:
        ids = [int(i) for i in load_frame(s)["id"]]
        names = list(load_frame(s)["company"])
    pos = names.index("Beta")
    edits = {pos: {"date_submitted": "2026-12-20", "high_salary": None, "rejection_reason": None,
                   "salary_period": "year"},
             names.index("Acme"): {"status": "Not a status"}}
    saved, errors = save_grid_edits(partial(Session, engine), ids, edits)
    assert saved == 1 and len(errors) == 1 and "Not a status" in errors[0]
    with Session(engine) as s:
        beta = s.get(Application, ids[pos])
        assert (beta.date_submitted, beta.high_salary, beta.rejection_reason) == (
            date(2026, 12, 20), None, None)


def test_filters(engine):
    from jobapp.tracker import Filters, filter_frame
    with Session(engine) as s:
        df = load_frame(s)
    names = lambda f: sorted(filter_frame(df, f)["company"])
    assert names(Filters()) == sorted(r[0] for r in ROWS)
    assert names(Filters(statuses={"Ghosted", "Interviewing"})) == ["Beta", "Echo"]
    assert names(Filters(search="ACM")) == ["Acme"]
    assert names(Filters(boards={"Greenhouse"})) == ["Acme"]
    assert names(Filters(date_from=TODAY - timedelta(days=5))) == ["Acme", "Golf"]
    assert names(Filters(pay="none")) == []
    assert names(Filters(pay="year", salary_min=121000)) == []
    assert len(names(Filters(pay="year", salary_min=110000, salary_max=110000))) == len(ROWS)


def test_dates_accept_the_sheets_format(engine):
    acme = app_id(engine, "Acme")
    with Session(engine) as s, s.begin():
        update_application(s, acme, {"date_submitted": "12/01/2026"})
    with Session(engine) as s:
        assert s.get(Application, acme).date_submitted == date(2026, 12, 1)
    with pytest.raises(ValueError, match="MM/DD/YYYY"), Session(engine) as s:
        update_application(s, acme, {"date_submitted": "soon"})


def test_connection_check_reports_without_changing(tmp_path):
    from jobapp.config import ConnectionSettings
    from jobapp.connection import test_connection
    s = ConnectionSettings(sqlite_path=str(tmp_path / "new.db"))
    r = test_connection(s)
    assert r.ok and "empty" in r.message
    pg = ConnectionSettings(kind="postgresql", host="127.0.0.1", port=1, database="x",
                            username="u")
    r = test_connection(pg, "s3cret-pw")
    assert not r.ok and "s3cret-pw" not in r.message
