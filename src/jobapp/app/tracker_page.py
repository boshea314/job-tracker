"""Tracker page: the sheet's grid, editable, with filters and "Add job"."""

from datetime import date

import pandas as pd
import streamlit as st
from sqlalchemy.orm import Session

from jobapp.app.db import engine
from jobapp.colors import AGE_HIGHLIGHT, REJECTION_COLORS, STATUS_COLORS
from jobapp.constants import PAY_PERIODS, REJECTION_REASONS, STATUSES
from jobapp.stats import is_stale
from jobapp.tracker import add_application, find_duplicates, load_frame, save_grid_edits

# Streamlit only colors read-only cells, so each dropdown gets a read-only swatch beside it,
# and the 35-day shading goes on the read-only Days column.
GRID_COLUMNS = ["id", "company", "status_swatch", "status", "role", "low_salary", "high_salary",
                "date_submitted", "link", "reason_swatch", "rejection_reason", "notes",
                "salary_period", "board", "days"]


def _state(name: str, default):
    return st.session_state.setdefault(name, default)


# ---------- filters ----------

def _filters(df: pd.DataFrame) -> pd.DataFrame:
    sb = st.sidebar
    sb.header("Filters")
    present = [s for s in STATUSES if s in set(df["status"])]
    statuses = sb.multiselect("Status", present, placeholder="All statuses")
    dated = df["date_submitted"].dropna()
    span = (dated.min(), dated.max()) if len(dated) else (date.today(), date.today())
    picked = sb.date_input("Date submitted", value=span, format="MM/DD/YYYY")
    search = sb.text_input("Search company or role")
    boards = sb.multiselect("Job board", sorted(set(df["board"])), placeholder="All boards")
    pay = sb.radio("Pay", ["All", "Yearly", "Hourly", "No salary"], horizontal=True)

    out = df
    if statuses:
        out = out[out["status"].isin(statuses)]
    if isinstance(picked, tuple) and len(picked) == 2 and tuple(picked) != tuple(span):
        lo, hi = picked
        out = out[out["date_submitted"].map(lambda d: d is not None and lo <= d <= hi)]
    if search.strip():
        s = search.strip().lower()
        hit = out["company"].str.lower().str.contains(s, regex=False) | out["role"].fillna(
            "").str.lower().str.contains(s, regex=False)
        out = out[hit]
    if boards:
        out = out[out["board"].isin(boards)]
    if pay == "No salary":
        out = out[out["salary_period"].isna()]
    elif pay in ("Yearly", "Hourly"):
        period = "year" if pay == "Yearly" else "hour"
        out = out[out["salary_period"] == period]
        top = out[["low_salary", "high_salary"]].max(axis=1)
        bottom = out[["low_salary", "high_salary"]].min(axis=1)
        if len(top.dropna()):
            ceiling = float(top.max())
            unit = 1000 if period == "year" else 1
            label = "Salary ($k a year)" if period == "year" else "Pay ($ an hour)"
            lo, hi = sb.slider(label, 0, int(ceiling // unit) + 1,
                               (0, int(ceiling // unit) + 1))
            out = out[(top >= lo * unit) & (bottom <= hi * unit)]
    return out


# ---------- add job ----------

def _add_job() -> None:
    pending = st.session_state.get("pending_add")
    with st.expander("Add job", expanded=pending is not None):
        with st.form("add_job", clear_on_submit=False):
            link = st.text_input("Link to job req")
            c1, c2 = st.columns(2)
            company = c1.text_input("Company")
            role = c2.text_input("Role")
            c1, c2, c3, c4, c5 = st.columns([3, 2, 2, 2, 1])
            status = c1.selectbox("Application status", STATUSES, index=None,
                                  placeholder="Choose status")
            submitted = c2.date_input("Date submitted", value=None, format="MM/DD/YYYY")
            low = c3.number_input("Low salary", value=None, min_value=0.0, step=1000.0)
            high = c4.number_input("High salary", value=None, min_value=0.0, step=1000.0)
            period = c5.selectbox("Pay", ["auto", *PAY_PERIODS])
            notes = st.text_input("Notes/Contact")
            go = st.form_submit_button("Add job")
        if go:
            values = dict(link=link, company=company, role=role, status=status,
                          date_submitted=submitted, low_salary=low, high_salary=high,
                          notes=notes)
            if period != "auto":
                values["salary_period"] = period
            if not company.strip() or status is None:
                st.error("Company and status are needed.")
                return
            with Session(engine()) as s:
                dups = find_duplicates(s, link, company, role)
                found = [(d.reason, d.app.company, d.app.role, d.app.status,
                          d.app.date_submitted) for d in dups]
            if found:
                st.session_state["pending_add"] = {"values": values, "found": found}
                st.rerun()
            _save_new(values)
        if pending:
            st.warning("Possible duplicate:")
            for reason, comp, rl, stat, when in pending["found"]:
                when = when.strftime("%m/%d/%Y") if when else "no date"
                st.write(f"- {comp} · {rl or 'no role'} · {stat} · {when} ({reason})")
            row = st.container(horizontal=True)
            if row.button("Add anyway", type="primary"):
                del st.session_state["pending_add"]
                _save_new(pending["values"])
            if row.button("Cancel"):
                del st.session_state["pending_add"]
                st.rerun()


def _save_new(values: dict) -> None:
    try:
        with Session(engine()) as s, s.begin():
            app = add_application(s, **values)
            name = app.company
    except ValueError as e:
        st.error(str(e))
        return
    st.session_state["flash"] = f"Added {name}."
    _bump_grid()
    st.rerun()


# ---------- grid ----------

def _bump_grid() -> None:
    st.session_state["grid_version"] = _state("grid_version", 0) + 1


def _swatch(colors: dict[str, tuple[str, str]], value) -> str:
    return f"background-color: {colors[value][0]}" if value in colors else ""


def _styled(view: pd.DataFrame, stale: pd.Series):
    bg, weight = AGE_HIGHLIGHT

    def row_style(row):
        styles = {
            "status_swatch": _swatch(STATUS_COLORS, row["status"]),
            "reason_swatch": _swatch(REJECTION_COLORS, row["rejection_reason"]),
            "days": f"background-color: {bg}; color: #000000; font-weight: {weight}"
                    if stale[row.name] else "",
        }
        return [styles.get(col, "") for col in row.index]

    return view.style.apply(row_style, axis=1)


def _save_edits(ids: list[int], key: str) -> None:
    edits = st.session_state[key].get("edited_rows", {})
    saved, errors = save_grid_edits(lambda: Session(engine()), ids, edits)
    st.session_state["edit_errors"] = errors
    if saved:
        st.session_state["flash"] = "Saved."
    _bump_grid()  # start the grid fresh from the database


def _grid(df: pd.DataFrame) -> None:
    today = date.today()
    view = df.assign(days=df["date_submitted"].map(
        lambda d: (today - d).days if d is not None else None).astype("Int64"))
    view = view.assign(status_swatch="", reason_swatch="")[GRID_COLUMNS].reset_index(drop=True)
    stale = pd.Series([is_stale(s, d, today) for s, d in
                       zip(view["status"], view["date_submitted"])], index=view.index)
    st.caption(f"{len(view)} of {_state('total_rows', len(view))} shown · "
               f"{int(stale.sum())} with no response after 35+ days (shaded)")
    key = f"grid_{_state('grid_version', 0)}"
    st.data_editor(
        _styled(view, stale),
        key=key,
        on_change=_save_edits,
        args=([int(i) for i in view["id"]], key),
        hide_index=True,
        num_rows="fixed",
        height=720,
        width="stretch",
        column_config={
            "id": None,
            "company": st.column_config.TextColumn("Company", required=True),
            "status_swatch": st.column_config.TextColumn(" ", disabled=True, width=12),
            "reason_swatch": st.column_config.TextColumn(" ", disabled=True, width=12),
            "status": st.column_config.SelectboxColumn(
                "Application Status", options=STATUSES, required=True, width="medium"),
            "role": st.column_config.TextColumn("Role", width="medium"),
            "low_salary": st.column_config.NumberColumn("Low Salary", format="dollar",
                                                        min_value=0),
            "high_salary": st.column_config.NumberColumn("High Salary", format="dollar",
                                                         min_value=0),
            "date_submitted": st.column_config.DateColumn("Date Submitted",
                                                          format="MM/DD/YYYY"),
            "link": st.column_config.LinkColumn("Link to Job Req", width="small"),
            "rejection_reason": st.column_config.SelectboxColumn(
                "Rejection Reason", options=REJECTION_REASONS, width="medium"),
            "notes": st.column_config.TextColumn("Notes/Contact", width="medium"),
            "salary_period": st.column_config.SelectboxColumn("Pay", options=PAY_PERIODS,
                                                              width="small"),
            "board": st.column_config.TextColumn("Board", disabled=True, width="small"),
            "days": st.column_config.NumberColumn("Days", disabled=True, width="small"),
        },
    )


# ---------- page ----------

st.title("Tracker")
if msg := st.session_state.pop("flash", None):
    st.toast(msg)
for err in st.session_state.pop("edit_errors", []):
    st.error(f"Not saved: {err}")

show_missing = st.sidebar.checkbox("Show rows no longer in the sheet")
with Session(engine()) as session:
    frame = load_frame(session, include_missing=show_missing)
st.session_state["total_rows"] = len(frame)
_add_job()
_grid(_filters(frame))
