#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: 16-Slot Plugin Bank Exhaustion & Swap.

Exercises all 16 plugin slots (SLOT0..SLOT15 mixing 4 KB, 8 KB, 16 KB, and
32 KB binaries), Ctrl+P 8-row (80x24) vs 16-row (120x40) geometry, real
512 KB Far RAM exhaustion (OOM) & recovery, non-zero-slot RES/DYN hot-swap,
3 ms UART jitter modal hygiene, and 512-byte PLUGIN.CFG persistence on
physical RC2014 silicon (Drive J:, Port A :7001, Port B :7002, APC PDU
Outlet 1):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, 14 distinct plugins (4K/8K/16K/32K), and 512-byte
          16-slot 16SCFG.ORG.
  Step 2: Reset PLUGIN.CFG from 16SCFG.ORG, launch SE.COM, record constant
          Free KB baseline (96 KB), and validate Ctrl+P context modal in
          80x24 (8 visible rows + 3 ms jitter scroll/PgDn) and 120x40 (all
          16 slots [00]..[15] visible simultaneously).
  Step 3: Validate Tier 1 Plugin Manager (Loaded: [16/16], 80x24 wrap
          scroll, 120x40 full 16-row view) and 16/16 Slots Full alert
          dismissal under 3 ms UART jitter without CSI tail leakage.
  Step 4: Force real Far RAM exhaustion by toggling 3x 32 KB plugins
          (FILEMGR, Z80ASM, SECZ80 -> Free: 96->64->32->0 KB) RESIDENT,
          attempt a 4th 32 KB plugin (BIGPLUG) to verify clean OOM alert
          and intact slot metadata, free one bank and confirm BIGPLUG
          loads, then return all 4 to DYNAMIC (restoring Free: 96 KB).
  Step 5: Unload Slot 00 (leaving Slot 00 empty), test 3 ms jitter modal
          hygiene on Unload/Save popups, toggle Slot 11 (ROT13) to
          RESIDENT and verify it stays in Slot 11 (zero slot teleport),
          reload Slot 00, save 512-byte PLUGIN.CFG via [S], execute Slot
          15 WORDCNT.OVL dynamically in Editor, verify constant Free KB,
          and exit cleanly to J>.
  Step 6: Verify 512-byte PLUGIN.CFG persistence at J> and Port A
          XMODEM-CRC deterministic SHA-256 verification.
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

SLOT_MANIFEST = [
    ("FILEMGR.PRL", b"FILEMGR"),
    ("Z80ASM.PRL", b"Z80ASM"),
    ("SECZ80.PRL", b"SECZ80"),
    ("BIGPLUG.PRL", b"BIGPLUG"),
    ("HALFPLUG.PRL", b"HALFPLUG"),
    ("TERM.PRL", b"TERM"),
    ("MIDPLUG.PRL", b"MIDPLUG"),
    ("BEAUTIFY.PRL", b"BEAUTIFY"),
    ("ASMCONV.PRL", b"ASMCONV"),
    ("MARKDOWN.PRL", b"MARKDOWN"),
    ("CPNET.PRL", b"CPNET"),
    ("ROT13.PRL", b"ROT13"),
    ("RUNCOM.PRL", b"RUNCOM"),
    ("WORDCNT.OVL", b"WORDCNT"),
    ("ROT13.PRL", b"ROT13"),
    ("WORDCNT.OVL", b"WORDCNT"),
]


def build_16slot_cfg() -> bytes:
    """Build 512-byte 16-slot PLUGIN.CFG with all 16 slots DYNAMIC."""
    lines = [
        f"SLOT{idx}={fname},DYNAMIC"
        for idx, (fname, _) in enumerate(SLOT_MANIFEST)
    ]
    raw = ("\r\n".join(lines) + "\r\n").encode("ascii")
    if len(raw) < 512:
        raw += b"\x1a" * (512 - len(raw))
    return raw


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
    """Transmit multi-byte ANSI CSI sequence with 3 ms inter-byte jitter."""
    for byte in seq:
        drv.write(bytes([byte]))
        time.sleep(jitter)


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


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, timeout: float = 25.0
) -> tuple:
    """Execute a CP/M CCP command on Drive J: and wait for J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def parse_free_kb(plain: bytes):
    """Extract last Free: <N> KB reading from plain screen output."""
    matches = FREE_KB_RE.findall(plain)
    return int(matches[-1]) if matches else None


def move_pm_cursor(
    drv: SerialDriver, seq: bytes, steps: int
) -> tuple:
    """Move Plugin Manager selection cursor with 3 ms jitter arrow steps."""
    plain = b""
    for _ in range(steps):
        drv.drain(0.12)
        send_jitter_seq(drv, seq, jitter=0.003)
        _, plain, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=12.0)
        if not ok:
            return plain, False
    return plain, True


def toggle_display_mode(drv: SerialDriver, target_marker: bytes) -> tuple:
    """Toggle SE.COM 80x24 / 120x40 mode from Splash via Config ('c')."""
    drv.drain(0.2)
    drv.write(b"c")
    _, p_cfg, ok = read_plain_until(drv, b"Toggle Option", timeout=15.0)
    if not ok:
        return False, f"SE Config not reached. Buffer: {repr(p_cfg[-250:])}"
    drv.drain(0.15)
    drv.write(b"1")
    _, p_t, ok_t = read_plain_until(drv, target_marker, timeout=15.0)
    if not ok_t:
        return False, (
            f"Mode toggle to {target_marker!r} failed. "
            f"Buffer: {repr(p_t[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_sp, ok_sp = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_sp:
        return False, (
            f"Return to Splash from Config failed. "
            f"Buffer: {repr(p_sp[-250:])}"
        )
    return True, p_sp


def run_single_cycle(
    drv: SerialDriver,
    cycle: int,
    baseline_free_kb: list,
    baseline_cfg_sha: list,
) -> tuple:
    """Execute one complete 6-step 16-slot bank soak cycle."""
    tag = f"[Cycle {cycle}]"

    # ------------------------------------------------------------------
    # Step 2: Reset 16-slot PLUGIN.CFG & validate Ctrl+P 80x24 / 120x40
    # ------------------------------------------------------------------
    print(
        f"[*] Step 2: {tag} Resetting 16-slot PLUGIN.CFG & testing Ctrl+P "
        "8-row (80x24) vs 16-row (120x40) geometry...",
        flush=True,
    )
    for cmd in ("ERA PLUGIN.CFG", "A:PIP J:PLUGIN.CFG=J:16SCFG.ORG"):
        plain, ok = send_cpm_cmd(drv, cmd, timeout=25.0)
        if not ok:
            return False, (
                f"Step 2: '{cmd}' timed out. Buffer: {repr(plain[-250:])}"
            )

    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp, ok_sp = read_plain_until(drv, b"for about", timeout=35.0)
    if not ok_sp:
        return False, (
            f"Step 2: SE.COM splash not reached. Buffer: {repr(p_sp[-300:])}"
        )
    free_kb = parse_free_kb(p_sp)
    if free_kb is None:
        return False, (
            f"Step 2: Free KB missing on splash. Buffer: {repr(p_sp[-300:])}"
        )
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        return False, (
            f"Step 2: Splash Free KB drift: {free_kb} vs {baseline_free_kb[0]}"
        )

    # 80x24 Ctrl+P: verify [00]..[07] visible, [08]..[15] hidden
    drv.drain(0.2)
    drv.write(b"\x10")
    _, p_cp80, ok_cp80 = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok_cp80:
        return False, (
            f"Step 2: 80x24 Ctrl+P failed to open. "
            f"Buffer: {repr(p_cp80[-350:])}"
        )
    for idx in range(8):
        mk = f"[{idx:02d}]".encode("ascii")
        if mk not in p_cp80:
            return False, (
                f"Step 2: 80x24 Ctrl+P missing {mk!r}. "
                f"Buffer: {repr(p_cp80[-400:])}"
            )
    for idx in range(8, 16):
        mk = f"[{idx:02d}]".encode("ascii")
        if mk in p_cp80:
            return False, (
                f"Step 2: 80x24 Ctrl+P unexpectedly showed {mk!r}. "
                f"Buffer: {repr(p_cp80[-400:])}"
            )

    # Scroll Down x8 under 3 ms jitter to reveal [08] + PgDn jitter test
    p_sc = b""
    for _ in range(8):
        drv.drain(0.1)
        send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
        _, p_sc, ok_sc = read_plain_until(drv, b"[ESC]=Exit", timeout=12.0)
        if not ok_sc:
            return False, (
                f"Step 2: 80x24 Ctrl+P scroll failed. "
                f"Buffer: {repr(p_sc[-300:])}"
            )
    if b">[08]" not in p_sc:
        return False, (
            f"Step 2: 80x24 Ctrl+P did not scroll to >[08]. "
            f"Buffer: {repr(p_sc[-400:])}"
        )
    drv.drain(0.1)
    send_jitter_seq(drv, b"\x1b[6~", jitter=0.003)
    time.sleep(0.25)
    leak_cp = strip_ansi(drv.drain(0.2))
    if b"for about" in leak_cp:
        return False, (
            f"Step 2: 80x24 Ctrl+P aborted on 3 ms PgDn jitter! "
            f"Buffer: {repr(leak_cp[-250:])}"
        )

    drv.write(b"\x1b")
    _, p_b1, ok_b1 = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_b1:
        return False, (
            f"Step 2: ESC from 80x24 Ctrl+P failed. "
            f"Buffer: {repr(p_b1[-250:])}"
        )

    # Switch to 120x40 via Splash hotkey '2' and verify Ctrl+P shows 16 rows
    drv.drain(0.2)
    drv.write(b"2")
    _, p_120s, ok_120s = read_plain_until(drv, b"120x40", timeout=20.0)
    if not ok_120s:
        return False, (
            f"Step 2: Failed switching Splash to 120x40. "
            f"Buffer: {repr(p_120s[-250:])}"
        )
    drv.drain(0.2)
    drv.write(b"\x10")
    _, p_cp120, ok_cp120 = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok_cp120:
        return False, (
            f"Step 2: 120x40 Ctrl+P failed to open. "
            f"Buffer: {repr(p_cp120[-350:])}"
        )
    for idx in range(16):
        mk = f"[{idx:02d}]".encode("ascii")
        if mk not in p_cp120:
            return False, (
                f"Step 2: 120x40 Ctrl+P missing {mk!r} (expected all 16 "
                f"slots visible). Buffer: {repr(p_cp120[-450:])}"
            )
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_b2, ok_b2 = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_b2:
        return False, (
            f"Step 2: ESC from 120x40 Ctrl+P failed. "
            f"Buffer: {repr(p_b2[-250:])}"
        )

    ok_80, res_80 = toggle_display_mode(drv, b"80x24")
    if not ok_80:
        return False, f"Step 2: {res_80}"

    print(
        f"[+] Step 2: {tag} Ctrl+P 8-row (80x24) & full 16-row (120x40) "
        f"geometry + 3 ms jitter passed (Free: {baseline_free_kb[0]} KB).",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 3: Tier 1 Plugin Manager (16/16), 120x40 view, & Full Alert
    # ------------------------------------------------------------------
    print(
        f"[*] Step 3: {tag} Verifying Tier 1 Plugin Manager 16/16 slots, "
        "wrap scroll, 120x40 16-row view, & Slots Full jitter alert...",
        flush=True,
    )
    drv.drain(0.2)
    drv.write(b"p")
    _, p_pm, ok_pm = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok_pm or b"Loaded: [16/16]" not in p_pm:
        return False, (
            f"Step 3: Plugin Manager Loaded: [16/16] missing. "
            f"Buffer: {repr(p_pm[-450:])}"
        )

    # Wrap Up (00 -> 15) and Wrap Down (15 -> 00) under 3 ms UART jitter
    p_s15, ok_s15 = move_pm_cursor(drv, b"\x1b[A", 1)
    if not ok_s15 or b">[15] WORDCNT" not in p_s15:
        return False, (
            f"Step 3: Wrap Up to >[15] WORDCNT failed. "
            f"Buffer: {repr(p_s15[-400:])}"
        )
    p_s0, ok_s0 = move_pm_cursor(drv, b"\x1b[B", 1)
    if not ok_s0 or b">[00] FILEMGR" not in p_s0:
        return False, (
            f"Step 3: Wrap Down to >[00] FILEMGR failed. "
            f"Buffer: {repr(p_s0[-400:])}"
        )

    # Trigger 16/16 Slots Full alert ('l') and dismiss with 3 ms '\x1b[A'
    drv.drain(0.15)
    drv.write(b"l")
    _, p_full, ok_full = read_plain_until(
        drv, b"Press any key to continue", timeout=15.0
    )
    if not ok_full:
        return False, (
            f"Step 3: 16/16 Slots Full alert popup did not appear. "
            f"Buffer: {repr(p_full[-350:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_af, ok_af = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    time.sleep(0.4)
    p_af += strip_ansi(drv.drain(0.25))
    if not ok_af:
        return False, (
            f"Step 3: Slots Full alert did not return to Plugin Manager. "
            f"Buffer: {repr(p_af[-300:])}"
        )
    if b"File Manager" in p_af or b"Press any key" in p_af:
        return False, (
            "Step 3: Slots Full alert leaked '[A' CSI tail on 3 ms jitter "
            f"(triggered About!). Buffer: {repr(p_af[-350:])}"
        )

    # Verify 120x40 Plugin Manager displays all 16 slots [00]..[15] at once
    drv.write(b"q")
    read_plain_until(drv, b"for about", timeout=20.0)
    drv.drain(0.15)
    drv.write(b"2")
    read_plain_until(drv, b"120x40", timeout=20.0)
    drv.drain(0.15)
    drv.write(b"p")
    _, p_pm120, ok_pm120 = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok_pm120:
        return False, (
            f"Step 3: 120x40 Plugin Manager failed. "
            f"Buffer: {repr(p_pm120[-350:])}"
        )
    for idx in range(16):
        mk = f"[{idx:02d}]".encode("ascii")
        if mk not in p_pm120:
            return False, (
                f"Step 3: 120x40 Plugin Manager missing {mk!r}. "
                f"Buffer: {repr(p_pm120[-450:])}"
            )
    drv.write(b"q")
    read_plain_until(drv, b"for about", timeout=20.0)
    ok_80b, res_80b = toggle_display_mode(drv, b"80x24")
    if not ok_80b:
        return False, f"Step 3: {res_80b}"

    print(
        f"[+] Step 3: {tag} Tier 1 Plugin Manager 16/16, 120x40 all-16 view, "
        "& Slots Full 3 ms jitter hygiene passed.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 4: Real 512 KB Far RAM Bank Exhaustion (OOM) & Bank Recovery
    # ------------------------------------------------------------------
    print(
        f"[*] Step 4: {tag} Stressing Far RAM bank exhaustion (3x 32 KB -> "
        "0 KB free, 4th 32 KB OOM recovery, & bank release)...",
        flush=True,
    )
    drv.drain(0.2)
    drv.write(b"p")
    _, p_pm2, ok_pm2 = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok_pm2:
        return False, (
            f"Step 4: Re-enter Plugin Manager failed. "
            f"Buffer: {repr(p_pm2[-250:])}"
        )

    # Toggle Slots 00 (FILEMGR), 01 (Z80ASM), 02 (SECZ80) to RESIDENT
    expected_free = [
        baseline_free_kb[0] - 32,
        baseline_free_kb[0] - 64,
        baseline_free_kb[0] - 96,
    ]
    for slot_idx, exp_kb in enumerate(expected_free):
        if slot_idx > 0:
            _, ok_mv = move_pm_cursor(drv, b"\x1b[B", 1)
            if not ok_mv:
                return False, f"Step 4: Cursor move to Slot {slot_idx} failed."
        drv.drain(0.15)
        drv.write(b"m")
        _, p_res, ok_res = read_plain_until(drv, b"[ESC]=Exit", timeout=35.0)
        got_kb = parse_free_kb(p_res)
        if not ok_res or got_kb != exp_kb:
            return False, (
                f"Step 4: Slot {slot_idx:02d} RESIDENT load expected "
                f"Free: {exp_kb} KB, got {got_kb}. "
                f"Buffer: {repr(p_res[-400:])}"
            )

    # Attempt 4th 32 KB plugin (Slot 03 BIGPLUG) while Free: 0 KB -> OOM!
    _, ok_m3 = move_pm_cursor(drv, b"\x1b[B", 1)
    if not ok_m3:
        return False, "Step 4: Cursor move to Slot 03 (BIGPLUG) failed."
    drv.drain(0.15)
    drv.write(b"m")
    _, p_oom, ok_oom = read_plain_until(
        drv, b"Press any key to continue", timeout=25.0
    )
    if not ok_oom:
        return False, (
            "Step 4: 4th 32 KB RESIDENT toggle at Free: 0 KB did not display "
            f"an OOM alert popup! Buffer: {repr(p_oom[-400:])}"
        )
    # Dismiss OOM alert with 3 ms jitter '\x1b[A' -> zero leak!
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_oom_r, ok_oom_r = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    time.sleep(0.35)
    p_oom_r += strip_ansi(drv.drain(0.25))
    if not ok_oom_r or b">[03] BIGPLUG" not in p_oom_r:
        return False, (
            f"Step 4: Post-OOM Plugin Manager state invalid. "
            f"Buffer: {repr(p_oom_r[-400:])}"
        )
    if b"Press any key" in p_oom_r:
        return False, (
            "Step 4: OOM alert leaked '[A' CSI tail on 3 ms jitter! "
            f"Buffer: {repr(p_oom_r[-350:])}"
        )

    # Free Slot 02 (SECZ80) -> Free: 32 KB, then load Slot 03 (BIGPLUG)!
    _, ok_u2 = move_pm_cursor(drv, b"\x1b[A", 1)
    if not ok_u2:
        return False, "Step 4: Cursor move Up to Slot 02 failed."
    drv.drain(0.15)
    drv.write(b"m")
    _, p_f2, ok_f2 = read_plain_until(drv, b"[ESC]=Exit", timeout=25.0)
    if not ok_f2 or parse_free_kb(p_f2) != expected_free[1]:
        return False, (
            f"Step 4: Freeing Slot 02 expected Free: {expected_free[1]} KB, "
            f"got {parse_free_kb(p_f2)}. Buffer: {repr(p_f2[-350:])}"
        )

    _, ok_d3 = move_pm_cursor(drv, b"\x1b[B", 1)
    if not ok_d3:
        return False, "Step 4: Cursor move Down to Slot 03 failed."
    drv.drain(0.15)
    drv.write(b"m")
    _, p_b3, ok_b3 = read_plain_until(drv, b"[ESC]=Exit", timeout=35.0)
    if not ok_b3 or parse_free_kb(p_b3) != expected_free[2]:
        return False, (
            f"Step 4: Loading Slot 03 (BIGPLUG) after freeing Slot 02 "
            f"failed (got Free: {parse_free_kb(p_b3)} KB). "
            f"Buffer: {repr(p_b3[-400:])}"
        )

    # Release all 3 resident 32 KB slots (03, 01, 00) -> restore 96 KB
    for steps_up, exp_kb in (
        (0, expected_free[1]),
        (2, expected_free[0]),
        (1, baseline_free_kb[0]),
    ):
        if steps_up:
            _, ok_up = move_pm_cursor(drv, b"\x1b[A", steps_up)
            if not ok_up:
                return False, "Step 4: Up move during bank release failed."
        drv.drain(0.15)
        drv.write(b"m")
        _, p_rel, ok_rel = read_plain_until(drv, b"[ESC]=Exit", timeout=25.0)
        if not ok_rel or parse_free_kb(p_rel) != exp_kb:
            return False, (
                f"Step 4: Bank release expected Free: {exp_kb} KB, got "
                f"{parse_free_kb(p_rel)}. Buffer: {repr(p_rel[-350:])}"
            )

    print(
        f"[+] Step 4: {tag} Far RAM exhaustion (96->64->32->0 KB), OOM alert "
        f"& 3 ms jitter recovery, swap, & release to {baseline_free_kb[0]} "
        "KB passed.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 5: Slot-Index Preservation on [M], Unload/Save Jitter, & Exec
    # ------------------------------------------------------------------
    print(
        f"[*] Step 5: {tag} Testing non-zero-slot [M] index preservation, "
        "Unload/Save 3 ms jitter hygiene, [S] 512B save, & Slot 15 exec...",
        flush=True,
    )
    # At Slot 00: open Unload prompt, test 3 ms jitter '\x1b[A' (no leak!)
    drv.drain(0.15)
    drv.write(b"u")
    _, p_uc, ok_uc = read_plain_until(drv, b"Unload Slot 00?", timeout=15.0)
    if not ok_uc:
        return False, (
            f"Step 5: Unload Slot 00? prompt missing. "
            f"Buffer: {repr(p_uc[-300:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.35)
    p_uc_lk = strip_ansi(drv.drain(0.25))
    if b"File Manager" in p_uc_lk or b"Press any key" in p_uc_lk:
        return False, (
            "Step 5: Unload Slot 00? leaked '[A' CSI tail on 3 ms jitter! "
            f"Buffer: {repr(p_uc_lk[-300:])}"
        )
    # If '\x1b[A' stayed in Unload modal, cancel cleanly with 'n'
    if b"[ESC]=Exit" not in p_uc_lk:
        drv.write(b"n")
        _, p_uc2, ok_uc2 = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
        if not ok_uc2:
            return False, (
                f"Step 5: Cancel Unload Slot 00? failed. "
                f"Buffer: {repr(p_uc2[-250:])}"
            )

    # Actually unload Slot 00 -> leaves Slot 00 EMPTY, Loaded: [15/16]
    drv.drain(0.15)
    drv.write(b"u")
    read_plain_until(drv, b"Unload Slot 00?", timeout=15.0)
    drv.write(b"y")
    _, p_u0, ok_u0 = read_plain_until(drv, b"Loaded: [15/16]", timeout=20.0)
    if not ok_u0 or b">[00] (empty slot)" not in p_u0:
        return False, (
            f"Step 5: Unload Slot 00 failed. Buffer: {repr(p_u0[-400:])}"
        )

    # Navigate Up x5 (00 -> 15 -> 14 -> 13 -> 12 -> 11 ROT13) while Slot 00
    # is EMPTY and toggle [M] -> Slot 11 MUST stay in Slot 11 (no teleport!)
    p_s11, ok_s11 = move_pm_cursor(drv, b"\x1b[A", 5)
    if not ok_s11 or b">[11] ROT13" not in p_s11:
        return False, (
            f"Step 5: Navigate to >[11] ROT13 failed. "
            f"Buffer: {repr(p_s11[-400:])}"
        )
    drv.drain(0.15)
    drv.write(b"m")
    _, p_11r, ok_11r = read_plain_until(drv, b"[ESC]=Exit", timeout=25.0)
    if (
        not ok_11r
        or b">[11] ROT13" not in p_11r
        or b"[RESIDENT]" not in p_11r
    ):
        return False, (
            "Step 5: Slot 11 [M] to RESIDENT failed or teleported out of "
            f"Slot 11! Buffer: {repr(p_11r[-450:])}"
        )
    # Toggle Slot 11 back to DYNAMIC
    drv.drain(0.15)
    drv.write(b"m")
    _, p_11d, ok_11d = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok_11d or b">[11] ROT13" not in p_11d or b"[RESIDENT]" in p_11d:
        return False, (
            f"Step 5: Slot 11 [M] back to DYNAMIC failed. "
            f"Buffer: {repr(p_11d[-400:])}"
        )

    # Move Down x5 back to Slot 00 (empty), reload FILEMGR.PRL -> [16/16]
    p_e0, ok_e0 = move_pm_cursor(drv, b"\x1b[B", 5)
    if not ok_e0 or b">[00] (empty slot)" not in p_e0:
        return False, (
            f"Step 5: Slot 00 did not remain empty after Slot 11 [M] "
            f"(slot teleport!). Buffer: {repr(p_e0[-400:])}"
        )
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_br, ok_br = read_plain_until(drv, b"Load Plugin", timeout=15.0)
    if not ok_br:
        return False, (
            f"Step 5: Load Plugin prompt on Slot 00 failed. "
            f"Buffer: {repr(p_br[-250:])}"
        )
    send_slow(drv, b"\x08" * 20 + b"FILEMGR.PRL\r", delay=0.025)
    _, p_rl, ok_rl = read_plain_until(drv, b"Loaded: [16/16]", timeout=35.0)
    if not ok_rl or b">[00] FILEMGR" not in p_rl:
        return False, (
            f"Step 5: Reload FILEMGR.PRL into Slot 00 failed. "
            f"Buffer: {repr(p_rl[-400:])}"
        )

    # Save 512-byte 16-slot PLUGIN.CFG via [S] & dismiss with 3 ms '\x1b[A'
    drv.drain(0.15)
    drv.write(b"s")
    _, p_sv, ok_sv = read_plain_until(
        drv, b"Press any key to continue", timeout=20.0
    )
    if not ok_sv or b"saved" not in p_sv.lower():
        return False, (
            f"Step 5: [S] save PLUGIN.CFG popup failed. "
            f"Buffer: {repr(p_sv[-300:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_sv2, ok_sv2 = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    time.sleep(0.35)
    p_sv2 += strip_ansi(drv.drain(0.25))
    if not ok_sv2:
        return False, (
            f"Step 5: Return to Plugin Manager after [S] failed. "
            f"Buffer: {repr(p_sv2[-300:])}"
        )
    if b"File Manager" in p_sv2 or b"Press any key" in p_sv2:
        return False, (
            "Step 5: Save PLUGIN.CFG popup leaked '[A' CSI tail on 3 ms "
            f"jitter! Buffer: {repr(p_sv2[-350:])}"
        )

    # Exit Plugin Manager -> verify constant Free KB -> Editor Slot 15 exec
    drv.write(b"q")
    _, p_sp2, ok_sp2 = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_sp2 or parse_free_kb(p_sp2) != baseline_free_kb[0]:
        return False, (
            f"Step 5: Splash Free KB mismatch ({parse_free_kb(p_sp2)} vs "
            f"{baseline_free_kb[0]}). Buffer: {repr(p_sp2[-300:])}"
        )

    drv.drain(0.15)
    drv.write(b"e")
    _, p_ed, ok_ed = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
    if not ok_ed:
        return False, (
            f"Step 5: Enter Editor failed. Buffer: {repr(p_ed[-250:])}"
        )
    send_slow(drv, b"Sixteen slot bank soak verification line\r", delay=0.025)
    drv.drain(0.2)
    drv.write(b"\x10")
    _, p_cpe, ok_cpe = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok_cpe:
        return False, (
            f"Step 5: Editor Ctrl+P failed. Buffer: {repr(p_cpe[-300:])}"
        )
    # Wrap Up once to select last matching editor plugin (Slot 15 WORDCNT)
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_w15, ok_w15 = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
    if not ok_w15 or b">[15] WORDCNT" not in p_w15:
        return False, (
            f"Step 5: Editor Ctrl+P wrap Up to >[15] WORDCNT failed. "
            f"Buffer: {repr(p_w15[-400:])}"
        )
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_wc, ok_wc = read_plain_until(
        drv, b"Document Statistics", timeout=25.0
    )
    if not ok_wc:
        return False, (
            f"Step 5: Slot 15 WORDCNT dynamic execution failed. "
            f"Buffer: {repr(p_wc[-350:])}"
        )
    drv.drain(0.15)
    drv.write(b" ")
    read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
    drv.write(b"\x1b")
    read_plain_until(drv, b"^K: Editor keys", timeout=15.0)

    # Clean exit from Editor to J>
    drv.drain(0.15)
    drv.write(b"\x11")
    _, p_q, ok_q = read_plain_until(drv, b"Save changes?", timeout=15.0)
    if not ok_q:
        return False, (
            f"Step 5: Save changes? prompt missing. "
            f"Buffer: {repr(p_q[-250:])}"
        )
    drv.write(b"n")
    _, p_j, ok_j = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok_j:
        return False, (
            f"Step 5: Clean exit to J> failed. Buffer: {repr(p_j[-250:])}"
        )

    print(
        f"[+] Step 5: {tag} Slot 11 index preservation, Unload/Save 3 ms "
        f"jitter, 512B [S] save, Slot 15 WORDCNT, & Free: "
        f"{baseline_free_kb[0]} KB passed.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 6: 512-Byte PLUGIN.CFG Persistence & Port A XMODEM SHA-256
    # ------------------------------------------------------------------
    print(
        f"[*] Step 6: {tag} Verifying 512-byte PLUGIN.CFG at J> & pulling "
        "via Port A XMODEM-CRC...",
        flush=True,
    )
    out_t, ok_t = send_cpm_cmd(drv, "TYPE PLUGIN.CFG", timeout=25.0)
    if (
        not ok_t
        or b"SLOT0=FILEMGR.PRL,DYNAMIC" not in out_t
        or b"SLOT15=WORDCNT.OVL,DYNAMIC" not in out_t
    ):
        return False, (
            f"Step 6: TYPE PLUGIN.CFG missing SLOT0 or SLOT15. "
            f"Buffer: {repr(out_t[-400:])}"
        )

    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_16slot_xm_") as xtmp:
        dest = os.path.join(xtmp, "PLUGIN.CFG")
        if not receive_file_xmodem(deployer, "PLUGIN.CFG", dest):
            return False, "Step 6: XMODEM pull of PLUGIN.CFG failed."
        with open(dest, "rb") as fp:
            cfg_bytes = fp.read()
        if (
            len(cfg_bytes) != 512
            or b"SLOT0=FILEMGR.PRL,DYNAMIC" not in cfg_bytes
            or b"SLOT11=ROT13.PRL,DYNAMIC" not in cfg_bytes
            or b"SLOT15=WORDCNT.OVL,DYNAMIC" not in cfg_bytes
        ):
            return False, (
                f"Step 6: XMODEM PLUGIN.CFG integrity mismatch "
                f"(len={len(cfg_bytes)}). Tail: {repr(cfg_bytes[-120:])}"
            )
        cfg_sha = hashlib.sha256(cfg_bytes).hexdigest()
        if not baseline_cfg_sha:
            baseline_cfg_sha.append(cfg_sha)
        elif cfg_sha != baseline_cfg_sha[0]:
            return False, (
                f"Step 6: PLUGIN.CFG SHA-256 drift: "
                f"{cfg_sha[:12]} vs {baseline_cfg_sha[0][:12]}"
            )

    print(
        f"[+] Step 6: {tag} 512-byte 16-slot PLUGIN.CFG verified & XMODEM "
        f"SHA-256 ({cfg_sha[:12]}...) passed.",
        flush=True,
    )
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: 16-Slot Plugin Bank Exhaustion."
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
        "--deploy-plugin-only", action="store_true",
        help="Deploy only PLUGIN.PRL (and SE.COM if --with-se) to Drive J:.",
    )
    parser.add_argument(
        "--with-se", action="store_true",
        help="Include SE.COM alongside PLUGIN.PRL with --deploy-plugin-only.",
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
    unique_plugs = []
    seen = set()
    for fname, _ in SLOT_MANIFEST:
        if fname not in seen:
            seen.add(fname)
            unique_plugs.append(fname)

    required = [se_bin, plug_bin] + [
        os.path.join(REPO_ROOT, "plugins", nm) for nm in unique_plugs
    ]
    for path in required:
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary: {path}", flush=True)
            return 1

    t_start = time.monotonic()
    pdu = PDUManager()
    drv_a = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )

    baseline_free_kb = []
    baseline_cfg_sha = []
    report = {
        "suite": "16slot_bank_soak_hil",
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: 16-SLOT PLUGIN BANK EXHAUSTION & HOT-SWAP",
          flush=True)
    cap = args.max_cycles if args.max_cycles > 0 else "unlimited"
    print(f"  Duration Target : {args.duration_seconds}s | Max Cycles : {cap}",
          flush=True)
    print("=" * 72, flush=True)

    try:
        print(
            "[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
            "staging 16-slot plugin assets...",
            flush=True,
        )
        drv_a.open()
        ctrl = RC2014Controller(drv_a, pdu_manager=pdu, target_drive="J:")
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        if not args.skip_deploy:
            with tempfile.TemporaryDirectory(prefix="hil_16s_stg_") as tmp:
                cfg_p = os.path.join(tmp, "16SCFG.ORG")
                with open(cfg_p, "wb") as fp:
                    fp.write(build_16slot_cfg())

                if args.deploy_plugin_only:
                    payload = [(plug_bin, "PLUGIN.PRL")]
                    if args.with_se:
                        payload.insert(0, (se_bin, "SE.COM"))
                else:
                    payload = [
                        (se_bin, "SE.COM"),
                        (plug_bin, "PLUGIN.PRL"),
                        (cfg_p, "16SCFG.ORG"),
                    ]
                    for nm in unique_plugs:
                        payload.append(
                            (os.path.join(REPO_ROOT, "plugins", nm), nm)
                        )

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
                    print(
                        "[-] Step 1: CP/NET deployment to J: failed.",
                        flush=True,
                    )
                    return 1
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print(
                f"[+] Step 1: Deployed {len(payload)} asset(s) to J: and "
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
            ok, detail = run_single_cycle(
                drv_a, cycle, baseline_free_kb, baseline_cfg_sha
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
                    f"(elapsed={elapsed:.1f}s / {args.duration_seconds}s)",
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
        drv_a.close()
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
    report["baseline_cfg_sha"] = (
        baseline_cfg_sha[0] if baseline_cfg_sha else None
    )
    if args.report_json:
        os.makedirs(
            os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
        )
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] 16-Slot Bank Soak finished with {report['cycles_failed']} "
            f"failure(s) across {report['cycles_passed']} passed cycle(s) "
            f"in {total_elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All 16-Slot Plugin Bank Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in "
        f"{total_elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
