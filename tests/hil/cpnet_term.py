"""CP/NET-TERM v1.0 Host Service (DRI Extension Format FMT 0x80 / 0x81).

Provides authenticated remote BASH terminal sessions over the CP/NET 1.2
serial link without colliding with CP/M or MP/M II BDOS functions (FMT 0x00).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import fcntl
import getpass
import hashlib
import hmac
import os
import pty
import pwd
import re
import select
import signal
import struct
import subprocess
import termios
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Tuple

from .cpnet_crypto import (
    AUTH_MODE_ENC_PASS,
    CAP_CRYPTO_REQ,
    CAP_CRYPTO_V2,
    CAP_PSK_REQ,
    CryptoSession,
    FNC_SEC_KEYEX,
    FMT_SEC_REQ,
    FMT_SEC_RESP,
    SEC_PROTO_VER,
    compute_srv_proof,
    compute_transcript,
    derive_session_master,
    format_host_fp,
    hmac_sha256,
    load_or_create_host_fp,
    load_strict_secret_file,
    x25519_keypair,
    x25519_shared_secret,
)

FMT_EXT_REQ = 0x80
FMT_EXT_RESP = 0x81

FNC_TERM_PROBE = 0x10
FNC_TERM_CHALLENGE = 0x11
FNC_TERM_AUTH = 0x12
FNC_TERM_OPEN = 0x13
FNC_TERM_IO = 0x14
FNC_TERM_RESIZE = 0x15
FNC_TERM_CLOSE = 0x16

TERM_OK = 0x00
TERM_ERR_AUTH = 0x01
TERM_ERR_LOCKED = 0x02
TERM_ERR_DISABLED = 0x03
TERM_ERR_SESSION = 0x04
TERM_ERR_GENERAL = 0xFF

CAP_ENABLED = 0x01
CAP_PAM = 0x02
CAP_AUTH_FILE = 0x04

FLAG_MORE_DATA = 0x01
FLAG_SHELL_EOF = 0x02
FLAG_RX_RLE = 0x04
RLE_ESC = 0xFF
OPEN_FLAG_RLE = 0x01
OPEN_FLAG_FAST_IO = 0x02
CLOSE_FLAG_KEEP_CRYPTO = 0x01

AUTH_MODE_WHITENED_PASS = 0x01
AUTH_MODE_SHA256_CHAL = 0x02

MAX_RX_CHUNK = 104       # Fits 128B BDOS 67 DMA even with 14B SEC v2.0 AEAD
MAX_RX_HBIOS = 224       # Direct HBIOS 256B frame (224 + 3 + 14 = 241 <= 255)
MAX_RING_BYTES = 32768
TERM_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,16}$")
DEFAULT_TERM_HISTFILE = "~/.cpnet_term_history"


# -----------------------------------------------------------------------------
# Linux PAM Verification via ctypes (zero external pip dependencies)
# -----------------------------------------------------------------------------
class _PamMessage(ctypes.Structure):
    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]


class _PamResponse(ctypes.Structure):
    _fields_ = [("resp", ctypes.c_char_p), ("resp_retcode", ctypes.c_int)]


_CONV_FUNC = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_int,
    ctypes.POINTER(ctypes.POINTER(_PamMessage)),
    ctypes.POINTER(ctypes.POINTER(_PamResponse)),
    ctypes.c_void_p,
)


class _PamConv(ctypes.Structure):
    _fields_ = [("conv", _CONV_FUNC), ("appdata_ptr", ctypes.c_void_p)]


def pam_available() -> bool:
    """Returns True if libpam.so.0 can be loaded on this host."""
    return ctypes.util.find_library("pam") is not None


def verify_pam_password(
    username: str,
    password: str,
    service: str = "login",
) -> bool:
    """Authenticates (username, password) via Linux PAM (libpam.so.0)."""
    pam_path = ctypes.util.find_library("pam")
    libc_path = ctypes.util.find_library("c")
    if not pam_path or not libc_path:
        return False
    try:
        libpam = ctypes.CDLL(pam_path)
        libc = ctypes.CDLL(libc_path)
    except OSError:
        return False

    libc.calloc.restype = ctypes.c_void_p
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.strdup.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]

    libpam.pam_start.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p,
        ctypes.POINTER(_PamConv), ctypes.POINTER(ctypes.c_void_p),
    ]
    libpam.pam_start.restype = ctypes.c_int
    libpam.pam_authenticate.argtypes = [ctypes.c_void_p, ctypes.c_int]
    libpam.pam_authenticate.restype = ctypes.c_int
    libpam.pam_end.argtypes = [ctypes.c_void_p, ctypes.c_int]
    libpam.pam_end.restype = ctypes.c_int

    pw_bytes = password.encode("utf-8", errors="ignore")

    def _conv(n_msg, msgs, resp_out, _appdata):
        arr = libc.calloc(n_msg, ctypes.sizeof(_PamResponse))
        if not arr:
            return 19  # PAM_CONV_ERR
        resp_ptr = ctypes.cast(arr, ctypes.POINTER(_PamResponse))
        for i in range(n_msg):
            style = msgs[i].contents.msg_style
            if style in (1, 2):  # PAM_PROMPT_ECHO_OFF / ECHO_ON
                dup = libc.strdup(pw_bytes)
                resp_ptr[i].resp = ctypes.cast(dup, ctypes.c_char_p)
                resp_ptr[i].resp_retcode = 0
        resp_out[0] = resp_ptr
        return 0

    conv_cb = _CONV_FUNC(_conv)
    conv = _PamConv(conv_cb, None)
    handle = ctypes.c_void_p()
    rc = libpam.pam_start(
        service.encode("ascii"),
        username.encode("utf-8"),
        ctypes.byref(conv),
        ctypes.byref(handle),
    )
    if rc != 0:
        return False
    try:
        auth_rc = libpam.pam_authenticate(handle, 0)
        return auth_rc == 0
    finally:
        libpam.pam_end(handle, 0)


def create_auth_file_entry(username: str, password: str) -> str:
    """Formats a scrypt auth-file line 'user:scrypt:salt_hex:dk_hex'."""
    salt = os.urandom(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32
    )
    return f"{username}:scrypt:{salt.hex()}:{dk.hex()}\n"


def _auth_file_perms_safe(auth_file: str) -> bool:
    """Returns True iff auth_file is not group/world readable/writable."""
    try:
        st = os.stat(auth_file)
    except OSError:
        return False
    if st.st_mode & 0o077:
        print(
            f"[-] [CP/NET-SEC] Refusing insecure auth file '{auth_file}' "
            f"(run: chmod 600 {auth_file}).",
            flush=True,
        )
        return False
    return True


def get_auth_file_sha256_entry(
    auth_file: str, username: str
) -> Optional[Tuple[bytes, bytes]]:
    """Returns (salt_16B, sha256_32B) for legacy 3-field SHA-256 entry."""
    if not auth_file or not os.path.isfile(auth_file):
        return None
    if not _auth_file_perms_safe(auth_file):
        return None
    try:
        with open(auth_file, "r", encoding="utf-8") as fp:
            for raw in fp:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split(":")
                if len(parts) == 3 and parts[0] == username:
                    salt = bytes.fromhex(parts[1])
                    dig = bytes.fromhex(parts[2])
                    if len(salt) == 16 and len(dig) == 32:
                        return salt, dig
    except (OSError, ValueError):
        return None
    return None


def verify_auth_file(
    auth_file: str,
    username: str,
    password: str,
) -> bool:
    """Verifies (username, password) against 0600 scrypt/SHA-256 auth file."""
    if not auth_file or not os.path.isfile(auth_file):
        return False
    if not _auth_file_perms_safe(auth_file):
        return False
    pw_bytes = password.encode("utf-8")
    try:
        with open(auth_file, "r", encoding="utf-8") as fp:
            for raw in fp:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split(":")
                if (
                    len(parts) == 4
                    and parts[0] == username
                    and parts[1] == "scrypt"
                ):
                    salt = bytes.fromhex(parts[2])
                    expected = bytes.fromhex(parts[3])
                    got = hashlib.scrypt(
                        pw_bytes, salt=salt, n=16384, r=8, p=1, dklen=32
                    )
                    if hmac.compare_digest(got, expected):
                        return True
                elif len(parts) == 3 and parts[0] == username:
                    salt = bytes.fromhex(parts[1])
                    expected_hex = parts[2].lower()
                    got_hex = hashlib.sha256(salt + pw_bytes).hexdigest()
                    if hmac.compare_digest(got_hex, expected_hex):
                        return True
    except (OSError, ValueError):
        return False
    return False


def dewhiten_password(cred: bytes, nonce: bytes) -> str:
    """Reverses 16-byte nonce XOR whitening on credential bytes."""
    if not nonce:
        return ""
    raw = bytes(b ^ nonce[i % len(nonce)] for i, b in enumerate(cred))
    return raw.decode("utf-8", errors="ignore")


def _set_pty_winsize(fd: int, rows: int, cols: int) -> None:
    rows = max(12, min(rows, 100))
    cols = max(40, min(cols, 200))
    winsz = struct.pack("HHHH", rows, cols, 0, 0)
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, winsz)
    except OSError:
        pass


@dataclass
class _TermSession:
    """State for a single CP/NET-TERM authenticated client session."""

    sid: int
    session_id: int
    nonce: bytes
    authenticated: bool = False
    username: str = ""
    master_fd: Optional[int] = None
    proc: Optional[subprocess.Popen] = None
    rx_buf: bytearray = field(default_factory=bytearray)
    rx_lock: threading.Lock = field(default_factory=threading.Lock)
    rx_ready: threading.Event = field(default_factory=threading.Event)
    rx_space: threading.Event = field(default_factory=threading.Event)
    reader_stop: threading.Event = field(default_factory=threading.Event)
    reader_thread: Optional[threading.Thread] = None
    eof: bool = False
    last_active: float = field(default_factory=time.monotonic)
    token: bytes = field(default_factory=lambda: os.urandom(8))
    last_cpm_ticks: Optional[int] = None
    crypto: Optional[CryptoSession] = None
    rle_enabled: bool = False
    fast_plain_io: bool = False
    max_rx_chunk: int = MAX_RX_CHUNK
    rx_gen: int = 0

    def start_pty(
        self,
        cols: int,
        rows: int,
        term_name: str,
        shell_cmd: Optional[list[str]] = None,
        cwd: Optional[str] = None,
        hist_file: Optional[str] = None,
    ) -> bool:
        """Allocates PTY and spawns interactive shell process."""
        self.close_pty()
        master_fd, slave_fd = pty.openpty()
        _set_pty_winsize(slave_fd, rows, cols)
        os.set_blocking(master_fd, False)

        env = os.environ.copy()
        env["TERM"] = term_name if TERM_NAME_RE.match(term_name) else "vt100"
        env["COLUMNS"] = str(cols)
        env["LINES"] = str(rows)
        env["CPNET_TERM"] = "1"
        resolved_hist = (
            DEFAULT_TERM_HISTFILE if hist_file is None else hist_file
        )
        env["HISTFILE"] = (
            os.path.expanduser(resolved_hist) if resolved_hist else ""
        )

        cmd = shell_cmd if shell_cmd else [
            os.environ.get("SHELL", "/bin/bash"), "-l"
        ]

        def _setup_ctty() -> None:
            os.setsid()
            try:
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            except OSError:
                pass

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                cwd=cwd or os.path.expanduser("~"),
                env=env,
                preexec_fn=_setup_ctty,
                close_fds=True,
            )
        except OSError:
            os.close(master_fd)
            os.close(slave_fd)
            return False
        os.close(slave_fd)

        self.master_fd = master_fd
        self.proc = proc
        self.eof = False
        self.rx_buf.clear()
        self.rx_ready.clear()
        self.rx_space.set()
        self.reader_stop.clear()
        self.reader_thread = threading.Thread(
            target=self._reader_loop,
            name=f"CPNET-TERM-PTY-{self.session_id}",
            daemon=True,
        )
        self.reader_thread.start()
        return True

    def _reader_loop(self) -> None:
        while not self.reader_stop.is_set() and self.master_fd is not None:
            with self.rx_lock:
                space = MAX_RING_BYTES - len(self.rx_buf)
                gen = self.rx_gen
                if space <= 0:
                    self.rx_space.clear()
            if space <= 0:
                # Apply real kernel PTY backpressure instead of dropping tail
                # output (and shell prompts) during large builds like make all.
                self.rx_space.wait(timeout=0.1)
                continue
            fd = self.master_fd
            try:
                r, _, _ = select.select([fd], [], [], 0.1)
            except (OSError, ValueError):
                self.eof = True
                self.rx_ready.set()
                break
            if not r:
                if self.proc is not None and self.proc.poll() is not None:
                    self.eof = True
                    self.rx_ready.set()
                    break
                continue
            try:
                chunk = os.read(fd, min(1024, space))
            except BlockingIOError:
                continue
            except OSError:
                self.eof = True
                self.rx_ready.set()
                break
            if not chunk:
                self.eof = True
                self.rx_ready.set()
                break
            with self.rx_lock:
                if self.rx_gen != gen:
                    continue
                self.rx_buf.extend(chunk)
            self.rx_ready.set()

    def _should_flush_rx_on_sig(self, data: bytes) -> bool:
        """Return True if data triggers a cooked-TTY SIGINT/SIGQUIT flush."""
        if self.master_fd is None:
            return False
        try:
            attrs = termios.tcgetattr(self.master_fd)
        except (termios.error, OSError):
            return False
        lflag = attrs[3]
        if not (lflag & termios.ISIG) or (lflag & termios.NOFLSH):
            return False
        cc = attrs[6]
        sig_bytes = set()
        for idx in (termios.VINTR, termios.VQUIT):
            val = cc[idx]
            bval = val[0] if isinstance(val, (bytes, bytearray)) else int(val)
            if bval != 0:
                sig_bytes.add(bval)
        return any(b in sig_bytes for b in data)

    def write_input(self, data: bytes) -> None:
        if not data or self.master_fd is None:
            return
        if self._should_flush_rx_on_sig(data):
            with self.rx_lock:
                self.rx_gen += 1
                self.rx_buf.clear()
                self.rx_ready.clear()
                try:
                    termios.tcflush(self.master_fd, termios.TCIFLUSH)
                except (termios.error, OSError):
                    pass
                try:
                    os.write(self.master_fd, data)
                except OSError:
                    self.eof = True
                self.rx_space.set()
            return
        try:
            os.write(self.master_fd, data)
        except OSError:
            self.eof = True

    def wait_for_output(
        self,
        max_wait_s: float = 0.035,
        settle_s: float = 0.005,
    ) -> None:
        """Wait briefly for PTY echo/prompt after TX to avoid a 2nd RPC."""
        with self.rx_lock:
            if self.rx_buf or self.eof:
                return
            self.rx_ready.clear()
        if not self.rx_ready.wait(timeout=max_wait_s):
            return
        deadline = time.monotonic() + settle_s
        while True:
            with self.rx_lock:
                if len(self.rx_buf) >= self.max_rx_chunk or self.eof:
                    return
                self.rx_ready.clear()
            rem = deadline - time.monotonic()
            if rem <= 0:
                return
            self.rx_ready.wait(timeout=rem)

    def read_chunk(self, max_len: int = MAX_RX_CHUNK) -> tuple[bytes, bool]:
        with self.rx_lock:
            chunk = bytes(self.rx_buf[:max_len])
            del self.rx_buf[:len(chunk)]
            more = len(self.rx_buf) > 0
            if chunk:
                self.rx_space.set()
        return chunk, more

    def read_chunk_rle(
        self, max_len: int = MAX_RX_CHUNK
    ) -> tuple[bytes, bool, bool]:
        """Read up to max_len wire bytes, using lossless RLE when beneficial.

        Returns (wire_bytes, more_data, is_rle). RLE token format:
        [0xFF, count(1..255), byte] for runs >= 4 or literal 0xFF.
        """
        with self.rx_lock:
            n = len(self.rx_buf)
            if n == 0:
                return b"", False, False
            if not self.rle_enabled or max_len < 4:
                chunk = bytes(self.rx_buf[:max_len])
                del self.rx_buf[:len(chunk)]
                if chunk:
                    self.rx_space.set()
                return chunk, len(self.rx_buf) > 0, False

            buf = self.rx_buf
            out = bytearray()
            pos = 0
            while pos < n:
                b = buf[pos]
                run = 1
                lim = min(n, pos + 255)
                while pos + run < lim and buf[pos + run] == b:
                    run += 1
                if run >= 4 or b == RLE_ESC:
                    if len(out) + 3 > max_len:
                        break
                    out.append(RLE_ESC)
                    out.append(run)
                    out.append(b)
                    pos += run
                else:
                    if len(out) + 1 > max_len:
                        break
                    out.append(b)
                    pos += 1

            raw_lim = min(n, max_len)
            if pos > raw_lim or (pos == n and len(out) < n):
                del self.rx_buf[:pos]
                if pos > 0:
                    self.rx_space.set()
                return bytes(out), len(self.rx_buf) > 0, True

            chunk = bytes(self.rx_buf[:raw_lim])
            del self.rx_buf[:raw_lim]
            if raw_lim > 0:
                self.rx_space.set()
            return chunk, len(self.rx_buf) > 0, False

    def resize(self, cols: int, rows: int) -> None:
        if self.master_fd is not None:
            _set_pty_winsize(self.master_fd, rows, cols)
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGWINCH)
            except OSError:
                pass

    def close_pty(self) -> None:
        self.reader_stop.set()
        self.rx_space.set()
        if self.proc is not None:
            if self.proc.poll() is None:
                try:
                    os.killpg(os.getpgid(self.proc.pid), signal.SIGHUP)
                except OSError:
                    pass
                try:
                    self.proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
                    except OSError:
                        pass
            self.proc = None
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None
        if self.reader_thread is not None:
            self.reader_thread.join(timeout=1.0)
            self.reader_thread = None
        self.eof = True


class CpnetTermService:
    """Handles DRI FMT=0x80/0x81 CP/NET-TERM v1.0 remote shell RPCs."""

    def __init__(
        self,
        enabled: bool = False,
        server_id: int = 0x00,
        allowed_user: Optional[str] = None,
        auth_file: Optional[str] = None,
        auth_verifier: Optional[Callable[[str, str], bool]] = None,
        shell_cmd: Optional[list[str]] = None,
        cwd: Optional[str] = None,
        fail_delay_s: float = 1.5,
        lockout_s: float = 30.0,
        max_failures: int = 3,
        allow_ext_auth: bool = False,
        allow_insecure_auth: bool = False,
        psk: Optional[bytes] = None,
        psk_file: Optional[str] = None,
        host_id_file: Optional[str] = None,
        hist_file: Optional[str] = None,
    ) -> None:
        self.enabled = enabled
        self.allow_ext_auth = allow_ext_auth
        self.allow_insecure_auth = allow_insecure_auth
        self.server_id = server_id & 0xFF
        self.allowed_user = allowed_user or getpass.getuser()
        self.auth_file = auth_file
        self._auth_verifier = auth_verifier
        self._shell_cmd = shell_cmd
        self._cwd = cwd
        self._hist_file = hist_file
        self._fail_delay_s = fail_delay_s
        self._lockout_s = lockout_s
        self._max_failures = max_failures
        if psk is not None:
            if len(psk) != 32:
                raise ValueError("PSK must be exactly 32 bytes")
            self.psk: Optional[bytes] = psk
        elif psk_file:
            self.psk = load_strict_secret_file(psk_file, expected_len=32)
        else:
            self.psk = None
        self.host_fp = load_or_create_host_fp(host_id_file)

        self._sessions: Dict[int, _TermSession] = {}
        self._fail_counts: Dict[int, int] = {}
        self._lock_until: Dict[int, float] = {}
        self._next_sess_id = 1

    def close_all(self) -> None:
        """Terminates all active PTY sessions cleanly."""
        for sess in list(self._sessions.values()):
            sess.close_pty()
        self._sessions.clear()

    def crypto_caps_bits(self) -> int:
        """Returns CP/NET-SEC v2.0 capability bits advertised on PROBE."""
        bits = CAP_CRYPTO_V2
        if not self.allow_insecure_auth:
            bits |= CAP_CRYPTO_REQ
        if self.psk is not None:
            bits |= CAP_PSK_REQ
        return bits

    def _caps_byte(self) -> int:
        if not self.enabled:
            return 0
        caps = CAP_ENABLED | self.crypto_caps_bits()
        if self.auth_file:
            caps |= CAP_AUTH_FILE
        elif pam_available() or self._auth_verifier is not None:
            caps |= CAP_PAM
        return caps

    def get_crypto_session(self, sid: int) -> Optional[CryptoSession]:
        """Returns active CryptoSession for sid if keyex completed."""
        sess = self._sessions.get(sid)
        if sess is None:
            return None
        return sess.crypto

    def open_secure_packet(
        self, sid: int, did: int, wire_payload: bytes
    ) -> Optional[Tuple[CryptoSession, int, bytes]]:
        """Authenticates and decrypts an incoming FMT=0x82 request."""
        sess = self._sessions.get(sid)
        if sess is None or sess.crypto is None:
            return None
        opened = sess.crypto.open(True, did, sid, wire_payload)
        if opened is None:
            return None
        inner_fnc, inner_payload = opened
        return sess.crypto, inner_fnc, inner_payload

    def is_authenticated(self, sid: int, sess_id: int) -> bool:
        """Returns True iff (sid, sess_id) holds a valid authenticated token."""
        sess = self._sessions.get(sid)
        if sess is None:
            return False
        if not sess.authenticated or sess.session_id != sess_id:
            return False
        sess.last_active = time.monotonic()
        return True

    def verify_session_token(
        self,
        sid: int,
        sess_id: int,
        token: bytes,
        ttl: float,
        cpm_ticks: int = 0,
    ) -> bool:
        """Validates cached CP/M volatile token, idle TTL, and boot timer."""
        if ttl <= 0 or len(token) != 8:
            return False
        sess = self._sessions.get(sid)
        if sess is None or not sess.authenticated or sess.session_id != sess_id:
            return False
        if not hmac.compare_digest(sess.token, token):
            return False
        now = time.monotonic()
        if (now - sess.last_active) > ttl:
            self.revoke_session(sid, sess_id)
            return False
        if cpm_ticks > 0:
            if (sess.last_cpm_ticks is not None
                    and cpm_ticks < sess.last_cpm_ticks):
                print(
                    f"[*] [CP/NET-GIT] CP/M reboot detected (ticks "
                    f"{cpm_ticks} < {sess.last_cpm_ticks}); revoking "
                    f"sess={sess_id}.",
                    flush=True,
                )
                self.revoke_session(sid, sess_id)
                return False
            sess.last_cpm_ticks = cpm_ticks
        sess.last_active = now
        return True

    def bind_cpm_ticks(
        self,
        sid: int,
        sess_id: int,
        token: bytes,
        cpm_ticks: int,
    ) -> bool:
        """Records initial CP/M 50Hz boot tick counter on an active session."""
        if len(token) != 8:
            return False
        sess = self._sessions.get(sid)
        if sess is None or not sess.authenticated or sess.session_id != sess_id:
            return False
        if not hmac.compare_digest(sess.token, token):
            return False
        if cpm_ticks > 0:
            sess.last_cpm_ticks = cpm_ticks
        sess.last_active = time.monotonic()
        return True

    def revoke_session(
        self,
        sid: int,
        sess_id: int,
        token: Optional[bytes] = None,
    ) -> bool:
        """Revokes and closes the active session for (sid, sess_id)."""
        sess = self._sessions.get(sid)
        if sess is None or sess.session_id != sess_id:
            return False
        if token is not None:
            if len(token) != 8 or not hmac.compare_digest(sess.token, token):
                return False
        sess.close_pty()
        self._sessions.pop(sid, None)
        return True

    def handle_payload(
        self,
        sid: int,
        fnc: int,
        payload: bytes,
        encrypted: bool = False,
    ) -> bytes:
        """Processes a FMT=0x80/0x82 terminal request and returns response."""
        if fnc == FNC_TERM_PROBE:
            return bytes([
                TERM_OK, ord("T"), ord("M"), 0x01, 0x00, self._caps_byte()
            ])

        if fnc == FNC_SEC_KEYEX:
            if not (self.enabled or self.allow_ext_auth):
                return bytes([TERM_ERR_DISABLED])
            return self._handle_sec_keyex(sid, payload)

        if fnc in (FNC_TERM_CHALLENGE, FNC_TERM_AUTH):
            if not (self.enabled or self.allow_ext_auth):
                return bytes([TERM_ERR_DISABLED])
            if fnc == FNC_TERM_CHALLENGE:
                if not self.allow_insecure_auth:
                    print(
                        f"[-] [CP/NET-SEC] Rejected legacy unencrypted "
                        f"FNC_TERM_CHALLENGE from sid=0x{sid:02X} "
                        f"(upgrade client GIT.COM/GIT.PRL/TERM.PRL to v2.0).",
                        flush=True,
                    )
                    return bytes([TERM_ERR_AUTH, 0])
                return self._handle_challenge(sid)
            return self._handle_auth(sid, payload, encrypted=encrypted)

        if not self.enabled:
            return bytes([TERM_ERR_DISABLED])
        if not encrypted and not self.allow_insecure_auth:
            # Allow opt-in unencrypted terminal I/O ONLY if authorized inside
            # encrypted FNC_TERM_OPEN for this exact authenticated session.
            allow_fast = False
            if fnc in (FNC_TERM_IO, FNC_TERM_RESIZE, FNC_TERM_CLOSE):
                sess = self._get_authed_session(sid, payload)
                if sess is not None and sess.fast_plain_io:
                    allow_fast = True
            if not allow_fast:
                print(
                    f"[-] [CP/NET-SEC] Rejected unencrypted TERM RPC "
                    f"0x{fnc:02X} from sid=0x{sid:02X} "
                    f"(CP/NET-SEC v2.0 encryption required).",
                    flush=True,
                )
                return bytes([TERM_ERR_AUTH])

        if fnc == FNC_TERM_OPEN:
            return self._handle_open(sid, payload, encrypted=encrypted)
        if fnc == FNC_TERM_IO:
            return self._handle_io(sid, payload)
        if fnc == FNC_TERM_RESIZE:
            return self._handle_resize(sid, payload)
        if fnc == FNC_TERM_CLOSE:
            return self._handle_close(sid, payload, encrypted=encrypted)
        return bytes([TERM_ERR_GENERAL])

    def _check_lockout(self, sid: int) -> int:
        until = self._lock_until.get(sid, 0.0)
        rem = until - time.monotonic()
        if rem > 0:
            return max(1, min(255, int(rem + 0.99)))
        return 0

    def _verify_credentials(self, username: str, password: str) -> bool:
        if not username or username == "root":
            return False
        if username != self.allowed_user:
            return False
        try:
            if pwd.getpwnam(username).pw_uid == 0:
                return False
        except KeyError:
            if self._auth_verifier is None and not self.auth_file:
                return False

        if self._auth_verifier is not None:
            return bool(self._auth_verifier(username, password))
        if self.auth_file:
            return verify_auth_file(self.auth_file, username, password)
        return verify_pam_password(username, password)

    def _handle_sec_keyex(self, sid: int, payload: bytes) -> bytes:
        """Handles FNC_SEC_KEYEX (0x17) ephemeral X25519 key agreement."""
        rem = self._check_lockout(sid)
        if rem > 0:
            return bytes([TERM_ERR_LOCKED, rem])
        if len(payload) < 51 or payload[0] != 0 or payload[1] != SEC_PROTO_VER:
            return bytes([TERM_ERR_AUTH, 0])
        cli_pub = payload[3:35]
        cli_nonce = payload[35:51]
        srv_priv, srv_pub = x25519_keypair()
        ss = x25519_shared_secret(srv_priv, cli_pub)
        if ss is None:
            return bytes([TERM_ERR_AUTH, 0])

        old = self._sessions.pop(sid, None)
        if old is not None:
            old.close_pty()

        sess_id = self._next_sess_id
        self._next_sess_id = (self._next_sess_id % 250) + 1
        srv_nonce = os.urandom(16)
        transcript = compute_transcript(
            cli_pub, srv_pub, cli_nonce, srv_nonce,
            self.host_fp, sid, sess_id,
        )
        k_sess = derive_session_master(ss, transcript, psk=self.psk)
        crypto = CryptoSession.from_master(sess_id, k_sess, self.host_fp)
        srv_proof = compute_srv_proof(crypto.k_mac_s2c, transcript)

        srv_flags = 0x01 if self.psk is not None else 0x00
        sha_ent = (
            get_auth_file_sha256_entry(self.auth_file, self.allowed_user)
            if self.auth_file
            else None
        )
        if sha_ent is not None:
            srv_flags |= 0x02
            user_salt = sha_ent[0]
        else:
            user_salt = os.urandom(16)

        self._sessions[sid] = _TermSession(
            sid=sid, session_id=sess_id, nonce=srv_nonce, crypto=crypto
        )
        print(
            f"[+] [CP/NET-SEC] X25519 keyex OK (sid=0x{sid:02X}, "
            f"sess={sess_id}, fp={format_host_fp(self.host_fp)}).",
            flush=True,
        )
        return (
            bytes([TERM_OK, sess_id, srv_flags])
            + srv_pub
            + srv_nonce
            + self.host_fp
            + srv_proof
            + user_salt
        )

    def _handle_challenge(self, sid: int) -> bytes:
        rem = self._check_lockout(sid)
        if rem > 0:
            return bytes([TERM_ERR_LOCKED, rem])

        # Clean up any prior session for this client SID
        old = self._sessions.pop(sid, None)
        if old is not None:
            old.close_pty()

        sess_id = self._next_sess_id
        self._next_sess_id = (self._next_sess_id % 250) + 1
        nonce = os.urandom(16)
        self._sessions[sid] = _TermSession(
            sid=sid, session_id=sess_id, nonce=nonce
        )
        return bytes([TERM_OK, sess_id]) + nonce

    def _handle_auth(
        self, sid: int, payload: bytes, encrypted: bool = False
    ) -> bytes:
        rem = self._check_lockout(sid)
        if rem > 0:
            return bytes([TERM_ERR_LOCKED, rem])

        if len(payload) < 4:
            return bytes([TERM_ERR_AUTH, 0])
        sess_id = payload[0]
        mode = payload[1]
        ulen = payload[2]
        if len(payload) < 4 + ulen:
            return bytes([TERM_ERR_AUTH, 0])
        user = payload[3:3 + ulen].decode("utf-8", errors="ignore")
        clen = payload[3 + ulen]
        cred = payload[4 + ulen:4 + ulen + clen]

        sess = self._sessions.get(sid)
        if sess is None or sess.session_id != sess_id:
            return bytes([TERM_ERR_SESSION, 0])

        ok = False
        if mode == AUTH_MODE_ENC_PASS:
            if encrypted and sess.crypto is not None:
                password = cred.decode("utf-8", errors="ignore")
                ok = self._verify_credentials(user, password)
        elif mode == AUTH_MODE_SHA256_CHAL:
            if (
                (encrypted or self.allow_insecure_auth)
                and self.auth_file
                and user == self.allowed_user
                and user != "root"
                and len(cred) == 32
            ):
                sha_ent = get_auth_file_sha256_entry(self.auth_file, user)
                if sha_ent is not None:
                    exp = hmac_sha256(
                        sha_ent[1],
                        sess.nonce + bytes([sid & 0xFF, sess_id & 0xFF]),
                    )
                    ok = hmac.compare_digest(cred, exp)
        elif mode == AUTH_MODE_WHITENED_PASS:
            if self.allow_insecure_auth:
                password = dewhiten_password(cred, sess.nonce)
                ok = self._verify_credentials(user, password)
            else:
                print(
                    f"[-] [CP/NET-SEC] Rejected legacy whitened auth "
                    f"(mode=0x01) from sid=0x{sid:02X} "
                    f"(upgrade client to v2.0).",
                    flush=True,
                )

        if ok:
            sess.authenticated = True
            sess.username = user
            sess.token = os.urandom(8)
            sess.last_cpm_ticks = None
            sess.last_active = time.monotonic()
            self._fail_counts[sid] = 0
            self._lock_until.pop(sid, None)
            print(f"[+] [CP/NET-TERM] Authenticated user '{user}' "
                  f"(sid=0x{sid:02X}, sess={sess_id}).", flush=True)
            return bytes([TERM_OK, 0]) + sess.token

        fails = self._fail_counts.get(sid, 0) + 1
        self._fail_counts[sid] = fails
        if self._fail_delay_s > 0:
            time.sleep(self._fail_delay_s)
        if fails >= self._max_failures:
            self._lock_until[sid] = time.monotonic() + self._lockout_s
            self._fail_counts[sid] = 0
            lock_sec = max(1, min(255, int(self._lockout_s)))
            print(f"[-] [CP/NET-TERM] Auth locked for sid=0x{sid:02X} "
                  f"({lock_sec}s).", flush=True)
            return bytes([TERM_ERR_LOCKED, lock_sec])
        return bytes([TERM_ERR_AUTH, 0])

    def _get_authed_session(
        self, sid: int, payload: bytes
    ) -> Optional[_TermSession]:
        if not payload:
            return None
        sess = self._sessions.get(sid)
        if sess is None or not sess.authenticated:
            return None
        if sess.session_id != payload[0]:
            return None
        sess.last_active = time.monotonic()
        return sess

    def _handle_open(
        self, sid: int, payload: bytes, encrypted: bool = False
    ) -> bytes:
        sess = self._get_authed_session(sid, payload)
        if sess is None or len(payload) < 4:
            return bytes([TERM_ERR_SESSION])
        cols = payload[1]
        rows = payload[2]
        tlen = payload[3]
        term_name = payload[4:4 + tlen].decode("ascii", errors="ignore")
        if not term_name:
            term_name = "vt100"
        ext_idx = 4 + tlen
        open_flags = payload[ext_idx] if len(payload) > ext_idx else 0
        req_max = (
            payload[ext_idx + 1]
            if len(payload) > ext_idx + 1
            else MAX_RX_CHUNK
        )
        sess.rle_enabled = bool(open_flags & OPEN_FLAG_RLE)
        sess.fast_plain_io = bool(
            (open_flags & OPEN_FLAG_FAST_IO) and encrypted
        )
        sess.max_rx_chunk = max(32, min(MAX_RX_HBIOS, req_max))
        ok = sess.start_pty(
            cols=cols,
            rows=rows,
            term_name=term_name,
            shell_cmd=self._shell_cmd,
            cwd=self._cwd,
            hist_file=self._hist_file,
        )
        if not ok:
            return bytes([TERM_ERR_GENERAL])
        io_mode = "fast-plain" if sess.fast_plain_io else "enc"
        print(
            f"[+] [CP/NET-TERM] Opened PTY ({cols}x{rows}, {term_name}, "
            f"rle={int(sess.rle_enabled)}, rx={sess.max_rx_chunk}, "
            f"io={io_mode}) for '{sess.username}'.",
            flush=True,
        )
        return bytes([TERM_OK])

    def _handle_io(self, sid: int, payload: bytes) -> bytes:
        sess = self._get_authed_session(sid, payload)
        if sess is None or len(payload) < 2:
            return bytes([TERM_ERR_SESSION, 0, 0])
        tx_len = payload[1]
        tx_bytes = payload[2:2 + tx_len]
        if tx_bytes:
            sess.write_input(tx_bytes)
            sess.wait_for_output()

        rx_chunk, more, is_rle = sess.read_chunk_rle(sess.max_rx_chunk)
        flags = 0
        if more:
            flags |= FLAG_MORE_DATA
        if sess.eof and not rx_chunk and not more:
            flags |= FLAG_SHELL_EOF
        if is_rle:
            flags |= FLAG_RX_RLE
        return bytes([TERM_OK, flags, len(rx_chunk)]) + rx_chunk

    def _handle_resize(self, sid: int, payload: bytes) -> bytes:
        sess = self._get_authed_session(sid, payload)
        if sess is None or len(payload) < 3:
            return bytes([TERM_ERR_SESSION])
        sess.resize(cols=payload[1], rows=payload[2])
        return bytes([TERM_OK])

    def _handle_close(
        self, sid: int, payload: bytes, encrypted: bool = False
    ) -> bytes:
        keep_crypto = (
            encrypted
            and len(payload) >= 2
            and bool(payload[1] & CLOSE_FLAG_KEEP_CRYPTO)
        )
        if keep_crypto:
            sess = self._sessions.get(sid)
            if sess is not None and sess.session_id == payload[0]:
                sess.close_pty()
                sess.authenticated = False
                sess.username = ""
                sess.token = b""
                sess.fast_plain_io = False
                sess.last_active = time.monotonic()
                print(
                    f"[+] [CP/NET-TERM] Closed PTY for session "
                    f"{sess.session_id} (crypto kept).",
                    flush=True,
                )
            return bytes([TERM_OK])
        sess = self._sessions.pop(sid, None)
        if sess is not None:
            sess.close_pty()
            print(f"[+] [CP/NET-TERM] Closed session {sess.session_id}.",
                  flush=True)
        return bytes([TERM_OK])
