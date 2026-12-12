#!/usr/bin/env python3
"""Physical RC2014 HIL 1-Hour Soak: CP/NET Multi-Tree VFS, TERM.PRL RLE /
Fast-Plain / Encrypted Modes, & Live Server Drop / Reconnect Recovery.

Exercises sustained alternating CPNET.PRL (8 KB RESIDENT), TERM.PRL (32 KB
DYNAMIC), and FILEMGR.PRL (32 KB DYNAMIC) workloads over shared SIO1
(Port B tcp://172.19.0.1:7002) driven via SE.COM on SIO0 (Port A
tcp://172.19.0.1:7001) on physical RC2014 hardware:

  Step 1: APC PDU power-on / cold boot and Port B CP/NET staging of SE.COM,
          PLUGIN.PRL, CPNET.PRL, TERM.PRL, FILEMGR.PRL, and 3-slot PLUGIN.CFG
          (SLOT0=CPNET.PRL,RESIDENT; SLOT1=TERM.PRL,DYNAMIC;
          SLOT2=FILEMGR.PRL,DYNAMIC).
  Step 2: Plugin Manager Free KB stability baseline + 3 ms UART jitter ESC/CSI
          hygiene across CPNET.PRL and TERM.PRL [A] About and [C] Config.
  Step 3: CPNET.PRL Ctrl+K Help 3 ms jitter dismissal, 4/6-byte CSI escape
          hygiene (\x1b[6~, \x1b[1;2D), multi-subtree traversal (/VOLM/DEEP
          and /VOLN/STAGE), 24 KB (512-line) open/edit/direct Ctrl+S with
          host SHA-256 verification, and [S]/[R]/[D] CRUD under 3 ms jitter.
  Step 4: TERM.PRL Encrypted (ChaCha20-Poly1305) vs. opt-in Fast Plain I/O
          mode toggle, lossless RLE compression (FLAG_RX_RLE=0x04) + 224B
          HBIOS RX bursts, Ctrl+] 3 ms jitter + [R] Resize, [D] Logout, and
          paste-burst TX verification.
  Step 5: Live mid-session host CP/NET server drop & reconnect recovery in
          BOTH TERM.PRL (Fast Plain shell -> Connection lost -> 3 ms jitter
          dismissal -> fresh encrypted reconnect) AND FILEMGR.PRL + RESIDENT
          CPNET.PRL VFS (CPNET: -> J0: copy -> server drop -> reconnect ->
          J0: -> CPNET: copy with 100% host SHA-256 verification).
  Step 6: Port A XMODEM-CRC exact-size & SHA-256 audit of J:NETIN.TXT +
          clean Drive J: reset.
"""

import argparse
import hashlib
import json
import os
import pwd
import re
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_deployer import CpnetDeployer
from tests.hil.cpnet_server import CpnetSerialServer
from tests.hil.cpnet_term import create_auth_file_entry
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.test_tier4_storage import receive_file_xmodem
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")

PLUGIN_CFG_DATA = (
    "SLOT0=CPNET.PRL,RESIDENT\r\n"
    "SLOT1=TERM.PRL,DYNAMIC\r\n"
    "SLOT2=FILEMGR.PRL,DYNAMIC\r\n"
    "SLOT3=\r\nSLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    "SLOT8=\r\nSLOT9=\r\nSLOT10=\r\nSLOT11=\r\n"
    "SLOT12=\r\nSLOT13=\r\nSLOT14=\r\nSLOT15=\r\n"
)


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


def send_jitter_seq(
    drv: SerialDriver, seq: bytes, jitter: float = 0.003
) -> None:
    """Transmit an ESC/CSI byte sequence with realistic UART jitter."""
    for idx, byte in enumerate(seq):
        drv.write(bytes([byte]))
        if idx + 1 < len(seq):
            time.sleep(jitter)


def read_plain_until(
    drv: SerialDriver, marker: bytes, timeout: float = 20.0
) -> tuple:
    """Read serial bytes until marker appears in ANSI-stripped output."""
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


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, timeout: float = 25.0
) -> tuple:
    """Run a CP/M CCP command on Drive J: and wait for J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def launch_plugin_slot(
    drv: SerialDriver, digit: bytes, expect_in_popup: bytes
) -> tuple:
    """Open Ctrl+P popup in SE.COM, select slot digit, and press Enter."""
    drv.drain(0.45)
    drv.write(b"\x10")
    _, plain_cp, ok = read_plain_until(drv, expect_in_popup, timeout=15.0)
    if not ok:
        return plain_cp, False
    drv.drain(0.15)
    drv.write(digit)
    time.sleep(0.2)
    drv.drain(0.15)
    drv.write(b"\r")
    return plain_cp, True


def fm_log_drive(
    drv: SerialDriver, spec: str, expect: bytes, timeout: float = 25.0
) -> tuple:
    """In FILEMGR.PRL, press L, submit drive spec, and wait for redraw."""
    drv.drain(0.2)
    drv.write(b"l")
    _, p_p, ok = read_plain_until(drv, b"Log Drive", timeout=12.0)
    if not ok:
        return False, p_p
    drv.drain(0.15)
    send_slow(drv, spec.encode("ascii") + b"\r", delay=0.035)
    _, p_l, ok = read_plain_until(drv, b"FILEMGR.PRL", timeout=timeout)
    return (ok and expect in p_l), p_l


def fm_apply_filter(
    drv: SerialDriver, mask: str, expect: bytes, timeout: float = 20.0
) -> tuple:
    """In FILEMGR.PRL, press F, submit wildcard mask, and wait for redraw."""
    drv.drain(0.2)
    drv.write(b"f")
    _, p_p, ok = read_plain_until(drv, b"Filter Mask", timeout=12.0)
    if not ok:
        return False, p_p
    drv.drain(0.15)
    send_slow(drv, mask.encode("ascii") + b"\r", delay=0.035)
    _, p_f, ok = read_plain_until(drv, b"FILEMGR.PRL", timeout=timeout)
    return (ok and expect in p_f), p_f


def deploy_assets(
    drv: SerialDriver, aux_endpoint: str, plugins_only: bool = False
) -> bool:
    """Deploy SE.COM, PLUGIN/CPNET/TERM/FILEMGR.PRL, and 3-slot PLUGIN.CFG."""
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plugins = [
        ("PLUGIN.PRL", os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")),
        ("CPNET.PRL", os.path.join(REPO_ROOT, "plugins", "CPNET.PRL")),
        ("TERM.PRL", os.path.join(REPO_ROOT, "plugins", "TERM.PRL")),
        ("FILEMGR.PRL", os.path.join(REPO_ROOT, "plugins", "FILEMGR.PRL")),
    ]
    missing = [p for _, p in [("SE.COM", se_bin)] + plugins
               if not os.path.isfile(p)]
    if missing:
        print(f"[-] Step 1: Missing built binaries: {missing}", flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="hil_cpnet_vfs_stg_") as tmp:
        if plugins_only:
            specs = [(path, name) for name, path in plugins]
        else:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_bytes = PLUGIN_CFG_DATA.encode("ascii")
            pad = (128 - (len(cfg_bytes) % 128)) % 128
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_bytes + b"\x1a" * pad)
            specs = (
                [(se_bin, "SE.COM")]
                + [(path, name) for name, path in plugins]
                + [(cfg_path, "PLUGIN.CFG")]
            )

        deployer = CpnetDeployer(
            console_driver=drv,
            aux_endpoint=aux_endpoint,
            target_drive="J:",
            virtual_drive="K:",
        )
        return deployer.deploy_files(specs, verify=True, unmount_after=True)


def make_server(
    host_dir: str, aux_endpoint: str, username: str, auth_file: str
) -> CpnetSerialServer:
    """Construct a CpnetSerialServer with shell auth enabled."""
    return CpnetSerialServer(
        root_dir=host_dir,
        endpoint=aux_endpoint,
        baudrate=115200,
        verbose=False,
        enable_shell=True,
        shell_user=username,
        shell_auth_file=auth_file,
    )


def step2_plugin_mgr_jitter_audit(
    drv: SerialDriver, cycle_num: int, baseline_free_kb: list
) -> tuple:
    """Verify Free KB baseline + 3 ms UART jitter hygiene in About/Config."""
    tag = f"[Cycle {cycle_num}]"
    print(
        f"[*] Step 2: {tag} Auditing Free KB baseline & 3 ms UART jitter "
        "hygiene across CPNET/TERM About & Config...",
        flush=True,
    )
    send_cpm_cmd(drv, "ERA NETIN.TXT", timeout=20.0)
    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=30.0)
    if not ok:
        return False, f"Step 2: Splash missing. Buffer: {repr(p_sp[-250:])}"

    drv.drain(0.2)
    drv.write(b"p")
    _, p_pm, ok = read_plain_until(drv, b"FILEMGR", timeout=25.0)
    if not ok or b"CPNET" not in p_pm or b"TERM" not in p_pm:
        return False, (
            f"Step 2: Plugin Manager missing CPNET/TERM/FILEMGR. "
            f"Buffer: {repr(p_pm[-300:])}"
        )
    m_free = FREE_KB_RE.search(p_pm)
    if not m_free:
        return False, (
            f"Step 2: Free KB readout missing. Buffer: {repr(p_pm[-250:])}"
        )
    free_kb = int(m_free.group(1))
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        return False, (
            f"Step 2: Free KB drift: {free_kb} KB vs {baseline_free_kb[0]} KB"
        )

    # Slot 0 (CPNET): [A] About -> dismiss via 3 ms jitter Up Arrow
    drv.drain(0.15)
    drv.write(b"a")
    _, p_ab0, ok = read_plain_until(drv, b"About CPNET.PRL", timeout=20.0)
    if not ok:
        return False, (
            f"Step 2: CPNET About missing. Buffer: {repr(p_ab0[-250:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_pm1, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        return False, (
            f"Step 2: Return to Plugin Manager failed after CPNET About. "
            f"Buffer: {repr(p_pm1[-250:])}"
        )
    time.sleep(0.35)
    leak_ab0 = strip_ansi(drv.drain(0.25))
    if b"About CPNET.PRL" in p_pm1 or b"About CPNET.PRL" in leak_ab0:
        return False, (
            f"Step 2: 3 ms jitter ESC[A in CPNET About leaked 'A' into "
            f"Plugin Manager! Buffer: {repr((p_pm1 + leak_ab0)[-300:])}"
        )

    # Slot 0 (CPNET): [C] Config -> 3 ms jitter Up Arrow + Shift+Left -> ESC
    drv.drain(0.15)
    drv.write(b"c")
    _, p_cfg0, ok = read_plain_until(
        drv, b"CPNET.PRL Configuration", timeout=20.0
    )
    if not ok:
        return False, (
            f"Step 2: CPNET Config missing. Buffer: {repr(p_cfg0[-250:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.35)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    time.sleep(0.35)
    leak_c0 = strip_ansi(drv.drain(0.25))
    if b"Plugin Manager" in leak_c0 or b"About CPNET" in leak_c0:
        return False, (
            f"Step 2: 3 ms jitter CSI in CPNET Config exited/leaked! "
            f"Buffer: {repr(leak_c0[-300:])}"
        )
    drv.write(b"\x1b")
    _, p_pm2, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        return False, (
            f"Step 2: ESC did not exit CPNET Config. "
            f"Buffer: {repr(p_pm2[-250:])}"
        )

    # Slot 1 (TERM): [A] About (3 ms jitter) -> [C] Config ([M] HBIOS + jitter)
    drv.drain(0.15)
    drv.write(b"\x1b[B")
    time.sleep(0.3)
    drv.drain(0.15)
    drv.write(b"a")
    _, p_ab1, ok = read_plain_until(drv, b"About TERM.PRL", timeout=20.0)
    if not ok:
        return False, (
            f"Step 2: TERM About missing. Buffer: {repr(p_ab1[-250:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_pm3, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        return False, (
            f"Step 2: Return from TERM About failed. "
            f"Buffer: {repr(p_pm3[-250:])}"
        )
    time.sleep(0.35)
    leak_ab1 = strip_ansi(drv.drain(0.25))
    if b"About TERM.PRL" in p_pm3 or b"About TERM.PRL" in leak_ab1:
        return False, (
            f"Step 2: 3 ms jitter ESC[A in TERM About leaked 'A'! "
            f"Buffer: {repr((p_pm3 + leak_ab1)[-300:])}"
        )

    drv.drain(0.15)
    drv.write(b"c")
    _, p_cfg1, ok = read_plain_until(
        drv, b"TERM.PRL Configuration", timeout=20.0
    )
    if not ok:
        return False, (
            f"Step 2: TERM Config missing. Buffer: {repr(p_cfg1[-250:])}"
        )
    if b"HBIOS ]" not in p_cfg1:
        drv.drain(0.15)
        drv.write(b"m")
        _, p_hm, ok = read_plain_until(drv, b"HBIOS ]", timeout=10.0)
        if not ok:
            return False, (
                f"Step 2: TERM Config [M] HBIOS toggle failed. "
                f"Buffer: {repr(p_hm[-250:])}"
            )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.35)
    leak_c1 = strip_ansi(drv.drain(0.25))
    if b"Plugin Manager" in leak_c1 or b"About TERM" in leak_c1:
        return False, (
            f"Step 2: 3 ms jitter ESC[A in TERM Config exited/leaked! "
            f"Buffer: {repr(leak_c1[-300:])}"
        )
    drv.write(b"\x1b")
    _, p_pm4, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        return False, (
            f"Step 2: ESC did not exit TERM Config. "
            f"Buffer: {repr(p_pm4[-250:])}"
        )

    # Exit Plugin Manager -> Splash -> Editor Mode ('e')
    drv.drain(0.15)
    drv.write(b"q")
    _, p_sp2, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 2: Return to Splash failed. Buffer: {repr(p_sp2[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"e")
    _, p_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 2: Enter Editor Mode failed. Buffer: {repr(p_ed[-250:])}"
        )

    print(
        f"[+] Step 2: {tag} Free KB={baseline_free_kb[0]} KB & 3 ms jitter "
        "About/Config hygiene passed.",
        flush=True,
    )
    return True, "OK"


def step3_cpnet_multitree_large_file(
    drv: SerialDriver,
    cycle_num: int,
    host_dir: str,
    big24k_orig: bytes,
    note_orig: bytes,
    srv: CpnetSerialServer,
) -> tuple:
    """CPNET.PRL 3 ms jitter CSI hygiene, /VOLM/DEEP 24 KB, & /VOLN CRUD."""
    tag = f"[Cycle {cycle_num}]"
    print(
        f"[*] Step 3: {tag} CPNET.PRL 3 ms jitter CSI hygiene, /VOLM/DEEP "
        "24 KB direct Ctrl+S, & /VOLN/STAGE CRUD...",
        flush=True,
    )
    out_cp, ok = launch_plugin_slot(drv, b"0", b"CPNET")
    if not ok:
        return False, (
            f"Step 3: Ctrl+P missing CPNET. Buffer: {repr(out_cp[-250:])}"
        ), {}
    _, p_rt, ok = read_plain_until(drv, b"VOLM", timeout=25.0)
    if not ok or b"CPNET:/]" not in p_rt or b"VOLN" not in p_rt:
        return False, (
            f"Step 3: CPNET:/ missing VOLM/VOLN. Buffer: {repr(p_rt[-300:])}"
        ), {}

    # Ctrl+K Help -> dismiss with 3 ms jitter Shift+Left (\x1b[1;2D)
    drv.drain(0.15)
    drv.write(b"\x0b")
    _, p_hlp, ok = read_plain_until(drv, b"CPNET.PRL Help Keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3: CPNET Help missing. Buffer: {repr(p_hlp[-250:])}"
        ), {}
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    _, p_rt2, ok = read_plain_until(drv, b"VOLM", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3: Return from Help failed. Buffer: {repr(p_rt2[-250:])}"
        ), {}
    time.sleep(0.35)
    leak_h = strip_ansi(drv.drain(0.25))
    if b"Delete" in p_rt2 or b"Delete" in leak_h:
        return False, (
            f"Step 3: 3 ms jitter CSI in CPNET Help leaked 'D' (Delete)! "
            f"Buffer: {repr((p_rt2 + leak_h)[-300:])}"
        ), {}

    # 4/6-byte CSI hygiene directly inside CPNET browser (PgDn + Shift+Left)
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[6~", jitter=0.003)
    time.sleep(0.25)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    time.sleep(0.35)
    leak_br = strip_ansi(drv.drain(0.25))
    if (b"Delete" in leak_br or b"^K: Editor keys" in leak_br):
        return False, (
            f"Step 3: Multi-byte CSI in CPNET browser leaked/exited! "
            f"Buffer: {repr(leak_br[-300:])}"
        ), {}

    # Traverse /VOLM (idx 0) -> /VOLM/DEEP (idx 1) -> BIG24K.TXT (idx 1)
    drv.write(b"\r")
    _, p_vm, ok = read_plain_until(drv, b"CPNET:/VOLM]", timeout=15.0)
    if not ok or b"DEEP" not in p_vm:
        return False, (
            f"Step 3: Enter /VOLM failed. Buffer: {repr(p_vm[-250:])}"
        ), {}
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_dp, ok = read_plain_until(drv, b"CPNET:/VOLM/DEEP]", timeout=15.0)
    if not ok or b"BIG24K.TXT" not in p_dp:
        return False, (
            f"Step 3: Enter /VOLM/DEEP failed. Buffer: {repr(p_dp[-250:])}"
        ), {}

    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
    time.sleep(0.25)
    drv.drain(0.15)
    t_open = time.monotonic()
    drv.write(b"\r")
    _, p_ld, ok = read_plain_until(drv, b"/512", timeout=180.0)
    if not ok or b"CPNET:BIG24K.T" not in p_ld:
        return False, (
            f"Step 3: 24 KB BIG24K.TXT load failed. Buffer: {repr(p_ld[-300:])}"
        ), {}
    open_s = round(time.monotonic() - t_open, 2)

    # Ctrl+G (512/512) -> Ctrl+T (1/512) -> edit Line 1 -> direct Ctrl+S
    drv.drain(0.15)
    drv.write(b"\x07")
    _, p_bot, ok = read_plain_until(drv, b"512/512", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: Ctrl+G 512/512 failed. Buffer: {repr(p_bot[-250:])}"
        ), {}
    drv.drain(0.15)
    drv.write(b"\x14")
    _, p_top, ok = read_plain_until(drv, b"1/512", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: Ctrl+T 1/512 failed. Buffer: {repr(p_top[-250:])}"
        ), {}

    pfx = f"VFS_C{cycle_num:02d}_".encode("ascii")
    exp_24k = pfx + big24k_orig
    exp_24k_sha = sha256_bytes(exp_24k)
    drv.drain(0.15)
    send_slow(drv, pfx, delay=0.035)
    time.sleep(0.25)
    drv.drain(0.15)
    t_save = time.monotonic()
    drv.write(b"\x13")
    _, p_sv, ok = read_plain_until(drv, b"CPNET:BIG24K.T", timeout=180.0)
    if not ok:
        return False, (
            f"Step 3: Direct Ctrl+S on /VOLM/DEEP/BIG24K.TXT timed out. "
            f"Buffer: {repr(p_sv[-300:])}"
        ), {}
    save_s = round(time.monotonic() - t_save, 2)

    big_path = os.path.join(host_dir, "VOLM", "DEEP", "BIG24K.TXT")
    with open(big_path, "rb") as fp:
        got_24k = fp.read().rstrip(b"\x1a")
    if sha256_bytes(got_24k) != exp_24k_sha:
        return False, (
            f"Step 3: BIG24K.TXT SHA-256 mismatch! "
            f"got={sha256_bytes(got_24k)[:16]} exp={exp_24k_sha[:16]}"
        ), {}

    # Re-open CPNET (at /VOLM/DEEP) -> BS x2 to / -> /VOLN/STAGE CRUD
    out_cp2, ok = launch_plugin_slot(drv, b"0", b"CPNET")
    if not ok:
        return False, (
            f"Step 3: Re-open CPNET failed. Buffer: {repr(out_cp2[-250:])}"
        ), {}
    _, p_dp2, ok = read_plain_until(drv, b"CPNET:/VOLM/DEEP]", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: Expected /VOLM/DEEP on re-open. "
            f"Buffer: {repr(p_dp2[-250:])}"
        ), {}
    for expect_dir in (b"CPNET:/VOLM]", b"CPNET:/]"):
        drv.drain(0.15)
        drv.write(b"\x08")
        _, p_up, ok = read_plain_until(drv, expect_dir, timeout=15.0)
        if not ok:
            return False, (
                f"Step 3: Backspace to {expect_dir!r} failed. "
                f"Buffer: {repr(p_up[-250:])}"
            ), {}

    # Root sorted: 0=VOLM, 1=VOLN, 2=NETSRC.TXT -> Down + Enter to /VOLN
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_vn, ok = read_plain_until(drv, b"CPNET:/VOLN]", timeout=15.0)
    if not ok or b"STAGE" not in p_vn:
        return False, (
            f"Step 3: Enter /VOLN failed. Buffer: {repr(p_vn[-250:])}"
        ), {}
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_st, ok = read_plain_until(drv, b"CPNET:/VOLN/STAGE]", timeout=15.0)
    if not ok or b"NOTE.TXT" not in p_st:
        return False, (
            f"Step 3: Enter /VOLN/STAGE failed. Buffer: {repr(p_st[-250:])}"
        ), {}

    # Open NOTE.TXT, then re-open CPNET for [S] Save-As / [R] Rename / [D] Del
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_nt, ok = read_plain_until(drv, b"CPNET:NOTE.TXT", timeout=25.0)
    if not ok or b"NOTE_L01_" not in p_nt:
        return False, (
            f"Step 3: Open /VOLN/STAGE/NOTE.TXT failed. "
            f"Buffer: {repr(p_nt[-250:])}"
        ), {}

    out_cp3, ok = launch_plugin_slot(drv, b"0", b"CPNET")
    if not ok:
        return False, (
            f"Step 3: Re-open CPNET at /VOLN/STAGE failed. "
            f"Buffer: {repr(out_cp3[-250:])}"
        ), {}
    _, p_st2, ok = read_plain_until(drv, b"CPNET:/VOLN/STAGE]", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: /VOLN/STAGE missing on re-open. "
            f"Buffer: {repr(p_st2[-250:])}"
        ), {}

    # [S] Save-As COPYN.TXT with 3 ms jitter ESC[A inside filename & ok modal
    drv.drain(0.15)
    drv.write(b"s")
    _, p_sf, ok = read_plain_until(drv, b"Filename:", timeout=12.0)
    if not ok:
        return False, (
            f"Step 3: [S] Filename prompt missing. Buffer: {repr(p_sf[-250:])}"
        ), {}
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.25)
    send_slow(drv, b"COPYN.TXT\r", delay=0.035)
    _, p_sok, ok = read_plain_until(drv, b"File saved cleanly", timeout=30.0)
    if not ok:
        return False, (
            f"Step 3: Save-As COPYN.TXT failed. Buffer: {repr(p_sok[-250:])}"
        ), {}
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    _, p_st3, ok = read_plain_until(drv, b"COPYN.TXT", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: COPYN.TXT missing after save. "
            f"Buffer: {repr(p_st3[-250:])}"
        ), {}
    time.sleep(0.3)
    leak_sv = strip_ansi(drv.drain(0.2))
    if b"Delete" in p_st3 or b"Delete" in leak_sv:
        return False, (
            f"Step 3: 3 ms jitter CSI in Save-OK modal leaked 'D' (Delete)! "
            f"Buffer: {repr((p_st3 + leak_sv)[-300:])}"
        ), {}

    copy_p = os.path.join(host_dir, "VOLN", "STAGE", "COPYN.TXT")
    with open(copy_p, "rb") as fp:
        if sha256_bytes(fp.read().rstrip(b"\x1a")) != sha256_bytes(note_orig):
            return False, "Step 3: COPYN.TXT host SHA-256 mismatch!", {}

    # Sorted in /VOLN/STAGE: 0='..', 1='COPYN.TXT', 2='NOTE.TXT' -> Rename
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"r")
    _, p_rn, ok = read_plain_until(drv, b"Rename Selected", timeout=12.0)
    if not ok:
        return False, (
            f"Step 3: [R] Rename prompt missing. Buffer: {repr(p_rn[-250:])}"
        ), {}
    drv.drain(0.15)
    send_slow(drv, b"RENN.TXT\r", delay=0.035)
    _, p_st4, ok = read_plain_until(drv, b"RENN.TXT", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: RENN.TXT missing after rename. "
            f"Buffer: {repr(p_st4[-250:])}"
        ), {}
    ren_p = os.path.join(host_dir, "VOLN", "STAGE", "RENN.TXT")
    if os.path.isfile(copy_p) or not os.path.isfile(ren_p):
        return False, "Step 3: Host rename COPYN.TXT -> RENN.TXT failed.", {}

    # Sorted now: 0='..', 1='NOTE.TXT', 2='RENN.TXT' -> Delete + 3 ms jitter
    for _ in range(2):
        drv.drain(0.15)
        send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
        time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"d")
    _, p_dl, ok = read_plain_until(drv, b"Delete selected file", timeout=12.0)
    if not ok:
        return False, (
            f"Step 3: [D] Delete confirm missing. Buffer: {repr(p_dl[-250:])}"
        ), {}
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.25)
    drv.drain(0.1)
    drv.write(b"y")
    _, p_st5, ok = read_plain_until(drv, b"NOTE.TXT", timeout=20.0)
    if not ok or b"RENN.TXT" in p_st5 or os.path.isfile(ren_p):
        return False, (
            f"Step 3: Delete RENN.TXT failed. Buffer: {repr(p_st5[-250:])}"
        ), {}

    # Backspace x2 back to '/' and standalone ESC to editor
    for expect_dir in (b"CPNET:/VOLN]", b"CPNET:/]"):
        drv.drain(0.15)
        drv.write(b"\x08")
        _, p_up, ok = read_plain_until(drv, expect_dir, timeout=15.0)
        if not ok:
            return False, (
                f"Step 3: Return BS to {expect_dir!r} failed. "
                f"Buffer: {repr(p_up[-250:])}"
            ), {}
    drv.drain(0.15)
    drv.write(b"\x1b")
    # RESIDENT CPNET.PRL has CAP_MODAL_UI: ESC returns to Ctrl+P popup -> ESC
    _, p_pop, ok = read_plain_until(drv, b"TERM", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3: ESC exit from RESIDENT CPNET did not return to Ctrl+P "
            f"popup. Buffer: {repr(p_pop[-250:])}"
        ), {}
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, p_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3: ESC from Ctrl+P to editor failed. "
            f"Buffer: {repr(p_ed[-250:])}"
        ), {}
    drv.drain(0.45)

    print(
        f"[+] Step 3: {tag} /VOLM/DEEP 24 KB (open={open_s}s, save={save_s}s) "
        f"& /VOLN/STAGE CRUD passed (pkts={srv.packets_served}).",
        flush=True,
    )
    return True, "OK", {"open_24k_s": open_s, "save_24k_s": save_s}


def get_active_term_session(srv: CpnetSerialServer):
    """Return the first active TermSession from srv.term_service, or None."""
    sessions = list(srv.term_service._sessions.values())
    return sessions[0] if sessions else None


def step4_term_rle_enc_and_fast_plain(
    drv: SerialDriver,
    cycle_num: int,
    username: str,
    password: str,
    srv: CpnetSerialServer,
) -> tuple:
    """Exercise TERM.PRL Encrypted vs Fast Plain I/O, RLE, 224B RX & paste."""
    tag = f"[Cycle {cycle_num}]"
    print(
        f"[*] Step 4: {tag} Testing TERM.PRL Encrypted & Fast Plain I/O, "
        "RLE + 224B HBIOS RX bursts, Resize, & Paste-Burst TX...",
        flush=True,
    )
    out_cp, ok = launch_plugin_slot(drv, b"1", b"TERM")
    if not ok:
        return False, (
            f"Step 4: Ctrl+P missing TERM. Buffer: {repr(out_cp[-250:])}"
        ), {}
    _, p_lg, ok = read_plain_until(drv, b"[Enter]=Login", timeout=300.0)
    if (not ok or b"Remote BASH Shell Login" not in p_lg
            or b"Encrypted" not in p_lg):
        return False, (
            f"Step 4: TERM Login modal or [ Encrypted ] toggle missing. "
            f"Buffer: {repr(p_lg[-300:])}"
        ), {}

    # 3 ms jitter ESC[A in Login modal must NOT abort
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.35)
    leak_lg = strip_ansi(drv.drain(0.2))
    if b"^K: Editor keys" in leak_lg:
        return False, (
            f"Step 4: 3 ms jitter ESC[A aborted TERM Login! "
            f"Buffer: {repr(leak_lg[-250:])}"
        ), {}

    # 4a. Default Encrypted Mode login + server-side capability verification
    send_slow(drv, f"{username}\t{password}\r".encode("ascii"), delay=0.035)
    _, p_sh1, ok = read_plain_until(drv, b"$", timeout=60.0)
    if not ok or password.encode("ascii") in p_sh1:
        return False, (
            f"Step 4: Encrypted login failed or leaked password. "
            f"Buffer: {repr(p_sh1[-300:])}"
        ), {}
    sess_enc = get_active_term_session(srv)
    if (sess_enc is None or not sess_enc.rle_enabled
            or sess_enc.max_rx_chunk != 224 or sess_enc.fast_plain_io):
        return False, (
            f"Step 4: Unexpected Encrypted session caps: {sess_enc!r}"
        ), {}
    drv.drain(0.3)

    # Dense RLE space-run burst (mimics vi 120x40 ~2.1 KB of 115-space runs)
    rle_end_e = f"RLE_ENC_C{cycle_num:02d}_END".encode("ascii")
    t_enc = time.monotonic()
    cmd_enc = (
        f"for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16; do "
        f"printf '~%115s%02d\\n' '' $i; done; echo {rle_end_e.decode()}\r"
    )
    send_slow(drv, cmd_enc.encode("ascii"), delay=0.025)
    _, p_re, ok = read_plain_until(drv, rle_end_e, timeout=120.0)
    if not ok or b"~ " not in p_re or b"16" not in p_re:
        return False, (
            f"Step 4: Encrypted RLE burst incomplete. "
            f"Buffer: {repr(p_re[-350:])}"
        ), {}
    enc_rle_s = round(time.monotonic() - t_enc, 2)

    # Ctrl+] -> 3 ms jitter -> [R] Resize (24 80) -> Ctrl+] -> [D] Logout
    drv.drain(0.25)
    drv.write(b"\x1d")
    _, p_em1, ok = read_plain_until(
        drv, b"Remote Terminal Menu", timeout=15.0
    )
    if not ok:
        return False, (
            f"Step 4: Ctrl+] menu missing. Buffer: {repr(p_em1[-250:])}"
        ), {}
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.3)
    drv.drain(0.15)
    drv.write(b"r")
    time.sleep(0.35)
    drv.drain(0.2)
    send_slow(drv, b"stty size\r", delay=0.03)
    _, p_sz, ok = read_plain_until(drv, b"24 80", timeout=30.0)
    if not ok:
        return False, (
            f"Step 4: Resize stty 24 80 failed. Buffer: {repr(p_sz[-250:])}"
        ), {}

    drv.drain(0.25)
    drv.write(b"\x1d")
    _, p_em2, ok = read_plain_until(
        drv, b"Remote Terminal Menu", timeout=15.0
    )
    if not ok:
        return False, (
            f"Step 4: Second Ctrl+] menu missing. Buffer: {repr(p_em2[-250:])}"
        ), {}
    drv.drain(0.15)
    drv.write(b"d")
    _, p_lg2, ok = read_plain_until(drv, b"[Enter]=Login", timeout=300.0)
    if not ok or b"Remote BASH Shell Login" not in p_lg2:
        return False, (
            f"Step 4: [D] Logout did not return to Login modal. "
            f"Buffer: {repr(p_lg2[-250:])}"
        ), {}

    # 4b. Toggle opt-in Fast Plain I/O (Tab -> Tab -> Space -> Enter)
    drv.drain(0.15)
    send_slow(drv, f"{username}\t{password}\t ".encode("ascii"), delay=0.04)
    _, p_fp, ok = read_plain_until(drv, b"Fast Plain", timeout=12.0)
    if not ok:
        return False, (
            f"Step 4: Login modal did not toggle to [ Fast Plain ]. "
            f"Buffer: {repr(p_fp[-300:])}"
        ), {}
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_sh2, ok = read_plain_until(drv, b"$", timeout=60.0)
    if not ok or password.encode("ascii") in p_sh2:
        return False, (
            f"Step 4: Fast Plain login failed or leaked password. "
            f"Buffer: {repr(p_sh2[-300:])}"
        ), {}
    sess_fp = get_active_term_session(srv)
    if (sess_fp is None or not sess_fp.rle_enabled
            or sess_fp.max_rx_chunk != 224 or not sess_fp.fast_plain_io):
        return False, (
            f"Step 4: Unexpected Fast Plain session caps: {sess_fp!r}"
        ), {}
    drv.drain(0.3)

    # Large RLE + 224B wire-speed burst in Fast Plain mode
    rle_end_f = f"RLE_FAST_C{cycle_num:02d}_END".encode("ascii")
    t_fast = time.monotonic()
    cmd_fast = (
        f"for i in $(seq 1 24); do printf '~%115s%02d\\n' '' $i; done; "
        f"seq 1 40 | tr '\\n' ' '; echo {rle_end_f.decode()}\r"
    )
    send_slow(drv, cmd_fast.encode("ascii"), delay=0.02)
    _, p_rf, ok = read_plain_until(drv, rle_end_f, timeout=60.0)
    if not ok or b"39 40 " not in p_rf or b"24" not in p_rf:
        return False, (
            f"Step 4: Fast Plain RLE+224B burst incomplete. "
            f"Buffer: {repr(p_rf[-350:])}"
        ), {}
    fast_rle_s = round(time.monotonic() - t_fast, 2)

    # Paste-burst TX in Fast Plain mode (tight 5 ms pacing)
    paste_tok = f"PASTE_TX_C{cycle_num:02d}_OK".encode("ascii")
    drv.drain(0.2)
    send_slow(
        drv,
        f"echo {paste_tok.decode()} && uname -s\r".encode("ascii"),
        delay=0.005,
    )
    _, p_pt, ok = read_plain_until(drv, b"Linux", timeout=15.0)
    if not ok or paste_tok not in p_pt:
        return False, (
            f"Step 4: Paste-burst TX failed. Buffer: {repr(p_pt[-300:])}"
        ), {}

    print(
        f"[+] Step 4: {tag} TERM.PRL Encrypted (RLE={enc_rle_s}s) & Fast Plain "
        f"(RLE+224B={fast_rle_s}s, paste-burst) verified (rx=224, rle=1).",
        flush=True,
    )
    return True, "OK", {"enc_rle_s": enc_rle_s, "fast_rle_s": fast_rle_s}


def step5_drop_and_reconnect_recovery(
    drv: SerialDriver,
    cycle_num: int,
    host_dir: str,
    netsrc_bytes: bytes,
    aux_endpoint: str,
    username: str,
    password: str,
    auth_file: str,
    srv: CpnetSerialServer,
) -> tuple:
    """Mid-session server drop & live reconnect in TERM.PRL & FILEMGR/CPNET."""
    tag = f"[Cycle {cycle_num}]"
    print(
        f"[*] Step 5: {tag} Testing mid-session CP/NET server drop & live "
        "reconnect in TERM.PRL and FILEMGR.PRL/CPNET: VFS...",
        flush=True,
    )
    pkts_total = 0

    # 5a. Stop host server WHILE TERM.PRL is LIVE in Fast Plain shell!
    pkts_total += srv.packets_served
    srv.stop()
    time.sleep(0.4)
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_lost, ok = read_plain_until(
        drv, b"Connection to host shell lost", timeout=45.0
    )
    if not ok:
        return False, (
            f"Step 5a: TERM.PRL did not detect server drop cleanly. "
            f"Buffer: {repr(p_lost[-300:])}"
        ), pkts_total

    # Dismiss Connection Lost modal with 3 ms jitter ESC[A -> no leak into ed!
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_ed1, ok = read_plain_until(drv, b"TERM", timeout=20.0)
    if not ok or b"CPNET:NOTE.TXT*" in p_ed1:
        return False, (
            f"Step 5a: Return from Connection Lost modal failed or dirtied "
            f"document. Buffer: {repr(p_ed1[-300:])}"
        ), pkts_total
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, p_ed1b, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok or b"CPNET:NOTE.TXT*" in p_ed1b:
        return False, (
            f"Step 5a: Dismiss Ctrl+P after Connection Lost failed. "
            f"Buffer: {repr(p_ed1b[-300:])}"
        ), pkts_total
    drv.drain(0.4)

    # Restart host server -> verify fresh TERM.PRL encrypted reconnect & exit
    srv2 = make_server(host_dir, aux_endpoint, username, auth_file)
    srv2.start()
    try:
        out_cp, ok = launch_plugin_slot(drv, b"1", b"TERM")
        if not ok:
            return False, (
                f"Step 5a: Ctrl+P TERM reconnect missing. "
                f"Buffer: {repr(out_cp[-250:])}"
            ), pkts_total
        _, p_lgr, ok = read_plain_until(drv, b"[Enter]=Login", timeout=300.0)
        if not ok or b"Remote BASH Shell Login" not in p_lgr:
            return False, (
                f"Step 5a: TERM Login modal missing after server restart. "
                f"Buffer: {repr(p_lgr[-250:])}"
            ), pkts_total
        drv.drain(0.15)
        send_slow(
            drv, f"{username}\t{password}\r".encode("ascii"), delay=0.035
        )
        _, p_shr, ok = read_plain_until(drv, b"$", timeout=60.0)
        if not ok:
            return False, (
                f"Step 5a: TERM reconnect auth failed. "
                f"Buffer: {repr(p_shr[-250:])}"
            ), pkts_total
        drv.drain(0.25)
        rec_tok = f"RECONN_TERM_C{cycle_num:02d}".encode("ascii")
        send_slow(
            drv, f"echo {rec_tok.decode()}; exit\r".encode("ascii"), delay=0.03
        )
        _, p_eof, ok = read_plain_until(
            drv, b"Remote BASH session exited cleanly", timeout=60.0
        )
        if not ok or rec_tok not in p_eof:
            return False, (
                f"Step 5a: TERM reconnect echo/exit failed. "
                f"Buffer: {repr(p_eof[-300:])}"
            ), pkts_total
        drv.drain(0.15)
        send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
        _, p_ed2, ok = read_plain_until(drv, b"FILEMGR", timeout=15.0)
        if not ok:
            return False, (
                f"Step 5a: Ctrl+P return after TERM reconnect failed. "
                f"Buffer: {repr(p_ed2[-250:])}"
            ), pkts_total
        drv.drain(0.2)
        drv.write(b"\x1b")
        _, p_ed2b, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
        if not ok:
            return False, (
                f"Step 5a: Editor resume after TERM reconnect failed. "
                f"Buffer: {repr(p_ed2b[-250:])}"
            ), pkts_total
        drv.drain(0.4)

        # 5b. FILEMGR.PRL + RESIDENT CPNET.PRL VFS: CPNET:->J0:, drop, reconn
        out_fm_cp, ok = launch_plugin_slot(drv, b"2", b"FILEMGR")
        if not ok:
            return False, (
                f"Step 5b: Ctrl+P FILEMGR missing. "
                f"Buffer: {repr(out_fm_cp[-250:])}"
            ), pkts_total
        _, p_fm, ok = read_plain_until(drv, b"FILEMGR.PRL", timeout=25.0)
        if not ok or b"[FILEMGR]" not in p_fm:
            return False, (
                f"Step 5b: FILEMGR.PRL launch failed. "
                f"Buffer: {repr(p_fm[-300:])}"
            ), pkts_total

        ok_l1, p_cn = fm_log_drive(drv, "CPNET:", b"NETSRC", timeout=25.0)
        if not ok_l1 or b"| CPNET |" not in p_cn:
            return False, (
                f"Step 5b: FILEMGR CPNET:/ browse failed. "
                f"Buffer: {repr(p_cn[-300:])}"
            ), pkts_total
        ok_f1, p_nf = fm_apply_filter(drv, "NETSRC.TXT", b"NETSRC")
        if not ok_f1:
            return False, (
                f"Step 5b: Filter NETSRC.TXT failed. "
                f"Buffer: {repr(p_nf[-250:])}"
            ), pkts_total

        # Copy CPNET:NETSRC.TXT -> J0:NETIN.TXT
        drv.drain(0.15)
        drv.write(b"c")
        _, p_cp1, ok = read_plain_until(drv, b"Copy To", timeout=12.0)
        if not ok:
            return False, (
                f"Step 5b: Copy To prompt missing. Buffer: {repr(p_cp1[-250:])}"
            ), pkts_total
        drv.drain(0.15)
        send_slow(drv, b"NETIN.TXT\r", delay=0.035)
        _, p_cp2, ok = read_plain_until(drv, b"[FILEMGR]", timeout=35.0)
        if not ok:
            return False, (
                f"Step 5b: CPNET->J0: copy timed out. "
                f"Buffer: {repr(p_cp2[-250:])}"
            ), pkts_total

        # Drop host server while RESIDENT CPNET.PRL VFS session is cached!
        pkts_total += srv2.packets_served
        srv2.stop()
        srv2 = None
        time.sleep(0.4)
        drv.drain(0.15)
        drv.write(b"l")
        _, p_ldp, ok = read_plain_until(drv, b"Log Drive", timeout=12.0)
        if not ok:
            return False, (
                f"Step 5b: Log Drive prompt missing before drop check. "
                f"Buffer: {repr(p_ldp[-250:])}"
            ), pkts_total
        drv.drain(0.15)
        send_slow(drv, b"CPNET:\r", delay=0.035)
        _, p_drop, ok = read_plain_until(drv, b"FILEMGR.PRL", timeout=45.0)
        if not ok:
            return False, (
                f"Step 5b: FILEMGR hung when CP/NET server dropped! "
                f"Buffer: {repr(p_drop[-300:])}"
            ), pkts_total
    finally:
        if srv2 is not None:
            pkts_total += srv2.packets_served
            srv2.stop()

    # Restart host server -> verify RESIDENT CPNET.PRL VFS live reconnect!
    with make_server(host_dir, aux_endpoint, username, auth_file) as srv3:
        ok_l2, p_cn2 = fm_log_drive(drv, "CPNET:", b"NETSRC", timeout=30.0)
        if not ok_l2 or b"| CPNET |" not in p_cn2:
            return False, (
                f"Step 5b: RESIDENT CPNET.PRL VFS did not reconnect after "
                f"server restart! Buffer: {repr(p_cn2[-350:])}"
            ), pkts_total

        # Switch to J0:, filter NETIN.TXT, copy J0:NETIN.TXT -> CPNET:RECON.TXT
        ok_j, p_j = fm_log_drive(drv, "J0", b"J0:", timeout=20.0)
        if not ok_j:
            return False, (
                f"Step 5b: Log J0 failed. Buffer: {repr(p_j[-250:])}"
            ), pkts_total
        ok_fj, p_fj = fm_apply_filter(drv, "NETIN.TXT", b"NETIN")
        if not ok_fj:
            return False, (
                f"Step 5b: J0:NETIN.TXT missing. Buffer: {repr(p_fj[-250:])}"
            ), pkts_total
        drv.drain(0.15)
        drv.write(b"c")
        _, p_up0, ok = read_plain_until(drv, b"Copy To", timeout=12.0)
        if not ok:
            return False, (
                f"Step 5b: Upload Copy To prompt missing. "
                f"Buffer: {repr(p_up0[-250:])}"
            ), pkts_total
        drv.drain(0.15)
        send_slow(drv, b"CPNET:RECON.TXT\r", delay=0.035)
        _, p_up1, ok = read_plain_until(drv, b"[FILEMGR]", timeout=35.0)
        if not ok:
            return False, (
                f"Step 5b: J0:->CPNET:RECON.TXT copy failed. "
                f"Buffer: {repr(p_up1[-250:])}"
            ), pkts_total
        pkts_total += srv3.packets_served

    recon_path = os.path.join(host_dir, "RECON.TXT")
    if not os.path.isfile(recon_path):
        return False, "Step 5b: RECON.TXT missing on host after reconnect.", (
            pkts_total
        )
    with open(recon_path, "rb") as fp:
        got_rec = fp.read().split(b"\x1a", 1)[0]
    if sha256_bytes(got_rec) != sha256_bytes(netsrc_bytes):
        return False, (
            f"Step 5b: RECON.TXT SHA-256 mismatch! "
            f"got={sha256_bytes(got_rec)[:16]} "
            f"exp={sha256_bytes(netsrc_bytes)[:16]}"
        ), pkts_total

    # Exit FILEMGR ('q') -> clean Ctrl+Q back to J>
    drv.drain(0.15)
    drv.write(b"q")
    _, p_ed3, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5b: Exit FILEMGR to editor failed. "
            f"Buffer: {repr(p_ed3[-250:])}"
        ), pkts_total
    drv.drain(0.2)
    drv.write(b"\x11")
    _, p_jq, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5b: Clean Ctrl+Q to J> failed. Buffer: {repr(p_jq[-250:])}"
        ), pkts_total

    print(
        f"[+] Step 5: {tag} Mid-session server drop & live reconnect passed "
        f"in TERM.PRL & FILEMGR/CPNET: VFS (RECON.TXT SHA-256 100%).",
        flush=True,
    )
    return True, "OK", pkts_total


def step6_xmodem_audit_j_drive(
    drv: SerialDriver, cycle_num: int, netsrc_bytes: bytes
) -> tuple:
    """Pull J:NETIN.TXT via Port A XMODEM-CRC and verify 100% SHA-256."""
    tag = f"[Cycle {cycle_num}]"
    print(
        f"[*] Step 6: {tag} Auditing J:NETIN.TXT via Port A XMODEM-CRC...",
        flush=True,
    )
    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_vfs_xm_") as xtmp:
        dest = os.path.join(xtmp, "NETIN.TXT")
        if not receive_file_xmodem(deployer, "NETIN.TXT", dest):
            return False, "Step 6: XMODEM pull of J:NETIN.TXT failed."
        with open(dest, "rb") as fp:
            got = fp.read().split(b"\x1a", 1)[0]
    exp_sha = sha256_bytes(netsrc_bytes)
    got_sha = sha256_bytes(got)
    if got_sha != exp_sha:
        return False, (
            f"Step 6: J:NETIN.TXT SHA-256 mismatch! "
            f"got={got_sha[:16]} ({len(got)}B) vs "
            f"exp={exp_sha[:16]} ({len(netsrc_bytes)}B)"
        )
    send_cpm_cmd(drv, "ERA NETIN.TXT", timeout=20.0)
    print(
        f"[+] Step 6: {tag} J:NETIN.TXT XMODEM-CRC 100% SHA-256 verified "
        f"({len(got)} B, {got_sha[:10]}...).",
        flush=True,
    )
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: CP/NET VFS, TERM RLE/Fast-Plain,"
                    " & Server Drop/Reconnect."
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
        help="Skip CP/NET binary deployment (assume Drive J: staged).",
    )
    parser.add_argument(
        "--deploy-plugins-only", action="store_true",
        help="Deploy only PLUGIN/CPNET/TERM/FILEMGR.PRL via CP/NET.",
    )
    parser.add_argument(
        "--keep-power-on", action="store_true",
        help="Leave APC PDU Outlet 1 powered ON after completion.",
    )
    parser.add_argument(
        "--report-json", default="",
        help="Optional path to write structured JSON soak summary.",
    )
    args = parser.parse_args()

    username = pwd.getpwuid(os.getuid()).pw_name
    password = "hil_vfs_reconn_99"

    big24k_orig = "".join(
        f"L{i:04d}_CPNET_VOLM_24K_".ljust(46, "M") + "\r\n"
        for i in range(1, 513)
    ).encode("ascii")
    note_orig = "".join(
        f"NOTE_L{i:02d}_CPNET_VOLN_STAGE_".ljust(62, "N") + "\r\n"
        for i in range(1, 17)
    ).encode("ascii")
    netsrc_bytes = "".join(
        f"NETSRC_L{i:02d}_VFS_RECONNECT_CANARY_".ljust(62, "V") + "\r\n"
        for i in range(1, 33)
    ).encode("ascii")

    t_start = time.monotonic()
    pdu = PDUManager()
    drv = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )

    baseline_free_kb = []
    report = {
        "suite": "cpnet_vfs_reconnect_soak_hil",
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "total_packets": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print(
        "  RC2014 HIL SOAK: CP/NET VFS, TERM RLE/FAST-PLAIN & RECONNECT",
        flush=True,
    )
    cap = args.max_cycles if args.max_cycles > 0 else "unlimited"
    print(
        f"  Duration Target : {args.duration_seconds}s | Max Cycles : {cap}",
        flush=True,
    )
    print("=" * 72, flush=True)

    try:
        print(
            "[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
            "staging SE.COM + CPNET/TERM/FILEMGR plugins...",
            flush=True,
        )
        drv.open()
        ctrl = RC2014Controller(
            serial_driver=drv, pdu_manager=pdu, target_drive="J:"
        )
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        if not args.skip_deploy:
            if not deploy_assets(
                drv, args.port_b, plugins_only=args.deploy_plugins_only
            ):
                print("[-] Step 1: CP/NET deployment failed.", flush=True)
                return 1
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print(
                "[+] Step 1: Deployed binaries & 3-slot PLUGIN.CFG to J: and "
                "rebooted cleanly.",
                flush=True,
            )
        else:
            print(
                "[+] Step 1: Cold boot complete (--skip-deploy).", flush=True
            )

        soak_start = time.monotonic()
        cycle = 0
        while True:
            cycle += 1
            c_start = time.monotonic()
            c_pkts = 0
            c_metrics = {}
            ok = False
            detail = ""

            with tempfile.TemporaryDirectory(prefix="hil_vfs_rc_") as tmp:
                host_dir = os.path.join(tmp, "share")
                volm_deep = os.path.join(host_dir, "VOLM", "DEEP")
                voln_stage = os.path.join(host_dir, "VOLN", "STAGE")
                os.makedirs(volm_deep, exist_ok=True)
                os.makedirs(voln_stage, exist_ok=True)
                with open(
                    os.path.join(volm_deep, "BIG24K.TXT"), "wb"
                ) as fp:
                    fp.write(big24k_orig)
                with open(os.path.join(voln_stage, "NOTE.TXT"), "wb") as fp:
                    fp.write(note_orig)
                with open(os.path.join(host_dir, "NETSRC.TXT"), "wb") as fp:
                    fp.write(netsrc_bytes)

                auth_file = os.path.join(tmp, "term_auth.txt")
                with open(auth_file, "w", encoding="ascii") as fp:
                    fp.write(create_auth_file_entry(username, password) + "\n")
                os.chmod(auth_file, 0o600)

                ok, detail = step2_plugin_mgr_jitter_audit(
                    drv, cycle, baseline_free_kb
                )
                if ok:
                    srv = make_server(
                        host_dir, args.port_b, username, auth_file
                    )
                    srv.start()
                    stopped_by_step5 = False
                    try:
                        ok, detail, m3 = step3_cpnet_multitree_large_file(
                            drv, cycle, host_dir, big24k_orig, note_orig, srv
                        )
                        c_metrics.update(m3)
                        if ok:
                            ok, detail, m4 = step4_term_rle_enc_and_fast_plain(
                                drv, cycle, username, password, srv
                            )
                            c_metrics.update(m4)
                        if ok:
                            stopped_by_step5 = True
                            ok, detail, p5 = step5_drop_and_reconnect_recovery(
                                drv,
                                cycle,
                                host_dir,
                                netsrc_bytes,
                                args.port_b,
                                username,
                                password,
                                auth_file,
                                srv,
                            )
                            c_pkts += p5
                    finally:
                        if not stopped_by_step5:
                            c_pkts += srv.packets_served
                            srv.stop()

                if ok:
                    ok, detail = step6_xmodem_audit_j_drive(
                        drv, cycle, netsrc_bytes
                    )

            c_dur = round(time.monotonic() - c_start, 2)
            elapsed = time.monotonic() - soak_start
            report["total_packets"] += c_pkts
            if ok:
                report["cycles_passed"] += 1
                report["cycles"].append({
                    "cycle": cycle,
                    "status": "PASS",
                    "duration_s": c_dur,
                    "packets": c_pkts,
                    **c_metrics,
                })
                print(
                    f"[+] Cycle {cycle} PASSED in {c_dur:.2f}s "
                    f"(pkts={c_pkts}, elapsed={elapsed:.1f}s / "
                    f"{args.duration_seconds}s)",
                    flush=True,
                )
            else:
                report["cycles_failed"] += 1
                report["cycles"].append({
                    "cycle": cycle,
                    "status": "FAIL",
                    "duration_s": c_dur,
                    "error": detail,
                })
                report["failures"].append({
                    "cycle": cycle,
                    "elapsed_s": round(elapsed, 2),
                    "error": detail,
                })
                print(
                    f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: {detail}",
                    flush=True,
                )
                if args.max_cycles == 1:
                    break
                print(
                    "[*] Recovering RC2014 via cold boot for next cycle...",
                    flush=True,
                )
                if not ctrl.cold_boot(timeout=40.0):
                    print(
                        "[-] Recovery cold boot failed; aborting soak.",
                        flush=True,
                    )
                    break

            if args.max_cycles > 0 and cycle >= args.max_cycles:
                break
            if args.duration_seconds > 0 and elapsed >= args.duration_seconds:
                break
            if args.duration_seconds <= 0 and args.max_cycles <= 0:
                break

    finally:
        drv.close()
        if not args.keep_power_on:
            print(
                "[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                flush=True,
            )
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
            f"[-] CP/NET VFS & Reconnect Soak finished with "
            f"{report['cycles_failed']} failure(s) across "
            f"{report['cycles_passed']} passed cycle(s) in "
            f"{total_elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All CP/NET VFS & Reconnect Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in "
        f"{total_elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
