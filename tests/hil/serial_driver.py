"""Serial communication driver for RC2014 Hardware-in-the-Loop (HIL).

Provides unified serial connectivity over direct character devices
(e.g. /dev/ttyACM0, /dev/ttyACM1) and network endpoints (RFC 2217 / TCP socket).
Enforces mandatory RTR/CTS hardware flow control across all operations.
"""

from __future__ import annotations

import glob
import os
import re
import select
import socket
import sys
import threading
import time
from typing import Callable, Optional, Tuple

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
        self.endpoint = endpoint
        self.baudrate = baudrate
        self.timeout = timeout
        self.rtscts = rtscts
        self._ser: Optional[serial.Serial] = None

    def open(self) -> None:
        """Opens serial endpoint (RTR/CTS enabled by default)."""
        if serial is None:
            raise RuntimeError("pyserial is not available in environment.")

        fc_label = "RTR/CTS" if self.rtscts else "no-flow-ctrl"
        print(f"[*] [Serial] Connecting to {self.endpoint} "
              f"({self.baudrate} 8N1, {fc_label})...", flush=True)

        # Handle raw socket URLs (convert tcp:// to socket:// for pyserial)
        target = self.endpoint
        if target.startswith("tcp://"):
            target = "socket://" + target[6:]

        try:
            self._ser = serial_for_url(
                target,
                baudrate=self.baudrate,
                timeout=self.timeout,
                rtscts=self.rtscts,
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


def parse_listen_endpoint(endpoint: str) -> Tuple[str, int]:
    """Parses listen://[host]:port into (bind_host, port)."""
    if not endpoint.startswith("listen://"):
        raise ValueError(f"Not a listen:// endpoint: {endpoint}")
    body = endpoint[len("listen://"):]
    if ":" not in body:
        raise ValueError(f"Missing port in endpoint: {endpoint}")
    host_part, port_part = body.rsplit(":", 1)
    host = host_part.strip() or "0.0.0.0"
    port = int(port_part)
    if not (0 <= port <= 65535):
        raise ValueError(f"Invalid TCP port: {port}")
    return host, port


class TcpListenTransport:
    """TCP listening ByteTransport for inbound ZX Spectrum Next WiFi links.

    Accepts one active ESP-01 transparent TCP tunnel at a time and
    automatically returns to accept() when the remote peer disconnects.
    """

    def __init__(
        self,
        endpoint: str,
        stop_evt: Optional[threading.Event] = None,
        on_disconnect: Optional[Callable[[], None]] = None,
    ) -> None:
        self.endpoint = endpoint
        self.bind_host, self.bind_port = parse_listen_endpoint(endpoint)
        self._stop_evt = stop_evt
        self._on_disconnect = on_disconnect
        self._srv: Optional[socket.socket] = None
        self._conn: Optional[socket.socket] = None
        self._peer_addr: Optional[Tuple[str, int]] = None
        self.conn_gen: int = 0
        self.bound_port: int = self.bind_port

    @property
    def has_client(self) -> bool:
        """True when a client TCP socket is currently attached."""
        return self._conn is not None

    @staticmethod
    def _configure_client_sock(conn: socket.socket) -> None:
        """Enables TCP_NODELAY and aggressive TCP keepalive on client links."""
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        try:
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            if hasattr(socket, "TCP_KEEPIDLE"):
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 15)
            if hasattr(socket, "TCP_KEEPINTVL"):
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 5)
            if hasattr(socket, "TCP_KEEPCNT"):
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
        except OSError:
            pass
        conn.settimeout(0.15)

    def open(self) -> None:
        """Binds and starts listening on the configured TCP endpoint."""
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.bind_host, self.bind_port))
        srv.listen(4)
        srv.settimeout(0.15)
        self._srv = srv
        self.bound_port = int(srv.getsockname()[1])
        print(
            f"[+] [WiFi] Listening for Next CP/NET-SEC on "
            f"{self.bind_host}:{self.bound_port}",
            flush=True,
        )

    def _drop_client(self, reason: str = "") -> None:
        if self._conn is not None:
            peer = self._peer_addr
            try:
                self._conn.close()
            except OSError:
                pass
            self._conn = None
            self._peer_addr = None
            self.conn_gen += 1
            if peer is not None:
                note = f" ({reason})" if reason else ""
                print(
                    f"[*] [WiFi] Client {peer[0]}:{peer[1]} disconnected"
                    f"{note}; awaiting reconnect.",
                    flush=True,
                )
            if self._on_disconnect is not None:
                self._on_disconnect()

    def _install_client(
        self,
        conn: socket.socket,
        addr: Tuple[str, int],
        superseded: bool = False,
    ) -> None:
        if self._conn is not None:
            reason = (
                f"superseded by {addr[0]}:{addr[1]}"
                if superseded
                else "replaced"
            )
            self._drop_client(reason)
        self._configure_client_sock(conn)
        self._conn = conn
        self._peer_addr = addr
        self.conn_gen += 1
        print(
            f"[+] [WiFi] Accepted Next CP/NET client from "
            f"{addr[0]}:{addr[1]}",
            flush=True,
        )

    def _ensure_client(self, deadline: float) -> bool:
        if self._conn is not None:
            return True
        if self._srv is None:
            return False
        while time.monotonic() < deadline:
            if self._stop_evt is not None and self._stop_evt.is_set():
                return False
            rem = deadline - time.monotonic()
            if rem <= 0:
                return False
            self._srv.settimeout(min(0.15, rem))
            try:
                conn, addr = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return False
            self._install_client(conn, addr, superseded=False)
            return True
        return False

    def read_exact(self, size: int, timeout: float) -> Optional[bytes]:
        """Reads exactly size bytes from the active TCP client.

        Monitors both the active client socket and the listening socket via
        select() so a new inbound connection immediately supersedes a stale
        or half-open peer without wedging the bridge.
        """
        deadline = time.monotonic() + timeout
        buf = bytearray()
        while len(buf) < size:
            if self._stop_evt is not None and self._stop_evt.is_set():
                return None
            if not self._ensure_client(deadline):
                return None
            assert self._conn is not None
            rem = deadline - time.monotonic()
            if rem <= 0:
                return None
            wait_s = min(0.15, rem)
            if self._srv is not None:
                try:
                    rlist, _, _ = select.select(
                        [self._srv, self._conn], [], [], wait_s
                    )
                except (OSError, ValueError):
                    self._drop_client("select error")
                    return None
                if not rlist:
                    continue
                if self._srv in rlist:
                    try:
                        new_conn, new_addr = self._srv.accept()
                    except OSError:
                        pass
                    else:
                        self._install_client(
                            new_conn, new_addr, superseded=True
                        )
                        return None
                if self._conn not in rlist:
                    continue
            else:
                self._conn.settimeout(wait_s)
            try:
                chunk = self._conn.recv(size - len(buf))
            except socket.timeout:
                continue
            except OSError as exc:
                self._drop_client(str(exc))
                return None
            if not chunk:
                self._drop_client("EOF")
                return None
            buf.extend(chunk)
        return bytes(buf)

    def write_all(self, data: bytes) -> None:
        """Writes all bytes to the active TCP client."""
        if self._conn is None:
            return
        try:
            self._conn.sendall(data)
        except OSError as exc:
            self._drop_client(str(exc))

    def close(self) -> None:
        """Closes client and listening sockets cleanly."""
        self._drop_client("server shutdown")
        if self._srv is not None:
            try:
                self._srv.close()
            except OSError:
                pass
            self._srv = None


class TcpClientSocketTransport:
    """Outbound TCP ByteTransport helper for localhost WiFi protocol tests."""

    def __init__(self, host: str, port: int, timeout: float = 2.0) -> None:
        self._sock = socket.create_connection((host, port), timeout=timeout)
        try:
            self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self._sock.settimeout(0.15)

    def read_exact(self, size: int, timeout: float) -> Optional[bytes]:
        """Reads exactly size bytes or returns None on timeout/EOF."""
        deadline = time.monotonic() + timeout
        buf = bytearray()
        while len(buf) < size:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return None
            self._sock.settimeout(min(0.15, rem))
            try:
                chunk = self._sock.recv(size - len(buf))
            except socket.timeout:
                continue
            except OSError:
                return None
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def write_all(self, data: bytes) -> None:
        """Writes all bytes to the TCP peer."""
        self._sock.sendall(data)

    def close(self) -> None:
        """Closes the client TCP socket."""
        try:
            self._sock.close()
        except OSError:
            pass
