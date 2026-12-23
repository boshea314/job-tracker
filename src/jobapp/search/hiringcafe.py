"""The user's hiring.cafe saved feed, read with a sign-in the user made by hand.

hiring.cafe has no API. The app keeps a Chrome profile just for it, separate from the
form-filling profile. The user signs in there themselves; the app never types a password.
Reading only collects job links from the feed page: nothing is clicked or filled.
"""

from pathlib import Path

from jobapp.config import DATA_DIR
from jobapp.forms.chrome import ensure_chrome

PROFILE = DATA_DIR / "chrome-hiringcafe"
SIGN_IN = "https://hiringcafe.com/auth"
SIGNED_OUT = "Sign in to hiring.cafe in Settings > Searches, then run the search again."

LINKS_JS = """() => [...document.querySelectorAll('a[href]')].map(a => a.href)"""
SIGNED_OUT_JS = """() => !!document.querySelector('a[href="/auth"], a[href^="/auth?"]')
    && /saved searches will appear here|sign in/i.test(document.body.innerText)"""


def open_sign_in(profile: Path = PROFILE) -> None:
    """Open hiring.cafe's sign-in page in the app's hiring.cafe Chrome window, for the user."""
    from playwright.sync_api import sync_playwright
    port = ensure_chrome(profile)
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        page.goto(SIGN_IN, wait_until="domcontentloaded", timeout=45000)
        page.bring_to_front()


def read_feed(feed: str, profile: Path = PROFILE, scrolls: int = 8) -> tuple[list[str], str | None]:
    """(every link on the feed page, a needs-you reason or None)."""
    if not feed:
        return [], None
    from playwright.sync_api import Error as PlaywrightError, sync_playwright
    port = ensure_chrome(profile, headless=False)
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        try:
            page.goto(feed, wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except PlaywrightError:
                pass
            if page.evaluate(SIGNED_OUT_JS):
                return [], SIGNED_OUT
            links: dict[str, None] = {}
            for _ in range(scrolls):     # the feed loads more jobs as it scrolls
                links.update(dict.fromkeys(page.evaluate(LINKS_JS)))
                page.mouse.wheel(0, 4000)
                page.wait_for_timeout(1200)
            links.update(dict.fromkeys(page.evaluate(LINKS_JS)))
            return list(links), None
        except PlaywrightError:
            return [], "hiring.cafe didn't load. Try again later."
        finally:
            page.close()
