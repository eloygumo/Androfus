"""Module 13 & 14: USB Serial UART (CH340/CP210x/FTDI/PL2303) & Developer Tools (ADB/Fastboot/MTP/HID/udev)."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.adb_lab import (  # noqa: E402
    extract_apk,
    list_android_devices,
    list_installed_packages,
    run_adb_command,
    run_fastboot_command,
)
from androfus.core.dev_tools_lab import (  # noqa: E402
    copy_from_mtp,
    generate_udev_rule,
    inspect_udev_rules_and_groups,
    list_mtp_directory,
    list_mtp_mounts,
)
from androfus.core.i18n import tr as _  # noqa: E402
from androfus.core.security_lab import list_usb_hid_devices  # noqa: E402
from androfus.core.serial_lab import (  # noqa: E402
    BAUD_RATES,
    BYTESIZES,
    PARITIES,
    STOPBITS,
    SerialPortInfo,
    SerialSession,
    list_serial_ports,
)
from androfus.ui.widgets import ConsoleProgressBox  # noqa: E402


class SerialDevView(Gtk.ScrolledWindow):
    """UART Serial Console (CH340/CP210x/FTDI/PL2303) + ADB/Fastboot/APK + MTP + HID + udev."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._ports: list[SerialPortInfo] = []
        self._serial_session: SerialSession | None = None
        self._android_devices = []
        self._mtp_mounts: list[dict[str, str]] = []

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # ---- 1. USB Serial UART ----
        sgrp = Adw.PreferencesGroup(
            title=_("1. USB Serial UART Console (CH340, CP210x, FTDI, PL2303)"),
            description=_("Configure baud rate, data bits, parity, and stop bits with session log export."),
        )
        self._port_model = Gtk.StringList.new([])
        self.port_combo = Adw.ComboRow(title=_("USB serial port"), model=self._port_model)
        rf_s = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        rf_s.set_valign(Gtk.Align.CENTER)
        rf_s.add_css_class("flat")
        rf_s.connect("clicked", lambda *_: self._refresh_serial())
        self.port_combo.add_suffix(rf_s)
        sgrp.add(self.port_combo)

        self.baud_combo = Adw.ComboRow(title=_("Baud rate"), model=Gtk.StringList.new([str(b) for b in BAUD_RATES]))
        self.baud_combo.set_selected(BAUD_RATES.index(115200))
        sgrp.add(self.baud_combo)

        self.bits_combo = Adw.ComboRow(title=_("Data bits"), model=Gtk.StringList.new([str(b) for b in BYTESIZES]))
        sgrp.add(self.bits_combo)

        self.parity_combo = Adw.ComboRow(title=_("Parity"), model=Gtk.StringList.new(list(PARITIES)))
        sgrp.add(self.parity_combo)

        self.stop_combo = Adw.ComboRow(title=_("Stop bits"), model=Gtk.StringList.new([str(s) for s in STOPBITS]))
        sgrp.add(self.stop_combo)

        s_act = Adw.ActionRow(title=_("UART connection & session log"))
        s_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        s_box.set_valign(Gtk.Align.CENTER)
        self.serial_conn_btn = Gtk.Button(label=_("Connect"))
        self.serial_conn_btn.add_css_class("suggested-action")
        self.serial_conn_btn.connect("clicked", self._on_toggle_serial)
        exp_btn = Gtk.Button(label=_("Export Log…"))
        exp_btn.connect("clicked", self._on_export_serial)
        s_box.append(self.serial_conn_btn)
        s_box.append(exp_btn)
        s_act.add_suffix(s_box)
        sgrp.add(s_act)

        self.serial_tx_row = Adw.EntryRow(title=_("Send UART command"))
        tx_btn = Gtk.Button(label=_("Send"))
        tx_btn.set_valign(Gtk.Align.CENTER)
        tx_btn.connect("clicked", self._on_send_serial)
        self.serial_tx_row.add_suffix(tx_btn)
        sgrp.add(self.serial_tx_row)
        root.append(sgrp)

        # ---- 2. ADB & Fastboot + APK Extractor ----
        agrp = Adw.PreferencesGroup(title=_("2. Authorized Android ADB / Fastboot Devices & APK Extractor"))
        self._dev_model = Gtk.StringList.new([])
        self.adb_combo = Adw.ComboRow(title=_("Authorized ADB / Fastboot device"), model=self._dev_model)
        rf_a = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        rf_a.set_valign(Gtk.Align.CENTER)
        rf_a.add_css_class("flat")
        rf_a.connect("clicked", lambda *_: self._refresh_android())
        self.adb_combo.add_suffix(rf_a)
        agrp.add(self.adb_combo)

        a_act = Adw.ActionRow(title=_("Quick ADB / Fastboot commands"))
        ab = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ab.set_valign(Gtk.Align.CENTER)
        for label, cb in [
            (_("Props"), lambda *_: self._run_adb(["shell", "getprop", "ro.product.model"])),
            (_("Logcat (40)"), lambda *_: self._run_adb(["logcat", "-d", "-t", "40"])),
            (_("Packages -3"), self._on_list_pkgs),
            (_("Fastboot Info"), lambda *_: self._run_fastboot(["getvar", "product"])),
        ]:
            btn = Gtk.Button(label=label)
            btn.connect("clicked", cb)
            ab.append(btn)
        a_act.add_suffix(ab)
        agrp.add(a_act)

        self.pkg_row = Adw.EntryRow(title=_("Package ID to extract APK (e.g. com.example.app)"))
        ex_btn = Gtk.Button(label=_("Extract APK…"))
        ex_btn.set_valign(Gtk.Align.CENTER)
        ex_btn.connect("clicked", self._on_extract_apk)
        self.pkg_row.add_suffix(ex_btn)
        agrp.add(self.pkg_row)
        root.append(agrp)

        # ---- 3. MTP, HID & udev ----
        ugrp = Adw.PreferencesGroup(title=_("3. MTP File Transfer, HID Inspector & udev Permissions/Rules"))
        mtp_row = Adw.ActionRow(title=_("MTP devices (gio mount -l)"))
        mb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        mb.set_valign(Gtk.Align.CENTER)
        b_ml = Gtk.Button(label=_("Detect MTP"))
        b_ml.connect("clicked", self._on_detect_mtp)
        b_mls = Gtk.Button(label=_("List MTP Root"))
        b_mls.connect("clicked", self._on_list_mtp)
        mb.append(b_ml)
        mb.append(b_mls)
        mtp_row.add_suffix(mb)
        ugrp.add(mtp_row)

        self.mtp_src_row = Adw.EntryRow(title=_("MTP file URI to copy (mtp://…/file)"))
        mtp_cp_btn = Gtk.Button(label=_("Copy to…"))
        mtp_cp_btn.set_valign(Gtk.Align.CENTER)
        mtp_cp_btn.connect("clicked", self._on_copy_mtp)
        self.mtp_src_row.add_suffix(mtp_cp_btn)
        ugrp.add(self.mtp_src_row)

        udev_row = Adw.ActionRow(title=_("HID inspector, groups (dialout/plugdev) & udev rules"))
        ub = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ub.set_valign(Gtk.Align.CENTER)
        b_hid = Gtk.Button(label=_("View HID"))
        b_hid.connect("clicked", self._on_hid)
        b_ud = Gtk.Button(label=_("View Groups & udev"))
        b_ud.connect("clicked", self._on_udev_inspect)
        ub.append(b_hid)
        ub.append(b_ud)
        udev_row.add_suffix(ub)
        ugrp.add(udev_row)

        self.rule_vid = Adw.EntryRow(title=_("VID (4 hex digits, e.g. 18d1)"))
        self.rule_pid = Adw.EntryRow(title=_("PID (4 hex digits, e.g. 4ee7)"))
        ugrp.add(self.rule_vid)
        gen_btn = Gtk.Button(label=_("Generate udev Rule"))
        gen_btn.set_valign(Gtk.Align.CENTER)
        gen_btn.connect("clicked", self._on_gen_udev)
        self.rule_pid.add_suffix(gen_btn)
        ugrp.add(self.rule_pid)
        root.append(ugrp)

        self.console = ConsoleProgressBox(title=_("UART / ADB / Fastboot / MTP / udev Output"))
        root.append(self.console)
        self._refresh_serial()
        self._refresh_android()

    def _refresh_serial(self) -> None:
        self._ports = list_serial_ports()
        self._port_model.splice(0, self._port_model.get_n_items(), [])
        if not self._ports:
            self._port_model.append(_("No USB UART ports detected (/dev/ttyUSB*, /dev/ttyACM*)"))
        else:
            for p in self._ports:
                self._port_model.append(p.display_name)

    def _on_toggle_serial(self, *_args) -> None:
        if self._serial_session:
            self._serial_session.close()
            self._serial_session = None
            self.serial_conn_btn.set_label(_("Connect"))
            self.console.append_line(_("[UART] Disconnected."))
            return
        if not self._ports:
            self.console.append_line(_("[WARN] Connect a USB UART adapter."))
            return
        port = self._ports[self.port_combo.get_selected()].device
        baud = BAUD_RATES[self.baud_combo.get_selected()]
        bits = BYTESIZES[self.bits_combo.get_selected()]
        parity = PARITIES[self.parity_combo.get_selected()]
        stops = STOPBITS[self.stop_combo.get_selected()]
        sess = SerialSession(
            port,
            baudrate=baud,
            bytesize=bits,
            parity=parity,
            stopbits=stops,
            on_data=lambda txt: self.console.append_line(txt.rstrip("\r\n")),
            on_error=lambda e: self.console.append_line(_("[UART ERROR] {err}", err=e)),
        )
        try:
            sess.open()
            self._serial_session = sess
            self.serial_conn_btn.set_label(_("Disconnect"))
            self.console.append_line(_("[UART] Connected to {port} ({baud} {bits}{parity}{stops})", port=port, baud=baud, bits=bits, parity=parity, stops=stops))
        except Exception as exc:  # noqa: BLE001
            self.console.append_line(_("[ERROR UART] {err}", err=exc))

    def _on_send_serial(self, *_args) -> None:
        if not self._serial_session:
            self.console.append_line(_("[WARN] Connect to the serial port first."))
            return
        txt = self.serial_tx_row.get_text()
        if txt:
            self._serial_session.write((txt + "\r\n").encode("utf-8"))
            self.serial_tx_row.set_text("")

    def _on_export_serial(self, *_args) -> None:
        if not self._serial_session:
            self.console.append_line(_("[WARN] Start a UART session to export its log."))
            return
        dlg = Gtk.FileDialog(title=_("Export Serial Session Log"), initial_name="androfus_uart.log")
        dlg.save(self._get_window(), None, self._finish_export_serial)

    def _finish_export_serial(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path() and self._serial_session:
            out_p = self._serial_session.export_session_log(gf.get_path())
            self.console.append_line(_("[OK] Exported {cnt} entries to {path}", cnt=len(self._serial_session.session_log), path=out_p))

    def _refresh_android(self) -> None:
        devs, _ = list_android_devices()
        self._android_devices = devs
        self._dev_model.splice(0, self._dev_model.get_n_items(), [])
        if not devs:
            self._dev_model.append(_("No ADB / Fastboot devices detected"))
        else:
            for d in devs:
                self._dev_model.append(d.display_name)

    def _selected_serial(self) -> str | None:
        if not self._android_devices:
            return None
        idx = self.adb_combo.get_selected()
        return self._android_devices[idx].serial if 0 <= idx < len(self._android_devices) else None

    def _run_adb(self, args: list[str]) -> None:
        serial = self._selected_serial()
        self.console.clear()
        threading.Thread(target=lambda: self.console.append_line(run_adb_command(serial, args)[1] or _("(no output)")), daemon=True).start()

    def _run_fastboot(self, args: list[str]) -> None:
        serial = self._selected_serial()
        self.console.clear()
        threading.Thread(target=lambda: self.console.append_line(run_fastboot_command(serial, args)[1] or _("(no output)")), daemon=True).start()

    def _on_list_pkgs(self, *_args) -> None:
        serial = self._selected_serial()
        self.console.clear()

        def _worker() -> None:
            pkgs, err = list_installed_packages(serial)
            if err:
                self.console.append_line(err)
            else:
                self.console.append_line(_("User packages ({count}):", count=len(pkgs)) + "\n" + "\n".join(pkgs[:60]))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_extract_apk(self, *_args) -> None:
        pkg = self.pkg_row.get_text().strip()
        if not pkg:
            return
        dlg = Gtk.FileDialog(title=_("Folder to Save Extracted APK"))
        dlg.select_folder(self._get_window(), None, lambda d, r: self._finish_apk(d, r, pkg))

    def _finish_apk(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, pkg: str) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            serial = self._selected_serial()
            out_dir = gf.get_path()
            threading.Thread(target=lambda: self.console.append_line(extract_apk(serial, pkg, out_dir)[1]), daemon=True).start()

    def _on_detect_mtp(self, *_args) -> None:
        self.console.clear()
        self._mtp_mounts = list_mtp_mounts()
        if not self._mtp_mounts:
            self.console.append_line(_("No MTP devices mounted via gio/GVFS."))
        for m in self._mtp_mounts:
            self.console.append_line(f"MTP: {m['name']} -> {m['uri']}")

    def _on_list_mtp(self, *_args) -> None:
        uri = self.mtp_src_row.get_text().strip() or (self._mtp_mounts[0]["uri"] if self._mtp_mounts else "")
        if not uri:
            self.console.append_line(_("[WARN] Detect an MTP mount first or enter an mtp:// URI."))
            return
        ok, out = list_mtp_directory(uri)
        self.console.append_line(out if ok else f"[MTP ERROR] {out}")

    def _on_copy_mtp(self, *_args) -> None:
        uri = self.mtp_src_row.get_text().strip()
        if not uri:
            return
        dlg = Gtk.FileDialog(title=_("Destination Folder"))
        dlg.select_folder(self._get_window(), None, lambda d, r: self._finish_mtp_cp(d, r, uri))

    def _finish_mtp_cp(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, uri: str) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            threading.Thread(target=lambda: self.console.append_line(copy_from_mtp(uri, gf.get_path())[1]), daemon=True).start()

    def _on_hid(self, *_args) -> None:
        self.console.clear()
        for d in list_usb_hid_devices():
            self.console.append_line(f"[{d.vid_pid}] {d.sys_name}: {d.manufacturer} {d.product} ({d.interface_info})")

    def _on_udev_inspect(self, *_args) -> None:
        self.console.clear()
        info = inspect_udev_rules_and_groups()
        self.console.append_line(_("User: {user} | Groups: {groups}", user=info["user"], groups=info["groups"]))
        for rf in info["rules_files"]:  # type: ignore[attr-defined]
            self.console.append_line(f"  rule: {rf}")

    def _on_gen_udev(self, *_args) -> None:
        try:
            rule = generate_udev_rule(self.rule_vid.get_text(), self.rule_pid.get_text())
            self.console.clear()
            self.console.append_line(rule)
        except Exception as exc:  # noqa: BLE001
            self.console.append_line(_("[ERROR] {err}", err=exc))

    def cleanup(self) -> None:
        if self._serial_session:
            self._serial_session.close()
            self._serial_session = None
