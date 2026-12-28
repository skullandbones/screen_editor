"""CP/NET 1.2 Serial Virtual Disk Server for RC2014 HIL Testing.

Implements the Digital Research CP/NET 1.2 serial framing protocol
(ENQ/ACK/SOH/STX/ETX/EOT/NAK with 2's-complement checksums) and BDOS
file-service handlers mapped to a local Linux directory.

Connects to the 2nd RC2014 UART (/dev/ttyACM1 or TCP :7002 via
hil_serial_bridge.py) so CP/M 2.2 clients running RomWBW CPN12SER.LBR
can mount a host directory as virtual drive K: for fast file staging
and bidirectional test artifact extraction.
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import sys
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Protocol, Tuple

from .cpnet_crypto import (
    FNC_SEC_BDOS,
    FNC_SEC_KEYEX,
    FMT_SEC_REQ,
    FMT_SEC_RESP,
)
from .cpnet_git import (
    CpnetGitService,
    DEFAULT_GIT_SESSION_TTL,
    FNC_GIT_CLONE,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PROBE,
    FNC_GIT_WORKTREE,
)
from .cpnet_term import (
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_PROBE,
    FMT_EXT_REQ,
    FMT_EXT_RESP,
    TERM_ERR_AUTH,
)
try:
    from .serial_driver import (
        DEFAULT_BAUDRATE,
        DEFAULT_PORT_B,
        SerialDriver,
        TcpListenTransport,
    )
except (ImportError, AttributeError):
    DEFAULT_PORT_B = "/dev/ttyACM1"
    DEFAULT_BAUDRATE = 115200
    SerialDriver = None  # type: ignore[assignment,misc]
    TcpListenTransport = None  # type: ignore[assignment,misc]

try:
    from serial import SerialException
except ImportError:
    SerialException = OSError  # type: ignore[assignment,misc]

# DRI CP/NET serial control characters
SOH = 0x01
STX = 0x02
ETX = 0x03
EOT = 0x04
ENQ = 0x05
ACK = 0x06
NAK = 0x15

# CP/NET header format codes
FMT_REQUEST = 0x00
FMT_RESPONSE = 0x01

# CP/NET / BDOS function codes
FNC_SELECT_DISK = 14
FNC_OPEN_FILE = 15
FNC_CLOSE_FILE = 16
FNC_SEARCH_FIRST = 17
FNC_SEARCH_NEXT = 18
FNC_DELETE_FILE = 19
FNC_READ_SEQ = 20
FNC_WRITE_SEQ = 21
FNC_MAKE_FILE = 22
FNC_RENAME_FILE = 23
FNC_LOGIN_VEC = 24
FNC_CURRENT_DISK = 25
FNC_ALLOC_VEC = 27
FNC_RO_VEC = 29
FNC_SET_ATTR = 30
FNC_GET_DPB = 31
FNC_READ_RAND = 33
FNC_WRITE_RAND = 34
FNC_FILE_SIZE = 35
FNC_SET_RAND = 36
FNC_RESET_DRIVE = 37
FNC_FREE_DRIVE = 39
FNC_WRITE_RAND_ZF = 40
FNC_LOGIN = 64
FNC_LOGOFF = 65
FNC_SET_COMPAT = 70

# Optional CPNET.PRL v1.1 Subdirectory Extension (FNC >= 0x80)
FNC_EXT_PROBE = 0x80
FNC_EXT_CHDIR = 0x81
FNC_EXT_GETCWD = 0x82
FNC_EXT_LIST_DIRS = 0x83

RECORD_SIZE = 128
FCB_SIZE = 36
DIRENT_SIZE = 32
CPM_EOF_PAD = 0x1A

# Standard 8 MB CP/M 2.2 Disk Parameter Block (15 bytes)
DEFAULT_DPB = bytes([
    0x40, 0x00,  # SPT = 64 sectors/track
    0x05,        # BSH = 5 (4 KB block size)
    0x1F,        # BLM = 31
    0x01,        # EXM = 1
    0xFF, 0x07,  # DSM = 2047 (8 MB)
    0xFF, 0x01,  # DRM = 511 (512 dir entries)
    0xF0, 0x00,  # AL0, AL1
    0x00, 0x00,  # CKS = 0 (non-removable)
    0x00, 0x00,  # OFF = 0
])

CPM_83_RE = re.compile(
    r"^[A-Z0-9_$#@!%&'()~^-]{1,8}(\.[A-Z0-9_$#@!%&'()~^-]{1,3})?$"
)


class ByteTransport(Protocol):
    """Minimal byte-stream transport interface for CP/NET serial framing."""

    def read_exact(self, size: int, timeout: float) -> Optional[bytes]:
        ...

    def write_all(self, data: bytes) -> None:
        ...


class SerialDriverTransport:
    """Adapts SerialDriver to ByteTransport for CP/NET packet framing."""

    def __init__(
        self,
        driver: SerialDriver,
        stop_evt: Optional[threading.Event] = None,
    ) -> None:
        self._driver = driver
        self._stop_evt = stop_evt

    def _check_stopped(self) -> None:
        if self._stop_evt is not None and self._stop_evt.is_set():
            raise OSError("CP/NET transport stopped")

    def read_exact(self, size: int, timeout: float) -> Optional[bytes]:
        buf = bytearray()
        deadline = time.monotonic() + timeout
        while len(buf) < size:
            self._check_stopped()
            rem = deadline - time.monotonic()
            if rem <= 0:
                return None
            chunk = self._driver.read(size - len(buf))
            if chunk:
                buf.extend(chunk)
            else:
                time.sleep(0.002)
        return bytes(buf)

    def write_all(self, data: bytes) -> None:
        # Pace multi-byte bursts in 2-byte chunks matching the Z180 ASCI1
        # 2-byte hardware RX buffer (1B RDR + 1B shift) and SIO/2 3-byte FIFO
        # so Far RAM plugins (DI between Bank 0 EI polls) never overrun RX.
        self._check_stopped()
        if len(data) <= 2:
            self._driver.write(data)
            return
        for off in range(0, len(data), 2):
            self._check_stopped()
            self._driver.write(data[off:off + 2])
            if off + 2 < len(data):
                time.sleep(0.004)

    def write_bulk(self, data: bytes) -> None:
        """Fast write for Bank-0 EI bulk transfers (GIT.COM).

        Uses full unpaced bursts when hardware RTS/CTS flow control is active;
        paces 2-byte slices with a 1 ms gap on 3-wire (no-flow-ctrl) links
        such as SC131 Port B to match the Z180 ASCI1 2-byte hardware RX
        buffer so HBIOS DI bank switches cannot trigger RX overrun.
        """
        self._check_stopped()
        if getattr(self._driver, "rtscts", True) or len(data) <= 2:
            self._driver.write(data)
            return
        for off in range(0, len(data), 2):
            self._check_stopped()
            self._driver.write(data[off:off + 2])
            if off + 2 < len(data):
                time.sleep(0.001)


@dataclass
class CpnetPacket:
    """Decoded CP/NET 1.2 logical message packet."""

    fmt: int
    did: int
    sid: int
    fnc: int
    payload: bytes


def compute_checksum(data: bytes) -> int:
    """Computes 2's-complement 8-bit checksum so sum(data + [cks]) == 0."""
    return (-sum(data)) & 0xFF


def verify_checksum(data: bytes, cks: int) -> bool:
    """Verifies that (sum(data) + cks) & 0xFF == 0."""
    return ((sum(data) + cks) & 0xFF) == 0


def encode_header(pkt: CpnetPacket) -> bytes:
    """Encodes SOH + 5-byte CP/NET header + HCS."""
    if not (1 <= len(pkt.payload) <= 256):
        raise ValueError(f"Invalid CP/NET payload length: {len(pkt.payload)}")
    siz = (len(pkt.payload) - 1) & 0xFF
    raw = bytes([SOH, pkt.fmt & 0xFF, pkt.did & 0xFF,
                 pkt.sid & 0xFF, pkt.fnc & 0xFF, siz])
    return raw + bytes([compute_checksum(raw)])


def encode_body(payload: bytes) -> bytes:
    """Encodes STX + payload + ETX + CKS + EOT."""
    body = bytes([STX]) + payload + bytes([ETX])
    return body + bytes([compute_checksum(body), EOT])


def send_packet(
    transport: ByteTransport,
    pkt: CpnetPacket,
    timeout: float = 2.0,
    retries: int = 5,
    verbose: bool = False,
) -> bool:
    """Transmits a CP/NET packet with ENQ/ACK handshake and NAK retries."""
    hdr = encode_header(pkt)
    body = encode_body(pkt.payload)
    start_gen = getattr(transport, "conn_gen", None)

    def _peer_lost() -> bool:
        if start_gen is None:
            return False
        if getattr(transport, "conn_gen", None) != start_gen:
            return True
        return not getattr(transport, "has_client", True)

    for attempt in range(retries):
        if _peer_lost():
            return False
        transport.write_all(bytes([ENQ]))
        if _peer_lost():
            return False
        ack = transport.read_exact(1, timeout)
        if _peer_lost():
            return False
        if not ack or ack[0] != ACK:
            if verbose:
                print(f"    [TX try {attempt}] ENQ->{ack!r}", flush=True)
            continue

        transport.write_all(hdr)
        if _peer_lost():
            return False
        ack = transport.read_exact(1, timeout)
        if _peer_lost():
            return False
        if not ack or ack[0] != ACK:
            if verbose:
                print(f"    [TX try {attempt}] HDR->{ack!r}", flush=True)
            continue

        transport.write_all(body)
        if _peer_lost():
            return False
        ack = transport.read_exact(1, timeout)
        if _peer_lost():
            return False
        if ack and ack[0] == ACK:
            return True
        if verbose:
            print(f"    [TX try {attempt}] BODY({len(body)}B)->{ack!r}",
                  flush=True)
    return False


def recv_packet(
    transport: ByteTransport,
    poll_timeout: float = 0.25,
    byte_timeout: float = 2.0,
    verbose: bool = False,
) -> Optional[CpnetPacket]:
    """Receives a single CP/NET packet, handling ENQ/ACK and checksum checks."""
    first = transport.read_exact(1, poll_timeout)
    if not first:
        return None
    start_gen = getattr(transport, "conn_gen", None)

    def _same_peer() -> bool:
        if start_gen is None:
            return True
        return (
            getattr(transport, "conn_gen", None) == start_gen
            and getattr(transport, "has_client", True)
        )

    if first[0] != ENQ:
        if verbose:
            print(f"  [CP/NET] [RX] ignored non-ENQ byte: 0x{first[0]:02X}",
                  flush=True)
        return None

    transport.write_all(bytes([ACK]))
    if not _same_peer():
        return None

    hdr = transport.read_exact(7, byte_timeout)
    if (not hdr or len(hdr) != 7 or hdr[0] != SOH
            or not verify_checksum(hdr[:6], hdr[6])):
        if verbose:
            raw_hdr = hdr or b""
            tag = "<timeout>" if hdr is None else raw_hdr.hex()
            print(f"  [CP/NET] [RX] bad header ({len(raw_hdr)}B): {tag}",
                  flush=True)
        if _same_peer():
            transport.write_all(bytes([NAK]))
        return None

    transport.write_all(bytes([ACK]))
    if not _same_peer():
        return None
    fmt, did, sid, fnc, siz = hdr[1], hdr[2], hdr[3], hdr[4], hdr[5]
    payload_len = siz + 1

    # Body: STX (1) + payload (payload_len) + ETX (1) + CKS (1) + EOT (1)
    body = transport.read_exact(payload_len + 4, byte_timeout)
    if (not body or len(body) != payload_len + 4 or body[0] != STX
            or body[-3] != ETX or body[-1] != EOT):
        if verbose:
            raw_body = body or b""
            if fnc in (FNC_TERM_AUTH, FNC_SEC_KEYEX) or fmt == FMT_SEC_REQ:
                tag = "<redacted>"
            else:
                tag = "<timeout>" if body is None else raw_body.hex()
            print(f"  [CP/NET] [RX] bad body ({len(raw_body)}/"
                  f"{payload_len + 4}B) fnc=0x{fnc:02X}: {tag}", flush=True)
        if _same_peer():
            transport.write_all(bytes([NAK]))
        return None

    if not verify_checksum(body[:-2], body[-2]):
        if verbose:
            print(f"  [CP/NET] [RX] body checksum mismatch fnc=0x{fnc:02X}",
                  flush=True)
        if _same_peer():
            transport.write_all(bytes([NAK]))
        return None

    transport.write_all(bytes([ACK]))
    if not _same_peer():
        return None
    payload = body[1:1 + payload_len]
    return CpnetPacket(fmt=fmt, did=did, sid=sid, fnc=fnc, payload=payload)


def fcb_to_name_ext(fcb: bytes) -> Tuple[str, str]:
    """Extracts 8-char name and 3-char ext (7-bit masked) from a CP/M FCB."""
    name = bytes(b & 0x7F for b in fcb[1:9]).decode("ascii", errors="replace")
    ext = bytes(b & 0x7F for b in fcb[9:12]).decode("ascii", errors="replace")
    return name, ext


def fcb_to_filename(fcb: bytes) -> Optional[str]:
    """Converts a non-wildcard CP/M FCB into a safe uppercase 8.3 filename."""
    name_raw, ext_raw = fcb_to_name_ext(fcb)
    if "?" in name_raw or "?" in ext_raw or "*" in name_raw or "*" in ext_raw:
        return None
    name = name_raw.rstrip(" ").upper()
    ext = ext_raw.rstrip(" ").upper()
    if not name:
        return None
    full = f"{name}.{ext}" if ext else name
    if not CPM_83_RE.match(full):
        return None
    return full


def filename_to_fcb_11(filename: str) -> Optional[bytes]:
    """Converts an 8.3 host filename into 11-byte padded CP/M FCB name+ext."""
    up = filename.upper()
    if not CPM_83_RE.match(up):
        return None
    if "." in up:
        name, ext = up.split(".", 1)
    else:
        name, ext = up, ""
    if len(name) > 8 or len(ext) > 3:
        return None
    return (name.ljust(8) + ext.ljust(3)).encode("ascii")


def fcb_pattern_matches(pattern_11: bytes, candidate_11: bytes) -> bool:
    """Matches an 11-byte FCB pattern (with '?' wildcards) against a name."""
    for p_byte, c_byte in zip(pattern_11, candidate_11):
        p = chr(p_byte & 0x7F).upper()
        c = chr(c_byte & 0x7F).upper()
        if p != "?" and p != c:
            return False
    return True


def _get_seq_record(fcb: bytes) -> int:
    """Computes linear 128-byte record index from FCB EX/S2/CR fields."""
    ex = fcb[12] & 0x1F
    s2 = fcb[14] & 0x3F
    cr = fcb[32] & 0x7F
    extent = (s2 << 5) | ex
    return extent * 128 + cr


def _set_seq_record(fcb: bytearray, rec_idx: int) -> None:
    """Updates FCB EX/S2/CR fields from linear 128-byte record index."""
    extent = rec_idx // 128
    cr = rec_idx % 128
    fcb[12] = extent & 0x1F
    fcb[14] = (extent >> 5) & 0x3F
    fcb[32] = cr & 0x7F


def _get_rand_record(fcb: bytes) -> int:
    """Reads 24-bit random record number (r0, r1, r2) from FCB[33..35]."""
    return fcb[33] | (fcb[34] << 8) | (fcb[35] << 16)


def _set_rand_record(fcb: bytearray, rec_idx: int) -> None:
    """Writes 24-bit random record number (r0, r1, r2) to FCB[33..35]."""
    fcb[33] = rec_idx & 0xFF
    fcb[34] = (rec_idx >> 8) & 0xFF
    fcb[35] = (rec_idx >> 16) & 0xFF


def _build_dirent(
    user: int,
    name11: bytes,
    file_size: int,
) -> bytes:
    """Builds a 32-byte CP/M directory entry for Search First/Next."""
    rec_count = (file_size + RECORD_SIZE - 1) // RECORD_SIZE
    rc = min(rec_count, 128) & 0xFF
    ent = bytearray(DIRENT_SIZE)
    ent[0] = user & 0x0F
    ent[1:12] = name11
    ent[12] = 0x00  # EX
    ent[13] = 0x00  # S1
    ent[14] = 0x00  # S2
    ent[15] = rc    # RC
    return bytes(ent)


class CpnetHostBdos:
    """CP/NET 1.2 BDOS filesystem handler backed by a local host directory."""

    def __init__(self, root_dir: str, server_id: int = 0x00) -> None:
        self.root_dir = os.path.realpath(os.path.abspath(root_dir))
        os.makedirs(self.root_dir, exist_ok=True)
        self.cwd_dir = self.root_dir
        self.server_id = server_id & 0xFF
        self._current_disk = 0
        self._logged_in: Dict[int, bool] = {}
        self._search_results: Dict[int, List[bytes]] = {}
        self._search_pos: Dict[int, int] = {}

    def _is_within_root(self, candidate: str) -> bool:
        """Returns True iff resolved candidate path stays inside root_dir."""
        try:
            real = os.path.realpath(candidate)
            return os.path.commonpath([self.root_dir, real]) == self.root_dir
        except ValueError:
            return False

    def _safe_path(self, filename: str) -> Optional[str]:
        """Resolves an 8.3 filename inside cwd_dir with traversal guard."""
        if not CPM_83_RE.match(filename.upper()):
            return None
        target_upper = filename.upper()
        try:
            for entry in os.listdir(self.cwd_dir):
                full = os.path.join(self.cwd_dir, entry)
                if os.path.isfile(full) and entry.upper() == target_upper:
                    return full if self._is_within_root(full) else None
        except OSError:
            return None
        candidate = os.path.abspath(os.path.join(self.cwd_dir, target_upper))
        if (os.path.dirname(candidate) != self.cwd_dir
                or not self._is_within_root(candidate)):
            return None
        return candidate

    def _list_83_files(self) -> List[Tuple[bytes, str, int]]:
        """Returns sorted list of (name11, full_path, size) in cwd_dir."""
        items: List[Tuple[bytes, str, int]] = []
        try:
            entries = sorted(os.listdir(self.cwd_dir))
        except OSError:
            return items
        for entry in entries:
            full = os.path.join(self.cwd_dir, entry)
            if not os.path.isfile(full) or not self._is_within_root(full):
                continue
            name11 = filename_to_fcb_11(entry)
            if name11 is None:
                continue
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            items.append((name11, full, sz))
        return items

    def _list_83_dirs(self) -> List[bytes]:
        """Returns sorted list of 11-byte FCB names for subdirs in cwd_dir."""
        dirs: List[bytes] = []
        try:
            entries = sorted(os.listdir(self.cwd_dir))
        except OSError:
            return dirs
        for entry in entries:
            full = os.path.join(self.cwd_dir, entry)
            if not os.path.isdir(full) or not self._is_within_root(full):
                continue
            name11 = filename_to_fcb_11(entry)
            if name11 is not None:
                dirs.append(name11)
        return dirs

    def _extract_user_fcb(self, payload: bytes) -> Tuple[int, bytearray]:
        """Extracts (user, 36-byte mutable FCB) from a BDOS request payload."""
        user = payload[0] if len(payload) >= 1 else 0
        raw_fcb = payload[1:1 + FCB_SIZE]
        fcb = bytearray(FCB_SIZE)
        fcb[:len(raw_fcb)] = raw_fcb
        return user, fcb

    def handle_packet(self, req: CpnetPacket) -> CpnetPacket:
        """Dispatches a CP/NET request packet and returns the response."""
        resp_payload = self._dispatch(req.sid, req.fnc, req.payload)
        return CpnetPacket(
            fmt=FMT_RESPONSE,
            did=req.sid,
            sid=self.server_id,
            fnc=req.fnc,
            payload=resp_payload,
        )

    def _dispatch(self, sid: int, fnc: int, payload: bytes) -> bytes:
        if fnc == FNC_LOGIN:
            self._logged_in[sid] = True
            return bytes([0x00])

        if fnc == FNC_LOGOFF:
            self._logged_in.pop(sid, None)
            self._search_results.pop(sid, None)
            self._search_pos.pop(sid, None)
            return bytes([0x00])

        if fnc == FNC_SELECT_DISK:
            self._current_disk = payload[0] if payload else 0
            return bytes([0x00])

        if fnc == FNC_CURRENT_DISK:
            return bytes([self._current_disk & 0x0F])

        if fnc == FNC_LOGIN_VEC:
            return bytes([0x01, 0x00])

        if fnc == FNC_RO_VEC:
            return bytes([0x00, 0x00])

        if fnc in (FNC_RESET_DRIVE, FNC_FREE_DRIVE, FNC_SET_COMPAT):
            return bytes([0x00])

        if fnc == FNC_GET_DPB:
            return DEFAULT_DPB

        if fnc == FNC_ALLOC_VEC:
            return bytes(32)

        if fnc == FNC_SET_ATTR:
            return bytes([0x00])

        if fnc == FNC_OPEN_FILE:
            return self._handle_open(payload)

        if fnc == FNC_CLOSE_FILE:
            return self._handle_close(payload)

        if fnc == FNC_SEARCH_FIRST:
            return self._handle_search_first(sid, payload)

        if fnc == FNC_SEARCH_NEXT:
            return self._handle_search_next(sid)

        if fnc == FNC_DELETE_FILE:
            return self._handle_delete(payload)

        if fnc == FNC_READ_SEQ:
            return self._handle_read_seq(payload)

        if fnc == FNC_WRITE_SEQ:
            return self._handle_write_seq(payload)

        if fnc == FNC_MAKE_FILE:
            return self._handle_make(payload)

        if fnc == FNC_RENAME_FILE:
            return self._handle_rename(payload)

        if fnc == FNC_READ_RAND:
            return self._handle_read_rand(payload)

        if fnc in (FNC_WRITE_RAND, FNC_WRITE_RAND_ZF):
            return self._handle_write_rand(payload)

        if fnc == FNC_FILE_SIZE:
            return self._handle_file_size(payload)

        if fnc == FNC_SET_RAND:
            return self._handle_set_rand(payload)

        if fnc == FNC_EXT_PROBE:
            return bytes([0x00, 0x01, 0x00])

        if fnc == FNC_EXT_CHDIR:
            return self._handle_ext_chdir(sid, payload)

        if fnc == FNC_EXT_GETCWD:
            return self._handle_ext_getcwd()

        if fnc == FNC_EXT_LIST_DIRS:
            return self._handle_ext_list_dirs(payload)

        return bytes([0xFF])

    def _handle_ext_chdir(self, sid: int, payload: bytes) -> bytes:
        """Changes cwd_dir within root_dir sandbox ('/', '..', or 8.3 name)."""
        raw = payload.split(b"\x00", 1)[0].decode("ascii", errors="ignore")
        name = raw.strip()
        if not name:
            return bytes([0xFF])
        if name == "/":
            target = self.root_dir
        elif name == "..":
            if self.cwd_dir == self.root_dir:
                return bytes([0x00])
            target = os.path.dirname(self.cwd_dir)
        else:
            if "/" in name or "\\" in name or not CPM_83_RE.match(name.upper()):
                return bytes([0xFF])
            target = None
            want = name.upper()
            try:
                for entry in os.listdir(self.cwd_dir):
                    full = os.path.join(self.cwd_dir, entry)
                    if os.path.isdir(full) and entry.upper() == want:
                        target = full
                        break
            except OSError:
                return bytes([0xFF])
            if target is None:
                return bytes([0xFF])

        if not os.path.isdir(target) or not self._is_within_root(target):
            return bytes([0xFF])
        self.cwd_dir = os.path.realpath(target)
        self._search_results.pop(sid, None)
        self._search_pos.pop(sid, None)
        return bytes([0x00])

    def _handle_ext_getcwd(self) -> bytes:
        """Returns [0x00] + null-terminated relative path ('/' or '/SUB')."""
        if self.cwd_dir == self.root_dir:
            rel = "/"
        else:
            rel = "/" + os.path.relpath(
                self.cwd_dir, self.root_dir
            ).replace(os.sep, "/").upper()
        rel_bytes = rel[:62].encode("ascii", errors="replace")
        return b"\x00" + rel_bytes + b"\x00"

    def _handle_ext_list_dirs(self, payload: bytes) -> bytes:
        """Returns [0x00, count] + up to 16 11-byte FCB subdirectory names."""
        start = payload[0] if payload else 0
        dirs = self._list_83_dirs()
        chunk = dirs[start:start + 16]
        return bytes([0x00, len(chunk)]) + b"".join(chunk)

    def _handle_open(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        fname = fcb_to_filename(fcb)
        if not fname:
            return bytes([0xFF]) + bytes(fcb)
        path = self._safe_path(fname)
        if not path or not os.path.isfile(path):
            return bytes([0xFF]) + bytes(fcb)
        sz = os.path.getsize(path)
        recs = (sz + RECORD_SIZE - 1) // RECORD_SIZE
        fcb[12] = 0x00
        fcb[13] = 0x00
        fcb[14] = 0x00
        fcb[15] = min(recs, 128) & 0xFF
        fcb[32] = 0x00
        return bytes([0x00]) + bytes(fcb)

    def _handle_close(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        fname = fcb_to_filename(fcb)
        if not fname:
            return bytes([0xFF]) + bytes(fcb)
        path = self._safe_path(fname)
        if not path or not os.path.isfile(path):
            return bytes([0xFF]) + bytes(fcb)
        return bytes([0x00]) + bytes(fcb)

    def _handle_make(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        fname = fcb_to_filename(fcb)
        if not fname:
            return bytes([0xFF]) + bytes(fcb)
        path = self._safe_path(fname)
        if not path:
            return bytes([0xFF]) + bytes(fcb)
        try:
            with open(path, "wb"):
                pass
        except OSError:
            return bytes([0xFF]) + bytes(fcb)
        fcb[12] = 0x00
        fcb[13] = 0x00
        fcb[14] = 0x00
        fcb[15] = 0x00
        fcb[32] = 0x00
        return bytes([0x00]) + bytes(fcb)

    def _handle_delete(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        pattern_11 = bytes(fcb[1:12])
        deleted = False
        for name11, full_path, _ in self._list_83_files():
            if fcb_pattern_matches(pattern_11, name11):
                try:
                    os.remove(full_path)
                    deleted = True
                except OSError:
                    pass
        return bytes([0x00 if deleted else 0xFF])

    def _handle_rename(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        old_name = fcb_to_filename(fcb)
        new_fcb = bytearray(FCB_SIZE)
        new_fcb[1:12] = fcb[17:28]
        new_name = fcb_to_filename(new_fcb)
        if not old_name or not new_name:
            return bytes([0xFF])
        old_path = self._safe_path(old_name)
        new_path = self._safe_path(new_name)
        if not old_path or not new_path or not os.path.isfile(old_path):
            return bytes([0xFF])
        try:
            os.replace(old_path, new_path)
        except OSError:
            return bytes([0xFF])
        return bytes([0x00])

    def _handle_search_first(self, sid: int, payload: bytes) -> bytes:
        # DRI CP/NET FNC 17: [disk(1), user(1), fcb(36)] (38 bytes)
        # Also tolerate 37-byte [user(1), fcb(36)] variant.
        if len(payload) >= 38:
            user = payload[1]
            raw_fcb = payload[2:2 + FCB_SIZE]
        else:
            user = payload[0] if payload else 0
            raw_fcb = payload[1:1 + FCB_SIZE]
        fcb = bytearray(FCB_SIZE)
        fcb[:len(raw_fcb)] = raw_fcb
        pattern_11 = bytes(fcb[1:12])

        matches: List[bytes] = []
        for name11, _, sz in self._list_83_files():
            if fcb_pattern_matches(pattern_11, name11):
                matches.append(_build_dirent(user, name11, sz))

        self._search_results[sid] = matches
        self._search_pos[sid] = 0
        return self._handle_search_next(sid)

    def _handle_search_next(self, sid: int) -> bytes:
        matches = self._search_results.get(sid, [])
        pos = self._search_pos.get(sid, 0)
        if pos >= len(matches):
            return bytes([0xFF]) + bytes(DIRENT_SIZE)
        dirent = matches[pos]
        self._search_pos[sid] = pos + 1
        return bytes([0x00]) + dirent

    def _read_record_at(
        self,
        fcb: bytearray,
        rec_idx: int,
    ) -> Tuple[int, bytes]:
        fname = fcb_to_filename(fcb)
        if not fname:
            return 0xFF, bytes([CPM_EOF_PAD] * RECORD_SIZE)
        path = self._safe_path(fname)
        if not path or not os.path.isfile(path):
            return 0xFF, bytes([CPM_EOF_PAD] * RECORD_SIZE)
        offset = rec_idx * RECORD_SIZE
        sz = os.path.getsize(path)
        if offset >= sz:
            return 0x01, bytes([CPM_EOF_PAD] * RECORD_SIZE)
        with open(path, "rb") as fp:
            fp.seek(offset)
            chunk = fp.read(RECORD_SIZE)
        if not chunk:
            return 0x01, bytes([CPM_EOF_PAD] * RECORD_SIZE)
        if len(chunk) < RECORD_SIZE:
            chunk = chunk + bytes([CPM_EOF_PAD] * (RECORD_SIZE - len(chunk)))
        return 0x00, chunk

    def _write_record_at(
        self,
        fcb: bytearray,
        rec_idx: int,
        data: bytes,
    ) -> int:
        fname = fcb_to_filename(fcb)
        if not fname:
            return 0xFF
        path = self._safe_path(fname)
        if not path:
            return 0xFF
        offset = rec_idx * RECORD_SIZE
        mode = "r+b" if os.path.isfile(path) else "wb"
        try:
            with open(path, mode) as fp:
                fp.seek(offset)
                fp.write(data[:RECORD_SIZE])
        except OSError:
            return 0xFF
        return 0x00

    def _handle_read_seq(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        rec_idx = _get_seq_record(fcb)
        err, data = self._read_record_at(fcb, rec_idx)
        if err == 0x00:
            _set_seq_record(fcb, rec_idx + 1)
        return bytes([err]) + bytes(fcb) + data

    def _handle_write_seq(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        data = payload[1 + FCB_SIZE:1 + FCB_SIZE + RECORD_SIZE]
        if len(data) < RECORD_SIZE:
            data = data + bytes([CPM_EOF_PAD] * (RECORD_SIZE - len(data)))
        rec_idx = _get_seq_record(fcb)
        err = self._write_record_at(fcb, rec_idx, data)
        if err == 0x00:
            _set_seq_record(fcb, rec_idx + 1)
        return bytes([err]) + bytes(fcb)

    def _handle_read_rand(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        rec_idx = _get_rand_record(fcb)
        _set_seq_record(fcb, rec_idx)
        err, data = self._read_record_at(fcb, rec_idx)
        return bytes([err]) + bytes(fcb) + data

    def _handle_write_rand(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        data = payload[1 + FCB_SIZE:1 + FCB_SIZE + RECORD_SIZE]
        if len(data) < RECORD_SIZE:
            data = data + bytes([CPM_EOF_PAD] * (RECORD_SIZE - len(data)))
        rec_idx = _get_rand_record(fcb)
        _set_seq_record(fcb, rec_idx)
        err = self._write_record_at(fcb, rec_idx, data)
        return bytes([err]) + bytes(fcb)

    def _handle_file_size(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        fname = fcb_to_filename(fcb)
        if not fname:
            return bytes([0xFF]) + bytes(fcb)
        path = self._safe_path(fname)
        if not path or not os.path.isfile(path):
            return bytes([0xFF]) + bytes(fcb)
        sz = os.path.getsize(path)
        recs = (sz + RECORD_SIZE - 1) // RECORD_SIZE
        _set_rand_record(fcb, recs)
        return bytes([0x00]) + bytes(fcb)

    def _handle_set_rand(self, payload: bytes) -> bytes:
        _, fcb = self._extract_user_fcb(payload)
        rec_idx = _get_seq_record(fcb)
        _set_rand_record(fcb, rec_idx)
        return bytes([0x00]) + bytes(fcb)


class CpnetSerialServer:
    """Background thread serving a local directory over CP/NET 1.2 serial."""

    def __init__(
        self,
        root_dir: str,
        transport: Optional[ByteTransport] = None,
        endpoint: str = DEFAULT_PORT_B,
        baudrate: int = DEFAULT_BAUDRATE,
        server_id: int = 0x00,
        verbose: bool = False,
        rtscts: bool = True,
        enable_shell: bool = False,
        shell_user: Optional[str] = None,
        shell_auth_file: Optional[str] = None,
        shell_histfile: Optional[str] = None,
        term_service: Optional[CpnetTermService] = None,
        enable_git: bool = False,
        git_root: Optional[str] = None,
        git_service: Optional[CpnetGitService] = None,
        git_session_ttl: float = DEFAULT_GIT_SESSION_TTL,
        git_machine: str = "",
        allow_insecure_auth: bool = False,
        psk_file: Optional[str] = None,
        host_id_file: Optional[str] = None,
        require_crypto: Optional[bool] = None,
    ) -> None:
        if require_crypto is None:
            require_crypto = endpoint.startswith("listen://")
        self.require_crypto = bool(require_crypto)
        self.bdos = CpnetHostBdos(root_dir=root_dir, server_id=server_id)
        self.term_service = term_service or CpnetTermService(
            enabled=enable_shell,
            server_id=server_id,
            allowed_user=shell_user,
            auth_file=shell_auth_file,
            cwd=root_dir,
            allow_ext_auth=(enable_git or self.require_crypto),
            allow_insecure_auth=allow_insecure_auth,
            psk_file=psk_file,
            host_id_file=host_id_file,
            hist_file=shell_histfile,
        )
        if enable_git or self.require_crypto:
            self.term_service.allow_ext_auth = True
        self.git_service = git_service or CpnetGitService(
            enabled=enable_git,
            git_root=git_root or root_dir,
            term_service=self.term_service,
            session_ttl=git_session_ttl,
            require_crypto=self.require_crypto,
            machine=git_machine,
        )
        if self.require_crypto:
            self.git_service.require_crypto = True
        self._external_transport = transport
        self._endpoint = endpoint
        self._baudrate = baudrate
        self._verbose = verbose
        self._rtscts = rtscts
        self._driver: Optional[SerialDriver] = None
        self._listen_transport: Optional[TcpListenTransport] = None
        self._transport: Optional[ByteTransport] = transport
        self._stop_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.packets_served = 0

    @property
    def listen_port(self) -> Optional[int]:
        """Returns bound TCP port when running in listen:// mode."""
        if self._listen_transport is not None:
            return self._listen_transport.bound_port
        return None

    def start(self) -> None:
        """Opens Port B or listen:// transport and starts the server thread."""
        if self._external_transport is None:
            if self._endpoint.startswith("listen://"):
                if TcpListenTransport is None:
                    raise RuntimeError("TcpListenTransport unavailable.")
                self._listen_transport = TcpListenTransport(
                    endpoint=self._endpoint,
                    stop_evt=self._stop_evt,
                )
                self._listen_transport.open()
                self._transport = self._listen_transport
            else:
                if SerialDriver is None:
                    raise RuntimeError(
                        "SerialDriver unavailable (install pyserial for HIL)."
                    )
                self._driver = SerialDriver(
                    endpoint=self._endpoint,
                    baudrate=self._baudrate,
                    timeout=0.1,
                    rtscts=self._rtscts,
                )
                self._driver.open()
                self._transport = SerialDriverTransport(
                    self._driver, stop_evt=self._stop_evt
                )

        self._stop_evt.clear()
        self._thread = threading.Thread(
            target=self._serve_loop,
            name="HIL-CPNET-Server",
            daemon=True,
        )
        self._thread.start()
        print(f"[+] [CP/NET] Virtual disk server started on "
              f"{self._endpoint} -> {self.bdos.root_dir}", flush=True)
        if self.git_service.enabled and self.git_service.machine:
            print(
                f"[+] [CP/NET-GIT] Machine filter: "
                f"{self.git_service.machine}",
                flush=True,
            )

    def request_stop(self) -> None:
        """Signals the background server loop to stop cleanly."""
        self._stop_evt.set()

    def is_running(self) -> bool:
        """Returns True while the background server thread is alive."""
        return (
            not self._stop_evt.is_set()
            and self._thread is not None
            and self._thread.is_alive()
        )

    def stop(self) -> None:
        """Stops the server thread and closes the owned serial transport."""
        self._stop_evt.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self.term_service.close_all()
        if self._listen_transport is not None:
            self._listen_transport.close()
            self._listen_transport = None
        if self._driver is not None:
            self._driver.close()
            self._driver = None
        print(f"[+] [CP/NET] Virtual disk server stopped "
              f"(packets served: {self.packets_served}).", flush=True)

    def __enter__(self) -> "CpnetSerialServer":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def _serve_loop(self) -> None:
        assert self._transport is not None
        while not self._stop_evt.is_set():
            try:
                req = recv_packet(
                    self._transport, poll_timeout=0.15, verbose=self._verbose
                )
                if req is None:
                    continue
                if req.fmt == FMT_SEC_REQ:
                    opened = self.term_service.open_secure_packet(
                        req.sid, req.did, req.payload
                    )
                    if opened is None:
                        resp = CpnetPacket(
                            fmt=FMT_EXT_RESP,
                            did=req.sid,
                            sid=self.bdos.server_id,
                            fnc=0,
                            payload=bytes([TERM_ERR_AUTH]),
                        )
                    else:
                        crypto, inner_fnc, inner_pl = opened
                        if inner_fnc == FNC_SEC_BDOS:
                            if not inner_pl:
                                ext_pl = bytes([0xFF])
                            else:
                                bdos_req = CpnetPacket(
                                    fmt=FMT_REQUEST,
                                    did=req.did,
                                    sid=req.sid,
                                    fnc=inner_pl[0],
                                    payload=inner_pl[1:],
                                )
                                ext_pl = self.bdos.handle_packet(
                                    bdos_req
                                ).payload
                        elif FNC_GIT_PROBE <= inner_fnc <= FNC_GIT_WORKTREE:
                            ext_pl = self.git_service.handle_payload(
                                req.sid, inner_fnc, inner_pl, encrypted=True
                            )
                        else:
                            ext_pl = self.term_service.handle_payload(
                                req.sid, inner_fnc, inner_pl, encrypted=True
                            )
                        sealed = crypto.seal(
                            False,
                            req.sid,
                            self.bdos.server_id,
                            inner_fnc,
                            ext_pl,
                        )
                        resp = CpnetPacket(
                            fmt=FMT_SEC_RESP,
                            did=req.sid,
                            sid=self.bdos.server_id,
                            fnc=0,
                            payload=sealed,
                        )
                elif req.fmt == FMT_EXT_REQ:
                    if self.require_crypto and req.fnc not in (
                        FNC_SEC_KEYEX, FNC_TERM_PROBE, FNC_GIT_PROBE
                    ):
                        ext_pl = bytes([TERM_ERR_AUTH])
                    elif FNC_GIT_PROBE <= req.fnc <= FNC_GIT_WORKTREE:
                        ext_pl = self.git_service.handle_payload(
                            req.sid, req.fnc, req.payload, encrypted=False
                        )
                    else:
                        ext_pl = self.term_service.handle_payload(
                            req.sid, req.fnc, req.payload, encrypted=False
                        )
                    resp = CpnetPacket(
                        fmt=FMT_EXT_RESP,
                        did=req.sid,
                        sid=self.bdos.server_id,
                        fnc=req.fnc,
                        payload=ext_pl,
                    )
                else:
                    if self.require_crypto:
                        if self._verbose:
                            print(
                                f"[-] [CP/NET-SEC] Rejected plaintext "
                                f"FMT=0x{req.fmt:02X} fnc={req.fnc} "
                                f"(CP/NET-SEC v2.0 required).",
                                flush=True,
                            )
                        resp = CpnetPacket(
                            fmt=FMT_RESPONSE,
                            did=req.sid,
                            sid=self.bdos.server_id,
                            fnc=req.fnc,
                            payload=bytes([0xFF]),
                        )
                    else:
                        resp = self.bdos.handle_packet(req)
                # Brief turnaround gap after recv_packet's final ACK so
                # 1-byte-RDR UARTs (Z180 ASCI1) consume ACK before ENQ.
                time.sleep(0.004)
                ok = send_packet(self._transport, resp, verbose=self._verbose)
                bulk = self.git_service.pop_pending_bulk()
                if ok and bulk is not None:
                    mode, bsid = bulk
                    if mode == "get":
                        self.git_service.run_bulk_get(
                            self._transport, bsid, verbose=self._verbose
                        )
                    elif mode == "put":
                        self.git_service.run_bulk_put(
                            self._transport, bsid, verbose=self._verbose
                        )
            except AttributeError:
                if self._stop_evt.is_set():
                    break
                raise
            except (SerialException, OSError) as exc:
                if not self._stop_evt.is_set():
                    time.sleep(0.05)
                if not self._stop_evt.is_set():
                    print(
                        f"[*] [CP/NET] Serial link closed ({exc}); "
                        f"stopping server.",
                        flush=True,
                    )
                    self._stop_evt.set()
                break
            if self._verbose:
                print(
                    f"  [CP/NET] fnc={req.fnc:02d} req={len(req.payload)}B "
                    f"resp={len(resp.payload)}B rc={resp.payload[0]:02X} "
                    f"ok={ok}",
                    flush=True,
                )
            if ok:
                self.packets_served += 1


def main() -> int:
    """Standalone CLI for serving a host directory as CP/NET virtual disk."""
    parser = argparse.ArgumentParser(
        description=(
            "Serve a local directory to an RC2014 running RomWBW CP/NET 1.2 "
            "over the 2nd UART (/dev/ttyACM1 or TCP :7002)."
        )
    )
    parser.add_argument(
        "--root",
        required=True,
        help="Host directory to expose as CP/NET server drive A: (client K:).",
    )
    parser.add_argument(
        "--endpoint",
        default=DEFAULT_PORT_B,
        help=(
            f"Serial device, tcp://host:port, or listen://host:port "
            f"(default: {DEFAULT_PORT_B})."
        ),
    )
    parser.add_argument(
        "--baud",
        type=int,
        default=DEFAULT_BAUDRATE,
        help=f"UART baud rate (default: {DEFAULT_BAUDRATE}).",
    )
    parser.add_argument(
        "--no-rtscts",
        action="store_true",
        help="Disable RTS/CTS (required for direct SC131 Z180 ASCI1).",
    )
    parser.add_argument(
        "--enable-shell",
        action="store_true",
        help="Enable authenticated FMT=0x80/0x81 CP/NET-TERM remote shell.",
    )
    parser.add_argument(
        "--shell-user",
        default=None,
        help="Allowed Linux username for remote shell (default: current user).",
    )
    parser.add_argument(
        "--shell-auth-file",
        default=None,
        help="Salted SHA-256 auth file (default: Linux PAM authentication).",
    )
    parser.add_argument(
        "--shell-histfile",
        default=None,
        help=(
            "Isolated shell history file for TERM.PRL "
            "(default: ~/.cpnet_term_history)."
        ),
    )
    parser.add_argument(
        "--enable-git",
        action="store_true",
        help="Enable authenticated FMT=0x80/0x81 CP/NET-GIT host service.",
    )
    parser.add_argument(
        "--git-root",
        default=None,
        help="Root directory containing CP/NET-GIT repositories.",
    )
    parser.add_argument(
        "--git-session-ttl",
        type=float,
        default=DEFAULT_GIT_SESSION_TTL,
        help=(
            "Idle seconds for CP/M volatile GIT.COM session reuse "
            "(default: 1800; 0 disables caching)."
        ),
    )
    parser.add_argument(
        "--git-machine",
        default="",
        help=(
            "Machine tag for CP/NET-GIT repo filtering "
            "(e.g. NEXT, SC131, RC2014, or ANY to disable)."
        ),
    )
    parser.add_argument(
        "--allow-insecure-auth",
        action="store_true",
        help=(
            "Permit legacy unencrypted FMT=0x80 XOR auth/RPCs "
            "(disabled by default; CP/NET-SEC v2.0 is mandatory)."
        ),
    )
    parser.add_argument(
        "--psk-file",
        default=None,
        help="Optional 0600 32-byte/hex PSK file for mutual authentication.",
    )
    parser.add_argument(
        "--host-id-file",
        default=None,
        help="Optional 0600 32-byte host identity seed for stable Host ID.",
    )
    parser.add_argument(
        "--require-crypto",
        action="store_true",
        default=None,
        help=(
            "Reject plaintext FMT=0x00 BDOS requests and require "
            "CP/NET-SEC v2.0 FMT=0x82/0x83 (default ON for listen://)."
        ),
    )
    parser.add_argument(
        "--allow-insecure-wifi",
        action="store_true",
        help=(
            "Disable mandatory CP/NET-SEC v2.0 enforcement on listen:// "
            "TCP sockets (NOT recommended)."
        ),
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Log every CP/NET packet, RX error, and TX retry.",
    )
    args = parser.parse_args()

    req_crypto = args.require_crypto
    if args.allow_insecure_wifi:
        req_crypto = False

    try:
        srv = CpnetSerialServer(
            root_dir=args.root,
            endpoint=args.endpoint,
            baudrate=args.baud,
            rtscts=not args.no_rtscts,
            verbose=args.verbose,
            enable_shell=args.enable_shell,
            shell_user=args.shell_user,
            shell_auth_file=args.shell_auth_file,
            shell_histfile=args.shell_histfile,
            enable_git=args.enable_git,
            git_root=args.git_root,
            git_session_ttl=args.git_session_ttl,
            git_machine=args.git_machine,
            allow_insecure_auth=args.allow_insecure_auth,
            psk_file=args.psk_file,
            host_id_file=args.host_id_file,
            require_crypto=req_crypto,
        )
    except ValueError as exc:
        print(f"[-] Error: {exc}", file=sys.stderr, flush=True)
        return 2
    stop_now = threading.Event()

    def _on_signal(_signum: int, _frame) -> None:
        stop_now.set()
        srv.request_stop()

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    srv.start()
    print("[*] Press Ctrl+C to stop the CP/NET virtual disk server.",
          flush=True)
    try:
        while not stop_now.is_set() and srv.is_running():
            time.sleep(0.1)
    finally:
        srv.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
