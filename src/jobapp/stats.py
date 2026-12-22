"""Numbers for the Insights page, from a frame made by `tracker.load_frame`."""

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from .colors import AGE_DAYS
from .constants import (AWAITING_STATUSES, INTERVIEW_REASONS, INTERVIEW_STATUSES,
                        NOT_APPLIED_STATUSES, RESPONSE_STATUSES)

FEW = 10  # a rate resting on fewer applications than this is marked "few"
AGE_BUCKETS = [(0, 7, "0-7 days"), (8, 14, "8-14 days"), (15, AGE_DAYS - 1, f"15-{AGE_DAYS - 1} days"),
               (AGE_DAYS, 10**6, f"{AGE_DAYS}+ days")]
FOLLOW_UP_DAYS = 14


def is_stale(status: str | None, submitted: date | None, today: date) -> bool:
    """The sheet's 35-day highlight, as the user applies it: old and no response yet."""
    if submitted is None or status in RESPONSE_STATUSES or status in NOT_APPLIED_STATUSES:
        return False
    return (today - submitted).days >= AGE_DAYS


def applied(df: pd.DataFrame) -> pd.DataFrame:
    return df[~df["status"].isin(NOT_APPLIED_STATUSES)]


def had_interview(df: pd.DataFrame) -> pd.Series:
    return df["status"].isin(INTERVIEW_STATUSES) | df["rejection_reason"].isin(INTERVIEW_REASONS)


@dataclass
class Tiles:
    applied: int
    last_7_days: int
    responses: int
    interviews: int
    awaiting: int

    @property
    def response_rate(self) -> float:
        return self.responses / self.applied if self.applied else 0.0


def tiles(df: pd.DataFrame, today: date) -> Tiles:
    a = applied(df)
    week_ago = today - timedelta(days=6)
    recent = a["date_submitted"].map(lambda d: d is not None and not pd.isna(d) and d >= week_ago)
    return Tiles(
        applied=len(a),
        last_7_days=int(recent.sum()),
        responses=int(a["status"].isin(RESPONSE_STATUSES).sum()),
        interviews=int(had_interview(a).sum()),
        awaiting=int(a["status"].isin(AWAITING_STATUSES).sum()),
    )


def rate_label(n: int, total: int) -> str:
    if not total:
        return "-"
    return f"{n / total:.0%} ({n} of {total})"


def per_week(df: pd.DataFrame) -> pd.DataFrame:
    dates = applied(df)["date_submitted"].dropna()
    weeks = dates.map(lambda d: d - timedelta(days=d.weekday()))
    out = weeks.value_counts().sort_index().rename_axis("week").reset_index(name="applications")
    return out


def outcomes(df: pd.DataFrame) -> pd.DataFrame:
    return (applied(df)["status"].value_counts().rename_axis("status")
            .reset_index(name="applications"))


def rate_table(df: pd.DataFrame, by: str) -> pd.DataFrame:
    """Interview and response rate per group, with the counts beside each rate."""
    a = applied(df).assign(interview=had_interview, response=lambda d: d["status"].isin(
        RESPONSE_STATUSES))
    g = a.groupby(by).agg(applied=("id", "size"), interviews=("interview", "sum"),
                          responses=("response", "sum")).reset_index()
    g["interview rate"] = [rate_label(int(n), int(t)) for n, t in zip(g.interviews, g.applied)]
    g["response rate"] = [rate_label(int(n), int(t)) for n, t in zip(g.responses, g.applied)]
    g["few"] = g["applied"] < FEW
    return g.sort_values("applied", ascending=False, ignore_index=True)


def pending(df: pd.DataFrame, today: date) -> pd.DataFrame:
    p = df[df["status"].isin(AWAITING_STATUSES) & df["date_submitted"].notna()].copy()
    p["days"] = p["date_submitted"].map(lambda d: (today - d).days)
    return p


def age_buckets(df: pd.DataFrame, today: date) -> pd.DataFrame:
    days = pending(df, today)["days"]
    return pd.DataFrame({
        "age": [label for _, _, label in AGE_BUCKETS],
        "applications": [int(days.between(lo, hi).sum()) for lo, hi, _ in AGE_BUCKETS],
    })


def follow_ups(df: pd.DataFrame, today: date) -> pd.DataFrame:
    """Pending 14+ days and not followed up yet, oldest first."""
    p = pending(df, today)
    p = p[(p["days"] >= FOLLOW_UP_DAYS) & (p["status"] != "Sent Follow Up Email")]
    return p.sort_values("days", ascending=False, ignore_index=True)
