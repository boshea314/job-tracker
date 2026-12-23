"""Company job boards on Greenhouse, Lever and Ashby, read through their public job lists.

Each list is a documented, public feed the boards publish for job sites to read; no sign-in
or key is involved. Text in them is untrusted: it is only matched, never acted on.
"""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from jobapp.letters.posting import PostingError, _get_json, feed_url, pay_line
from jobapp.links import job_key
from jobapp.models import Application, QueueItem

from .searches import extra_boards

SITES = ("greenhouse", "lever", "ashby")
LIST_BYTES = 40_000_000    # a big company's whole list, descriptions included
LIST_TIMEOUT = 90
LEVER_PAGE = 250


@dataclass(frozen=True)
class Board:
    site: str   # greenhouse, lever or ashby
    slug: str

    @property
    def key(self) -> str:
        return f"{self.site}:{self.slug}"

    @classmethod
    def parse(cls, key: str) -> "Board | None":
        site, _, slug = (key or "").partition(":")
        return cls(site, slug.lower()) if site in SITES and slug else None


@dataclass
class Found:
    """One job from a board list, reduced to what the filter and the queue need."""
    board: Board
    company: str
    title: str
    link: str
    location: str
    remote: bool
    country: str          # as the board states it, "" if it doesn't
    posted: datetime | None
    pay: str = ""

    @property
    def job_key(self) -> str | None:
        return job_key(self.link)


def board_of(link: str | None) -> Board | None:
    """The board a job link belongs to, for Greenhouse, Lever and Ashby links."""
    try:
        site, url, _ = feed_url(link or "")
    except PostingError:
        return None
    if site == "Greenhouse":
        return Board("greenhouse", url.split("/boards/")[1].split("/")[0].lower())
    if site == "Lever":
        if "api.eu.lever.co" in url:
            return None    # EU boards are outside the US-only rule
        return Board("lever", url.split("/postings/")[1].split("/")[0].lower())
    return Board("ashby", url.rsplit("/", 1)[1].lower())


def known_companies(session: Session) -> dict[Board, str]:
    """Board -> the company name the user's own rows use for it."""
    names: dict[Board, Counter] = {}
    rows = [(a.link, a.company) for a in session.scalars(select(Application))]
    rows += [(q.link, q.company) for q in session.scalars(select(QueueItem))]
    for link, company in rows:
        b = board_of(link)
        if b and company:
            names.setdefault(b, Counter())[company.strip()] += 1
    return {b: c.most_common(1)[0][0] for b, c in names.items()}


def watchlist(session: Session) -> list[Board]:
    boards = set(known_companies(session))
    boards |= {b for k in extra_boards(session) if (b := Board.parse(k))}
    return sorted(boards, key=lambda b: b.key)


def list_url(board: Board) -> str:
    slug = quote(board.slug)
    return {"greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
            "lever": f"https://api.lever.co/v0/postings/{slug}?mode=json",
            "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
                     "?includeCompensation=true"}[board.site]


def _when(value) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, timezone.utc)
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, OSError, OverflowError):
        return None


def _pretty(slug: str) -> str:
    return re.sub(r"[-_]+", " ", slug).title()


def _greenhouse(board: Board, data, company: str) -> list[Found]:
    out = []
    for j in (data or {}).get("jobs") or []:
        loc = ((j.get("location") or {}).get("name") or "").strip()
        out.append(Found(board, j.get("company_name") or company, (j.get("title") or "").strip(),
                         j.get("absolute_url") or "", loc, bool(re.search(r"remote", loc, re.I)),
                         "", _when(j.get("first_published") or j.get("updated_at")),
                         pay_line("Greenhouse", j)))
    return out


def _lever(board: Board, data, company: str) -> list[Found]:
    out = []
    for j in data if isinstance(data, list) else []:
        cat = j.get("categories") or {}
        locs = cat.get("allLocations") or [cat.get("location") or ""]
        out.append(Found(board, company, (j.get("text") or "").strip(), j.get("hostedUrl") or "",
                         " / ".join(l for l in locs if l),
                         (j.get("workplaceType") or "").lower() == "remote",
                         (j.get("country") or "").strip(), _when(j.get("createdAt")),
                         pay_line("Lever", j)))
    return out


def _ashby(board: Board, data, company: str) -> list[Found]:
    out = []
    for j in (data or {}).get("jobs") or []:
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location") or ""
                                            for s in j.get("secondaryLocations") or []]
        country = (((j.get("address") or {}).get("postalAddress") or {})
                   .get("addressCountry") or "")
        out.append(Found(board, company, (j.get("title") or "").strip(), j.get("jobUrl") or "",
                         " / ".join(l for l in locs if l),
                         bool(j.get("isRemote")) or (j.get("workplaceType") or "") == "Remote",
                         country.strip(), _when(j.get("publishedAt")), pay_line("Ashby", j)))
    return out


READERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby}


def read_board(board: Board, company: str = "",
               get_json: Callable[..., object] = _get_json) -> list[Found]:
    """Every job on one board. Raises PostingError if the board can't be read."""
    if board.site == "lever":     # some Lever boards list thousands of jobs: read in pages
        data, skip = [], 0
        while True:
            page = get_json(f"{list_url(board)}&skip={skip}&limit={LEVER_PAGE}",
                            max_bytes=LIST_BYTES, timeout=LIST_TIMEOUT)
            if not isinstance(page, list):
                break
            data += page
            if len(page) < LEVER_PAGE or skip > 20_000:
                break
            skip += LEVER_PAGE
    else:
        data = get_json(list_url(board), max_bytes=LIST_BYTES, timeout=LIST_TIMEOUT)
    return [f for f in READERS[board.site](board, data, company or _pretty(board.slug))
            if f.title and f.link]
