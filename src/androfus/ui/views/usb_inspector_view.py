"""Modules 9 & 10: Deep USB Inspector (VID/PID/Interfaces/Endpoints/Driver/Tree) & Live USB Monitor."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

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
    """Inspector profundo de descriptores USB + Monitorización en vivo de conexiones y tráfico R/W."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._monitor: UsbTrafficMonitor | None = None

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title="9. Inspector profundo USB (sysfs & árbol de hubs)")
        act = Adw.ActionRow(title="Consultas de hardware USB")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_valign(Gtk.Align.CENTER)
        for lbl, cb in [
            ("Descriptores + Endpoints", self._on_deep_inspect),
            ("Árbol USB (Hubs)", self._on_usb_tree),
            ("Logs Kernel (dmesg)", self._on_dmesg),
            ("Historial USB", self._on_history),
        ]:
            b = Gtk.Button(label=lbl)
            b.connect("clicked", cb)
            box.append(b)
        act.add_suffix(box)
        grp.add(act)
        root.append(grp)

        mon_grp = Adw.PreferencesGroup(title="10. Monitorización USB en tiempo real (Conexiones, R/W y errores)")
        self.traffic_row = Adw.ActionRow(title="Tráfico en vivo de bloques USB", subtitle="Monitor detenido")
        mbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        mbox.set_valign(Gtk.Align.CENTER)
        self.mon_btn = Gtk.Button(label="Iniciar Monitor")
        self.mon_btn.add_css_class("suggested-action")
        self.mon_btn.connect("clicked", self._on_toggle_monitor)
        exp_btn = Gtk.Button(label="Exportar logs…")
        exp_btn.connect("clicked", self._on_export_logs)
        mbox.append(self.mon_btn)
        mbox.append(exp_btn)
        self.traffic_row.add_suffix(mbox)
        mon_grp.add(self.traffic_row)
        root.append(mon_grp)

        self.console = ConsoleProgressBox(title="Salida de Inspector y Monitor USB")
        root.append(self.console)
        self._on_deep_inspect()

    def _on_deep_inspect(self, *_args) -> None:
        descs = list_usb_descriptors()
        record_usb_history(descs)
        self.console.clear()
        self.console.append_line(f"Dispositivos USB activos ({len(descs)}):")
        for d in descs:
            self.console.append_line(
                f"\n[{d.vid_pid}] {d.manufacturer} — {d.product} (SN: {d.serial})\n"
                f"  Protocolo: USB {d.usb_version} | Vel: {d.speed_mbps} Mbps | Consumo: {d.max_power} | Driver: {d.driver}"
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
        self.console.append_line(read_recent_kernel_usb_logs())

    def _on_history(self, *_args) -> None:
        self.console.clear()
        for item in load_usb_history():
            self.console.append_line(f"[{item.get('last_seen')}] {item.get('vid_pid')} {item.get('product')} (SN: {item.get('serial')})")

    def _on_toggle_monitor(self, *_args) -> None:
        if self._monitor and self._monitor.is_running:
            self._monitor.stop()
            self.mon_btn.set_label("Iniciar Monitor")
            self.traffic_row.set_subtitle("Monitor detenido")
            return
        mon = UsbTrafficMonitor(
            on_event=lambda ev: self.console.append_line(f"[{ev['timestamp']}] {ev['event']}: {ev['detail']}"),
            on_traffic=lambda txt: GLib.idle_add(self.traffic_row.set_subtitle, txt),
        )
        mon.start()
        self._monitor = mon
        self.mon_btn.set_label("Detener Monitor")
        self.console.append_line("[Monitor USB] Vigilando conexiones, desconexiones, errores y tráfico R/W...")

    def _on_export_logs(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Exportar registros del monitor USB", initial_name="usb_monitor_log.csv")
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
            self.console.append_line(f"[OK] Registros exportados en {p}")

    def cleanup(self) -> None:
        if self._monitor:
            self._monitor.stop()
            self._monitor = None
