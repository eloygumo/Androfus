"""Module 6: KDiskMark-style Storage Benchmarks with Cairo Real-Time Graph, History & Compare."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.benchmark_lab import (  # noqa: E402
    FullBenchmarkResult,
    compare_benchmarks,
    load_benchmark_history,
    run_full_benchmark_suite,
)
from androfus.ui.widgets import ConsoleProgressBox  # noqa: E402


class BenchmarkView(Gtk.ScrolledWindow):
    """Pruebas de rendimiento tipo CrystalDiskMark/KDiskMark con gráfico Cairo e historial."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._mount: str | None = None
        self._last: FullBenchmarkResult | None = None

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title="Suite de Benchmarks (Seq, 4K Aleatorio, IOPS, Latencia y Sostenida)")
        self.dir_row = Adw.ActionRow(title="USB montado / carpeta objetivo", subtitle="Ninguna seleccionada")
        pick_btn = Gtk.Button(label="Elegir carpeta…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick)
        self.dir_row.add_suffix(pick_btn)
        grp.add(self.dir_row)

        self.lbl_row = Adw.EntryRow(title="Etiqueta del dispositivo para historial")
        self.lbl_row.set_text("USB 3.2 Flash")
        grp.add(self.lbl_row)

        self.size_row = Adw.ComboRow(title="Tamaño de prueba", model=Gtk.StringList.new(["16 MiB", "32 MiB", "64 MiB", "128 MiB"]))
        self.size_row.set_selected(1)
        grp.add(self.size_row)

        act = Adw.ActionRow(title="Ejecutar y comparar")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        b_run = Gtk.Button(label="Iniciar Benchmark Completo")
        b_run.add_css_class("suggested-action")
        b_run.connect("clicked", self._on_run)
        b_hist = Gtk.Button(label="Historial / Comparar")
        b_hist.connect("clicked", self._on_history_compare)
        box.append(b_run)
        box.append(b_hist)
        act.add_suffix(box)
        grp.add(act)
        root.append(grp)

        # Cairo Chart Card
        chart_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        chart_card.add_css_class("androfus-card")
        chart_lbl = Gtk.Label(label="Gráfico de rendimiento y curva sostenida", xalign=0.0)
        chart_lbl.add_css_class("heading")
        chart_card.append(chart_lbl)
        self.chart = Gtk.DrawingArea(content_height=180)
        self.chart.set_draw_func(self._draw_chart)
        chart_card.append(self.chart)
        root.append(chart_card)

        self.console = ConsoleProgressBox(title="Resultados e historial de benchmarks")
        root.append(self.console)

    def _on_pick(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Elegir punto de montaje para benchmark")
        dlg.select_folder(self._get_window(), None, self._finish_pick)

    def _finish_pick(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._mount = gf.get_path()
            self.dir_row.set_subtitle(self._mount)

    def _draw_chart(self, _area: Gtk.DrawingArea, cr, width: int, height: int) -> None:
        if width < 20 or height < 20:
            return
        cr.set_source_rgb(0.08, 0.09, 0.12)
        cr.rectangle(0, 0, width, height)
        cr.fill()

        if self._last is None:
            cr.set_source_rgb(0.55, 0.60, 0.65)
            cr.move_to(16, height / 2)
            cr.show_text("Ejecuta un benchmark para visualizar las barras Seq/4K y la curva sostenida.")
            return

        # Left half: 4 horizontal bars (Seq Read, Seq Write, 4K Read, 4K Write)
        half_w = max(120, width // 2)
        bars = [
            ("Seq Read", self._last.seq_read_mb_s, (0.12, 0.62, 0.42)),
            ("Seq Write", self._last.seq_write_mb_s, (0.20, 0.52, 0.78)),
            ("4K Read", self._last.rnd4k_read_mb_s, (0.45, 0.45, 0.80)),
            ("4K Write", self._last.rnd4k_write_mb_s, (0.78, 0.54, 0.18)),
        ]
        max_val = max([v for _, v, _ in bars] + [1.0])
        bar_area_w = max(40.0, half_w - 135.0)
        for idx, (lbl, val, col) in enumerate(bars):
            y = 18 + idx * 36
            cr.set_source_rgb(0.85, 0.88, 0.92)
            cr.move_to(12, y + 14)
            cr.show_text(lbl)
            cr.set_source_rgb(0.16, 0.19, 0.24)
            cr.rectangle(90, y, bar_area_w, 20)
            cr.fill()
            fill_w = max(3.0, (val / max_val) * bar_area_w)
            cr.set_source_rgb(*col)
            cr.rectangle(90, y, fill_w, 20)
            cr.fill()
            cr.set_source_rgb(0.95, 0.97, 0.99)
            cr.move_to(96 + bar_area_w, y + 14)
            cr.show_text(f"{val:.1f}")

        # Right half: sustained speed polyline curve
        samples = self._last.sustained_samples
        if len(samples) >= 2:
            rx0 = half_w + 16
            rw = max(40.0, width - rx0 - 16)
            rh = max(40.0, height - 42)
            cr.set_source_rgb(0.70, 0.74, 0.78)
            cr.move_to(rx0, 18)
            cr.show_text("Curva sostenida (MiB/s)")
            s_max = max(samples) or 1.0
            cr.set_source_rgb(0.18, 0.66, 0.47)
            cr.set_line_width(2.0)
            for i, s in enumerate(samples):
                px = rx0 + (i / (len(samples) - 1)) * rw
                py = 28 + rh - ((s / s_max) * (rh - 12))
                if i == 0:
                    cr.move_to(px, py)
                else:
                    cr.line_to(px, py)
            cr.stroke()

    def _on_run(self, *_args) -> None:
        if not self._mount:
            self.console.append_line("[AVISO] Selecciona primero una carpeta montada.")
            return
        mb = [16, 32, 64, 128][self.size_row.get_selected()]
        lbl = self.lbl_row.get_text().strip() or "USB Drive"
        target = self._mount
        self.console.clear()

        def _worker() -> None:
            res = run_full_benchmark_suite(target, size_mb=mb, label=lbl, progress_cb=self.console.set_progress)
            self._last = res
            self.console.append_line(
                f"Seq Read: {res.seq_read_mb_s} MiB/s | Seq Write: {res.seq_write_mb_s} MiB/s\n"
                f"4K Read: {res.rnd4k_read_mb_s} MiB/s ({res.rnd4k_read_iops} IOPS) | "
                f"4K Write: {res.rnd4k_write_mb_s} MiB/s ({res.rnd4k_write_iops} IOPS)\n"
                f"Latencia Avg: {res.avg_latency_ms} ms | P95: {res.p95_latency_ms} ms"
            )
            GLib.idle_add(self.chart.queue_draw)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_history_compare(self, *_args) -> None:
        hist = load_benchmark_history()
        self.console.clear()
        if not hist:
            self.console.append_line("Sin benchmarks guardados aún.")
            return
        for idx, rec in enumerate(hist[:10], start=1):
            self.console.append_line(
                f"[{idx}] {rec.get('timestamp')} — {rec.get('label')}: Seq R={rec.get('seq_read_mb_s')} / W={rec.get('seq_write_mb_s')} MiB/s | 4K R={rec.get('rnd4k_read_iops')} IOPS"
            )
        if len(hist) >= 2:
            self.console.append_line("\n" + compare_benchmarks(hist[0], hist[1]))
