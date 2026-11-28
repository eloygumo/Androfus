"""Disk Pro views: Partition Manager, Hex Sector Viewer, Benchmark/Fake-USB & Secure Wiper."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.benchmark_lab import run_fake_capacity_test, run_usb_benchmark  # noqa: E402
from androfus.core.disk_lab import wipe_free_space  # noqa: E402
from androfus.core.partition_lab import inspect_disk_partitions, validate_partition_fs  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.core.sector_lab import read_file_or_device_sectors  # noqa: E402
from androfus.ui.widgets import (  # noqa: E402
    ConsoleProgressBox,
    UsbSelectorGroup,
    confirm_destructive_action,
)


class PartitionManagerView(Gtk.ScrolledWindow):
    """USB Partition table inspector, GPT/MBR initializer & partition editor."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        self.usb_group = UsbSelectorGroup(title="Unidad USB destino")
        root.append(self.usb_group)

        ops = Adw.PreferencesGroup(title="Operaciones de particionado")
        insp_row = Adw.ActionRow(title="Inspeccionar tabla de particiones y validar FS")
        insp_btn = Gtk.Button(label="Inspeccionar")
        insp_btn.set_valign(Gtk.Align.CENTER)
        insp_btn.add_css_class("suggested-action")
        insp_btn.connect("clicked", self._on_inspect)
        insp_row.add_suffix(insp_btn)
        ops.add(insp_row)

        self.scheme_row = Adw.ComboRow(title="Nueva tabla", model=Gtk.StringList.new(["GPT", "MBR"]))
        tbl_btn = Gtk.Button(label="Crear tabla")
        tbl_btn.set_valign(Gtk.Align.CENTER)
        tbl_btn.add_css_class("destructive-action")
        tbl_btn.connect("clicked", self._on_create_table)
        self.scheme_row.add_suffix(tbl_btn)
        ops.add(self.scheme_row)

        self.part_fs_row = Adw.ComboRow(
            title="Añadir partición primaria",
            model=Gtk.StringList.new(["fat32", "exfat", "ntfs", "ext4"]),
        )
        add_btn = Gtk.Button(label="Añadir (1MiB-100%)")
        add_btn.set_valign(Gtk.Align.CENTER)
        add_btn.connect("clicked", self._on_add_part)
        self.part_fs_row.add_suffix(add_btn)
        ops.add(self.part_fs_row)

        self.del_num_row = Adw.EntryRow(title="Eliminar partición nº (ej: 1)")
        self.del_num_row.set_text("1")
        del_btn = Gtk.Button(label="Eliminar")
        del_btn.set_valign(Gtk.Align.CENTER)
        del_btn.add_css_class("destructive-action")
        del_btn.connect("clicked", self._on_del_part)
        self.del_num_row.add_suffix(del_btn)
        ops.add(self.del_num_row)

        self.dry_run_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        ops.add(self.dry_run_row)
        root.append(ops)

        self.console = ConsoleProgressBox(title="Tabla de particiones")
        root.append(self.console)

    def _on_inspect(self, *_args) -> None:
        dev = self.usb_group.get_selected_device()
        if not dev:
            self.console.append_line("[AVISO] Conecta un USB primero.")
            return
        self.console.clear()
        try:
            rep = inspect_disk_partitions(dev.path)
            self.console.append_line(f"Dispositivo: {rep.device.display_name} | Tabla: {rep.table_type}")
            self.console.append_line(rep.raw_summary)
            for p in dev.partitions:
                ok, detail = validate_partition_fs(p.path)
                self.console.append_line(f"  [{ 'OK' if ok else 'INFO' }] {detail}")
        except Exception as exc:  # noqa: BLE001
            self.console.append_line(f"[ERROR] {exc}")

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
            GLib.idle_add(self.usb_group.refresh)

        threading.Thread(target=_worker, daemon=True).start()

    def _target_or_dry(self) -> tuple[str | None, bool]:
        dry = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta una unidad USB.")
            return None, False
        return (dev.path if dev else "/dev/sdX_simulado"), dry

    def _on_create_table(self, *_args) -> None:
        path, dry = self._target_or_dry()
        if not path:
            return
        sch = ["gpt", "mbr"][self.scheme_row.get_selected()]
        args = ["partition-table", "--device", path, "--scheme", sch]
        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return
        confirm_destructive_action(
            self._get_window(),
            "¿Crear nueva tabla de particiones?",
            f"Se borrarán todas las particiones de {path} y se creará tabla {sch.upper()}.",
            "Crear tabla",
            lambda: self._run_helper(args),
        )

    def _on_add_part(self, *_args) -> None:
        path, dry = self._target_or_dry()
        if not path:
            return
        fs = ["fat32", "exfat", "ntfs", "ext4"][self.part_fs_row.get_selected()]
        args = ["partition-add", "--device", path, "--fs", fs, "--start", "1MiB", "--end", "100%"]
        if dry:
            args.append("--dry-run")
        self._run_helper(args)

    def _on_del_part(self, *_args) -> None:
        path, dry = self._target_or_dry()
        if not path:
            return
        num = self.del_num_row.get_text().strip()
        if not num.isdigit():
            self.console.append_line("[AVISO] Número de partición inválido.")
            return
        args = ["partition-delete", "--device", path, "--number", num]
        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return
        confirm_destructive_action(
            self._get_window(),
            f"¿Eliminar partición {num}?",
            f"Se eliminará la partición #{num} en {path}.",
            "Eliminar",
            lambda: self._run_helper(args),
        )


class HexSectorView(Gtk.ScrolledWindow):
    """Hexadecimal LBA Sector Viewer & Boot Signature Decoder."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._file_path: str | None = None

        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        clamp.set_child(root)
        self.set_child(clamp)

        self.usb_group = UsbSelectorGroup(title="Origen (USB o archivo ISO/IMG)")
        root.append(self.usb_group)

        grp = Adw.PreferencesGroup(title="Parámetros de lectura de sector")
        self.file_row = Adw.ActionRow(title="Archivo ISO/IMG (opcional)", subtitle="Si eliges archivo se lee sin root; si no, lee el USB vía Polkit")
        pick_btn = Gtk.Button(label="Elegir archivo…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick_file)
        clr_btn = Gtk.Button(label="Usar USB")
        clr_btn.set_valign(Gtk.Align.CENTER)
        clr_btn.connect("clicked", self._on_clear_file)
        self.file_row.add_suffix(pick_btn)
        self.file_row.add_suffix(clr_btn)
        grp.add(self.file_row)

        self.lba_row = Adw.EntryRow(title="LBA inicial (sector de 512 bytes)")
        self.lba_row.set_text("0")
        grp.add(self.lba_row)

        self.cnt_row = Adw.EntryRow(title="Cantidad de sectores (1-16)")
        self.cnt_row.set_text("1")
        grp.add(self.cnt_row)

        act = Adw.ActionRow(title="Lectura hexadecimal")
        read_btn = Gtk.Button(label="Leer sectores")
        read_btn.set_valign(Gtk.Align.CENTER)
        read_btn.add_css_class("suggested-action")
        read_btn.connect("clicked", self._on_read_sectors)
        act.add_suffix(read_btn)
        grp.add(act)
        root.append(grp)

        self.console = ConsoleProgressBox(title="Volcado Hexadecimal + Firmas detectadas")
        root.append(self.console)

    def _on_pick_file(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar archivo para leer sectores")
        dlg.open(self._get_window(), None, self._finish_pick)

    def _finish_pick(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._file_path = gf.get_path()
            self.file_row.set_subtitle(self._file_path)

    def _on_clear_file(self, *_args) -> None:
        self._file_path = None
        self.file_row.set_subtitle("Modo USB activo (vía Polkit)")

    def _on_read_sectors(self, *_args) -> None:
        try:
            lba = int(self.lba_row.get_text().strip() or "0")
            cnt = int(self.cnt_row.get_text().strip() or "1")
        except ValueError:
            self.console.append_line("[ERROR] LBA y sectores deben ser números enteros.")
            return

        self.console.clear()
        if self._file_path:
            try:
                sec = read_file_or_device_sectors(self._file_path, lba=lba, count=cnt)
                self.console.append_line("Firmas: " + " | ".join(sec.signatures))
                self.console.append_line(sec.hex_dump)
                self.console.set_progress(100.0, f"Leído LBA {lba}", 0.0)
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")
            return

        dev = self.usb_group.get_selected_device()
        if not dev:
            self.console.append_line("[AVISO] Elige un archivo o conecta una unidad USB.")
            return
        args = ["read-sector", "--device", dev.path, "--lba", str(lba), "--count", str(cnt)]

        def _worker() -> None:
            code, res, err = run_privileged_helper(args)
            if code == 0 and res and res.get("ok"):
                data = res.get("data", {})
                sigs = data.get("signatures", [])
                self.console.append_line("Firmas: " + " | ".join(sigs))
                self.console.append_line(str(data.get("hex_dump", "")))
                self.console.set_progress(100.0, f"Sector LBA {lba} leído", 0.0)
            else:
                self.console.append_line(f"[ERROR] {err}")

        threading.Thread(target=_worker, daemon=True).start()


class BenchmarkStressView(Gtk.ScrolledWindow):
    """USB Benchmark Pro & Counterfeit/Fake Capacity Stress Test."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._folder: str | None = None

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(
            title="Benchmark Pro & Test de Capacidad Real",
            description="Selecciona la carpeta montada de tu USB (o carpeta local) para medir R/W real y detectar falsificaciones.",
        )
        self.dir_row = Adw.ActionRow(title="Carpeta / USB montado", subtitle="Ninguna seleccionada")
        pick_btn = Gtk.Button(label="Elegir carpeta…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick_dir)
        self.dir_row.add_suffix(pick_btn)
        grp.add(self.dir_row)

        self.size_row = Adw.ComboRow(
            title="Tamaño de prueba (MiB)",
            model=Gtk.StringList.new(["16 MiB", "64 MiB", "256 MiB", "512 MiB"]),
        )
        self.size_row.set_selected(1)
        grp.add(self.size_row)

        act_row = Adw.ActionRow(title="Ejecutar pruebas")
        b_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_box.set_valign(Gtk.Align.CENTER)
        b1 = Gtk.Button(label="Benchmark R/W")
        b1.add_css_class("suggested-action")
        b1.connect("clicked", self._on_bench)
        b2 = Gtk.Button(label="Detectar USB Falso")
        b2.connect("clicked", self._on_fake_test)
        b_box.append(b1)
        b_box.append(b2)
        act_row.add_suffix(b_box)
        grp.add(act_row)
        root.append(grp)

        self.console = ConsoleProgressBox(title="Resultados de Rendimiento e Integridad")
        root.append(self.console)

    def _on_pick_dir(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Elegir punto de montaje del USB")
        dlg.select_folder(self._get_window(), None, self._finish_dir)

    def _finish_dir(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._folder = gf.get_path()
            self.dir_row.set_subtitle(self._folder)

    def _on_bench(self, *_args) -> None:
        if not self._folder:
            self.console.append_line("[AVISO] Elige primero una carpeta montada.")
            return
        mb = [16, 64, 256, 512][self.size_row.get_selected()]
        folder = self._folder
        self.console.clear()

        def _worker() -> None:
            try:
                res = run_usb_benchmark(folder, size_mb=mb, progress_cb=self.console.set_progress)
                self.console.append_line(
                    f"[BENCHMARK] {res.test_mb} MiB -> Escritura: {res.write_mb_s} MiB/s | Lectura: {res.read_mb_s} MiB/s ({res.elapsed_sec}s)"
                )
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_fake_test(self, *_args) -> None:
        if not self._folder:
            self.console.append_line("[AVISO] Elige primero una carpeta montada.")
            return
        mb = [16, 64, 256, 512][self.size_row.get_selected()]
        folder = self._folder
        self.console.clear()

        def _worker() -> None:
            try:
                res = run_fake_capacity_test(folder, size_mb=mb, block_mb=4, progress_cb=self.console.set_progress)
                self.console.append_line(f"[CAPACIDAD] {res.summary}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()


class SecureWiperView(Gtk.ScrolledWindow):
    """USB Data Wiper (Zero / Random / DoD 3-pass) + Free-space Shredder."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._free_dir: str | None = None

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        self.usb_group = UsbSelectorGroup(title="1. Borrado completo de USB (destructivo)")
        root.append(self.usb_group)

        grp = Adw.PreferencesGroup(title="Modo de borrado seguro")
        self.mode_row = Adw.ComboRow(
            title="Algoritmo de sobrescritura",
            model=Gtk.StringList.new(["Ceros (1 pasada rápida)", "Aleatorio CSPRNG (1 pasada)", "DoD 3 pasadas (0x00 / 0xFF / Aleatorio)"]),
        )
        grp.add(self.mode_row)
        self.dry_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        grp.add(self.dry_row)
        act = Adw.ActionRow(title="Ejecutar borrado total")
        wipe_btn = Gtk.Button(label="Borrar USB completo")
        wipe_btn.set_valign(Gtk.Align.CENTER)
        wipe_btn.add_css_class("destructive-action")
        wipe_btn.connect("clicked", self._on_wipe_disk)
        act.add_suffix(wipe_btn)
        grp.add(act)
        root.append(grp)

        free_grp = Adw.PreferencesGroup(title="2. Limpiar solo espacio libre (sin borrar archivos actuales)")
        self.free_row = Adw.ActionRow(title="Carpeta / USB montado", subtitle="Ninguna seleccionada")
        pick_btn = Gtk.Button(label="Elegir carpeta…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick_free)
        free_btn = Gtk.Button(label="Limpiar espacio libre (64 MiB prueba)")
        free_btn.set_valign(Gtk.Align.CENTER)
        free_btn.connect("clicked", self._on_wipe_free)
        self.free_row.add_suffix(pick_btn)
        self.free_row.add_suffix(free_btn)
        free_grp.add(self.free_row)
        root.append(free_grp)

        self.console = ConsoleProgressBox(title="Estado del Data Wiper")
        root.append(self.console)

    def _on_wipe_disk(self, *_args) -> None:
        dry = self.dry_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta una unidad USB.")
            return
        mode = ["zero", "random", "dod3"][self.mode_row.get_selected()]
        path = dev.path if dev else "/dev/sdX_simulado"
        args = ["secure-wipe", "--device", path, "--mode", mode]
        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return

        confirm_destructive_action(
            self._get_window(),
            "¿Destruir todos los datos del USB?",
            f"Sobrescribirá completamente {dev.display_name} con método {mode.upper()}. Irreversible.",
            "Destruir datos",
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
                self.console.set_progress(100.0, "Limpieza segura terminada.", 0.0)
                self.console.append_line(f"[OK] {res.get('data')}")
            else:
                self.console.append_line(f"[ERROR] {err}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_pick_free(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar carpeta montada")
        dlg.select_folder(self._get_window(), None, self._finish_free)

    def _finish_free(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._free_dir = gf.get_path()
            self.free_row.set_subtitle(self._free_dir)

    def _on_wipe_free(self, *_args) -> None:
        if not self._free_dir:
            self.console.append_line("[AVISO] Elige primero una carpeta.")
            return
        target = self._free_dir
        self.console.clear()

        def _worker() -> None:
            try:
                out = wipe_free_space(target, mode="zero", max_mb=64, progress_cb=self.console.set_progress)
                self.console.append_line(f"[OK] {out}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()
