#!/usr/bin/env python3
"""Physical RC2014 HIL & 2-Hour Soak Suite: Z80ASM + Z80DBG + RUNCOM.PRL.

Exercises the complete sandboxed .COM build, Quick-Run, debugging, and
direct-launch toolchain on physical RC2014 Z80/Z180 silicon (Drive J:,
Port A tcp://172.19.0.1:7001, Port B tcp://172.19.0.1:7002):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, Z80ASM.PRL, Z80DBG.PRL, RUNCOM.PRL, PLUGIN.CFG,
          QRHELLO.ASM, QRMATH.ASM, QRARGS.COM, QRHALT.COM, QRLOOP.COM.
  Step 2: SE.COM Editor (QRHELLO.ASM) -> Z80ASM.PRL -> [S] Write .SYM ->
          [R] Quick-Run handoff (EPT_CHAIN_Z80DBG, A=4) -> verify
          QRUN_HELLO_OK and Quick-Run EXITED action bar.
  Step 3: Quick-Run [R] Re-run without rebuilding, [D] transition to
          Z80DBG Debug View, and [Q] clean return to SE.COM Editor Mode.
  Step 4: Standalone RUNCOM.PRL from Editor Mode (no rebuild), [L] Load
          QRARGS.COM via Tier 1 browser, [A] command-line args
          'RC2014 2026', [L] ESC cancel recovery, and [Q] return.
  Step 5: Quick-Run non-normal stop states: QRHALT.COM -> [HALTED: ...]
          and QRLOOP.COM infinite loop -> live Ctrl+C -> [BREAK: ...] ->
          post-break [D] Debug inspection -> [Q] return.
  Step 6: Open QRMATH.ASM -> Z80ASM.PRL [S] .SYM + [D] Debug handoff ->
          [V] VERIFY (Lockstep Native-vs-Sim Oracle on physical silicon)
          -> [B] symbol breakpoint CALC_SUM -> [R]/[S]/[N]/[U]/[R] ->
          verify QRMATH_SUM=55 with zero VFY mismatches -> Ctrl+] & [Q].
  Step 7: Switch to 120x40 Wide IDE -> verify RUNCOM.PRL Action 1 About
          modal geometry & centering -> Splash RUNCOM.PRL browser launch
          in 120x40 -> [D] 120x40 Debug View (Trace Ring + Breakpoints)
          -> [Q] -> restore 80x24.
  Step 8: 80x24 Splash RUNCOM.PRL -> QRHELLO.COM -> [A] cross-target
          switch to QRARGS.COM -> [Q] Splash -> [Q] clean J> CP/M exit.
"""

import argparse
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

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
CUP_RE = re.compile(rb"\x1b\[(\d+);(\d+)H")

QR_BDG_EX = b"[EXITED: R=Run A=Args L=Load D=Debug Q=Exit]"
QR_BDG_HL = b"[HALTED: R=Run A=Args L=Load D=Debug Q=Exit]"
QR_BDG_BR = b"[BREAK:  R=Run A=Args L=Load D=Debug Q=Exit]"

QRHELLO_ASM = (
    "\tORG\t0100H\r\n"
    "START:\r\n"
    "\tLD\tDE,MSG_OK\r\n"
    "\tLD\tC,9\r\n"
    "\tCALL\t0005H\r\n"
    "\tRET\r\n"
    "MSG_OK:\tDB\t\"QRUN_HELLO_OK\",13,10,\"$\"\r\n"
)

QRMATH_ASM = (
    "\tORG\t0100H\r\n"
    "MAIN:\r\n"
    "\tCALL\tCALC_SUM\r\n"
    "\tLD\tB,0\r\n"
    "DIV10:\r\n"
    "\tCP\t10\r\n"
    "\tJR\tC,DIV_DN\r\n"
    "\tSUB\t10\r\n"
    "\tINC\tB\r\n"
    "\tJR\tDIV10\r\n"
    "DIV_DN:\r\n"
    "\tADD\tA,30H\r\n"
    "\tLD\t(DIG_ONES),A\r\n"
    "\tLD\tA,B\r\n"
    "\tADD\tA,30H\r\n"
    "\tLD\t(DIG_TENS),A\r\n"
    "\tLD\tDE,MSG_SUM\r\n"
    "\tLD\tC,9\r\n"
    "\tCALL\t0005H\r\n"
    "\tRET\r\n"
    "CALC_SUM:\r\n"
    "\tXOR\tA\r\n"
    "\tLD\tB,10\r\n"
    "LOOP_ADD:\r\n"
    "\tADD\tA,B\r\n"
    "\tDJNZ\tLOOP_ADD\r\n"
    "\tRET\r\n"
    "MSG_SUM:\r\n"
    "\tDB\t\"QRMATH_SUM=\"\r\n"
    "DIG_TENS:\r\n"
    "\tDB\t\"0\"\r\n"
    "DIG_ONES:\r\n"
    "\tDB\t\"0\",13,10,\"$\"\r\n"
)

# Verified z88dk-z80asm .COM binaries (padded to 128B CP/M sector)
QRARGS_COM = bytes.fromhex(
    "1127010e09cd05002180004678b7280e"
    "23c5e55e0e02cd0500e1c12310f3112d"
    "010e09cd0500c9415247533a240d0a24"
)
QRHALT_COM = bytes.fromhex(
    "1109010e09cd05007651525f48414c545f4d53470d0a24"
)
QRLOOP_COM = bytes.fromhex(
    "110a010e09cd050018fe51525f4c4f4f505f4d53470d0a24"
)


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def pad_sector(data: bytes) -> bytes:
    rem = len(data) % 128
    if rem == 0:
        return data
    return data + (b"\x00" * (128 - rem))


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.04) -> None:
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


def launch_plugin_slot(
    drv: SerialDriver, digit: bytes, action_key: bytes = b"\r"
) -> tuple:
    """Open Ctrl+P popup, select slot digit ('0'..'2'), trigger action."""
    drv.drain(0.2)
    drv.write(b"\x10")
    _, plain_cp, ok = read_plain_until(drv, b"RUNCOM", timeout=15.0)
    if not ok:
        return plain_cp, False
    drv.drain(0.15)
    drv.write(digit)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(action_key)
    return plain_cp, True


def verify_about_modal_coords(
    raw: bytes, cols: int, rows: int
) -> tuple:
    """Verify ABOUT RUNCOM.PRL 56x9 box cursor coordinates are centered."""
    idx = raw.find(b"ABOUT RUNCOM.PRL")
    if idx < 0:
        return False, "ABOUT RUNCOM.PRL header missing"
    # Inspect CUP escapes surrounding the About modal draw
    window = raw[max(0, idx - 256):idx + 512]
    cups = [
        (int(m.group(1)), int(m.group(2)))
        for m in CUP_RE.finditer(window)
    ]
    if not cups:
        return False, "No ANSI CUP coordinates found for About modal"
    exp_col = ((cols - 56) // 2) + 1
    exp_top = ((rows - 9) // 2) + 1
    for r, c in cups:
        if r < 1 or r > rows or c < 1 or c > (cols - 55):
            return False, (
                f"Out-of-bounds About modal CUP ({r},{c}) for "
                f"{cols}x{rows} (expected top={exp_top}, col={exp_col})"
            )
    if not any(c == exp_col for _, c in cups):
        return False, (
            f"About modal column not centered at col={exp_col} "
            f"(observed CUPs: {cups[:10]})"
        )
    return True, f"Centered at col={exp_col} ({len(cups)} rows)"


def run_single_cycle(drv: SerialDriver, cycle_num: int) -> tuple:
    """Execute Steps 2..8 on physical RC2014 hardware."""
    tag = f"[Cycle {cycle_num}]"

    # ------------------------------------------------------------------
    # Step 2: Launch SE QRHELLO.ASM -> Z80ASM [S] .SYM -> [R] Quick-Run
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Assembling QRHELLO.ASM via Z80ASM -> [S] "
          f".SYM -> [R] Quick-Run...", flush=True)
    drv.drain(0.25)
    drv.write(b"\r")
    drv.read_until(b"J>", timeout=8.0)
    drv.drain(0.2)
    send_slow(drv, b"SE QRHELLO.ASM\r")
    _, plain_se, ok = read_plain_until(drv, b"QRUN_HELLO_OK", timeout=30.0)
    if not ok:
        msg = f"SE QRHELLO.ASM load failed. Buf: {repr(plain_se[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    plain_cp, ok_p = launch_plugin_slot(drv, b"0", b"\r")
    if not ok_p:
        msg = f"Ctrl+P Z80ASM launch failed. Buf: {repr(plain_cp[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    _, plain_asm, ok = read_plain_until(drv, b"Write .SYM", timeout=35.0)
    if (not ok or b"[R] Run" not in plain_asm or b"[D] Debug" not in plain_asm
            or b"QRHELLO.COM" not in plain_asm):
        msg = f"Z80ASM Build Report incomplete. Buf: {repr(plain_asm[-300:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    # Export QRHELLO.SYM before chaining via [R]
    drv.drain(0.15)
    drv.write(b"s")
    _, plain_sym, ok = read_plain_until(drv, b"Wrote .SYM", timeout=20.0)
    if not ok:
        msg = f"Z80ASM [S] Write .SYM failed. Buf: {repr(plain_sym[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    # Chain directly into Z80DBG Quick-Run via [R]
    drv.drain(0.15)
    drv.write(b"r")
    _, plain_qr, ok = read_plain_until(drv, QR_BDG_EX, timeout=40.0)
    if not ok or b"QRUN_HELLO_OK" not in plain_qr:
        msg = f"Z80ASM [R] Quick-Run failed. Buf: {repr(plain_qr[-300:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    print(f"[+] Step 2: {tag} Z80ASM [S] .SYM & [R] Quick-Run handoff "
          f"verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 3: Quick-Run [R] Re-Run -> [D] Debug View -> [Q] Editor Mode
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Testing Quick-Run [R] re-run, [D] Debug View, "
          f"& [Q] return...", flush=True)
    drv.drain(0.15)
    drv.write(b"r")
    _, plain_rr, ok = read_plain_until(drv, QR_BDG_EX, timeout=25.0)
    if not ok or b"QRUN_HELLO_OK" not in plain_rr:
        msg = f"Quick-Run [R] re-run failed. Buf: {repr(plain_rr[-300:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"

    drv.drain(0.15)
    drv.write(b"d")
    _, plain_db, ok = read_plain_until(drv, b"[EXITED]", timeout=20.0)
    if not ok or b"QRHELLO.COM" not in plain_db:
        msg = f"[D] Debug View switch failed. Buf: {repr(plain_db[-300:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"

    drv.drain(0.15)
    drv.write(b"q")
    _, plain_ed, ok = read_plain_until(drv, b"QRHELLO.ASM", timeout=20.0)
    if not ok:
        msg = f"[Q] return to Editor failed. Buf: {repr(plain_ed[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    print(f"[+] Step 3: {tag} Quick-Run [R] re-run, [D] Debug View & [Q] "
          f"return verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 4: RUNCOM (No Build) -> [L] QRARGS.COM -> [A] Args -> [L] ESC
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Testing RUNCOM no-build, [L] QRARGS.COM, "
          f"[A] Args & [L] ESC...", flush=True)
    plain_cp2, ok_p2 = launch_plugin_slot(drv, b"2", b"\r")
    if not ok_p2:
        msg = f"Ctrl+P RUNCOM failed. Buf: {repr(plain_cp2[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    _, plain_rc, ok = read_plain_until(drv, QR_BDG_EX, timeout=40.0)
    if not ok or b"QRUN_HELLO_OK" not in plain_rc:
        msg = f"RUNCOM auto-run QRHELLO failed. Buf: {repr(plain_rc[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    # [L] Load QRARGS.COM via Tier 1 browser
    drv.drain(0.15)
    drv.write(b"l")
    _, plain_br, ok = read_plain_until(drv, b"Select .COM", timeout=20.0)
    if not ok:
        msg = f"[L] Tier 1 browser missing. Buf: {repr(plain_br[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.2)
    send_slow(drv, b"QRARGS.COM\r")
    _, plain_a0, ok = read_plain_until(drv, QR_BDG_EX, timeout=30.0)
    if not ok or b"ARGS:" not in plain_a0:
        msg = f"[L] QRARGS.COM run failed. Buf: {repr(plain_a0[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    # [A] Command-line args 'RC2014 2026'
    drv.drain(0.15)
    drv.write(b"a")
    _, plain_am, ok = read_plain_until(drv, b"CMDLINE ARGS", timeout=15.0)
    if not ok:
        msg = f"[A] CMDLINE ARGS modal missing. Buf: {repr(plain_am[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.15)
    send_slow(drv, b"RC2014 2026\r")
    _, plain_a1, ok = read_plain_until(drv, QR_BDG_EX, timeout=30.0)
    if not ok or b"ARGS: RC2014 2026" not in plain_a1:
        msg = f"[A] args echo failed. Buf: {repr(plain_a1[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    # [L] ESC cancel recovery inside Quick-Run
    drv.drain(0.15)
    drv.write(b"l")
    _, plain_lc, ok = read_plain_until(drv, b"Select .COM", timeout=20.0)
    if not ok:
        msg = f"[L] second browser failed. Buf: {repr(plain_lc[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, plain_lr, ok = read_plain_until(drv, QR_BDG_EX, timeout=15.0)
    if not ok or b"ARGS: RC2014 2026" not in plain_lr:
        msg = f"[L] ESC cancel recovery failed. Buf: {repr(plain_lr[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    drv.drain(0.15)
    drv.write(b"q")
    _, plain_ed4, ok = read_plain_until(drv, b"QRHELLO.ASM", timeout=20.0)
    if not ok:
        msg = f"Step 4 [Q] return failed. Buf: {repr(plain_ed4[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    print(f"[+] Step 4: {tag} RUNCOM no-build, [L] QRARGS, [A] args & [L] "
          f"ESC cancel verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 5: Quick-Run HALTED (QRHALT.COM) & Live BREAK (QRLOOP.COM)
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Testing Quick-Run HALTED & live Ctrl+C "
          f"BREAK stop states...", flush=True)
    plain_cp5, ok_p5 = launch_plugin_slot(drv, b"2", b"\r")
    if not ok_p5:
        msg = f"Step 5 RUNCOM failed. Buf: {repr(plain_cp5[-250:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"
    read_plain_until(drv, QR_BDG_EX, timeout=35.0)

    # Load QRHALT.COM -> expect QR_HALT_MSG + [HALTED: ...]
    drv.drain(0.15)
    drv.write(b"l")
    read_plain_until(drv, b"Select .COM", timeout=20.0)
    drv.drain(0.2)
    send_slow(drv, b"QRHALT.COM\r")
    _, plain_hl, ok = read_plain_until(drv, QR_BDG_HL, timeout=30.0)
    if not ok or b"QR_HALT_MSG" not in plain_hl:
        msg = f"QRHALT.COM HALTED badge failed. Buf: {repr(plain_hl[-300:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    # Load QRLOOP.COM -> wait for QR_LOOP_MSG -> send Ctrl+C -> [BREAK: ...]
    drv.drain(0.15)
    drv.write(b"l")
    read_plain_until(drv, b"Select .COM", timeout=20.0)
    drv.drain(0.2)
    send_slow(drv, b"QRLOOP.COM\r")
    _, plain_lp, ok = read_plain_until(drv, b"QR_LOOP_MSG", timeout=30.0)
    if not ok:
        msg = f"QRLOOP.COM start missing. Buf: {repr(plain_lp[-300:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"
    time.sleep(0.35)
    drv.write(b"\x03")  # Ctrl+C interrupt
    _, plain_br, ok = read_plain_until(drv, QR_BDG_BR, timeout=20.0)
    if not ok:
        msg = f"QRLOOP.COM Ctrl+C BREAK failed. Buf: {repr(plain_br[-300:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    # Post-break [D] Debug inspection -> verify [PAUSED] + QRLOOP.COM
    drv.drain(0.15)
    drv.write(b"d")
    _, plain_bd, ok = read_plain_until(drv, b"[PAUSED]", timeout=20.0)
    if not ok or b"QRLOOP.COM" not in plain_bd:
        msg = f"Post-BREAK [D] Debug failed. Buf: {repr(plain_bd[-300:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    drv.drain(0.15)
    drv.write(b"q")
    _, plain_ed5, ok = read_plain_until(drv, b"QRHELLO.ASM", timeout=20.0)
    if not ok:
        msg = f"Step 5 [Q] return failed. Buf: {repr(plain_ed5[-250:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"
    print(f"[+] Step 5: {tag} Quick-Run HALTED, live Ctrl+C BREAK & "
          f"post-break [D] verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 6: QRMATH.ASM -> Z80ASM [S]+[D] -> VERIFY Lockstep + BP/Step
    # ------------------------------------------------------------------
    print(f"[*] Step 6: {tag} Testing Z80ASM [D] Debug + VERIFY Lockstep "
          f"Oracle on QRMATH.ASM...", flush=True)
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        msg = f"Ctrl+W to splash failed. Buf: {repr(plain_sp[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    drv.drain(0.2)
    drv.write(b"o")
    _, plain_op, ok = read_plain_until(
        drv, b"Enter filename to open:", timeout=20.0
    )
    if not ok:
        msg = f"Splash Open File UI failed. Buf: {repr(plain_op[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.2)
    send_slow(drv, b"QRMATH.ASM\r")
    _, plain_qm, ok = read_plain_until(drv, b"QRMATH.ASM", timeout=25.0)
    if not ok:
        msg = f"Opening QRMATH.ASM failed. Buf: {repr(plain_qm[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    plain_cp6, ok_p6 = launch_plugin_slot(drv, b"0", b"\r")
    if not ok_p6:
        msg = f"Z80ASM on QRMATH failed. Buf: {repr(plain_cp6[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    _, plain_a6, ok = read_plain_until(drv, b"Write .SYM", timeout=35.0)
    if not ok or b"QRMATH.COM" not in plain_a6:
        msg = f"QRMATH Build Report failed. Buf: {repr(plain_a6[-300:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Write QRMATH.SYM then press [D] to hand off to Z80DBG Debug View
    drv.drain(0.15)
    drv.write(b"s")
    _, plain_s6, ok = read_plain_until(drv, b"Wrote .SYM", timeout=20.0)
    if not ok:
        msg = f"QRMATH [S] Write .SYM failed. Buf: {repr(plain_s6[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    drv.write(b"d")
    _, plain_d6, ok = read_plain_until(drv, b"[PAUSED]", timeout=35.0)
    if not ok or b"QRMATH.COM" not in plain_d6 or b"[NAT]" not in plain_d6:
        msg = f"Z80ASM [D] Debug handoff failed. Buf: {repr(plain_d6[-300:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Switch to [VFY] (VERIFY Lockstep Oracle) on physical Z80/Z180 silicon
    drv.drain(0.15)
    drv.write(b"v")
    _, plain_vf, ok = read_plain_until(drv, b"[VFY]", timeout=15.0)
    if not ok:
        msg = f"[V] switch to [VFY] failed. Buf: {repr(plain_vf[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Set symbol breakpoint on CALC_SUM
    drv.drain(0.15)
    drv.write(b"b")
    _, plain_bp, ok = read_plain_until(drv, b"TOGGLE BREAKPOINT", timeout=15.0)
    if not ok:
        msg = f"[B] BP modal missing. Buf: {repr(plain_bp[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    send_slow(drv, b"CALC_SUM\r")
    _, plain_bs, ok = read_plain_until(drv, b"BP set at", timeout=15.0)
    if not ok:
        msg = f"Symbol BP CALC_SUM failed. Buf: {repr(plain_bs[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Run in VERIFY Lockstep mode -> hit CALC_SUM breakpoint
    drv.drain(0.15)
    drv.write(b"r")
    _, plain_bh, ok = read_plain_until(drv, b"Breakpoint hit", timeout=25.0)
    if not ok or b"VFY @" in plain_bh:
        msg = f"VERIFY BP hit failed/mismatch. Buf: {repr(plain_bh[-300:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Step Into [S], Step Over [N], Step Out [U] in VERIFY Lockstep mode
    for key, label in ((b"s", "Step Into"), (b"n", "Step Over"),
                       (b"u", "Step Out")):
        drv.drain(0.15)
        drv.write(key)
        _, plain_st, ok = read_plain_until(drv, b"[PAUSED]", timeout=20.0)
        if not ok or b"VFY @" in plain_st:
            msg = f"VERIFY {label} failed. Buf: {repr(plain_st[-250:])}"
            print(f"[-] Step 6: {tag} {msg}", flush=True)
            return False, f"Step 6: {msg}"

    # Run to completion in VERIFY Lockstep -> expect QRMATH_SUM=55
    drv.drain(0.15)
    drv.write(b"r")
    _, plain_dn, ok = read_plain_until(
        drv, b"[EXITED: Ctrl+] Debug]", timeout=30.0
    )
    if not ok or b"QRMATH_SUM=55" not in plain_dn or b"VFY @" in plain_dn:
        msg = f"VERIFY QRMATH_SUM=55 failed. Buf: {repr(plain_dn[-300:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Ctrl+] -> Debug View -> [Q] -> QRMATH.ASM
    drv.drain(0.15)
    drv.write(b"\x1d")
    _, plain_dv, ok = read_plain_until(drv, b"[EXITED]", timeout=15.0)
    if not ok:
        msg = f"Ctrl+] to Debug View failed. Buf: {repr(plain_dv[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    drv.write(b"q")
    _, plain_q6, ok = read_plain_until(drv, b"QRMATH.ASM", timeout=20.0)
    if not ok:
        msg = f"Step 6 [Q] return failed. Buf: {repr(plain_q6[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    print(f"[+] Step 6: {tag} Z80ASM [D], symbol BP CALC_SUM & VERIFY "
          f"Lockstep (QRMATH_SUM=55, 0 diffs) verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 7: 120x40 Wide IDE, RUNCOM About Geometry, & Splash RUNCOM
    # ------------------------------------------------------------------
    print(f"[*] Step 7: {tag} Testing 120x40 Wide IDE, RUNCOM About modal, "
          f"& 120x40 Quick-Run...", flush=True)
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    read_plain_until(drv, b"for about", timeout=20.0)

    # Switch to 120x40 via Config ('c' -> '1' -> ESC)
    drv.drain(0.2)
    drv.write(b"c")
    read_plain_until(drv, b"Toggle Option", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"1")
    read_plain_until(drv, b"120x40", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"\x1b")
    read_plain_until(drv, b"for about", timeout=15.0)

    # Open Ctrl+P -> slot 2 (RUNCOM) -> 'a' (Action 1 About) in 120x40
    plain_cp7, ok_p7 = launch_plugin_slot(drv, b"2", b"a")
    if not ok_p7:
        msg = (f"120x40 Ctrl+P RUNCOM About failed. "
               f"Buf: {repr(plain_cp7[-250:])}")
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    raw_ab, plain_ab, ok = read_plain_until(
        drv, b"[Enter] / [ESC] Close", timeout=20.0
    )
    if not ok or b"ABOUT RUNCOM.PRL" not in plain_ab:
        msg = f"RUNCOM About modal missing. Buf: {repr(plain_ab[-300:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    ok_geo, geo_msg = verify_about_modal_coords(raw_ab, 120, 40)
    if not ok_geo:
        print(f"[-] Step 7: {tag} {geo_msg}", flush=True)
        return False, f"Step 7: {geo_msg}"

    # Close About modal -> returns to Ctrl+P popup -> launch RUNCOM Action 0
    drv.drain(0.15)
    drv.write(b"\r")
    _, plain_back, ok = read_plain_until(drv, b"RUNCOM", timeout=15.0)
    if not ok:
        msg = (f"Return to Ctrl+P after About failed. "
               f"Buf: {repr(plain_back[-250:])}")
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    drv.drain(0.15)
    drv.write(b"2")
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")

    _, plain_w7, ok = read_plain_until(drv, b"Select .COM", timeout=25.0)
    if not ok:
        msg = (f"120x40 Splash RUNCOM browser missing. "
               f"Buf: {repr(plain_w7[-250:])}")
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    drv.drain(0.2)
    send_slow(drv, b"QRHELLO.COM\r")
    _, plain_wq, ok = read_plain_until(drv, QR_BDG_EX, timeout=30.0)
    if not ok or b"QRUN_HELLO_OK" not in plain_wq:
        msg = f"120x40 Quick-Run failed. Buf: {repr(plain_wq[-300:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    # Switch to 120x40 Wide IDE Debug View -> verify Trace Ring & Breakpoints
    drv.drain(0.15)
    drv.write(b"d")
    _, plain_wd, ok = read_plain_until(drv, b"PC TRACE RING", timeout=20.0)
    if not ok or b"BREAKPOINTS" not in plain_wd:
        msg = f"120x40 Wide Debug View incomplete. Buf: {repr(plain_wd[-300:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    drv.drain(0.15)
    drv.write(b"q")
    _, plain_q7, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        msg = (f"120x40 Splash [Q] did not return to Splash (Bug 2.1.126). "
               f"Buf: {repr(plain_q7[-250:])}")
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    # Restore 80x24 via Config ('c' -> '1' -> ESC)
    drv.drain(0.2)
    drv.write(b"c")
    _, plain_c7, ok = read_plain_until(drv, b"Toggle Option", timeout=15.0)
    if not ok:
        msg = f"Restore 80x24 Config failed. Buf: {repr(plain_c7[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    drv.drain(0.15)
    drv.write(b"1")
    _, plain_80, ok = read_plain_until(drv, b"80x24", timeout=15.0)
    if not ok:
        msg = f"Config toggle to 80x24 failed. Buf: {repr(plain_80[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, plain_s7, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        msg = f"ESC to 80x24 Splash failed. Buf: {repr(plain_s7[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    print(f"[+] Step 7: {tag} 120x40 RUNCOM About ({geo_msg}), Quick-Run & "
          f"Wide Debug View verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 8: 80x24 Splash RUNCOM + [A] Cross-Target Switch + Clean Exit
    # ------------------------------------------------------------------
    print(f"[*] Step 8: {tag} Testing 80x24 Splash RUNCOM, [A] target "
          f"switch & clean J> exit...", flush=True)
    plain_cp8, ok_p8 = launch_plugin_slot(drv, b"2", b"\r")
    if not ok_p8:
        msg = f"80x24 Splash RUNCOM failed. Buf: {repr(plain_cp8[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    _, plain_sb, ok = read_plain_until(drv, b"Select .COM", timeout=25.0)
    if not ok:
        msg = f"80x24 Splash .COM browser missing. Buf: {repr(plain_sb[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    drv.drain(0.2)
    send_slow(drv, b"QRHELLO.COM\r")
    _, plain_sr, ok = read_plain_until(drv, QR_BDG_EX, timeout=30.0)
    if not ok or b"QRUN_HELLO_OK" not in plain_sr:
        msg = f"80x24 Splash QRHELLO failed. Buf: {repr(plain_sr[-300:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"

    # [A] Cross-target switch to QRARGS.COM directly from Quick-Run
    drv.drain(0.15)
    drv.write(b"a")
    _, plain_a8, ok = read_plain_until(drv, b"CMDLINE ARGS", timeout=15.0)
    if not ok:
        msg = f"Step 8 [A] modal missing. Buf: {repr(plain_a8[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    drv.drain(0.15)
    send_slow(drv, b"QRARGS.COM\r")
    _, plain_sw, ok = read_plain_until(drv, QR_BDG_EX, timeout=30.0)
    if not ok or b"ARGS:" not in plain_sw:
        msg = (f"[A] target switch QRARGS.COM failed. "
               f"Buf: {repr(plain_sw[-300:])}")
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"

    # Exit Quick-Run -> Splash -> J>
    drv.drain(0.15)
    drv.write(b"q")
    _, plain_sp8, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        msg = f"Step 8 [Q] to Splash failed. Buf: {repr(plain_sp8[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    drv.drain(0.2)
    drv.write(b"q")
    _, plain_ex, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        msg = f"Clean exit to J> failed. Buf: {repr(plain_ex[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    print(f"[+] Step 8: {tag} 80x24 Splash RUNCOM, [A] target switch & "
          f"clean J> exit verified.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Z80ASM + Z80DBG Quick-Run + RUNCOM.PRL RC2014 HIL Suite."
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
        default=os.path.join(
            REPO_ROOT, "scratch", "z80dbg_quick_run_hil_report.json"
        ),
        help="Path to write JSON soak summary report",
    )
    args = parser.parse_args()

    t0 = time.monotonic()
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plug_bin = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    asm_bin = os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL")
    dbg_bin = os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL")
    rc_bin = os.path.join(REPO_ROOT, "plugins", "RUNCOM.PRL")
    for path in (se_bin, plug_bin, asm_bin, dbg_bin, rc_bin):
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

        with tempfile.TemporaryDirectory(prefix="hil_qrun_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=Z80ASM.PRL,DYNAMIC\r\n"
                b"SLOT1=Z80DBG.PRL,DYNAMIC\r\n"
                b"SLOT2=RUNCOM.PRL,DYNAMIC\r\n"
                b"SLOT3=\r\nSLOT4=\r\nSLOT5=\r\n"
                b"SLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)

            hello_path = os.path.join(tmp, "QRHELLO.ASM")
            with open(hello_path, "wb") as fp:
                fp.write(QRHELLO_ASM.encode("ascii"))
            math_path = os.path.join(tmp, "QRMATH.ASM")
            with open(math_path, "wb") as fp:
                fp.write(QRMATH_ASM.encode("ascii"))
            args_path = os.path.join(tmp, "QRARGS.COM")
            with open(args_path, "wb") as fp:
                fp.write(pad_sector(QRARGS_COM))
            halt_path = os.path.join(tmp, "QRHALT.COM")
            with open(halt_path, "wb") as fp:
                fp.write(pad_sector(QRHALT_COM))
            loop_path = os.path.join(tmp, "QRLOOP.COM")
            with open(loop_path, "wb") as fp:
                fp.write(pad_sector(QRLOOP_COM))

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
                    (asm_bin, "Z80ASM.PRL"),
                    (dbg_bin, "Z80DBG.PRL"),
                    (rc_bin, "RUNCOM.PRL"),
                    (cfg_path, "PLUGIN.CFG"),
                    (hello_path, "QRHELLO.ASM"),
                    (math_path, "QRMATH.ASM"),
                    (args_path, "QRARGS.COM"),
                    (halt_path, "QRHALT.COM"),
                    (loop_path, "QRLOOP.COM"),
                ]
                if not deployer.deploy_files(
                    payload, verify=True, unmount_after=True
                ):
                    print("[-] Step 1: CP/NET deployment to J: failed.",
                          flush=True)
                    return 1
                if not ctrl.cold_boot(timeout=35.0):
                    print("[-] Step 1: Post-deploy cold boot failed.",
                          flush=True)
                    return 1
            print("[+] Step 1: RC2014 booted and J: staged with Z80ASM, "
                  "Z80DBG, and RUNCOM.", flush=True)

            soak_start = time.monotonic()
            soak_end = soak_start + max(0, args.duration_seconds)
            cycle = 0
            while True:
                cycle += 1
                c_start = time.monotonic()
                ok, detail = run_single_cycle(drv_a, cycle)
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
                        f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: {detail}",
                        flush=True,
                    )
                    if args.duration_seconds <= 0:
                        break
                    print(f"[*] Recovering RC2014 via cold boot after "
                          f"Cycle {cycle} failure...", flush=True)
                    if not ctrl.cold_boot(timeout=35.0):
                        print("[-] Recovery cold boot failed; aborting.",
                              flush=True)
                        break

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
            f"[-] Z80DBG Quick-Run HIL finished with "
            f"{report['cycles_failed']} failure(s) across "
            f"{report['cycles_passed']} passed cycle(s) in {elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All Z80DBG Quick-Run HIL tests PASSED "
        f"({report['cycles_passed']} cycle(s)) in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
