"""`uv run jobapp`: start the dashboard in the browser, the same way on Linux and Windows."""

import sys
from pathlib import Path


def main() -> None:
    from streamlit.web import cli

    app = Path(__file__).with_name("main.py")
    # Options go before the script path; anything after it would go to the script.
    sys.argv = ["streamlit", "run", "--server.address=localhost",
                "--browser.gatherUsageStats=false", *sys.argv[1:], str(app)]
    sys.exit(cli.main())
