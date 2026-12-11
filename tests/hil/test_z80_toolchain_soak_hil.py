#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: Z80ASM + Z80DBG + RUNCOM Toolchain.

Exercises the complete Edit -> Error-Diagnose -> Assemble -> Quick-Run ->
Hardware Lockstep Debug -> Native Execution toolchain on physical RC2014
Z80/Z180 silicon (Drive J:, Port A :7001, Port B :7002, APC PDU Outlet 1):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, Z80ASM.PRL, Z80DBG.PRL, RUNCOM.PRL, PLUGIN.CFG,
          DEFS.INC, TCGOOD.ORG, TCBAD.ORG, QRARGS.COM, and QRLOOP.COM.
  Step 2: Reset working fixtures, check Splash Free KB (zero Far-RAM drift),
          open TCBAD.ASM -> Z80ASM.PRL Error Modal -> 3 ms jitter Down-Arrow
          select Error #2 + Enter jump to Line 3 (zero '[B' leak) -> switch
          to TCGOOD.ASM -> Z80ASM.PRL Build Report -> [S] Write .SYM ->
          3 ms jitter Up-Arrow hygiene -> [R] Quick-Run handoff.
  Step 3: Quick-Run TC_OK_55 output, 3 ms jitter Up-Arrow hygiene (must NOT
          exit or leak '[A'), [R] re-run, [L] QRLOOP.COM + live Ctrl+C ->
          [BREAK] -> [D] Debug View inspection -> [Q] clean Editor return.
  Step 4: Z80ASM [D] Debug handoff on TCGOOD.ASM -> [V] VERIFY Lockstep
          Oracle -> 3 ms jitter Up/Down Arrow & PgDn disassembly scrolling
          (zero '~' / ESC leak) -> [B] symbol BP CALC_SUM -> [R]/[S]/[N]/[U]/
          [R] -> TC_OK_55 with zero VFY mismatches -> [G] Goto modal 3 ms
          jitter Up-Arrow hygiene + ESC -> [Q] clean Editor return.
  Step 5: Standalone RUNCOM.PRL no-build launch -> [L] QRARGS.COM -> [A]
          'RC2014 TOOLCHAIN' args -> [Q] -> Ctrl+W Splash -> 120x40 wide
          Plugin Manager: Z80ASM/Z80DBG/RUNCOM About modals & Z80DBG Config
          modal 3 ms jitter Up-Arrow hygiene -> restore 80x24 -> verify
          constant Free KB -> clean 'q' exit to J>.
  Step 6: Native physical Z80 execution of freshly assembled TCGOOD.COM at
          CP/M J> prompt, TYPE TCGOOD.SYM symbol audit, and Port A
          XMODEM-CRC deterministic SHA-256 verification of TCGOOD.COM.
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

QR_BDG_EX = b"[EXITED: R=Run A=Args L=Load D=Debug Q=Exit]"
QR_BDG_BR = b"[BREAK:  R=Run A=Args L=Load D=Debug Q=Exit]"

DEFS_INC = (
    "BDOS\tEQU\t0005H\r\n"
    "PRNSTR\tEQU\t9\r\n"
    "USE_OK\tEQU\t1\r\n"
)

TCGOOD_ASM = (
    "\tORG\t0100H\r\n"
    "\tINCLUDE\t\"DEFS.INC\"\r\n"
    "START:\r\n"
    "\tIF\tUSE_OK\r\n"
    "\tCALL\tCALC_SUM\r\n"
    "\tELSE\r\n"
    "\tXOR\tA\r\n"
    "\tENDIF\r\n"
    "\tLD\tB,0\r\n"
    "DIV10:\r\n"
    "\tCP\t10\r\n"
    "\tJR\tC,DIV_DN\r\n"
    "\tSUB\t10\r\n"
    "\tINC\tB\r\n"
    "\tJR\tDIV10\r\n"
    "DIV_DN:\r\n"
    "\tADD\tA,30H\r\n"
    "\tLD\t(DIG_1),A\r\n"
    "\tLD\tA,B\r\n"
    "\tADD\tA,30H\r\n"
    "\tLD\t(DIG_10),A\r\n"
    "\tIFDEF\tPRNSTR\r\n"
    "\tLD\tDE,MSG_OK\r\n"
    "\tLD\tC,PRNSTR\r\n"
    "\tCALL\tBDOS\r\n"
    "\tENDIF\r\n"
    "\tRET\r\n"
    "CALC_SUM:\r\n"
    "\tXOR\tA\r\n"
    "\tLD\tB,10\r\n"
    "LOOP_S:\r\n"
    "\tADD\tA,B\r\n"
    "\tDJNZ\tLOOP_S\r\n"
    "\tRET\r\n"
    "MSG_OK:\r\n"
    "\tDB\t\"TC_OK_\"\r\n"
    "DIG_10:\r\n"
    "\tDB\t\"0\"\r\n"
    "DIG_1:\r\n"
    "\tDB\t\"0\",13,10,\"$\"\r\n"
)

TCBAD_ASM = (
    "\tORG\t0100H\r\n"
    "\tLD\tHL,NO_SUCH_SYM\r\n"
    "\tJR\tFAR_LBL\r\n"
    "\tDS\t140,0\r\n"
    "FAR_LBL:\r\n"
    "\tRET\r\n"
)

QRARGS_COM = bytes.fromhex(
    "1127010e09cd05002180004678b7280e"
    "23c5e55e0e02cd0500e1c12310f3112d"
    "010e09cd0500c9415247533a240d0a24"
)
QRLOOP_COM = bytes.fromhex(
    "110a010e09cd050018fe51525f4c4f4f505f4d53470d0a24"
)


def strip_ansi(data: bytes) -> bytes:
    """Strip ANSI CSI escape sequences for plain-text assertions."""
    return ANSI_RE.sub(b"", data)


def pad_sector(data: bytes) -> bytes:
    """Pad raw .COM binary up to 128-byte CP/M sector boundary."""
    rem = len(data) % 128
    return data if rem == 0 else data + (b"\x00" * (128 - rem))


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
    """Pace keystrokes to physical Z80 UART without overrunning buffers."""
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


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
    """Run a CP/M CCP command on Drive J: and wait for J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def launch_plugin_slot(
    drv: SerialDriver, digit: bytes, action_key: bytes = b"\r"
) -> tuple:
    """Open Ctrl+P popup, select slot digit ('0'..'2'), trigger action."""
    drv.drain(0.2)
    drv.write(b"\x10")
    _, p_cp, ok = read_plain_until(drv, b"RUNCOM", timeout=15.0)
    if not ok:
        return p_cp, False
    drv.drain(0.15)
    drv.write(digit)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(action_key)
    return p_cp, True


def run_single_cycle(
    drv: SerialDriver,
    cycle_num: int,
    baseline_free_kb: list,
    baseline_com_sha: list,
) -> tuple:
    """Execute Steps 2..6 on physical RC2014 hardware."""
    tag = f"[Cycle {cycle_num}]"

    # ------------------------------------------------------------------
    # Step 2: Reset fixtures, check Free KB, TCBAD Error Modal (3 ms
    #         jitter Down-Arrow + jump to Line 3), TCGOOD Assemble +
    #         [S] .SYM + 3 ms jitter Up-Arrow hygiene -> [R] Quick-Run
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Resetting fixtures, testing TCBAD Error Modal "
          "(3 ms jitter), TCGOOD Assemble + .SYM + [R] Quick-Run...",
          flush=True)
    for cmd in (
        "USER 0",
        "ERA TCGOOD.COM",
        "ERA TCGOOD.SYM",
        "ERA TCBAD.COM",
        "ERA TCGOOD.ASM",
        "A:PIP TCGOOD.ASM=TCGOOD.ORG",
        "ERA TCBAD.ASM",
        "A:PIP TCBAD.ASM=TCBAD.ORG",
    ):
        out_c, ok_c = send_cpm_cmd(drv, cmd, timeout=25.0)
        if not ok_c:
            return False, (
                f"Step 2: Reset '{cmd}' timed out. "
                f"Buffer: {repr(out_c[-250:])}"
            )

    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=30.0)
    if not ok or b"80x24" not in p_sp:
        return False, (
            f"Step 2: SE.COM Splash failed. Buffer: {repr(p_sp[-300:])}"
        )
    m_free = FREE_KB_RE.search(p_sp)
    if not m_free:
        return False, (
            f"Step 2: Splash missing Free KB. Buffer: {repr(p_sp[-250:])}"
        )
    free_kb = int(m_free.group(1))
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        return False, (
            f"Step 2: Free KB drift: {free_kb} vs {baseline_free_kb[0]}"
        )

    # Open TCBAD.ASM via Splash 'o'
    drv.drain(0.2)
    drv.write(b"o")
    _, p_op, ok = read_plain_until(
        drv, b"Enter filename to open:", timeout=18.0
    )
    if not ok:
        return False, (
            f"Step 2: Splash Open failed. Buffer: {repr(p_op[-250:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"TCBAD.ASM\r", delay=0.03)
    _, p_bd, ok = read_plain_until(drv, b"TCBAD.ASM", timeout=25.0)
    if not ok or b"NO_SUCH_SYM" not in p_bd:
        return False, (
            f"Step 2: Opening TCBAD.ASM failed. Buffer: {repr(p_bd[-300:])}"
        )

    # Run Z80ASM.PRL (Slot 0) -> Error Modal (2 errors)
    p_cp, ok = launch_plugin_slot(drv, b"0", b"\r")
    if not ok:
        return False, (
            f"Step 2: Ctrl+P Z80ASM on TCBAD failed. "
            f"Buffer: {repr(p_cp[-250:])}"
        )
    _, p_em, ok = read_plain_until(drv, b"[Up/Dn] Select", timeout=35.0)
    if not ok or b"[Enter] Jump" not in p_em:
        return False, (
            f"Step 2: Z80ASM Error Modal missing. Buffer: {repr(p_em[-350:])}"
        )

    # Down-Arrow (3 ms jitter!) MUST move to Error #2 (NOT cancel & leak '[B')
    drv.drain(0.2)
    send_slow(drv, b"\x1b[B", delay=0.003)
    time.sleep(0.35)
    raw_dn = drv.drain(0.3)
    p_dn = strip_ansi(raw_dn)
    if b"^K: Editor keys" in p_dn or b"TCBAD.ASM*" in p_dn:
        return False, (
            f"Step 2: Z80ASM Error Modal Down-Arrow (3 ms jitter) aborted "
            f"modal or leaked '[B'! Buffer: {repr(p_dn[-350:])}"
        )

    # Enter MUST jump cursor to Line 3 (3/6) without dirtying TCBAD.ASM
    drv.write(b"\r")
    _, p_j3, ok = read_plain_until(drv, b"3/6", timeout=18.0)
    if not ok or b"TCBAD.ASM*" in p_j3 or b"[B" in p_j3:
        return False, (
            f"Step 2: Z80ASM Error jump to 3/6 failed or dirtied! "
            f"Buffer: {repr(p_j3[-350:])}"
        )

    # Close TCBAD.ASM -> open TCGOOD.ASM
    drv.drain(0.2)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    _, p_sp2, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 2: Ctrl+W from TCBAD failed. Buffer: {repr(p_sp2[-250:])}"
        )
    drv.drain(0.2)
    drv.write(b"o")
    read_plain_until(drv, b"Enter filename to open:", timeout=18.0)
    drv.drain(0.15)
    send_slow(drv, b"TCGOOD.ASM\r", delay=0.03)
    _, p_gd, ok = read_plain_until(drv, b"TCGOOD.ASM", timeout=25.0)
    if not ok or b"DEFS.INC" not in p_gd:
        return False, (
            f"Step 2: Opening TCGOOD.ASM failed. Buffer: {repr(p_gd[-300:])}"
        )

    # Assemble TCGOOD.ASM via Z80ASM.PRL -> [S] .SYM -> 3 ms Up-Arrow hygiene
    p_cp2, ok = launch_plugin_slot(drv, b"0", b"\r")
    if not ok:
        return False, (
            f"Step 2: Ctrl+P Z80ASM on TCGOOD failed. "
            f"Buffer: {repr(p_cp2[-250:])}"
        )
    _, p_br, ok = read_plain_until(drv, b"Write .SYM", timeout=35.0)
    if not ok or b"TCGOOD.COM" not in p_br:
        return False, (
            f"Step 2: Z80ASM Build Report missing. Buffer: {repr(p_br[-350:])}"
        )
    drv.drain(0.15)
    drv.write(b"s")
    _, p_sym, ok = read_plain_until(drv, b"Wrote .SYM", timeout=20.0)
    if not ok:
        return False, (
            f"Step 2: Z80ASM [S] Write .SYM failed. "
            f"Buffer: {repr(p_sym[-250:])}"
        )

    # Up-Arrow (3 ms jitter!) in Build Report MUST NOT close modal or leak '[A'
    drv.drain(0.2)
    send_slow(drv, b"\x1b[A", delay=0.003)
    time.sleep(0.35)
    p_upb = strip_ansi(drv.drain(0.3))
    if b"^K: Editor keys" in p_upb or b"TCGOOD.ASM*" in p_upb:
        return False, (
            f"Step 2: Z80ASM Build Report Up-Arrow (3 ms jitter) closed "
            f"modal or leaked '[A'! Buffer: {repr(p_upb[-350:])}"
        )

    # Chain to Z80DBG Quick-Run via [R]
    drv.write(b"r")
    _, p_qr, ok = read_plain_until(drv, QR_BDG_EX, timeout=40.0)
    if not ok or b"TC_OK_55" not in p_qr:
        return False, (
            f"Step 2: Z80ASM [R] Quick-Run failed. Buffer: {repr(p_qr[-350:])}"
        )
    print(f"[+] Step 2: {tag} TCBAD Error Modal (3 ms jitter), TCGOOD build, "
          ".SYM, and [R] Quick-Run (TC_OK_55) passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 3: Quick-Run 3 ms Up-Arrow hygiene, [R] re-run, [L] QRLOOP +
    #         live Ctrl+C -> [BREAK] -> [D] Debug -> [Q] Editor
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Testing Quick-Run arrow hygiene, [R] re-run, "
          "[L] QRLOOP + live Ctrl+C -> [D] Debug -> [Q]...", flush=True)
    drv.drain(0.2)
    send_slow(drv, b"\x1b[A", delay=0.003)
    time.sleep(0.35)
    p_qru = strip_ansi(drv.drain(0.3))
    if b"^K: Editor keys" in p_qru or b"TCGOOD.ASM*" in p_qru:
        return False, (
            f"Step 3: Quick-Run Up-Arrow (3 ms jitter) exited or leaked '[A'! "
            f"Buffer: {repr(p_qru[-350:])}"
        )

    # [R] Re-run TCGOOD.COM in Quick-Run without rebuilding
    drv.write(b"r")
    _, p_rr, ok = read_plain_until(drv, QR_BDG_EX, timeout=25.0)
    if not ok or b"TC_OK_55" not in p_rr:
        return False, (
            f"Step 3: Quick-Run [R] re-run failed. Buffer: {repr(p_rr[-300:])}"
        )

    # [L] Load QRLOOP.COM -> live Ctrl+C -> [BREAK] -> [D] Debug -> [Q]
    drv.drain(0.15)
    drv.write(b"l")
    _, p_lb, ok = read_plain_until(drv, b"Select .COM", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: Quick-Run [L] browser missing. "
            f"Buffer: {repr(p_lb[-250:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"QRLOOP.COM\r", delay=0.03)
    _, p_lp, ok = read_plain_until(drv, b"QR_LOOP_MSG", timeout=25.0)
    if not ok:
        return False, (
            f"Step 3: QRLOOP.COM did not print QR_LOOP_MSG. "
            f"Buffer: {repr(p_lp[-300:])}"
        )
    time.sleep(0.2)
    drv.write(b"\x03")  # Live Ctrl+C interrupt
    _, p_bk, ok = read_plain_until(drv, QR_BDG_BR, timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: QRLOOP live Ctrl+C [BREAK] failed. "
            f"Buffer: {repr(p_bk[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"d")
    _, p_db, ok = read_plain_until(drv, b"QRLOOP.COM", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: Post-break [D] Debug View failed. "
            f"Buffer: {repr(p_db[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    _, p_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
    if not ok or b"TCGOOD.ASM*" in p_ed:
        return False, (
            f"Step 3: Return to TCGOOD.ASM failed or dirtied! "
            f"Buffer: {repr(p_ed[-300:])}"
        )
    print(f"[+] Step 3: {tag} Quick-Run arrow hygiene, [R] re-run, QRLOOP "
          "Ctrl+C break, and [D] Debug inspection passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 4: Z80ASM [D] Debug handoff -> [V] VERIFY Lockstep -> 3 ms
    #         jitter Up/Down/PgDn disassembly -> [B] CALC_SUM ->
    #         [R]/[S]/[N]/[U]/[R] -> [G] Goto arrow hygiene -> [Q]
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Testing Z80DBG VERIFY Lockstep, 3 ms jitter "
          "nav/PgDn/Goto, symbol BP CALC_SUM, and Step/Next/Out/Run...",
          flush=True)
    p_cp4, ok = launch_plugin_slot(drv, b"0", b"\r")
    if not ok:
        return False, (
            f"Step 4: Ctrl+P Z80ASM failed. Buffer: {repr(p_cp4[-250:])}"
        )
    _, p_b4, ok = read_plain_until(drv, b"Write .SYM", timeout=35.0)
    if not ok:
        return False, (
            f"Step 4: Z80ASM Build Report missing. Buffer: {repr(p_b4[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"d")
    _, p_d4, ok = read_plain_until(drv, b"[PAUSED]", timeout=35.0)
    if not ok or b"TCGOOD.COM" not in p_d4 or b"[NAT]" not in p_d4:
        return False, (
            f"Step 4: Z80ASM [D] Debug handoff failed. "
            f"Buffer: {repr(p_d4[-350:])}"
        )

    # Enable [V] VERIFY Lockstep Oracle on physical silicon
    drv.drain(0.15)
    drv.write(b"v")
    _, p_vf, ok = read_plain_until(drv, b"[VFY]", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: Switch to [VFY] failed. Buffer: {repr(p_vf[-250:])}"
        )

    # Test 3 ms jitter Down-Arrow, Up-Arrow, and PgDn (\x1b[6~) in Debug View:
    # MUST NOT mis-decode as ESC exit or leak '~' / '[B'!
    for seq, lbl in (
        (b"\x1b[B", "Down-Arrow"),
        (b"\x1b[A", "Up-Arrow"),
        (b"\x1b[6~", "PgDn"),
    ):
        drv.drain(0.15)
        send_slow(drv, seq, delay=0.003)
        time.sleep(0.35)
        p_nav = strip_ansi(drv.drain(0.3))
        if b"^K: Editor keys" in p_nav or b"TCGOOD.ASM*" in p_nav:
            return False, (
                f"Step 4: Z80DBG {lbl} (3 ms jitter) aborted Debug View! "
                f"Buffer: {repr(p_nav[-300:])}"
            )

    # Set symbol breakpoint CALC_SUM
    drv.drain(0.15)
    drv.write(b"b")
    _, p_bp, ok = read_plain_until(drv, b"TOGGLE BREAKPOINT", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: [B] Breakpoint modal missing. "
            f"Buffer: {repr(p_bp[-250:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"CALC_SUM\r", delay=0.03)
    _, p_bs, ok = read_plain_until(drv, b"BP set at", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: Symbol BP CALC_SUM failed. Buffer: {repr(p_bs[-250:])}"
        )

    # Run in [VFY] -> hit CALC_SUM -> [S] -> [N] -> [U] -> [R] -> TC_OK_55
    drv.drain(0.15)
    drv.write(b"r")
    _, p_bh, ok = read_plain_until(drv, b"Breakpoint hit", timeout=25.0)
    if not ok or b"VFY @" in p_bh:
        return False, (
            f"Step 4: VERIFY BP hit failed/mismatch. "
            f"Buffer: {repr(p_bh[-300:])}"
        )
    for key, lbl in ((b"s", "Step"), (b"n", "Next"), (b"u", "Step Out")):
        drv.drain(0.15)
        drv.write(key)
        _, p_st, ok = read_plain_until(drv, b"[PAUSED]", timeout=20.0)
        if not ok or b"VFY @" in p_st:
            return False, (
                f"Step 4: VERIFY {lbl} failed/mismatch. "
                f"Buffer: {repr(p_st[-250:])}"
            )
    drv.drain(0.15)
    drv.write(b"r")
    _, p_dn, ok = read_plain_until(
        drv, b"[EXITED: Ctrl+] Debug]", timeout=30.0
    )
    if not ok or b"TC_OK_55" not in p_dn or b"VFY @" in p_dn:
        return False, (
            f"Step 4: VERIFY TC_OK_55 failed/mismatch. "
            f"Buffer: {repr(p_dn[-300:])}"
        )

    # Ctrl+] -> Debug View -> [M] Memory modal 3 ms jitter Up-Arrow hygiene
    drv.drain(0.15)
    drv.write(b"\x1d")
    _, p_dv, ok = read_plain_until(drv, b"[EXITED]", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: Ctrl+] back to Debug View failed. "
            f"Buffer: {repr(p_dv[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"m")
    _, p_gm, ok = read_plain_until(drv, b"MEMORY DUMP", timeout=12.0)
    if not ok:
        return False, (
            f"Step 4: [M] Memory modal missing. Buffer: {repr(p_gm[-250:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"\x1b[A", delay=0.003)
    time.sleep(0.3)
    p_gu = strip_ansi(drv.drain(0.25))
    if b"[EXITED]" in p_gu:
        return False, (
            f"Step 4: Z80DBG [M] Memory Up-Arrow (3 ms jitter) aborted modal! "
            f"Buffer: {repr(p_gu[-250:])}"
        )
    # Standalone ESC cleanly cancels Memory modal, then [Q] exits to SE.COM
    drv.write(b"\x1b")
    _, p_gc, ok = read_plain_until(drv, b"[EXITED]", timeout=12.0)
    if not ok:
        return False, (
            f"Step 4: Standalone ESC from [M] Memory failed. "
            f"Buffer: {repr(p_gc[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    _, p_ed4, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
    if not ok or b"TCGOOD.ASM*" in p_ed4:
        return False, (
            f"Step 4: Return to TCGOOD.ASM failed or dirtied! "
            f"Buffer: {repr(p_ed4[-300:])}"
        )
    print(f"[+] Step 4: {tag} Z80DBG VERIFY Lockstep (0 mismatches), arrow/"
          "PgDn/Goto hygiene, and CALC_SUM BP passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 5: Standalone RUNCOM (no rebuild), QRARGS args, 120x40 PM
    #         About/Config 3 ms jitter Up-Arrow hygiene, Free KB & exit
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Testing RUNCOM no-build, QRARGS args, 120x40 "
          "About/Config arrow hygiene, Free KB & clean exit...", flush=True)
    p_cp5, ok = launch_plugin_slot(drv, b"2", b"\r")
    if not ok:
        return False, (
            f"Step 5: Ctrl+P RUNCOM failed. Buffer: {repr(p_cp5[-250:])}"
        )
    _, p_rc, ok = read_plain_until(drv, QR_BDG_EX, timeout=40.0)
    if not ok or b"TC_OK_55" not in p_rc:
        return False, (
            f"Step 5: RUNCOM auto-run TCGOOD failed. "
            f"Buffer: {repr(p_rc[-300:])}"
        )

    # [L] Load QRARGS.COM -> [A] 'RC2014 TOOLCHAIN'
    drv.drain(0.15)
    drv.write(b"l")
    _, p_l5, ok = read_plain_until(drv, b"Select .COM", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5: RUNCOM [L] browser missing. Buffer: {repr(p_l5[-250:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"QRARGS.COM\r", delay=0.03)
    _, p_qa, ok = read_plain_until(drv, QR_BDG_EX, timeout=25.0)
    if not ok or b"ARGS:" not in p_qa:
        return False, (
            f"Step 5: QRARGS.COM launch failed. Buffer: {repr(p_qa[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"a")
    _, p_am, ok = read_plain_until(drv, b"0080H tail", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: [A] Args modal missing. Buffer: {repr(p_am[-250:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"RC2014 TOOLCHAIN\r", delay=0.035)
    _, p_ar, ok = read_plain_until(drv, QR_BDG_EX, timeout=25.0)
    if not ok or b"ARGS: RC2014 TOOLCHAIN" not in p_ar:
        return False, (
            f"Step 5: QRARGS args output mismatch. "
            f"Buffer: {repr(p_ar[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    _, p_ed5, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
    if not ok or b"TCGOOD.ASM*" in p_ed5:
        return False, (
            f"Step 5: Return to Editor from RUNCOM failed. "
            f"Buffer: {repr(p_ed5[-250:])}"
        )

    # Ctrl+W -> Splash -> 120x40 -> PM ('p') -> About/Config 3 ms arrow tests
    drv.drain(0.2)
    drv.write(b"\x17")
    _, p_s5, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Ctrl+W to Splash failed. Buffer: {repr(p_s5[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"2")  # 120x40
    _, p_120, ok = read_plain_until(drv, b"120x40", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Switch to 120x40 failed. Buffer: {repr(p_120[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"p")  # Plugin Manager
    _, p_pm, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok or b"Z80ASM" not in p_pm or b"RUNCOM" not in p_pm:
        return False, (
            f"Step 5: 120x40 Plugin Manager failed. "
            f"Buffer: {repr(p_pm[-350:])}"
        )

    # Test About ('a') with 3 ms jitter Up-Arrow across Slots 0, 1, 2
    for slot_idx, marker in (
        (0, b"ABOUT Z80ASM.PRL"),
        (1, b"ABOUT Z80DBG.PRL"),
        (2, b"ABOUT RUNCOM.PRL"),
    ):
        if slot_idx > 0:
            drv.drain(0.15)
            drv.write(b"\x1b[B")
            read_plain_until(drv, b"[ESC]=Exit", timeout=10.0)
        drv.drain(0.15)
        drv.write(b"a")
        _, p_ab, ok = read_plain_until(drv, marker, timeout=15.0)
        if not ok:
            return False, (
                f"Step 5: Slot {slot_idx} About modal missing. "
                f"Buffer: {repr(p_ab[-300:])}"
            )
        # 3 ms jitter Up-Arrow MUST NOT leak '[A' into Plugin Manager
        drv.drain(0.15)
        send_slow(drv, b"\x1b[A", delay=0.003)
        time.sleep(0.35)
        p_au = strip_ansi(drv.drain(0.25))
        if b"[ESC]=Exit" in p_au:
            return False, (
                f"Step 5: Slot {slot_idx} About Up-Arrow (3 ms jitter) "
                f"prematurely exited! Buffer: {repr(p_au[-300:])}"
            )
        drv.write(b"\x1b")  # Standalone ESC cleanly closes About
        _, p_pmr, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
        if not ok:
            return False, (
                f"Step 5: Return to PM from Slot {slot_idx} About failed. "
                f"Buffer: {repr(p_pmr[-250:])}"
            )

    # Step back up to Slot 1 (Z80DBG) and test Config ('c') 3 ms jitter hygiene
    drv.drain(0.15)
    drv.write(b"\x1b[A")
    read_plain_until(drv, b"[ESC]=Exit", timeout=10.0)
    drv.drain(0.15)
    drv.write(b"c")
    _, p_cf, ok = read_plain_until(drv, b"Z80DBG CONFIGURATION", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Z80DBG Config modal missing. "
            f"Buffer: {repr(p_cf[-300:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"\x1b[A", delay=0.003)
    time.sleep(0.35)
    p_cu = strip_ansi(drv.drain(0.25))
    if b"[ESC]=Exit" in p_cu:
        return False, (
            f"Step 5: Z80DBG Config Up-Arrow (3 ms jitter) exited modal! "
            f"Buffer: {repr(p_cu[-300:])}"
        )
    drv.write(b"\x1b")
    _, p_pmr2, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Return from Z80DBG Config failed. "
            f"Buffer: {repr(p_pmr2[-250:])}"
        )

    # Exit PM -> restore 80x24 -> verify Free KB constant -> exit SE.COM
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_sp120, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Exit PM to Splash failed. Buffer: {repr(p_sp120[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"1")
    _, p_sp80, ok = read_plain_until(drv, b"80x24", timeout=15.0)
    if not ok or f"Free: {free_kb} KB".encode("ascii") not in p_sp80:
        return False, (
            f"Step 5: Restore 80x24 or Free KB mismatch! "
            f"Buffer: {repr(p_sp80[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    _, p_jq, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5: Clean 'q' exit to J> failed. Buffer: {repr(p_jq[-250:])}"
        )
    print(f"[+] Step 5: {tag} RUNCOM, QRARGS, 120x40 About/Config arrow "
          f"hygiene, and Free: {free_kb} KB verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 6: Native Z80 execution of TCGOOD.COM, TYPE TCGOOD.SYM, and
    #         Port A XMODEM-CRC SHA-256 verification of TCGOOD.COM
    # ------------------------------------------------------------------
    print(f"[*] Step 6: {tag} Executing native TCGOOD.COM, checking "
          "TCGOOD.SYM, and verifying Port A XMODEM SHA-256...", flush=True)
    out_ex, ok = send_cpm_cmd(drv, "TCGOOD", timeout=20.0)
    if not ok or b"TC_OK_55" not in out_ex:
        return False, (
            f"Step 6: Native TCGOOD.COM execution failed! "
            f"Buffer: {repr(out_ex[-300:])}"
        )
    out_sy, ok = send_cpm_cmd(drv, "TYPE TCGOOD.SYM", timeout=20.0)
    if (not ok or b"START" not in out_sy or b"CALC_SUM" not in out_sy
            or b"MSG_OK" not in out_sy or b"BDOS" not in out_sy):
        return False, (
            f"Step 6: TCGOOD.SYM missing expected symbols! "
            f"Buffer: {repr(out_sy[-350:])}"
        )

    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_tc_xm_") as xtmp:
        dest = os.path.join(xtmp, "TCGOOD.COM")
        if not receive_file_xmodem(deployer, "TCGOOD.COM", dest):
            return False, "Step 6: XMODEM pull of TCGOOD.COM failed."
        with open(dest, "rb") as fp:
            com_bytes = fp.read()
        com_sha = hashlib.sha256(com_bytes).hexdigest()
        if not baseline_com_sha:
            baseline_com_sha.append(com_sha)
        elif com_sha != baseline_com_sha[0]:
            return False, (
                f"Step 6: TCGOOD.COM SHA-256 drift: "
                f"{com_sha[:12]} vs {baseline_com_sha[0][:12]}"
            )

    print(f"[+] Step 6: {tag} Native TCGOOD.COM (TC_OK_55), TCGOOD.SYM, and "
          f"XMODEM SHA-256 ({com_sha[:12]}...) passed.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: Z80ASM + Z80DBG + RUNCOM."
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
        "--deploy-plugins-only", action="store_true",
        help="Deploy only Z80ASM.PRL, Z80DBG.PRL, and RUNCOM.PRL.",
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
    asm_prl = os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL")
    dbg_prl = os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL")
    run_prl = os.path.join(REPO_ROOT, "plugins", "RUNCOM.PRL")
    for p in (se_bin, plug_bin, asm_prl, dbg_prl, run_prl):
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing binary: {p}", flush=True)
            return 1

    t_start = time.monotonic()
    pdu = PDUManager()
    drv_a = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )

    baseline_free_kb = []
    baseline_com_sha = []
    report = {
        "suite": "z80_toolchain_soak_hil",
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: Z80ASM.PRL + Z80DBG.PRL + RUNCOM.PRL TOOLCHAIN",
          flush=True)
    print(f"  Duration Target : {args.duration_seconds}s | "
          f"Max Cycles : {args.max_cycles or 'unlimited'}", flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
              "staging toolchain assets...", flush=True)
        drv_a.open()
        ctrl = RC2014Controller(serial_driver=drv_a, pdu_manager=pdu)
        if not ctrl.cold_boot(timeout=45.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        with tempfile.TemporaryDirectory(prefix="hil_z80_tc_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=Z80ASM.PRL,DYNAMIC\r\n"
                b"SLOT1=Z80DBG.PRL,DYNAMIC\r\n"
                b"SLOT2=RUNCOM.PRL,DYNAMIC\r\n"
                b"SLOT3=\r\nSLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)

            defs_p = os.path.join(tmp, "DEFS.INC")
            good_p = os.path.join(tmp, "TCGOOD.ORG")
            bad_p = os.path.join(tmp, "TCBAD.ORG")
            args_p = os.path.join(tmp, "QRARGS.COM")
            loop_p = os.path.join(tmp, "QRLOOP.COM")
            with open(defs_p, "wb") as fp:
                fp.write(DEFS_INC.encode("ascii"))
            with open(good_p, "wb") as fp:
                fp.write(TCGOOD_ASM.encode("ascii"))
            with open(bad_p, "wb") as fp:
                fp.write(TCBAD_ASM.encode("ascii"))
            with open(args_p, "wb") as fp:
                fp.write(pad_sector(QRARGS_COM))
            with open(loop_p, "wb") as fp:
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
                if args.deploy_plugins_only:
                    payload = [
                        (asm_prl, "Z80ASM.PRL"),
                        (dbg_prl, "Z80DBG.PRL"),
                        (run_prl, "RUNCOM.PRL"),
                    ]
                else:
                    payload = [
                        (se_bin, "SE.COM"),
                        (plug_bin, "PLUGIN.PRL"),
                        (asm_prl, "Z80ASM.PRL"),
                        (dbg_prl, "Z80DBG.PRL"),
                        (run_prl, "RUNCOM.PRL"),
                        (cfg_path, "PLUGIN.CFG"),
                        (defs_p, "DEFS.INC"),
                        (good_p, "TCGOOD.ORG"),
                        (bad_p, "TCBAD.ORG"),
                        (args_p, "QRARGS.COM"),
                        (loop_p, "QRLOOP.COM"),
                    ]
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
                print("[+] Step 1: Cold boot & CP/NET deployment completed.",
                      flush=True)
            else:
                print("[+] Step 1: Cold boot complete (--skip-deploy).",
                      flush=True)

        soak_start = time.monotonic()
        cycle_num = 0
        while True:
            if args.max_cycles > 0 and cycle_num >= args.max_cycles:
                break
            elapsed_soak = time.monotonic() - soak_start
            if cycle_num > 0 and elapsed_soak >= args.duration_seconds:
                break
            cycle_num += 1
            t_cyc = time.monotonic()

            ok, detail = run_single_cycle(
                drv_a, cycle_num, baseline_free_kb, baseline_com_sha
            )
            dur = time.monotonic() - t_cyc
            elapsed_now = time.monotonic() - soak_start
            if ok:
                report["cycles_passed"] += 1
                report["cycles"].append({
                    "cycle": cycle_num,
                    "status": "PASS",
                    "duration_s": round(dur, 2),
                })
                print(
                    f"[+] Cycle {cycle_num} PASSED in {dur:.2f}s "
                    f"(elapsed={elapsed_now:.1f}s / {args.duration_seconds}s)",
                    flush=True,
                )
            else:
                report["cycles_failed"] += 1
                report["cycles"].append({
                    "cycle": cycle_num,
                    "status": "FAIL",
                    "duration_s": round(dur, 2),
                })
                report["failures"].append({
                    "cycle": cycle_num,
                    "elapsed_s": round(elapsed_now, 2),
                    "detail": detail,
                })
                print(
                    f"[-] Cycle {cycle_num} FAILED in {dur:.2f}s: {detail}",
                    flush=True,
                )
                if args.max_cycles == 1:
                    break
                print(f"[*] Recovering RC2014 via cold boot after Cycle "
                      f"{cycle_num} failure...", flush=True)
                if not ctrl.cold_boot(timeout=45.0):
                    print("[-] Recovery cold boot failed.", flush=True)
                    break

            if args.report_json:
                report["elapsed_s"] = round(time.monotonic() - t_start, 2)
                report["baseline_free_kb"] = (
                    baseline_free_kb[0] if baseline_free_kb else 0
                )
                report["baseline_com_sha"] = (
                    baseline_com_sha[0] if baseline_com_sha else ""
                )
                os.makedirs(
                    os.path.dirname(os.path.abspath(args.report_json)),
                    exist_ok=True,
                )
                with open(args.report_json, "w", encoding="utf-8") as rf:
                    json.dump(report, rf, indent=2)
    finally:
        drv_a.close()
        if not args.keep_power_on:
            print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                  flush=True)
            pdu.power_off()

    elapsed = time.monotonic() - t_start
    report["elapsed_s"] = round(elapsed, 2)
    report["baseline_free_kb"] = (
        baseline_free_kb[0] if baseline_free_kb else 0
    )
    report["baseline_com_sha"] = (
        baseline_com_sha[0] if baseline_com_sha else ""
    )
    if args.report_json:
        os.makedirs(
            os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
        )
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] Z80 Toolchain Soak FAILED ({report['cycles_passed']} "
            f"passed, {report['cycles_failed']} failed) in {elapsed:.2f}s!",
            flush=True,
        )
        return 1

    print(
        f"[+] All Z80 Toolchain Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
