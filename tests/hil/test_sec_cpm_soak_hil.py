#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: SEC.COM (CP/M C Semantic Equivalent).

Exercises SEC.COM (compiled C port) end-to-end on physical RC2014 Z80/RomWBW
hardware (Drive J:, Port A :7001, Port B :7002, APC PDU Outlet 1):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SEC.COM,
          PLUGIN.PRL, ROT13.PRL, WORDCNT.OVL, MIDPLUG.PRL, SE.CFG, 16-slot
          PLUGIN.CFG, SEC24K.ORG (24,576 B / 384 lines across 2 CP/M extents),
          SECBLK.ORG (8 lines), and ROTEST.ORG (marked CP/M $R/O).
  Step 2: Reset CF working fixtures, launch SEC, verify Splash (80x24,
          constant Free KB), toggle 120x40 <-> 80x24, inspect About ('a'),
          Memory Info ('m'), Config ('c'), and 16-slot Plugin Manager ('p'
          including wrap to Slot 15 WORDCNT).
  Step 3: Open 24 KB multi-extent SEC24K.TXT, test Ctrl+K Help + Up Arrow
          dismiss hygiene, Ctrl+G/Ctrl+T/Ctrl+L 250 navigation, Ctrl+F Find
          + Ctrl+N Find Next (20 -> 300), Ctrl+R Replace All (4 hits across
          Extent 0 & 1), Read-Only target save guard (ROTEST.TXT $R/O must
          NOT warm-boot CP/M!), in-place J0:SEC24K.TXT save, cross-user
          J1:SECOUT.TXT save, and Ctrl+W close to Splash.
  Step 4: Open J0:SECBLK.TXT, test Block Mark/Modal (ESC safe NOP)/Copy/Move/
          Delete (8 -> 10 -> 9 lines), run DYNAMIC plugins via Ctrl+P
          (WORDCNT, MIDPLUG 8K, ROT13 x2 round-trip) with Up Arrow hygiene,
          save J0:SECBLK.TXT, and exit cleanly via Ctrl+Q.
  Step 5: Verify User 0 restoration (DIR SEC.COM), ROTEST.TXT untouched,
          SECBLK.TXT block mutations via TYPE, and 100% Port A XMODEM-CRC
          SHA-256 byte fidelity on both J0:SEC24K.TXT and J1:SECOUT.TXT.
"""

import argparse
import hashlib
import json
import os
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
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.test_tier4_storage import receive_file_xmodem
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")

SE_CFG_DATA = (
    "# SE.CFG - Screen Editor Configuration\r\n"
    "SCREEN=80x24\r\n"
    "RAMDRIVE=PROTECTED\r\n"
    "TAB=8\r\n"
    "LINES=16K\r\n"
    "PLUGINS=AUTOLOAD\r\n"
)

ROTEST_DATA = (
    "SEC_CPM_READONLY_GUARD_SENTINEL_LINE_1\r\n"
    "MUST_NOT_WARMBOOT_OR_OVERWRITE_ON_CTRL_S\r\n"
)

SECBLK_ORG = (
    "BLK_L1_ALPHA\r\n"
    "BLK_L2_BRAVO\r\n"
    "BLK_L3_CHARLIE\r\n"
    "BLK_L4_DELTA\r\n"
    "BLK_L5_ECHO\r\n"
    "BLK_L6_FOXTROT\r\n"
    "BLK_L7_GOLF\r\n"
    "BLK_L8_HOTEL\r\n"
)


def build_plugin_cfg() -> bytes:
    """Build 512-byte 16-slot PLUGIN.CFG for SEC.COM."""
    lines = [
        "SLOT0=ROT13.PRL,DYNAMIC",
        "SLOT1=WORDCNT.OVL,DYNAMIC",
        "SLOT2=MIDPLUG.PRL,DYNAMIC",
    ]
    for idx in range(3, 15):
        lines.append(f"SLOT{idx}=")
    lines.append("SLOT15=WORDCNT.OVL,DYNAMIC")
    raw = ("\r\n".join(lines) + "\r\n").encode("ascii")
    if len(raw) < 512:
        raw += b"\x1a" * (512 - len(raw))
    return raw


def build_sec24k_fixture() -> tuple:
    """Build 24,576 B (384 x 64B) multi-extent doc + expected post-replace."""
    lines_orig = []
    lines_exp = []
    for idx in range(1, 385):
        if idx in (20, 300):
            body = f"L{idx:03d}_NEEDLE_ALPHA_EXTENT_SEARCH_"
        elif idx in (10, 120, 260, 360):
            body = f"L{idx:03d}_REPL_TARGET_PAYLOAD_CHECK__"
        else:
            body = f"L{idx:03d}_SEC24K_STORAGE_PAYLOAD____"
        orig_line = body.ljust(62, "X") + "\r\n"
        exp_line = orig_line.replace("REPL_TARGET", "REPL_FIXED_")
        assert len(orig_line) == 64
        assert len(exp_line) == 64
        lines_orig.append(orig_line)
        lines_exp.append(exp_line)
    orig_b = "".join(lines_orig).encode("ascii")
    exp_b = "".join(lines_exp).encode("ascii")
    assert len(orig_b) == 24576
    assert len(exp_b) == 24576
    return orig_b, exp_b


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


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
    """Execute CP/M CCP command at J> and wait for next J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def open_file_from_splash(
    drv: SerialDriver,
    filename: str,
    expected_marker: bytes,
    timeout: float = 60.0,
) -> tuple:
    """Open file from SEC.COM Splash Screen via 'o' Tier 1 browser."""
    drv.drain(0.2)
    drv.write(b"o")
    _, plain_op, ok = read_plain_until(
        drv, b"Enter filename to open:", timeout=20.0
    )
    if not ok:
        return plain_op, False
    drv.drain(0.2)
    send_slow(drv, f"{filename}\r".encode("ascii"))
    _, plain_ed, ok = read_plain_until(
        drv, expected_marker, timeout=timeout
    )
    base = filename.split(":")[-1].encode("ascii")
    if not ok or base not in plain_ed:
        return plain_ed, False
    return plain_ed, True


def save_file_in_editor(
    drv: SerialDriver,
    target_name: str = "",
    timeout: float = 60.0,
) -> tuple:
    """Save active document via Ctrl+S -> optional rename -> Enter -> y."""
    drv.drain(0.25)
    drv.write(b"\x13")
    _, plain_sv, ok = read_plain_until(drv, b"SAVE FILE", timeout=15.0)
    if not ok:
        return plain_sv, False
    drv.drain(0.2)
    if target_name:
        send_slow(
            drv, (b"\x08" * 16) + f"{target_name}\r".encode("ascii"),
            delay=0.03,
        )
    else:
        drv.write(b"\r")
    raw = b""
    deadline = time.monotonic() + timeout
    answered_ow = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            if not answered_ow and b"Overwrite" in plain:
                answered_ow = True
                time.sleep(0.2)
                drv.drain(0.15)
                drv.write(b"y")
            if b"^K: Editor keys" in plain:
                time.sleep(0.25)
                raw += drv.drain(0.2)
                return strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return strip_ansi(raw), False


def run_ctrl_p_slot(
    drv: SerialDriver,
    down_steps: int,
    expected_banner: bytes,
    timeout: float = 35.0,
) -> tuple:
    """Invoke Ctrl+P in SEC.COM editor, step Down N, run & Up-Arrow dismiss."""
    drv.drain(0.2)
    drv.write(b"\x10")
    _, plain_cp, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
    if not ok:
        return plain_cp, False
    for _ in range(down_steps):
        drv.drain(0.15)
        drv.write(b"\x1b[B")
        _, plain_mv, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=10.0)
        if not ok:
            return plain_mv, False
    drv.drain(0.2)
    drv.write(b"\r")
    _, plain_pl, ok = read_plain_until(drv, b"Press any key", timeout=timeout)
    if not ok or expected_banner not in plain_pl:
        return plain_pl, False
    drv.drain(0.2)
    send_slow(drv, b"\x1b[A", delay=0.003)
    raw_ret = b""
    deadline = time.monotonic() + 15.0
    returned_ed = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw_ret += chunk
            plain_ret = strip_ansi(raw_ret)
            if b"^K: Editor keys" in plain_ret:
                time.sleep(0.15)
                raw_ret += drv.drain(0.2)
                returned_ed = True
                break
            if b"[ESC]=Exit" in plain_ret:
                time.sleep(0.15)
                drv.drain(0.15)
                drv.write(b"\x1b")
        else:
            time.sleep(0.03)
    return plain_pl + b"\n---RET---\n" + strip_ansi(raw_ret), returned_ed


def deploy_assets(
    drv: SerialDriver,
    aux_endpoint: str,
    sec24k_orig: bytes,
    sec_only: bool = False,
) -> bool:
    """Deploy SEC.COM, plugins, configs, and fixtures to Drive J:."""
    sec_bin = os.path.join(REPO_ROOT, "SEC.COM")
    bins = [
        (sec_bin, "SEC.COM"),
        (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "ROT13.PRL"), "ROT13.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "WORDCNT.OVL"), "WORDCNT.OVL"),
        (os.path.join(REPO_ROOT, "plugins", "MIDPLUG.PRL"), "MIDPLUG.PRL"),
    ]
    for path, _ in bins:
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary: {path}", flush=True)
            return False

    with tempfile.TemporaryDirectory(prefix="hil_sec_stage_") as tmp:
        if sec_only:
            file_specs = [(sec_bin, "SEC.COM")]
        else:
            se_cfg = os.path.join(tmp, "SE.CFG")
            pl_cfg = os.path.join(tmp, "PLUGIN.CFG")
            s24 = os.path.join(tmp, "SEC24K.ORG")
            sblk = os.path.join(tmp, "SECBLK.ORG")
            ro_f = os.path.join(tmp, "ROTEST.ORG")
            with open(se_cfg, "wb") as fp:
                fp.write(SE_CFG_DATA.encode("ascii"))
            with open(pl_cfg, "wb") as fp:
                fp.write(build_plugin_cfg())
            with open(s24, "wb") as fp:
                fp.write(sec24k_orig)
            with open(sblk, "wb") as fp:
                fp.write(SECBLK_ORG.encode("ascii"))
            with open(ro_f, "wb") as fp:
                fp.write(ROTEST_DATA.encode("ascii"))
            file_specs = bins + [
                (se_cfg, "SE.CFG"),
                (pl_cfg, "PLUGIN.CFG"),
                (s24, "SEC24K.ORG"),
                (sblk, "SECBLK.ORG"),
                (ro_f, "ROTEST.ORG"),
            ]
        deployer = CpnetDeployer(
            console_driver=drv,
            aux_endpoint=aux_endpoint,
            target_drive="J:",
            virtual_drive="K:",
        )
        return deployer.deploy_files(
            file_specs, verify=True, unmount_after=True
        )


def step2_sec_splash_screens_and_pm(
    drv: SerialDriver, cycle_num: int, baseline_free_kb: list
) -> bool:
    """Reset fixtures, boot SEC.COM, test Splash/120x40/About/Mem/Cfg/PM."""
    print(f"[*] Step 2: [Cycle {cycle_num}] Resetting fixtures, launching "
          "SEC.COM, verifying Splash/120x40/About/Memory/Config/PM...",
          flush=True)
    cmds = [
        "USER 0",
        "ERA SEC24K.TXT",
        "A:PIP SEC24K.TXT=SEC24K.ORG",
        "ERA SECBLK.TXT",
        "A:PIP SECBLK.TXT=SECBLK.ORG",
        "ERA SEC1CHK.TXT",
        "A:STAT ROTEST.TXT $R/W",
        "ERA ROTEST.TXT",
        "A:PIP ROTEST.TXT=ROTEST.ORG",
        "A:STAT ROTEST.TXT $R/O",
        "USER 1",
        "ERA SECOUT.TXT",
        "USER 0",
    ]
    for cmd in cmds:
        out, ok = send_cpm_cmd(drv, cmd, timeout=30.0)
        if not ok:
            print(f"[-] Step 2: Command '{cmd}' timed out. "
                  f"Buffer: {repr(out[-250:])}", flush=True)
            return False

    drv.drain(0.2)
    send_slow(drv, b"SEC\r", delay=0.02)
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=40.0)
    if not ok or b"80x24" not in plain_sp:
        print(f"[-] Step 2: SEC.COM splash failed. "
              f"Buffer: {repr(plain_sp[-350:])}", flush=True)
        return False
    m_free = FREE_KB_RE.search(plain_sp)
    if not m_free:
        print(f"[-] Step 2: Splash missing Free KB. "
              f"Buffer: {repr(plain_sp[-300:])}", flush=True)
        return False
    free_kb = int(m_free.group(1))
    if free_kb < 64:
        print(f"[-] Step 2: Expected >= 64 KB Free RAM, got {free_kb} KB.",
              flush=True)
        return False
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        print(f"[-] Step 2: Free KB drift: {free_kb} vs {baseline_free_kb[0]}",
              flush=True)
        return False

    # 2a. Toggle 120x40 ('2') and back to 80x24 ('1')
    drv.drain(0.2)
    drv.write(b"2")
    _, plain_120, ok = read_plain_until(drv, b"120x40", timeout=15.0)
    if not ok:
        print(f"[-] Step 2: Switch to 120x40 failed. "
              f"Buffer: {repr(plain_120[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"1")
    _, plain_80, ok = read_plain_until(drv, b"80x24", timeout=15.0)
    if not ok:
        print(f"[-] Step 2: Switch back to 80x24 failed. "
              f"Buffer: {repr(plain_80[-300:])}", flush=True)
        return False

    # 2b. About ('a'), Memory Info ('m'), Config ('c')
    for key, marker, dismiss in [
        (b"a", b"Press any key", b" "),
        (b"m", b"Press any key", b" "),
        (b"c", b"[ESC]=Exit", b"\x1b"),
    ]:
        drv.drain(0.2)
        drv.write(key)
        _, plain_sc, ok = read_plain_until(drv, marker, timeout=15.0)
        if not ok:
            print(f"[-] Step 2: Screen {key!r} failed. "
                  f"Buffer: {repr(plain_sc[-300:])}", flush=True)
            return False
        drv.drain(0.2)
        drv.write(dismiss)
        _, plain_bk, ok = read_plain_until(drv, b"for about", timeout=15.0)
        if not ok:
            print(f"[-] Step 2: Return from {key!r} failed. "
                  f"Buffer: {repr(plain_bk[-300:])}", flush=True)
            return False

    # 2c. 16-slot Plugin Manager ('p') -> Loaded: [4/16], wrap Up -> Slot 15
    drv.drain(0.2)
    drv.write(b"p")
    _, plain_pm, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=18.0)
    if (not ok or b"Loaded: [4/16]" not in plain_pm
            or b">[00] ROT13" not in plain_pm):
        print(f"[-] Step 2: SEC.COM Plugin Manager mismatch. "
              f"Buffer: {repr(plain_pm[-450:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b[A")  # Wrap Up 00 -> 15
    _, plain_s15, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
    if not ok or b">[15] WORDCNT" not in plain_s15:
        print(f"[-] Step 2: SEC.COM Slot 15 wrap failed. "
              f"Buffer: {repr(plain_s15[-450:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, plain_sp2, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok or f"Free: {free_kb} KB".encode("ascii") not in plain_sp2:
        print(f"[-] Step 2: Return to Splash or Free KB mismatch. "
              f"Buffer: {repr(plain_sp2[-300:])}", flush=True)
        return False

    print(f"[+] Step 2: [Cycle {cycle_num}] SEC.COM Splash/120x40/About/"
          f"Memory/Config/16-slot PM passed (Free: {free_kb} KB).",
          flush=True)
    return True


def step3_sec24k_help_search_ro_and_saves(
    drv: SerialDriver, cycle_num: int
) -> bool:
    """Test 24 KB SEC24K.TXT: Help, Goto, Find/Next, Replace, R/O, J0/J1."""
    print(f"[*] Step 3: [Cycle {cycle_num}] Testing 24 KB SEC24K.TXT "
          "(Help, Goto, Find/Next, Replace All, R/O guard, J0/J1 save)...",
          flush=True)
    out_op, ok = open_file_from_splash(
        drv, "SEC24K.TXT", expected_marker=b"1/384", timeout=65.0
    )
    if not ok:
        print(f"[-] Step 3: Failed opening 384-line SEC24K.TXT. "
              f"Buffer: {repr(out_op[-350:])}", flush=True)
        return False

    # 3a. Ctrl+K Help + Up Arrow (3 ms jitter) dismiss hygiene
    drv.drain(0.2)
    drv.write(b"\x0b")
    _, plain_hlp, ok = read_plain_until(drv, b"EDITOR MODE KEYS", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: SEC.COM Ctrl+K Help screen missing. "
              f"Buffer: {repr(plain_hlp[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    send_slow(drv, b"\x1b[A", delay=0.003)
    _, plain_ret, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok or b"SEC24K.TXT*" in plain_ret:
        print(f"[-] Step 3: SEC.COM Help Up-Arrow dismiss failed or dirtied! "
              f"Buffer: {repr(plain_ret[-350:])}", flush=True)
        return False

    # 3b. Ctrl+G (384/384), Ctrl+T (1/384), Ctrl+L -> 250 (250/384)
    drv.drain(0.2)
    drv.write(b"\x07")
    _, p_bot, ok = read_plain_until(drv, b"384/384", timeout=20.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+G failed. Buffer: {repr(p_bot[-300:])}",
              flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x14")
    _, p_top, ok = read_plain_until(drv, b"1/384", timeout=20.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+T failed. Buffer: {repr(p_top[-300:])}",
              flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x0c")
    _, p_gl, ok = read_plain_until(drv, b"Goto line:", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+L modal missing. Buffer: {repr(p_gl[-250:])}",
              flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, b"250\r", delay=0.03)
    _, p_250, ok = read_plain_until(drv, b"250/384", timeout=20.0)
    if not ok:
        print(f"[-] Step 3: Goto 250 failed. Buffer: {repr(p_250[-300:])}",
              flush=True)
        return False

    # 3c. Ctrl+T -> Ctrl+F NEEDLE_ALPHA (20/384) -> Ctrl+N (300/384)
    drv.drain(0.2)
    drv.write(b"\x14")
    read_plain_until(drv, b"1/384", timeout=15.0)
    drv.drain(0.2)
    drv.write(b"\x06")
    _, p_f, ok = read_plain_until(drv, b"Find: [", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+F modal missing. Buffer: {repr(p_f[-250:])}",
              flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, b"NEEDLE_ALPHA\r", delay=0.035)
    _, p_f1, ok = read_plain_until(drv, b"20/384", timeout=20.0)
    if not ok:
        print(f"[-] Step 3: Find NEEDLE_ALPHA (20/384) failed. "
              f"Buffer: {repr(p_f1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x0e")
    _, p_f2, ok = read_plain_until(drv, b"300/384", timeout=20.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+N Find Next (300/384) failed. "
              f"Buffer: {repr(p_f2[-300:])}", flush=True)
        return False

    # 3d. Ctrl+T -> Ctrl+R REPL_TARGET -> REPL_FIXED_ [A]ll (4 hits)
    drv.drain(0.2)
    drv.write(b"\x14")
    read_plain_until(drv, b"1/384", timeout=15.0)
    drv.drain(0.2)
    drv.write(b"\x12")
    _, p_r1, ok = read_plain_until(drv, b"Find: [", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+R Find prompt missing. "
              f"Buffer: {repr(p_r1[-250:])}", flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, (b"\x08" * 14) + b"REPL_TARGET\r", delay=0.03)
    _, p_r2, ok = read_plain_until(drv, b"Replace with: [", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Replace-with prompt missing. "
              f"Buffer: {repr(p_r2[-250:])}", flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, b"REPL_FIXED_\r", delay=0.035)
    _, p_rc, ok = read_plain_until(
        drv, b"Replace this occurrence?", timeout=25.0
    )
    if not ok:
        print(f"[-] Step 3: Replace confirm missing. "
              f"Buffer: {repr(p_rc[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"a")
    _, p_rd, ok = read_plain_until(drv, b"4 replacement(s).", timeout=35.0)
    if not ok:
        print(f"[-] Step 3: Replace All 4 hits failed. "
              f"Buffer: {repr(p_rd[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    _, p_ed2, ok = read_plain_until(drv, b"SEC24K.TXT*", timeout=20.0)
    if not ok:
        print(f"[-] Step 3: Return to editor after Replace All failed. "
              f"Buffer: {repr(p_ed2[-300:])}", flush=True)
        return False

    # 3e. Read-Only target save guard: attempt Ctrl+S -> ROTEST.TXT ($R/O)
    # MUST NOT warm-boot CP/M ('Bdos Err'); MUST show Read-Only modal and
    # preserve SEC24K.TXT* intact!
    drv.drain(0.25)
    drv.write(b"\x13")
    _, p_svro, ok = read_plain_until(drv, b"SAVE FILE", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Save screen for R/O test missing. "
              f"Buffer: {repr(p_svro[-250:])}", flush=True)
        return False
    drv.drain(0.2)
    send_slow(drv, (b"\x08" * 16) + b"ROTEST.TXT\r", delay=0.03)
    _, p_ow, ok = read_plain_until(drv, b"Overwrite", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Overwrite modal missing for ROTEST.TXT. "
              f"Buffer: {repr(p_ow[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"y")
    _, p_ro, ok = read_plain_until(drv, b"Read-Only", timeout=15.0)
    if not ok or b"Bdos Err" in p_ro:
        print(f"[-] Step 3: SEC.COM R/O guard failed (or Bdos Err)! "
              f"Buffer: {repr(p_ro[-350:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    _, p_back, ok = read_plain_until(drv, b"SEC24K.TXT*", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: SEC24K.TXT* filename/dirty state lost after R/O! "
              f"Buffer: {repr(p_back[-350:])}", flush=True)
        return False

    # 3f. In-place save J0:SEC24K.TXT + cross-user save J1:SECOUT.TXT
    out_sv0, ok = save_file_in_editor(drv, timeout=70.0)
    if not ok or b"SEC24K.TXT*" in out_sv0:
        print(f"[-] Step 3: In-place save J0:SEC24K.TXT failed. "
              f"Buffer: {repr(out_sv0[-350:])}", flush=True)
        return False
    out_sv1, ok = save_file_in_editor(
        drv, target_name="J1:SECOUT.TXT", timeout=70.0
    )
    if not ok or b"SECOUT.TXT" not in out_sv1:
        print(f"[-] Step 3: Cross-user save J1:SECOUT.TXT failed. "
              f"Buffer: {repr(out_sv1[-350:])}", flush=True)
        return False

    drv.drain(0.25)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=18.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+W close to Splash failed. "
              f"Buffer: {repr(p_sp[-300:])}", flush=True)
        return False

    print(f"[+] Step 3: [Cycle {cycle_num}] 24 KB Help, Goto, Find/Next, "
          "Replace All (4), R/O guard, J0 & J1 saves passed.", flush=True)
    return True


def step4_secblk_ops_plugins_and_exit(
    drv: SerialDriver, cycle_num: int
) -> bool:
    """Test Block Copy/Move/Delete + Ctrl+P dynamic plugins + Ctrl+Q exit."""
    print(f"[*] Step 4: [Cycle {cycle_num}] Testing SECBLK.TXT Block Ops, "
          "Ctrl+P dynamic plugins (WORDCNT/MIDPLUG/ROT13) & Ctrl+Q exit...",
          flush=True)
    out_op, ok = open_file_from_splash(
        drv, "J0:SECBLK.TXT", expected_marker=b"1/8", timeout=30.0
    )
    if not ok:
        print(f"[-] Step 4: Failed opening J0:SECBLK.TXT. "
              f"Buffer: {repr(out_op[-350:])}", flush=True)
        return False

    # Mark Lines 2..3 (Down, Ctrl+B, Down, Down, Enter -> Block: 2 lines)
    drv.drain(0.2)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.write(b"\x02")
    time.sleep(0.25)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.write(b"\r")
    _, p_blk, ok = read_plain_until(drv, b"Block: 2 lines", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: Block: 2 lines missing. "
              f"Buffer: {repr(p_blk[-300:])}", flush=True)
        return False

    # Ctrl+K Block Operations modal -> ESC safe NOP
    drv.drain(0.2)
    drv.write(b"\x0b")
    _, p_bm, ok = read_plain_until(drv, b"Marked Block:", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Block Operations modal missing. "
              f"Buffer: {repr(p_bm[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, p_ed, ok = read_plain_until(drv, b"Block: 2 lines", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Block lost after ESC from Block modal. "
              f"Buffer: {repr(p_ed[-300:])}", flush=True)
        return False

    # Ctrl+G (8/8) -> Ctrl+C Copy Block (8 -> 10 lines)
    drv.drain(0.2)
    drv.write(b"\x07")
    read_plain_until(drv, b"8/8", timeout=12.0)
    drv.drain(0.2)
    drv.write(b"\x03")
    _, p_cp, ok = read_plain_until(drv, b"/10", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+C Copy Block failed. "
              f"Buffer: {repr(p_cp[-300:])}", flush=True)
        return False

    # ESC clear -> Ctrl+T (1/10) -> mark Line 1 -> Ctrl+G (10/10) -> Ctrl+X
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, p_c1, ok = read_plain_until(drv, b"^K: Editor keys", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: ESC clear block 1 failed. "
              f"Buffer: {repr(p_c1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x14")
    read_plain_until(drv, b"1/10", timeout=12.0)
    drv.drain(0.2)
    drv.write(b"\x02")
    time.sleep(0.25)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.write(b"\r")
    _, p_b1, ok = read_plain_until(drv, b"Block: 1 line", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Solidify 1 line for Ctrl+X failed. "
              f"Buffer: {repr(p_b1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x07")
    read_plain_until(drv, b"10/10", timeout=12.0)
    drv.drain(0.2)
    drv.write(b"\x18")
    _, p_mv, ok = read_plain_until(drv, b"BLK_L1_ALPHA", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+X Move Block failed. "
              f"Buffer: {repr(p_mv[-300:])}", flush=True)
        return False

    # ESC clear -> Ctrl+T -> mark Line 1 -> Ctrl+D Delete (10 -> 9 lines)
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, p_c2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: ESC clear block 2 failed. "
              f"Buffer: {repr(p_c2[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x14")
    read_plain_until(drv, b"1/10", timeout=12.0)
    drv.drain(0.2)
    drv.write(b"\x02")
    time.sleep(0.25)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.write(b"\r")
    read_plain_until(drv, b"Block: 1 line", timeout=12.0)
    drv.drain(0.2)
    drv.write(b"\x04")
    _, p_dl, ok = read_plain_until(drv, b"/9", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+D Delete Block failed. "
              f"Buffer: {repr(p_dl[-300:])}", flush=True)
        return False

    # Dynamic Ctrl+P plugins inside SEC.COM: WORDCNT (00009 lines), MIDPLUG,
    # and ROT13 x2 round-trip (all Up Arrow 3 ms jitter dismiss)
    out_wc, ok = run_ctrl_p_slot(
        drv, down_steps=1, expected_banner=b"Document Statistics",
        timeout=30.0,
    )
    if not ok or b"00009" not in out_wc:
        print(f"[-] Step 4: SEC.COM WORDCNT failed. "
              f"Buffer: {repr(out_wc[-350:])}", flush=True)
        return False
    out_mp, ok = run_ctrl_p_slot(
        drv, down_steps=2, expected_banner=b"MIDPLUG (8KB", timeout=30.0
    )
    if not ok:
        print(f"[-] Step 4: SEC.COM MIDPLUG (8K) failed. "
              f"Buffer: {repr(out_mp[-350:])}", flush=True)
        return False
    for pass_n in (1, 2):
        out_r, ok = run_ctrl_p_slot(
            drv, down_steps=0, expected_banner=b"ROT13", timeout=25.0
        )
        if not ok or b"[A" in out_r:
            print(f"[-] Step 4: SEC.COM ROT13 pass {pass_n} failed. "
                  f"Buffer: {repr(out_r[-350:])}", flush=True)
            return False

    out_sv, ok = save_file_in_editor(drv, timeout=30.0)
    if not ok or b"SECBLK.TXT*" in out_sv:
        print(f"[-] Step 4: Save SECBLK.TXT failed. "
              f"Buffer: {repr(out_sv[-300:])}", flush=True)
        return False

    drv.drain(0.25)
    drv.write(b"\x11")  # Ctrl+Q exit cleanly to J>
    _, p_q, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+Q exit to J> failed. "
              f"Buffer: {repr(p_q[-300:])}", flush=True)
        return False

    print(f"[+] Step 4: [Cycle {cycle_num}] SECBLK.TXT Block Ops, dynamic "
          "WORDCNT/MIDPLUG/ROT13, save, and clean exit passed.", flush=True)
    return True


def step5_verify_user_ro_blk_and_sha256(
    drv: SerialDriver, cycle_num: int, sec24k_exp: bytes
) -> bool:
    """Verify User 0, ROTEST intact, SECBLK mutations, & 24 KB SHA-256."""
    print(f"[*] Step 5: [Cycle {cycle_num}] Auditing User 0 restoration, "
          "ROTEST.TXT, SECBLK.TXT, and 24 KB J0/J1 XMODEM SHA-256...",
          flush=True)
    # 5a. Verify CP/M user area is User 0 (SEC.COM visible without USER 0)
    out_u, ok = send_cpm_cmd(drv, "DIR SEC.COM", timeout=15.0)
    if not ok or b"SEC      COM" not in out_u.upper():
        print(f"[-] Step 5: CP/M user area NOT restored to User 0! "
              f"Buffer: {repr(out_u[-300:])}", flush=True)
        return False

    # 5b. Verify ROTEST.TXT untouched
    out_ro, ok = send_cpm_cmd(drv, "TYPE ROTEST.TXT", timeout=15.0)
    if not ok or b"SEC_CPM_READONLY_GUARD_SENTINEL_LINE_1" not in out_ro:
        print(f"[-] Step 5: ROTEST.TXT was altered or unreadable! "
              f"Buffer: {repr(out_ro[-300:])}", flush=True)
        return False

    # 5c. Verify SECBLK.TXT block mutations
    out_blk, ok = send_cpm_cmd(drv, "TYPE SECBLK.TXT", timeout=15.0)
    if (not ok or out_blk.count(b"BLK_L3_CHARLIE") < 2
            or b"BLK_L1_ALPHA" not in out_blk
            or b"BLK_L2_BRAVO" not in out_blk):
        print(f"[-] Step 5: SECBLK.TXT mutations mismatch. "
              f"Buffer: {repr(out_blk[-350:])}", flush=True)
        return False

    # 5d. Copy J1:SECOUT.TXT -> J0:SEC1CHK.TXT via PIP [G1] and XMODEM pull
    out_cp, ok = send_cpm_cmd(
        drv, "A:PIP J:SEC1CHK.TXT=J:SECOUT.TXT[G1]", timeout=30.0
    )
    if not ok or b"NO FILE" in out_cp.upper():
        print(f"[-] Step 5: PIP [G1] of J1:SECOUT.TXT failed. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False

    exp_sha = hashlib.sha256(sec24k_exp).hexdigest()
    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_sec_xm_") as tmp:
        for cpm_name in ("SEC24K.TXT", "SEC1CHK.TXT"):
            dest = os.path.join(tmp, cpm_name)
            if not receive_file_xmodem(deployer, cpm_name, dest):
                print(f"[-] Step 5: XMODEM pull of {cpm_name} failed.",
                      flush=True)
                return False
            with open(dest, "rb") as fp:
                got = fp.read().split(b"\x1a")[0]
            got_sha = hashlib.sha256(got).hexdigest()
            if got_sha != exp_sha or len(got) != len(sec24k_exp):
                print(f"[-] Step 5: {cpm_name} SHA-256 mismatch! "
                      f"exp={exp_sha[:16]} got={got_sha[:16]} "
                      f"len={len(got)}/{len(sec24k_exp)}", flush=True)
                return False

    print(f"[+] Step 5: [Cycle {cycle_num}] User 0 restored, ROTEST intact, "
          f"SECBLK OK, J0/J1 24 KB SHA-256 100% ({exp_sha[:12]}...).",
          flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: SEC.COM (CP/M C Editor)."
    )
    parser.add_argument(
        "--endpoint", default="tcp://172.19.0.1:7001",
        help="Port A console endpoint (default: tcp://172.19.0.1:7001).",
    )
    parser.add_argument(
        "--aux-endpoint", default="tcp://172.19.0.1:7002",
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
        "--deploy-sec-only", action="store_true",
        help="Deploy only SEC.COM via CP/NET.",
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

    sec24k_orig, sec24k_exp = build_sec24k_fixture()

    t_start = time.monotonic()
    pdu = PDUManager()
    drv = SerialDriver(
        endpoint=args.endpoint, baudrate=115200, rtscts=True, timeout=2.0
    )

    cycles_passed = 0
    cycles_failed = 0
    cycle_log = []
    baseline_free_kb = []

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: SEC.COM (CP/M C SEMANTIC EQUIVALENT EDITOR)",
          flush=True)
    print(f"  Duration Target : {args.duration_seconds}s | "
          f"Max Cycles : {args.max_cycles or 'unlimited'}", flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
              "staging SEC.COM assets...", flush=True)
        drv.open()
        ctrl = RC2014Controller(serial_driver=drv, pdu_manager=pdu)
        if not ctrl.cold_boot(timeout=45.0):
            print("[-] Step 1: Cold boot to Drive J: failed.", flush=True)
            return 1

        if not args.skip_deploy:
            if not deploy_assets(
                drv, args.aux_endpoint, sec24k_orig,
                sec_only=args.deploy_sec_only,
            ):
                print("[-] Step 1: CP/NET deployment to Drive J: failed.",
                      flush=True)
                return 1
            if not ctrl.cold_boot(timeout=45.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print("[+] Step 1: Cold boot & CP/NET deployment completed.",
                  flush=True)
        else:
            print("[+] Step 1: Cold boot complete (--skip-deploy).",
                  flush=True)

        cycle_num = 0
        while True:
            if args.max_cycles > 0 and cycle_num >= args.max_cycles:
                break
            elapsed = time.monotonic() - t_start
            if cycle_num > 0 and elapsed >= args.duration_seconds:
                break
            cycle_num += 1
            t_cyc = time.monotonic()

            ok = (
                step2_sec_splash_screens_and_pm(
                    drv, cycle_num, baseline_free_kb
                )
                and step3_sec24k_help_search_ro_and_saves(drv, cycle_num)
                and step4_secblk_ops_plugins_and_exit(drv, cycle_num)
                and step5_verify_user_ro_blk_and_sha256(
                    drv, cycle_num, sec24k_exp
                )
            )
            cyc_dur = round(time.monotonic() - t_cyc, 2)
            if ok:
                cycles_passed += 1
                cycle_log.append({
                    "cycle": cycle_num,
                    "status": "PASS",
                    "duration_s": cyc_dur,
                })
                total_el = time.monotonic() - t_start
                print(f"[+] Cycle {cycle_num} PASSED in {cyc_dur:.2f}s "
                      f"(elapsed={total_el:.1f}s / {args.duration_seconds}s)",
                      flush=True)
            else:
                cycles_failed += 1
                cycle_log.append({
                    "cycle": cycle_num,
                    "status": "FAIL",
                    "duration_s": cyc_dur,
                })
                print(f"[-] Cycle {cycle_num} FAILED in {cyc_dur:.2f}s!",
                      flush=True)
                break
    finally:
        drv.close()
        if not args.keep_power_on:
            print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                  flush=True)
            pdu.power_off(1)

    total_elapsed = round(time.monotonic() - t_start, 2)
    summary = {
        "suite": "sec_cpm_soak_hil",
        "elapsed_s": total_elapsed,
        "cycles_passed": cycles_passed,
        "cycles_failed": cycles_failed,
        "baseline_free_kb": baseline_free_kb[0] if baseline_free_kb else 0,
        "cycles": cycle_log,
    }
    if args.report_json:
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(summary, fp, indent=2)

    if cycles_failed == 0 and cycles_passed > 0:
        print(f"[+] All SEC.COM Soak ({cycles_passed}/{cycles_passed} "
              f"cycles) tests PASSED in {total_elapsed:.2f}s!", flush=True)
        return 0
    print(f"[-] SEC.COM Soak FAILED ({cycles_passed} passed, "
          f"{cycles_failed} failed) in {total_elapsed:.2f}s!", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
