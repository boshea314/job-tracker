"""Work out the job board from a link and the role family from a title. Computed, never stored."""

import re
from urllib.parse import urlsplit

from .links import clean_link, job_key

# Host suffix -> board name. Checked in order.
_BOARDS = [
    ("linkedin.com", "LinkedIn"),
    ("greenhouse.io", "Greenhouse"),
    ("ashbyhq.com", "Ashby"),
    ("lever.co", "Lever"),
    ("smartrecruiters.com", "SmartRecruiters"),
    ("myworkdayjobs.com", "Workday"),
    ("myworkdaysite.com", "Workday"),
    ("rippling.com", "Rippling"),
    ("workable.com", "Workable"),
    ("indeed.com", "Indeed"),
    ("ziprecruiter.com", "ZipRecruiter"),
    ("builtin.com", "Built In"),
    ("wellfound.com", "Wellfound"),
    ("dice.com", "Dice"),
    ("google.com", "Google Jobs"),
    ("oraclecloud.com", "Oracle"),
    ("icims.com", "iCIMS"),
    ("jobvite.com", "Jobvite"),
    ("bamboohr.com", "BambooHR"),
]
_RECRUITERS = ("randstadusa.com", "kforce.com", "roberthalf.com", "creativecircle.com",
               "insightglobal.com", "teksystems.com", "aerotek.com", "motionrecruitment.com")


def _matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def board(link: str | None) -> str:
    cleaned = clean_link(link)
    if not cleaned:
        return "No link"
    if (job_key(link) or "").startswith("greenhouse:"):
        return "Greenhouse"  # includes company pages that embed Greenhouse
    host = urlsplit(cleaned).netloc.split(":")[0]
    for domain, name in _BOARDS:
        if _matches(host, domain):
            return name
    if any(_matches(host, d) for d in _RECRUITERS):
        return "Recruiter"
    return "Company site"


# Title pattern -> family. First match wins.
_FAMILIES = [
    (r"data scien|analytics engineer|machine learning", "Data Science / Analytics Eng"),
    (r"business intelligence|\bbi\b|insight|reporting|visuali[sz]ation", "BI / Insights"),
    (r"product", "Product"),
    (r"operations|strategy|\bops\b", "Operations / Strategy"),
    (r"business", "Business"),
    (r"\bdata\b|\bata analyst", "Data"),  # one title in the sheet lost its "D"
    (r"analyst", "Other analyst"),
]
ROLE_FAMILIES = [name for _, name in _FAMILIES] + ["Other", "No role"]


def role_family(role: str | None) -> str:
    text = (role or "").lower()
    if not text.strip():
        return "No role"
    for pattern, name in _FAMILIES:
        if re.search(pattern, text):
            return name
    return "Other"
