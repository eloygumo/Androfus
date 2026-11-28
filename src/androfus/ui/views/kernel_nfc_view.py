"""Kernel, Hardware Diagnostics, Script Runner & NFC Lab views."""

from __future__ import annotations

import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from androfus.core.disks import system_env  # noqa: E402
from androfus.core.kernel_lab import (  # noqa: E402
    list_usb_descriptors,
    load_usb_history,
    read_power_and_thermals,
    read_recent_kernel_usb_logs,
    record_usb_history,
    run_system_self_test,
)
from androfus.core.nfc_lab import (  # noqa: E402
    decode_ndef_message,
    detect_nfc_environment,
    encode_ndef_text,
    encode_ndef_uri,
    load_nfc_history,
    scan_nfc_tag,
)
from androfus.core.script_lab import SCRIPT_PRESETS, run_script  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox  # noqa: E402


class UsbKernelMonitorView(Gtk.ScrolledWindow):
    """USB Descriptors, Connection History & Kernel/udev Event Monitor."""

    def __init__(self, _get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._udev_proc: subprocess.Popen[str] | None = None

        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title="Inspector USB, Historial y Kernel Monitor")
        act = Adw.ActionRow(title="Consultas de hardware y núcleo Linux")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_valign(Gtk.Align.CENTER)
        for lbl, cb in [
            ("Descriptores USB", self._on_descriptors),
            ("Historial", self._on_history),
            ("Logs dmesg", self._on_dmesg),
        ]:
            b = Gtk.Button(label=lbl)
            b.connect("clicked", cb)
            box.append(b)
        self.udev_btn = Gtk.Button(label="Monitor udev en vivo")
        self.udev_btn.add_css_class("suggested-action")
        self.udev_btn.connect("clicked", self._on_toggle_udev)
        box.append(self.udev_btn)
        act.add_suffix(box)
        grp.add(act)
        root.append(grp)

        self.console = ConsoleProgressBox(title="Descriptores / Kernel USB")
        root.append(self.console)
        self._on_descriptors()

    def _on_descriptors(self, *_args) -> None:
        descs = list_usb_descriptors()
        record_usb_history(descs)
        self.console.clear()
        self.console.append_line(f"Dispositivos USB en sysfs ({len(descs)}):")
        for d in descs:
            self.console.append_line(
                f"  [{d.vid_pid}] {d.manufacturer} {d.product} | USB {d.usb_version} | {d.speed_mbps} Mbps | MaxPower {d.max_power} | SN: {d.serial}"
            )

    def _on_history(self, *_args) -> None:
        hist = load_usb_history()
        self.console.clear()
        self.console.append_line(f"Historial persistido ({len(hist)} dispositivos):")
        for item in hist:
            self.console.append_line(
                f"  [{item.get('vid_pid')}] {item.get('product')} (SN: {item.get('serial')}) — {item.get('last_seen')}"
            )

    def _on_dmesg(self, *_args) -> None:
        self.console.clear()
        self.console.append_line(read_recent_kernel_usb_logs())

    def _on_toggle_udev(self, *_args) -> None:
        if self._udev_proc is not None and self._udev_proc.poll() is None:
            self.cleanup()
            self.udev_btn.set_label("Monitor udev en vivo")
            self.console.append_line("[udev] Monitor detenido.")
            return
        self._udev_proc = subprocess.Popen(
            ["udevadm", "monitor", "--udev", "--subsystem-match=usb", "--subsystem-match=block"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=system_env(),
        )
        self.udev_btn.set_label("Detener udev")
        self.console.append_line("[udev] Escuchando eventos USB y bloques...")

        def _loop() -> None:
            assert self._udev_proc is not None and self._udev_proc.stdout is not None
            for ln in self._udev_proc.stdout:
                self.console.append_line(ln.rstrip("\n"))

        threading.Thread(target=_loop, daemon=True).start()

    def cleanup(self) -> None:
        if self._udev_proc is not None and self._udev_proc.poll() is None:
            self._udev_proc.terminate()
            self._udev_proc = None


class PowerTriageView(Gtk.ScrolledWindow):
    """Power/Thermal sensors & System Self-Test (Auto-Triage)."""

    def __init__(self, _get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title="Energía, Sensores Térmicos & Auto-Triage")
        act = Adw.ActionRow(title="Diagnóstico del sistema y sensores")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        b1 = Gtk.Button(label="Ejecutar Self-Test")
        b1.add_css_class("suggested-action")
        b1.connect("clicked", self._on_self_test)
        b2 = Gtk.Button(label="Térmica y Energía USB")
        b2.connect("clicked", self._on_thermals)
        box.append(b1)
        box.append(b2)
        act.add_suffix(box)
        grp.add(act)
        root.append(grp)

        self.console = ConsoleProgressBox(title="Diagnóstico de dependencias y sensores")
        root.append(self.console)
        self._on_self_test()

    def _on_self_test(self, *_args) -> None:
        self.console.clear()
        checks = run_system_self_test()
        ok_cnt = sum(1 for c in checks if c.status == "OK")
        for c in checks:
            hint = f"  -> {c.fix_hint}" if c.fix_hint else ""
            self.console.append_line(f"[{c.status:<16}] {c.category:<12} {c.name:<22} {c.detail}{hint}")
        self.console.set_progress((ok_cnt / len(checks)) * 100.0 if checks else 100.0, f"{ok_cnt}/{len(checks)} comprobaciones OK", 0.0)

    def _on_thermals(self, *_args) -> None:
        self.console.clear()
        data = read_power_and_thermals()
        self.console.append_line("== Zonas Térmicas ==")
        for t in data["thermals"] or ["Sin sensores thermal_zone"]:
            self.console.append_line(f"  • {t}")
        self.console.append_line("\n== Fuentes de Energía ==")
        for p in data["power_supplies"] or ["Sin baterías / power_supply"]:
            self.console.append_line(f"  • {p}")
        self.console.append_line("\n== Consumo declarado USB (bMaxPower) ==")
        for u in data["usb_power"] or ["Sin dispositivos USB"]:
            self.console.append_line(f"  • {u}")


class ScriptRunnerView(Gtk.ScrolledWindow):
    """Maintenance Script Runner with safe presets."""

    def __init__(self, _get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title="Script Runner (Bash usuario local)")
        self.preset_row = Adw.ComboRow(
            title="Cargar preset",
            model=Gtk.StringList.new([p.title for p in SCRIPT_PRESETS]),
        )
        load_btn = Gtk.Button(label="Cargar")
        load_btn.set_valign(Gtk.Align.CENTER)
        load_btn.connect("clicked", self._on_load_preset)
        self.preset_row.add_suffix(load_btn)
        grp.add(self.preset_row)
        root.append(grp)

        ed_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ed_card.add_css_class("androfus-card")
        sc = Gtk.ScrolledWindow(min_content_height=120)
        self.editor = Gtk.TextView(monospace=True)
        self.editor.add_css_class("androfus-console")
        self.ed_buf = self.editor.get_buffer()
        self.ed_buf.set_text(SCRIPT_PRESETS[0].code)
        sc.set_child(self.editor)
        ed_card.append(sc)

        run_btn = Gtk.Button(label="Ejecutar Script", halign=Gtk.Align.END)
        run_btn.add_css_class("suggested-action")
        run_btn.connect("clicked", self._on_run)
        ed_card.append(run_btn)
        root.append(ed_card)

        self.console = ConsoleProgressBox(title="Salida del script")
        root.append(self.console)

    def _on_load_preset(self, *_args) -> None:
        preset = SCRIPT_PRESETS[self.preset_row.get_selected()]
        self.ed_buf.set_text(preset.code)

    def _on_run(self, *_args) -> None:
        start, end = self.ed_buf.get_bounds()
        script_txt = self.ed_buf.get_text(start, end, True)
        self.console.clear()

        def _worker() -> None:
            code, _ = run_script(script_txt, on_line=self.console.append_line)
            self.console.set_progress(100.0, f"Finalizado (código {code})", 0.0)

        threading.Thread(target=_worker, daemon=True).start()


class NfcLabView(Gtk.ScrolledWindow):
    """Linux NFC Suite: USB Reader Detection, Tag Scan & NDEF Encoder/Decoder."""

    def __init__(self, _get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        env = detect_nfc_environment()
        grp = Adw.PreferencesGroup(title="Suite NFC Linux (PC/SC & libnfc)")
        self.status_row = Adw.ActionRow(
            title="Lectores NFC USB detectados",
            subtitle=", ".join(env["readers"]) if env["readers"] else "Ningún lector NFC USB detectado (ACR122U / PN532 / Proxmark3)",
        )
        scan_btn = Gtk.Button(label="Escanear tarjeta")
        scan_btn.set_valign(Gtk.Align.CENTER)
        scan_btn.add_css_class("suggested-action")
        scan_btn.connect("clicked", self._on_scan)
        hist_btn = Gtk.Button(label="Historial")
        hist_btn.set_valign(Gtk.Align.CENTER)
        hist_btn.connect("clicked", self._on_history)
        self.status_row.add_suffix(scan_btn)
        self.status_row.add_suffix(hist_btn)
        grp.add(self.status_row)
        root.append(grp)

        ndef_grp = Adw.PreferencesGroup(title="Codificador / Decodificador NDEF (URI & Texto)")
        self.ndef_type_row = Adw.ComboRow(title="Tipo de registro NDEF", model=Gtk.StringList.new(["URI (https://...)", "Texto UTF-8"]))
        ndef_grp.add(self.ndef_type_row)
        self.ndef_input_row = Adw.EntryRow(title="Contenido NDEF a codificar")
        self.ndef_input_row.set_text("https://github.com/eloygumo/Androfus")
        enc_btn = Gtk.Button(label="Codificar HEX")
        enc_btn.set_valign(Gtk.Align.CENTER)
        enc_btn.add_css_class("suggested-action")
        enc_btn.connect("clicked", self._on_encode_ndef)
        self.ndef_input_row.add_suffix(enc_btn)
        ndef_grp.add(self.ndef_input_row)

        self.ndef_hex_row = Adw.EntryRow(title="NDEF HEX a decodificar")
        dec_btn = Gtk.Button(label="Decodificar")
        dec_btn.set_valign(Gtk.Align.CENTER)
        dec_btn.connect("clicked", self._on_decode_ndef)
        self.ndef_hex_row.add_suffix(dec_btn)
        ndef_grp.add(self.ndef_hex_row)
        root.append(ndef_grp)

        self.console = ConsoleProgressBox(title="Salida NFC / NDEF")
        root.append(self.console)

    def _on_scan(self, *_args) -> None:
        self.console.clear()

        def _worker() -> None:
            ok, msg = scan_nfc_tag()
            self.console.append_line(msg)
            self.console.set_progress(100.0, "Lectura completada" if ok else "Sin lector NFC", 0.0)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_history(self, *_args) -> None:
        self.console.clear()
        for item in load_nfc_history() or [{"time": "-", "action": "Sin registros", "detail": ""}]:
            self.console.append_line(f"[{item['time']}] {item['action']}: {item['detail']}")

    def _on_encode_ndef(self, *_args) -> None:
        val = self.ndef_input_row.get_text().strip()
        try:
            raw = encode_ndef_uri(val) if self.ndef_type_row.get_selected() == 0 else encode_ndef_text(val, lang="es")
            hex_str = raw.hex().upper()
            self.ndef_hex_row.set_text(hex_str)
            self.console.clear()
            self.console.append_line(f"NDEF Codificado ({len(raw)} bytes):\n{hex_str}")
        except Exception as exc:  # noqa: BLE001
            self.console.append_line(f"[ERROR] {exc}")

    def _on_decode_ndef(self, *_args) -> None:
        raw_hex = self.ndef_hex_row.get_text().strip().replace(" ", "")
        self.console.clear()
        try:
            records = decode_ndef_message(bytes.fromhex(raw_hex))
            for idx, r in enumerate(records, start=1):
                self.console.append_line(f"Registro #{idx} [Type={r.record_type}, TNF={r.tnf}]: {r.payload_text}")
        except Exception as exc:  # noqa: BLE001
            self.console.append_line(f"[ERROR] HEX NDEF inválido: {exc}")
