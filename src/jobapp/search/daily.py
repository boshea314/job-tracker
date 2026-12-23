"""When the daily search is due, and pre-filling the jobs it found."""

from datetime import datetime
from typing import Callable

from sqlalchemy.engine import Engine

RUN_HOUR = 3    # the first time the app is open after 3 AM


def due(last_day: str | None, now: datetime | None = None, hour: int = RUN_HOUR) -> bool:
    """True once a day: when the app is open after `hour` and today's run hasn't happened."""
    now = now or datetime.now()
    return now.hour >= hour and (last_day or "") < now.date().isoformat()


def prefill(engine: Engine, queue_ids: list[int], limit: int,
            fill: Callable[..., int] | None = None,
            progress: Callable[[int, int], None] | None = None) -> tuple[list[int], list[str]]:
    """Fill each new job's form in turn, leaving each tab open. Returns (run ids, problems).

    One job failing doesn't stop the rest. Jobs past the limit wait in the queue.
    """
    if fill is None:
        from jobapp.forms.service import fill
    runs, problems = [], []
    todo = queue_ids[:max(0, limit)]
    for n, qid in enumerate(todo, 1):
        if progress:
            progress(n, len(todo))
        try:
            runs.append(fill(engine, queue_item_id=qid))
        except Exception as e:  # noqa: BLE001 - keep going; report without details
            problems.append(f"queue item {qid}: {type(e).__name__}")
    return runs, problems
