"""The Insights page: same content as milestone 2, drawn with Qt."""

from datetime import date

import pandas as pd
from PySide6.QtCharts import (QBarCategoryAxis, QBarSeries, QBarSet, QChart, QChartView,
                              QHorizontalStackedBarSeries, QValueAxis)
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp import stats
from jobapp.colors import STATUS_COLORS
from jobapp.quality import data_quality
from jobapp.tracker import load_frame

ACCENT = QColor("#4C78A8")


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setPointSize(font.pointSize() + 3)
    font.setBold(True)
    label.setFont(font)
    return label


def _tile(title: str, value: str, note: str = "", tip: str = "") -> QFrame:
    frame = QFrame()
    frame.setFrameShape(QFrame.Shape.StyledPanel)
    frame.setToolTip(tip)
    box = QVBoxLayout(frame)
    t, v = QLabel(title), QLabel(value)
    f = v.font()
    f.setPointSize(f.pointSize() + 12)
    v.setFont(f)
    box.addWidget(t)
    box.addWidget(v)
    if note:
        box.addWidget(QLabel(note))
    return frame


def _table(df: pd.DataFrame, headers: dict[str, str], height: int | None = None) -> QTableWidget:
    t = QTableWidget(len(df), len(headers))
    t.setHorizontalHeaderLabels(list(headers.values()))
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    for r, (_, row) in enumerate(df.iterrows()):
        for c, key in enumerate(headers):
            v = row[key]
            if isinstance(v, date):
                v = v.strftime("%m/%d/%Y")
            elif v is None or (isinstance(v, float) and pd.isna(v)):
                v = ""
            elif isinstance(v, float) and v.is_integer():
                v = int(v)
            t.setItem(r, c, QTableWidgetItem(str(v)))
    if height:
        t.setMinimumHeight(height)
    return t


def _chart_view(chart: QChart, height: int) -> QChartView:
    chart.legend().hide()
    chart.setMargins(chart.margins() * 0)
    view = QChartView(chart)
    view.setRenderHint(QPainter.RenderHint.Antialiasing)
    view.setMinimumHeight(height)
    return view


def weekly_chart(weekly: pd.DataFrame) -> QChartView:
    bars = QBarSet("Applications")
    bars.setColor(ACCENT)
    labels = []
    for _, r in weekly.iterrows():
        bars.append(int(r["applications"]))
        labels.append(r["week"].strftime("%m/%d"))
    series = QBarSeries()
    series.append(bars)
    chart = QChart()
    chart.addSeries(series)
    x = QBarCategoryAxis()
    x.append(labels)
    x.setLabelsAngle(-60)
    y = QValueAxis()
    y.setLabelFormat("%d")
    y.setRange(0, max([int(v) for v in weekly["applications"]] + [1]))
    chart.addAxis(x, Qt.AlignmentFlag.AlignBottom)
    chart.addAxis(y, Qt.AlignmentFlag.AlignLeft)
    series.attachAxis(x)
    series.attachAxis(y)
    return _chart_view(chart, 240)


def outcomes_chart(out: pd.DataFrame) -> QChartView:
    """One colored bar per status, in the sheet's colors."""
    statuses = list(out["status"])[::-1]
    series = QHorizontalStackedBarSeries()
    for status in statuses:
        s = QBarSet(status)
        s.setColor(QColor(STATUS_COLORS.get(status, ("#999999",))[0]))
        for other in statuses:
            s.append(int(out.loc[out["status"] == status, "applications"].iloc[0])
                     if other == status else 0)
        series.append(s)
    series.setLabelsVisible(False)
    chart = QChart()
    chart.addSeries(series)
    y = QBarCategoryAxis()
    y.append([f"{s} ({int(out.loc[out['status'] == s, 'applications'].iloc[0])})"
              for s in statuses])
    x = QValueAxis()
    x.setLabelFormat("%d")
    chart.addAxis(y, Qt.AlignmentFlag.AlignLeft)
    chart.addAxis(x, Qt.AlignmentFlag.AlignBottom)
    series.attachAxis(x)
    series.attachAxis(y)
    return _chart_view(chart, 60 + 30 * len(statuses))


def buckets_chart(buckets: pd.DataFrame) -> QChartView:
    bars = QBarSet("Pending")
    bars.setColor(ACCENT)
    for v in buckets["applications"]:
        bars.append(int(v))
    series = QBarSeries()
    series.append(bars)
    series.setLabelsVisible(True)
    chart = QChart()
    chart.addSeries(series)
    x = QBarCategoryAxis()
    x.append(list(buckets["age"]))
    y = QValueAxis()
    y.setLabelFormat("%d")
    y.setRange(0, max([int(v) for v in buckets["applications"]] + [1]))
    chart.addAxis(x, Qt.AlignmentFlag.AlignBottom)
    chart.addAxis(y, Qt.AlignmentFlag.AlignLeft)
    series.attachAxis(x)
    series.attachAxis(y)
    return _chart_view(chart, 240)


class SalaryRanges(QWidget):
    """Each application drawn as a line from low to high salary, one row per role family."""

    ROW, LEFT, PAD = 30, 210, 14

    def __init__(self, rows: pd.DataFrame, unit: str, parent=None):
        super().__init__(parent)
        rows = rows.copy()
        rows["low"] = rows["low_salary"].fillna(rows["high_salary"])
        rows["high"] = rows["high_salary"].fillna(rows["low_salary"])
        self.rows = rows[(rows["low"] > 0)].dropna(subset=["low"])
        self.unit = unit
        self.families = list(self.rows["family"].value_counts().index)
        self.setMinimumHeight(self.ROW * max(len(self.families), 1) + 40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.rows.empty:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No salaries yet")
            return
        lo, hi = float(self.rows["low"].min()), float(self.rows["high"].max())
        span = (hi - lo) or 1.0
        width = self.width() - self.LEFT - self.PAD
        x = lambda v: self.LEFT + (float(v) - lo) / span * width
        counts = self.rows["family"].value_counts()
        line = QColor(ACCENT)
        line.setAlpha(90)
        for i, fam in enumerate(self.families):
            y = 10 + i * self.ROW + self.ROW / 2
            p.setPen(self.palette().text().color())
            p.drawText(QRectF(0, y - 10, self.LEFT - 8, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{fam} ({counts[fam]})")
            p.setPen(QPen(line, 6, cap=Qt.PenCapStyle.RoundCap))
            for _, r in self.rows[self.rows["family"] == fam].iterrows():
                p.drawLine(int(x(r["low"])), int(y), int(x(r["high"])), int(y))
        p.setPen(self.palette().text().color())
        base = 10 + len(self.families) * self.ROW + 14
        fmt = (lambda v: f"${v / 1000:,.0f}k") if self.unit == "year" else (lambda v: f"${v:,.0f}")
        for frac in (0, 0.25, 0.5, 0.75, 1):
            v = lo + span * frac
            p.drawText(QRectF(x(v) - 40, base - 8, 80, 16), Qt.AlignmentFlag.AlignCenter, fmt(v))


class InsightsView(QScrollArea):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.setWidgetResizable(True)
        self.refresh()

    def refresh(self, today: date | None = None) -> None:
        today = today or date.today()
        with Session(self.engine) as s:
            df = load_frame(s)
        page = QWidget()
        layout = QVBoxLayout(page)

        t = stats.tiles(df, today)
        tiles = QHBoxLayout()
        tiles.addWidget(_tile("Total applied", str(t.applied)))
        tiles.addWidget(_tile("Last 7 days", str(t.last_7_days)))
        tiles.addWidget(_tile("Response rate", f"{t.response_rate:.0%}",
                              f"{t.responses} of {t.applied}",
                              "Rejected, Interviewing or an Offer status. Ghosted and "
                              "Submitted - Pending Response are not responses."))
        tiles.addWidget(_tile("Interviews", str(t.interviews), "",
                              "Interviewing or an Offer status, plus rejections after a 1st, "
                              "middle or final round."))
        tiles.addWidget(_tile("Awaiting reply", str(t.awaiting)))
        layout.addLayout(tiles)

        layout.addWidget(_heading("Applications per week"))
        layout.addWidget(weekly_chart(stats.per_week(df)))

        grid = QGridLayout()
        grid.addWidget(_heading("Outcomes by status"), 0, 0)
        grid.addWidget(outcomes_chart(stats.outcomes(df)), 1, 0, 3, 1)
        rate_cols = {"applied": "Applied", "interview rate": "Interview rate",
                     "response rate": "Response rate", "few": "Few?"}
        for row, (by, label) in enumerate((("board", "Board"), ("family", "Role family"))):
            table = stats.rate_table(df, by)
            table["few"] = table["few"].map({True: f"under {stats.FEW}", False: ""})
            grid.addWidget(_heading(f"By {label.lower()}"), row * 2, 1)
            grid.addWidget(_table(table, {by: label, **rate_cols}, 200), row * 2 + 1, 1)
        layout.addLayout(grid)

        pend = QGridLayout()
        follow = stats.follow_ups(df, today)
        pend.addWidget(_heading("Pending applications by age"), 0, 0)
        pend.addWidget(buckets_chart(stats.age_buckets(df, today)), 1, 0)
        pend.addWidget(_heading(f"Follow up ({len(follow)})"), 0, 1)
        pend.addWidget(_table(follow, {"company": "Company", "role": "Role", "days": "Days",
                                       "date_submitted": "Submitted", "link": "Link"}, 240),
                       1, 1)
        layout.addLayout(pend)

        layout.addWidget(_heading("Salary ranges by role family"))
        layout.addWidget(QLabel("Each line is one application, low to high. Yearly and hourly "
                                "are kept apart."))
        sal = QHBoxLayout()
        for period, title in (("year", "Yearly"), ("hour", "Hourly")):
            col = QVBoxLayout()
            label = QLabel(title)
            label.setFont(QFont(label.font().family(), weight=QFont.Weight.Bold))
            col.addWidget(label)
            col.addWidget(SalaryRanges(df[df["salary_period"] == period], period))
            sal.addLayout(col)
        layout.addLayout(sal)

        issues = data_quality(df)
        layout.addWidget(_heading(f"Data quality ({len(issues)})"))
        if len(issues):
            layout.addWidget(QLabel("Fix these in the Tracker; a row leaves this list once "
                                    "it's fixed."))
            layout.addWidget(_table(issues, {"sheet row": "Sheet row", "company": "Company",
                                             "role": "Role", "problem": "Problem"}, 200))
        else:
            layout.addWidget(QLabel("Nothing to fix."))
        layout.addStretch(1)
        self.setWidget(page)
        self.tiles = t  # for tests
