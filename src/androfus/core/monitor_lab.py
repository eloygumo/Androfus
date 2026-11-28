"""Live USB Monitor: connection/disconnection tracking, R/W traffic throughput & log export."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import threading
import time
from datetime import datetime, timezone
from typing import Callable

from androfus.core.disks import list_usb_disks, system_env
from androfus.core.diagnostics_lab import read_io_errors_and_stats


def export_monitor_logs(events: list[dict[str, str]], out_path: str, fmt: str = "txt") -> str:
    f = fmt.lower().strip()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if f == "json":
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(events, fh, indent=2, ensure_ascii=False)
    elif f == "csv":
        with open(out_path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["timestamp", "event", "detail"])
            writer.writeheader()
            for ev in events:
                writer.writerow(ev)
    else:
        with open(out_path, "w", encoding="utf-8") as fh:
            for ev in events:
                fh.write(f"[{ev.get('timestamp', '')}] {ev.get('event', '')}: {ev.get('detail', '')}\n")
    return out_path


class UsbTrafficMonitor:
    """Monitors USB connect/disconnect events, udev kernel lines, and live R/W MB/s throughput."""

    def __init__(
        self,
        on_event: Callable[[dict[str, str]], None] | None = None,
        on_traffic: Callable[[str], None] | None = None,
    ) -> None:
        self.on_event = on_event
        self.on_traffic = on_traffic
        self.events: list[dict[str, str]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._udev_proc: subprocess.Popen[str] | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _record(self, event: str, detail: str) -> None:
        item = {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "event": event,
            "detail": detail,
        }
        self.events.append(item)
        if len(self.events) > 500:
            self.events = self.events[-500:]
        if self.on_event:
            self.on_event(item)

    def start(self) -> None:
        if self.is_running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        prev_devs = {d.path: d.display_name for d in list_usb_disks()}
        prev_stats: dict[str, tuple[int, int, float]] = {}

        while not self._stop.is_set():
            try:
                cur_list = list_usb_disks()
            except Exception:  # noqa: BLE001
                cur_list = []
            cur_devs = {d.path: d.display_name for d in cur_list}

            for added in set(cur_devs) - set(prev_devs):
                self._record("CONNECT", cur_devs[added])
            for removed in set(prev_devs) - set(cur_devs):
                self._record("DISCONNECT", prev_devs[removed])
            prev_devs = cur_devs

            now = time.monotonic()
            traffic_parts: list[str] = []
            for d in cur_list:
                st = read_io_errors_and_stats(d.name)
                if not st.get("available"):
                    continue
                r_sec = int(st.get("read_sectors", 0))
                w_sec = int(st.get("write_sectors", 0))
                if int(st.get("io_errors", 0)) > 0:
                    self._record("IO_ERROR", f"{d.path}: {st['io_errors']} errors")
                if d.name in prev_stats:
                    pr, pw, pt = prev_stats[d.name]
                    dt = max(now - pt, 0.1)
                    r_mbs = ((r_sec - pr) * 512 / (1024 * 1024)) / dt
                    w_mbs = ((w_sec - pw) * 512 / (1024 * 1024)) / dt
                    traffic_parts.append(f"{d.path}: R {max(0.0, r_mbs):.2f} MiB/s | W {max(0.0, w_mbs):.2f} MiB/s")
                prev_stats[d.name] = (r_sec, w_sec, now)

            if self.on_traffic:
                self.on_traffic("  •  ".join(traffic_parts) if traffic_parts else "No active traffic on USB drives")
            self._stop.wait(1.0)

    def stop(self) -> None:
        self._stop.set()
        if self._udev_proc is not None and self._udev_proc.poll() is None:
            self._udev_proc.terminate()
            self._udev_proc = None
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
