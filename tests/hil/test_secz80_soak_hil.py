#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: SECZ80.PRL C99-Lite Compiler Pipeline.

Exercises the complete SECZ80.PRL C99-to-Z80 compiler ecosystem on physical
RC2014 Z80/Z180 silicon (Drive J:, Port A :7001, Port B :7002, APC PDU
Outlet 1):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, SECZ80.PRL, Z80ASM.PRL, Z80DBG.PRL, RUNCOM.PRL,
          PLUGIN.CFG, C99SOAK.ORG, C99MERR.ORG, and C99NOH.ORG.
  Step 2: Reset working fixtures, verify constant Splash Free KB, open
          C99MERR.C (3 errors on lines 5, 7, 9) -> SECZ80.PRL Error Modal
          -> 3 ms UART jitter Down/Down/Up/PgDn scroll hygiene -> Enter
          jump to Line 7 (zero '[B'/'[A'/'~' leak, buffer clean).
  Step 3: Open C99SOAK.C (C99-Lite: static inline, restrict, bool/_Bool,
          uint8_t/uint16_t, recursion, 16-bit */%/<</>>/&/|/^, #ifdef,
          bdos, printf, print_hex) -> SECZ80.PRL Build Report -> 3 ms
          jitter Up/Down/PgDn hygiene -> [O] open C99SOAK.ASM -> Z80ASM
          [S] .SYM -> [R] Quick-Run -> verify exact output -> [Q].
  Step 4: Z80DBG.PRL [V] VERIFY Lockstep Oracle on SECZ80-compiled
          C99SOAK.COM with symbol breakpoint _FACT -> [R]/[S]/[N]/[U]/[R]
          -> verify exact output with zero VFY mismatches -> [Q].
  Step 5: Plugin Manager -> SECZ80 RES -> Config Modal 3 ms jitter
          Up/Down/PgDn hygiene -> toggle [2] BDOS Top, [3] C Comments ON,
          [4] Strict <stdio.h> ON -> verify C99NOH.C rejected -> compile
          C99SOAK.C with BDOS Top + C Comments & verify emitted '; L' and
          '(0006H)' + Quick-Run -> restore defaults & DYN -> 120x40
          SECZ80 About modal geometry + 3 ms jitter arrow hygiene ->
          120x40 Splash RUNCOM on C99SOAK.COM -> restore 80x24 -> verify
          constant Free KB -> clean exit to J>.
  Step 6: Bare-metal RC2014 execution of C99SOAK.COM at J> and Port A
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
CUP_RE = re.compile(rb"\x1b\[(\d+);(\d+)H")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")
LINE1_LOADED_RE = re.compile(rb"Line\s+1/\d+")

QR_BDG_EX = b"[EXITED: R=Run A=Args L=Load D=Debug Q=Exit]"
EXPECTED_OUT = b"SOAK:F=120:S=55:B=93:Q=116:A=30:T=7:0022"

C99SOAK_C = (
    "// SECZ80.PRL 1-Hour Physical RC2014 Soak Fixture\r\n"
    "#include <stdio.h>\r\n"
    "#include <stdbool.h>\r\n"
    "#include <stddef.h>\r\n"
    "#define LIMIT_N 10\r\n"
    "#define USE_BONUS 1\r\n"
    "\r\n"
    "int g_arr[4];\r\n"
    "\r\n"
    "static inline int add_two(int a, int b)\r\n"
    "{\r\n"
    "    return a + b;\r\n"
    "}\r\n"
    "\r\n"
    "int fact(int n)\r\n"
    "{\r\n"
    "    if (n <= 1) return 1;\r\n"
    "    return n * fact(n - 1);\r\n"
    "}\r\n"
    "\r\n"
    "static int ptr_sum(int * restrict p, int * restrict q)\r\n"
    "{\r\n"
    "    return *p + *q;\r\n"
    "}\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    bool ok = true;\r\n"
    "    _Bool no = false;\r\n"
    "    uint16_t sum = 0;\r\n"
    "    for (int i = 1; i <= LIMIT_N; i++) {\r\n"
    "        sum += i;\r\n"
    "    }\r\n"
    "    int f5 = fact(5);\r\n"
    "    int b1 = ((0x5A & 0x0F) | 0x50) ^ 0x07;\r\n"
    "    int sh = (b1 << 1) >> 1;\r\n"
    "    int q = (100 / 5) + (23 % 5);\r\n"
    "    int x = 13;\r\n"
    "    int y = 17;\r\n"
    "    g_arr[0] = ptr_sum(&x, &y);\r\n"
    "    g_arr[1] = add_two(q, sh);\r\n"
    "    uint8_t tag = 0;\r\n"
    "#ifdef USE_BONUS\r\n"
    "    tag = 7;\r\n"
    "#else\r\n"
    "    tag = 1;\r\n"
    "#endif\r\n"
    "    int ver = bdos(12, 0);\r\n"
    "    int *np = NULL;\r\n"
    "    if (ok && !no && np == NULL) {\r\n"
    "        printf(\"SOAK:F=%d:S=%u:B=%d:Q=%d:A=%d:T=%u:\",\r\n"
    "               f5, sum, sh, g_arr[1], g_arr[0], tag);\r\n"
    "        print_hex(ver);\r\n"
    "        putchar(13);\r\n"
    "        putchar(10);\r\n"
    "    }\r\n"
    "}\r\n"
)

C99MERR_C = (
    "// Multi-error jump-to-line fixture\r\n"
    "#include <stdio.h>\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    int a = undef_one;\r\n"
    "    int b = 1;\r\n"
    "    int c = undef_two;\r\n"
    "    int d = 2;\r\n"
    "    int e = undef_three;\r\n"
    "    return a + b + c + d + e;\r\n"
    "}\r\n"
)

C99NOH_C = (
    "// Missing <stdio.h> strict check fixture\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    puts(\"NOHDR_OK\");\r\n"
    "}\r\n"
)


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


def read_plain_until_any(
    drv: SerialDriver, markers: list, timeout: float = 35.0
) -> tuple:
    """Read Port A until any ANSI-stripped marker appears or timeout."""
    raw = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            for mk in markers:
                if mk in plain:
                    time.sleep(0.15)
                    raw += drv.drain(0.2)
                    return raw, strip_ansi(raw), mk
        else:
            time.sleep(0.03)
    plain = strip_ansi(raw)
    for mk in markers:
        if mk in plain:
            return raw, plain, mk
    return raw, plain, None


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, timeout: float = 25.0
) -> tuple:
    """Execute a CP/M CCP command on Drive J: and wait for J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def launch_plugin_slot(
    drv: SerialDriver, digit: bytes, action_key: bytes = b"\r"
) -> tuple:
    """Open Ctrl+P popup, select slot digit ('0'..'3'), trigger action."""
    p_cp = b""
    ok = False
    for _ in range(2):
        drv.drain(0.25)
        drv.write(b"\x10")
        _, p_cp, ok = read_plain_until(drv, b"RUNCOM", timeout=10.0)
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


def open_file_from_splash(
    drv: SerialDriver, filename: str, timeout: float = 55.0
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
    raw_ed += drain_until_quiet(drv, quiet=1.0, max_wait=10.0)
    p_ed = strip_ansi(raw_ed)
    if not ok or filename.encode("ascii") not in p_ed:
        return p_ed, False
    return p_ed, True


def verify_about_modal_coords(
    raw: bytes, header: bytes, cols: int, rows: int
) -> tuple:
    """Verify centered 56x9 About modal ANSI cursor coordinates."""
    idx = raw.find(header)
    if idx < 0:
        return False, f"{header!r} missing"
    window = raw[max(0, idx - 256):idx + 512]
    cups = [
        (int(m.group(1)), int(m.group(2)))
        for m in CUP_RE.finditer(window)
    ]
    if not cups:
        return False, "No ANSI CUP coordinates found for About modal"
    exp_col = ((cols - 56) // 2) + 1
    for r, c in cups:
        if r < 1 or r > rows or c < 1 or c > (cols - 55):
            return False, (
                f"Out-of-bounds About modal CUP ({r},{c}) for "
                f"{cols}x{rows} (expected col={exp_col})"
            )
    if not any(c == exp_col for _, c in cups):
        return False, (
            f"About modal column not centered at col={exp_col} "
            f"(observed CUPs: {cups[:10]})"
        )
    return True, f"Centered at col={exp_col} ({len(cups)} rows)"


def run_single_cycle(
    drv: SerialDriver,
    cycle_num: int,
    baseline_free_kb: list,
    baseline_com_sha: list,
) -> tuple:
    """Execute Steps 2..6 on physical RC2014 hardware."""
    tag = f"[Cycle {cycle_num}]"

    # ------------------------------------------------------------------
    # Step 2: Reset fixtures, check Free KB, C99MERR.C multi-error modal
    #         3 ms jitter Down/Down/Up/PgDn scroll + Enter jump Line 7
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Resetting fixtures, checking Free KB, and "
          "testing C99MERR.C Error Modal (3 ms jitter)...", flush=True)
    for cmd in (
        "USER 0",
        "ERA C99SOAK.ASM",
        "ERA C99SOAK.COM",
        "ERA C99SOAK.SYM",
        "ERA C99NOH.ASM",
        "ERA C99MERR.ASM",
        "ERA C99SOAK.C",
        "A:PIP C99SOAK.C=C99SOAK.ORG",
        "ERA C99MERR.C",
        "A:PIP C99MERR.C=C99MERR.ORG",
        "ERA C99NOH.C",
        "A:PIP C99NOH.C=C99NOH.ORG",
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

    p_me, ok = open_file_from_splash(drv, "C99MERR.C")
    if not ok or b"undef_one" not in p_me:
        return False, (
            f"Step 2: Open C99MERR.C failed. Buffer: {repr(p_me[-300:])}"
        )

    p_cp, ok = launch_plugin_slot(drv, b"0", b"\r")
    if not ok:
        return False, (
            f"Step 2: Ctrl+P SECZ80 on C99MERR failed. "
            f"Buffer: {repr(p_cp[-250:])}"
        )
    _, p_em, hit = read_plain_until_any(
        drv, [b"3 ERROR(S)", b"SECZ80 C COMPILER REPORT"], timeout=35.0
    )
    if hit != b"3 ERROR(S)" or b"[Up/Dn] Select" not in p_em:
        return False, (
            f"Step 2: Expected 3 ERROR(S) modal. Buffer: {repr(p_em[-350:])}"
        )

    # 3 ms jitter: Down -> Line 7, Down -> Line 9, Up -> Line 7, PgDn (noop)
    for seq, label in (
        (b"\x1b[B", "Down #1"),
        (b"\x1b[B", "Down #2"),
        (b"\x1b[A", "Up #1"),
        (b"\x1b[6~", "PgDn"),
    ):
        drv.drain(0.2)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.35)
        raw_chk = drv.drain(0.3)
        plain_chk = strip_ansi(raw_chk)
        if b"^K: Editor keys" in plain_chk or b"C99MERR.C*" in plain_chk:
            return False, (
                f"Step 2: Error Modal aborted on 3 ms jitter {label}! "
                f"Buffer: {repr(plain_chk[-300:])}"
            )

    # Enter must jump directly to Error #2 on Line 7 with clean buffer
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_j7, ok = read_plain_until(drv, b"Line    7/", timeout=20.0)
    if not ok or b"C99MERR.C*" in p_j7 or b"[B" in p_j7 or b"[A" in p_j7:
        return False, (
            f"Step 2: Jump-to-Line 7 failed or buffer dirtied! "
            f"Buffer: {repr(p_j7[-350:])}"
        )
    print(f"[+] Step 2: {tag} Free: {free_kb} KB, C99MERR.C 3 ms jitter "
          "scroll & clean jump to Line 7 passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 3: C99SOAK.C compile -> Build Report 3 ms jitter hygiene ->
    #         [O] Open C99SOAK.ASM -> Z80ASM [S] .SYM -> [R] Quick-Run
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Compiling C99SOAK.C, testing Build Report "
          "3 ms jitter hygiene, Z80ASM [S]+[R] Quick-Run...", flush=True)
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    _, p_sp3, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: Ctrl+W from C99MERR.C failed. "
            f"Buffer: {repr(p_sp3[-250:])}"
        )

    p_ok, ok = open_file_from_splash(drv, "C99SOAK.C")
    if not ok or b"LIMIT_N" not in p_ok:
        return False, (
            f"Step 3: Open C99SOAK.C failed. Buffer: {repr(p_ok[-300:])}"
        )

    p_cp0, ok = launch_plugin_slot(drv, b"0", b"\r")
    if not ok:
        return False, (
            f"Step 3: Ctrl+P SECZ80 on C99SOAK failed. "
            f"Buffer: {repr(p_cp0[-250:])}"
        )
    _, p_rep, hit = read_plain_until_any(
        drv, [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"], timeout=45.0
    )
    if (hit != b"SECZ80 C COMPILER REPORT"
            or b"C99SOAK.ASM (OK)" not in p_rep
            or b"Errors : 0" not in p_rep):
        return False, (
            f"Step 3: SECZ80 compile C99SOAK.C failed. "
            f"Buffer: {repr(p_rep[-350:])}"
        )

    # 3 ms jitter Up/Down/PgDn inside Build Report MUST NOT exit/leak!
    for seq, label in (
        (b"\x1b[A", "Up"),
        (b"\x1b[B", "Down"),
        (b"\x1b[6~", "PgDn"),
    ):
        drv.drain(0.15)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.35)
        p_hyg = strip_ansi(drv.drain(0.3))
        if b"^K: Editor keys" in p_hyg or b"C99SOAK.C*" in p_hyg:
            return False, (
                f"Step 3: Build Report aborted on 3 ms jitter {label}! "
                f"Buffer: {repr(p_hyg[-300:])}"
            )

    # Press [O] to open generated C99SOAK.ASM cleanly in SE.COM
    drv.drain(0.15)
    drv.write(b"o")
    raw_oa, _, ok = read_plain_until_re(drv, LINE1_LOADED_RE, timeout=55.0)
    raw_oa += drain_until_quiet(drv, quiet=2.0, max_wait=15.0)
    p_oa = strip_ansi(raw_oa)
    if not ok or b"C99SOAK.ASM" not in p_oa or b"C99SOAK.ASM*" in p_oa:
        return False, (
            f"Step 3: [O] Open C99SOAK.ASM failed or dirty. "
            f"Buffer: {repr(p_oa[-300:])}"
        )

    # Assemble via Z80ASM.PRL (Slot 1) -> [S] .SYM -> [R] Quick-Run
    p_cp1, ok = launch_plugin_slot(drv, b"1", b"\r")
    if not ok:
        return False, (
            f"Step 3: Ctrl+P Z80ASM launch failed. "
            f"Buffer: {repr(p_cp1[-250:])}"
        )
    _, p_as, hit = read_plain_until_any(
        drv, [b"Write .SYM", b"ERROR(S)"], timeout=60.0
    )
    if hit != b"Write .SYM" or b"C99SOAK.COM" not in p_as:
        return False, (
            f"Step 3: Z80ASM assemble C99SOAK.ASM failed. "
            f"Buffer: {repr(p_as[-350:])}"
        )

    drv.drain(0.15)
    drv.write(b"s")
    _, p_sy, ok = read_plain_until(drv, b"Wrote .SYM", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: Z80ASM [S] Write .SYM failed. "
            f"Buffer: {repr(p_sy[-250:])}"
        )

    drv.drain(0.15)
    drv.write(b"r")
    _, p_qr, ok = read_plain_until(drv, QR_BDG_EX, timeout=45.0)
    if not ok or EXPECTED_OUT not in p_qr:
        return False, (
            f"Step 3: Quick-Run C99SOAK.COM failed. "
            f"Buffer: {repr(p_qr[-350:])}"
        )

    drv.drain(0.15)
    drv.write(b"q")
    _, p_q3, ok = read_plain_until(drv, b"C99SOAK.ASM", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3: Quick-Run [Q] return failed. "
            f"Buffer: {repr(p_q3[-250:])}"
        )
    print(f"[+] Step 3: {tag} C99SOAK.C compile, Build Report 3 ms jitter "
          "hygiene, Z80ASM .SYM & Quick-Run passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 4: Z80DBG.PRL [V] VERIFY Lockstep Oracle on C99SOAK.COM
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Running Z80DBG VERIFY Lockstep Oracle on "
          "C99SOAK.COM (_FACT BP)...", flush=True)
    p_cp2, ok = launch_plugin_slot(drv, b"2", b"\r")
    if not ok:
        return False, (
            f"Step 4: Ctrl+P Z80DBG launch failed. "
            f"Buffer: {repr(p_cp2[-250:])}"
        )
    _, p_dg, ok = read_plain_until(drv, b"[PAUSED]", timeout=35.0)
    if not ok or b"C99SOAK.COM" not in p_dg or b"[NAT]" not in p_dg:
        return False, (
            f"Step 4: Z80DBG load C99SOAK.COM failed. "
            f"Buffer: {repr(p_dg[-300:])}"
        )

    drv.drain(0.15)
    drv.write(b"v")
    _, p_vf, ok = read_plain_until(drv, b"[VFY]", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: Switch to [VFY] failed. Buffer: {repr(p_vf[-250:])}"
        )

    drv.drain(0.15)
    drv.write(b"b")
    _, p_bp, ok = read_plain_until(drv, b"TOGGLE BREAKPOINT", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: [B] BP modal missing. Buffer: {repr(p_bp[-250:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"_FACT\r", delay=0.03)
    _, p_bs, ok = read_plain_until(drv, b"BP set at", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: Symbol BP _FACT failed. Buffer: {repr(p_bs[-250:])}"
        )

    drv.drain(0.15)
    drv.write(b"r")
    _, p_bh, ok = read_plain_until(drv, b"Breakpoint hit", timeout=35.0)
    if not ok or b"VFY @" in p_bh:
        return False, (
            f"Step 4: VERIFY BP _FACT failed/diff. "
            f"Buffer: {repr(p_bh[-300:])}"
        )

    for key, label in ((b"s", "Step Into"), (b"n", "Step Over"),
                       (b"u", "Step Out")):
        drv.drain(0.15)
        drv.write(key)
        _, p_st, ok = read_plain_until(drv, b"[PAUSED]", timeout=25.0)
        if not ok or b"VFY @" in p_st:
            return False, (
                f"Step 4: VERIFY {label} failed. "
                f"Buffer: {repr(p_st[-250:])}"
            )

    drv.drain(0.15)
    drv.write(b"b")
    read_plain_until(drv, b"TOGGLE BREAKPOINT", timeout=15.0)
    drv.drain(0.15)
    send_slow(drv, b"-\r", delay=0.03)
    read_plain_until(drv, b"cleared", timeout=15.0)

    drv.drain(0.15)
    drv.write(b"r")
    _, p_dn, ok = read_plain_until(
        drv, b"[EXITED: Ctrl+] Debug]", timeout=55.0
    )
    if not ok or EXPECTED_OUT not in p_dn or b"VFY @" in p_dn:
        return False, (
            f"Step 4: VERIFY run C99SOAK.COM failed. "
            f"Buffer: {repr(p_dn[-350:])}"
        )

    drv.drain(0.15)
    drv.write(b"\x1d")
    _, p_dv, ok = read_plain_until(drv, b"[EXITED]", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: Ctrl+] to Debug failed. Buffer: {repr(p_dv[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    _, p_q4, ok = read_plain_until(drv, b"C99SOAK.ASM", timeout=20.0)
    if not ok:
        return False, (
            f"Step 4: Z80DBG [Q] return failed. Buffer: {repr(p_q4[-250:])}"
        )
    print(f"[+] Step 4: {tag} Z80DBG VERIFY Lockstep (_FACT BP, 0 diffs) "
          "passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 5: Config Modal [2]/[3]/[4] + 3 ms jitter Config/About hygiene
    #         + 120x40 About geometry + Splash RUNCOM + Free KB + Exit
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Testing Config [2]/[3]/[4], 3 ms jitter "
          "Config/About hygiene, 120x40 RUNCOM, & Free KB...", flush=True)
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    _, p_sp5, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5: Ctrl+W to Splash failed. Buffer: {repr(p_sp5[-250:])}"
        )

    # Plugin Manager -> SECZ80 RES -> Config Modal
    drv.drain(0.2)
    drv.write(b"p")
    _, p_pm, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5: Plugin Manager failed. Buffer: {repr(p_pm[-250:])}"
        )
    drv.drain(0.2)
    drv.write(b"m")
    _, p_rs, ok = read_plain_until(drv, b"RES", timeout=25.0)
    if not ok:
        return False, (
            f"Step 5: Toggle SECZ80 RES failed. Buffer: {repr(p_rs[-250:])}"
        )
    drv.drain(0.2)
    drv.write(b"c")
    _, p_cf, ok = read_plain_until(
        drv, b"SECZ80 COMPILER CONFIGURATION", timeout=20.0
    )
    if not ok or b"[4] Strict I/O : OFF" not in p_cf:
        return False, (
            f"Step 5: SECZ80 Config modal missing. "
            f"Buffer: {repr(p_cf[-300:])}"
        )

    # 3 ms jitter arrows/PgDn inside Config modal MUST NOT exit/leak!
    for seq, label in (
        (b"\x1b[A", "Up"),
        (b"\x1b[B", "Down"),
        (b"\x1b[6~", "PgDn"),
    ):
        drv.drain(0.15)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.35)
        p_ch = strip_ansi(drv.drain(0.3))
        if b"Plugin Manager" in p_ch:
            return False, (
                f"Step 5: Config modal aborted on 3 ms jitter {label}! "
                f"Buffer: {repr(p_ch[-250:])}"
            )

    # Toggle [2] BDOS Top, [3] C Comments ON, [4] Strict I/O ON
    drv.drain(0.15)
    drv.write(b"2")
    _, p_c2, ok = read_plain_until(drv, b"BDOS Top (0006H)", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Toggle [2] BDOS Top failed. "
            f"Buffer: {repr(p_c2[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"3")
    _, p_c3, ok = read_plain_until(drv, b"ON (Source Lines)", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Toggle [3] C Comments ON failed. "
            f"Buffer: {repr(p_c3[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"4")
    _, p_c4, ok = read_plain_until(
        drv, b"ON (Require <stdio.h>)", timeout=15.0
    )
    if not ok:
        return False, (
            f"Step 5: Toggle [4] Strict I/O ON failed. "
            f"Buffer: {repr(p_c4[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"\r")
    read_plain_until(drv, b"Plugin Manager", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"q")
    _, p_s5, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5: Exit Plugin Manager failed. "
            f"Buffer: {repr(p_s5[-250:])}"
        )

    # Strict I/O ON must reject C99NOH.C
    p_nh, ok = open_file_from_splash(drv, "C99NOH.C")
    if not ok:
        return False, (
            f"Step 5: Open C99NOH.C failed. Buffer: {repr(p_nh[-250:])}"
        )
    launch_plugin_slot(drv, b"0", b"\r")
    _, p_st, hit = read_plain_until_any(
        drv,
        [b"Missing #include <stdio.h>", b"SECZ80 C COMPILER REPORT"],
        timeout=35.0,
    )
    if hit != b"Missing #include <stdio.h>":
        return False, (
            f"Step 5: Strict I/O rejection missing. "
            f"Buffer: {repr(p_st[-350:])}"
        )
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_ne, ok = read_plain_until(drv, b"C99NOH.C", timeout=15.0)
    if not ok or b"C99NOH.C*" in p_ne:
        return False, (
            f"Step 5: Strict I/O ESC dismiss failed/dirty. "
            f"Buffer: {repr(p_ne[-250:])}"
        )

    # Compile C99SOAK.C under BDOS Top + C Comments ON
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    read_plain_until(drv, b"for about", timeout=20.0)
    p_sk2, ok = open_file_from_splash(drv, "C99SOAK.C")
    if not ok:
        return False, (
            f"Step 5: Re-open C99SOAK.C failed. Buffer: {repr(p_sk2[-250:])}"
        )
    launch_plugin_slot(drv, b"0", b"\r")
    _, p_rc, hit = read_plain_until_any(
        drv, [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"], timeout=45.0
    )
    if (hit != b"SECZ80 C COMPILER REPORT"
            or b"BDOS Top" not in p_rc
            or b"Errors : 0" not in p_rc):
        return False, (
            f"Step 5: BDOS Top + C Comments compile failed. "
            f"Buffer: {repr(p_rc[-350:])}"
        )
    drv.drain(0.15)
    drv.write(b"o")
    raw_oa2, _, ok = read_plain_until_re(drv, LINE1_LOADED_RE, timeout=55.0)
    raw_oa2 += drain_until_quiet(drv, quiet=2.0, max_wait=15.0)
    p_oa2 = strip_ansi(raw_oa2)
    if (not ok or b"0006H" not in p_oa2 or b"; L" not in p_oa2):
        return False, (
            f"Step 5: BDOS Top '(0006H)' or '; L' comment missing in .ASM! "
            f"Buffer: {repr(p_oa2[-350:])}"
        )

    # Restore Config defaults ([2] CCP, [3] OFF, [4] OFF) and SECZ80 DYN
    # before launching 32KB Z80ASM on 912-line multi-page C99SOAK.ASM
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    read_plain_until(drv, b"for about", timeout=20.0)
    drv.drain(0.2)
    drv.write(b"p")
    read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    drv.drain(0.2)
    drv.write(b"c")
    read_plain_until(drv, b"SECZ80 COMPILER CONFIGURATION", timeout=15.0)
    for key, expect in (
        (b"2", b"CCP Safe (0D000H)"),
        (b"3", b"[3] C Comments : OFF"),
        (b"4", b"[4] Strict I/O : OFF"),
    ):
        drv.drain(0.15)
        drv.write(key)
        _, p_rs_k, ok = read_plain_until(drv, expect, timeout=15.0)
        if not ok:
            return False, (
                f"Step 5: Restore config key {key!r} failed. "
                f"Buffer: {repr(p_rs_k[-250:])}"
            )
    drv.drain(0.15)
    drv.write(b"\r")
    read_plain_until(drv, b"Plugin Manager", timeout=15.0)
    drv.drain(0.2)
    drv.write(b"m")
    _, p_dyn, ok = read_plain_until(drv, b"DYN", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5: Restore SECZ80 DYN failed. "
            f"Buffer: {repr(p_dyn[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    read_plain_until(drv, b"for about", timeout=20.0)

    # Re-open BDOS-Top C99SOAK.ASM, assemble via Z80ASM & Quick-Run verify
    p_ra, ok = open_file_from_splash(drv, "C99SOAK.ASM")
    if not ok or b"0006H" not in p_ra:
        return False, (
            f"Step 5: Re-open BDOS-Top C99SOAK.ASM failed. "
            f"Buffer: {repr(p_ra[-300:])}"
        )
    p_cp_b, ok = launch_plugin_slot(drv, b"1", b"\r")
    if not ok:
        return False, (
            f"Step 5: Ctrl+P Z80ASM for BDOS-Top failed. "
            f"Buffer: {repr(p_cp_b[-250:])}"
        )
    _, p_as2, hit = read_plain_until_any(
        drv, [b"Write .SYM", b"ERROR(S)"], timeout=75.0
    )
    if hit != b"Write .SYM":
        return False, (
            f"Step 5: Z80ASM BDOS-Top build failed. "
            f"Buffer: {repr(p_as2[-350:])}"
        )
    drv.drain(0.15)
    drv.write(b"r")
    _, p_qr2, ok = read_plain_until(drv, QR_BDG_EX, timeout=45.0)
    if not ok or EXPECTED_OUT not in p_qr2:
        return False, (
            f"Step 5: BDOS-Top Quick-Run failed. "
            f"Buffer: {repr(p_qr2[-350:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    read_plain_until(drv, b"C99SOAK.ASM", timeout=20.0)
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    read_plain_until(drv, b"for about", timeout=20.0)

    # Switch to 120x40 -> SECZ80 About geometry + 3 ms jitter hygiene
    drv.drain(0.2)
    drv.write(b"c")
    read_plain_until(drv, b"Toggle Option", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"1")
    read_plain_until(drv, b"120x40", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"\x1b")
    read_plain_until(drv, b"for about", timeout=15.0)

    p_cp6, ok = launch_plugin_slot(drv, b"0", b"a")
    if not ok:
        return False, (
            f"Step 5: 120x40 Ctrl+P SECZ80 About failed. "
            f"Buffer: {repr(p_cp6[-250:])}"
        )
    raw_ab, p_ab, ok = read_plain_until(
        drv, b"[Enter] / [ESC] Close", timeout=25.0
    )
    if not ok or b"ABOUT SECZ80.PRL" not in p_ab:
        return False, (
            f"Step 5: SECZ80 About modal missing. "
            f"Buffer: {repr(p_ab[-300:])}"
        )
    ok_geo, geo_msg = verify_about_modal_coords(
        raw_ab, b"ABOUT SECZ80.PRL", 120, 40
    )
    if not ok_geo:
        return False, f"Step 5: {geo_msg}"

    # 3 ms jitter arrows inside About modal MUST NOT dismiss or leak!
    for seq, label in ((b"\x1b[A", "Up"), (b"\x1b[B", "Down")):
        drv.drain(0.15)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.35)
        p_ah = strip_ansi(drv.drain(0.3))
        if b"RUNCOM" in p_ah or b"for about" in p_ah:
            return False, (
                f"Step 5: About modal aborted on 3 ms jitter {label}! "
                f"Buffer: {repr(p_ah[-250:])}"
            )

    drv.drain(0.15)
    drv.write(b"\r")
    _, p_bk, ok = read_plain_until(drv, b"RUNCOM", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Return to Ctrl+P failed. Buffer: {repr(p_bk[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"3")
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_br, ok = read_plain_until(drv, b"Select .COM", timeout=25.0)
    if not ok:
        return False, (
            f"Step 5: 120x40 Splash RUNCOM browser missing. "
            f"Buffer: {repr(p_br[-250:])}"
        )
    drv.drain(0.2)
    send_slow(drv, b"C99SOAK.COM\r", delay=0.03)
    _, p_wq, ok = read_plain_until(drv, QR_BDG_EX, timeout=35.0)
    if not ok or EXPECTED_OUT not in p_wq:
        return False, (
            f"Step 5: 120x40 RUNCOM C99SOAK.COM failed. "
            f"Buffer: {repr(p_wq[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    _, p_q5, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5: 120x40 Splash [Q] return failed. "
            f"Buffer: {repr(p_q5[-250:])}"
        )

    # Restore 80x24 and verify constant Free KB
    drv.drain(0.2)
    drv.write(b"c")
    read_plain_until(drv, b"Toggle Option", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"1")
    read_plain_until(drv, b"80x24", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_end, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Restore 80x24 failed. Buffer: {repr(p_end[-250:])}"
        )
    m_f2 = FREE_KB_RE.search(p_end)
    if m_f2 and int(m_f2.group(1)) != baseline_free_kb[0]:
        return False, (
            f"Step 5: End-of-cycle Free KB drift: {int(m_f2.group(1))} "
            f"vs {baseline_free_kb[0]}"
        )

    drv.drain(0.2)
    drv.write(b"q")
    _, p_ex, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        return False, (
            f"Step 5: Clean exit to J> failed. Buffer: {repr(p_ex[-250:])}"
        )
    print(f"[+] Step 5: {tag} Config [2]/[3]/[4], 3 ms jitter hygiene, "
          f"120x40 About ({geo_msg}), RUNCOM, & Free: "
          f"{baseline_free_kb[0]} KB passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 6: Bare-metal C99SOAK.COM execution & Port A XMODEM SHA-256
    # ------------------------------------------------------------------
    print(f"[*] Step 6: {tag} Executing bare-metal C99SOAK.COM & verifying "
          "Port A XMODEM-CRC SHA-256...", flush=True)
    out_bm, ok = send_cpm_cmd(drv, "C99SOAK", timeout=25.0)
    if not ok or EXPECTED_OUT not in out_bm:
        return False, (
            f"Step 6: Bare-metal C99SOAK.COM output mismatch. "
            f"Buffer: {repr(out_bm[-350:])}"
        )

    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_secz80_xm_") as xtmp:
        dest = os.path.join(xtmp, "C99SOAK.COM")
        if not receive_file_xmodem(deployer, "C99SOAK.COM", dest):
            return False, "Step 6: XMODEM pull of C99SOAK.COM failed."
        with open(dest, "rb") as fp:
            com_bytes = fp.read()
        com_sha = hashlib.sha256(com_bytes).hexdigest()
        if not baseline_com_sha:
            baseline_com_sha.append(com_sha)
        elif com_sha != baseline_com_sha[0]:
            return False, (
                f"Step 6: C99SOAK.COM SHA-256 drift: "
                f"{com_sha[:12]} vs {baseline_com_sha[0][:12]}"
            )

    print(f"[+] Step 6: {tag} Bare-metal C99SOAK.COM and XMODEM SHA-256 "
          f"({com_sha[:12]}...) passed.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: SECZ80.PRL C99-Lite Compiler."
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
        "--deploy-secz80-only", action="store_true",
        help="Deploy only SECZ80.PRL to Drive J:.",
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
    cc_prl = os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL")
    asm_prl = os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL")
    dbg_prl = os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL")
    run_prl = os.path.join(REPO_ROOT, "plugins", "RUNCOM.PRL")
    for p in (se_bin, plug_bin, cc_prl, asm_prl, dbg_prl, run_prl):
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
        "suite": "secz80_soak_hil",
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: SECZ80.PRL C99-LITE COMPILER PIPELINE",
          flush=True)
    cap = args.max_cycles if args.max_cycles > 0 else "unlimited"
    print(f"  Duration Target : {args.duration_seconds}s | Max Cycles : {cap}",
          flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
              "staging SECZ80 assets...", flush=True)
        drv_a.open()
        ctrl = RC2014Controller(drv_a, pdu_manager=pdu, target_drive="J:")
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        if not args.skip_deploy:
            with tempfile.TemporaryDirectory(prefix="hil_secz80_stg_") as tmp:
                cfg_p = os.path.join(tmp, "PLUGIN.CFG")
                cfg_data = (
                    b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
                    b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
                    b"SLOT2=Z80DBG.PRL,DYNAMIC\r\n"
                    b"SLOT3=RUNCOM.PRL,DYNAMIC\r\n"
                    b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
                )
                cfg_data += b"\x1a" * (256 - len(cfg_data))
                with open(cfg_p, "wb") as fp:
                    fp.write(cfg_data)

                soak_p = os.path.join(tmp, "C99SOAK.ORG")
                with open(soak_p, "wb") as fp:
                    fp.write(C99SOAK_C.encode("ascii"))
                merr_p = os.path.join(tmp, "C99MERR.ORG")
                with open(merr_p, "wb") as fp:
                    fp.write(C99MERR_C.encode("ascii"))
                noh_p = os.path.join(tmp, "C99NOH.ORG")
                with open(noh_p, "wb") as fp:
                    fp.write(C99NOH_C.encode("ascii"))

                if args.deploy_secz80_only:
                    payload = [(cc_prl, "SECZ80.PRL")]
                else:
                    payload = [
                        (se_bin, "SE.COM"),
                        (plug_bin, "PLUGIN.PRL"),
                        (cc_prl, "SECZ80.PRL"),
                        (asm_prl, "Z80ASM.PRL"),
                        (dbg_prl, "Z80DBG.PRL"),
                        (run_prl, "RUNCOM.PRL"),
                        (cfg_p, "PLUGIN.CFG"),
                        (soak_p, "C99SOAK.ORG"),
                        (merr_p, "C99MERR.ORG"),
                        (noh_p, "C99NOH.ORG"),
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
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print(f"[+] Step 1: Deployed {len(payload)} asset(s) to J: and "
                  "rebooted cleanly.", flush=True)
        else:
            print("[+] Step 1: Cold boot complete (--skip-deploy).",
                  flush=True)

        soak_start = time.monotonic()
        cycle = 0
        while True:
            cycle += 1
            c_start = time.monotonic()
            ok, detail = run_single_cycle(
                drv_a, cycle, baseline_free_kb, baseline_com_sha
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
                print(f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: {detail}",
                      flush=True)
                if args.max_cycles == 1:
                    break
                print("[*] Recovering RC2014 via cold boot for next cycle...",
                      flush=True)
                if not ctrl.cold_boot(timeout=40.0):
                    print("[-] Recovery cold boot failed; aborting soak.",
                          flush=True)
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
            print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                  flush=True)
            pdu.power_off()

    total_elapsed = time.monotonic() - t_start
    report["elapsed_s"] = round(total_elapsed, 2)
    report["baseline_free_kb"] = (
        baseline_free_kb[0] if baseline_free_kb else None
    )
    report["baseline_com_sha"] = (
        baseline_com_sha[0] if baseline_com_sha else None
    )
    if args.report_json:
        os.makedirs(
            os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
        )
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] SECZ80 Soak finished with {report['cycles_failed']} "
            f"failure(s) across {report['cycles_passed']} passed cycle(s) "
            f"in {total_elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All SECZ80 Compiler Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in "
        f"{total_elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
