"""Thread-safe Task Queue Manager tracking concurrent & queued operations."""

from __future__ import annotations

import concurrent.futures
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable


@dataclass
class TaskRecord:
    id: str
    name: str
    status: str = "QUEUED"  # QUEUED | RUNNING | DONE | ERROR
    percent: float = 0.0
    message: str = "En cola…"
    started_at: str = ""
    finished_at: str = ""
    error: str = ""


class TaskQueueManager:
    """Executes background tasks with live status tracking & listener notifications."""

    def __init__(self, max_workers: int = 3) -> None:
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
        self._lock = threading.Lock()
        self._tasks: dict[str, TaskRecord] = {}
        self._listeners: list[Callable[[], None]] = []

    def add_listener(self, cb: Callable[[], None]) -> None:
        with self._lock:
            self._listeners.append(cb)

    def _notify(self) -> None:
        with self._lock:
            cbs = list(self._listeners)
        for cb in cbs:
            try:
                cb()
            except Exception:  # noqa: BLE001
                pass

    def list_tasks(self) -> list[TaskRecord]:
        with self._lock:
            return list(reversed(list(self._tasks.values())))

    def submit(
        self,
        name: str,
        fn: Callable[[Callable[[float, str, float], None]], object],
    ) -> str:
        tid = uuid.uuid4().hex[:8]
        rec = TaskRecord(id=tid, name=name)
        with self._lock:
            self._tasks[tid] = rec
        self._notify()

        def _progress(pct: float, msg: str, _spd: float = 0.0) -> None:
            with self._lock:
                rec.percent = max(0.0, min(100.0, pct))
                rec.message = msg
            self._notify()

        def _runner() -> None:
            with self._lock:
                rec.status = "RUNNING"
                rec.started_at = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
                rec.message = "Ejecutando…"
            self._notify()
            try:
                fn(_progress)
                with self._lock:
                    rec.status = "DONE"
                    rec.percent = 100.0
                    rec.finished_at = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
                    if rec.message == "Ejecutando…":
                        rec.message = "Completado"
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    rec.status = "ERROR"
                    rec.error = str(exc)
                    rec.message = f"Error: {exc}"
                    rec.finished_at = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
            self._notify()

        self._pool.submit(_runner)
        return tid

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False)
