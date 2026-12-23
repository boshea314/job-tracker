"""Does a found job fit a saved search? Same rules as the overnight task."""

import re
from datetime import datetime, timedelta, timezone

from .boards import Found
from .searches import Search

BLOCKED = ("myworkdayjobs.com", "myworkdaysite.com", "linkedin.com")
US = re.compile(r"\b(united states|usa|u\.s\.a?\.?|us|america|nationwide)\b", re.I)
US_STATES = re.compile(
    r",\s*(AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|"
    r"NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\b")
ABROAD = re.compile(
    r"\b(canada|toronto|vancouver|montreal|ontario|mexico|brazil|argentina|colombia|uk|"
    r"united kingdom|england|london|ireland|dublin|europe|emea|eu|germany|berlin|france|paris|"
    r"spain|portugal|netherlands|amsterdam|poland|india|bangalore|bengaluru|apac|asia|"
    r"singapore|japan|australia|sydney|philippines|israel|latam|south africa)\b", re.I)


def _phrase(text: str, phrase: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(phrase.strip())}(?![a-z0-9])", text, re.I))


def in_us(f: Found) -> bool:
    """US or US-remote. A job tied only to another country is out; unclear 'Remote' is in."""
    where = f"{f.location} {f.country}"
    if f.country:
        return bool(US.search(f.country))
    if US.search(where) or US_STATES.search(f.location):
        return True
    return not ABROAD.search(where)


def blocked(f: Found) -> bool:
    return any(d in f.link.lower() for d in BLOCKED)


def why_not(search: Search, f: Found, now: datetime | None = None) -> str | None:
    """None if the job fits the search, else a short reason."""
    if blocked(f):
        return "Workday or LinkedIn"
    if not any(_phrase(f.title, t) for t in search.titles):
        return "title"
    if any(_phrase(f.title, w) for w in search.exclude):
        return "left-out word in the title"
    places = [p.strip().lower() for p in search.places]
    place_ok = any((p == "remote" and f.remote) or _phrase(f.location, p) or
                   (p in {"united states", "usa", "us"} and US.search(f"{f.location} {f.country}"))
                   for p in places)
    if not place_ok:
        return "location"
    if not in_us(f):
        return "outside the US"
    if f.posted:
        now = now or datetime.now(timezone.utc)
        posted = f.posted if f.posted.tzinfo else f.posted.replace(tzinfo=timezone.utc)
        if now - posted > timedelta(days=search.days):
            return "older"
    return None


def first_fit(searches: list[Search], f: Found, now: datetime | None = None) -> Search | None:
    return next((s for s in searches if why_not(s, f, now) is None), None)
