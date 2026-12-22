"""Entry point: page setup and navigation."""

from pathlib import Path

import streamlit as st

here = Path(__file__).parent
st.set_page_config(page_title="Job tracker", layout="wide")
page = st.navigation([
    st.Page(here / "tracker_page.py", title="Tracker", default=True),
    st.Page(here / "insights_page.py", title="Insights"),
])
page.run()
