"""Run blocking work (network, disk) off the UI thread."""

from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(object)           # the exception
    progress = Signal(str, object, object)  # stage, done, total (object: sizes can exceed 32-bit int)


class Worker(QRunnable):
    """Calls fn(*args, progress=..., cancelled=...) if fn accepts them."""

    def __init__(self, fn, *args, with_progress: bool = False, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = WorkerSignals()
        self.with_progress = with_progress
        self._cancel = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            if self.with_progress:
                self.kwargs["progress"] = lambda stage, done, total: self.signals.progress.emit(stage, done, total)
                self.kwargs["cancelled"] = self._cancel.is_set
            result = self.fn(*self.args, **self.kwargs)
        except Exception as e:  # reported to the UI
            e.trace = traceback.format_exc()
            try:
                self.signals.failed.emit(e)
            except RuntimeError:
                pass
        else:
            try:
                self.signals.finished.emit(result)
            except RuntimeError:
                pass


def start(worker: Worker) -> Worker:
    QThreadPool.globalInstance().start(worker)
    return worker
