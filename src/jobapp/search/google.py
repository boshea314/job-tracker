"""A saved search as a Google search the user opens in their own browser.

The app never runs it: Google doesn't allow automated searching. The user copies the
results (or their links) back into the paste box.
"""

from urllib.parse import urlencode

from .searches import Search

SITES = ("boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.ashbyhq.com", "jobs.lever.co")


def _any(words: list[str]) -> str:
    quoted = [f'"{w}"' if " " in w else w for w in words if w.strip()]
    return "(" + " OR ".join(quoted) + ")"


def google_url(search: Search) -> str:
    q = " ".join([_any([f"site:{s}" for s in SITES]), _any(search.titles), _any(search.places),
                  *(f"-{w}" for w in search.exclude if w.strip() and " " not in w)])
    return "https://www.google.com/search?" + urlencode({"q": q, "tbs": f"qdr:d{search.days}"})
