"""Which site a job link is on, and the address of its application form."""

from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from jobapp.letters.posting import PostingError, feed_url

REFUSED = {"myworkdayjobs.com": "Workday", "myworkdaysite.com": "Workday",
           "linkedin.com": "LinkedIn"}


class Refused(Exception):
    """A link the app must not open (rule 6), or one that isn't a web link."""


@dataclass
class Target:
    site: str   # Greenhouse, Lever, Ashby or Other
    url: str    # the application form


def _host_is(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def form_target(link: str | None) -> Target:
    parts = urlsplit((link or "").strip())
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        raise Refused("This job has no web link to open.")
    for domain, name in REFUSED.items():
        if _host_is(host, domain):
            raise Refused(f"Job Tracker doesn't fill {name} applications. Apply there yourself.")
    try:
        site, feed, job_id = feed_url(link)
    except PostingError:
        return Target("Other", link.strip())
    segs = [s for s in urlsplit(feed).path.split("/") if s]
    if site == "Greenhouse":   # .../v1/boards/{board}/jobs/{id}
        return Target(site, f"https://job-boards.greenhouse.io/{quote(segs[2])}/jobs/{segs[4]}")
    if site == "Lever":        # .../v0/postings/{company}/{id}
        base = "jobs.eu.lever.co" if "api.eu." in feed else "jobs.lever.co"
        return Target(site, f"https://{base}/{quote(segs[2])}/{segs[3]}/apply")
    # Ashby: .../posting-api/job-board/{org}
    return Target(site, f"https://jobs.ashbyhq.com/{quote(segs[2])}/{job_id}/application")
