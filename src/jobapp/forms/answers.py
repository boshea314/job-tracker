"""Which answer goes in which form field. Pure logic: no browser, no database.

Every answer comes from the user's profile, a fixed rule (rules/form_filling.md) or an
approved letter. Anything else is left blank; blanks the form requires are flagged.
"""

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from jobapp.boards import board

# How a field is filled. "choice" fields (select, radio, combobox, yes/no buttons)
# carry their options; the answer must be one of them.
TEXT_KINDS = {"text", "email", "tel", "url", "number", "textarea"}
CHOICE_KINDS = {"select", "radio", "combobox", "buttons"}
FILE = "file"
CHECKBOX = "checkbox"

SALARY_SHARE = Decimal("0.40")  # how far up the posted range desired salary sits

FILL, BLANK, FLAG = "fill", "blank", "flag"
RESUME, LETTER = "resume", "letter"  # filled by the caller with a file or letter text


@dataclass
class Field:
    key: str            # data-jobapp-key on the page
    kind: str           # one of TEXT_KINDS | CHOICE_KINDS | {"file", "checkbox"}
    label: str
    required: bool = False
    options: list[str] = field(default_factory=list)


@dataclass
class Answer:
    action: str                 # FILL, BLANK, FLAG, RESUME or LETTER
    value: str | None = None
    source: str = ""
    note: str = ""


@dataclass
class Job:
    company: str
    role: str | None
    link: str | None
    posting_text: str = ""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*✱:?]+", " ", text or "").lower()).strip()


def _has(label: str, *patterns: str) -> bool:
    return any(re.search(p, label) for p in patterns)


# ---------- the never-fill list ----------

NEVER = [  # (pattern, note): always blank and flagged, whatever the profile holds
    (r"\breferen(ce|ces)\b(?! number)", "references"),
    (r"\bgpa\b|grade point", "GPA"),
    (r"how many years|years of (professional )?experience|years.*experience (with|in|using)",
     "years with a specific skill"),
    (r"\brefer(red|ral)\b|who referred", "referral"),
    (r"conflicts? of interest", "conflict of interest"),
    (r"(previously|ever|formerly|before) (been )?(employed|worked)|former employee|"
     r"worked (for|at) .* before", "prior employment here"),
    (r"\bwhy\b|what (interests|excites|draws|attracts|motivates)|interest(ed)? in (this|our|the)"
     r" (role|company|position)|tell us about yourself|most impressive",
     "a free-text answer about you or the company"),
    (r"consent|acknowledg|\bagree\b|terms|privacy|certif|attest|\bsms\b|text messages?|"
     r"authori[sz]e .* (to|contact)|opt.?in|subscribe|marketing", "a consent or terms box"),
]


# ---------- small helpers ----------

def _pick(options: list[str], *patterns: str) -> str | None:
    """The first option matching any pattern, in pattern order."""
    for p in patterns:
        for o in options:
            if re.search(p, o.lower()):
                return o
    return None


def _yes_no(f: Field, value: bool | None, source: str) -> Answer:
    if value is None:
        return Answer(FLAG, source=source, note="not in your profile")
    word = "yes" if value else "no"
    if f.kind in CHOICE_KINDS:
        choice = _pick(f.options, rf"^\s*{word}\b")
        if choice is None:
            return Answer(FLAG, source=source, note=f"no plain {word.title()} option")
        return Answer(FILL, choice, source)
    return Answer(FILL, word.title(), source)


def _text(f: Field, value: object, source: str) -> Answer:
    text = str(value).strip() if value not in (None, "") else ""
    if not text:
        return Answer(FLAG if f.required else BLANK, source=source, note="not in your profile")
    if f.kind == "combobox":  # a searchable list: type it; the page picks the one match
        exact = _pick(f.options, "^" + re.escape(text.lower()) + "$")
        return Answer(FILL, exact or text, source)
    if f.kind in CHOICE_KINDS:
        choice = _pick(f.options, "^" + re.escape(text.lower()) + "$", re.escape(text.lower()))
        if choice is None:
            return Answer(FLAG, source=source, note=f"no option matches {text!r}")
        return Answer(FILL, choice, source)
    return Answer(FILL, text, source)


_MONEY = re.compile(
    r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?([kK])?\s*(?:/\s*(?:yr|year|hr|hour))?\s*"
    r"(?:-|–|—|to)\s*(?:USD\s*)?\$?\s?(\d[\d,]*(?:\.\d+)?)\s?([kK])?")


def posted_range(text: str) -> tuple[Decimal, Decimal] | None:
    """The first dollar range in the posting, e.g. "$100,000 - $140,000" or "$45–$60/hr"."""
    for m in _MONEY.finditer(text or ""):
        lo, hi = (Decimal(m[i].replace(",", "")) for i in (1, 3))
        if m[2] or (m[4] and lo < 1000):   # "$100K - $140K" or "$100 - 140K"
            lo *= 1000
        if m[4] or (m[2] and hi < 1000):   # "$100K - 140" means 140K
            hi *= 1000
        if lo > 0 and hi >= lo and (hi < 1000 or lo >= 1000):  # both hourly or both yearly
            return lo, hi
    return None


def desired_salary(text: str) -> str | None:
    """40% of the way up the posted range: yearly to the $1,000, hourly to the dollar."""
    found = posted_range(text)
    if not found:
        return None
    lo, hi = found
    value = lo + (hi - lo) * SALARY_SHARE
    step = Decimal(1000) if hi >= 1000 else Decimal(1)
    value = (value / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step
    return f"${value:,.0f}" + ("" if step == 1000 else " per hour")


DECLINE = (r"decline", r"prefer not", r"don.?t wish", r"do not wish", r"not to (answer|say|"
           r"disclose|self)", r"choose not", r"rather not", r"not specified")


def _self_id(f: Field, saved: object, topic: str) -> Answer:
    source = f"profile: self-identification ({topic})"
    if saved not in (None, "") and f.kind in CHOICE_KINDS:
        choice = _pick(f.options, "^" + re.escape(str(saved).lower()) + "$",
                       re.escape(str(saved).lower()))
        if choice:
            return Answer(FILL, choice, source)
    if saved not in (None, "") and f.kind in TEXT_KINDS:
        return Answer(FILL, str(saved), source)
    if f.kind in CHOICE_KINDS and (choice := _pick(f.options, *DECLINE)):
        return Answer(FILL, choice, "rule: decline when no saved answer")
    return Answer(FLAG, source=source, note="no saved answer and no decline option")


def _heard(f: Field, job: Job) -> Answer:
    where = board(job.link)
    source = f"rule: the link came from {where}"
    direct = where in {"Greenhouse", "Lever", "Ashby", "Company site", "No link",
                       "SmartRecruiters", "Workable", "iCIMS", "Jobvite", "BambooHR",
                       "Rippling", "Oracle", "Workday"}
    if f.kind in CHOICE_KINDS:
        choice = (_pick(f.options, r"company.*(site|website|page)|career", r"website")
                  if direct else _pick(f.options, re.escape(where.lower())))
        if choice is None and not direct:
            choice = _pick(f.options, r"job board", r"online")
        return Answer(FILL, choice, source) if choice else Answer(
            FLAG, source=source, note=f"no option for {where}")
    return Answer(FILL, "Company website" if direct else where, source)


# ---------- the main matcher ----------

def answer_for(f: Field, profile: dict, job: Job) -> Answer:
    label = _norm(f.label)
    if f.kind == CHECKBOX:
        return Answer(FLAG if f.required else BLANK, source="rule: never tick boxes",
                      note="checkboxes are left for you")
    for pattern, note in NEVER:
        if re.search(pattern, label):
            if f.kind == FILE and _has(label, r"cover"):
                break  # "Cover letter" uploads mention neither, but be safe
            return Answer(FLAG, source="rule: always left for you", note=note)

    name = profile.get("name") or {}
    address = profile.get("mailing_address") or {}
    current = profile.get("current") or {}
    selfid = profile.get("self_identification") or {}
    edu = profile.get("education")
    education = (edu[0] if isinstance(edu, list) and edu else edu if isinstance(edu, dict)
                 else {}) or {}

    if f.kind == FILE:
        if _has(label, r"cover"):
            return Answer(LETTER, source="cover letter")
        if _has(label, r"resume|résumé|\bcv\b|curriculum"):
            return Answer(RESUME, source="profile: resume file")
        return Answer(FLAG if f.required else BLANK, source="rule: only your resume is attached",
                      note="an upload other than your resume")
    if f.kind == "textarea" and _has(label, r"cover letter"):
        return Answer(LETTER, source="cover letter")

    rules: list[tuple[tuple[str, ...], object]] = [
        ((r"^(legal )?first name|^given name|first name$",), ("t", name.get("first"), "first name")),
        ((r"^(legal )?last name|^surname|^family name|last name$",),
         ("t", name.get("last"), "last name")),
        ((r"^preferred (first )?name",), ("t", name.get("first"), "first name")),
        ((r"^(full |legal )?name$|^your name$",),
         ("t", " ".join(x for x in (name.get("first"), name.get("last")) if x), "name")),
        ((r"e-?mail",), ("t", profile.get("email"), "email")),
        ((r"phone|mobile|cell",), ("t", profile.get("phone"), "phone")),
        ((r"linkedin",), ("t", profile.get("linkedin"), "LinkedIn")),
        ((r"website|portfolio|personal (site|url)|github",),
         ("t", profile.get("website"), "website")),
        ((r"street|address line|mailing address|^address$",),
         ("t", address.get("street"), "mailing address")),
        ((r"^zip|postal",), ("t", address.get("zip"), "mailing address zip")),
        ((r"^state|province",), ("t", address.get("state"), "mailing address state")),
        ((r"country",), ("t", profile.get("country"), "country")),
        ((r"location|city|where are you (located|based)",), ("t", profile.get("city"), "city")),
        ((r"current (company|employer)|^company$|most recent (company|employer)|^employer",),
         ("t", current.get("company"), "current company")),
        ((r"current (job )?title|^title$|current (role|position)",),
         ("t", current.get("title"), "current title")),
        ((r"school|university|college|institution",),
         ("t", education.get("school"), "education: school")),
        ((r"degree",), ("t", education.get("degree"), "education: degree")),
        ((r"discipline|field of study|major",),
         ("t", education.get("discipline"), "education: field of study")),
        ((r"sponsor|visa",), ("y", profile.get("needs_sponsorship"), "needs sponsorship")),
        ((r"authori[sz]ed to work|eligible to work|legally (able|permitted|authori)|"
          r"right to work|work authori[sz]ation",),
         ("y", profile.get("work_authorized_us"), "authorized to work in the US")),
        ((r"relocat",), ("y", profile.get("relocate"), "willing to relocate")),
        ((r"notice|start date|when can you start|availability to start",),
         ("t", profile.get("notice"), "notice")),
    ]
    for patterns, (how, value, what) in rules:
        if _has(label, *patterns):
            source = f"profile: {what}"
            return _yes_no(f, value, source) if how == "y" else _text(f, value, source)

    if _has(label, r"salary|compensation|pay (expectation|requirement)|desired (pay|rate)"):
        value = desired_salary(job.posting_text)
        if value is None:
            return Answer(FLAG, source="rule: 40% up the posted range",
                          note="no pay range in the posting")
        return Answer(FILL, value, "rule: 40% up the posted range")
    if _has(label, r"how did you (hear|find|learn)|where did you (hear|find|see)|source"):
        return _heard(f, job)
    for topic, pattern in (("gender", r"gender|\bsex\b"), ("hispanic", r"hispanic|latin"),
                           ("race", r"\brace\b|ethnic"), ("veteran", r"veteran"),
                           ("disability", r"disabilit"), ("pronouns", r"pronoun"),
                           ("sexual orientation", r"orientation"),
                           ("transgender", r"transgender")):
        if _has(label, pattern):
            return _self_id(f, selfid.get(topic.replace(" ", "_")), topic)
    return Answer(FLAG if f.required else BLANK, source="",
                  note="not something your profile answers")
