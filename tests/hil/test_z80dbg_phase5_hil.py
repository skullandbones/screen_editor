#!/usr/bin/env python3
"""
tests/hil/test_z80dbg_phase5_hil.py - Live Physical RC2014 HIL Test (Phase 5)

Validates the full C -> ASM -> SYM -> Z80DBG.PRL debugging workflow on
physical RC2014 silicon (tcp://172.19.0.1:7001, Drive J:) inside SE.COM:
1. Cold-boots physical RC2014 to Drive J:.
2. Deploys SE.COM, PLUGIN.PRL, SECZ80.PRL, Z80ASM.PRL, Z80DBG.PRL,
   PLUGIN.CFG, and HILDBG.C to Drive J: via XMODEM.
3. Opens HILDBG.C in SE.COM, compiles HILDBG.C -> HILDBG.ASM via SECZ80.PRL,
   and presses [O] to open HILDBG.ASM directly in SE.COM.
4. Assembles HILDBG.ASM -> HILDBG.COM via Z80ASM.PRL and presses [S] to write
   HILDBG.SYM.
5. Launches Z80DBG.PRL on physical RC2014 silicon:
   - Verifies DISASSEMBLY (.SYM:) loaded HILDBG.SYM.
   - Sets breakpoint on '_fact' ([B]), runs [G] -> verifies hit at _FACT:.
   - Steps [S], clears BPs ([B] '-'), Steps Out [U] -> verifies Step Out.
   - Sets Write Watchpoint on '_g_val' ([W]), runs [G] -> verifies WP trap.
   - Opens 64-entry PC Trace Ring ([T]) -> verifies PC TRACE RING.
   - Clears WPs ([W] '-'), switches to Console ([Tab]), runs [G] to exit ->
     verifies 'Z80DBG_RC2014_OK' and '42 120 0022' inside sandbox.
   - Exits Z80DBG ([Q]) -> verifies SE.COM intact -> exits SE.COM to J>.
6. Runs HILDBG.COM natively on physical RC2014 silicon to verify 100% match
   between sandboxed Z80DBG.PRL and bare-metal Z80 execution.
"""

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

from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

HILDBG_C = (
    "int g_val = 10;\r\n"
    "\r\n"
    "int fact(int n) {\r\n"
    "    if (n <= 1) return 1;\r\n"
    "    return n * fact(n - 1);\r\n"
    "}\r\n"
    "\r\n"
    "int main(void) {\r\n"
    "    int f = fact(5);\r\n"
    "    g_val = g_val + 32;\r\n"
    "    puts(\"Z80DBG_RC2014_OK\");\r\n"
    "    print_int(g_val);\r\n"
    "    putchar(' ');\r\n"
    "    print_int(f);\r\n"
    "    putchar(' ');\r\n"
    "    print_hex(bdos(12, 0));\r\n"
    "    putchar(10);\r\n"
    "    return 0;\r\n"
    "}\r\n"
)


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"

    bins = [
        os.path.join(REPO_ROOT, "SE.COM"),
        os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"),
        os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"),
        os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"),
        os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"),
    ]
    for p in bins:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1

    print("[*] Step 1: Connecting to RC2014 Port A and cold-booting...",
          flush=True)
    drv = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv.open()
    ctrl = RC2014Controller(drv, target_drive="J:")

    try:
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: RC2014 cold boot failed.", flush=True)
            return 1
        print("[+] Step 1: Physical RC2014 booted cleanly to Drive J:.",
              flush=True)

        with tempfile.TemporaryDirectory(prefix="hil_z80dbg_p5_") as tmp:
            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                cfg_p = os.path.join(tmp, "PLUGIN.CFG")
                cfg_b = (
                    b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
                    b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
                    b"SLOT2=Z80DBG.PRL,DYNAMIC\r\n"
                )
                cfg_b += b"\x1a" * (256 - len(cfg_b))
                with open(cfg_p, "wb") as fo:
                    fo.write(cfg_b)

                hil_p = os.path.join(tmp, "HILDBG.C")
                with open(hil_p, "wb") as fo:
                    fo.write(HILDBG_C.encode("ascii"))

                print("[*] Step 2: Deploying SE.COM, plugins (incl. "
                      "Z80DBG.PRL), PLUGIN.CFG & HILDBG.C to J:...",
                      flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in bins + [cfg_p, hil_p]:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: Deployed editor, plugins & HILDBG.C to J:.",
                      flush=True)

            for stale in ("HILDBG.ASM", "HILDBG.COM", "HILDBG.SYM"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Compiling HILDBG.C -> HILDBG.ASM via "
                  "SECZ80.PRL on physical RC2014...", flush=True)
            t_c0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SE HILDBG.C\r")
            out_se = drv.read_until(b"Editor keys", timeout=25.0)
            out_se += drv.drain(0.6)
            if b"HILDBG.C" not in strip_ansi(out_se):
                print(f"[-] Step 3: SE.COM failed to open HILDBG.C. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return 1

            drv.write(b"\x10")
            out_pm = drv.read_until(b"SECZ80", timeout=15.0)
            if b"SECZ80" not in strip_ansi(out_pm):
                print(f"[-] Step 3: SECZ80 missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return 1
            drv.drain(0.4)
            drv.write(b"\r")
            out_rep = drv.read_until(b"Errors : 0", timeout=40.0)
            out_rep += drv.drain(0.5)
            t_c = time.monotonic() - t_c0
            if b"HILDBG.ASM (OK)" not in strip_ansi(out_rep):
                print(f"[-] Step 3: SECZ80.PRL failed. "
                      f"Buffer: {repr(strip_ansi(out_rep)[-350:])}",
                      flush=True)
                return 1

            drv.write(b"o")
            out_op = drv.read_until(b"^K: Editor keys", timeout=25.0)
            out_op += drv.drain(0.8)
            if b"HILDBG.ASM" not in strip_ansi(out_op):
                print(f"[-] Step 3: [O] failed opening HILDBG.ASM. "
                      f"Buffer: {repr(strip_ansi(out_op)[-350:])}", flush=True)
                return 1
            print(f"[+] Step 3: Compiled & opened HILDBG.ASM on RC2014 "
                  f"in {t_c:.2f}s.", flush=True)

            print("[*] Step 4: Assembling HILDBG.ASM -> HILDBG.COM + "
                  "HILDBG.SYM via Z80ASM.PRL...", flush=True)
            t_a0 = time.monotonic()
            drv.write(b"\x10")
            out_pm2 = drv.read_until(b"Z80ASM", timeout=15.0)
            if b"Z80ASM" not in strip_ansi(out_pm2):
                print(f"[-] Step 4: Z80ASM missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm2[-300:])}", flush=True)
                return 1
            drv.drain(0.3)
            drv.write(b"\x1b[B")
            drv.drain(0.3)
            drv.write(b"\r")
            out_z = drv.read_until(b"Write .SYM", timeout=60.0)
            out_z += drv.drain(0.5)
            t_a = time.monotonic() - t_a0
            if b"HILDBG.COM (OK)" not in strip_ansi(out_z):
                print(f"[-] Step 4: Z80ASM.PRL failed. "
                      f"Buffer: {repr(strip_ansi(out_z)[-350:])}", flush=True)
                return 1
            drv.write(b"s")
            out_sy = drv.read_until(b"Wrote .SYM file", timeout=20.0)
            out_sy += drv.drain(0.4)
            if b"Wrote .SYM file" not in strip_ansi(out_sy):
                print(f"[-] Step 4: Failed writing HILDBG.SYM. "
                      f"Buffer: {repr(strip_ansi(out_sy)[-300:])}", flush=True)
                return 1
            drv.write(b"\r")
            drv.read_until(b"Editor keys", timeout=15.0)
            drv.drain(0.6)
            print(f"[+] Step 4: Assembled HILDBG.COM + HILDBG.SYM on RC2014 "
                  f"in {t_a:.2f}s.", flush=True)

            print("[*] Step 5: Debugging HILDBG.COM inside Z80DBG.PRL on "
                  "physical RC2014 silicon...", flush=True)
            drv.write(b"\x10")
            out_pm3 = drv.read_until(b"Z80DBG", timeout=15.0)
            if b"Z80DBG" not in strip_ansi(out_pm3):
                print(f"[-] Step 5: Z80DBG missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm3[-300:])}", flush=True)
                return 1
            drv.drain(0.3)
            drv.write(b"\x1b[B")
            time.sleep(0.25)
            drv.write(b"\x1b[B")
            drv.drain(0.35)
            drv.write(b"\r")
            out_d = drv.read_until(b"DISASSEMBLY (.SYM:", timeout=45.0)
            out_d += drv.drain(0.8)
            if b"DISASSEMBLY (.SYM:" not in strip_ansi(out_d):
                print(f"[-] Step 5: Z80DBG failed loading HILDBG.SYM. "
                      f"Buffer: {repr(strip_ansi(out_d)[-400:])}", flush=True)
                return 1

            # 5a. Breakpoint on _fact + Go
            drv.write(b"b")
            drv.read_until(b"TOGGLE BREAKPOINT", timeout=10.0)
            drv.drain(0.25)
            drv.write(b"_fact\r")
            out_b = drv.read_until(b"BP set at ", timeout=12.0)
            out_b += drv.drain(0.4)
            if b"BPs:1" not in strip_ansi(out_b):
                print(f"[-] Step 5: Failed setting BP on _fact. "
                      f"Buffer: {repr(strip_ansi(out_b)[-350:])}", flush=True)
                return 1
            drv.write(b"g")
            out_bh = drv.read_until(b"Breakpoint hit at ", timeout=25.0)
            out_bh += drv.drain(0.6)
            plain_bh = strip_ansi(out_bh)
            if (b"Breakpoint hit at " not in plain_bh
                    or b"_FACT:" not in plain_bh.upper()):
                print(f"[-] Step 5: Breakpoint hit at _FACT failed. "
                      f"Buffer: {repr(plain_bh[-450:])}", flush=True)
                return 1

            # 5b. Step Into + Clear BPs + Step Out
            drv.write(b"s")
            drv.drain(0.6)
            drv.write(b"b")
            drv.read_until(b"TOGGLE BREAKPOINT", timeout=10.0)
            drv.drain(0.25)
            drv.write(b"-\r")
            drv.read_until(b"BPs:0", timeout=12.0)
            drv.drain(0.4)
            drv.write(b"u")
            out_u = drv.read_until(b"Step Out complete", timeout=25.0)
            out_u += drv.drain(0.5)
            if b"Step Out complete" not in strip_ansi(out_u):
                print(f"[-] Step 5: Step Out failed. "
                      f"Buffer: {repr(strip_ansi(out_u)[-400:])}", flush=True)
                return 1

            # 5c. Write Watchpoint on _g_val + Go
            drv.write(b"w")
            drv.read_until(b"MEMORY WATCHPOINT", timeout=10.0)
            drv.drain(0.25)
            drv.write(b"_g_val\r")
            out_w = drv.read_until(b"WPs:1", timeout=12.0)
            out_w += drv.drain(0.4)
            if b"WPs:1" not in strip_ansi(out_w):
                print(f"[-] Step 5: Failed setting WP on _g_val. "
                      f"Buffer: {repr(strip_ansi(out_w)[-350:])}", flush=True)
                return 1
            drv.write(b"g")
            out_wh = drv.read_until(b":0A->2A @", timeout=25.0)
            out_wh += drv.drain(0.5)
            if b":0A->2A @" not in strip_ansi(out_wh):
                print(f"[-] Step 5: Watchpoint 0A->2A on _g_val missed. "
                      f"Buffer: {repr(strip_ansi(out_wh)[-450:])}", flush=True)
                return 1

            # 5d. Trace Ring [T] -> Clear WPs -> Tab to Console -> Go to exit
            drv.write(b"t")
            out_tr = drv.read_until(b"PC TRACE RING (", timeout=12.0)
            out_tr += drv.drain(0.5)
            if b"PC TRACE RING (" not in strip_ansi(out_tr):
                print(f"[-] Step 5: Trace Ring view missing. "
                      f"Buffer: {repr(strip_ansi(out_tr)[-400:])}", flush=True)
                return 1
            drv.write(b"w")
            drv.read_until(b"MEMORY WATCHPOINT", timeout=10.0)
            drv.drain(0.25)
            drv.write(b"-\r")
            drv.read_until(b"WPs:0", timeout=12.0)
            drv.drain(0.4)

            drv.write(b"r")
            out_g = drv.read_until(b"[EXITED: Ctrl+] Debug]", timeout=30.0)
            out_g += drv.drain(0.6)
            plain_g = strip_ansi(out_g)
            if (b"Z80DBG_RC2014_OK" not in plain_g
                    or b"42 120 0022" not in plain_g):
                print(f"[-] Step 5: Sandboxed HILDBG output mismatch. "
                      f"Buffer: {repr(plain_g[-550:])}", flush=True)
                return 1

            # Toggle Ctrl+] back to Debug View -> Quit Z80DBG -> Quit SE.COM
            drv.write(b"\x1d")
            out_db = drv.read_until(b"Program exited", timeout=15.0)
            out_db += drv.drain(0.4)
            plain_db = strip_ansi(out_db)
            if (b"Program exited" not in plain_db
                    and b"PC TRACE RING" not in plain_db
                    and b"REG POINTER MEMORY (16B)" not in plain_db):
                print(f"[-] Step 5: Ctrl+] did not return to Debug View. "
                      f"Buffer: {repr(plain_db[-400:])}", flush=True)
                return 1
            drv.write(b"q")
            out_q1 = drv.read_until(b"Editor keys", timeout=15.0)
            out_q1 += drv.drain(0.6)
            if b"HILDBG.ASM" not in strip_ansi(out_q1):
                print(f"[-] Step 5: SE.COM restore after Z80DBG failed. "
                      f"Buffer: {repr(strip_ansi(out_q1)[-350:])}", flush=True)
                return 1
            drv.write(b"\x11")
            out_ex = drv.read_until(b"J>", timeout=15.0)
            if b"J>" not in strip_ansi(out_ex):
                print(f"[-] Step 5: Failed exiting SE.COM to J>. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return 1
            print("[+] Step 5: Physical RC2014 Z80DBG.PRL session (BP, Step, "
                  "Step Out, WP 0A->2A, Trace, Console, clean SE restore) "
                  "PASSED!", flush=True)

            print("[*] Step 6: Running HILDBG.COM natively on physical RC2014 "
                  "to confirm 100% parity...", flush=True)
            drv.drain(0.2)
            drv.write(b"HILDBG\r")
            out_nat = drv.read_until(b"J>", timeout=15.0)
            if (b"Z80DBG_RC2014_OK" not in out_nat
                    or b"42 120 0022" not in out_nat):
                print(f"[-] Step 6: Native HILDBG.COM mismatch. "
                      f"Buffer: {repr(out_nat[-350:])}", flush=True)
                return 1
            print("[+] Step 6: Native RC2014 output matched sandboxed "
                  "Z80DBG.PRL 100% ('Z80DBG_RC2014_OK' / '42 120 0022').",
                  flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All Z80DBG Phase 5 RC2014 HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
