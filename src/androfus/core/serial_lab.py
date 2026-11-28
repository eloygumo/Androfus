"""Serial UART device discovery and async session with pyserial / POSIX termios fallback."""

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
    hwid: str = ""

    @property
    def display_name(self) -> str:
        return f"{self.device} — {self.description}" if self.description else self.device


def list_serial_ports() -> list[SerialPortInfo]:
    """List available USB/ACM/TTY serial ports."""
    if HAS_PYSERIAL and list_ports is not None:
        ports = [
            SerialPortInfo(
                device=p.device,
                description=p.description or "Puerto Serial",
                hwid=p.hwid or "",
            )
            for p in sorted(list_ports.comports(), key=lambda x: x.device)
        ]
        return ports

    candidates: list[str] = []
    for pattern in ("/dev/ttyUSB*", "/dev/ttyACM*", "/dev/ttyAMA*"):
        candidates.extend(sorted(glob.glob(pattern)))
    return [SerialPortInfo(device=dev, description="Dispositivo USB Serial (POSIX)") for dev in candidates]


class SerialSession:
    """Thread-safe serial console session using pyserial or raw POSIX termios."""

    def __init__(
        self,
        device: str,
        baudrate: int = 115200,
        on_data: Callable[[bytes], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.device = device
        self.baudrate = baudrate
        self.on_data = on_data
        self.on_error = on_error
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
            self._ser = serial.Serial(self.device, self.baudrate, timeout=0.1)
        else:
            fd = os.open(self.device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            attrs = termios.tcgetattr(fd)
            baud_const = TERMIOS_BAUD_MAP.get(self.baudrate, termios.B115200)
            attrs[0] = 0  # iflag
            attrs[1] = 0  # oflag
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
            attrs[3] = 0  # lflag (raw)
            attrs[4] = baud_const
            attrs[5] = baud_const
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            self._fd = fd

        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def _reader_loop(self) -> None:
        try:
            while not self._stop.is_set():
                if self._ser is not None:
                    data = self._ser.read(1024)
                    if data and self.on_data:
                        self.on_data(data)
                elif self._fd is not None:
                    ready, _, _ = select.select([self._fd], [], [], 0.1)
                    if ready:
                        data = os.read(self._fd, 1024)
                        if data and self.on_data:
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
