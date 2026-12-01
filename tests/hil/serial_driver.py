"""Serial communication driver for RC2014 Hardware-in-the-Loop (HIL).

Provides unified serial connectivity over direct character devices
(e.g. /dev/ttyACM0, /dev/ttyACM1) and network endpoints (RFC 2217 / TCP socket).
Enforces mandatory RTR/CTS hardware flow control across all operations.
"""

import glob
import os
import re
import socket
import sys
import time
from typing import Optional

# Ensure virtual environment site-packages (pyserial, xmodem) are available
_cur_dir = os.path.dirname(os.path.abspath(__file__))
_repo_candidates = [
    os.path.abspath(os.path.join(_cur_dir, "..", "..")),
    "/home/ai_user/projects/experiment/src/screen_editor",
]
for _candidate in _repo_candidates:
    _venv_patterns = glob.glob(
        os.path.join(_candidate, ".venv", "lib", "python*", "site-packages")
    )
    for _vp in _venv_patterns:
        if os.path.isdir(_vp) and _vp not in sys.path:
            sys.path.insert(0, _vp)

try:
    import serial
    from serial import serial_for_url
except ImportError:
    serial = None
    serial_for_url = None


DEFAULT_PORT_A = "/dev/ttyACM0"
DEFAULT_PORT_B = "/dev/ttyACM1"
DEFAULT_BAUDRATE = 115200


class SerialDriver:
    """Manages serial transport with mandatory RTR/CTS flow control."""

    def __init__(
        self,
        endpoint: str = DEFAULT_PORT_A,
        baudrate: int = DEFAULT_BAUDRATE,
        timeout: float = 2.0,
        rtscts: bool = True,
    ) -> None:
        if not rtscts:
            raise ValueError("RTR/CTS hardware flow control is mandatory.")
        self.endpoint = endpoint
        self.baudrate = baudrate
        self.timeout = timeout
        self.rtscts = rtscts
        self._ser: Optional[serial.Serial] = None

    def open(self) -> None:
        """Opens serial endpoint with RTR/CTS hardware flow control."""
        if serial is None:
            raise RuntimeError("pyserial is not available in environment.")

        print(f"[*] [Serial] Connecting to {self.endpoint} "
              f"({self.baudrate} 8N1, RTR/CTS)...", flush=True)

        # Handle raw socket URLs (convert tcp:// to socket:// for pyserial)
        target = self.endpoint
        if target.startswith("tcp://"):
            target = "socket://" + target[6:]

        try:
            self._ser = serial_for_url(
                target,
                baudrate=self.baudrate,
                timeout=self.timeout,
                rtscts=True,
                xonxoff=False,
                do_not_open=True,
            )
            self._ser.open()
            sock = getattr(self._ser, "_socket", None)
            if sock is not None:
                try:
                    sock.setsockopt(
                        socket.IPPROTO_TCP, socket.TCP_NODELAY, 1
                    )
                except OSError:
                    pass
            self._ser.reset_input_buffer()
            self._ser.reset_output_buffer()
            print(f"[+] [Serial] Connected to {self.endpoint} successfully.",
                  flush=True)
        except Exception as exc:
            print(f"[-] [Serial] Connection failed for {self.endpoint}: {exc}",
                  flush=True)
            self._ser = None
            raise

    def close(self) -> None:
        """Closes serial connection."""
        if self._ser and self._ser.is_open:
            try:
                self._ser.close()
                print(f"[+] [Serial] Closed {self.endpoint}.", flush=True)
            except Exception as exc:
                print(f"[-] [Serial] Error closing {self.endpoint}: {exc}",
                      flush=True)
            finally:
                self._ser = None

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    @property
    def raw_serial(self) -> Optional[serial.Serial]:
        """Provides direct access to underlying pySerial instance."""
        return self._ser

    def write(self, data: bytes) -> int:
        """Writes binary data to serial endpoint."""
        if not self._ser:
            raise RuntimeError("Serial port not open.")
        return self._ser.write(data)

    def read(self, size: int = 1) -> bytes:
        """Reads up to size bytes from serial endpoint."""
        if not self._ser:
            raise RuntimeError("Serial port not open.")
        return self._ser.read(size)

    def read_all(self) -> bytes:
        """Reads all currently pending bytes in receive buffer."""
        if not self._ser:
            raise RuntimeError("Serial port not open.")
        waiting = getattr(self._ser, "in_waiting", 0)
        if waiting > 0:
            # Note: For socket:// endpoints, in_waiting returns 1 when select
            # indicates data is ready, not the actual byte count. We therefore
            # read up to 4096 bytes if in_waiting is non-zero.
            to_read = max(waiting, 4096)
            return self._ser.read(to_read)
        return b""

    def drain(self, duration: float = 0.5) -> bytes:
        """Reads and discards pending input for specified duration."""
        if not self._ser:
            return b""
        collected = bytearray()
        t_end = time.time() + duration
        while time.time() < t_end:
            chunk = self.read_all()
            if chunk:
                collected.extend(chunk)
            time.sleep(0.05)
        return bytes(collected)

    def reset_buffers(self) -> None:
        """Flushes input and output serial buffers."""
        if self._ser:
            self._ser.reset_input_buffer()
            self._ser.reset_output_buffer()

    def read_until(self, expected: bytes, timeout: float = 5.0) -> bytes:
        """Reads stream until expected byte sequence appears or timeout."""
        if not self._ser:
            raise RuntimeError("Serial port not open.")
        t0 = time.time()
        buf = bytearray()
        while time.time() - t0 < timeout:
            chunk = self.read_all()
            if chunk:
                buf.extend(chunk)
                if expected in buf:
                    return bytes(buf)
            time.sleep(0.02)
        return bytes(buf)

    def read_regex(self, pattern: re.Pattern, timeout: float = 5.0) -> bytes:
        """Reads stream until regex pattern matches or timeout occurs."""
        if not self._ser:
            raise RuntimeError("Serial port not open.")
        t0 = time.time()
        buf = bytearray()
        while time.time() - t0 < timeout:
            chunk = self.read_all()
            if chunk:
                buf.extend(chunk)
                if pattern.search(buf):
                    return bytes(buf)
            time.sleep(0.02)
        return bytes(buf)

    def __enter__(self) -> "SerialDriver":
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
