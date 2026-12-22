"""One engine per app process; a short session per read or save."""

import streamlit as st
from sqlalchemy.engine import Engine

from jobapp.models import get_engine


@st.cache_resource
def engine() -> Engine:
    return get_engine()
