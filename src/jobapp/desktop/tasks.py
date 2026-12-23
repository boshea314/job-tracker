"""Run slow work (Claude, fetching a posting) off the window's thread."""

from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from jobapp.letters.claude import ClaudeUnavailable
from jobapp.letters.posting import PostingError

SAFE = (ClaudeUnavailable, PostingError, ValueError)


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self.fn()
        except SAFE as e:  # these messages are written to be shown
            self.signals.failed.emit(str(e))
        except Exception:  # anything else: say so without details that could hold secrets
            self.signals.failed.emit("Something went wrong. Try again.")
        else:
            self.signals.done.emit(result)


class Runner(QObject):
    """Starts tasks on a thread pool and reports back on the window's thread."""
    busy_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self.running: set[_Task] = set()

    def run(self, fn: Callable[[], Any], on_done: Callable[[Any], None],
            on_failed: Callable[[str], None]) -> None:
        task = _Task(fn)
        task.setAutoDelete(False)
        self.running.add(task)
        self.busy_changed.emit(True)

        def finish(handler, value):
            self.running.discard(task)
            self.busy_changed.emit(bool(self.running))
            handler(value)

        task.signals.done.connect(lambda r: finish(on_done, r))
        task.signals.failed.connect(lambda m: finish(on_failed, m))
        self.pool.start(task)

    @property
    def busy(self) -> bool:
        return bool(self.running)
