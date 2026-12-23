"""Fill one application form in an open page. Never submits.

Rule 1: nothing here clicks Submit/Apply/Send/Finish, presses the Enter key, or calls a
form's submit method. The only click is `_safe_click`, which refuses any submit-like element,
and guard.js cancels every submit while the app works. A test scans this package to
keep it that way.
"""

import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from importlib.resources import files
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .answers import BLANK, CHOICE_KINDS, FILL, FLAG, LETTER, RESUME, Answer, Field, Job, answer_for

_JS = files("jobapp.forms")
GUARD = (_JS / "guard.js").read_text(encoding="utf-8")
DISCOVER = (_JS / "discover.js").read_text(encoding="utf-8")
STATUS = (_JS / "status.js").read_text(encoding="utf-8")

FILLED, LEFT_BLANK, FLAGGED, MISMATCH = "filled", "blank", "flagged", "check"


class SubmitRefused(Exception):
    """An attempt to click something that could submit the form."""


@dataclass
class LetterFill:
    """What the letter provider hands back for a cover letter field."""
    text: str | None = None      # for a text box
    pdf: Path | None = None      # for an upload
    source: str = ""
    draft: bool = False          # written now, not yet approved by the user
    note: str = ""


@dataclass
class FieldResult:
    label: str
    kind: str
    required: bool
    status: str                  # FILLED, LEFT_BLANK, FLAGGED or MISMATCH
    value: str = ""
    source: str = ""
    note: str = ""


@dataclass
class FillResult:
    site: str
    url: str
    outcome: str                 # "Filled - review", "Needs you" or "Failed"
    reasons: list[str] = field(default_factory=list)
    fields: list[FieldResult] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    letter_draft: bool = False

    def to_json(self) -> dict:
        return asdict(self)


LetterProvider = Callable[[str], LetterFill | None]   # kind: "text" or "file"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _locator(page: Page, f: "Field | str"):
    """The field on the page: its #id or [name] when it has one, else its data key."""
    if isinstance(f, str):
        return page.locator(f'[data-jobapp-key="{f}"]').first
    if f.selector:
        return page.locator(f.selector).first
    found = page.locator(f'[data-jobapp-key="{f.key}"]')
    if found.count() == 0:          # the site re-drew the form: tag it again
        page.evaluate(DISCOVER)
    return found.first


def _safe_click(page: Page, locator) -> None:
    """The only click in this package. Refuses anything that could submit."""
    if locator.evaluate("el => window.__jobapp && window.__jobapp.isSubmitish(el)"):
        raise SubmitRefused("Refused to click a control that could submit the form.")
    locator.click(timeout=5000)


def _close_menu(page: Page) -> None:
    page.keyboard.press("Escape")   # closes a dropdown; never Enter


def _menu(page: Page, box):
    """The options of the list this box opened: its own listbox if it names one."""
    owned = box.get_attribute("aria-controls") or box.get_attribute("aria-owns")
    scope = f"#{owned} " if owned else ""
    return page.locator(f'{scope}[role="option"]:visible')


def _close_menu_and_wait(page: Page) -> None:
    _close_menu(page)
    try:
        page.wait_for_selector('[role="option"]:visible', state="hidden", timeout=1500)
    except PlaywrightError:
        pass


def _combobox_options(page: Page, f: Field) -> list[str]:
    box = _locator(page, f)
    try:
        _safe_click(page, box)
        menu = _menu(page, box)
        menu.first.wait_for(timeout=1500)
        options = [t.strip() for t in menu.all_inner_texts()]
    except PlaywrightError:
        options = []
    _close_menu_and_wait(page)
    return [o for o in options if o][:200]


STATES = dict(zip(  # kept here too for narrowing places by the user's state
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH "
    "NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(),
    ["Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut",
     "Delaware", "District of Columbia", "Florida", "Georgia", "Hawaii", "Idaho", "Illinois",
     "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine", "Maryland", "Massachusetts",
     "Michigan", "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
     "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota",
     "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina",
     "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington",
     "West Virginia", "Wisconsin", "Wyoming"]))


def _pick_option(page: Page, box, value: str, hint: str = "") -> str | None:
    """Click the one listed option matching value: exact, then starts-with, then contains.

    Several equally good matches (two Springfields) are narrowed by hint, the user's state;
    if that doesn't settle it, nothing is picked and the field is left for the user.
    Returns the text of the option clicked.
    """
    want = _norm(value)
    menu = _menu(page, box)
    try:
        menu.first.wait_for(timeout=6000)
    except PlaywrightError:
        return None
    raw = [t.strip() for t in menu.all_inner_texts()]
    texts = [_norm(t) for t in raw]
    hints = {_norm(hint), _norm(STATES.get(hint.upper().strip(), ""))} - {""}
    for test in (lambda t: t == want, lambda t: t.startswith(want), lambda t: want in t):
        found = [i for i, t in enumerate(texts) if test(t)]
        if len(found) > 1 and hints:
            found = [i for i in found if any(re.search(rf"\b{re.escape(h)}\b", texts[i])
                                             for h in hints)] or found
        if len(found) == 1:
            _safe_click(page, menu.nth(found[0]))
            return raw[found[0]]
        if found:
            _close_menu_and_wait(page)
            raise LookupError(f"several listed options match {value!r}; pick yours")
    return None


def _read_back(page: Page, f: Field, wanted: str = "") -> str:
    box = _locator(page, f)
    if f.kind == "select":
        return box.evaluate("el => el.options[el.selectedIndex] ? el.options[el.selectedIndex].text : ''")
    if f.kind == "combobox":
        return box.evaluate("""el => {
            const c = el.closest('[class*="__control"], [class*="-control"], [class*="control" i]')
                   || el.parentElement.parentElement;
            const v = c && c.querySelector('[class*="single-value"], [class*="singleValue"], '
                   + '[class*="multi-value"], [class*="multiValue"], [class*="value-container"]');
            return ((v || c) ? (v || c).innerText : '') || el.value || ''; }""")
    if f.kind == "radio":
        return page.evaluate("""(sel) => {
            const r = [...document.querySelectorAll(sel)].find(x => x.checked);
            if (!r) return '';
            const l = r.id && document.querySelector(`label[for="${CSS.escape(r.id)}"]`);
            return (l ? l.innerText : (r.closest('label') || {}).innerText) || r.value; }""",
                             f.selector or f'[data-jobapp-key="{f.key}"]')
    if f.kind == "buttons":
        return box.evaluate("""el => {
            const b = [...el.querySelectorAll('button')].find(x => x.getAttribute('aria-pressed') === 'true'
               || x.getAttribute('aria-checked') === 'true' || /active|selected|checked/i.test(x.className));
            return b ? b.innerText : '?'; }""")
    if f.kind == "file":
        # Many sites swap the upload box for the file's name once a file is attached.
        try:
            return box.evaluate("el => el.files && el.files.length ? el.files[0].name : ''",
                                timeout=1500)
        except PlaywrightError:
            return wanted if wanted and wanted in page.inner_text("body") else ""
    return box.input_value()


def _put(page: Page, f: Field, value: str | Path, hint: str = "") -> str:
    """Fill one field. Returns what the page should show afterwards."""
    box = _locator(page, f)
    if f.kind == "file":
        box.set_input_files(str(value))
        return Path(value).name
    if f.kind == "select":
        box.select_option(label=str(value))
    elif f.kind == "combobox":
        _safe_click(page, box)
        box.fill(str(value))
        picked = _pick_option(page, box, str(value), hint)
        if picked is None:
            box.fill("")
            _close_menu_and_wait(page)
            raise LookupError(f"no listed option matches {value!r}")
        return picked
    elif f.kind == "radio":
        i = f.options.index(str(value))
        page.locator(f.selector or f'[data-jobapp-key="{f.key}"]').nth(i).check()
    elif f.kind == "buttons":
        i = f.options.index(str(value))
        _safe_click(page, box.locator(f'[data-jobapp-opt="{i}"]'))
    else:
        box.fill(str(value))
    return str(value)


def _matches(f: Field, wanted: str, got: str) -> bool:
    if f.kind == "buttons" and got == "?":
        return True  # the site doesn't mark the chosen button in a way we can read
    w, g = _norm(wanted), _norm(got)
    if f.kind == "file":
        return bool(g) and (g == w or w in g)
    if f.kind == "tel":
        return re.sub(r"\D", "", w)[-10:] == re.sub(r"\D", "", g)[-10:]
    if f.kind == "combobox":   # lists often show a short form: "+1" for "United States +1"
        return bool(g) and (g == w or g in w or w in g)
    return w == g


def needs_you(page: Page) -> list[str]:
    return page.evaluate(STATUS)


def discover(page: Page) -> list[Field]:
    fields = [Field(**d) for d in page.evaluate(DISCOVER)]
    for f in fields:
        if f.kind == "combobox":
            f.options = _combobox_options(page, f)
    return fields


def fill_page(page: Page, site: str, profile: dict, job: Job, resume: Path | None,
              letters: LetterProvider) -> FillResult:
    result = FillResult(site=site, url=page.url, outcome="Filled - review")
    page.evaluate(GUARD)
    page.set_default_timeout(5000)   # a missing field fails fast instead of after 30s
    try:
        reasons = needs_you(page)
        if reasons:
            result.outcome, result.reasons = "Needs you", reasons
            return result
        fields = discover(page)
        if not fields:
            result.outcome = "Needs you"
            result.reasons = ["No application form was found on the page."]
            return result
        for f in fields:
            hint = (profile.get("mailing_address") or {}).get("state") or ""
            result.fields.append(_fill_one(page, f, answer_for(f, profile, job), resume,
                                           letters, result, hint))
        time.sleep(0.3)
        late = needs_you(page)
        if late:
            result.outcome, result.reasons = "Needs you", late
    finally:
        result.blocked = page.evaluate("() => window.__jobapp ? window.__jobapp.blocked : []")
        page.evaluate("() => { if (window.__jobapp) window.__jobapp.on = false; }")
        page.set_default_timeout(30000)
    if any(r.status == FLAGGED and r.required for r in result.fields):
        result.reasons.append("Some required questions are left for you.")
    return result


def _fill_one(page: Page, f: Field, ans: Answer, resume: Path | None, letters: LetterProvider,
              result: FillResult, hint: str = "") -> FieldResult:
    out = FieldResult(label=f.label, kind=f.kind, required=f.required, status=LEFT_BLANK,
                      source=ans.source, note=ans.note)
    value: str | Path | None = ans.value
    if ans.action == RESUME:
        if resume is None or not resume.is_file():
            out.status, out.note = FLAGGED, "set your resume file in Settings > Profile"
            return out
        value, out.value = resume, resume.name
    elif ans.action == LETTER:
        provided = letters("file" if f.kind == "file" else "text")
        if provided is None or (f.kind == "file" and not provided.pdf) or (
                f.kind != "file" and not provided.text):
            out.status = FLAGGED
            out.note = (provided.note if provided else "") or "no cover letter for this job"
            return out
        value = provided.pdf if f.kind == "file" else provided.text
        out.value = provided.pdf.name if f.kind == "file" else "(cover letter text)"
        out.source = provided.source
        if provided.draft:
            result.letter_draft = True
            out.note = "Draft: review"
    elif ans.action in (BLANK, FLAG):
        out.status = FLAGGED if ans.action == FLAG else LEFT_BLANK
        return out
    if value in (None, ""):
        out.status = FLAGGED
        return out
    try:
        if f.kind in CHOICE_KINDS and f.kind != "combobox" and str(value) not in f.options:
            raise LookupError(f"{value!r} isn't one of the choices")
        shown = _put(page, f, value, hint)
        got = _read_back(page, f, shown)
    except SubmitRefused:
        raise
    except (PlaywrightError, LookupError, ValueError) as e:
        out.status, out.note = FLAGGED, f"couldn't fill: {str(e).strip(chr(39)+chr(34)).splitlines()[0][:120]}"
        return out
    if f.kind == "combobox" and shown:
        out.value = shown   # the option the page settled on
    elif not out.value:
        out.value = str(value)
    out.status = FILLED if _matches(f, shown, got) else MISMATCH
    if out.status == MISMATCH:
        out.note = f"the page shows {got.strip()[:80]!r}"
    return out


__all__ = ["FILL", "FillResult", "FieldResult", "LetterFill", "SubmitRefused", "discover",
           "fill_page", "needs_you"]
