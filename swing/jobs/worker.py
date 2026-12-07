"""Background analysis: one worker thread, first in first out."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable

from swing.analysis.service import RecordingAnalyzer

log = logging.getLogger(__name__)


class ProgressBoard:
    """Latest progress per recording, shared between the worker and the API.

    One lock guards the whole dict, so readers never see a half-updated
    view. Entries are removed once a recording finishes.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._progress: dict[int, float] = {}

    def update(self, recording_id: int, fraction: float) -> None:
        with self._lock:
            if fraction >= 1.0:
                self._progress.pop(recording_id, None)
            else:
                self._progress[recording_id] = max(0.0, fraction)

    def get(self, recording_id: int) -> float | None:
        with self._lock:
            return self._progress.get(recording_id)


class AnalysisWorker:
    """Runs RecordingAnalyzer.run for each submitted id on a single thread.

    The analyzer is built *inside* the worker thread by `analyzer_factory`,
    because the pose model must stay on the thread that created it.
    Cancellation is cooperative: stop() lets the current recording finish.
    """

    _STOP = object()

    def __init__(self, analyzer_factory: Callable[[], RecordingAnalyzer]) -> None:
        self._factory = analyzer_factory
        self._queue: queue.Queue[object] = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="analysis-worker", daemon=True)
        # Outstanding jobs, guarded by one condition so "submit" and "finished"
        # can't interleave into a wrong idle signal.
        self._outstanding = 0
        self._changed = threading.Condition()

    def start(self, backlog: list[int] | tuple[int, ...] = ()) -> None:
        for recording_id in backlog:
            self.submit(recording_id)
        self._thread.start()

    def submit(self, recording_id: int) -> None:
        with self._changed:
            self._outstanding += 1
        self._queue.put(recording_id)

    def stop(self, timeout: float = 30.0) -> None:
        self._queue.put(self._STOP)
        self._thread.join(timeout)

    def wait_until_idle(self, timeout: float | None = None) -> bool:
        """Block until every submitted recording is done (for tests and the CLI)."""
        with self._changed:
            return self._changed.wait_for(lambda: self._outstanding == 0, timeout)

    def _loop(self) -> None:
        try:
            analyzer = self._factory()
        except Exception:
            log.exception("could not start the analysis worker")
            return
        while True:
            item = self._queue.get()
            if item is self._STOP:
                return
            try:
                analyzer.run(int(item))  # type: ignore[arg-type]
            except Exception:  # run() records failures itself; this is a last resort
                log.exception("analysis of recording %s crashed", item)
            finally:
                with self._changed:
                    self._outstanding -= 1
                    self._changed.notify_all()
