#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase5_hil.py - Live Physical RC2014 HIL Test (Phase 5)

Validates SECZ80.PRL (32KB Far RAM in-editor C compiler plugin) on physical
RC2014 silicon (Drive J:) inside SE.COM:
1. Cold-boots physical RC2014 to Drive J:.
2. Deploys SE.COM, PLUGIN.PRL, SECZ80.PRL, Z80ASM.PRL, PLUGIN.CFG, and HIL5.C.
3. Opens HIL5.C in SE.COM, invokes SECZ80.PRL via Ctrl+P -> compiles HIL5.C
   to HIL5.ASM directly in 32KB Far RAM and verifies Tier 2 Build Report.
4. Presses [O] to open HIL5.ASM in SE.COM via Host API +119, invokes
   Z80ASM.PRL via Ctrl+P -> Down -> Enter -> assembles HIL5.COM (0 errors).
5. Exits SE.COM (Ctrl+Q) and runs HIL5.COM on physical RC2014 silicon,
   verifying exact runtime output.
"""

import os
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


HIL5_C = (
    "#define NMAX 6\r\n"
    "int g_tbl[4];\r\n"
    "\r\n"
    "int fact(int n) {\r\n"
    "    if (n <= 1) return 1;\r\n"
    "    return n * fact(n - 1);\r\n"
    "}\r\n"
    "\r\n"
    "int main(void) {\r\n"
    "    int i;\r\n"
    "    int s = 0;\r\n"
    "    for (i = 1; i <= NMAX; i++) s += i;\r\n"
    "    g_tbl[0] = 21;\r\n"
    "    g_tbl[1] = s;\r\n"
    "    puts(\"SECZ80_PRL_RC2014_OK\");\r\n"
    "    print_int(g_tbl[0] + g_tbl[1]);\r\n"
    "    putchar(' ');\r\n"
    "    print_int(fact(5));\r\n"
    "    putchar(' ');\r\n"
    "    print_hex(bdos(12, 0));\r\n"
    "    putchar(10);\r\n"
    "    return 0;\r\n"
    "}\r\n"
)


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"

    bins = [
        os.path.join(REPO_ROOT, "SE.COM"),
        os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"),
        os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"),
        os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"),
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

        with tempfile.TemporaryDirectory(prefix="hil_secz80_p5_") as tmp:
            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                cfg_p = os.path.join(tmp, "PLUGIN.CFG")
                cfg_b = (
                    b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
                    b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
                )
                cfg_b += b"\x1a" * (256 - len(cfg_b))
                with open(cfg_p, "wb") as fo:
                    fo.write(cfg_b)

                hil5_p = os.path.join(tmp, "HIL5.C")
                with open(hil5_p, "wb") as fo:
                    fo.write(HIL5_C.encode("ascii"))

                print("[*] Step 2: Deploying SE.COM, PLUGIN.PRL, SECZ80.PRL, "
                      "Z80ASM.PRL, PLUGIN.CFG & HIL5.C to J:...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in bins + [cfg_p, hil5_p]:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: Phase 5 editor, plugins & HIL5.C deployed "
                      "to J:.", flush=True)

            for stale in ("HIL5.ASM", "HIL5.COM"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Opening HIL5.C in SE.COM and compiling via "
                  "SECZ80.PRL (32KB Far RAM)...", flush=True)
            t_c0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SE HIL5.C\r")
            out_se = drv.read_until(b"1/23", timeout=25.0)
            if b"1/23" not in out_se:
                print(f"[-] Step 3: SE.COM failed to open HIL5.C. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return 1
            drv.drain(0.6)

            drv.write(b"\x10")
            out_pm = drv.read_until(b"SECZ80", timeout=15.0)
            if b"SECZ80" not in out_pm:
                print(f"[-] Step 3: SECZ80 missing in Ctrl+P menu. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return 1
            drv.drain(0.4)
            drv.write(b"\r")
            out_rep = drv.read_until(b"Errors : 0", timeout=35.0)
            out_rep += drv.drain(0.5)
            t_c = time.monotonic() - t_c0
            if (b"SECZ80 C COMPILER REPORT" not in out_rep or
                    b"HIL5.ASM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 3: SECZ80.PRL build report mismatch. "
                      f"Buffer: {repr(out_rep[-350:])}", flush=True)
                return 1
            print(f"[+] Step 3: SECZ80.PRL compiled HIL5.C -> HIL5.ASM on "
                  f"physical RC2014 in {t_c:.2f}s (0 errors).", flush=True)

            print("[*] Step 4: Pressing [O] to open HIL5.ASM and assembling "
                  "via Z80ASM.PRL...", flush=True)
            t_a0 = time.monotonic()
            drv.write(b"o")
            out_op = drv.read_until(b"^K: Editor keys", timeout=25.0)
            out_op += drv.drain(0.6)
            if b"HIL5.ASM" not in out_op or b"ORG" not in out_op:
                print(f"[-] Step 4: [O] failed to load HIL5.ASM. "
                      f"Buffer: {repr(out_op[-350:])}", flush=True)
                return 1

            drv.write(b"\x10")
            out_pm2 = drv.read_until(b"Z80ASM", timeout=15.0)
            if b"Z80ASM" not in out_pm2:
                print(f"[-] Step 4: Z80ASM missing in Ctrl+P menu. "
                      f"Buffer: {repr(out_pm2[-300:])}", flush=True)
                return 1
            drv.drain(0.3)
            drv.write(b"\x1b[B")
            drv.drain(0.3)
            drv.write(b"\r")
            out_z = drv.read_until(b"Errors : 0", timeout=45.0)
            out_z += drv.drain(0.5)
            t_a = time.monotonic() - t_a0
            if (b"Z80 ASSEMBLER REPORT" not in out_z or
                    b"HIL5.COM (OK)" not in out_z or
                    b"Errors : 0" not in out_z):
                print(f"[-] Step 4: Z80ASM.PRL failed on HIL5.ASM. "
                      f"Buffer: {repr(out_z[-350:])}", flush=True)
                return 1
            drv.write(b"\r")
            drv.read_until(b"HIL5.ASM", timeout=15.0)
            drv.drain(0.4)
            drv.write(b"\x11")
            out_ex = drv.read_until(b"J>", timeout=15.0)
            if b"J>" not in out_ex:
                print(f"[-] Step 4: Failed exiting SE.COM to J>. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return 1
            print(f"[+] Step 4: [O] opened HIL5.ASM and Z80ASM.PRL assembled "
                  f"HIL5.COM on RC2014 in {t_a:.2f}s (0 errors).", flush=True)

            print("[*] Step 5: Executing HIL5.COM on physical RC2014 "
                  "silicon...", flush=True)
            drv.drain(0.2)
            drv.write(b"HIL5\r")
            out_run = drv.read_until(b"J>", timeout=15.0)
            if (b"SECZ80_PRL_RC2014_OK" not in out_run or
                    b"42 120 0022" not in out_run):
                print(f"[-] Step 5: HIL5.COM output mismatch. "
                      f"Buffer: {repr(out_run[-350:])}", flush=True)
                return 1
            print("[+] Step 5: HIL5.COM executed on physical RC2014 and "
                  "printed 'SECZ80_PRL_RC2014_OK' / '42 120 0022'!", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 Phase 5 RC2014 HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
