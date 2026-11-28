"""Serial UART discovery (CH340, CP210x, FTDI, PL2303), framing config & session log export."""

from __future__ import annotations

import glob
import os
import select
import termios
import threading
from dataclasses import dataclass
from typing import Callable

try:
    import serial  # type: ignore[import-untyped]
    from serial.tools import list_ports  # type: ignore[import-untyped]
    HAS_PYSERIAL = True
except ImportError:
    serial = None
    list_ports = None
    HAS_PYSERIAL = False

BAUD_RATES = (9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600)
BYTESIZES = (8, 7, 6, 5)
PARITIES = ("N", "E", "O")
STOPBITS = (1, 2)

KNOWN_SERIAL_CHIPS = {
    "1a86:7523": "WCH CH340",
    "1a86:5523": "WCH CH341",
    "10c4:ea60": "Silicon Labs CP210x",
    "10c4:ea70": "Silicon Labs CP2105 Dual",
    "0403:6001": "FTDI FT232R",
    "0403:6010": "FTDI FT2232",
    "0403:6014": "FTDI FT232H",
    "067b:2303": "Prolific PL2303",
    "067b:23a3": "Prolific PL2303GC",
}

TERMIOS_BAUD_MAP = {
    9600: termios.B9600,
    19200: termios.B19200,
    38400: termios.B38400,
    57600: termios.B57600,
    115200: termios.B115200,
    230400: termios.B230400,
}


@dataclass(frozen=True)
class SerialPortInfo:
    device: str
    description: str
    chipset: str = "Generic UART"
    hwid: str = ""

    @property
    def display_name(self) -> str:
        return f"{self.device} — {self.chipset} ({self.description})"


def detect_chipset_from_hwid(hwid: str, description: str = "") -> str:
    low = hwid.lower()
    for vid_pid, name in KNOWN_SERIAL_CHIPS.items():
        vid, pid = vid_pid.split(":")
        if f"vid:pid={vid}:{pid}" in low or f"{vid}:{pid}" in low:
            return name
    desc_low = description.lower()
    for hint, name in [("ch340", "WCH CH340"), ("cp210", "Silicon Labs CP210x"), ("ftdi", "FTDI"), ("pl2303", "Prolific PL2303")]:
        if hint in desc_low:
            return name
    return "USB Serial UART"


def list_serial_ports() -> list[SerialPortInfo]:
    """List available USB/ACM/TTY serial ports with chipset identification."""
    if HAS_PYSERIAL and list_ports is not None:
        ports: list[SerialPortInfo] = []
        for p in sorted(list_ports.comports(), key=lambda x: x.device):
            hwid = p.hwid or ""
            desc = p.description or "Puerto Serial"
            ports.append(
                SerialPortInfo(
                    device=p.device,
                    description=desc,
                    chipset=detect_chipset_from_hwid(hwid, desc),
                    hwid=hwid,
                )
            )
        return ports

    candidates: list[str] = []
    for pattern in ("/dev/ttyUSB*", "/dev/ttyACM*", "/dev/ttyAMA*"):
        candidates.extend(sorted(glob.glob(pattern)))
    return [SerialPortInfo(device=dev, description="POSIX TTY", chipset="USB Serial UART") for dev in candidates]


class SerialSession:
    """Thread-safe serial console supporting baud, bytesize, parity, stopbits & session logging."""

    def __init__(
        self,
        device: str,
        baudrate: int = 115200,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: int = 1,
        on_data: Callable[[bytes], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.device = device
        self.baudrate = baudrate
        self.bytesize = bytesize
        self.parity = parity.upper()
        self.stopbits = stopbits
        self.on_data = on_data
        self.on_error = on_error
        self.session_log: list[str] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ser = None
        self._fd: int | None = None

    @property
    def is_open(self) -> bool:
        return (self._ser is not None and getattr(self._ser, "is_open", False)) or self._fd is not None

    def open(self) -> None:
        self._stop.clear()
        if HAS_PYSERIAL and serial is not None:
            self._ser = serial.Serial(
                self.device,
                baudrate=self.baudrate,
                bytesize=self.bytesize,
                parity=self.parity,
                stopbits=self.stopbits,
                timeout=0.1,
            )
        else:
            fd = os.open(self.device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            attrs = termios.tcgetattr(fd)
            baud_const = TERMIOS_BAUD_MAP.get(self.baudrate, termios.B115200)
            csize = {5: termios.CS5, 6: termios.CS6, 7: termios.CS7, 8: termios.CS8}.get(self.bytesize, termios.CS8)
            cflag = csize | termios.CREAD | termios.CLOCAL
            if self.stopbits == 2:
                cflag |= termios.CSTOPB
            if self.parity == "E":
                cflag |= termios.PARENB
            elif self.parity == "O":
                cflag |= termios.PARENB | termios.PARODD
            attrs[0] = 0
            attrs[1] = 0
            attrs[2] = cflag
            attrs[3] = 0
            attrs[4] = baud_const
            attrs[5] = baud_const
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            self._fd = fd

        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def _reader_loop(self) -> None:
        try:
            while not self._stop.is_set():
                data = b""
                if self._ser is not None:
                    data = self._ser.read(1024)
                elif self._fd is not None:
                    ready, _, _ = select.select([self._fd], [], [], 0.1)
                    if ready:
                        data = os.read(self._fd, 1024)
                if data:
                    self.session_log.append(data.decode("utf-8", errors="replace"))
                    if self.on_data:
                        self.on_data(data)
        except OSError as exc:
            if not self._stop.is_set() and self.on_error:
                self.on_error(str(exc))

    def write(self, payload: bytes) -> None:
        if self._ser is not None:
            self._ser.write(payload)
            self._ser.flush()
        elif self._fd is not None:
            os.write(self._fd, payload)
        else:
            raise RuntimeError("La sesión serial no está abierta.")
        self.session_log.append(f"> {payload.decode('utf-8', errors='replace')}")

    def export_session_log(self, out_path: str) -> str:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write("".join(self.session_log))
        return out_path

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
            self._thread = None
        if self._ser is not None:
            try:
                self._ser.close()
            finally:
                self._ser = None
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None
