"""The app's own Chrome: the user's installed Chrome with a separate, empty profile.

The profile has no sign-ins or saved passwords, so the app can never act inside the
user's accounts. Chrome is started once and left running; the app connects, fills a tab
and disconnects, leaving the window open for the user to review and submit.
"""

import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from jobapp.config import DATA_DIR

PROFILE = DATA_DIR / "chrome-profile"


class ChromeMissing(Exception):
    pass


def chrome_path() -> str | None:
    if sys.platform.startswith("win"):
        roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        for root in filter(None, roots):
            exe = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if exe.is_file():
                return str(exe)
        return shutil.which("chrome")
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if found := shutil.which(name):
            return found
    return None


def _port_file(profile: Path) -> Path:
    return profile / "DevToolsActivePort"


def _alive(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2):
            return True
    except (URLError, OSError, ValueError):
        return False


def _read_port(profile: Path) -> int | None:
    try:
        return int(_port_file(profile).read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def ensure_chrome(profile: Path = PROFILE, timeout: float = 20, headless: bool = False) -> int:
    """The debugging port of the app's Chrome, starting it if it isn't running."""
    port = _read_port(profile)
    if port and _alive(port):
        return port
    exe = chrome_path()
    if exe is None:
        raise ChromeMissing("Form filling needs Google Chrome. Install it, then try again.")
    profile.mkdir(parents=True, exist_ok=True)
    _port_file(profile).unlink(missing_ok=True)
    args = [exe, f"--user-data-dir={profile}", "--remote-debugging-port=0",
            "--remote-debugging-address=127.0.0.1", "--no-first-run",
            "--no-default-browser-check", "--disable-features=AutofillServerCommunication",
            *(["--headless=new"] if headless else []), "about:blank"]
    flags = {}
    if sys.platform.startswith("win"):
        flags["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        flags["start_new_session"] = True
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, **flags)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        port = _read_port(profile)
        if port and _alive(port):
            return port
        time.sleep(0.25)
    raise ChromeMissing("Chrome didn't start. Close any Chrome window Job Tracker opened "
                        "earlier and try again.")


@contextmanager
def open_tab(url: str, profile: Path = PROFILE, headless: bool = False):
    """A new tab in the app's Chrome at url. On exit the app lets go; the tab stays open."""
    from playwright.sync_api import sync_playwright
    port = ensure_chrome(profile, headless=headless)
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:  # noqa: BLE001 - busy pages never go quiet; fill what has loaded
            pass
        try:
            yield page
        finally:
            page.bring_to_front()
    # Leaving sync_playwright only disconnects: Chrome and the tab keep running.

