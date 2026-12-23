"""The user's saved searches and search options, kept in the database's settings table."""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from jobapp.models import Setting

SEARCHES = "searches"
OPTIONS = "search_options"
BOARDS = "search_boards"
LAST_RUN = "search_last_run"


@dataclass
class Search:
    name: str
    titles: list[str] = field(default_factory=list)    # any of these phrases
    places: list[str] = field(default_factory=list)    # any of these in the location
    exclude: list[str] = field(default_factory=list)   # none of these words in the title
    days: int = 3

    def problems(self) -> list[str]:
        out = []
        if not self.name.strip():
            out.append("Give the search a name.")
        if not [t for t in self.titles if t.strip()]:
            out.append(f"{self.name or 'A search'}: add at least one title.")
        if not [p for p in self.places if p.strip()]:
            out.append(f"{self.name or 'A search'}: add at least one place, or 'Remote'.")
        if not 1 <= self.days <= 30:
            out.append(f"{self.name or 'A search'}: days back must be 1 to 30.")
        return out


@dataclass
class Options:
    daily: bool = True            # run once a day while the app is open
    prefill: bool = True          # fill new jobs' forms straight away
    prefill_limit: int = 15
    hiringcafe_feed: str = ""     # the user's saved-feed link


def _get(session: Session, key: str, default: Any) -> Any:
    row = session.get(Setting, key)
    if not row:
        return default
    try:
        return json.loads(row.value)
    except ValueError:
        return default


def _put(session: Session, key: str, value: Any) -> None:
    row = session.get(Setting, key) or Setting(key=key)
    row.value = json.dumps(value)
    session.add(row)


def _clean(items: list[str]) -> list[str]:
    return [i.strip() for i in items if i and i.strip()]


def get_searches(session: Session) -> list[Search]:
    out = []
    for d in _get(session, SEARCHES, []):
        try:
            out.append(Search(name=str(d["name"]), titles=list(d.get("titles", [])),
                              places=list(d.get("places", [])),
                              exclude=list(d.get("exclude", [])), days=int(d.get("days", 3))))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def save_searches(session: Session, searches: list[Search]) -> None:
    problems = [p for s in searches for p in s.problems()]
    names = [s.name.strip().lower() for s in searches]
    if len(set(names)) != len(names):
        problems.append("Two searches have the same name.")
    if problems:
        raise ValueError("\n".join(problems))
    _put(session, SEARCHES, [asdict(Search(s.name.strip(), _clean(s.titles), _clean(s.places),
                                           _clean(s.exclude), s.days)) for s in searches])


def get_options(session: Session) -> Options:
    d = _get(session, OPTIONS, {})
    o = Options()
    for k in asdict(o):
        if k in d:
            setattr(o, k, type(getattr(o, k))(d[k]))
    return o


def save_options(session: Session, options: Options) -> None:
    if not 0 <= options.prefill_limit <= 50:
        raise ValueError("Pre-fill at most 0 to 50 jobs a run.")
    feed = options.hiringcafe_feed.strip()
    if feed and not feed.startswith("https://hiringcafe.com/"):
        raise ValueError("The hiring.cafe feed link should start with https://hiringcafe.com/")
    options.hiringcafe_feed = feed
    _put(session, OPTIONS, asdict(options))


def extra_boards(session: Session) -> list[str]:
    """Boards added by hand, from pasted links or from hiring.cafe, as 'site:slug'."""
    return list(_get(session, BOARDS, []))


def add_boards(session: Session, keys: list[str]) -> int:
    have = extra_boards(session)
    new = [k for k in dict.fromkeys(keys) if k not in have]
    if new:
        _put(session, BOARDS, sorted(have + new))
    return len(new)


def last_run(session: Session) -> dict:
    return _get(session, LAST_RUN, {})


def save_last_run(session: Session, summary: dict) -> None:
    _put(session, LAST_RUN, summary | {"at": summary.get("at") or datetime.now().isoformat(
        timespec="seconds")})
