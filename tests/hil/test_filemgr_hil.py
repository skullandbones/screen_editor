#!/usr/bin/env python3
"""HIL Test Suite: FILEMGR.PRL End-to-End & Endurance Soak on RC2014.

Validates FILEMGR.PRL (32KB Far RAM, DYNAMIC) and RESIDENT CPNET.PRL VFS
integration inside SE.COM on physical RC2014 hardware over 115200-baud UART:
  1. Power-on/cold boot and verified deployment to Drive J: via CP/NET.
  2. 80x24 split-pane launch via Ctrl+P and Ctrl+K Help overlay.
  3. Pane cycling (TAB), Swap (X), and Drive/User logging (L -> J1/J0).
  4. Tagging (T, ^T, ^U) and Sort cycling (Name/Ext/Size).
  5. Wildcard Filter (F) and Quick Viewer ASCII/Hex toggle (V/H/Q).
  6. Copy-onto-self safety guard, Copy (C), Rename (R), Move (M),
     Delete cancel/confirm (D -> N/Y), and Batch Tagged Delete.
  7. Dual-pane cross-user copy (J0: -> J1:), view, and cleanup.
  8. CPNET.PRL RESIDENT VFS browse (CPNET:/), remote view, and CPNET:->J: copy.
  9. Local J:->CPNET: copy with host SHA-256 check, remote Rename & Delete.
 10. 120x40 3-pane Stats Panel, direct [E] edit into SE.COM (API +119),
     and clean return to CP/M J> prompt.

Supports single-pass validation (default) and multi-hour endurance soak runs
via --duration-seconds (e.g. --duration-seconds 7200 for a 2-hour soak).
"""

import argparse
import hashlib
import json
import os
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
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver


CRASH_SIGS = (b"BDOS ERR", b"Bdos Err", b"Boot [", b"RomWBW", b"HBIOS")


def sha256_bytes(data: bytes) -> str:
    """Return hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def check_crash(buf: bytes) -> bytes:
    """Return matched crash signature bytes if present, else empty bytes."""
    for sig in CRASH_SIGS:
        if sig in buf:
            return sig
    return b""


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.02) -> None:
    """Write bytes to RC2014 UART with safe inter-byte pacing."""
    for b in data:
        drv.write(bytes([b]))
        time.sleep(delay)


def open_filemgr_from_splash(drv: SerialDriver, wait_marker: bytes,
                             timeout: float = 25.0) -> tuple[bool, bytes]:
    """Invoke FILEMGR.PRL (SLOT1) from SE.COM Splash Screen via Ctrl+P."""
    drv.drain(0.25)
    drv.write(b"\x10")
    out_cp = drv.read_until(b"FILEMGR", timeout=15.0)
    if b"FILEMGR" not in out_cp:
        return False, out_cp
    drv.drain(0.2)
    drv.write(b"1")
    time.sleep(0.2)
    drv.write(b"\r")
    out_fm = drv.read_until(wait_marker, timeout=timeout)
    out_fm += drv.drain(0.35)
    if wait_marker not in out_fm:
        return False, out_fm
    return True, out_fm


def apply_filter(drv: SerialDriver, mask: str, expect: bytes,
                 timeout: float = 20.0) -> tuple[bool, bytes]:
    """Open Filter prompt ('F'), submit mask, wait for full redraw."""
    drv.drain(0.25)
    drv.write(b"f")
    out_p = drv.read_until(b"Filter Mask", timeout=10.0)
    if b"Filter Mask" not in out_p:
        return False, out_p
    drv.drain(0.2)
    send_slow(drv, mask.encode("ascii") + b"\r", delay=0.04)
    # Always wait for Row 24 status bar so modal echo never triggers early
    out_f = drv.read_until(b"FILEMGR.PRL", timeout=timeout)
    out_f += drv.drain(0.35)
    return (expect in out_f), out_f


def log_drive(drv: SerialDriver, spec: str, expect: bytes,
              timeout: float = 25.0) -> tuple[bool, bytes]:
    """Open Log Drive prompt ('L'), submit drive/volume, wait for redraw."""
    drv.drain(0.25)
    drv.write(b"l")
    out_p = drv.read_until(b"Log Drive", timeout=10.0)
    if b"Log Drive" not in out_p:
        return False, out_p
    drv.drain(0.2)
    send_slow(drv, spec.encode("ascii") + b"\r", delay=0.04)
    out_l = drv.read_until(b"FILEMGR.PRL", timeout=timeout)
    out_l += drv.drain(0.35)
    return (expect in out_l), out_l


def run_single_cycle(
    drv: SerialDriver,
    host_dir: str,
    netsrc_bytes: bytes,
    cycle_idx: int,
) -> tuple[bool, str]:
    """Execute Steps 2..10 end-to-end against FILEMGR.PRL on physical Z80."""
    tag = f"[Cycle {cycle_idx}]"
    expected_sha = sha256_bytes(netsrc_bytes)

    # Clean any stale host output files before cycle
    for stale in ("NETOUT.TXT", "NETREN.TXT"):
        p = os.path.join(host_dir, stale)
        if os.path.exists(p):
            os.remove(p)

    # ------------------------------------------------------------------
    # Step 2: Launch SE.COM, open FILEMGR.PRL (80x24), verify Help (^K)
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Launching SE.COM and FILEMGR.PRL (80x24)...",
          flush=True)
    drv.reset_buffers()
    send_slow(drv, b"SE\r")
    out_sp = drv.read_until(b"for about", timeout=20.0)
    if b"for about" not in out_sp:
        msg = f"SE splash missing. Buffer: {repr(out_sp[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    ok, out_fm = open_filemgr_from_splash(drv, b"FILEMGR.PRL", timeout=25.0)
    if (not ok or b"[FILEMGR]" not in out_fm or b"80x24" not in out_fm
            or b"Src:J0:" not in out_fm):
        msg = f"FILEMGR 80x24 UI incomplete. Buffer: {repr(out_fm[-300:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    sig = check_crash(out_fm)
    if sig:
        msg = f"Crash signature {sig!r} during launch."
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    # Verify Ctrl+K Help overlay
    drv.write(b"\x0b")
    out_h = drv.read_until(b"return to File Manager", timeout=10.0)
    if (b"Keyboard Reference & Usage Guide" not in out_h
            or b"return to File Manager" not in out_h):
        msg = f"Help overlay missing. Buffer: {repr(out_h[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    drv.drain(0.2)
    drv.write(b" ")
    out_hb = drv.read_until(b"[FILEMGR]", timeout=10.0)
    if b"[FILEMGR]" not in out_hb:
        msg = f"Return from Help failed. Buffer: {repr(out_hb[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    print(f"[+] Step 2: {tag} 80x24 launch and Ctrl+K Help verified.",
          flush=True)

    # ------------------------------------------------------------------
    # Step 3: Pane Cycling (TAB), Swap (X), and Drive/User Log (J1/J0)
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Testing TAB panes, Swap (X), and Log (J1/J0)...",
          flush=True)
    for exp_pane in (b"Pane:Dst", b"Pane:Tree", b"Pane:Src"):
        drv.drain(0.15)
        drv.write(b"\t")
        out_p = drv.read_until(exp_pane, timeout=10.0)
        if exp_pane not in out_p:
            msg = f"Expected {exp_pane!r}. Buffer: {repr(out_p[-250:])}"
            print(f"[-] Step 3: {tag} {msg}", flush=True)
            return False, f"Step 3: {msg}"

    # Swap Src/Dst twice to verify state invariance
    drv.drain(0.15)
    drv.write(b"x")
    out_sw = drv.read_until(b"[FILEMGR]", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"x")
    out_sw2 = drv.read_until(b"[FILEMGR]", timeout=10.0)
    if b"[FILEMGR]" not in out_sw or b"[FILEMGR]" not in out_sw2:
        msg = f"Pane swap failed. Buffer: {repr(out_sw2[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"

    ok, out_j1 = log_drive(drv, "J1", b"J1:", timeout=15.0)
    if not ok:
        msg = f"Log J1 failed. Buffer: {repr(out_j1[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    ok, out_j0 = log_drive(drv, "J0", b"Src:J0:", timeout=15.0)
    if not ok:
        msg = f"Restore J0 failed. Buffer: {repr(out_j0[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    print(f"[+] Step 3: {tag} TAB panes, Swap, and J1/J0 logging verified.",
          flush=True)

    # ------------------------------------------------------------------
    # Step 4: Tagging (T, ^T, ^U) and Sort Cycling (Ext/Size/Name)
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Testing Tag (T/^T/^U) and Sort (S)...",
          flush=True)
    drv.drain(0.2)
    drv.write(b"t")
    out_t1 = drv.read_until(b"Tag:1", timeout=10.0)
    if b"Tag:1" not in out_t1:
        msg = f"Single tag failed. Buffer: {repr(out_t1[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    drv.drain(0.2)
    drv.write(b"\x14")  # Ctrl+T Tag All
    out_ta = drv.read_until(b"Tag:", timeout=10.0)
    out_ta += drv.drain(0.25)
    if b"Tag:0" in out_ta or b"Tag:1 " in out_ta:
        msg = f"Ctrl+T Tag All failed. Buffer: {repr(out_ta[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    drv.drain(0.2)
    drv.write(b"\x15")  # Ctrl+U Untag All
    out_tu = drv.read_until(b"Tag:0", timeout=10.0)
    if b"Tag:0" not in out_tu:
        msg = f"Ctrl+U Untag All failed. Buffer: {repr(out_tu[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    for exp_sort in (b"Sort:Ext", b"Sort:Size", b"Sort:Name"):
        drv.drain(0.15)
        drv.write(b"s")
        out_s = drv.read_until(exp_sort, timeout=10.0)
        if exp_sort not in out_s:
            msg = (f"Sort cycle missed {exp_sort!r}. "
                   f"Buffer: {repr(out_s[-250:])}")
            print(f"[-] Step 4: {tag} {msg}", flush=True)
            return False, f"Step 4: {msg}"
    print(f"[+] Step 4: {tag} Tagging and Sort cycling verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 5: Wildcard Filter ('F') & Quick Viewer ASCII/Hex ('V'/'H')
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Testing Filter (FM1.TXT) and ASCII/Hex View...",
          flush=True)
    ok, out_f = apply_filter(drv, "FM1.TXT", b"Files:1")
    if not ok or b"FM1" not in out_f:
        msg = f"Filter FM1.TXT failed. Buffer: {repr(out_f[-250:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    drv.write(b"v")
    out_v = drv.read_until(b"FM1_CANARY_LINE_01", timeout=12.0)
    if b"[FILEMGR VIEW]" not in out_v or b"FM1_CANARY_LINE_01" not in out_v:
        msg = f"ASCII viewer failed. Buffer: {repr(out_v[-300:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    drv.drain(0.2)
    drv.write(b"h")
    out_hx = drv.read_until(b"Mode: HEX", timeout=10.0)
    if b"Mode: HEX" not in out_hx:
        msg = f"HEX view toggle failed. Buffer: {repr(out_hx[-250:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    drv.drain(0.2)
    drv.write(b"h")
    out_as = drv.read_until(b"Mode: ASCII", timeout=10.0)
    if b"Mode: ASCII" not in out_as:
        msg = f"ASCII toggle back failed. Buffer: {repr(out_as[-250:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    drv.drain(0.2)
    drv.write(b"q")
    out_vq = drv.read_until(b"[FILEMGR]", timeout=10.0)
    if b"[FILEMGR]" not in out_vq:
        msg = f"Viewer exit failed. Buffer: {repr(out_vq[-250:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"
    print(f"[+] Step 5: {tag} Filter and ASCII/Hex viewer verified.",
          flush=True)

    # ------------------------------------------------------------------
    # Step 6: Self-Copy Guard, Copy, Rename, Move, Cancel-Del & Batch Del
    # ------------------------------------------------------------------
    print(f"[*] Step 6: {tag} Testing Self-Copy Guard, Copy/Ren/Mov/Del...",
          flush=True)
    # Self-copy guard (explicit identical name FM1.TXT on J0: -> J0:)
    drv.drain(0.2)
    drv.write(b"c")
    out_cp = drv.read_until(b"Copy To", timeout=10.0)
    if b"Copy To" not in out_cp:
        msg = f"Copy prompt missing. Buffer: {repr(out_cp[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    send_slow(drv, b"FM1.TXT\r")
    out_sf = drv.read_until(b"Cannot Copy/Move Onto Self", timeout=10.0)
    if b"Cannot Copy/Move Onto Self" not in out_sf:
        msg = f"Self-copy guard missing. Buffer: {repr(out_sf[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.2)
    drv.write(b" ")
    drv.read_until(b"[FILEMGR]", timeout=10.0)

    # Copy FM1.TXT -> FMCOPY.TXT
    drv.drain(0.2)
    drv.write(b"c")
    drv.read_until(b"Copy To", timeout=10.0)
    drv.drain(0.15)
    send_slow(drv, b"FMCOPY.TXT\r")
    drv.read_until(b"[FILEMGR]", timeout=15.0)

    ok, out_c1 = apply_filter(drv, "FMCOPY.TXT", b"FMCOPY")
    if not ok:
        msg = f"FMCOPY.TXT not created. Buffer: {repr(out_c1[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Rename FMCOPY.TXT -> FMREN.TXT
    drv.write(b"r")
    out_rp = drv.read_until(b"Rename To", timeout=10.0)
    if b"Rename To" not in out_rp:
        msg = f"Rename prompt missing. Buffer: {repr(out_rp[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    send_slow(drv, b"FMREN.TXT\r")
    drv.read_until(b"[FILEMGR]", timeout=15.0)

    ok, out_r1 = apply_filter(drv, "FMREN.TXT", b"FMREN")
    if not ok:
        msg = (f"FMREN.TXT not listed after rename. "
               f"Buffer: {repr(out_r1[-250:])}")
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Move FMREN.TXT -> FMMOV.TXT
    drv.write(b"m")
    out_mp = drv.read_until(b"Move To", timeout=10.0)
    if b"Move To" not in out_mp:
        msg = f"Move prompt missing. Buffer: {repr(out_mp[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    send_slow(drv, b"FMMOV.TXT\r")
    drv.read_until(b"[FILEMGR]", timeout=15.0)

    ok, out_m1 = apply_filter(drv, "FMMOV.TXT", b"FMMOV")
    if not ok:
        msg = f"FMMOV.TXT not listed after move. Buffer: {repr(out_m1[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Delete cancel ('N'), then confirm ('Y')
    drv.write(b"d")
    out_dp = drv.read_until(b"Confirm File Deletion", timeout=10.0)
    if b"Confirm File Deletion" not in out_dp:
        msg = f"Delete modal missing. Buffer: {repr(out_dp[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    drv.write(b"n")
    out_dn = drv.read_until(b"FMMOV", timeout=10.0)
    if b"FMMOV" not in out_dn:
        msg = f"Delete cancel dropped FMMOV. Buffer: {repr(out_dn[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    drv.drain(0.2)
    drv.write(b"d")
    drv.read_until(b"Confirm File Deletion", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"y")
    out_dy = drv.read_until(b"(No matching files)", timeout=15.0)
    if b"(No matching files)" not in out_dy:
        msg = f"Delete confirm failed. Buffer: {repr(out_dy[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Batch tagged delete: copy FM1 -> FMB1.TXT, FM2 -> FMB2.TXT, tag & del
    ok, _ = apply_filter(drv, "FM1.TXT", b"FM1")
    if not ok:
        return False, "Step 6: Filter FM1.TXT for batch failed"
    drv.write(b"c")
    drv.read_until(b"Copy To", timeout=10.0)
    drv.drain(0.15)
    send_slow(drv, b"FMB1.TXT\r")
    drv.read_until(b"[FILEMGR]", timeout=15.0)

    ok, _ = apply_filter(drv, "FM2.ASM", b"FM2")
    if not ok:
        return False, "Step 6: Filter FM2.ASM for batch failed"
    drv.write(b"c")
    drv.read_until(b"Copy To", timeout=10.0)
    drv.drain(0.15)
    send_slow(drv, b"FMB2.TXT\r")
    drv.read_until(b"[FILEMGR]", timeout=15.0)

    ok, out_fb = apply_filter(drv, "FMB*.TXT", b"Files:2")
    if not ok:
        msg = f"Batch filter FMB*.TXT failed. Buffer: {repr(out_fb[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.write(b"\x14")  # Ctrl+T Tag All -> Tag:2
    out_bt = drv.read_until(b"Tag:2", timeout=10.0)
    if b"Tag:2" not in out_bt:
        msg = f"Batch tag 2 failed. Buffer: {repr(out_bt[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    drv.write(b"d")
    drv.read_until(b"Confirm File Deletion", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"y")
    out_bd = drv.read_until(b"(No matching files)", timeout=15.0)
    if b"(No matching files)" not in out_bd:
        msg = f"Batch delete failed. Buffer: {repr(out_bd[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    print(f"[+] Step 6: {tag} Self-copy guard, Copy/Ren/Mov/Del & Batch Del "
          f"verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 7: Dual-Pane Cross-User Copy (J0: -> J1:), Dst Ren & Delete
    # ------------------------------------------------------------------
    print(f"[*] Step 7: {tag} Testing dual-pane J0: -> J1: copy & Dst ops...",
          flush=True)
    ok, _ = apply_filter(drv, "FM1*.TXT", b"FM1")
    if not ok:
        return False, "Step 7: Filter FM1*.TXT failed"

    # Switch to Dst pane, log J1, switch back to Src
    drv.write(b"\t")
    drv.read_until(b"Pane:Dst", timeout=10.0)
    ok, out_dj1 = log_drive(drv, "J1", b"Dst:J1:", timeout=15.0)
    if not ok:
        msg = f"Dst log J1 failed. Buffer: {repr(out_dj1[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    drv.write(b"\t")
    drv.read_until(b"Pane:Tree", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"\t")
    drv.read_until(b"Pane:Src", timeout=10.0)

    # Copy FM1.TXT (Enter = same name) from Src J0: to Dst J1:
    drv.drain(0.2)
    drv.write(b"c")
    drv.read_until(b"Copy To", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"\r")
    out_xu = drv.read_until(b"[FILEMGR]", timeout=20.0)
    if b"Cannot Copy/Move Onto Self" in out_xu:
        msg = "Cross-user J0->J1 hit false self-copy guard."
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    # Switch to Dst (J1:), verify FM1.TXT, view canary, rename & delete
    drv.drain(0.2)
    drv.write(b"\t")
    out_dchk = drv.read_until(b"Pane:Dst", timeout=10.0)
    out_dchk += drv.drain(0.3)
    if b"FM1" not in out_dchk:
        msg = f"FM1.TXT missing on Dst J1:. Buffer: {repr(out_dchk[-300:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    drv.write(b"v")
    out_dv = drv.read_until(b"FM1_CANARY_LINE_01", timeout=12.0)
    if b"FM1_CANARY_LINE_01" not in out_dv:
        msg = f"J1:FM1.TXT view mismatch. Buffer: {repr(out_dv[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    drv.drain(0.15)
    drv.write(b"q")
    drv.read_until(b"[FILEMGR]", timeout=10.0)

    # Rename J1:FM1.TXT -> J1:FM1DST.TXT from Dst pane (Bug 2.1.123 guard)
    drv.drain(0.2)
    drv.write(b"r")
    drv.read_until(b"Rename To", timeout=10.0)
    drv.drain(0.15)
    send_slow(drv, b"FM1DST.TXT\r")
    out_dr = drv.read_until(b"FM1DST", timeout=15.0)
    out_dr += drv.drain(0.25)
    if b"FM1DST" not in out_dr:
        msg = f"Dst rename J1:FM1DST.TXT failed. Buffer: {repr(out_dr[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    # Delete J1:FM1DST.TXT from Dst pane (must not touch Src J0:FM1.TXT)
    drv.drain(0.2)
    drv.write(b"d")
    drv.read_until(b"Confirm File Deletion", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"y")
    out_dd = drv.read_until(b"FILEMGR.PRL", timeout=15.0)
    if b"Files:0" not in out_dd:
        msg = f"Dst delete J1:FM1DST.TXT failed. Buffer: {repr(out_dd[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    # Restore Dst to J0, return to Src, and assert J0:FM1.TXT is intact
    ok, _ = log_drive(drv, "J0", b"Dst:J0:", timeout=15.0)
    if not ok:
        return False, "Step 7: Failed restoring Dst to J0"
    drv.write(b"\t")
    drv.read_until(b"Pane:Tree", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"\t")
    drv.read_until(b"Pane:Src", timeout=10.0)
    ok, out_s_intact = apply_filter(drv, "FM1.TXT", b"Files:1")
    if not ok:
        msg = (f"Src J0:FM1.TXT lost after Dst ops (Bug 2.1.123). "
               f"Buffer: {repr(out_s_intact[-250:])}")
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    apply_filter(drv, "*.*", b"Mask:*.*")
    print(f"[+] Step 7: {tag} Cross-user J0: -> J1: copy, Dst View/Ren/Del & "
          f"Src preservation verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 8: CP/NET RESIDENT VFS Browse, Remote View, Copy CPNET: -> J:
    # ------------------------------------------------------------------
    print(f"[*] Step 8: {tag} Testing CPNET:/ browse, view & CPNET:->J:...",
          flush=True)
    ok, out_cn = log_drive(drv, "CPNET:", b"NETSRC", timeout=25.0)
    if not ok or b"| CPNET |" not in out_cn:
        msg = f"CPNET:/ browse failed. Buffer: {repr(out_cn[-350:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"

    ok, out_nf = apply_filter(drv, "NETSRC.TXT", b"NETSRC")
    if not ok:
        msg = f"CPNET filter NETSRC.TXT failed. Buffer: {repr(out_nf[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"

    drv.write(b"v")
    out_nv = drv.read_until(b"NETSRC_CANARY_01", timeout=20.0)
    if b"NETSRC_CANARY_01" not in out_nv:
        msg = f"CPNET remote view failed. Buffer: {repr(out_nv[-300:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    drv.drain(0.15)
    drv.write(b"q")
    drv.read_until(b"[FILEMGR]", timeout=10.0)

    # Copy CPNET:NETSRC.TXT -> J0:NETIN.TXT
    drv.drain(0.2)
    drv.write(b"c")
    out_nc = drv.read_until(b"Copy To", timeout=10.0)
    if b"Copy To" not in out_nc:
        msg = f"CPNET copy prompt missing. Buffer: {repr(out_nc[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    drv.drain(0.15)
    send_slow(drv, b"NETIN.TXT\r")
    out_nc2 = drv.read_until(b"[FILEMGR]", timeout=30.0)
    if b"[FILEMGR]" not in out_nc2:
        msg = f"CPNET->J: copy timed out. Buffer: {repr(out_nc2[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"

    # Switch to J0: and verify NETIN.TXT arrived intact
    ok, _ = log_drive(drv, "J0", b"J0:", timeout=15.0)
    if not ok:
        return False, "Step 8: Return to J0 after CPNET copy failed"
    ok, out_ni = apply_filter(drv, "NETIN.TXT", b"NETIN")
    if not ok:
        msg = f"NETIN.TXT missing on J0:. Buffer: {repr(out_ni[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    drv.write(b"v")
    out_niv = drv.read_until(b"NETSRC_CANARY_01", timeout=12.0)
    if b"NETSRC_CANARY_01" not in out_niv:
        msg = f"NETIN.TXT content mismatch. Buffer: {repr(out_niv[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    drv.drain(0.15)
    drv.write(b"q")
    drv.read_until(b"[FILEMGR]", timeout=10.0)
    print(f"[+] Step 8: {tag} CPNET:/ browse, view & CPNET:->J: verified.",
          flush=True)

    # ------------------------------------------------------------------
    # Step 9: Copy J: -> CPNET:, Host SHA-256, Remote Rename & Delete
    # ------------------------------------------------------------------
    print(f"[*] Step 9: {tag} Testing J:->CPNET: copy, SHA-256, Ren & Del...",
          flush=True)
    drv.drain(0.2)
    drv.write(b"c")
    drv.read_until(b"Copy To", timeout=10.0)
    drv.drain(0.15)
    send_slow(drv, b"CPNET:NETOUT.TXT\r")
    out_up = drv.read_until(b"[FILEMGR]", timeout=30.0)
    if b"[FILEMGR]" not in out_up:
        msg = f"J:->CPNET: copy timed out. Buffer: {repr(out_up[-250:])}"
        print(f"[-] Step 9: {tag} {msg}", flush=True)
        return False, f"Step 9: {msg}"

    out_host_path = os.path.join(host_dir, "NETOUT.TXT")
    if not os.path.isfile(out_host_path):
        msg = f"NETOUT.TXT missing on Linux host dir {host_dir}."
        print(f"[-] Step 9: {tag} {msg}", flush=True)
        return False, f"Step 9: {msg}"
    with open(out_host_path, "rb") as fp:
        got_raw = fp.read()
    got_trimmed = got_raw.split(b"\x1a", 1)[0]
    got_sha = sha256_bytes(got_trimmed)
    if got_sha != expected_sha:
        msg = (f"SHA-256 mismatch on NETOUT.TXT: got={got_sha[:16]} "
               f"exp={expected_sha[:16]} len={len(got_trimmed)}")
        print(f"[-] Step 9: {tag} {msg}", flush=True)
        return False, f"Step 9: {msg}"

    # Switch to CPNET:, rename NETOUT.TXT -> NETREN.TXT, then delete it
    ok, out_c2 = log_drive(drv, "CPNET:", b"CPNET", timeout=25.0)
    if not ok:
        msg = f"Log CPNET: for remote ren/del failed. {repr(out_c2[-250:])}"
        print(f"[-] Step 9: {tag} {msg}", flush=True)
        return False, f"Step 9: {msg}"
    ok, out_no = apply_filter(drv, "NETOUT.TXT", b"NETOUT")
    if not ok:
        msg = f"NETOUT.TXT not listed on CPNET:. Buffer: {repr(out_no[-250:])}"
        print(f"[-] Step 9: {tag} {msg}", flush=True)
        return False, f"Step 9: {msg}"

    drv.write(b"r")
    drv.read_until(b"Rename To", timeout=10.0)
    drv.drain(0.15)
    send_slow(drv, b"NETREN.TXT\r")
    drv.read_until(b"[FILEMGR]", timeout=20.0)

    ren_host_path = os.path.join(host_dir, "NETREN.TXT")
    if not os.path.isfile(ren_host_path) or os.path.exists(out_host_path):
        msg = "CPNET remote rename failed on Linux host filesystem."
        print(f"[-] Step 9: {tag} {msg}", flush=True)
        return False, f"Step 9: {msg}"

    ok, _ = apply_filter(drv, "NETREN.TXT", b"NETREN")
    if not ok:
        return False, "Step 9: NETREN.TXT not listed on CPNET: after rename"
    drv.write(b"d")
    drv.read_until(b"Confirm File Deletion", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"y")
    drv.read_until(b"[FILEMGR]", timeout=20.0)
    if os.path.exists(ren_host_path):
        msg = "CPNET remote delete did not remove NETREN.TXT on Linux host."
        print(f"[-] Step 9: {tag} {msg}", flush=True)
        return False, f"Step 9: {msg}"

    # Return to J0:, delete local NETIN.TXT, restore *.*
    ok, _ = log_drive(drv, "J0", b"J0:", timeout=15.0)
    if not ok:
        return False, "Step 9: Failed returning to J0:"
    ok, _ = apply_filter(drv, "NETIN.TXT", b"NETIN")
    if ok:
        drv.write(b"d")
        drv.read_until(b"Confirm File Deletion", timeout=10.0)
        drv.drain(0.15)
        drv.write(b"y")
        drv.read_until(b"[FILEMGR]", timeout=15.0)
    apply_filter(drv, "*.*", b"Mask:*.*")
    print(f"[+] Step 9: {tag} J:->CPNET: SHA-256 ({got_sha[:12]}), remote "
          f"Rename & Delete verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 10: 120x40 3-Pane Stats Panel, [E] Direct Edit, & Clean Exit
    # ------------------------------------------------------------------
    print(f"[*] Step 10: {tag} Testing 120x40 Stats Panel, [E] Edit & Exit...",
          flush=True)
    drv.drain(0.2)
    drv.write(b"q")
    out_q1 = drv.read_until(b"for about", timeout=15.0)
    if b"for about" not in out_q1:
        msg = f"Exit FILEMGR to splash failed. Buffer: {repr(out_q1[-250:])}"
        print(f"[-] Step 10: {tag} {msg}", flush=True)
        return False, f"Step 10: {msg}"

    # Switch SE.COM to 120x40 via Config ('c' -> '1' -> ESC)
    drv.drain(0.2)
    drv.write(b"c")
    drv.read_until(b"Toggle Option", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"1")
    drv.read_until(b"120x40", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"\x1b")
    drv.read_until(b"for about", timeout=12.0)

    ok, out_w = open_filemgr_from_splash(drv, b"TAGGED:", timeout=25.0)
    if (not ok or b"120x40" not in out_w or b"DRIVE :" not in out_w
            or b"TAGGED:" not in out_w):
        msg = f"120x40 3-pane Stats Panel missing. Buffer: {repr(out_w[-350:])}"
        print(f"[-] Step 10: {tag} {msg}", flush=True)
        return False, f"Step 10: {msg}"

    # Tag one file in 120x40 and exit back to splash
    drv.drain(0.2)
    drv.write(b"t")
    drv.read_until(b"Tag:1", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"q")
    drv.read_until(b"for about", timeout=15.0)

    # Restore 80x24 via Config ('c' -> '1' -> ESC)
    drv.drain(0.2)
    drv.write(b"c")
    drv.read_until(b"Toggle Option", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"1")
    drv.read_until(b"80x24", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"\x1b")
    drv.read_until(b"for about", timeout=12.0)

    # Re-launch FILEMGR (80x24), filter FM1.TXT, press 'E' -> open in SE.COM
    ok, _ = open_filemgr_from_splash(drv, b"FILEMGR.PRL", timeout=25.0)
    if not ok:
        return False, "Step 10: Re-launch FILEMGR in 80x24 failed"
    ok, out_f10 = apply_filter(drv, "FM1.TXT", b"Files:1")
    if not ok:
        msg = (f"Filter FM1.TXT before [E] failed. "
               f"Head: {repr(out_f10[:220])} Tail: {repr(out_f10[-220:])}")
        print(f"[-] Step 10: {tag} {msg}", flush=True)
        return False, f"Step 10: {msg}"

    drv.write(b"e")
    out_ed = drv.read_until(b"FM1_CANARY_LINE_01", timeout=20.0)
    out_ed += drv.drain(0.35)
    if b"FM1_CANARY_LINE_01" not in out_ed or b"FM1.TXT" not in out_ed:
        msg = f"Host API +119 [E] edit failed. Buffer: {repr(out_ed[-350:])}"
        print(f"[-] Step 10: {tag} {msg}", flush=True)
        return False, f"Step 10: {msg}"

    # Close document (^W -> Splash) and Quit ('q' -> J>)
    drv.write(b"\x17")
    out_sp2 = drv.read_until(b"for about", timeout=15.0)
    if b"for about" not in out_sp2:
        msg = f"Ctrl+W to splash failed. Buffer: {repr(out_sp2[-250:])}"
        print(f"[-] Step 10: {tag} {msg}", flush=True)
        return False, f"Step 10: {msg}"
    drv.drain(0.2)
    drv.write(b"q")
    out_ex = drv.read_until(b"J>", timeout=15.0)
    if b"J>" not in out_ex:
        msg = f"Clean exit to J> failed. Buffer: {repr(out_ex[-250:])}"
        print(f"[-] Step 10: {tag} {msg}", flush=True)
        return False, f"Step 10: {msg}"
    print(f"[+] Step 10: {tag} 120x40 Stats Panel, [E] Edit & clean J> exit "
          f"verified.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="FILEMGR.PRL End-to-End & Soak HIL Suite on RC2014."
    )
    parser.add_argument(
        "--port-a", default="tcp://172.19.0.1:7001",
        help="RC2014 Port A console endpoint",
    )
    parser.add_argument(
        "--port-b", default="tcp://172.19.0.1:7002",
        help="RC2014 Port B CP/NET aux endpoint",
    )
    parser.add_argument(
        "--duration-seconds", type=int, default=0,
        help="Endurance soak duration in seconds (0 = single cycle)",
    )
    parser.add_argument(
        "--max-cycles", type=int, default=0,
        help="Optional hard cap on soak cycles (0 = unlimited for duration)",
    )
    parser.add_argument(
        "--skip-deploy", action="store_true",
        help="Skip initial CP/NET deployment of binaries/fixtures to J:",
    )
    parser.add_argument(
        "--no-pdu", action="store_true",
        help="Do not manage APC PDU Outlet 1 power automatically",
    )
    parser.add_argument(
        "--keep-power", action="store_true",
        help="Leave RC2014 PDU Outlet 1 powered ON when exiting",
    )
    parser.add_argument(
        "--report-json",
        default=os.path.join(REPO_ROOT, "scratch", "filemgr_hil_report.json"),
        help="Path to write JSON soak summary report",
    )
    args = parser.parse_args()

    t0 = time.monotonic()
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plug_bin = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    cpnet_bin = os.path.join(REPO_ROOT, "plugins", "CPNET.PRL")
    fm_bin = os.path.join(REPO_ROOT, "plugins", "FILEMGR.PRL")
    for path in (se_bin, plug_bin, cpnet_bin, fm_bin):
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing required binary: {path}", flush=True)
            return 1

    pdu = None if args.no_pdu else PDUManager()
    powered_on_by_script = False

    if pdu is not None:
        if not pdu.is_outlet_on():
            if not pdu.power_on():
                print("[-] Step 1: Failed to power ON RC2014 PDU outlet.",
                      flush=True)
                return 1
            powered_on_by_script = True
            time.sleep(3.0)

    drv_a = SerialDriver(endpoint=args.port_a, baudrate=115200, timeout=2.0)
    report = {
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "failures": [],
    }

    try:
        print("[*] Step 1: Connecting to RC2014 Port A and staging J:...",
              flush=True)
        drv_a.open()
        ctrl = RC2014Controller(drv_a, target_drive="J:")
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        with tempfile.TemporaryDirectory(prefix="hil_filemgr_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=CPNET.PRL,RESIDENT\r\n"
                b"SLOT1=FILEMGR.PRL,DYNAMIC\r\n"
                b"SLOT2=\r\nSLOT3=\r\nSLOT4=\r\nSLOT5=\r\n"
                b"SLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)

            fm1_path = os.path.join(tmp, "FM1.TXT")
            with open(fm1_path, "wb") as fp:
                fp.write(
                    b"FM1_CANARY_LINE_01: RC2014 FILEMGR HIL FIXTURE\r\n"
                    b"FM1_CANARY_LINE_02: DUAL PANE & VIEWER TEST\r\n"
                )
            fm2_path = os.path.join(tmp, "FM2.ASM")
            with open(fm2_path, "wb") as fp:
                fp.write(b"; FM2 Z80 ASM FIXTURE\r\n\tLD A,55H\r\n\tRET\r\n")
            fm3_path = os.path.join(tmp, "FM3.DAT")
            with open(fm3_path, "wb") as fp:
                fp.write(bytes(range(32, 127)) * 4 + b"\r\n")

            if not args.skip_deploy:
                deployer = CpnetDeployer(
                    console_driver=drv_a,
                    aux_endpoint=args.port_b,
                    aux_baudrate=115200,
                    target_drive="J:",
                    virtual_drive="K:",
                    cpnet_drive="A:",
                )
                payload = [
                    (se_bin, "SE.COM"),
                    (plug_bin, "PLUGIN.PRL"),
                    (cpnet_bin, "CPNET.PRL"),
                    (fm_bin, "FILEMGR.PRL"),
                    (cfg_path, "PLUGIN.CFG"),
                    (fm1_path, "FM1.TXT"),
                    (fm2_path, "FM2.ASM"),
                    (fm3_path, "FM3.DAT"),
                ]
                if not deployer.deploy_files(
                    payload, verify=True, unmount_after=True
                ):
                    print("[-] Step 1: CP/NET deployment to J: failed.",
                          flush=True)
                    return 1
                # Cold boot to restore full 0xD800 TPA after CPNETLDR
                if not ctrl.cold_boot(timeout=35.0):
                    print("[-] Step 1: Post-deploy cold boot failed.",
                          flush=True)
                    return 1
            print("[+] Step 1: RC2014 booted and J: staged with FILEMGR.PRL.",
                  flush=True)

            # Prepare Linux host CP/NET share directory
            host_dir = os.path.join(tmp, "cpnet_share")
            os.makedirs(host_dir, exist_ok=True)
            netsrc_lines = [
                f"NETSRC_CANARY_{i:02d}: FILEMGR CPNET HIL PAYLOAD!\r\n"
                for i in range(1, 17)
            ]
            netsrc_bytes = "".join(netsrc_lines).encode("ascii")
            with open(os.path.join(host_dir, "NETSRC.TXT"), "wb") as fp:
                fp.write(netsrc_bytes)
            with open(os.path.join(host_dir, "NETBIG.TXT"), "wb") as fp:
                fp.write(netsrc_bytes * 4)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=args.port_b, baudrate=115200,
                verbose=False,
            ):
                soak_start = time.monotonic()
                soak_end = soak_start + max(0, args.duration_seconds)
                cycle = 0
                while True:
                    cycle += 1
                    c_start = time.monotonic()
                    ok, detail = run_single_cycle(
                        drv_a, host_dir, netsrc_bytes, cycle
                    )
                    c_dur = time.monotonic() - c_start
                    elapsed_total = time.monotonic() - soak_start
                    if ok:
                        report["cycles_passed"] += 1
                        print(
                            f"[+] Cycle {cycle} PASSED in {c_dur:.2f}s "
                            f"(total {elapsed_total:.1f}s / "
                            f"{args.duration_seconds}s)",
                            flush=True,
                        )
                    else:
                        report["cycles_failed"] += 1
                        report["failures"].append({
                            "cycle": cycle,
                            "elapsed_s": round(elapsed_total, 2),
                            "detail": detail,
                        })
                        print(
                            f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: "
                            f"{detail}",
                            flush=True,
                        )
                        if args.duration_seconds <= 0:
                            break
                        # Recover via cold boot before continuing soak
                        print(f"[*] Recovering RC2014 via cold boot after "
                              f"Cycle {cycle} failure...", flush=True)
                        if not ctrl.cold_boot(timeout=35.0):
                            print("[-] Recovery cold boot failed; aborting.",
                                  flush=True)
                            break

                    # Persist live report after each cycle
                    os.makedirs(
                        os.path.dirname(os.path.abspath(args.report_json)),
                        exist_ok=True,
                    )
                    with open(args.report_json, "w", encoding="utf-8") as rf:
                        json.dump(report, rf, indent=2)

                    if args.max_cycles > 0 and cycle >= args.max_cycles:
                        break
                    if args.duration_seconds <= 0:
                        break
                    if time.monotonic() >= soak_end:
                        break
    finally:
        drv_a.close()
        if pdu is not None and powered_on_by_script and not args.keep_power:
            pdu.power_off()

    elapsed = time.monotonic() - t0
    report["elapsed_s"] = round(elapsed, 2)
    os.makedirs(
        os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
    )
    with open(args.report_json, "w", encoding="utf-8") as rf:
        json.dump(report, rf, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] FILEMGR HIL finished with {report['cycles_failed']} "
            f"failure(s) across {report['cycles_passed']} passed cycle(s) "
            f"in {elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All FILEMGR HIL tests PASSED ({report['cycles_passed']} "
        f"cycle(s)) in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
