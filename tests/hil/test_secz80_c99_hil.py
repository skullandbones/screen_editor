#!/usr/bin/env python3
"""Physical RC2014 HIL & 1.5-Hour Soak Suite: SECZ80 v1.1.0 C99-Lite IDE.

Exercises the complete 4-plugin Far RAM C99-Lite IDE toolchain on physical
RC2014 Z80/Z180 silicon (Drive J:, Port A tcp://172.19.0.1:7001,
Port B tcp://172.19.0.1:7002):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, SECZ80.PRL, Z80ASM.PRL, Z80DBG.PRL, RUNCOM.PRL,
          PLUGIN.CFG, C99OK.C, C99NOH.C, and C99ERR.C.
  Step 2: SE.COM Editor (C99OK.C) -> SECZ80.PRL v1.1.0 compile (// comments,
          <stdio.h>/<stdbool.h>/<stddef.h>, static inline, restrict, _Bool,
          uint8_t/uint16_t/size_t, loop-scoped for-init decls, implicit
          return 0) -> [O] open C99OK.ASM -> Z80ASM.PRL [S] .SYM + [R]
          Quick-Run -> verify C99OK:SUM=33:BOOL=1:PTR=42 and QR_BDG_EX.
  Step 3: Z80DBG.PRL VERIFY (Lockstep Native-vs-Sim Oracle) on C99OK.COM
          with symbol breakpoint _DBL -> [R]/[S]/[N]/[U]/[R] -> verify
          C99OK:SUM=33:BOOL=1:PTR=42 with zero VFY mismatches -> [Q].
  Step 4: Plugin Manager -> SECZ80 RESIDENT -> Config [4] Strict I/O ON ->
          compile C99NOH.C -> verify 'Missing #include <stdio.h>' error ->
          restore Strict I/O OFF & DYNAMIC -> verify C99NOH.C compiles OK.
  Step 5: Open C99ERR.C (syntax error on line 5) -> SECZ80.PRL Error Modal
          -> Enter jump-to-line -> verify SE.COM cursor lands on Line 5.
  Step 6: Switch to 120x40 Wide IDE -> verify SECZ80.PRL Action 1 About
          modal centering -> 120x40 Splash RUNCOM.PRL -> run C99OK.COM ->
          [Q] back to 120x40 Splash -> restore 80x24.
  Step 7: Clean exit to J> CP/M prompt and bare-metal Z80/Z180 execution of
          freshly built C99OK.COM -> verify C99OK:SUM=33:BOOL=1:PTR=42.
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
EXPECTED_OUT = b"C99OK:SUM=33:BOOL=1:PTR=42"

C99OK_C = (
    "// SECZ80.PRL v1.1.0 C99-Lite HIL test\r\n"
    "#include <stdio.h>\r\n"
    "#include <stdbool.h>\r\n"
    "#include <stddef.h>\r\n"
    "\r\n"
    "static inline int dbl(int v)\r\n"
    "{\r\n"
    "    return v + v;\r\n"
    "}\r\n"
    "\r\n"
    "static int add_ptr(int * restrict p, int * restrict q)\r\n"
    "{\r\n"
    "    return *p + *q;\r\n"
    "}\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    bool ok = true;\r\n"
    "    _Bool no = false;\r\n"
    "    uint16_t acc = 0;\r\n"
    "    for (int i = 1; i <= 4; i++) {\r\n"
    "        acc += dbl(i);\r\n"
    "    }\r\n"
    "    for (int i = 0; i < 6; i++) {\r\n"
    "        if (i == 2) continue;\r\n"
    "        if (i == 5) break;\r\n"
    "        acc += i;\r\n"
    "    }\r\n"
    "    uint8_t bonus = 5;\r\n"
    "    acc += bonus;\r\n"
    "    int x = 17;\r\n"
    "    int y = 25;\r\n"
    "    int p = add_ptr(&x, &y);\r\n"
    "    int *np = NULL;\r\n"
    "    if (ok && !no && np == NULL) {\r\n"
    "        printf(\"C99OK:SUM=%u:BOOL=%d:PTR=%d\\r\\n\", acc, ok, p);\r\n"
    "    }\r\n"
    "}\r\n"
)

C99NOH_C = (
    "// Missing <stdio.h> strict check fixture\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    puts(\"NOHDR_OK\");\r\n"
    "}\r\n"
)

C99ERR_C = (
    "// Syntax error jump-to-line fixture\r\n"
    "#include <stdio.h>\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    int bad = ;\r\n"
    "    return bad;\r\n"
    "}\r\n"
)


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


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


def read_plain_until_any(
    drv: SerialDriver, markers: list, timeout: float = 35.0
) -> tuple:
    """Read serial bytes until any marker appears in ANSI-stripped output."""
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
                    raw += drv.drain(0.25)
                    return raw, strip_ansi(raw), mk
        else:
            time.sleep(0.03)
    plain = strip_ansi(raw)
    for mk in markers:
        if mk in plain:
            return raw, plain, mk
    return raw, plain, None


def launch_plugin_slot(
    drv: SerialDriver, digit: bytes, action_key: bytes = b"\r"
) -> tuple:
    """Open Ctrl+P popup, select slot digit ('0'..'3'), trigger action."""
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
    raw: bytes, header: bytes, cols: int, rows: int
) -> tuple:
    """Verify centered 56x9 About modal cursor coordinates."""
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


def open_file_from_splash(drv: SerialDriver, filename: str) -> tuple:
    """Open a file from SE.COM Splash Screen via 'o' Tier 1 browser."""
    drv.drain(0.2)
    drv.write(b"o")
    _, plain_op, ok = read_plain_until(
        drv, b"Enter filename to open:", timeout=20.0
    )
    if not ok:
        return plain_op, False
    drv.drain(0.2)
    send_slow(drv, f"{filename}\r".encode("ascii"))
    _, plain_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=30.0)
    if not ok or filename.encode("ascii") not in plain_ed:
        return plain_ed, False
    return plain_ed, True


def run_single_cycle(drv: SerialDriver, cycle_num: int) -> tuple:
    """Execute Steps 2..7 on physical RC2014 hardware."""
    tag = f"[Cycle {cycle_num}]"

    # ------------------------------------------------------------------
    # Step 2: C99OK.C -> SECZ80.PRL -> [O] ASM -> Z80ASM [S]+[R] QuickRun
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Compiling C99OK.C via SECZ80 v1.1.0 -> "
          f"Z80ASM [S]+[R] Quick-Run...", flush=True)
    drv.drain(0.25)
    drv.write(b"\r")
    drv.read_until(b"J>", timeout=8.0)
    drv.drain(0.2)
    send_slow(drv, b"SE C99OK.C\r")
    _, plain_se, ok = read_plain_until(drv, b"^K: Editor keys", timeout=30.0)
    if not ok or b"C99OK.C" not in plain_se:
        msg = f"SE C99OK.C load failed. Buf: {repr(plain_se[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    plain_cp, ok_p = launch_plugin_slot(drv, b"0", b"\r")
    if not ok_p:
        msg = f"Ctrl+P SECZ80 launch failed. Buf: {repr(plain_cp[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    _, plain_cc, hit = read_plain_until_any(
        drv, [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"], timeout=45.0
    )
    if (hit != b"SECZ80 C COMPILER REPORT"
            or b"C99OK.ASM (OK)" not in plain_cc
            or b"Errors : 0" not in plain_cc):
        msg = f"SECZ80 compile C99OK.C failed. Buf: {repr(plain_cc[-350:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    # Press [O] to open generated C99OK.ASM in SE.COM (644 lines)
    drv.drain(0.15)
    drv.write(b"o")
    _, plain_oa, ok = read_plain_until(drv, b"^K: Editor keys", timeout=35.0)
    if not ok or b"C99OK.ASM" not in plain_oa:
        msg = f"[O] Open C99OK.ASM failed. Buf: {repr(plain_oa[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    # Assemble C99OK.ASM via Z80ASM.PRL -> [S] .SYM -> [R] Quick-Run
    plain_cp1, ok_p1 = launch_plugin_slot(drv, b"1", b"\r")
    if not ok_p1:
        msg = f"Ctrl+P Z80ASM launch failed. Buf: {repr(plain_cp1[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    _, plain_as, hit = read_plain_until_any(
        drv, [b"Write .SYM", b"ERROR(S)"], timeout=60.0
    )
    if hit != b"Write .SYM" or b"C99OK.COM" not in plain_as:
        msg = f"Z80ASM assemble C99OK.ASM failed. Buf: {repr(plain_as[-350:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    drv.drain(0.15)
    drv.write(b"s")
    _, plain_sy, ok = read_plain_until(drv, b"Wrote .SYM", timeout=20.0)
    if not ok:
        msg = f"Z80ASM [S] Write .SYM failed. Buf: {repr(plain_sy[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    drv.drain(0.15)
    drv.write(b"r")
    _, plain_qr, ok = read_plain_until(drv, QR_BDG_EX, timeout=45.0)
    if not ok or EXPECTED_OUT not in plain_qr:
        msg = f"Quick-Run C99OK.COM failed. Buf: {repr(plain_qr[-350:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    drv.drain(0.15)
    drv.write(b"q")
    _, plain_q2, ok = read_plain_until(drv, b"C99OK.ASM", timeout=20.0)
    if not ok:
        msg = f"Step 2 [Q] return failed. Buf: {repr(plain_q2[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    print(f"[+] Step 2: {tag} SECZ80 C99OK.C -> Z80ASM [S]+[R] Quick-Run "
          f"(C99OK:SUM=33:BOOL=1:PTR=42) verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 3: Z80DBG VERIFY Lockstep Oracle on SECZ80-Compiled C99OK.COM
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Running Z80DBG VERIFY Lockstep Oracle on "
          f"C99OK.COM (_DBL BP)...", flush=True)
    plain_cp2, ok_p2 = launch_plugin_slot(drv, b"2", b"\r")
    if not ok_p2:
        msg = f"Ctrl+P Z80DBG launch failed. Buf: {repr(plain_cp2[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    _, plain_dg, ok = read_plain_until(drv, b"[PAUSED]", timeout=35.0)
    if not ok or b"C99OK.COM" not in plain_dg or b"[NAT]" not in plain_dg:
        msg = f"Z80DBG load C99OK.COM failed. Buf: {repr(plain_dg[-300:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"

    # Switch to [VFY] Lockstep Oracle
    drv.drain(0.15)
    drv.write(b"v")
    _, plain_vf, ok = read_plain_until(drv, b"[VFY]", timeout=15.0)
    if not ok:
        msg = f"[V] switch to [VFY] failed. Buf: {repr(plain_vf[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"

    # Set symbol breakpoint on _DBL (emitted by SECZ80.PRL -> Z80ASM .SYM)
    drv.drain(0.15)
    drv.write(b"b")
    _, plain_bp, ok = read_plain_until(drv, b"TOGGLE BREAKPOINT", timeout=15.0)
    if not ok:
        msg = f"[B] BP modal missing. Buf: {repr(plain_bp[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    drv.drain(0.15)
    send_slow(drv, b"_DBL\r")
    _, plain_bs, ok = read_plain_until(drv, b"BP set at", timeout=15.0)
    if not ok:
        msg = f"Symbol BP _DBL failed. Buf: {repr(plain_bs[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"

    # Run to _DBL in VERIFY Lockstep mode
    drv.drain(0.15)
    drv.write(b"r")
    _, plain_bh, ok = read_plain_until(drv, b"Breakpoint hit", timeout=35.0)
    if not ok or b"VFY @" in plain_bh:
        msg = f"VERIFY BP _DBL failed/diff. Buf: {repr(plain_bh[-300:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"

    # Step Into [S], Step Over [N], Step Out [U] in VERIFY Lockstep
    for key, label in ((b"s", "Step Into"), (b"n", "Step Over"),
                       (b"u", "Step Out")):
        drv.drain(0.15)
        drv.write(key)
        _, plain_st, ok = read_plain_until(drv, b"[PAUSED]", timeout=25.0)
        if not ok or b"VFY @" in plain_st:
            msg = f"VERIFY {label} failed. Buf: {repr(plain_st[-250:])}"
            print(f"[-] Step 3: {tag} {msg}", flush=True)
            return False, f"Step 3: {msg}"

    # Clear all breakpoints ([B] -> '-' -> Enter) then run to exit in [VFY]
    drv.drain(0.15)
    drv.write(b"b")
    read_plain_until(drv, b"TOGGLE BREAKPOINT", timeout=15.0)
    drv.drain(0.15)
    send_slow(drv, b"-\r")
    read_plain_until(drv, b"cleared", timeout=15.0)

    drv.drain(0.15)
    drv.write(b"r")
    _, plain_dn, ok = read_plain_until(
        drv, b"[EXITED: Ctrl+] Debug]", timeout=45.0
    )
    if not ok or EXPECTED_OUT not in plain_dn or b"VFY @" in plain_dn:
        msg = f"VERIFY run C99OK.COM failed. Buf: {repr(plain_dn[-350:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"

    drv.drain(0.15)
    drv.write(b"\x1d")
    _, plain_dv, ok = read_plain_until(drv, b"[EXITED]", timeout=15.0)
    if not ok:
        msg = f"Ctrl+] to Debug failed. Buf: {repr(plain_dv[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    drv.drain(0.15)
    drv.write(b"q")
    _, plain_q3, ok = read_plain_until(drv, b"C99OK.ASM", timeout=20.0)
    if not ok:
        msg = f"Step 3 [Q] return failed. Buf: {repr(plain_q3[-250:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    print(f"[+] Step 3: {tag} Z80DBG VERIFY Lockstep on C99OK.COM (_DBL "
          f"BP + 0 diffs) verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 4: SECZ80 Config [4] Strict I/O ON/OFF on C99NOH.C
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Testing SECZ80 Config [4] Strict I/O ON & "
          f"OFF on C99NOH.C...", flush=True)
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        msg = f"Ctrl+W to Splash failed. Buf: {repr(plain_sp[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    # Open Plugin Manager -> toggle SECZ80 (slot 0) to RES -> Config [4] ON
    drv.drain(0.2)
    drv.write(b"p")
    _, plain_pm, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        msg = f"Plugin Manager open failed. Buf: {repr(plain_pm[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.2)
    drv.write(b"m")
    _, plain_rs, ok = read_plain_until(drv, b"RES", timeout=25.0)
    if not ok:
        msg = f"Toggle SECZ80 to RES failed. Buf: {repr(plain_rs[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.2)
    drv.write(b"c")
    _, plain_cf, ok = read_plain_until(drv, b"[1-4] Toggle", timeout=20.0)
    if not ok or b"[4] Strict I/O : OFF" not in plain_cf:
        msg = f"SECZ80 Config default OFF missing. Buf: {repr(plain_cf[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.15)
    drv.write(b"4")
    _, plain_c4, ok = read_plain_until(
        drv, b"ON (Require <stdio.h>)", timeout=15.0
    )
    if not ok:
        msg = f"Toggle Strict I/O ON failed. Buf: {repr(plain_c4[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.15)
    drv.write(b"\r")
    read_plain_until(drv, b"Plugin Manager", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"q")
    _, plain_s4, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        msg = f"Exit Plugin Manager failed. Buf: {repr(plain_s4[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    # Open C99NOH.C and compile -> expect Missing #include <stdio.h>
    plain_nh, ok_nh = open_file_from_splash(drv, "C99NOH.C")
    if not ok_nh:
        msg = f"Open C99NOH.C failed. Buf: {repr(plain_nh[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    launch_plugin_slot(drv, b"0", b"\r")
    _, plain_st, hit = read_plain_until_any(
        drv,
        [b"Missing #include <stdio.h>", b"SECZ80 C COMPILER REPORT"],
        timeout=35.0,
    )
    if hit != b"Missing #include <stdio.h>":
        msg = f"Strict I/O error missing. Buf: {repr(plain_st[-350:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.15)
    drv.write(b"\x1b")  # Dismiss error modal
    read_plain_until(drv, b"C99NOH.C", timeout=15.0)

    # Restore Strict I/O OFF and SECZ80 DYNAMIC via Plugin Manager
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    read_plain_until(drv, b"for about", timeout=20.0)
    drv.drain(0.2)
    drv.write(b"p")
    read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    drv.drain(0.2)
    drv.write(b"c")
    read_plain_until(drv, b"[1-4] Toggle", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"4")
    _, plain_off, ok = read_plain_until(
        drv, b"[4] Strict I/O : OFF", timeout=15.0
    )
    if not ok:
        msg = f"Restore Strict I/O OFF failed. Buf: {repr(plain_off[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.15)
    drv.write(b"\r")
    read_plain_until(drv, b"Plugin Manager", timeout=15.0)
    drv.drain(0.2)
    drv.write(b"m")
    _, plain_dn2, ok = read_plain_until(drv, b"DYN", timeout=20.0)
    if not ok:
        msg = f"Restore SECZ80 DYN failed. Buf: {repr(plain_dn2[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.15)
    drv.write(b"q")
    read_plain_until(drv, b"for about", timeout=20.0)

    # Re-open C99NOH.C with Strict I/O OFF -> verify clean compile
    plain_nh2, ok_nh2 = open_file_from_splash(drv, "C99NOH.C")
    if not ok_nh2:
        msg = f"Re-open C99NOH.C failed. Buf: {repr(plain_nh2[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    launch_plugin_slot(drv, b"0", b"\r")
    _, plain_ok2, hit = read_plain_until_any(
        drv, [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"], timeout=35.0
    )
    if hit != b"SECZ80 C COMPILER REPORT" or b"Errors : 0" not in plain_ok2:
        msg = f"C99NOH.C OFF compile failed. Buf: {repr(plain_ok2[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.drain(0.15)
    drv.write(b"\r")
    read_plain_until(drv, b"C99NOH.C", timeout=15.0)
    print(f"[+] Step 4: {tag} Strict I/O ON rejection & OFF clean compile "
          f"verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 5: C99ERR.C Syntax Error Modal & Jump-to-Line 5
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Testing SECZ80 Error Modal & Jump-to-Line 5 "
          f"on C99ERR.C...", flush=True)
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    read_plain_until(drv, b"for about", timeout=20.0)
    plain_er, ok_er = open_file_from_splash(drv, "C99ERR.C")
    if not ok_er:
        msg = f"Open C99ERR.C failed. Buf: {repr(plain_er[-250:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    launch_plugin_slot(drv, b"0", b"\r")
    _, plain_em, hit = read_plain_until_any(
        drv, [b"ERROR(S)", b"SECZ80 C COMPILER REPORT"], timeout=35.0
    )
    if hit != b"ERROR(S)" or b"5" not in plain_em:
        msg = f"C99ERR.C Error Modal missing. Buf: {repr(plain_em[-300:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"

    # Press Enter to jump directly to error line 5 in SE.COM
    drv.drain(0.15)
    drv.write(b"\r")
    _, plain_j5, ok = read_plain_until(drv, b"Line    5/", timeout=20.0)
    if not ok:
        msg = f"Jump-to-Line 5 failed. Buf: {repr(plain_j5[-300:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"
    print(f"[+] Step 5: {tag} SECZ80 Error Modal & Jump-to-Line 5 verified.",
          flush=True)

    # ------------------------------------------------------------------
    # Step 6: 120x40 Wide IDE SECZ80 About Geometry & Splash RUNCOM
    # ------------------------------------------------------------------
    print(f"[*] Step 6: {tag} Testing 120x40 SECZ80 About modal & Splash "
          f"RUNCOM on C99OK.COM...", flush=True)
    drv.drain(0.15)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    read_plain_until(drv, b"for about", timeout=20.0)

    # Switch to 120x40
    drv.drain(0.2)
    drv.write(b"c")
    read_plain_until(drv, b"Toggle Option", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"1")
    read_plain_until(drv, b"120x40", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"\x1b")
    read_plain_until(drv, b"for about", timeout=15.0)

    # Open Ctrl+P -> slot 0 (SECZ80) -> 'a' (Action 1 About)
    plain_cp6, ok_p6 = launch_plugin_slot(drv, b"0", b"a")
    if not ok_p6:
        msg = (f"120x40 Ctrl+P SECZ80 About failed. "
               f"Buf: {repr(plain_cp6[-250:])}")
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    raw_ab, plain_ab, ok = read_plain_until(
        drv, b"[Enter] / [ESC] Close", timeout=25.0
    )
    if not ok or b"ABOUT SECZ80.PRL" not in plain_ab:
        msg = f"SECZ80 About modal missing. Buf: {repr(plain_ab[-300:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    ok_geo, geo_msg = verify_about_modal_coords(
        raw_ab, b"ABOUT SECZ80.PRL", 120, 40
    )
    if not ok_geo:
        print(f"[-] Step 6: {tag} {geo_msg}", flush=True)
        return False, f"Step 6: {geo_msg}"

    # Close About -> returns to Ctrl+P -> launch slot 3 (RUNCOM)
    drv.drain(0.15)
    drv.write(b"\r")
    _, plain_bk, ok = read_plain_until(drv, b"RUNCOM", timeout=15.0)
    if not ok:
        msg = f"Return to Ctrl+P failed. Buf: {repr(plain_bk[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    drv.write(b"3")
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")
    _, plain_br, ok = read_plain_until(drv, b"Select .COM", timeout=25.0)
    if not ok:
        msg = (f"120x40 Splash RUNCOM browser missing. "
               f"Buf: {repr(plain_br[-250:])}")
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.2)
    send_slow(drv, b"C99OK.COM\r")
    _, plain_wq, ok = read_plain_until(drv, QR_BDG_EX, timeout=35.0)
    if not ok or EXPECTED_OUT not in plain_wq:
        msg = f"120x40 RUNCOM C99OK.COM failed. Buf: {repr(plain_wq[-300:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.drain(0.15)
    drv.write(b"q")
    _, plain_q6, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok:
        msg = f"120x40 Splash [Q] return failed. Buf: {repr(plain_q6[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Restore 80x24
    drv.drain(0.2)
    drv.write(b"c")
    read_plain_until(drv, b"Toggle Option", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"1")
    read_plain_until(drv, b"80x24", timeout=15.0)
    drv.drain(0.15)
    drv.write(b"\x1b")
    read_plain_until(drv, b"for about", timeout=15.0)
    print(f"[+] Step 6: {tag} 120x40 SECZ80 About ({geo_msg}) & Splash RUNCOM "
          f"verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 7: Exit to J> & Bare-Metal Z80/Z180 Execution of C99OK.COM
    # ------------------------------------------------------------------
    print(f"[*] Step 7: {tag} Exiting to J> & running C99OK.COM on bare "
          f"Z80/Z180 silicon...", flush=True)
    drv.drain(0.2)
    drv.write(b"q")
    _, plain_ex, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        msg = f"Clean exit to J> failed. Buf: {repr(plain_ex[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    drv.drain(0.2)
    send_slow(drv, b"C99OK\r")
    _, plain_bm, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok or EXPECTED_OUT not in plain_bm:
        msg = f"Bare-metal C99OK.COM mismatch. Buf: {repr(plain_bm[-300:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    print(f"[+] Step 7: {tag} Clean J> exit & bare-metal C99OK.COM "
          f"({EXPECTED_OUT.decode('ascii')}) verified.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SECZ80 v1.1.0 C99-Lite IDE RC2014 HIL & Soak Suite."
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
            REPO_ROOT, "scratch", "secz80_c99_hil_report.json"
        ),
        help="Path to write JSON soak summary report",
    )
    args = parser.parse_args()

    t0 = time.monotonic()
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plug_bin = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    cc_bin = os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL")
    asm_bin = os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL")
    dbg_bin = os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL")
    rc_bin = os.path.join(REPO_ROOT, "plugins", "RUNCOM.PRL")
    for path in (se_bin, plug_bin, cc_bin, asm_bin, dbg_bin, rc_bin):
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

        with tempfile.TemporaryDirectory(prefix="hil_secz80_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
                b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
                b"SLOT2=Z80DBG.PRL,DYNAMIC\r\n"
                b"SLOT3=RUNCOM.PRL,DYNAMIC\r\n"
                b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)

            ok_path = os.path.join(tmp, "C99OK.C")
            with open(ok_path, "wb") as fp:
                fp.write(C99OK_C.encode("ascii"))
            noh_path = os.path.join(tmp, "C99NOH.C")
            with open(noh_path, "wb") as fp:
                fp.write(C99NOH_C.encode("ascii"))
            err_path = os.path.join(tmp, "C99ERR.C")
            with open(err_path, "wb") as fp:
                fp.write(C99ERR_C.encode("ascii"))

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
                    (cc_bin, "SECZ80.PRL"),
                    (asm_bin, "Z80ASM.PRL"),
                    (dbg_bin, "Z80DBG.PRL"),
                    (rc_bin, "RUNCOM.PRL"),
                    (cfg_path, "PLUGIN.CFG"),
                    (ok_path, "C99OK.C"),
                    (noh_path, "C99NOH.C"),
                    (err_path, "C99ERR.C"),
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
            print("[+] Step 1: RC2014 booted and J: staged with SECZ80 "
                  "v1.1.0 IDE toolchain.", flush=True)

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
            f"[-] SECZ80 C99-Lite HIL finished with "
            f"{report['cycles_failed']} failure(s) across "
            f"{report['cycles_passed']} passed cycle(s) in {elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All SECZ80 C99-Lite HIL tests PASSED "
        f"({report['cycles_passed']} cycle(s)) in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
