"""Clean job links and pull out a key that identifies the same posting across URLs."""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING = {
    "gh_src", "src", "source", "ref", "trk", "refid", "trackingid", "ebp",
    "alternatechannel", "tm_event", "tm_company", "bid", "__jvst", "__jvsd",
}
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def clean_link(raw: str | None) -> str | None:
    """Return the link without tracking parameters, or None if it isn't a link."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        if not re.match(r"^[\w-]+(\.[\w-]+)+/", raw):
            return None
        raw = "https://" + raw
    parts = urlsplit(raw)
    query = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING and not k.lower().startswith("utm_")
    ]
    path = re.sub(r"/(application|apply)/?$", "", parts.path)
    if _board(parts.netloc) in {"greenhouse", "linkedin"} and re.search(r"\d{6,}", path):
        query = []  # the ID is already in the path
    # Some sites route on the fragment (#/jobs/123); drop plain anchors only.
    fragment = parts.fragment if "/" in parts.fragment else ""
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path.rstrip("/"),
                       urlencode(query), fragment))


def _board(host: str) -> str | None:
    host = host.lower()
    for name, domain in (("greenhouse", "greenhouse.io"), ("lever", "lever.co"),
                         ("ashby", "ashbyhq.com"), ("linkedin", "linkedin.com")):
        if host == domain or host.endswith("." + domain):
            return name
    return None


def job_key(raw: str | None) -> str | None:
    """Identify a posting. NOT unique in the tracker: roles can share a link."""
    link = clean_link(raw)
    if not link:
        return None
    original = urlsplit(raw.strip() if "://" in raw else "https://" + raw.strip())
    params = dict(parse_qsl(original.query))
    board = _board(original.netloc)
    if params.get("gh_jid"):  # company career pages that embed Greenhouse
        return f"greenhouse:{params['gh_jid']}"
    if board == "greenhouse" and (m := re.search(r"/jobs/(\d+)", original.path)):
        return f"greenhouse:{m[1]}"
    if board == "linkedin" and (m := re.search(r"/jobs/view/(?:.*-)?(\d+)", original.path)):
        return f"linkedin:{m[1]}"
    if board in {"lever", "ashby"} and (m := _UUID.search(original.path)):
        return f"{board}:{m[0].lower()}"
    return link
