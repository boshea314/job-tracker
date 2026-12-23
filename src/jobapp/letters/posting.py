"""Fetch a posting's text from Greenhouse, Lever or Ashby through their public job feeds.

Only the link saved by the user is used. The feed address is built from that link's own
board and job id; nothing in a posting can change where the app goes. Other sites, and
Workday and LinkedIn, need the text pasted.
"""

import json
import re
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_BYTES = 3_000_000
TIMEOUT = 20
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
NUMERIC = re.compile(r"^\d{1,20}$")
UUID = re.compile(r"^[0-9a-fA-F-]{8,64}$")
BLOCKED = ("myworkdayjobs.com", "myworkdaysite.com", "linkedin.com")
PASTE = "Paste the posting text instead."


class PostingError(Exception):
    """The posting couldn't be fetched. The message is safe to show."""


@dataclass
class Posting:
    site: str
    title: str | None
    company: str | None
    text: str
    url: str


def _host_is(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def feed_url(link: str) -> tuple[str, str, str | None]:
    """(site, feed address, job id to pick from a board list) for a supported link."""
    parts = urlsplit((link or "").strip())
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        raise PostingError(f"That isn't a web link. {PASTE}")
    if any(_host_is(host, d) for d in BLOCKED):
        raise PostingError(f"Job Tracker doesn't read Workday or LinkedIn pages. {PASTE}")
    segs = [s for s in parts.path.split("/") if s]

    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        board, job = None, None
        if len(segs) >= 3 and segs[1] == "jobs":
            board, job = segs[0], segs[2]
        elif len(segs) >= 1:  # .../embed/job_app?for=board&token=id
            q = parse_qs(parts.query)
            board, job = (q.get("for") or [None])[0], (q.get("token") or [None])[0]
        if board and job and SLUG.match(board) and NUMERIC.match(job):
            return ("Greenhouse",
                    f"https://boards-api.greenhouse.io/v1/boards/{quote(board)}/jobs/{job}",
                    None)
    if host in ("jobs.lever.co", "jobs.eu.lever.co") and len(segs) >= 2:
        company, job = segs[0], segs[1]
        if SLUG.match(company) and UUID.match(job):
            api = "api.eu.lever.co" if host == "jobs.eu.lever.co" else "api.lever.co"
            return ("Lever", f"https://{api}/v0/postings/{quote(company)}/{job}", None)
    if host == "jobs.ashbyhq.com" and len(segs) >= 2:
        org, job = segs[0], segs[1]
        if SLUG.match(org) and UUID.match(job):
            return ("Ashby",
                    f"https://api.ashbyhq.com/posting-api/job-board/{quote(org)}", job)
    raise PostingError(f"Fetching works for Greenhouse, Lever and Ashby job links. {PASTE}")


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise PostingError(f"The job site sent the request somewhere else. {PASTE}")


def _get_json(url: str) -> object:
    opener = build_opener(_NoRedirects)
    request = Request(url, headers={"User-Agent": "JobTracker", "Accept": "application/json"})
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            body = response.read(MAX_BYTES + 1)
    except HTTPError as e:
        if e.code == 404:
            raise PostingError("The job site says this posting no longer exists.") from None
        raise PostingError(f"The job site answered with an error ({e.code}). {PASTE}") \
            from None
    except (URLError, TimeoutError, OSError):
        raise PostingError("Couldn't reach the job site. Check your internet connection.") \
            from None
    if len(body) > MAX_BYTES:
        raise PostingError(f"The posting is unusually large. {PASTE}")
    try:
        return json.loads(body)
    except ValueError:
        raise PostingError(f"The job site's answer wasn't readable. {PASTE}") from None


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "tr",
             "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK or tag == "li":
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html or "")
    text = "".join(parser.out).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _join(*parts: str | None) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def fetch_posting(link: str, get_json: Callable[[str], object] = _get_json) -> Posting:
    site, url, pick = feed_url(link)
    data = get_json(url)
    if site == "Greenhouse" and isinstance(data, dict):
        text = html_to_text(unescape(data.get("content") or ""))
        result = Posting(site, data.get("title"), data.get("company_name"), text, link)
    elif site == "Lever" and isinstance(data, dict):
        lists = [f"{x.get('text', '')}\n{html_to_text(x.get('content', ''))}"
                 for x in data.get("lists") or [] if isinstance(x, dict)]
        text = _join(data.get("openingPlain"), data.get("descriptionBodyPlain")
                     or data.get("descriptionPlain"), *lists, data.get("additionalPlain"))
        result = Posting(site, data.get("text"), None, text, link)
    elif site == "Ashby" and isinstance(data, dict):
        job = next((j for j in data.get("jobs") or []
                    if isinstance(j, dict) and str(j.get("id", "")).lower() == pick.lower()),
                   None)
        if job is None:
            raise PostingError("The job site says this posting no longer exists.")
        text = job.get("descriptionPlain") or html_to_text(job.get("descriptionHtml") or "")
        result = Posting(site, job.get("title"), None, text.strip(), link)
    else:
        raise PostingError(f"The job site's answer wasn't readable. {PASTE}")
    if len(result.text) < 200:
        raise PostingError(f"The job site returned almost no text for this posting. {PASTE}")
    return result
