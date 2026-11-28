"""Boot & Image extras views: OS Downloader, AndroBox VM (QEMU/KVM), Ghost Mounter & Shrinker."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.image_tools import list_active_mounts, shrink_and_compress_image  # noqa: E402
from androfus.core.os_downloader import OS_CATALOG, download_iso  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.core.vm_lab import detect_vm_capabilities, launch_vm  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup  # noqa: E402


class OsDownloaderView(Gtk.ScrolledWindow):
    """Official Linux/Rescue ISO downloader view."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._cancel = threading.Event()
        self._busy = False

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        dest_group = Adw.PreferencesGroup(title="Carpeta de descargas")
        default_dl = os.path.join(os.path.expanduser("~"), "Descargas")
        if not os.path.isdir(default_dl):
            default_dl = os.path.expanduser("~")
        self._dest_dir = default_dl
        self.dest_row = Adw.ActionRow(title="Directorio destino", subtitle=self._dest_dir)
        pick_btn = Gtk.Button(label="Cambiar carpeta…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick_folder)
        self.dest_row.add_suffix(pick_btn)
        dest_group.add(self.dest_row)
        root.append(dest_group)

        cat_group = Adw.PreferencesGroup(
            title="Catálogo oficial de imágenes ISO / IMG",
            description="Descargas directas HTTPS desde servidores oficiales.",
        )
        for entry in OS_CATALOG:
            row = Adw.ActionRow(
                title=f"{entry.name}  ({entry.approx_size})",
                subtitle=f"[{entry.category}] {entry.notes}",
            )
            dl_btn = Gtk.Button(label="Descargar")
            dl_btn.set_valign(Gtk.Align.CENTER)
            dl_btn.add_css_class("suggested-action")
            dl_btn.connect("clicked", lambda _b, e=entry: self._start_download(e.url, os.path.basename(e.url)))
            row.add_suffix(dl_btn)
            cat_group.add(row)
        root.append(cat_group)

        ctrl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancelar descarga")
        cancel_btn.add_css_class("destructive-action")
        cancel_btn.connect("clicked", lambda *_: self._cancel.set())
        ctrl_box.append(cancel_btn)
        root.append(ctrl_box)

        self.console = ConsoleProgressBox(title="Progreso de descarga")
        root.append(self.console)

    def _on_pick_folder(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar carpeta de descarga")
        dlg.select_folder(self._get_window(), None, self._on_folder_chosen)

    def _on_folder_chosen(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gfile = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gfile and gfile.get_path():
            self._dest_dir = gfile.get_path()
            self.dest_row.set_subtitle(self._dest_dir)

    def _start_download(self, url: str, filename: str) -> None:
        if self._busy:
            self.console.append_line("[AVISO] Ya hay una descarga en curso.")
            return
        self._busy = True
        self._cancel.clear()
        dst = os.path.join(self._dest_dir, filename)
        self.console.clear()
        self.console.append_line(f"Descargando {url}\n -> {dst}")

        def _worker() -> None:
            try:
                res = download_iso(url, dst, progress_cb=self.console.set_progress, cancel_event=self._cancel)
                self.console.append_line(f"[OK] Guardado ({format_bytes(int(res['bytes']))}): {dst}")
            except Exception as exc:  # noqa: BLE001
                self.console.set_progress(0.0, f"Error/Cancelado: {exc}", 0.0)
                self.console.append_line(f"[ERROR] {exc}")
            finally:
                GLib.idle_add(self._set_idle)

        threading.Thread(target=_worker, daemon=True).start()

    def _set_idle(self) -> bool:
        self._busy = False
        return False


class VmLabView(Gtk.ScrolledWindow):
    """AndroBox VM — Boot an ISO or USB stick inside QEMU/KVM."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._iso_path: str | None = None
        self._vm_proc = None

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        caps = detect_vm_capabilities()
        cap_group = Adw.PreferencesGroup(title="Motor AndroBox VM (QEMU / KVM)")
        cap_row = Adw.ActionRow(
            title="Estado de virtualización",
            subtitle=(
                f"QEMU: {caps.qemu_path or 'No instalado (sudo apt install qemu-system-x86 ovmf)'}  •  "
                f"KVM: {'Activo' if caps.kvm_available else 'Emulación software'}  •  "
                f"OVMF UEFI: {'Sí' if caps.ovmf_code_path else 'Legacy BIOS'}"
            ),
        )
        badge = Gtk.Label(label="LISTO" if caps.ready else "SIN QEMU")
        badge.set_valign(Gtk.Align.CENTER)
        badge.add_css_class("androfus-badge" if caps.ready else "androfus-warn-badge")
        cap_row.add_suffix(badge)
        cap_group.add(cap_row)
        root.append(cap_group)

        cfg_group = Adw.PreferencesGroup(title="Configuración de máquina virtual")
        self.src_mode = Adw.ComboRow(
            title="Origen de arranque",
            model=Gtk.StringList.new(["Archivo ISO", "Unidad USB (solo lectura)"]),
        )
        cfg_group.add(self.src_mode)

        self.iso_row = Adw.ActionRow(title="Archivo ISO", subtitle="Ninguna ISO seleccionada")
        pick_btn = Gtk.Button(label="Elegir ISO…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick_iso)
        self.iso_row.add_suffix(pick_btn)
        cfg_group.add(self.iso_row)

        self.usb_group = UsbSelectorGroup(title="Unidad USB (si eliges arrancar USB)")
        root.append(cfg_group)
        root.append(self.usb_group)

        hw_group = Adw.PreferencesGroup(title="Hardware virtual")
        self.ram_row = Adw.ComboRow(
            title="Memoria RAM",
            model=Gtk.StringList.new(["1024 MiB", "2048 MiB", "4096 MiB", "8192 MiB"]),
        )
        self.ram_row.set_selected(1)
        hw_group.add(self.ram_row)

        self.cpu_row = Adw.ComboRow(
            title="Núcleos CPU",
            model=Gtk.StringList.new(["1", "2", "4", "8"]),
        )
        self.cpu_row.set_selected(1)
        hw_group.add(self.cpu_row)

        self.uefi_row = Adw.SwitchRow(title="Usar firmware UEFI (OVMF)", active=bool(caps.ovmf_code_path))
        hw_group.add(self.uefi_row)
        self.kvm_row = Adw.SwitchRow(title="Aceleración KVM por hardware", active=caps.kvm_available)
        hw_group.add(self.kvm_row)
        root.append(hw_group)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, halign=Gtk.Align.END)
        stop_btn = Gtk.Button(label="Detener VM")
        stop_btn.add_css_class("destructive-action")
        stop_btn.connect("clicked", lambda *_: self.cleanup())
        start_btn = Gtk.Button(label="Arrancar AndroBox VM")
        start_btn.add_css_class("suggested-action")
        start_btn.add_css_class("pill")
        start_btn.connect("clicked", self._on_start_vm)
        btns.append(stop_btn)
        btns.append(start_btn)
        root.append(btns)

        self.console = ConsoleProgressBox(title="Salida de AndroBox VM")
        root.append(self.console)

    def _on_pick_iso(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Elegir ISO para AndroBox VM")
        dlg.open(self._get_window(), None, self._handle_iso)

    def _handle_iso(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._iso_path = gf.get_path()
            self.iso_row.set_subtitle(self._iso_path)

    def _on_start_vm(self, *_args) -> None:
        is_usb = self.src_mode.get_selected() == 1
        if is_usb:
            dev = self.usb_group.get_selected_device()
            if dev is None:
                self.console.append_line("[AVISO] No hay USB seleccionado.")
                return
            src_path = dev.path
            src_type = "usb"
        else:
            if not self._iso_path:
                self.console.append_line("[AVISO] Selecciona una ISO primero.")
                return
            src_path = self._iso_path
            src_type = "iso"

        ram = [1024, 2048, 4096, 8192][self.ram_row.get_selected()]
        cpus = [1, 2, 4, 8][self.cpu_row.get_selected()]
        self.console.clear()
        self.console.append_line(f"Iniciando QEMU ({src_type}: {src_path}, {ram} MiB RAM, {cpus} vCPU)...")

        def _worker() -> None:
            try:
                proc = launch_vm(
                    source_path=src_path,
                    source_type=src_type,
                    ram_mb=ram,
                    cpus=cpus,
                    uefi=self.uefi_row.get_active(),
                    enable_kvm=self.kvm_row.get_active(),
                )
                self._vm_proc = proc
                self.console.set_progress(100.0, "AndroBox VM en ejecución", 0.0)
                _, err = proc.communicate()
                if err:
                    self.console.append_line(err.strip())
                self.console.append_line(f"[VM] Cerrada (código {proc.returncode}).")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def cleanup(self) -> None:
        if self._vm_proc is not None and self._vm_proc.poll() is None:
            self._vm_proc.terminate()
            self._vm_proc = None


class MounterShrinkerView(Gtk.ScrolledWindow):
    """Ghost Read-Only Mounter + Image Shrinker / Compressor."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._src_file: str | None = None

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # Ghost Mounter
        mnt_group = Adw.PreferencesGroup(
            title="Ghost Mounter (Montaje forense solo lectura)",
            description="Monta una ISO/IMG con loop,ro sin modificar su contenido ni fechas.",
        )
        self.mnt_iso_row = Adw.ActionRow(title="Imagen ISO / IMG a montar", subtitle="Ninguna seleccionada")
        pick_mnt = Gtk.Button(label="Elegir imagen…")
        pick_mnt.set_valign(Gtk.Align.CENTER)
        pick_mnt.connect("clicked", lambda *_: self._pick_file(self._set_mnt_file))
        self.mnt_iso_row.add_suffix(pick_mnt)
        mnt_group.add(self.mnt_iso_row)

        self.mnt_target_row = Adw.EntryRow(title="Punto de montaje")
        self.mnt_target_row.set_text("/mnt/androfus_ro")
        mnt_group.add(self.mnt_target_row)

        self.dry_run_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        mnt_group.add(self.dry_run_row)

        mnt_btns = Adw.ActionRow(title="Control de montaje")
        b_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_box.set_valign(Gtk.Align.CENTER)
        b_mnt = Gtk.Button(label="Montar (RO)")
        b_mnt.add_css_class("suggested-action")
        b_mnt.connect("clicked", self._on_mount_ro)
        b_umnt = Gtk.Button(label="Desmontar")
        b_umnt.connect("clicked", self._on_unmount)
        b_list = Gtk.Button(label="Ver montajes")
        b_list.connect("clicked", self._on_list_mounts)
        b_box.append(b_mnt)
        b_box.append(b_umnt)
        b_box.append(b_list)
        mnt_btns.add_suffix(b_box)
        mnt_group.add(mnt_btns)
        root.append(mnt_group)

        # Image Shrinker / Compressor
        shr_group = Adw.PreferencesGroup(title="Image Shrinker & Compresor (.zst / .xz / .gz / Trim ceros)")
        self.shr_file_row = Adw.ActionRow(title="Imagen .img / .iso origen", subtitle="Ninguna seleccionada")
        pick_shr = Gtk.Button(label="Elegir .img/.iso…")
        pick_shr.set_valign(Gtk.Align.CENTER)
        pick_shr.connect("clicked", lambda *_: self._pick_file(self._set_shr_file))
        self.shr_file_row.add_suffix(pick_shr)
        shr_group.add(self.shr_file_row)

        self.method_row = Adw.ComboRow(
            title="Método de reducción",
            model=Gtk.StringList.new(["zstd (Ultra rápido)", "xz (Máxima compresión)", "gzip (Universal)", "trim (Recortar ceros finales)"]),
        )
        shr_group.add(self.method_row)

        shr_act = Adw.ActionRow(title="Procesar imagen")
        shr_btn = Gtk.Button(label="Comprimir / Reducir…")
        shr_btn.set_valign(Gtk.Align.CENTER)
        shr_btn.add_css_class("suggested-action")
        shr_btn.connect("clicked", self._on_shrink)
        shr_act.add_suffix(shr_btn)
        shr_group.add(shr_act)
        root.append(shr_group)

        self.console = ConsoleProgressBox(title="Registro de Mounter & Shrinker")
        root.append(self.console)

    def _pick_file(self, cb) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar archivo ISO o IMG")
        dlg.open(self._get_window(), None, lambda d, r: self._finish_pick(d, r, cb))

    @staticmethod
    def _finish_pick(dlg: Gtk.FileDialog, res: Gio.AsyncResult, cb) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            cb(gf.get_path())

    def _set_mnt_file(self, path: str) -> None:
        self._mnt_src = path
        self.mnt_iso_row.set_subtitle(path)

    def _set_shr_file(self, path: str) -> None:
        self._src_file = path
        self.shr_file_row.set_subtitle(path)

    def _on_mount_ro(self, *_args) -> None:
        src = getattr(self, "_mnt_src", None)
        if not src:
            self.console.append_line("[AVISO] Elige primero una imagen ISO/IMG.")
            return
        mp = self.mnt_target_row.get_text().strip() or "/mnt/androfus_ro"
        args = ["mount-ro", "--source", src, "--mountpoint", mp, "--loop"]
        if self.dry_run_row.get_active():
            args.append("--dry-run")
        self._run_helper(args)

    def _on_unmount(self, *_args) -> None:
        mp = self.mnt_target_row.get_text().strip() or "/mnt/androfus_ro"
        args = ["unmount-path", "--mountpoint", mp]
        if self.dry_run_row.get_active():
            args.append("--dry-run")
        self._run_helper(args)

    def _on_list_mounts(self, *_args) -> None:
        mounts = list_active_mounts(filter_prefix="/mnt/androfus")
        self.console.clear()
        if not mounts:
            self.console.append_line("No hay montajes activos bajo /mnt/androfus*.")
            return
        for m in mounts:
            self.console.append_line(f"{m.source} -> {m.target} ({m.fstype}, {m.options})")

    def _run_helper(self, args: list[str]) -> None:
        self.console.clear()
        self.console.append_line(f"$ androfus-helper {' '.join(args)}")

        def _worker() -> None:
            code, res, err = run_privileged_helper(args)
            if code == 0 and res and res.get("ok"):
                self.console.set_progress(100.0, "Operación completada.", 0.0)
                self.console.append_line(f"[OK] {res.get('data')}")
            else:
                self.console.append_line(f"[ERROR] {err}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_shrink(self, *_args) -> None:
        if not self._src_file:
            self.console.append_line("[AVISO] Elige primero la imagen de origen.")
            return
        method = ["zstd", "xz", "gzip", "trim"][self.method_row.get_selected()]
        ext_map = {"zstd": ".zst", "xz": ".xz", "gzip": ".gz", "trim": ".trimmed.img"}
        suggested = os.path.basename(self._src_file) + ext_map[method]
        dlg = Gtk.FileDialog(title="Guardar imagen procesada", initial_name=suggested)
        dlg.save(self._get_window(), None, lambda d, r: self._start_shrink(d, r, method))

    def _start_shrink(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, method: str) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        dst = gf.get_path()
        src = self._src_file
        assert src is not None
        self.console.clear()
        self.console.append_line(f"Reduciendo {src} -> {dst} ({method})…")

        def _worker() -> None:
            try:
                out = shrink_and_compress_image(src, dst, method=method, progress_cb=self.console.set_progress)
                self.console.append_line(f"[OK] {out}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()
