"""Full-screen `cfdisk`-style sober workstation terminal UI (curses) for all 15 USB modules."""

from __future__ import annotations

import curses
import io
import re
import sys
import textwrap
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from typing import Any

from androfus import HOMEPAGE, __version__
from androfus.cli_ui import USB_LOGO_LINES, _TerminalMenu
from androfus.core.config import get_app_name
from androfus.core.disks import list_usb_disks
from androfus.core.kernel_lab import list_usb_descriptors
from androfus.core.serial_lab import list_serial_ports

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    """Remove ANSI CSI color escape sequences for clean curses rendering."""
    return ANSI_RE.sub("", text)


@dataclass(frozen=True)
class TuiTool:
    category_id: str
    tool_key: str
    title: str
    description: str
    inline: bool = False


@dataclass(frozen=True)
class TuiCategory:
    id: str
    key: str
    title: str
    tools: tuple[TuiTool, ...]


TUI_CATEGORIES: tuple[TuiCategory, ...] = (
    TuiCategory(
        id="boot",
        key="1",
        title="Grabación & MultiBoot",
        tools=(
            TuiTool("boot", "1", "Grabador ISO/IMG/RAW + Multi-USB", "ISO/IMG/RAW con descompresión (.gz/.xz/.zst/.zip), multi-USB, verificación y persistencia.", False),
            TuiTool("boot", "2", "Instalador Windows 10/11 USB", "Esquema GPT/MBR, Split WIM (>4 GiB) automático y bypass TPM/RAM/SecureBoot Win11.", False),
            TuiTool("boot", "3", "MultiBoot (GRUB2 & Ventoy)", "Importar/borrar ISOs, categorías, actualizar gestor, validar imagen y persistencia por distro.", False),
            TuiTool("boot", "4", "Descargador Oficial Linux", "Descarga ISOs oficiales: Debian, Ubuntu, Mint, Fedora, Arch, Kali, Tails, Clonezilla.", False),
            TuiTool("boot", "5", "Inspector de Imagen ISO/IMG", "Detecta familia SO, soporte UEFI/BIOS/Secure Boot, WIM >4 GiB y modo recomendado.", False),
        ),
    ),
    TuiCategory(
        id="disks",
        key="2",
        title="Particiones & Formateo",
        tools=(
            TuiTool("disks", "1", "Listar unidades USB seguras", "Lista únicamente USB/MMC extraíbles ocultando los discos internos con el SO.", True),
            TuiTool("disks", "2", "Formateador USB (12 FS)", "FAT16, FAT32, exFAT, NTFS, EXT2/3/4, Btrfs, XFS, F2FS, UDF, Swap, clúster y wipe.", False),
            TuiTool("disks", "3", "Borrado Seguro (Wipe / TRIM)", "Ceros, aleatorio CSPRNG, DoD 3-pasadas, TRIM hardware y triturador de espacio libre.", False),
            TuiTool("disks", "4", "Gestor de Particiones", "Estilo GParted: mapa, tablas GPT/MBR, crear, redimensionar, etiqueta, UUID y flags.", False),
            TuiTool("disks", "5", "Convertir GPT/MBR & Copiar", "Conversión segura entre GPT/MBR cuando es viable y copia bloque a bloque de particiones.", False),
        ),
    ),
    TuiCategory(
        id="diag",
        key="3",
        title="Diagnóstico & Clonado",
        tools=(
            TuiTool("diag", "1", "Diagnóstico SMART y E/S", "Lectura SMART, temperatura, errores de entrada/salida, estabilidad y autodiagnóstico.", False),
            TuiTool("diag", "2", "Bad-Sectors & USB Falso", "Escaneo de bloques defectuosos no destructivo y detección de capacidad falsificada.", False),
            TuiTool("diag", "3", "Benchmarks (estilo KDiskMark)", "Lectura/escritura secuencial, 4K IOPS, latencia, historial y comparación de USBs.", False),
            TuiTool("diag", "4", "Clonado, Rescate .map & Rsync", "USB a USB, imagen 1:1, clonado reanudable con errores de lectura y copia incremental.", False),
            TuiTool("diag", "5", "Backup / Restaurar Tablas", "Respalda y restaura tablas de particiones GPT/MBR con sfdisk.", False),
            TuiTool("diag", "6", "Recuperación y Reparación", "Carving por firmas, particiones perdidas, reparar FS/GPT/MBR e informe de rescate.", False),
        ),
    ),
    TuiCategory(
        id="security",
        key="4",
        title="Inspector, Vault & Seguridad",
        tools=(
            TuiTool("security", "1", "Inspector & Árbol USB", "VID:PID, fabricante, serie, versión USB, Mbps, bMaxPower, driver y árbol de hubs.", True),
            TuiTool("security", "2", "Monitor Kernel & Tráfico R/W", "Eventos de conexión/desconexión del kernel (dmesg) y rendimiento instantáneo R/W.", True),
            TuiTool("security", "3", "AndroVault Ultra (.avlt)", "Cifrado exclusivo de Androfus (Scrypt+PBKDF2+ChaCha20+AES-GCM) ilegible en Win/Android.", False),
            TuiTool("security", "4", "Volúmenes Cifrados LUKS2", "Formatear, abrir y cerrar particiones USB cifradas con LUKS2 Argon2id.", False),
            TuiTool("security", "5", "Política, USBGuard, ClamAV, GPG", "Lista autorizados/bloqueados, USBGuard, análisis ClamAV y verificación GPG.", False),
            TuiTool("security", "6", "Vacuna, BadUSB, RO & Wi-Fi", "Vacuna Autorun.inf, heurística malware, guardia BadUSB HID, montaje RO y HTTP LAN.", False),
        ),
    ),
    TuiCategory(
        id="storage",
        key="5",
        title="Almacenamiento Avanzado",
        tools=(
            TuiTool("storage", "1", "Visor Hex LBA & Comparador", "Inspector hexadecimal de sectores LBA/metadatos y comparador binario de imágenes.", False),
            TuiTool("storage", "2", "Hashes MD5 / SHA-256 / SHA-512", "Generador y verificador criptográfico de integridad para archivos e imágenes.", False),
            TuiTool("storage", "3", "Compresor / Recortador Imagen", "Comprimir .img/.iso en zstd, xz o gzip y recortar ceros finales (trim).", False),
            TuiTool("storage", "4", "Analizador & Duplicados SHA256", "Desglose por categorías, carpetas mayores y detección exacta de duplicados.", False),
            TuiTool("storage", "5", "Basura USB & Renombrado Lotes", "Limpiar .DS_Store/Thumbs.db/$RECYCLE.BIN y renombrar lotes de forma segura.", False),
        ),
    ),
    TuiCategory(
        id="devmgmt",
        key="6",
        title="UART, DevTools & Gestión",
        tools=(
            TuiTool("devmgmt", "1", "Puertos Serie UART USB", "Detecta adaptadores CH340, CP210x, FTDI y PL2303 conectados al sistema.", True),
            TuiTool("devmgmt", "2", "ADB, Fastboot, APK, MTP & udev", "Gestiona dispositivos autorizados, extrae APKs, lista MTP y genera reglas udev.", False),
            TuiTool("devmgmt", "3", "Exportar Informe Completo", "Informe en un clic de sistema, USB, política y Self-Test en PDF, JSON, CSV o TXT.", False),
            TuiTool("devmgmt", "4", "System Self-Test & Auditoría", "Comprueba dependencias USB/parted/wimtools/smartctl/cryptsetup/adb.", True),
            TuiTool("devmgmt", "5", "Ejecutor de Scripts Bash", "Presets seguros de mantenimiento o comandos bash como usuario normal.", False),
            TuiTool("devmgmt", "6", "Cambiar Nombre de la App", "Personaliza el título/marca mostrado en la interfaz gráfica, TUI e informes.", False),
        ),
    ),
)


@dataclass
class TuiState:
    focus: str = "tools"  # "categories" | "tools" | "output"
    cat_idx: int = 0
    tool_idx: int = 0
    tool_scroll: int = 0
    output_scroll: int = 0
    usb_count: int = 0
    bus_usb_count: int = 0
    uart_count: int = 0
    output_title: str = "WORKSPACE OUTPUT"
    output_lines: list[str] = field(
        default_factory=lambda: [
            f"Welcome to {get_app_name()} — USB Engineering Suite!",
            "Navigate categories (1-6 or ↑/↓), press Tab/←/→ to switch panes, and Enter to execute.",
            "",
            "• 15 USB Engineering Modules: Multi-USB Flash, MultiBoot (GRUB2/Ventoy), GParted-style Partitioner,",
            "  12-FS Format, SMART, KDiskMark Benchmarks, Cloning, Recovery, AndroVault Ultra, LUKS2, UART & Reports.",
            "• Customize suite name anytime in Category 6 -> Cambiar Nombre de la App, or --set-name.",
            f"• GitHub: {HOMEPAGE}",
        ]
    )
    status_msg: str = "Ready — Protected by Polkit (pkexec)."
    show_help_overlay: bool = False
    should_exit: bool = False
    launch_gui: bool = False

    @property
    def active_category(self) -> TuiCategory:
        return TUI_CATEGORIES[self.cat_idx]

    @property
    def active_tool(self) -> TuiTool:
        tools = self.active_category.tools
        idx = max(0, min(self.tool_idx, len(tools) - 1))
        return tools[idx]


def refresh_hardware_counts(state: TuiState) -> None:
    """Safely refresh live removable USB, sysfs bus, and serial UART counts."""
    try:
        state.usb_count = len(list_usb_disks())
    except Exception:  # noqa: BLE001
        state.usb_count = 0
    try:
        state.bus_usb_count = len(list_usb_descriptors())
    except Exception:  # noqa: BLE001
        state.bus_usb_count = 0
    try:
        state.uart_count = len(list_serial_ports())
    except Exception:  # noqa: BLE001
        state.uart_count = 0


def run_inline_tool(state: TuiState, tool: TuiTool) -> None:
    """Execute an instant/non-interactive tool and capture clean text into `state.output_lines`."""
    buf = io.StringIO()
    err_buf = io.StringIO()
    menu = _TerminalMenu(input_fn=lambda _p: "", output=buf)
    try:
        with redirect_stdout(buf), redirect_stderr(err_buf):
            menu.run_tool(tool.category_id, tool.tool_key)
    except Exception as exc:  # noqa: BLE001
        buf.write(f"\n[ERROR] {exc}\n")

    combined = strip_ansi(buf.getvalue())
    err_txt = strip_ansi(err_buf.getvalue()).strip()
    if err_txt:
        combined = f"{combined.rstrip()}\n[STDERR]\n{err_txt}" if combined.strip() else err_txt

    lines = [ln.rstrip() for ln in combined.splitlines()]
    state.output_title = f"OUTPUT — {tool.title}"
    state.output_lines = lines or ["(sin salida)"]
    state.output_scroll = 0
    state.status_msg = f"Completed: {tool.title} ({len(state.output_lines)} lines)"


def _safe_addstr(win: Any, y: int, x: int, text: str, attr: int = 0) -> None:
    """Bounds-checked curses addstr that never fails on resize or bottom-right cell."""
    if not text:
        return
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x < 0 or x >= w:
        return
    max_len = (w - x - 1) if y == h - 1 else (w - x)
    if max_len <= 0:
        return
    try:
        win.addstr(y, x, text[:max_len], attr)
    except curses.error:
        pass


def _draw_box(
    win: Any,
    y: int,
    x: int,
    h: int,
    w: int,
    title: str,
    border_attr: int,
    title_attr: int,
) -> None:
    if h < 3 or w < 6:
        return
    inner_w = w - 2
    _safe_addstr(win, y, x, "┌" + ("─" * inner_w) + "┐", border_attr)
    if title:
        label = f" {title[:max(0, inner_w - 2)]} "
        _safe_addstr(win, y, x + 2, label, title_attr)
    for row in range(y + 1, y + h - 1):
        _safe_addstr(win, row, x, "│", border_attr)
        _safe_addstr(win, row, x + w - 1, "│", border_attr)
    _safe_addstr(win, y + h - 1, x, "└" + ("─" * inner_w) + "┘", border_attr)


def _init_colors() -> dict[str, int]:
    """Sober cfdisk-style color pairs: neutral slate/white framing + restrained emerald accent."""
    attrs = {
        "accent": curses.A_BOLD,
        "border": curses.A_DIM,
        "border_focus": curses.A_BOLD,
        "highlight": curses.A_REVERSE | curses.A_BOLD,
        "bar": curses.A_REVERSE | curses.A_BOLD,
        "text": curses.A_NORMAL,
        "dim": curses.A_DIM,
        "muted_badge": curses.A_BOLD,
        "warn": curses.A_BOLD,
        "green": curses.A_BOLD,
    }
    try:
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_GREEN, -1)       # Restrained emerald accent (logo/headings)
            curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_WHITE)  # Clean cfdisk top/bottom bars
            curses.init_pair(3, curses.COLOR_WHITE, -1)       # Primary neutral text & frames
            curses.init_pair(4, curses.COLOR_BLACK, curses.COLOR_GREEN)  # Focused row highlight
            curses.init_pair(5, curses.COLOR_YELLOW, -1)      # Interactive hint
            attrs = {
                "accent": curses.color_pair(1) | curses.A_BOLD,
                "green": curses.color_pair(1) | curses.A_BOLD,
                "border": curses.color_pair(3) | curses.A_DIM,
                "border_focus": curses.color_pair(3) | curses.A_BOLD,
                "highlight": curses.color_pair(4) | curses.A_BOLD,
                "bar": curses.color_pair(2),
                "text": curses.color_pair(3),
                "dim": curses.color_pair(3) | curses.A_DIM,
                "muted_badge": curses.color_pair(3) | curses.A_BOLD,
                "warn": curses.color_pair(5),
            }
    except curses.error:
        pass
    return attrs


def _ensure_tool_scroll(state: TuiState, visible_rows: int) -> None:
    if visible_rows <= 0:
        state.tool_scroll = 0
        return
    if state.tool_idx < state.tool_scroll:
        state.tool_scroll = state.tool_idx
    elif state.tool_idx >= state.tool_scroll + visible_rows:
        state.tool_scroll = state.tool_idx - visible_rows + 1


def _render_help_overlay(win: Any, h: int, w: int, attrs: dict[str, int]) -> None:
    box_w = min(w - 4, 68)
    box_h = min(h - 4, 17)
    if box_w < 30 or box_h < 10:
        return
    oy = (h - box_h) // 2
    ox = (w - box_w) // 2
    for row in range(oy, oy + box_h):
        _safe_addstr(win, row, ox, " " * box_w, attrs["text"])
    _draw_box(win, oy, ox, box_h, box_w, f"{get_app_name().upper()} — SHORTCUTS", attrs["border_focus"], attrs["accent"])
    help_lines = [
        "↑ / ↓  (or k / j)  : Move selection in active pane / scroll output",
        "Tab / ← / →        : Switch focus (Categories -> Tools -> Output)",
        "1 - 6              : Jump directly to category 1..6",
        "Enter              : Open category / Run selected tool",
        "PgUp / PgDn        : Scroll live output pane anytime",
        "r                  : Refresh USB & UART hardware counters",
        "g                  : Switch to GTK4 / Libadwaita Desktop GUI",
        "h  (or ?)          : Toggle this help overlay",
        "q  (or Esc)        : Quit Androfus TUI",
        "",
        "CLI flags: androfus help | --list-usb | --report out.pdf | --set-name NAME",
        "Press any key to close this help window...",
    ]
    for i, line in enumerate(help_lines[: box_h - 3]):
        _safe_addstr(win, oy + 2 + i, ox + 2, line[: box_w - 4], attrs["text"] if i < 9 else attrs["accent"])


def render_tui(win: Any, state: TuiState, attrs: dict[str, int]) -> None:
    """Render the full-screen cfdisk-style sober Graphite & Emerald TUI."""
    win.erase()
    h, w = win.getmaxyx()

    if h < 16 or w < 56:
        msg = "Terminal too small (need >= 56x16). Resize or press 'q' to quit."
        _safe_addstr(win, max(0, h // 2), max(0, (w - len(msg)) // 2), msg, attrs["warn"])
        win.refresh()
        return

    app_title = get_app_name().upper()
    left_hdr = f" {app_title} v{__version__}  —  USB Engineering Suite"
    right_hdr = f"[USBs: {state.usb_count}]  [Bus: {state.bus_usb_count}]  [UART: {state.uart_count}] "
    gap = max(1, w - len(left_hdr) - len(right_hdr))
    top_bar = (left_hdr + (" " * gap) + right_hdr)[:w]
    _safe_addstr(win, 0, 0, top_bar.ljust(w), attrs["bar"])

    body_y = 1
    body_h = h - 2
    left_w = max(30, min(42, w * 36 // 100))
    right_x = left_w
    right_w = w - left_w

    cat_h = min(9, max(8, body_h // 3))
    cat_title = "CATEGORIES [1-6]" + (" *" if state.focus == "categories" else "")
    _draw_box(
        win,
        body_y,
        0,
        cat_h,
        left_w,
        cat_title,
        attrs["border_focus"] if state.focus == "categories" else attrs["border"],
        attrs["accent"] if state.focus == "categories" else attrs["muted_badge"],
    )
    for idx, cat in enumerate(TUI_CATEGORIES):
        if idx >= cat_h - 2:
            break
        is_sel = idx == state.cat_idx
        marker = "▸" if is_sel else " "
        cnt = f"({len(cat.tools)})"
        inner_w = left_w - 2
        left_txt = f"{marker} {cat.key}. {cat.title}"
        pad = max(1, inner_w - len(left_txt) - len(cnt) - 1)
        row_str = f"{left_txt}{' ' * pad}{cnt} "[:inner_w].ljust(inner_w)
        if is_sel and state.focus == "categories":
            attr = attrs["highlight"]
        elif is_sel:
            attr = attrs["accent"]
        else:
            attr = attrs["text"]
        _safe_addstr(win, body_y + 1 + idx, 1, row_str, attr)

    tools_y = body_y + cat_h
    tools_h = body_h - cat_h
    tools_title = f"{state.active_category.title.upper()}" + (" *" if state.focus == "tools" else "")
    _draw_box(
        win,
        tools_y,
        0,
        tools_h,
        left_w,
        tools_title,
        attrs["border_focus"] if state.focus == "tools" else attrs["border"],
        attrs["accent"] if state.focus == "tools" else attrs["muted_badge"],
    )
    tools = state.active_category.tools
    tool_rows = max(1, tools_h - 2)
    _ensure_tool_scroll(state, tool_rows)
    inner_w = left_w - 2
    for row_offset in range(tool_rows):
        t_idx = state.tool_scroll + row_offset
        if t_idx >= len(tools):
            break
        tool = tools[t_idx]
        is_sel = t_idx == state.tool_idx
        marker = "▸" if is_sel else " "
        badge = "•" if tool.inline else "›"
        txt = f"{marker} {badge} {tool.title}"[:inner_w].ljust(inner_w)
        if is_sel and state.focus == "tools":
            attr = attrs["highlight"]
        elif is_sel:
            attr = attrs["accent"]
        else:
            attr = attrs["text"]
        _safe_addstr(win, tools_y + 1 + row_offset, 1, txt, attr)

    ws_title = f"{state.active_category.title.upper()} — WORKSPACE" + (" *" if state.focus == "output" else "")
    _draw_box(
        win,
        body_y,
        right_x,
        body_h,
        right_w,
        ws_title,
        attrs["border_focus"] if state.focus == "output" else attrs["border"],
        attrs["accent"] if state.focus == "output" else attrs["muted_badge"],
    )
    r_inner = right_w - 2
    tool = state.active_tool
    show_logo = right_w >= 56 and h >= 24

    if show_logo:
        detail_h = 12
        logo_w = len(USB_LOGO_LINES[0])
        desc_x = right_x + 2 + logo_w + 3
        desc_w = max(12, right_x + right_w - 2 - desc_x)
        for i, l_line in enumerate(USB_LOGO_LINES):
            _safe_addstr(win, body_y + 1 + i, right_x + 2, l_line, attrs["green"])

        _safe_addstr(win, body_y + 1, desc_x, tool.title[:desc_w], attrs["accent"])
        mode_txt = "[Instant Output — runs inline]" if tool.inline else "[Interactive / Polkit — press Enter]"
        mode_attr = attrs["dim"] if tool.inline else attrs["warn"]
        _safe_addstr(win, body_y + 2, desc_x, mode_txt[:desc_w], mode_attr)

        wrapped = textwrap.wrap(tool.description, width=desc_w) or [""]
        for wi, wline in enumerate(wrapped[:4]):
            _safe_addstr(win, body_y + 4 + wi, desc_x, wline, attrs["text"])

        _safe_addstr(win, body_y + 9, desc_x, f"Status: {state.status_msg}"[:desc_w], attrs["dim"])
        _safe_addstr(win, body_y + 11, desc_x, "Polkit Guard: OS & internal NVMe/SATA blocked."[:desc_w], attrs["dim"])
    else:
        detail_h = 5
        _safe_addstr(win, body_y + 1, right_x + 2, tool.title[: r_inner - 2], attrs["accent"])
        mode_txt = "[Instant]" if tool.inline else "[Interactive/Polkit]"
        _safe_addstr(win, body_y + 2, right_x + 2, mode_txt[: r_inner - 2], attrs["dim"])
        wrapped = textwrap.wrap(tool.description, width=max(10, r_inner - 2)) or [""]
        for wi, wline in enumerate(wrapped[:2]):
            _safe_addstr(win, body_y + 3 + wi, right_x + 2, wline, attrs["text"])

    div_y = body_y + 1 + detail_h
    if div_y < body_y + body_h - 3:
        _safe_addstr(win, div_y, right_x, "├" + ("─" * r_inner) + "┤", attrs["border"])
        out_hdr = f" {state.output_title} "
        scroll_hint = "[PgUp/PgDn]"
        _safe_addstr(win, div_y, right_x + 2, out_hdr[: max(0, r_inner - 14)], attrs["muted_badge"])
        if r_inner > len(scroll_hint) + 4:
            _safe_addstr(win, div_y, right_x + right_w - len(scroll_hint) - 2, scroll_hint, attrs["dim"])

        out_y = div_y + 1
        out_rows = max(1, (body_y + body_h - 1) - out_y)
        wrap_w = max(12, r_inner - 2)
        wrapped_out: list[str] = []
        for raw_line in state.output_lines:
            if not raw_line:
                wrapped_out.append("")
            else:
                wrapped_out.extend(textwrap.wrap(raw_line, width=wrap_w, replace_whitespace=False) or [""])
        max_scroll = max(0, len(wrapped_out) - out_rows)
        state.output_scroll = max(0, min(state.output_scroll, max_scroll))
        for i in range(out_rows):
            line_idx = state.output_scroll + i
            if line_idx >= len(wrapped_out):
                break
            _safe_addstr(win, out_y + i, right_x + 2, wrapped_out[line_idx][:wrap_w], attrs["text"])

    cmd_full = " [↑/↓] Move  [Tab/←/→] Pane  [Enter] Run  [1-6] Cat  [PgUp/Dn] Scroll  [r] Ref  [h] Help  [g] GUI  [q] Quit "
    cmd_compact = " [↑/↓] Move  [Tab] Pane  [Enter] Run  [1-6] Cat  [h] Help  [g] GUI  [q] Quit "
    cmd_bar = cmd_full if w >= len(cmd_full) + 1 else cmd_compact
    _safe_addstr(win, h - 1, 0, cmd_bar[: max(0, w - 1)].ljust(max(0, w - 1)), attrs["bar"])

    if state.show_help_overlay:
        _render_help_overlay(win, h, w, attrs)

    win.refresh()


def handle_key(state: TuiState, ch: int) -> str | None:
    """Process one key press; return `'run_tool'` when Enter invokes a tool, else None."""
    if state.show_help_overlay:
        state.show_help_overlay = False
        return None

    if ch in (ord("q"), ord("Q"), 27):
        state.should_exit = True
        return None

    if ch in (ord("g"), ord("G")):
        state.launch_gui = True
        state.should_exit = True
        return None

    if ch in (ord("h"), ord("H"), ord("?")):
        state.show_help_overlay = True
        return None

    if ch in (ord("r"), ord("R")):
        refresh_hardware_counts(state)
        state.status_msg = f"Refreshed: {state.usb_count} USB(s), {state.uart_count} UART(s)."
        return None

    if ord("1") <= ch <= ord("6"):
        idx = ch - ord("1")
        if idx < len(TUI_CATEGORIES):
            state.cat_idx = idx
            state.tool_idx = 0
            state.tool_scroll = 0
            state.focus = "tools"
            state.status_msg = f"Category: {state.active_category.title}"
        return None

    panes = ("categories", "tools", "output")
    if ch == 9:
        state.focus = panes[(panes.index(state.focus) + 1) % len(panes)]
        return None
    if ch == curses.KEY_RIGHT:
        state.focus = panes[min(len(panes) - 1, panes.index(state.focus) + 1)]
        return None
    if ch == curses.KEY_LEFT:
        state.focus = panes[max(0, panes.index(state.focus) - 1)]
        return None

    if ch == curses.KEY_NPAGE:
        state.output_scroll = min(max(0, len(state.output_lines) - 1), state.output_scroll + 8)
        return None
    if ch == curses.KEY_PPAGE:
        state.output_scroll = max(0, state.output_scroll - 8)
        return None

    if ch in (curses.KEY_UP, ord("k"), ord("K")):
        if state.focus == "categories":
            if state.cat_idx > 0:
                state.cat_idx -= 1
                state.tool_idx = 0
                state.tool_scroll = 0
        elif state.focus == "tools":
            if state.tool_idx > 0:
                state.tool_idx -= 1
        else:
            state.output_scroll = max(0, state.output_scroll - 1)
        return None

    if ch in (curses.KEY_DOWN, ord("j"), ord("J")):
        if state.focus == "categories":
            if state.cat_idx < len(TUI_CATEGORIES) - 1:
                state.cat_idx += 1
                state.tool_idx = 0
                state.tool_scroll = 0
        elif state.focus == "tools":
            if state.tool_idx < len(state.active_category.tools) - 1:
                state.tool_idx += 1
        else:
            state.output_scroll = min(max(0, len(state.output_lines) - 1), state.output_scroll + 1)
        return None

    if ch in (10, 13, curses.KEY_ENTER):
        if state.focus == "categories":
            state.focus = "tools"
            return None
        if state.focus == "tools":
            return "run_tool"
    return None


def _run_external_tool_suspended(stdscr: Any, state: TuiState, tool: TuiTool) -> None:
    """Temporarily leave curses to run an interactive / Polkit tool, then return cleanly."""
    curses.endwin()
    print(f"\n\033[1;32m══ {get_app_name()} :: {tool.title} ══════════════════════════════\033[0m")
    print(f"\033[2;37m{tool.description}\033[0m\n")
    menu = _TerminalMenu(input_fn=input, output=sys.stdout)
    try:
        menu.run_tool(tool.category_id, tool.tool_key)
        state.status_msg = f"Finished: {tool.title}"
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        state.status_msg = f"Cancelled: {tool.title}"
    except Exception as exc:  # noqa: BLE001
        print(f"\n\033[1;31m[ERROR] {exc}\033[0m")
        state.status_msg = f"Error in {tool.title}: {exc}"

    try:
        input("\n\033[1;32mPress Enter to return to TUI...\033[0m")
    except (KeyboardInterrupt, EOFError):
        pass

    refresh_hardware_counts(state)
    stdscr.clear()
    stdscr.refresh()


def _curses_main(stdscr: Any) -> TuiState:
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    stdscr.keypad(True)
    attrs = _init_colors()
    state = TuiState()
    refresh_hardware_counts(state)

    while not state.should_exit:
        render_tui(stdscr, state, attrs)
        ch = stdscr.getch()
        if ch == curses.KEY_RESIZE:
            continue
        action = handle_key(state, ch)
        if action == "run_tool":
            tool = state.active_tool
            if tool.inline:
                run_inline_tool(state, tool)
            else:
                _run_external_tool_suspended(stdscr, state, tool)
    return state


def run_fullscreen_tui() -> int:
    """Launch the full-screen `cfdisk`-style sober workstation TUI."""
    state = curses.wrapper(_curses_main)
    if state.launch_gui:
        from androfus.ui.window import run_gui

        return run_gui(["androfus"])
    return 0
