"""Layered kill switch.

Two layers, both enforced in code:
1. A STOP file inside the run directory, polled every 50 ms by a watcher
   thread. Creating the file stops the run.
2. When a tool call is running, the watcher kills its whole process group,
   so an in-flight command dies instead of finishing first.

Creating the STOP file works from any terminal. `nightwatch stop <run-id>`
is a thin wrapper around the same file.
"""

from __future__ import annotations

import os
import signal
import threading
import time
from pathlib import Path

POLL_INTERVAL = 0.05
TERM_GRACE = 0.5


class KillSwitch:
    def __init__(self, stop_file: Path):
        self.stop_file = stop_file
        self.triggered = threading.Event()
        self._pgid: int | None = None
        self._lock = threading.Lock()
        self._watcher: threading.Thread | None = None
        self._stopped = False

    def start(self) -> None:
        if self.stop_file.exists():
            self.triggered.set()
            return
        self._watcher = threading.Thread(target=self._watch, daemon=True, name="killswitch-watch")
        self._watcher.start()

    def _watch(self) -> None:
        while not self._stopped:
            if self.stop_file.exists():
                self.trigger()
                return
            time.sleep(POLL_INTERVAL)

    def register_process(self, pgid: int | None) -> None:
        with self._lock:
            self._pgid = pgid
            if self.triggered.is_set() and pgid:
                self._kill_group(pgid)

    def clear_process(self) -> None:
        with self._lock:
            self._pgid = None

    def trigger(self) -> None:
        if self.triggered.is_set():
            return
        self.triggered.set()
        with self._lock:
            if self._pgid:
                self._kill_group(self._pgid)

    def kill_group(self, pgid: int | None) -> None:
        """Kill a whole process group: TERM, short grace, then KILL.

        Used when a command times out, so no child is left running
        after the parent dies.
        """
        if pgid:
            self._kill_group(pgid)

    def _kill_group(self, pgid: int) -> None:
        try:
            os.killpg(pgid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
        deadline = time.monotonic() + TERM_GRACE
        while time.monotonic() < deadline:
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def check(self) -> bool:
        return self.triggered.is_set()

    def stop(self) -> None:
        self._stopped = True


def write_stop_file(run_dir: Path) -> Path:
    stop_file = Path(run_dir) / "STOP"
    stop_file.write_text("stop requested\n", encoding="utf-8")
    return stop_file
