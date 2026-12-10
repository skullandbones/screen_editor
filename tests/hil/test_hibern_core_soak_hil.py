#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: HIBERN.OVL + Core SE.COM Heavy Ops.

Exercises RomWBW MD0:0 RAM-drive hibernation/restoration (HIBERN.OVL) together
with core SE.COM multi-extent storage, Find & Replace, Block operations, and
HELP.OVL on physical RC2014 Z80/Z180 hardware (Drive J:, Port A :7001,
Port B :7002):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          HIBERN.OVL, HELP.OVL, SE.CFG (RAMDRIVE=HIBERNATE), SENTINEL.TXT,
          CORE24K.ORG (24,576 B multi-extent), and BLKSRC.ORG.
  Step 2: Detect RomWBW RAM drive letter, stage sentinel file onto RAM drive,
          reset working CF fixtures via A:PIP, launch SE.COM, verify 256 KB
          hibernation to RAMDRV.IMG, and audit unlocked Far RAM Free KB.
  Step 3: Open 24 KB CORE24K.TXT, test HELP.OVL (Ctrl+K) + arrow-key dismiss
          hygiene (zero editor leak), Ctrl+G/Ctrl+T/Ctrl+L navigation, Ctrl+F
          Find + Ctrl+N Find Next, Ctrl+R Search-and-Replace [A]ll across
          both CP/M extents, Ctrl+S save to CF, and Ctrl+W close to Splash.
  Step 4: Open BLKSRC.TXT, exercise Ctrl+B block mark + Enter solidify,
          Ctrl+K Block Operations modal (ESC safe NOP), Ctrl+C Copy Block,
          Ctrl+X Move Block, Ctrl+D Delete Block, Ctrl+S CF save, and Ctrl+Q
          clean exit.
  Step 5: Verify HIBERN.OVL automatic 256 KB RAM-drive restoration on exit,
          RAMDRV.IMG cleanup, and byte-exact sentinel preservation on the
          restored physical RomWBW RAM drive.
  Step 6: Verify BLKSRC.TXT mutations via TYPE and pull saved 24 KB
          CORE24K.TXT over Port A XMODEM-CRC for 100% SHA-256 byte-fidelity
          audit across both CP/M extents.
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
HIB_DRV_RE = re.compile(rb"Hibernating RAM drive \(([A-P]):\)")

SE_CFG_DATA = (
    "# SE.CFG - Screen Editor Configuration\r\n"
    "SCREEN=80x24\r\n"
    "RAMDRIVE=HIBERNATE\r\n"
    "TAB=8\r\n"
    "LINES=16K\r\n"
    "PLUGINS=DISABLED\r\n"
)

SENTINEL_TEXT = (
    "RC2014_HIBERN_RAMDRV_SENTINEL_HEADER_0123456789ABCDEF\r\n"
    "BANK_0x81_TO_0x88_256KB_PRESERVATION_CHECK_ALPHA\r\n"
    "BANK_0x81_TO_0x88_256KB_PRESERVATION_CHECK_BRAVO\r\n"
    "RC2014_HIBERN_RAMDRV_SENTINEL_FOOTER_FEDCBA9876543210\r\n"
)

BLKSRC_ORG = (
    "BLK_L1_ALPHA\r\n"
    "BLK_L2_BRAVO\r\n"
    "BLK_L3_CHARLIE\r\n"
    "BLK_L4_DELTA\r\n"
    "BLK_L5_ECHO\r\n"
    "BLK_L6_FOXTROT\r\n"
    "BLK_L7_GOLF\r\n"
    "BLK_L8_HOTEL\r\n"
)


def build_core24k_fixture() -> tuple:
    """Build 24,576 B (384 x 64B) multi-extent doc + expected post-replace."""
    lines_orig = []
    lines_exp = []
    # 384 lines x 64 bytes = 24,576 bytes (crosses 16,384 B Extent 0 -> 1)
    # Place NEEDLE_ALPHA on lines 20 and 300; REPL_TARGET on lines 10, 120,
    # 260, and 360 (2 in Extent 0, 2 in Extent 1).
    for idx in range(1, 385):
        if idx in (20, 300):
            body = f"L{idx:03d}_NEEDLE_ALPHA_EXTENT_SEARCH_"
        elif idx in (10, 120, 260, 360):
            body = f"L{idx:03d}_REPL_TARGET_PAYLOAD_CHECK__"
        else:
            body = f"L{idx:03d}_CORE24K_STORAGE_PAYLOAD___"
        orig_line = body.ljust(62, "X") + "\r\n"
        exp_line = orig_line.replace("REPL_TARGET", "REPL_FIXED_")
        assert len(orig_line) == 64
        assert len(exp_line) == 64
        lines_orig.append(orig_line)
        lines_exp.append(exp_line)

    orig_bytes = "".join(lines_orig).encode("ascii")
    exp_bytes = "".join(lines_exp).encode("ascii")
    assert len(orig_bytes) == 24576
    assert len(exp_bytes) == 24576
    return orig_bytes, exp_bytes


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.035) -> None:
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
    expected_marker: bytes = b"CP/M  | ^K: Editor keys",
    timeout: float = 45.0,
) -> tuple:
    """Open file from SE.COM Splash Screen via 'o' Tier 1 browser."""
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
    if not ok or filename.encode("ascii") not in plain_ed:
        return plain_ed, False
    return plain_ed, True


def save_current_file_in_editor(
    drv: SerialDriver, timeout: float = 45.0
) -> tuple:
    """Save active document via Ctrl+S -> Enter -> Overwrite 'y'."""
    drv.drain(0.25)
    drv.write(b"\x13")
    _, plain_sv, ok = read_plain_until(drv, b"SAVE FILE", timeout=15.0)
    if not ok:
        return plain_sv, False
    drv.drain(0.2)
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
                time.sleep(0.2)
                raw += drv.drain(0.2)
                return strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return strip_ansi(raw), False


def deploy_assets(
    drv: SerialDriver,
    aux_endpoint: str,
    core24k_orig: bytes,
    overlays_only: bool = False,
) -> bool:
    """Deploy SE.COM, HIBERN.OVL, HELP.OVL, SE.CFG, and fixtures to J:."""
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    hib_bin = os.path.join(REPO_ROOT, "plugins", "HIBERN.OVL")
    hlp_bin = os.path.join(REPO_ROOT, "plugins", "HELP.OVL")
    for p in (se_bin, hib_bin, hlp_bin):
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing binary: {p}", flush=True)
            return False

    with tempfile.TemporaryDirectory(prefix="hil_hibern_stage_") as tmp:
        if overlays_only:
            file_specs = [
                (se_bin, "SE.COM"),
                (hib_bin, "HIBERN.OVL"),
                (hlp_bin, "HELP.OVL"),
            ]
        else:
            cfg_path = os.path.join(tmp, "SE.CFG")
            sent_path = os.path.join(tmp, "SENTINEL.TXT")
            c24_path = os.path.join(tmp, "CORE24K.ORG")
            blk_path = os.path.join(tmp, "BLKSRC.ORG")
            with open(cfg_path, "wb") as fp:
                fp.write(SE_CFG_DATA.encode("ascii"))
            with open(sent_path, "wb") as fp:
                fp.write(SENTINEL_TEXT.encode("ascii"))
            with open(c24_path, "wb") as fp:
                fp.write(core24k_orig)
            with open(blk_path, "wb") as fp:
                fp.write(BLKSRC_ORG.encode("ascii"))
            file_specs = [
                (se_bin, "SE.COM"),
                (hib_bin, "HIBERN.OVL"),
                (hlp_bin, "HELP.OVL"),
                (cfg_path, "SE.CFG"),
                (sent_path, "SENTINEL.TXT"),
                (c24_path, "CORE24K.ORG"),
                (blk_path, "BLKSRC.ORG"),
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


def detect_ram_drive_letter(drv: SerialDriver) -> str:
    """Probe RomWBW MD0 RAM drive letter by running one SE hibernate/exit."""
    print("[*] Step 1b: Probing RomWBW MD0 RAM drive letter via HIBERN.OVL...",
          flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.02)
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=60.0)
    if not ok:
        print(f"[-] Step 1b: SE.COM splash missing during probe. "
              f"Buffer: {repr(plain_sp[-350:])}", flush=True)
        return ""
    m = HIB_DRV_RE.search(plain_sp)
    ram_drv = m.group(1).decode("ascii") if m else ""
    drv.drain(0.2)
    drv.write(b"q")
    _, plain_j, ok = read_plain_until(drv, b"J>", timeout=60.0)
    if not ok or not ram_drv:
        print(f"[-] Step 1b: Failed detecting RAM drive or restoring. "
              f"ram_drv={ram_drv!r} Buffer: {repr(plain_j[-350:])}",
              flush=True)
        return ""
    print(f"[+] Step 1b: Detected RomWBW RAM drive {ram_drv}: and verified "
          "initial hibernate/restore cycle.", flush=True)

    # Verify Bug 2.1.140: CLI missing-file exit on another user area (J1:)
    # must restore ORIG_CPM_USER=0 and recover J0:RAMDRV.IMG cleanly.
    print("[*] Step 1c: Verifying CLI cross-user missing-file exit "
          "(SE J1:NOFILE.TXT) restores RAM drive cleanly...", flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE J1:NOFILE.TXT\r", delay=0.02)
    _, plain_nf, ok = read_plain_until(drv, b"J>", timeout=75.0)
    rest_mark = f"RAM drive ({ram_drv}:) restored]".encode("ascii")
    if (not ok or b"file not found" not in plain_nf.lower()
            or rest_mark not in plain_nf):
        print(f"[-] Step 1c: Cross-user CLI exit failed to restore {ram_drv}: "
              f"Buffer: {repr(plain_nf[-400:])}", flush=True)
        return ""
    out_dir, ok = send_cpm_cmd(drv, "DIR RAMDRV.IMG", timeout=15.0)
    if not ok or b"NO FILE" not in out_dir.upper():
        print(f"[-] Step 1c: RAMDRV.IMG orphaned or user area not restored! "
              f"Buffer: {repr(out_dir[-300:])}", flush=True)
        return ""
    print(f"[+] Step 1c: Cross-user CLI error exit restored {ram_drv}: and "
          "returned to User 0 cleanly.", flush=True)
    return ram_drv


def step2_stage_sentinel_and_hibernate(
    drv: SerialDriver,
    cycle_num: int,
    ram_drv: str,
    baseline_free_kb: list,
) -> bool:
    """Stage RAM drive sentinel, reset CF fixtures, launch SE & hibernate."""
    print(f"[*] Step 2: [Cycle {cycle_num}] Staging {ram_drv}:RAMTEST.TXT, "
          "resetting CF fixtures, and hibernating 256 KB RAM drive...",
          flush=True)
    cmds = [
        f"ERA {ram_drv}:RAMTEST.TXT",
        f"A:PIP {ram_drv}:RAMTEST.TXT=J:SENTINEL.TXT",
        "ERA CORE24K.TXT",
        "A:PIP CORE24K.TXT=CORE24K.ORG",
        "ERA BLKSRC.TXT",
        "A:PIP BLKSRC.TXT=BLKSRC.ORG",
    ]
    for cmd in cmds:
        out, ok = send_cpm_cmd(drv, cmd, timeout=30.0)
        if not ok:
            print(f"[-] Step 2: Command '{cmd}' timed out. "
                  f"Buffer: {repr(out[-250:])}", flush=True)
            return False

    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.02)
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=60.0)
    if not ok:
        print(f"[-] Step 2: SE.COM splash missing after hibernation. "
              f"Buffer: {repr(plain_sp[-350:])}", flush=True)
        return False
    if b"[Done: 256 KB preserved]" not in plain_sp:
        print(f"[-] Step 2: HIBERN.OVL 256 KB preservation banner missing. "
              f"Buffer: {repr(plain_sp[-400:])}", flush=True)
        return False
    if b"Hibernated" not in plain_sp:
        print(f"[-] Step 2: Splash missing Hibernated RAM drive indicator. "
              f"Buffer: {repr(plain_sp[-400:])}", flush=True)
        return False

    m_free = FREE_KB_RE.search(plain_sp)
    if not m_free:
        print(f"[-] Step 2: Splash missing Free KB readout. "
              f"Buffer: {repr(plain_sp[-300:])}", flush=True)
        return False
    free_kb = int(m_free.group(1))
    if free_kb < 300:
        print(f"[-] Step 2: Expected >= 300 KB unlocked Far RAM when "
              f"hibernated, got {free_kb} KB.", flush=True)
        return False
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        print(f"[-] Step 2: Far RAM Free KB drift! Expected "
              f"{baseline_free_kb[0]} KB, got {free_kb} KB.", flush=True)
        return False

    print(f"[+] Step 2: [Cycle {cycle_num}] {ram_drv}: hibernated (256 KB "
          f"preserved) with Free: {free_kb} KB unlocked.", flush=True)
    return True


def step3_core24k_help_find_replace(
    drv: SerialDriver, cycle_num: int
) -> bool:
    """Open 24 KB doc, test HELP.OVL ESC hygiene, nav, Find, Replace All."""
    print(f"[*] Step 3: [Cycle {cycle_num}] Opening 24 KB CORE24K.TXT, "
          "testing HELP.OVL arrow hygiene, Goto, Find, and Replace All...",
          flush=True)
    out_op, ok = open_file_from_splash(
        drv, "CORE24K.TXT", expected_marker=b"1/384", timeout=45.0
    )
    if not ok or b"/384" not in out_op:
        print(f"[-] Step 3: Failed opening 384-line CORE24K.TXT. "
              f"Buffer: {repr(out_op[-350:])}", flush=True)
        return False

    # 3a. HELP.OVL (Ctrl+K) + Arrow-key dismiss hygiene (must NOT leak '[A')
    drv.drain(0.2)
    drv.write(b"\x0b")
    _, plain_hlp, ok = read_plain_until(
        drv, b"EDITOR MODE KEYS", timeout=15.0
    )
    if not ok:
        print(f"[-] Step 3: HELP.OVL Ctrl+K screen missing. "
              f"Buffer: {repr(plain_hlp[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    # Send Up Arrow ESC [ A with 3 ms inter-byte jitter (realistic terminal/SSH)
    # -> HELP.OVL MUST drain full CSI sequence and NOT leak '[A' into editor
    send_slow(drv, b"\x1b[A", delay=0.003)
    _, plain_ret, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Return from HELP.OVL failed. "
              f"Buffer: {repr(plain_ret[-300:])}", flush=True)
        return False
    if b"CORE24K.TXT*" in plain_ret:
        print(f"[-] Step 3: HELP.OVL arrow dismiss leaked escape suffix into "
              f"editor (CORE24K.TXT* dirtied)! "
              f"Buffer: {repr(plain_ret[-350:])}", flush=True)
        return False

    # 3b. Ctrl+G (384/384), Ctrl+T (1/384), Ctrl+L Goto Line 250
    drv.drain(0.2)
    drv.write(b"\x07")
    _, plain_bot, ok = read_plain_until(drv, b"384/384", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+G did not reach 384/384. "
              f"Buffer: {repr(plain_bot[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x14")
    _, plain_top, ok = read_plain_until(drv, b"1/384", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+T did not return to 1/384. "
              f"Buffer: {repr(plain_top[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x0c")  # Ctrl+L Goto Line
    _, plain_gt, ok = read_plain_until(drv, b"Goto line:", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+L Goto Line modal missing. "
              f"Buffer: {repr(plain_gt[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, b"250\r", delay=0.03)
    _, plain_250, ok = read_plain_until(drv, b"250/384", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Goto Line 250 failed. "
              f"Buffer: {repr(plain_250[-300:])}", flush=True)
        return False

    # Return to top (Ctrl+T) -> Ctrl+F Find NEEDLE_ALPHA -> Ctrl+N Find Next
    drv.drain(0.2)
    drv.write(b"\x14")
    read_plain_until(drv, b"1/384", timeout=12.0)
    drv.drain(0.2)
    drv.write(b"\x06")  # Ctrl+F Find
    _, plain_f, ok = read_plain_until(drv, b"Find: [", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+F Find modal missing. "
              f"Buffer: {repr(plain_f[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, b"NEEDLE_ALPHA\r", delay=0.035)
    _, plain_f1, ok = read_plain_until(drv, b"20/384", timeout=18.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+F did not land on Line 20. "
              f"Buffer: {repr(plain_f1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x0e")  # Ctrl+N Find Next -> Line 300 (Extent 1!)
    _, plain_f2, ok = read_plain_until(drv, b"300/384", timeout=18.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+N Find Next did not land on Line 300. "
              f"Buffer: {repr(plain_f2[-300:])}", flush=True)
        return False

    # 3c. Ctrl+T -> Ctrl+R Replace REPL_TARGET -> REPL_FIXED_ [A]ll (4 hits)
    drv.drain(0.2)
    drv.write(b"\x14")
    read_plain_until(drv, b"1/384", timeout=12.0)
    drv.drain(0.2)
    drv.write(b"\x12")  # Ctrl+R Search & Replace
    _, plain_r1, ok = read_plain_until(drv, b"Find: [", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+R Find prompt missing. "
              f"Buffer: {repr(plain_r1[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    # Clear prefilled NEEDLE_ALPHA (12 chars) via Backspace then enter pattern
    send_slow(drv, b"\x08" * 14 + b"REPL_TARGET\r", delay=0.03)
    _, plain_r2, ok = read_plain_until(drv, b"Replace with: [", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+R Replace-with prompt missing. "
              f"Buffer: {repr(plain_r2[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, b"REPL_FIXED_\r", delay=0.035)
    _, plain_rc, ok = read_plain_until(
        drv, b"Replace this occurrence?", timeout=18.0
    )
    if not ok:
        print(f"[-] Step 3: Replace Confirmation modal missing. "
              f"Buffer: {repr(plain_rc[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"a")  # [A]ll across all 4 hits in Extent 0 & Extent 1
    _, plain_rd, ok = read_plain_until(
        drv, b"4 replacement(s).", timeout=25.0
    )
    if not ok:
        print(f"[-] Step 3: Replace Done expected '4 replacement(s).'. "
              f"Buffer: {repr(plain_rd[-350:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")  # Dismiss Replace Done modal
    _, plain_ed2, ok = read_plain_until(drv, b"CORE24K.TXT*", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Return to editor failed after Replace All. "
              f"Buffer: {repr(plain_ed2[-300:])}", flush=True)
        return False

    # 3d. Save 24 KB CORE24K.TXT to CF -> Ctrl+W close back to Splash
    out_sv, ok = save_current_file_in_editor(drv, timeout=45.0)
    if not ok:
        print(f"[-] Step 3: Saving 24 KB CORE24K.TXT failed. "
              f"Buffer: {repr(out_sv[-300:])}", flush=True)
        return False
    drv.drain(0.25)
    drv.write(b"\x17")  # Ctrl+W -> Splash Screen
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+W close to Splash failed. "
              f"Buffer: {repr(plain_sp[-300:])}", flush=True)
        return False

    print(f"[+] Step 3: [Cycle {cycle_num}] 24 KB HELP hygiene, Goto 250, "
          "Find/Next (20->300), Replace All (4), and CF save passed.",
          flush=True)
    return True


def step4_block_ops_and_hibern_exit(
    drv: SerialDriver, cycle_num: int, ram_drv: str
) -> bool:
    """Exercise Block Mark/Modal/Copy/Move/Delete on BLKSRC.TXT + Ctrl+Q."""
    print(f"[*] Step 4: [Cycle {cycle_num}] Testing Block Ops (Copy, Move, "
          "Delete) on BLKSRC.TXT and HIBERN.OVL restore on Ctrl+Q...",
          flush=True)
    out_op, ok = open_file_from_splash(
        drv, "BLKSRC.TXT", expected_marker=b"1/8", timeout=25.0
    )
    if not ok or b"/8" not in out_op:
        print(f"[-] Step 4: Failed opening 8-line BLKSRC.TXT. "
              f"Buffer: {repr(out_op[-300:])}", flush=True)
        return False

    # Mark Lines 2..3 (Down, Ctrl+B, Down, Down, Enter) -> 2-line block
    # (Row 1 Col 0 .. Row 3 Col 0 exclusive = BLK_L2_BRAVO + BLK_L3_CHARLIE)
    drv.drain(0.2)
    drv.write(b"\x1b[B")  # Line 2 (BLK_L2_BRAVO)
    time.sleep(0.25)
    drv.write(b"\x02")  # Ctrl+B start block
    time.sleep(0.25)
    drv.write(b"\x1b[B")  # Line 3 (BLK_L3_CHARLIE)
    time.sleep(0.25)
    drv.write(b"\x1b[B")  # Line 4 Col 0 (exclusive end -> 2 full lines)
    time.sleep(0.25)
    drv.write(b"\r")  # Solidify block
    _, plain_blk, ok = read_plain_until(drv, b"Block: 2 lines", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Block status indicator missing. "
              f"Buffer: {repr(plain_blk[-300:])}", flush=True)
        return False

    # Ctrl+K Block Operations modal -> verify Marked Block -> ESC safe NOP
    drv.drain(0.2)
    drv.write(b"\x0b")
    _, plain_bm, ok = read_plain_until(drv, b"Marked Block:", timeout=12.0)
    if not ok or b"Block Operations" not in plain_bm:
        print(f"[-] Step 4: Block Operations modal missing. "
              f"Buffer: {repr(plain_bm[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b")  # ESC in modal -> safe NOP (keeps block active)
    _, plain_ed, ok = read_plain_until(drv, b"Block: 2 lines", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Block lost after ESC from Block modal. "
              f"Buffer: {repr(plain_ed[-300:])}", flush=True)
        return False

    # Jump to bottom (Line 8) -> Ctrl+C Copy Block (8 -> 10 lines)
    drv.drain(0.2)
    drv.write(b"\x07")  # Ctrl+G -> Line 8/8
    read_plain_until(drv, b"8/8", timeout=12.0)
    drv.drain(0.2)
    drv.write(b"\x03")  # Ctrl+C Copy Block
    _, plain_cp, ok = read_plain_until(drv, b"/10", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+C Copy Block did not grow doc to 10 lines. "
              f"Buffer: {repr(plain_cp[-300:])}", flush=True)
        return False

    # Clear block (ESC -> wait for status bar), jump to Line 1 (Ctrl+T),
    # mark Line 1 (Ctrl+B, Down, Enter), jump to bottom (Ctrl+G), Ctrl+X Move
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, plain_clr1, ok = read_plain_until(drv, b"^K: Editor keys", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: ESC did not clear copied block. "
              f"Buffer: {repr(plain_clr1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x14")  # Ctrl+T -> Line 1/10
    _, plain_t1, ok = read_plain_until(drv, b"1/10", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+T to 1/10 failed. "
              f"Buffer: {repr(plain_t1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x02")  # Ctrl+B mark Line 1 (BLK_L1_ALPHA)
    time.sleep(0.25)
    drv.write(b"\x1b[B")  # Line 2 Col 0 (exclusive end -> 1 full line)
    time.sleep(0.25)
    drv.write(b"\r")  # Solidify 1-line block
    _, plain_b1, ok = read_plain_until(drv, b"Block: 1 line", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Failed solidifying 1-line block for Ctrl+X. "
              f"Buffer: {repr(plain_b1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x07")  # Ctrl+G -> Line 10/10
    _, plain_g1, ok = read_plain_until(drv, b"10/10", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+G to 10/10 failed. "
              f"Buffer: {repr(plain_g1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x18")  # Ctrl+X Move Block
    _, plain_mv, ok = read_plain_until(drv, b"BLK_L1_ALPHA", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+X Move Block failed. "
              f"Buffer: {repr(plain_mv[-300:])}", flush=True)
        return False

    # Clear block (ESC -> wait for status bar), jump to Line 1 (BLK_L2_BRAVO),
    # mark & Ctrl+D Delete
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, plain_clr2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: ESC did not clear moved block. "
              f"Buffer: {repr(plain_clr2[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x14")  # Ctrl+T -> Line 1/10
    _, plain_t2, ok = read_plain_until(drv, b"1/10", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Second Ctrl+T to 1/10 failed. "
              f"Buffer: {repr(plain_t2[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x02")  # Ctrl+B
    time.sleep(0.25)
    drv.write(b"\x1b[B")  # Line 2 Col 0 -> 1 full line
    time.sleep(0.25)
    drv.write(b"\r")  # Solidify Line 1
    _, plain_b2, ok = read_plain_until(drv, b"Block: 1 line", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: Failed solidifying 1-line block for Ctrl+D. "
              f"Buffer: {repr(plain_b2[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x04")  # Ctrl+D Delete Block -> 9 lines!
    _, plain_dl, ok = read_plain_until(drv, b"/9", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+D Delete Block did not shrink doc to 9 lines. "
              f"Buffer: {repr(plain_dl[-300:])}", flush=True)
        return False

    # Save BLKSRC.TXT to CF -> Ctrl+Q exit (triggers HIBERN.OVL Restore!)
    out_sv, ok = save_current_file_in_editor(drv, timeout=25.0)
    if not ok:
        print(f"[-] Step 4: Saving BLKSRC.TXT failed. "
              f"Buffer: {repr(out_sv[-300:])}", flush=True)
        return False

    drv.drain(0.25)
    drv.write(b"\x11")  # Ctrl+Q -> Restore 256 KB RAM drive -> J>
    _, plain_rst, ok = read_plain_until(drv, b"J>", timeout=70.0)
    rest_mark = f"RAM drive ({ram_drv}:) restored]".encode("ascii")
    if not ok or rest_mark not in plain_rst:
        print(f"[-] Step 4: HIBERN.OVL restore banner or J> missing. "
              f"Buffer: {repr(plain_rst[-400:])}", flush=True)
        return False

    print(f"[+] Step 4: [Cycle {cycle_num}] Block Copy/Move/Delete saved and "
          f"{ram_drv}: 256 KB RAM drive restored cleanly.", flush=True)
    return True


def step5_verify_ramdrv_and_cf_fidelity(
    drv: SerialDriver,
    cycle_num: int,
    ram_drv: str,
    core24k_exp: bytes,
) -> bool:
    """Audit restored RAM drive sentinel, RAMDRV.IMG cleanup, & 24 KB SHA."""
    print(f"[*] Step 5: [Cycle {cycle_num}] Auditing {ram_drv}:RAMTEST.TXT, "
          "RAMDRV.IMG deletion, BLKSRC.TXT, and 24 KB CORE24K.TXT SHA-256...",
          flush=True)
    # 5a. Verify RAMDRV.IMG deleted on J:
    out_dir, ok = send_cpm_cmd(drv, "DIR RAMDRV.IMG", timeout=15.0)
    if not ok or b"NO FILE" not in out_dir.upper():
        print(f"[-] Step 5: RAMDRV.IMG was not deleted after restore! "
              f"Buffer: {repr(out_dir[-300:])}", flush=True)
        return False

    # 5b. Verify physical RomWBW RAM drive sentinel preserved byte-for-byte
    out_ram, ok = send_cpm_cmd(drv, f"TYPE {ram_drv}:RAMTEST.TXT", timeout=20.0)
    if not ok:
        print(f"[-] Step 5: TYPE {ram_drv}:RAMTEST.TXT timed out. "
              f"Buffer: {repr(out_ram[-300:])}", flush=True)
        return False
    for expected_line in [
        b"RC2014_HIBERN_RAMDRV_SENTINEL_HEADER_0123456789ABCDEF",
        b"BANK_0x81_TO_0x88_256KB_PRESERVATION_CHECK_ALPHA",
        b"BANK_0x81_TO_0x88_256KB_PRESERVATION_CHECK_BRAVO",
        b"RC2014_HIBERN_RAMDRV_SENTINEL_FOOTER_FEDCBA9876543210",
    ]:
        if expected_line not in out_ram:
            print(f"[-] Step 5: Restored {ram_drv}:RAMTEST.TXT corrupted! "
                  f"Missing {expected_line!r}. "
                  f"Buffer: {repr(out_ram[-400:])}", flush=True)
            return False

    # 5c. Verify BLKSRC.TXT mutations on CF
    out_blk, ok = send_cpm_cmd(drv, "TYPE BLKSRC.TXT", timeout=20.0)
    if not ok:
        print(f"[-] Step 5: TYPE BLKSRC.TXT timed out. "
              f"Buffer: {repr(out_blk[-300:])}", flush=True)
        return False
    if (out_blk.count(b"BLK_L3_CHARLIE") < 2
            or b"BLK_L1_ALPHA" not in out_blk
            or b"BLK_L2_BRAVO" not in out_blk):
        print(f"[-] Step 5: BLKSRC.TXT block mutations mismatch. "
              f"Buffer: {repr(out_blk[-400:])}", flush=True)
        return False

    # 5d. Pull 24,576 B CORE24K.TXT via Port A XMODEM-CRC and verify SHA-256
    exp_sha = hashlib.sha256(core24k_exp).hexdigest()
    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_hibern_xm_") as tmp:
        recv_path = os.path.join(tmp, "CORE24K.TXT")
        if not receive_file_xmodem(deployer, "CORE24K.TXT", recv_path):
            print("[-] Step 5: XMODEM receive of CORE24K.TXT failed.",
                  flush=True)
            return False
        with open(recv_path, "rb") as fp:
            got_bytes = fp.read().split(b"\x1a")[0]
        got_sha = hashlib.sha256(got_bytes).hexdigest()
        if got_sha != exp_sha or len(got_bytes) != len(core24k_exp):
            print(f"[-] Step 5: CORE24K.TXT SHA-256 mismatch! "
                  f"exp={exp_sha[:16]} got={got_sha[:16]} "
                  f"(len={len(got_bytes)} vs {len(core24k_exp)})", flush=True)
            return False

    print(f"[+] Step 5: [Cycle {cycle_num}] {ram_drv}:RAMTEST.TXT intact, "
          f"RAMDRV.IMG deleted, BLKSRC verified, CORE24K.TXT 100% SHA-256 "
          f"({got_sha[:16]}...).", flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: HIBERN.OVL + Core SE.COM."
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
        help="Skip CP/NET binary/fixture deployment (assume Drive J: staged).",
    )
    parser.add_argument(
        "--deploy-overlays-only", action="store_true",
        help="Deploy only SE.COM, HIBERN.OVL, and HELP.OVL via CP/NET.",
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

    core24k_orig, core24k_exp = build_core24k_fixture()

    t_start = time.monotonic()
    pdu = PDUManager()
    drv = SerialDriver(
        endpoint=args.endpoint, baudrate=115200, rtscts=True, timeout=2.0
    )

    cycles_passed = 0
    cycles_failed = 0
    cycle_log = []
    baseline_free_kb = []
    ram_drv = ""

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: HIBERN.OVL + CORE SE.COM (24 KB / FIND / BLOCK)",
          flush=True)
    print(f"  Duration Target : {args.duration_seconds}s | "
          f"Max Cycles : {args.max_cycles or 'unlimited'}", flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, "
              "and staging assets...", flush=True)
        drv.open()
        ctrl = RC2014Controller(
            serial_driver=drv, pdu_manager=pdu, target_drive="J:"
        )
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Cold boot to Drive J: failed.", flush=True)
            return 1

        if not args.skip_deploy:
            if not deploy_assets(
                drv,
                args.aux_endpoint,
                core24k_orig,
                overlays_only=args.deploy_overlays_only,
            ):
                print("[-] Step 1: CP/NET deployment failed.", flush=True)
                return 1
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print("[+] Step 1: Cold boot & CP/NET deployment completed.",
                  flush=True)
        else:
            print("[+] Step 1: Cold boot complete (--skip-deploy).",
                  flush=True)

        ram_drv = detect_ram_drive_letter(drv)
        if not ram_drv:
            return 1

        cycle_num = 0
        while True:
            elapsed = time.monotonic() - t_start
            if cycle_num > 0 and elapsed >= args.duration_seconds:
                break
            if args.max_cycles > 0 and cycle_num >= args.max_cycles:
                break

            cycle_num += 1
            c_start = time.monotonic()
            ok = (
                step2_stage_sentinel_and_hibernate(
                    drv, cycle_num, ram_drv, baseline_free_kb
                )
                and step3_core24k_help_find_replace(drv, cycle_num)
                and step4_block_ops_and_hibern_exit(drv, cycle_num, ram_drv)
                and step5_verify_ramdrv_and_cf_fidelity(
                    drv, cycle_num, ram_drv, core24k_exp
                )
            )
            c_dur = round(time.monotonic() - c_start, 2)
            cycle_log.append({
                "cycle": cycle_num,
                "status": "PASS" if ok else "FAIL",
                "duration_s": c_dur,
            })
            if ok:
                cycles_passed += 1
                tot_el = time.monotonic() - t_start
                print(f"[+] Cycle {cycle_num} PASSED in {c_dur:.2f}s "
                      f"(elapsed={tot_el:.1f}s / {args.duration_seconds}s)",
                      flush=True)
            else:
                cycles_failed += 1
                print(f"[-] Cycle {cycle_num} FAILED in {c_dur:.2f}s!",
                      flush=True)
                break

    finally:
        try:
            drv.close()
        except Exception:
            pass
        if not args.keep_power_on:
            print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                  flush=True)
            pdu.power_off()

    total_elapsed = time.monotonic() - t_start
    report = {
        "suite": "hibern_core_soak_hil",
        "ram_drive": ram_drv,
        "elapsed_s": round(total_elapsed, 2),
        "cycles_passed": cycles_passed,
        "cycles_failed": cycles_failed,
        "baseline_free_kb": baseline_free_kb[0] if baseline_free_kb else None,
        "cycles": cycle_log,
    }
    if args.report_json:
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if cycles_failed == 0 and cycles_passed > 0:
        print(f"[+] All HIBERN+Core Soak ({cycles_passed}/{cycles_passed} "
              f"cycles, RAM drive {ram_drv}:) tests PASSED in "
              f"{total_elapsed:.2f}s!", flush=True)
        return 0

    print(f"[-] HIBERN+Core Soak FAILED ({cycles_passed} passed, "
          f"{cycles_failed} failed) in {total_elapsed:.2f}s!", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
