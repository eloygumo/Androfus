"""Module 3: GParted-style Partition Manager view with Cairo visual partition map."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from androfus.core.disk_lab import SUPPORTED_FILESYSTEMS  # noqa: E402
from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.partition_lab import PartitionSegment, inspect_disk_partitions, validate_partition_fs  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup, confirm_destructive_action  # noqa: E402

FS_COLORS = {
    "fat16": (0.18, 0.58, 0.38),
    "fat32": (0.16, 0.65, 0.45),
    "exfat": (0.20, 0.55, 0.72),
    "ntfs": (0.27, 0.48, 0.76),
    "ext2": (0.45, 0.42, 0.75),
    "ext3": (0.48, 0.39, 0.72),
    "ext4": (0.55, 0.35, 0.70),
    "btrfs": (0.76, 0.50, 0.18),
    "xfs": (0.75, 0.38, 0.25),
    "f2fs": (0.14, 0.62, 0.62),
    "udf": (0.50, 0.55, 0.60),
    "linux-swap": (0.70, 0.25, 0.28),
    "unallocated": (0.20, 0.23, 0.28),
}


class PartitionManagerView(Gtk.ScrolledWindow):
    """Integrated GParted-style external USB partition editor."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._segments: tuple[PartitionSegment, ...] = ()
        self._total_bytes: int = 1

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        clamp.set_child(root)
        self.set_child(clamp)

        self.usb_group = UsbSelectorGroup(title="Unidad USB externa")
        self.usb_group.combo_row.connect("notify::selected", lambda *_: self._on_inspect())
        root.append(self.usb_group)

        # GParted-style Cairo Visual Bar Card
        map_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        map_card.add_css_class("androfus-card")
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.map_title = Gtk.Label(label="Mapa visual de particiones (estilo GParted)", xalign=0.0, hexpand=True)
        self.map_title.add_css_class("heading")
        insp_btn = Gtk.Button(label="Actualizar mapa")
        insp_btn.connect("clicked", lambda *_: self._on_inspect())
        hdr.append(self.map_title)
        hdr.append(insp_btn)
        map_card.append(hdr)

        self.drawing_area = Gtk.DrawingArea(content_height=64)
        self.drawing_area.set_draw_func(self._draw_partition_bar)
        map_card.append(self.drawing_area)
        root.append(map_card)

        # Operations
        ops = Adw.PreferencesGroup(title="Operaciones de tabla y particiones")
        self.part_num_row = Adw.EntryRow(title="Nº de partición objetivo (ej: 1)")
        self.part_num_row.set_text("1")
        ops.add(self.part_num_row)

        # Create / Convert table
        tbl_row = Adw.ActionRow(title="Tabla de particiones (GPT / MBR)")
        tbl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        tbl_box.set_valign(Gtk.Align.CENTER)
        for lbl, args in [
            ("Nueva GPT", ("partition-table", "--scheme", "gpt")),
            ("Nueva MBR", ("partition-table", "--scheme", "mbr")),
            ("Convertir a GPT", ("partition-convert", "--target", "gpt")),
            ("Convertir a MBR", ("partition-convert", "--target", "mbr")),
        ]:
            b = Gtk.Button(label=lbl)
            b.connect("clicked", lambda _b, a=args: self._exec_usb_op(list(a), destructive=("table" in a[0])))
            tbl_box.append(b)
        tbl_row.add_suffix(tbl_box)
        ops.add(tbl_row)

        # Add / Delete / Resize
        fs_names = [f["id"] for f in SUPPORTED_FILESYSTEMS]
        self.add_fs_row = Adw.ComboRow(title="Sistema al añadir partición", model=Gtk.StringList.new(fs_names))
        self.add_range_row = Adw.EntryRow(title="Rango inicio/fin (ej: 1MiB 100%)")
        self.add_range_row.set_text("1MiB 100%")
        add_btn = Gtk.Button(label="Crear partición")
        add_btn.set_valign(Gtk.Align.CENTER)
        add_btn.add_css_class("suggested-action")
        add_btn.connect("clicked", self._on_add_part)
        del_btn = Gtk.Button(label="Eliminar nº")
        del_btn.set_valign(Gtk.Align.CENTER)
        del_btn.add_css_class("destructive-action")
        del_btn.connect("clicked", self._on_delete_part)
        self.add_range_row.add_suffix(add_btn)
        self.add_range_row.add_suffix(del_btn)
        ops.add(self.add_fs_row)
        ops.add(self.add_range_row)

        self.resize_end_row = Adw.EntryRow(title="Redimensionar partición nº hasta (ej: 4000MiB o 100%)")
        self.resize_end_row.set_text("100%")
        res_btn = Gtk.Button(label="Redimensionar")
        res_btn.set_valign(Gtk.Align.CENTER)
        res_btn.connect("clicked", self._on_resize)
        self.resize_end_row.add_suffix(res_btn)
        ops.add(self.resize_end_row)

        # Label & UUID
        self.label_edit_row = Adw.EntryRow(title="Cambiar etiqueta de partición nº")
        self.label_edit_row.set_text("USB_DATA")
        lbl_btn = Gtk.Button(label="Aplicar etiqueta")
        lbl_btn.set_valign(Gtk.Align.CENTER)
        lbl_btn.connect("clicked", self._on_set_label)
        uuid_btn = Gtk.Button(label="Nuevo UUID")
        uuid_btn.set_valign(Gtk.Align.CENTER)
        uuid_btn.connect("clicked", self._on_set_uuid)
        self.label_edit_row.add_suffix(lbl_btn)
        self.label_edit_row.add_suffix(uuid_btn)
        ops.add(self.label_edit_row)

        # Flags & Mount/Unmount
        self.flag_row = Adw.ComboRow(title="Gestionar flag", model=Gtk.StringList.new(["boot", "esp", "lba", "hidden", "msftdata"]))
        f_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        f_box.set_valign(Gtk.Align.CENTER)
        f_on = Gtk.Button(label="Activar flag")
        f_on.connect("clicked", lambda *_: self._on_flag(True))
        f_off = Gtk.Button(label="Quitar flag")
        f_off.connect("clicked", lambda *_: self._on_flag(False))
        f_box.append(f_on)
        f_box.append(f_off)
        self.flag_row.add_suffix(f_box)
        ops.add(self.flag_row)

        mnt_row = Adw.ActionRow(title="Montar / Desmontar partición nº en /mnt/androfus_part")
        m_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        m_box.set_valign(Gtk.Align.CENTER)
        b_m = Gtk.Button(label="Montar")
        b_m.connect("clicked", self._on_mount)
        b_u = Gtk.Button(label="Desmontar")
        b_u.connect("clicked", self._on_unmount)
        m_box.append(b_m)
        m_box.append(b_u)
        mnt_row.add_suffix(m_box)
        ops.add(mnt_row)

        self.dry_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        ops.add(self.dry_row)
        root.append(ops)

        self.console = ConsoleProgressBox(title="Detalles de particiones")
        root.append(self.console)
        self._on_inspect()

    def _draw_partition_bar(self, _area: Gtk.DrawingArea, cr, width: int, height: int) -> None:
        if width <= 4 or height <= 4:
            return
        # Background
        cr.set_source_rgb(0.09, 0.11, 0.14)
        cr.rectangle(0, 0, width, height)
        cr.fill()

        if not self._segments or self._total_bytes <= 0:
            cr.set_source_rgb(0.55, 0.58, 0.62)
            cr.move_to(12, height / 2 + 4)
            cr.show_text("Conecta un USB para visualizar su mapa de particiones")
            return

        x_cur = 2.0
        usable_w = max(10.0, width - 4.0)
        for seg in self._segments:
            seg_w = max(24.0, (seg.size_bytes / self._total_bytes) * usable_w)
            if x_cur + seg_w > width - 2:
                seg_w = max(8.0, width - 2 - x_cur)
            col = FS_COLORS.get(seg.fstype.lower(), (0.28, 0.52, 0.45))
            cr.set_source_rgb(*col)
            cr.rectangle(x_cur, 4, max(4.0, seg_w - 2), height - 8)
            cr.fill()
            cr.set_source_rgb(0.95, 0.97, 0.99)
            label_txt = f"#{seg.number} {seg.fstype}" if seg.number else "Sin asignar"
            if seg_w > 70:
                cr.move_to(x_cur + 6, height / 2 - 2)
                cr.show_text(label_txt[:18])
                cr.move_to(x_cur + 6, height / 2 + 13)
                cr.show_text(format_bytes(seg.size_bytes))
            x_cur += seg_w

    def _on_inspect(self, *_args) -> None:
        dev = self.usb_group.get_selected_device()
        self.console.clear()
        if not dev:
            self._segments = ()
            self.drawing_area.queue_draw()
            return
        try:
            rep = inspect_disk_partitions(dev.path)
            self._segments = rep.segments
            self._total_bytes = max(1, dev.size_bytes)
            self.map_title.set_label(f"{dev.path} — Tabla: {rep.table_type} ({format_bytes(dev.size_bytes)})")
            self.console.append_line(rep.raw_summary)
            for p in dev.partitions:
                ok, det = validate_partition_fs(p.path)
                self.console.append_line(f"  [{'OK' if ok else 'INFO'}] {det}")
            self.drawing_area.queue_draw()
        except Exception as exc:  # noqa: BLE001
            self.console.append_line(f"[ERROR] {exc}")

    def _part_num(self) -> str:
        raw = self.part_num_row.get_text().strip()
        return raw if raw.isdigit() else "1"

    def _exec_usb_op(self, extra_args: list[str], destructive: bool = False) -> None:
        dry = self.dry_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta un USB primero.")
            return
        dev_path = dev.path if dev else "/dev/sdX_sim"
        args = [extra_args[0], "--device", dev_path, *extra_args[1:]]
        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return
        if destructive:
            confirm_destructive_action(
                self._get_window(),
                "Confirmar modificación de particiones",
                f"Operación '{extra_args[0]}' sobre {dev_path}. Revisa que no afecte datos necesarios.",
                "Continuar",
                lambda: self._run_helper(args),
            )
        else:
            self._run_helper(args)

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
            GLib.idle_add(self._refresh_all)

        threading.Thread(target=_worker, daemon=True).start()

    def _refresh_all(self) -> bool:
        self.usb_group.refresh()
        self._on_inspect()
        return False

    def _on_add_part(self, *_args) -> None:
        fs = [f["id"] for f in SUPPORTED_FILESYSTEMS][self.add_fs_row.get_selected()]
        parts = self.add_range_row.get_text().split()
        start = parts[0] if len(parts) >= 1 else "1MiB"
        end = parts[1] if len(parts) >= 2 else "100%"
        self._exec_usb_op(["partition-add", "--fs", fs, "--start", start, "--end", end])

    def _on_delete_part(self, *_args) -> None:
        self._exec_usb_op(["partition-delete", "--number", self._part_num()], destructive=True)

    def _on_resize(self, *_args) -> None:
        new_end = self.resize_end_row.get_text().strip() or "100%"
        self._exec_usb_op(["partition-resize", "--number", self._part_num(), "--new-end", new_end], destructive=True)

    def _on_set_label(self, *_args) -> None:
        lbl = self.label_edit_row.get_text().strip() or "USB_DATA"
        self._exec_usb_op(["partition-label", "--number", self._part_num(), "--label", lbl])

    def _on_set_uuid(self, *_args) -> None:
        self._exec_usb_op(["partition-uuid", "--number", self._part_num()])

    def _on_flag(self, on: bool) -> None:
        flg = ["boot", "esp", "lba", "hidden", "msftdata"][self.flag_row.get_selected()]
        extra = ["partition-flag", "--number", self._part_num(), "--flag", flg]
        if not on:
            extra.append("--off")
        self._exec_usb_op(extra)

    def _on_mount(self, *_args) -> None:
        dry = self.dry_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            return
        num = int(self._part_num())
        src = dev.partitions[num - 1].path if (dev and num <= len(dev.partitions)) else f"{dev.path if dev else '/dev/sdX'}{num}"
        args = ["mount-ro", "--source", src, "--mountpoint", "/mnt/androfus_part"] + (["--dry-run"] if dry else [])
        self._run_helper(args)

    def _on_unmount(self, *_args) -> None:
        dry = self.dry_row.get_active()
        args = ["unmount-path", "--mountpoint", "/mnt/androfus_part"] + (["--dry-run"] if dry else [])
        self._run_helper(args)
