"""Module 4: Dedicated 12-Filesystem Formatter & Secure Erase view."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from androfus.core.disk_lab import (  # noqa: E402
    CLUSTER_OPTIONS,
    SUPPORTED_FILESYSTEMS,
    list_supported_filesystems,
)
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup, confirm_destructive_action  # noqa: E402


class FormatView(Gtk.ScrolledWindow):
    """Formateador USB de 12 sistemas de archivos + tamaño de clúster + borrado seguro."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window

        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        self.usb_group = UsbSelectorGroup(title="1. Unidad USB a formatear")
        root.append(self.usb_group)

        grp = Adw.PreferencesGroup(title="2. Parámetros de formato (12 sistemas de archivos)")
        fs_labels = [
            f"{item['name']} ({'Disponible' if item['available'] else 'Falta: ' + str(item['pkg'])})"
            for item in list_supported_filesystems()
        ]
        self.fs_row = Adw.ComboRow(title="Sistema de archivos", model=Gtk.StringList.new(fs_labels))
        self.fs_row.set_selected(2)  # exFAT default
        grp.add(self.fs_row)

        self.scheme_row = Adw.ComboRow(title="Tabla de particiones", model=Gtk.StringList.new(["GPT", "MBR"]))
        grp.add(self.scheme_row)

        self.cluster_row = Adw.ComboRow(
            title="Tamaño de clúster (cuando sea compatible)",
            model=Gtk.StringList.new(list(CLUSTER_OPTIONS)),
        )
        grp.add(self.cluster_row)

        self.label_row = Adw.EntryRow(title="Etiqueta del volumen")
        self.label_row.set_text("ANDROFUS")
        grp.add(self.label_row)

        self.full_wipe_row = Adw.SwitchRow(
            title="Sobrescritura completa inicial (desactivar para formateo rápido)",
            active=False,
        )
        grp.add(self.full_wipe_row)

        self.dry_run_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        grp.add(self.dry_run_row)

        act_row = Adw.ActionRow(title="Ejecutar formato")
        fmt_btn = Gtk.Button(label="Formatear USB")
        fmt_btn.set_valign(Gtk.Align.CENTER)
        fmt_btn.add_css_class("destructive-action")
        fmt_btn.connect("clicked", self._on_format)
        act_row.add_suffix(fmt_btn)
        grp.add(act_row)
        root.append(grp)

        wipe_grp = Adw.PreferencesGroup(title="3. Borrado seguro de unidad (TRIM / Ceros / Aleatorio / DoD-3)")
        self.wipe_mode_row = Adw.ComboRow(
            title="Método de borrado seguro",
            model=Gtk.StringList.new(["Ceros (1 pasada)", "Aleatorio CSPRNG", "DoD 3-pasadas (0x00/0xFF/Random)", "TRIM / Discard hardware (si el USB lo soporta)"]),
        )
        wipe_btn = Gtk.Button(label="Ejecutar borrado seguro")
        wipe_btn.set_valign(Gtk.Align.CENTER)
        wipe_btn.add_css_class("destructive-action")
        wipe_btn.connect("clicked", self._on_secure_wipe)
        self.wipe_mode_row.add_suffix(wipe_btn)
        wipe_grp.add(self.wipe_mode_row)
        root.append(wipe_grp)

        self.console = ConsoleProgressBox(title="Estado de formateo y borrado")
        root.append(self.console)

    def _on_format(self, *_args) -> None:
        dry = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta una unidad USB.")
            return
        fs_id = SUPPORTED_FILESYSTEMS[self.fs_row.get_selected()]["id"]
        scheme = ["gpt", "mbr"][self.scheme_row.get_selected()]
        cluster = CLUSTER_OPTIONS[self.cluster_row.get_selected()]
        label = self.label_row.get_text().strip() or "ANDROFUS"
        path = dev.path if dev else "/dev/sdX_sim"
        args = ["format", "--device", path, "--fs", fs_id, "--scheme", scheme, "--label", label, "--cluster", cluster]
        if self.full_wipe_row.get_active():
            args.append("--full-wipe")
        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return
        confirm_destructive_action(
            self._get_window(),
            f"¿Formatear {path} como {fs_id.upper()}?",
            f"Se perderán todos los archivos en {dev.display_name}.",
            "Formatear",
            lambda: self._run_helper(args),
        )

    def _on_secure_wipe(self, *_args) -> None:
        dry = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta una unidad USB.")
            return
        mode = ["zero", "random", "dod3", "trim"][self.wipe_mode_row.get_selected()]
        path = dev.path if dev else "/dev/sdX_sim"
        args = ["secure-wipe", "--device", path, "--mode", mode]
        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return
        confirm_destructive_action(
            self._get_window(),
            "¿Ejecutar borrado seguro completo?",
            f"Destruirá todos los datos de {dev.display_name} ({mode.upper()}).",
            "Borrar ahora",
            lambda: self._run_helper(args),
        )

    def _run_helper(self, args: list[str]) -> None:
        self.console.clear()
        self.console.append_line(f"$ androfus-helper {' '.join(args)}")

        def _worker() -> None:
            def _ev(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(float(ev.get("percent", 0)), str(ev.get("message", "")), float(ev.get("speed_mb_s", 0)))

            code, res, err = run_privileged_helper(args, on_event=_ev)
            if code == 0 and res and res.get("ok"):
                self.console.set_progress(100.0, "Completado.", 0.0)
                self.console.append_line(f"[OK] {res.get('data')}")
            else:
                self.console.append_line(f"[ERROR] {err}")
            GLib.idle_add(self.usb_group.refresh)

        threading.Thread(target=_worker, daemon=True).start()
