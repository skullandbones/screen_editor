#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: CP/NET-SEC v2.0 Authenticated Encryption.

Exercises end-to-end X25519 + ChaCha20 + HMAC-SHA256 (FMT=0x82/0x83) with
mandatory PSK mixing, persistent TOFU Host ID fingerprints, scrypt 0600
auth, and zero plaintext fallback on physical RC2014 Z80/Z180 silicon
(Drive J:, Port A :7001, Port B :7002, APC PDU Outlet 1):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, TERM.PRL (16KB), GIT.PRL (32KB), GIT.COM, PLUGIN.CFG,
          SECFILE.ORG, CPNET.ORG (valid 64-hex PSK), and BADPSK.ORG.
  Step 2: Negative PSK enforcement & encrypted GIT.COM CLI lifecycle on
          real Z80 silicon: missing CPNET.KEY rejection, wrong-PSK server
          key-confirmation (srv_proof) rejection, valid CPNET.KEY X25519
          keyex + exact TOFU Host ID display + encrypted AUTH_MODE_ENC_PASS
          (0x03) GIT INIT/ADD/COMMIT/LOG, volatile 0xCFC0 'GIT2' session
          resume (zero X25519 / zero password), and encrypted GIT LOGOUT
          cache wipe.
  Step 3: SE.COM + TERM.PRL (16KB Far RAM): verify Free KB baseline,
          open SECFILE.TXT, launch TERM.PRL -> X25519 + PSK keyex -> verify
          exact Host ID in Remote BASH Shell Login modal -> 3 ms UART jitter
          Up/Down/PgDn hygiene -> encrypted BASH echo ('TERM_SEC_V2_RC2014')
          -> Ctrl+] menu -> [Q] clean return -> TERM Config & About 3 ms
          jitter arrow hygiene.
  Step 4: SE.COM + GIT.PRL (32KB Far RAM): launch GIT.PRL -> X25519 + PSK
          keyex -> verify exact Host ID in CP/NET-GIT Login modal -> 3 ms
          UART jitter Up/Down/PgDn hygiene (must NOT abort login or leak
          into SECFILE.TXT) -> encrypted login -> verify 'On branch' &
          'SecV2 commit' -> clean exit -> verify constant Free KB -> J>.
  Step 5: Physical Port B wiretap confidentiality audit (zero plaintext
          password, payload, commit message, or BASH echo on wire; active
          FMT=0x82/0x83 frames), host repo SHA-256 verification, and Port A
          XMODEM-CRC deterministic SHA-256 verification of SECFILE.TXT.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_crypto import format_host_fp
from tests.hil.cpnet_deployer import CpnetDeployer
from tests.hil.cpnet_server import CpnetSerialServer, SerialDriverTransport
from tests.hil.cpnet_term import create_auth_file_entry
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.test_tier4_storage import receive_file_xmodem
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")
LINE1_LOADED_RE = re.compile(rb"Line\s+1/\d+")

SECRET_USER = "alice"
SECRET_PASS = "SecV2Soak9!"
SECRET_MARKER = b"SECRET_V2_PAYLOAD"
TERM_MARKER = b"TERM_SEC_V2_RC2014"
COMMIT_MSG = b"SECV2 COMMIT"

VALID_PSK_HEX = (
    "0123456789abcdef0123456789abcdef"
    "fedcba9876543210fedcba9876543210"
)
WRONG_PSK_HEX = (
    "ffffffffffffffffffffffffffffffff"
    "00000000000000000000000000000000"
)

SECFILE_BYTES = (
    b"; CP/NET-SEC v2.0 RC2014 HIL FIXTURE\r\n"
    b"; TOKEN: SECRET_V2_PAYLOAD\r\n"
    b"\tORG\t0100H\r\n"
    b"\tRET\r\n"
)


class WiretapSerialTransport(SerialDriverTransport):
    """SerialDriverTransport recording raw Port B C2S/S2C bytes for audit."""

    def __init__(self, driver: SerialDriver, stop_evt: threading.Event):
        super().__init__(driver, stop_evt=stop_evt)
        self._lock = threading.Lock()
        self.c2s = bytearray()
        self.s2c = bytearray()

    def reset_wiretap(self) -> None:
        with self._lock:
            self.c2s.clear()
            self.s2c.clear()

    def snapshot(self) -> tuple:
        with self._lock:
            return bytes(self.c2s), bytes(self.s2c)

    def read_exact(self, size: int, timeout: float):
        data = super().read_exact(size, timeout)
        if data:
            with self._lock:
                self.c2s.extend(data)
        return data

    def write_all(self, data: bytes) -> None:
        if data:
            with self._lock:
                self.s2c.extend(data)
        super().write_all(data)


def strip_ansi(data: bytes) -> bytes:
    """Strip ANSI CSI escape sequences for plain-text assertions."""
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
    """Pace keystrokes to physical Z80 UART without overrunning buffers."""
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


def send_jitter_seq(
    drv: SerialDriver, seq: bytes, jitter: float = 0.003
) -> None:
    """Transmit multi-byte ANSI CSI/SS3 sequence with 3 ms inter-byte jitter."""
    for byte in seq:
        drv.write(bytes([byte]))
        time.sleep(jitter)


def drain_until_quiet(
    drv: SerialDriver, quiet: float = 0.6, max_wait: float = 10.0
) -> bytes:
    """Drain Port A until no bytes arrive for `quiet` seconds."""
    buf = b""
    now = time.monotonic()
    last_rx = now
    deadline = now + max_wait
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            buf += chunk
            last_rx = time.monotonic()
        else:
            if (time.monotonic() - last_rx) >= quiet:
                break
            time.sleep(0.03)
    return buf


def read_plain_until(
    drv: SerialDriver, marker: bytes, timeout: float = 25.0
) -> tuple:
    """Read Port A until ANSI-stripped marker appears or timeout expires."""
    raw = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            if marker in strip_ansi(raw):
                time.sleep(0.15)
                raw += drv.drain(0.2)
                return raw, strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return raw, strip_ansi(raw), (marker in strip_ansi(raw))


def read_plain_until_re(
    drv: SerialDriver, pattern, timeout: float = 55.0
) -> tuple:
    """Read Port A until regex matches ANSI-stripped output or timeout."""
    raw = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            if pattern.search(strip_ansi(raw)):
                time.sleep(0.15)
                raw += drv.drain(0.2)
                return raw, strip_ansi(raw), True
        else:
            time.sleep(0.03)
    plain = strip_ansi(raw)
    return raw, plain, bool(pattern.search(plain))


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, timeout: float = 35.0
) -> tuple:
    """Execute a CP/M CCP command on Drive J: and wait for J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.025)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def run_git_cmd_sec(
    drv: SerialDriver,
    cmd: str,
    username: str,
    password: str,
    timeout: float = 120.0,
) -> tuple:
    """Run GIT.COM command, answering encrypted auth prompts if shown."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.025)
    raw = b""
    deadline = time.monotonic() + timeout
    sent_user = False
    sent_pass = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            if not sent_user and b"Git user:" in plain:
                sent_user = True
                time.sleep(0.2)
                send_slow(drv, f"{username}\r".encode("ascii"), delay=0.03)
            elif not sent_pass and b"Password:" in plain:
                sent_pass = True
                time.sleep(0.2)
                send_slow(drv, f"{password}\r".encode("ascii"), delay=0.03)
            if b"\nJ>" in plain or plain.rstrip().endswith(b"J>"):
                time.sleep(0.15)
                raw += drv.drain(0.2)
                return strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return strip_ansi(raw), False


def launch_plugin_slot(
    drv: SerialDriver, digit: bytes, action_key: bytes = b"\r"
) -> tuple:
    """Open Ctrl+P popup, select slot digit ('0'..'1'), trigger action."""
    p_cp = b""
    ok = False
    for _ in range(2):
        drv.drain(0.25)
        drv.write(b"\x10")
        _, p_cp, ok = read_plain_until(drv, b"GIT", timeout=12.0)
        if ok:
            break
        drv.drain(0.5)
    if not ok:
        return p_cp, False
    drv.drain(0.15)
    drv.write(digit)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(action_key)
    return p_cp, True


def open_file_from_splash(
    drv: SerialDriver, filename: str, timeout: float = 40.0
) -> tuple:
    """Open a file from SE.COM Splash Screen via 'o' Tier 1 browser."""
    drv.drain(0.2)
    drv.write(b"o")
    _, p_op, ok = read_plain_until(
        drv, b"Enter filename to open:", timeout=20.0
    )
    if not ok:
        return p_op, False
    drv.drain(0.15)
    send_slow(drv, f"{filename}\r".encode("ascii"), delay=0.03)
    raw_ed, _, ok = read_plain_until_re(drv, LINE1_LOADED_RE, timeout=timeout)
    raw_ed += drain_until_quiet(drv, quiet=0.8, max_wait=10.0)
    p_ed = strip_ansi(raw_ed)
    if not ok or filename.encode("ascii") not in p_ed:
        return p_ed, False
    return p_ed, True


def run_single_cycle(
    drv: SerialDriver,
    wiretap: WiretapSerialTransport,
    git_root: str,
    expected_fp: str,
    cycle_num: int,
    baseline_free_kb: list,
) -> tuple:
    """Execute Steps 2..5 on physical RC2014 hardware."""
    tag = f"[Cycle {cycle_num}]"
    fp_bytes = expected_fp.encode("ascii")
    pw_bytes = SECRET_PASS.encode("ascii")

    # Reset host repo & wiretap before each cycle
    repo_dir = os.path.join(git_root, "SECREPO")
    if os.path.isdir(repo_dir):
        shutil.rmtree(repo_dir)
    wiretap.reset_wiretap()

    # ------------------------------------------------------------------
    # Step 2: PSK rejection (missing & wrong), then valid X25519 + PSK
    #         GIT.COM lifecycle, 0xCFC0 resume, and encrypted LOGOUT
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Testing missing/wrong PSK rejection, X25519 "
          "+ PSK GIT.COM INIT/ADD/COMMIT/LOG, 0xCFC0 resume & LOGOUT...",
          flush=True)
    for cmd in (
        "USER 0",
        "GIT LOGOUT",
        "ERA .GIT",
        "ERA CPNET.KEY",
        "ERA SECFILE.TXT",
        "A:PIP SECFILE.TXT=SECFILE.ORG",
    ):
        out_c, ok_c = send_cpm_cmd(drv, cmd, timeout=25.0)
        if not ok_c:
            return False, (
                f"Step 2: Reset '{cmd}' timed out. "
                f"Buffer: {repr(out_c[-250:])}"
            )

    # 2a. Missing CPNET.KEY must be rejected cleanly
    out_np, ok_np = send_cpm_cmd(drv, "GIT INIT SECREPO", timeout=35.0)
    if not ok_np or b"Host requires PSK" not in out_np:
        return False, (
            f"Step 2: Missing PSK rejection failed! "
            f"Buffer: {repr(out_np[-300:])}"
        )

    # 2b. Wrong PSK must fail srv_proof verification (zero creds sent)
    out_cp, ok_cp = send_cpm_cmd(
        drv, "A:PIP CPNET.KEY=BADPSK.ORG", timeout=25.0
    )
    if not ok_cp:
        return False, (
            f"Step 2: Staging BADPSK.ORG failed. "
            f"Buffer: {repr(out_cp[-250:])}"
        )
    t_bad = time.monotonic()
    out_wp, ok_wp = send_cpm_cmd(drv, "GIT INIT SECREPO", timeout=300.0)
    dt_bad = time.monotonic() - t_bad
    if (not ok_wp
            or b"Host key verification failed" not in out_wp
            or b"Git user:" in out_wp):
        return False, (
            f"Step 2: Wrong PSK srv_proof rejection failed! "
            f"Buffer: {repr(out_wp[-350:])}"
        )

    # 2c. Install valid CPNET.KEY -> enable full FMT=0x82 -> X25519 + PSK
    for cmd in ("ERA CPNET.KEY", "A:PIP CPNET.KEY=CPNET.ORG",
                "GIT ENCRYPT ON"):
        out_c, ok_c = send_cpm_cmd(drv, cmd, timeout=25.0)
        if not ok_c:
            return False, (
                f"Step 2: Setup cmd '{cmd}' failed. "
                f"Buffer: {repr(out_c[-250:])}"
            )

    t_kex = time.monotonic()
    out_in, ok_in = run_git_cmd_sec(
        drv, "GIT INIT SECREPO", SECRET_USER, SECRET_PASS, timeout=300.0
    )
    dt_kex = time.monotonic() - t_kex
    if (not ok_in
            or fp_bytes not in out_in
            or pw_bytes in out_in
            or b"Repository initialized" not in out_in):
        return False, (
            f"Step 2: Encrypted GIT INIT failed (fp={expected_fp}). "
            f"Buffer: {repr(out_in[-350:])}"
        )

    # 2d. Encrypted 0xCFC0 'GIT2' session resume: ADD + COMMIT + LOG
    t_res = time.monotonic()
    out_ad, ok_ad = run_git_cmd_sec(
        drv, "GIT ADD SECFILE.TXT", SECRET_USER, SECRET_PASS, timeout=45.0
    )
    dt_res = time.monotonic() - t_res
    if (not ok_ad
            or b"Git user:" in out_ad
            or b"Securing link" in out_ad):
        return False, (
            f"Step 2: GIT ADD did not resume 0xCFC0 cache! "
            f"Buffer: {repr(out_ad[-300:])}"
        )

    out_cm, ok_cm = run_git_cmd_sec(
        drv, 'GIT COMMIT -m "SECV2 COMMIT"',
        SECRET_USER, SECRET_PASS, timeout=45.0,
    )
    if (not ok_cm
            or b"Git user:" in out_cm
            or b"Securing link" in out_cm
            or COMMIT_MSG not in out_cm):
        return False, (
            f"Step 2: Encrypted GIT COMMIT failed. "
            f"Buffer: {repr(out_cm[-350:])}"
        )

    out_lg, ok_lg = run_git_cmd_sec(
        drv, "GIT LOG", SECRET_USER, SECRET_PASS, timeout=45.0
    )
    if (not ok_lg
            or b"Git user:" in out_lg
            or COMMIT_MSG not in out_lg):
        return False, (
            f"Step 2: Encrypted GIT LOG failed. "
            f"Buffer: {repr(out_lg[-350:])}"
        )

    # 2e. Encrypted GIT LOGOUT revokes session & wipes 0xCFC0 cache
    out_lo1, ok_lo1 = send_cpm_cmd(drv, "GIT LOGOUT", timeout=30.0)
    if not ok_lo1 or b"logged out" not in out_lo1.lower():
        return False, (
            f"Step 2: Encrypted GIT LOGOUT failed. "
            f"Buffer: {repr(out_lo1[-250:])}"
        )
    out_lo2, ok_lo2 = send_cpm_cmd(drv, "GIT LOGOUT", timeout=20.0)
    if not ok_lo2 or b"No active" not in out_lo2:
        return False, (
            f"Step 2: 0xCFC0 cache not wiped after GIT LOGOUT! "
            f"Buffer: {repr(out_lo2[-250:])}"
        )
    print(f"[+] Step 2: {tag} PSK reject ({dt_bad:.1f}s), X25519+PSK INIT "
          f"({dt_kex:.1f}s, ID={expected_fp}), 0xCFC0 resume ({dt_res:.1f}s) "
          "& LOGOUT passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 3: SE.COM + TERM.PRL (16KB) X25519 + PSK + TOFU + BASH PTY
    #         + 3 ms UART jitter hygiene (Login, Config, About)
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Launching SE.COM + TERM.PRL (16KB) X25519 + "
          "PSK + encrypted BASH PTY & 3 ms jitter modal hygiene...",
          flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=30.0)
    if not ok or b"80x24" not in p_sp:
        return False, (
            f"Step 3: SE.COM Splash failed. Buffer: {repr(p_sp[-300:])}"
        )
    m_free = FREE_KB_RE.search(p_sp)
    if not m_free:
        return False, (
            f"Step 3: Splash missing Free KB. Buffer: {repr(p_sp[-250:])}"
        )
    free_kb = int(m_free.group(1))
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        return False, (
            f"Step 3: Free KB drift: {free_kb} vs {baseline_free_kb[0]}"
        )

    p_sf, ok = open_file_from_splash(drv, "SECFILE.TXT")
    if not ok or SECRET_MARKER not in p_sf:
        return False, (
            f"Step 3: Open SECFILE.TXT failed. Buffer: {repr(p_sf[-300:])}"
        )

    # Launch TERM.PRL (Slot 0) -> X25519 + PSK -> Login modal
    p_cp0, ok = launch_plugin_slot(drv, b"0", b"\r")
    if not ok:
        return False, (
            f"Step 3: Ctrl+P TERM launch failed. Buffer: {repr(p_cp0[-250:])}"
        )
    _, p_tm, ok = read_plain_until(drv, b"[Enter]=Login", timeout=300.0)
    if (not ok
            or b"Remote BASH Shell Login" not in p_tm
            or fp_bytes not in p_tm):
        return False, (
            f"Step 3: TERM.PRL X25519/Host ID modal failed. "
            f"Buffer: {repr(p_tm[-350:])}"
        )

    # 3 ms jitter arrows/PgDn inside TERM Login modal MUST NOT abort/leak!
    for seq, label in (
        (b"\x1b[A", "Up"),
        (b"\x1b[B", "Down"),
        (b"\x1b[6~", "PgDn"),
    ):
        drv.drain(0.15)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.35)
        p_th = strip_ansi(drv.drain(0.3))
        if b"^K: Editor keys" in p_th or b"SECFILE.TXT*" in p_th:
            return False, (
                f"Step 3: TERM Login aborted on 3 ms jitter {label}! "
                f"Buffer: {repr(p_th[-250:])}"
            )

    # Authenticate over FMT=0x82 and execute encrypted BASH command
    drv.drain(0.15)
    send_slow(
        drv,
        f"{SECRET_USER}\t{SECRET_PASS}\r".encode("ascii"),
        delay=0.03,
    )
    time.sleep(1.5)
    drv.drain(0.5)
    send_slow(drv, b"echo TERM_SEC_V2_RC2014\r", delay=0.03)
    _, p_sh, ok = read_plain_until(drv, TERM_MARKER, timeout=30.0)
    if not ok or TERM_MARKER not in p_sh:
        return False, (
            f"Step 3: Encrypted TERM.PRL BASH echo missing! "
            f"Buffer: {repr(p_sh[-350:])}"
        )

    drv.drain(0.15)
    drv.write(b"\x1d")
    _, p_mn, ok = read_plain_until(
        drv, b"Remote Terminal Menu", timeout=15.0
    )
    if not ok:
        return False, (
            f"Step 3: TERM Ctrl+] menu missing. Buffer: {repr(p_mn[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    _, p_rt, ok = read_plain_until(drv, b"Plugins for Editor", timeout=10.0)
    if ok:
        drv.drain(0.15)
        drv.write(b"\x1b")
        _, p_rt2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
        p_rt += p_rt2
    elif b"^K: Editor keys" in p_rt:
        ok = True
    else:
        _, p_rt2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
        p_rt += p_rt2
    if not ok or b"SECFILE.TXT*" in p_rt:
        return False, (
            f"Step 3: Return from TERM.PRL failed/dirty. "
            f"Buffer: {repr(p_rt[-250:])}"
        )

    # TERM.PRL Action 1 About ('0' -> 'a') 3 ms jitter Up Arrow hygiene
    p_cpa, ok = launch_plugin_slot(drv, b"0", b"a")
    if not ok:
        return False, (
            f"Step 3: Ctrl+P TERM About failed. Buffer: {repr(p_cpa[-250:])}"
        )
    _, p_ta, ok = read_plain_until(drv, b"About TERM.PRL", timeout=25.0)
    if not ok:
        return False, (
            f"Step 3: TERM About modal missing. Buffer: {repr(p_ta[-250:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.4)
    p_ah = strip_ansi(drv.drain(0.3))
    if b"[A" in p_ah or b"SECFILE.TXT*" in p_ah:
        return False, (
            f"Step 3: TERM About leaked '[A' on 3 ms jitter Up Arrow! "
            f"Buffer: {repr(p_ah[-250:])}"
        )
    if b"GIT" not in p_ah:
        drv.drain(0.15)
        drv.write(b"\r")
        read_plain_until(drv, b"GIT", timeout=15.0)
    # Dismiss Ctrl+P popup back to editor & confirm clean SECFILE.TXT
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_e3, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok or b"SECFILE.TXT*" in p_e3 or b"[A" in p_e3:
        return False, (
            f"Step 3: Editor dirtied after TERM About! "
            f"Buffer: {repr(p_e3[-300:])}"
        )
    print(f"[+] Step 3: {tag} TERM.PRL X25519+PSK BASH PTY, Free: {free_kb} KB"
          ", & About 3 ms jitter hygiene passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 4: SE.COM + GIT.PRL (32KB) X25519 + PSK + Login 3 ms Jitter
    #         Hygiene + Encrypted Git TUI + Free KB + Clean Exit
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Launching GIT.PRL (32KB) X25519 + PSK, "
          "testing Login 3 ms jitter hygiene & encrypted Git TUI...",
          flush=True)
    p_cp1, ok = launch_plugin_slot(drv, b"1", b"\r")
    if not ok:
        return False, (
            f"Step 4: Ctrl+P GIT.PRL launch failed. "
            f"Buffer: {repr(p_cp1[-250:])}"
        )
    _, p_gl, ok = read_plain_until(drv, b"[Enter]=Login", timeout=300.0)
    if (not ok
            or b"CP/NET-GIT Login" not in p_gl
            or fp_bytes not in p_gl):
        return False, (
            f"Step 4: GIT.PRL X25519/Host ID login modal failed. "
            f"Buffer: {repr(p_gl[-350:])}"
        )

    # 3 ms jitter arrows/PgDn inside GIT.PRL Login MUST NOT abort or leak!
    for seq, label in (
        (b"\x1b[A", "Up"),
        (b"\x1b[B", "Down"),
        (b"\x1b[6~", "PgDn"),
    ):
        drv.drain(0.15)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.35)
        p_gh = strip_ansi(drv.drain(0.3))
        if (b"^K: Editor keys" in p_gh
                or b"SECFILE.TXT*" in p_gh
                or b"[A" in p_gh
                or b"[B" in p_gh):
            return False, (
                f"Step 4: GIT.PRL Login aborted/leaked on 3 ms jitter "
                f"{label}! Buffer: {repr(p_gh[-300:])}"
            )

    # Log in over encrypted FMT=0x82 and verify encrypted Git TUI
    drv.drain(0.15)
    send_slow(
        drv,
        f"{SECRET_USER}\t{SECRET_PASS}\r".encode("ascii"),
        delay=0.03,
    )
    _, p_gt, ok = read_plain_until(drv, b"On branch", timeout=35.0)
    if not ok or b"On branch" not in p_gt:
        return False, (
            f"Step 4: GIT.PRL encrypted TUI status failed. "
            f"Buffer: {repr(p_gt[-350:])}"
        )

    # Check encrypted History ('log\r') inside GIT.PRL TUI
    drv.drain(0.15)
    send_slow(drv, b"log\r", delay=0.03)
    _, p_hi, ok = read_plain_until(drv, COMMIT_MSG, timeout=30.0)
    if not ok or COMMIT_MSG not in p_hi:
        return False, (
            f"Step 4: GIT.PRL encrypted History missing commit. "
            f"Buffer: {repr(p_hi[-350:])}"
        )

    # Exit GIT.PRL cleanly -> Editor (dismiss Ctrl+P if reopened) -> Splash
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_gr, ok = read_plain_until(drv, b"Plugins for Editor", timeout=10.0)
    if ok:
        drv.drain(0.15)
        drv.write(b"\x1b")
        _, p_gr2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
        p_gr += p_gr2
    elif b"^K: Editor keys" in p_gr:
        ok = True
    else:
        _, p_gr2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
        p_gr += p_gr2
    if not ok or b"SECFILE.TXT*" in p_gr:
        return False, (
            f"Step 4: Clean return from GIT.PRL failed/dirty. "
            f"Buffer: {repr(p_gr[-250:])}"
        )

    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    _, p_end, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        return False, (
            f"Step 4: Ctrl+W to Splash failed. Buffer: {repr(p_end[-250:])}"
        )

    # Plugin Manager ('p') -> TERM Config ('c') 3 ms jitter hygiene -> Splash
    drv.drain(0.2)
    drv.write(b"p")
    _, p_pm, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        return False, (
            f"Step 4: Plugin Manager failed. Buffer: {repr(p_pm[-250:])}"
        )
    drv.drain(0.2)
    drv.write(b"c")
    _, p_tc, ok = read_plain_until(
        drv, b"TERM.PRL Configuration", timeout=25.0
    )
    if not ok:
        return False, (
            f"Step 4: TERM Config modal missing. Buffer: {repr(p_tc[-250:])}"
        )
    for seq, label in ((b"\x1b[A", "Up"), (b"\x1b[6~", "PgDn")):
        drv.drain(0.15)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.35)
        p_ch = strip_ansi(drv.drain(0.3))
        if b"Plugin Manager" in p_ch:
            return False, (
                f"Step 4: TERM Config aborted on 3 ms jitter {label}! "
                f"Buffer: {repr(p_ch[-250:])}"
            )
    drv.drain(0.15)
    drv.write(b"\x1b")
    read_plain_until(drv, b"Plugin Manager", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"q")
    _, p_end, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        return False, (
            f"Step 4: Return from Plugin Manager failed. "
            f"Buffer: {repr(p_end[-250:])}"
        )

    m_f2 = FREE_KB_RE.search(p_end)
    if m_f2 and int(m_f2.group(1)) != baseline_free_kb[0]:
        return False, (
            f"Step 4: End-of-cycle Free KB drift: {int(m_f2.group(1))} "
            f"vs {baseline_free_kb[0]}"
        )

    drv.drain(0.2)
    drv.write(b"q")
    _, p_ex, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        return False, (
            f"Step 4: Clean exit to J> failed. Buffer: {repr(p_ex[-250:])}"
        )
    print(f"[+] Step 4: {tag} GIT.PRL X25519+PSK Login hygiene, encrypted TUI "
          f"+ History, & Free: {baseline_free_kb[0]} KB passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 5: Wiretap Confidentiality Audit + Host Repo & XMODEM SHA-256
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Auditing Port B wiretap (0 plaintext leaks, "
          "FMT=0x82/0x83) & verifying host/XMODEM SHA-256...", flush=True)
    wire_c2s, wire_s2c = wiretap.snapshot()
    wire_all = wire_c2s + wire_s2c
    for secret, label in (
        (pw_bytes, "password"),
        (SECRET_MARKER, "SECFILE payload"),
        (TERM_MARKER, "BASH PTY echo"),
        (COMMIT_MSG, "commit message"),
    ):
        if secret in wire_all:
            return False, (
                f"Step 5: Plaintext {label} leaked on physical Port B wire!"
            )
    if (bytes([0x01, 0x82]) not in wire_c2s
            or bytes([0x01, 0x83]) not in wire_s2c):
        return False, (
            f"Step 5: Expected FMT=0x82/0x83 encrypted frames on Port B "
            f"(c2s={len(wire_c2s)}B, s2c={len(wire_s2c)}B)."
        )

    # Verify host repo committed SECFILE.TXT matches SECFILE_BYTES
    host_file = os.path.join(repo_dir, "SECFILE.TXT")
    if not os.path.isfile(host_file):
        return False, f"Step 5: Host repo missing {host_file}"
    with open(host_file, "rb") as fp:
        host_data = fp.read().replace(b"\r\n", b"\n")
    exp_norm = SECFILE_BYTES.replace(b"\r\n", b"\n")
    if host_data != exp_norm:
        return False, (
            f"Step 5: Host repo SECFILE.TXT mismatch: {repr(host_data)}"
        )

    # Pull SECFILE.TXT via Port A XMODEM-CRC and verify SHA-256
    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_sec_xm_") as xtmp:
        dest = os.path.join(xtmp, "SECFILE.TXT")
        if not receive_file_xmodem(deployer, "SECFILE.TXT", dest):
            return False, "Step 5: XMODEM pull of SECFILE.TXT failed."
        with open(dest, "rb") as fp:
            got = fp.read().split(b"\x1a")[0]
        exp_sha = hashlib.sha256(SECFILE_BYTES).hexdigest()
        got_sha = hashlib.sha256(got).hexdigest()
        if got_sha != exp_sha or got != SECFILE_BYTES:
            return False, (
                f"Step 5: SECFILE.TXT SHA-256 mismatch: "
                f"{got_sha[:12]} vs {exp_sha[:12]}"
            )

    print(f"[+] Step 5: {tag} Wiretap clean ({len(wire_all)}B, 0 leaks, "
          f"FMT=0x82/83) & SHA-256 ({got_sha[:12]}...) passed.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: CP/NET-SEC v2.0 Encryption."
    )
    parser.add_argument(
        "--port-a", default="tcp://172.19.0.1:7001",
        help="Port A console endpoint (default: tcp://172.19.0.1:7001).",
    )
    parser.add_argument(
        "--port-b", default="tcp://172.19.0.1:7002",
        help="Port B CP/NET endpoint (default: tcp://172.19.0.1:7002).",
    )
    parser.add_argument(
        "--duration-seconds", type=int, default=3600,
        help="Target soak duration in seconds (default: 3600 = 1 hour).",
    )
    parser.add_argument(
        "--max-cycles", type=int, default=0,
        help="Optional cycle cap (0 = run until duration-seconds reached).",
    )
    parser.add_argument(
        "--skip-deploy", action="store_true",
        help="Skip CP/NET deployment (assume Drive J: already staged).",
    )
    parser.add_argument(
        "--deploy-clients-only", action="store_true",
        help="Deploy only GIT.COM, GIT.PRL, and TERM.PRL to Drive J:.",
    )
    parser.add_argument(
        "--keep-power-on", action="store_true",
        help="Leave APC PDU Outlet 1 powered ON after completion.",
    )
    parser.add_argument(
        "--report-json", default="",
        help="Optional path to write structured JSON soak report.",
    )
    args = parser.parse_args()

    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plug_bin = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    term_prl = os.path.join(REPO_ROOT, "plugins", "TERM.PRL")
    git_prl = os.path.join(REPO_ROOT, "plugins", "GIT.PRL")
    git_com = os.path.join(REPO_ROOT, "GIT.COM")
    for p in (se_bin, plug_bin, term_prl, git_prl, git_com):
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing binary: {p}", flush=True)
            return 1

    t_start = time.monotonic()
    pdu = PDUManager()
    drv_a = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )

    baseline_free_kb = []
    report = {
        "suite": "cpnet_sec_soak_hil",
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: CP/NET-SEC v2.0 (X25519+ChaCha20+HMAC-SHA256)",
          flush=True)
    cap = args.max_cycles if args.max_cycles > 0 else "unlimited"
    print(f"  Duration Target : {args.duration_seconds}s | Max Cycles : {cap}",
          flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
              "staging CP/NET-SEC v2.0 assets...", flush=True)
        drv_a.open()
        ctrl = RC2014Controller(drv_a, pdu_manager=pdu, target_drive="J:")
        if not ctrl.cold_boot(timeout=45.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        with tempfile.TemporaryDirectory(prefix="hil_cpnet_sec_") as tmp:
            cfg_p = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=TERM.PRL,DYNAMIC\r\n"
                b"SLOT1=GIT.PRL,DYNAMIC\r\n"
                b"SLOT2=\r\nSLOT3=\r\n"
                b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_p, "wb") as fp:
                fp.write(cfg_data)

            secfile_p = os.path.join(tmp, "SECFILE.ORG")
            with open(secfile_p, "wb") as fp:
                fp.write(SECFILE_BYTES)

            psk_org_p = os.path.join(tmp, "CPNET.ORG")
            with open(psk_org_p, "wb") as fp:
                fp.write((VALID_PSK_HEX + "\r\n").encode("ascii"))

            bad_psk_p = os.path.join(tmp, "BADPSK.ORG")
            with open(bad_psk_p, "wb") as fp:
                fp.write((WRONG_PSK_HEX + "\r\n").encode("ascii"))

            if not args.skip_deploy:
                if args.deploy_clients_only:
                    payload = [
                        (term_prl, "TERM.PRL"),
                        (git_prl, "GIT.PRL"),
                        (git_com, "GIT.COM"),
                    ]
                else:
                    payload = [
                        (se_bin, "SE.COM"),
                        (plug_bin, "PLUGIN.PRL"),
                        (term_prl, "TERM.PRL"),
                        (git_prl, "GIT.PRL"),
                        (git_com, "GIT.COM"),
                        (cfg_p, "PLUGIN.CFG"),
                        (secfile_p, "SECFILE.ORG"),
                        (psk_org_p, "CPNET.ORG"),
                        (bad_psk_p, "BADPSK.ORG"),
                    ]
                deployer = CpnetDeployer(
                    console_driver=drv_a,
                    aux_endpoint=args.port_b,
                    aux_baudrate=115200,
                    target_drive="J:",
                    virtual_drive="K:",
                    cpnet_drive="A:",
                )
                if not deployer.deploy_files(
                    payload, verify=True, unmount_after=True
                ):
                    print("[-] Step 1: CP/NET deployment to J: failed.",
                          flush=True)
                    return 1
                if not ctrl.cold_boot(timeout=45.0):
                    print("[-] Step 1: Post-deploy cold boot failed.",
                          flush=True)
                    return 1
                print(f"[+] Step 1: Deployed {len(payload)} asset(s) to J: "
                      "and rebooted cleanly.", flush=True)
            else:
                print("[+] Step 1: Cold boot complete (--skip-deploy).",
                      flush=True)

            # Configure strict CP/NET-SEC v2.0 host server with Port B wiretap
            host_dir = os.path.join(tmp, "host_share")
            git_root = os.path.join(tmp, "git_repos")
            os.makedirs(host_dir, exist_ok=True)
            os.makedirs(git_root, exist_ok=True)

            auth_file = os.path.join(tmp, "users.auth")
            with open(auth_file, "w", encoding="ascii") as fp:
                fp.write(
                    create_auth_file_entry(SECRET_USER, SECRET_PASS) + "\n"
                )
            os.chmod(auth_file, 0o600)

            psk_file = os.path.join(tmp, "host.psk")
            with open(psk_file, "w", encoding="ascii") as fp:
                fp.write(VALID_PSK_HEX + "\n")
            os.chmod(psk_file, 0o600)

            host_id_file = os.path.join(tmp, "host_id.key")
            with open(host_id_file, "w", encoding="ascii") as fp:
                fp.write(("ab" * 32) + "\n")
            os.chmod(host_id_file, 0o600)

            drv_b = SerialDriver(
                endpoint=args.port_b, baudrate=115200,
                timeout=0.1, rtscts=True,
            )
            drv_b.open()
            stop_evt = threading.Event()
            wiretap = WiretapSerialTransport(drv_b, stop_evt=stop_evt)
            srv = CpnetSerialServer(
                root_dir=host_dir,
                transport=wiretap,
                endpoint=args.port_b,
                baudrate=115200,
                verbose=False,
                enable_shell=True,
                enable_git=True,
                git_root=git_root,
                shell_user=SECRET_USER,
                shell_auth_file=auth_file,
                allow_insecure_auth=False,
                psk_file=psk_file,
                host_id_file=host_id_file,
            )
            expected_fp = format_host_fp(srv.term_service.host_fp)
            report["host_fp"] = expected_fp
            srv.start()
            print(f"[+] Step 1: Strict CP/NET-SEC v2.0 server active "
                  f"(Host ID: {expected_fp}, PSK required, scrypt 0600).",
                  flush=True)

            try:
                soak_start = time.monotonic()
                cycle = 0
                while True:
                    cycle += 1
                    c_start = time.monotonic()
                    ok, detail = run_single_cycle(
                        drv_a, wiretap, git_root, expected_fp,
                        cycle, baseline_free_kb,
                    )
                    c_dur = time.monotonic() - c_start
                    elapsed = time.monotonic() - soak_start
                    if ok:
                        report["cycles_passed"] += 1
                        report["cycles"].append({
                            "cycle": cycle,
                            "status": "PASS",
                            "duration_s": round(c_dur, 2),
                        })
                        print(
                            f"[+] Cycle {cycle} PASSED in {c_dur:.2f}s "
                            f"(elapsed={elapsed:.1f}s / "
                            f"{args.duration_seconds}s)",
                            flush=True,
                        )
                    else:
                        report["cycles_failed"] += 1
                        report["cycles"].append({
                            "cycle": cycle,
                            "status": "FAIL",
                            "duration_s": round(c_dur, 2),
                            "error": detail,
                        })
                        report["failures"].append({
                            "cycle": cycle,
                            "elapsed_s": round(elapsed, 2),
                            "error": detail,
                        })
                        print(
                            f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: "
                            f"{detail}",
                            flush=True,
                        )
                        if args.max_cycles == 1:
                            break
                        print("[*] Recovering RC2014 via cold boot for "
                              "next cycle...", flush=True)
                        if not ctrl.cold_boot(timeout=45.0):
                            print("[-] Recovery cold boot failed; aborting.",
                                  flush=True)
                            break

                    if args.max_cycles > 0 and cycle >= args.max_cycles:
                        break
                    if (args.duration_seconds > 0
                            and elapsed >= args.duration_seconds):
                        break
                    if args.duration_seconds <= 0 and args.max_cycles <= 0:
                        break
            finally:
                stop_evt.set()
                srv.stop()
                drv_b.close()

    finally:
        drv_a.close()
        if not args.keep_power_on:
            print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                  flush=True)
            pdu.power_off()

    total_elapsed = time.monotonic() - t_start
    report["elapsed_s"] = round(total_elapsed, 2)
    report["baseline_free_kb"] = (
        baseline_free_kb[0] if baseline_free_kb else None
    )
    if args.report_json:
        os.makedirs(
            os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
        )
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] CP/NET-SEC v2.0 Soak finished with "
            f"{report['cycles_failed']} failure(s) across "
            f"{report['cycles_passed']} passed cycle(s) in "
            f"{total_elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All CP/NET-SEC v2.0 Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in "
        f"{total_elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
