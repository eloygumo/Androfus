"""Modules 9 & 10: Deep USB Inspector (VID/PID/Interfaces/Endpoints/Driver/Tree) & Live USB Monitor."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.i18n import tr as _  # noqa: E402
from androfus.core.kernel_lab import (  # noqa: E402
    build_usb_tree,
    list_usb_descriptors,
    load_usb_history,
    read_recent_kernel_usb_logs,
    record_usb_history,
)
from androfus.core.monitor_lab import UsbTrafficMonitor, export_monitor_logs  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox  # noqa: E402


class UsbInspectorMonitorView(Gtk.ScrolledWindow):
    """Deep USB descriptor inspector + real-time connection & R/W traffic monitor."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._monitor: UsbTrafficMonitor | None = None

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title=_("9. Deep USB Inspector (sysfs & Hub Tree)"))
        act = Adw.ActionRow(title=_("USB hardware queries"))
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_valign(Gtk.Align.CENTER)
        for lbl, cb in [
            (_("Descriptors + Endpoints"), self._on_deep_inspect),
            (_("USB Tree (Hubs)"), self._on_usb_tree),
            (_("Kernel Logs (dmesg)"), self._on_dmesg),
            (_("USB History"), self._on_history),
        ]:
            b = Gtk.Button(label=lbl)
            b.connect("clicked", cb)
            box.append(b)
        act.add_suffix(box)
        grp.add(act)
        root.append(grp)

        mon_grp = Adw.PreferencesGroup(title=_("10. Live USB Monitor (Connections, R/W Traffic & Errors)"))
        self.traffic_row = Adw.ActionRow(title=_("Live USB block throughput"), subtitle=_("Monitor stopped"))
        mbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        mbox.set_valign(Gtk.Align.CENTER)
        self.mon_btn = Gtk.Button(label=_("Start Monitor"))
        self.mon_btn.add_css_class("suggested-action")
        self.mon_btn.connect("clicked", self._on_toggle_monitor)
        exp_btn = Gtk.Button(label=_("Export Logs…"))
        exp_btn.connect("clicked", self._on_export_logs)
        mbox.append(self.mon_btn)
        mbox.append(exp_btn)
        self.traffic_row.add_suffix(mbox)
        mon_grp.add(self.traffic_row)
        root.append(mon_grp)

        self.console = ConsoleProgressBox(title=_("USB Inspector & Monitor Output"))
        root.append(self.console)
        self._on_deep_inspect()

    def _on_deep_inspect(self, *_args) -> None:
        descs = list_usb_descriptors()
        record_usb_history(descs)
        self.console.clear()
        self.console.append_line(_("Active USB devices ({count}):", count=len(descs)))
        for d in descs:
            self.console.append_line(
                f"\n[{d.vid_pid}] {d.manufacturer} — {d.product} (SN: {d.serial})\n"
                + _("  Protocol: USB {ver} | Speed: {spd} Mbps | Power: {pwr} | Driver: {drv}", ver=d.usb_version, spd=d.speed_mbps, pwr=d.max_power, drv=d.driver)
            )
            for iface in d.interfaces:
                self.console.append_line(
                    f"    Interface {iface.name}: Class={iface.b_interface_class} Sub={iface.b_interface_subclass} "
                    f"Proto={iface.b_interface_protocol} Driver={iface.driver}"
                )
                for ep in iface.endpoints:
                    self.console.append_line(f"      Endpoint: {ep}")

    def _on_usb_tree(self, *_args) -> None:
        self.console.clear()
        self.console.append_line(build_usb_tree())

    def _on_dmesg(self, *_args) -> None:
        self.console.clear()
        logs = read_recent_kernel_usb_logs()
        self.console.append_line("\n".join(logs) if isinstance(logs, list) else str(logs))

    def _on_history(self, *_args) -> None:
        self.console.clear()
        for item in load_usb_history():
            self.console.append_line(f"[{item.get('last_seen')}] {item.get('vid_pid')} {item.get('product')} (SN: {item.get('serial')})")

    def _on_toggle_monitor(self, *_args) -> None:
        if self._monitor and self._monitor.is_running:
            self._monitor.stop()
            self.mon_btn.set_label(_("Start Monitor"))
            self.traffic_row.set_subtitle(_("Monitor stopped"))
            return
        mon = UsbTrafficMonitor(
            on_event=lambda ev: self.console.append_line(f"[{ev['timestamp']}] {ev['event']}: {ev['detail']}"),
            on_traffic=lambda txt: GLib.idle_add(self.traffic_row.set_subtitle, txt),
        )
        mon.start()
        self._monitor = mon
        self.mon_btn.set_label(_("Stop Monitor"))
        self.console.append_line(_("[USB Monitor] Watching connect/disconnect events, errors, and live R/W traffic…"))

    def _on_export_logs(self, *_args) -> None:
        dlg = Gtk.FileDialog(title=_("Export USB Monitor Logs"), initial_name="usb_monitor_log.csv")
        dlg.save(self._get_window(), None, self._do_export)

    def _do_export(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            p = gf.get_path()
            fmt = "json" if p.endswith(".json") else ("csv" if p.endswith(".csv") else "txt")
            events = self._monitor.events if self._monitor else []
            export_monitor_logs(events, p, fmt=fmt)
            self.console.append_line(_("[OK] Logs exported to {path}", path=p))

    def cleanup(self) -> None:
        if self._monitor:
            self._monitor.stop()
            self._monitor = None
