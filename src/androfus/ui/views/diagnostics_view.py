"""Module 5: Storage Diagnostics view (SMART, Temp, Bad Sectors, Fake USB, I/O Errors, Stability)."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.benchmark_lab import run_fake_capacity_test  # noqa: E402
from androfus.core.diagnostics_lab import (  # noqa: E402
    read_io_errors_and_stats,
    read_smart_data,
    run_auto_device_diagnosis,
    run_stability_analysis,
)
from androfus.core.i18n import tr as _  # noqa: E402
from androfus.core.partition_lab import validate_partition_fs  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup  # noqa: E402


class DiagnosticsView(Gtk.ScrolledWindow):
    """Comprehensive USB storage diagnostics."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._mount: str | None = None

        clamp = Adw.Clamp(maximum_size=880, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        self.usb_group = UsbSelectorGroup(title=_("1. USB Drive to Diagnose"))
        root.append(self.usb_group)

        grp = Adw.PreferencesGroup(title=_("2. Health & Integrity Tests"))
        auto_row = Adw.ActionRow(
            title=_("Full automatic diagnosis"),
            subtitle=_("SMART health, temperature, kernel I/O errors, partition status, and overall verdict."),
        )
        b_auto = Gtk.Button(label=_("Auto-Diagnose"))
        b_auto.set_valign(Gtk.Align.CENTER)
        b_auto.add_css_class("suggested-action")
        b_auto.connect("clicked", self._on_auto_diag)
        b_bad = Gtk.Button(label=_("Bad Sectors"))
        b_bad.set_valign(Gtk.Align.CENTER)
        b_bad.connect("clicked", self._on_bad_sectors)
        auto_row.add_suffix(b_auto)
        auto_row.add_suffix(b_bad)
        grp.add(auto_row)

        smart_row = Adw.ActionRow(title=_("Block device hardware queries"))
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_valign(Gtk.Align.CENTER)
        b_sm = Gtk.Button(label=_("SMART / Temp"))
        b_sm.connect("clicked", self._on_smart)
        b_io = Gtk.Button(label=_("I/O Errors"))
        b_io.connect("clicked", self._on_io_stats)
        b_fs = Gtk.Button(label=_("Check FS"))
        b_fs.connect("clicked", self._on_check_fs)
        box.append(b_sm)
        box.append(b_io)
        box.append(b_fs)
        smart_row.add_suffix(box)
        grp.add(smart_row)

        self.dir_row = Adw.ActionRow(
            title=_("Mounted USB folder (for Fake-USB & stability test)"),
            subtitle=_("None selected"),
        )
        pick_btn = Gtk.Button(label=_("Choose Folder…"))
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick_dir)
        b_fake = Gtk.Button(label=_("Detect Fake USB"))
        b_fake.set_valign(Gtk.Align.CENTER)
        b_fake.connect("clicked", self._on_fake_test)
        b_stab = Gtk.Button(label=_("Stability / Jitter"))
        b_stab.set_valign(Gtk.Align.CENTER)
        b_stab.connect("clicked", self._on_stability)
        self.dir_row.add_suffix(pick_btn)
        self.dir_row.add_suffix(b_fake)
        self.dir_row.add_suffix(b_stab)
        grp.add(self.dir_row)
        root.append(grp)

        self.console = ConsoleProgressBox(title=_("Diagnostic Report"))
        root.append(self.console)

    def _on_pick_dir(self, *_args) -> None:
        dlg = Gtk.FileDialog(title=_("Select USB Mountpoint"))
        dlg.select_folder(self._get_window(), None, self._finish_pick)

    def _finish_pick(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._mount = gf.get_path()
            self.dir_row.set_subtitle(self._mount)

    def _on_auto_diag(self, *_args) -> None:
        dev = self.usb_group.get_selected_device()
        if not dev:
            self.console.append_line(_("[WARN] Connect a USB drive."))
            return
        self.console.clear()
        rep = run_auto_device_diagnosis(dev.path)
        self.console.append_line(_("Device: {display} -> Verdict: {overall}", display=rep["display"], overall=rep["overall"]))
        self.console.append_line(f"SMART: {rep['smart']}")
        self.console.append_line(f"Kernel I/O: {rep['io_stats']}")
        if rep["issues"]:
            self.console.append_line(_("Alerts: {alerts}", alerts="; ".join(rep["issues"])))
        self.console.set_progress(100.0, _("Diagnosis: {overall}", overall=rep["overall"]), 0.0)

    def _on_smart(self, *_args) -> None:
        dev = self.usb_group.get_selected_device()
        if not dev:
            return
        self.console.clear()
        self.console.append_line(str(read_smart_data(dev.path)))

    def _on_io_stats(self, *_args) -> None:
        dev = self.usb_group.get_selected_device()
        if not dev:
            return
        self.console.clear()
        self.console.append_line(str(read_io_errors_and_stats(dev.name)))

    def _on_check_fs(self, *_args) -> None:
        dev = self.usb_group.get_selected_device()
        if not dev:
            return
        self.console.clear()
        for p in dev.partitions:
            ok, det = validate_partition_fs(p.path)
            self.console.append_line(f"[{'OK' if ok else 'INFO'}] {det}")

    def _on_bad_sectors(self, *_args) -> None:
        dev = self.usb_group.get_selected_device()
        if not dev:
            return
        self.console.clear()
        args = ["scan-badblocks", "--device", dev.path]

        def _worker() -> None:
            def _ev(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(float(ev.get("percent", 0)), str(ev.get("message", "")), float(ev.get("speed_mb_s", 0)))

            code, res, err = run_privileged_helper(args, on_event=_ev)
            self.console.append_line(f"[OK] {res.get('data')}" if code == 0 and res else _("[ERROR] {err}", err=err))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_fake_test(self, *_args) -> None:
        if not self._mount:
            self.console.append_line(_("[WARN] Select a mounted folder first."))
            return
        target = self._mount
        self.console.clear()

        def _worker() -> None:
            res = run_fake_capacity_test(target, size_mb=32, block_mb=4, progress_cb=self.console.set_progress)
            self.console.append_line(res.summary)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_stability(self, *_args) -> None:
        if not self._mount:
            self.console.append_line(_("[WARN] Select a mounted folder first."))
            return
        target = self._mount
        self.console.clear()

        def _worker() -> None:
            res = run_stability_analysis(target, samples=8)
            self.console.set_progress(100.0, _("Stable={stable} | Jitter={jitter} ms", stable=res["stable"], jitter=res["jitter_ms"]), 0.0)
            self.console.append_line(str(res))

        threading.Thread(target=_worker, daemon=True).start()
