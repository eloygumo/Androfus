"""Module 1: USB Image Flasher view (ISO/IMG/RAW/Compressed, Multi-USB, Win11, Persistence & ETA)."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import BlockDevice, format_bytes, list_usb_disks  # noqa: E402
from androfus.core.iso import IsoInfo, inspect_image  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import (  # noqa: E402
    ConsoleProgressBox,
    UsbSelectorGroup,
    confirm_destructive_action,
)


class IsoFlasherView(Gtk.ScrolledWindow):
    """Grabación de imágenes ISO, IMG, RAW, comprimidas, Windows 10/11, Multi-USB y persistencia."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._iso_path: str | None = None
        self._iso_info: IsoInfo | None = None
        self._busy = False
        self._multi_checks: list[tuple[BlockDevice, Gtk.CheckButton]] = []

        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # 1. Target USB (single or multi)
        self.usb_group = UsbSelectorGroup(title="1. Unidad USB principal")
        root.append(self.usb_group)

        self.multi_group = Adw.PreferencesGroup(
            title="Grabación simultánea en varios USB (opcional)",
            description="Marca varios pendrives para grabar la misma imagen ISO/IMG/RAW a la vez.",
        )
        ref_multi = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        ref_multi.add_css_class("flat")
        ref_multi.connect("clicked", lambda *_: self._refresh_multi_targets())
        self.multi_group.set_header_suffix(ref_multi)
        self._multi_rows: list[Gtk.Widget] = []
        root.append(self.multi_group)
        self._refresh_multi_targets()

        # 2. Image Selection & Analysis
        iso_group = Adw.PreferencesGroup(title="2. Imagen ISO / IMG / RAW / Comprimida (.gz, .xz, .zst, .zip)")
        self.iso_row = Adw.ActionRow(
            title="Ninguna imagen seleccionada",
            subtitle="Soporta ISO, IMG, RAW y descompresión automática al vuelo.",
        )
        pick_btn = Gtk.Button(label="Seleccionar imagen…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.add_css_class("suggested-action")
        pick_btn.connect("clicked", self._on_pick_iso)
        self.iso_row.add_suffix(pick_btn)
        iso_group.add(self.iso_row)

        self.badge_row = Adw.ActionRow(title="Detección de SO y Secure Boot", subtitle="Selecciona una imagen para analizar")
        self.kind_badge = Gtk.Label(label="Sin analizar")
        self.kind_badge.set_valign(Gtk.Align.CENTER)
        self.kind_badge.add_css_class("androfus-badge")
        self.sb_badge = Gtk.Label(label="UEFI/BIOS")
        self.sb_badge.set_valign(Gtk.Align.CENTER)
        self.sb_badge.add_css_class("androfus-badge")
        self.badge_row.add_suffix(self.sb_badge)
        self.badge_row.add_suffix(self.kind_badge)
        iso_group.add(self.badge_row)
        root.append(iso_group)

        # 3. Options
        opts_group = Adw.PreferencesGroup(title="3. Configuración de grabación")
        self.mode_row = Adw.ComboRow(
            title="Modo de grabación",
            model=Gtk.StringList.new([
                "Imagen directa RAW / DD (Linux Live, Rescue, .img/.gz/.xz/.zst)",
                "Instalador Windows 10/11 (UEFI/BIOS + Split WIM)",
                "Grabación simultánea Multi-USB (todos los marcados arriba)",
            ]),
        )
        self.mode_row.connect("notify::selected", self._on_mode_changed)
        opts_group.add(self.mode_row)

        self.scheme_row = Adw.ComboRow(
            title="Esquema de partición (Windows)",
            model=Gtk.StringList.new(["GPT (UEFI moderno)", "MBR (Legacy BIOS + UEFI)"]),
        )
        opts_group.add(self.scheme_row)

        self.label_row = Adw.EntryRow(title="Etiqueta del volumen (Windows)")
        self.label_row.set_text("ANDROFUS_WIN")
        opts_group.add(self.label_row)

        self.bypass_row = Adw.SwitchRow(
            title="Bypass de requisitos Windows 11",
            subtitle="Inyecta autounattend.xml (TPM 2.0, Secure Boot, RAM y OOBE NRO)",
            active=True,
        )
        opts_group.add(self.bypass_row)

        self.verify_row = Adw.SwitchRow(
            title="Verificación automática SHA-256 tras grabar",
            subtitle="Relee el USB al terminar y estima el tiempo restante (ETA)",
            active=True,
        )
        opts_group.add(self.verify_row)

        self.persistence_row = Adw.SwitchRow(
            title="Crear partición de persistencia Linux Live (ext4)",
            subtitle="Aprovecha el espacio libre al final del USB para guardar cambios en modo Live",
            active=False,
        )
        opts_group.add(self.persistence_row)

        self.dry_run_row = Adw.SwitchRow(
            title="Modo simulación (--dry-run)",
            subtitle="Prueba el flujo completo sin modificar los pendrives",
            active=False,
        )
        opts_group.add(self.dry_run_row)
        root.append(opts_group)

        self._on_mode_changed()

        action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, halign=Gtk.Align.END)
        self.flash_btn = Gtk.Button(label="Iniciar Grabación USB")
        self.flash_btn.add_css_class("suggested-action")
        self.flash_btn.connect("clicked", self._on_flash_clicked)
        action_bar.append(self.flash_btn)
        root.append(action_bar)

        self.console = ConsoleProgressBox(title="Progreso, velocidad y ETA")
        root.append(self.console)

    def _refresh_multi_targets(self) -> None:
        for r in self._multi_rows:
            self.multi_group.remove(r)
        self._multi_rows.clear()
        self._multi_checks.clear()

        try:
            devs = list_usb_disks()
        except Exception:  # noqa: BLE001
            devs = []
        if not devs:
            r = Adw.ActionRow(title="Sin unidades USB extraíbles conectadas")
            self.multi_group.add(r)
            self._multi_rows.append(r)
            return

        for d in devs:
            r = Adw.ActionRow(title=d.display_name, subtitle=f"Transporte: {d.transport or 'usb'}")
            chk = Gtk.CheckButton()
            chk.set_valign(Gtk.Align.CENTER)
            r.add_prefix(chk)
            self.multi_group.add(r)
            self._multi_rows.append(r)
            self._multi_checks.append((d, chk))

    def _on_mode_changed(self, *_args) -> None:
        mode = self.mode_row.get_selected()
        is_windows = mode == 1
        self.scheme_row.set_visible(is_windows)
        self.label_row.set_visible(is_windows)
        self.bypass_row.set_visible(is_windows)
        self.verify_row.set_visible(not is_windows)
        self.persistence_row.set_visible(mode == 0)

    def _on_pick_iso(self, *_args) -> None:
        dialog = Gtk.FileDialog(title="Seleccionar ISO / IMG / RAW / Comprimida")
        dialog.open(self._get_window(), None, self._on_iso_selected)

    def _on_iso_selected(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        if gfile is None or not gfile.get_path():
            return
        path = gfile.get_path()
        self._iso_path = path
        self.iso_row.set_title(gfile.get_basename() or path)
        self.iso_row.set_subtitle(path)
        self.kind_badge.set_label("Analizando…")

        def _inspect() -> None:
            try:
                info = inspect_image(path)
            except Exception as exc:  # noqa: BLE001
                GLib.idle_add(self.badge_row.set_subtitle, f"Error: {exc}")
                return
            GLib.idle_add(self._apply_iso_info, info)

        threading.Thread(target=_inspect, daemon=True).start()

    def _apply_iso_info(self, info: IsoInfo) -> bool:
        self._iso_info = info
        self.badge_row.set_subtitle(f"{info.os_family} — {info.summary} ({format_bytes(info.size_bytes)})")
        self.kind_badge.set_label(f"{info.kind.upper()}" + (f" ({info.compression.upper()})" if info.compression != "none" else ""))
        self.sb_badge.set_label("Secure Boot OK" if info.secure_boot_capable else "UEFI / BIOS")
        if self.mode_row.get_selected() != 2:
            self.mode_row.set_selected(1 if info.recommended_mode == "windows" else 0)
        return False

    def _on_flash_clicked(self, *_args) -> None:
        if self._busy:
            return
        if not self._iso_path:
            self.console.append_line("[AVISO] Selecciona primero una imagen.")
            return

        dry_run = self.dry_run_row.get_active()
        mode = self.mode_row.get_selected()
        if mode == 2:
            selected_devs = [d.path for d, chk in self._multi_checks if chk.get_active()]
            if not selected_devs:
                if dry_run:
                    selected_devs = ["/dev/sdX_sim1", "/dev/sdY_sim2"]
                else:
                    self.console.append_line("[AVISO] Marca al menos un USB en la lista de grabación simultánea.")
                    return
            if dry_run:
                self._start_flash(selected_devs, dry_run=True)
                return
            confirm_destructive_action(
                self._get_window(),
                f"¿Grabar simultáneamente en {len(selected_devs)} USB(s)?",
                f"Se borrarán todos los datos de:\n" + "\n".join(selected_devs),
                "Grabar todos",
                lambda: self._start_flash(selected_devs, dry_run=False),
            )
            return

        dev = self.usb_group.get_selected_device()
        if dev is None and not dry_run:
            self.console.append_line("[AVISO] No hay unidad USB conectada.")
            return
        dev_path = dev.path if dev else "/dev/sdX_simulado"
        if dry_run:
            self._start_flash([dev_path], dry_run=True)
            return
        confirm_destructive_action(
            self._get_window(),
            "¿Borrar y grabar esta unidad USB?",
            f"Todos los datos de {dev.display_name} se perderán permanentemente.",
            "Sí, grabar USB",
            lambda: self._start_flash([dev_path], dry_run=False),
        )

    def _start_flash(self, device_paths: list[str], dry_run: bool) -> None:
        self._busy = True
        self.flash_btn.set_sensitive(False)
        self.console.clear()
        mode = self.mode_row.get_selected()
        assert self._iso_path is not None

        if mode == 2:
            args = ["flash-multi", "--iso", self._iso_path, "--devices", *device_paths]
            if self.verify_row.get_active():
                args.append("--verify")
        elif mode == 1:
            scheme = "gpt" if self.scheme_row.get_selected() == 0 else "mbr"
            label = self.label_row.get_text().strip() or "ANDROFUS_WIN"
            args = ["flash-windows", "--iso", self._iso_path, "--device", device_paths[0], "--scheme", scheme, "--label", label]
            if not self.bypass_row.get_active():
                args.append("--no-bypass")
        else:
            args = ["flash-raw", "--iso", self._iso_path, "--device", device_paths[0]]
            if self.verify_row.get_active():
                args.append("--verify")

        if dry_run:
            args.append("--dry-run")

        add_pers = (mode == 0) and self.persistence_row.get_active()
        self.console.append_line(f"$ androfus-helper {' '.join(args)}")

        def _worker() -> None:
            def _on_event(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(float(ev.get("percent", 0)), str(ev.get("message", "")), float(ev.get("speed_mb_s", 0)))
                elif ev.get("type") == "log":
                    self.console.append_line(str(ev.get("message", "")))

            code, result, err = run_privileged_helper(args, on_event=_on_event)
            if code == 0 and result and result.get("ok"):
                self.console.append_line("[OK] Grabación principal completada.")
                if add_pers:
                    p_args = ["linux-persistence", "--device", device_paths[0]] + (["--dry-run"] if dry_run else [])
                    self.console.append_line(f"$ androfus-helper {' '.join(p_args)}")
                    pc, pr, pe = run_privileged_helper(p_args)
                    self.console.append_line(f"[PERSISTENCIA] {pr.get('data') if pc == 0 and pr else pe}")
                self.console.set_progress(100.0, "Operación finalizada correctamente.", 0.0)
            else:
                self.console.set_progress(0.0, f"Error ({code})", 0.0)
                self.console.append_line(f"[ERROR] {err}")
            GLib.idle_add(self._finish_flash)

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_flash(self) -> bool:
        self._busy = False
        self.flash_btn.set_sensitive(True)
        self.usb_group.refresh()
        self._refresh_multi_targets()
        return False
