"""Insights page: tiles, trends, rates with their counts, follow-ups, data quality."""

from datetime import date
from types import SimpleNamespace

import altair as alt
import pandas as pd
import streamlit as st
from sqlalchemy.orm import Session

from jobapp import stats
from jobapp.app.db import engine
from jobapp.colors import STATUS_COLORS
from jobapp.quality import problems, shared_links
from jobapp.tracker import load_frame

today = date.today()
with Session(engine()) as session:
    df = load_frame(session)

st.title("Insights")

# ---------- tiles ----------
t = stats.tiles(df, today)
cols = st.columns(5)
cols[0].metric("Total applied", t.applied)
cols[1].metric("Last 7 days", t.last_7_days)
cols[2].metric("Response rate", f"{t.response_rate:.0%}", help=(
    "Rejected, Interviewing or an Offer status. Ghosted and Submitted - Pending Response "
    "are not responses."))
cols[2].caption(f"{t.responses} of {t.applied}")
cols[3].metric("Interviews", t.interviews, help=(
    "Interviewing or an Offer status, plus rejections after a 1st, middle or final round."))
cols[4].metric("Awaiting reply", t.awaiting)

# ---------- per week ----------
st.subheader("Applications per week")
weekly = stats.per_week(df)
st.altair_chart(alt.Chart(weekly).mark_bar().encode(
    x=alt.X("week:T", title="Week starting"),
    y=alt.Y("applications:Q", title="Applications"),
    tooltip=[alt.Tooltip("week:T", format="%m/%d/%Y"), "applications:Q"],
).properties(height=220), width="stretch")


def rate_view(table: pd.DataFrame, label: str) -> None:
    show = table.rename(columns={table.columns[0]: label})
    show["few"] = show["few"].map({True: "few", False: ""})
    st.dataframe(show[[label, "applied", "interview rate", "response rate", "few"]],
                 hide_index=True, width="stretch",
                 column_config={"few": st.column_config.TextColumn(
                     "", help=f"Fewer than {stats.FEW} applications: read with care")})


# ---------- outcomes and rates ----------
left, right = st.columns(2)
with left:
    st.subheader("Outcomes by status")
    out = stats.outcomes(df)
    domain = list(out["status"])
    st.altair_chart(alt.Chart(out).mark_bar().encode(
        y=alt.Y("status:N", sort="-x", title=None),
        x=alt.X("applications:Q", title="Applications"),
        color=alt.Color("status:N", legend=None, scale=alt.Scale(
            domain=domain, range=[STATUS_COLORS.get(s, ("#999999",))[0] for s in domain])),
        tooltip=["status:N", "applications:Q"],
    ).properties(height=40 + 28 * len(out)), width="stretch")
with right:
    st.subheader("By job board")
    rate_view(stats.rate_table(df, "board"), "Board")
    st.subheader("By role family")
    rate_view(stats.rate_table(df, "family"), "Role family")

# ---------- pending ----------
left, right = st.columns([2, 3])
with left:
    st.subheader("Pending applications by age")
    buckets = stats.age_buckets(df, today)
    st.altair_chart(alt.Chart(buckets).mark_bar().encode(
        x=alt.X("age:N", sort=list(buckets["age"]), title=None),
        y=alt.Y("applications:Q", title="Applications"),
        tooltip=["age:N", "applications:Q"],
    ).properties(height=240), width="stretch")
with right:
    follow = stats.follow_ups(df, today)
    st.subheader(f"Follow up ({len(follow)})")
    st.caption(f"Waiting {stats.FOLLOW_UP_DAYS}+ days with no follow-up sent, oldest first.")
    st.dataframe(follow[["company", "role", "days", "date_submitted", "link"]], hide_index=True,
                 width="stretch", height=240, column_config={
                     "company": "Company", "role": "Role", "days": "Days",
                     "date_submitted": st.column_config.DateColumn("Submitted",
                                                                   format="MM/DD/YYYY"),
                     "link": st.column_config.LinkColumn("Link", display_text="open")})

# ---------- salary ----------
st.subheader("Salary ranges by role family")
st.caption("Each line is one application, low to high. Yearly and hourly are kept apart.")


def salary_chart(period: str, title: str, unit: str) -> None:
    rows = df[(df["salary_period"] == period)].copy()
    rows["low"] = rows["low_salary"].fillna(rows["high_salary"])
    rows["high"] = rows["high_salary"].fillna(rows["low_salary"])
    rows = rows.dropna(subset=["low"])
    rows = rows[rows["low"] > 0]
    if rows.empty:
        st.info(f"No {title.lower()} salaries yet.")
        return
    counts = rows["family"].value_counts()
    rows["family_n"] = rows["family"].map(lambda f: f"{f} ({counts[f]})")
    base = alt.Chart(rows).encode(y=alt.Y("family_n:N", title=None))
    lines = base.mark_rule(opacity=0.35, strokeWidth=6).encode(
        x=alt.X("low:Q", title=unit, axis=alt.Axis(format="$,.0f"),
                scale=alt.Scale(zero=False)), x2="high:Q",
        tooltip=["company:N", "role:N", alt.Tooltip("low:Q", format="$,.0f"),
                 alt.Tooltip("high:Q", format="$,.0f")])
    st.markdown(f"**{title}**")
    st.altair_chart(lines.properties(height=40 + 34 * rows["family_n"].nunique()),
                    width="stretch")


left, right = st.columns(2)
with left:
    salary_chart("year", "Yearly", "Per year")
with right:
    salary_chart("hour", "Hourly", "Per hour")

# ---------- data quality ----------
st.subheader("Data quality")
shared = shared_links(df.itertuples())
issues = []
for r in df.itertuples():
    row = SimpleNamespace(**{k: (None if pd.isna(v) else v) if not isinstance(v, str) else v
                             for k, v in r._asdict().items()})
    for p in problems(row) + ([shared[r.id]] if r.id in shared else []):
        issues.append({"sheet row": r.sheet_row, "company": r.company, "role": r.role,
                       "problem": p})
if issues:
    st.caption("Fix these in the Tracker grid; a row leaves this list once it's fixed.")
    st.dataframe(pd.DataFrame(issues).sort_values("sheet row", na_position="last"),
                 hide_index=True, width="stretch",
                 column_config={"sheet row": st.column_config.NumberColumn(format="%d")})
else:
    st.success("Nothing to fix.")
