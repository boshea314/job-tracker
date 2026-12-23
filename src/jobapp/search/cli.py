"""jobapp-search: run the saved searches from the command line (for testing)."""

import argparse
import sys

from sqlalchemy.orm import Session

from jobapp import config
from jobapp.db import open_database, resolve_url

from .daily import prefill
from .run import run_search
from .searches import get_options


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run your saved job searches once.")
    ap.add_argument("--prefill", action="store_true",
                    help="also fill each new job's form in Chrome, as the app does")
    ap.add_argument("--no-hiringcafe", action="store_true", help="skip the hiring.cafe feed")
    args = ap.parse_args(argv)
    engine, _ = open_database(resolve_url(config.load()))
    with Session(engine) as s:
        options = get_options(s)
    reader = None
    if options.hiringcafe_feed and not args.no_hiringcafe:
        from .hiringcafe import read_feed
        reader = lambda: read_feed(options.hiringcafe_feed)  # noqa: E731
    try:
        report = run_search(engine, hiringcafe=reader)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(report.summary())
    for line in report.board_errors + report.needs_you:
        print("  " + line)
    if args.prefill and report.added:
        runs, problems = prefill(engine, report.added, options.prefill_limit)
        print(f"Filled {len(runs)} form(s); tabs are open in Chrome.")
        for p in problems:
            print("  " + p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
