import csv

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from jobapp.constants import TRACKER_HEADER
from jobapp.importer import import_queue, import_tracker, retire_sheet
from jobapp.links import clean_link, job_key
from jobapp.db import get_engine
from jobapp.models import Application, StatusHistory

A = ["Acme", "Submitted - Pending Response", "Data Analyst", "$100,000.00", "$120,000.00",
     "4/26/2026", "https://job-boards.greenhouse.io/acme/jobs/1234567?gh_src=x", "N/A", ""]
B = ["Beta", "Ghosted", "Analyst", "$55.00", "$65.00", "12/9/2026", "", "N/A", "hourly; contract"]
BLANK = [""] * 7 + ["N/A", ""]


@pytest.fixture
def engine(tmp_path):
    return get_engine(f"sqlite:///{(tmp_path / 't.db').as_posix()}")


def load(engine, tmp_path, *rows):
    path = tmp_path / "t.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows([TRACKER_HEADER, *rows])
    return import_tracker(engine, path)


def test_import_skips_blank_rows_and_reads_hourly(engine, tmp_path):
    assert load(engine, tmp_path, A, B, BLANK).added == 2
    with Session(engine) as s:
        periods = {a.company: a.salary_period for a in s.scalars(select(Application))}
    assert periods == {"Acme": "year", "Beta": "hour"}


def test_reimport_is_stable_when_sheet_is_sorted(engine, tmp_path):
    load(engine, tmp_path, A, B)
    r = load(engine, tmp_path, B, A)
    assert (r.added, r.updated, r.unchanged, r.missing) == (0, 0, 2, 0)


def test_status_change_is_recorded(engine, tmp_path):
    load(engine, tmp_path, A)
    assert load(engine, tmp_path, [A[0], "Rejected", *A[2:]]).updated == 1
    with Session(engine) as s:
        history = [(h.old_status, h.new_status) for h in s.scalars(select(StatusHistory))]
    assert history == [(None, A[1]), (A[1], "Rejected")]


def test_removed_rows_are_flagged_not_deleted(engine, tmp_path):
    load(engine, tmp_path, A, B)
    assert load(engine, tmp_path, A).missing == 1
    with Session(engine) as s:
        assert len(s.scalars(select(Application)).all()) == 2


def test_empty_export_changes_nothing(engine, tmp_path):
    load(engine, tmp_path, A)
    with pytest.raises(SystemExit):
        load(engine, tmp_path, BLANK)


def test_no_import_after_sheet_is_retired(engine, tmp_path):
    load(engine, tmp_path, A)
    retire_sheet(engine)
    with pytest.raises(SystemExit):
        load(engine, tmp_path, [A[0], "Rejected", *A[2:]])
    with Session(engine) as s:
        assert s.scalar(select(Application)).status == A[1]


def test_two_roles_can_share_a_link(engine, tmp_path):
    assert load(engine, tmp_path, A, [A[0], A[1], "Staff Analyst", *A[3:]]).added == 2


def test_view_matches_sheet_columns(engine, tmp_path):
    load(engine, tmp_path, A)
    with engine.connect() as c:
        assert list(c.execute(text("SELECT * FROM tracking_template")).keys()) == TRACKER_HEADER


def test_queue_row_keeps_identity_when_details_are_filled_in(engine, tmp_path):
    path = tmp_path / "q.csv"
    header = "Link,Type,Status,Company,Role,Date Filled,Notes\n"
    path.write_text(header + "https://jobs.example.com/1,Job,To do,,,,\n", encoding="utf-8")
    import_queue(engine, path)
    path.write_text(header + "https://jobs.example.com/1,Job,Needs you,Acme,Analyst,,x\n",
                    encoding="utf-8")
    r = import_queue(engine, path)
    assert (r.added, r.updated, r.missing) == (0, 1, 0)


@pytest.mark.parametrize("url,key", [
    ("https://job-boards.greenhouse.io/a/jobs/1234567?gh_src=x", "greenhouse:1234567"),
    ("https://acme.com/careers?gh_jid=1234567", "greenhouse:1234567"),
    ("https://www.linkedin.com/jobs/view/data-analyst-at-acme-4384395764/", "linkedin:4384395764"),
    ("https://jobs.ashbyhq.com/a/B9A5C63D-6de9-4f50-97ba-8db20b5a19b0/application",
     "ashby:b9a5c63d-6de9-4f50-97ba-8db20b5a19b0"),
    ("Recruiter", None),
    ("", None),
])
def test_job_key(url, key):
    assert job_key(url) == key


def test_clean_link_keeps_needed_params():
    assert clean_link("https://x.com/job?vacancyId=9&utm_source=li&src=a") == "https://x.com/job?vacancyId=9"
    assert clean_link("https://acme.com/careers?gh_jid=5&gh_src=z") == "https://acme.com/careers?gh_jid=5"
