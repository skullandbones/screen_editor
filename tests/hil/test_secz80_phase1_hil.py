#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase1_hil.py - Live Physical RC2014 HIL Test (Phase 1)

End-to-end 100% native compilation on physical RC2014 hardware (Drive J:):
1. Cold-boot RC2014 via PDU to Drive J:.
2. Deploy SEZCPP.COM, SEZP1.COM, SEZCG.COM, SEZAS.COM, SEZLD.COM, CRT0.OBJ,
   LIBC.LIB, STDIO.H, CPM.H, and HILC.C.
3. Run native SEZCPP.COM -> SEZP1.COM -> SEZCG.COM on physical RC2014 silicon:
     SEZCPP HILC.C HILC.I
     SEZP1 -C HILC.I HILC.IR
     SEZCG -C HILC.IR HILC.ASM
4. Assemble and link HILC.ASM -> HILC.OBJ -> HILC.COM via SEZAS.COM + SEZLD.COM.
5. Execute HILC.COM directly on physical RC2014 silicon and verify output
   matches expected math/CP/M results.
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


HILC_C = (
    "#include <stdio.h>\r\n"
    "#include <cpm.h>\r\n"
    "\r\n"
    "int gcd(int a, int b)\r\n"
    "{\r\n"
    "    int t;\r\n"
    "    while (b != 0) {\r\n"
    "        t = a % b;\r\n"
    "        a = b;\r\n"
    "        b = t;\r\n"
    "    }\r\n"
    "    return a;\r\n"
    "}\r\n"
    "\r\n"
    "int fact(int n)\r\n"
    "{\r\n"
    "    if (n <= 1) return 1;\r\n"
    "    return n * fact(n - 1);\r\n"
    "}\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    int v = bdos(BDOS_GETVER, 0);\r\n"
    "    puts(\"HELLO FROM RC2014 SECZ80!\");\r\n"
    "    print_int(gcd(1071, 462)); putchar(' ');\r\n"
    "    print_int(fact(7)); putchar(' ');\r\n"
    "    print_hex((unsigned short)v); putchar('\\n');\r\n"
    "    return 0;\r\n"
    "}\r\n"
)


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    bins = [os.path.join(REPO_ROOT, b) for b in (
        "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM", "SEZAS.COM", "SEZLD.COM"
    )]
    libs = [
        os.path.join(lib_dir, "CRT0.OBJ"),
        os.path.join(lib_dir, "LIBC.LIB"),
    ]
    stdio_h = os.path.join(inc_dir, "stdio.h")
    cpm_h = os.path.join(inc_dir, "cpm.h")

    for p in bins + libs + [stdio_h, cpm_h]:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing binary/header: {p}", flush=True)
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

        with tempfile.TemporaryDirectory(prefix="hil_cz80_") as tmp:
            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                hilc_path = os.path.join(tmp, "HILC.C")
                with open(hilc_path, "wb") as fp:
                    fp.write(HILC_C.encode("ascii"))

                stdio_cpm = os.path.join(tmp, "STDIO.H")
                with open(stdio_h, "r") as fi, open(stdio_cpm, "wb") as fo:
                    fo.write(fi.read().replace("\n", "\r\n").encode("ascii"))

                cpm_cpm = os.path.join(tmp, "CPM.H")
                with open(cpm_h, "r") as fi, open(cpm_cpm, "wb") as fo:
                    fo.write(fi.read().replace("\n", "\r\n").encode("ascii"))

                print("[*] Step 2: Deploying SEZCPP, SEZP1, SEZCG, SEZAS, "
                      "SEZLD, CRT0.OBJ, LIBC.LIB, headers & HILC.C to J:...",
                      flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in bins + libs + [stdio_cpm, cpm_cpm, hilc_path]:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: All binaries and C sources deployed to J:.",
                      flush=True)

            for stale in ("HILC.I", "HILC.IR", "HILC.ASM",
                          "HILC.OBJ", "HILC.COM"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Running native SEZCPP -> SEZP1 -> SEZCG on "
                  "physical RC2014 (HILC.C -> HILC.ASM)...", flush=True)
            t_cc0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SEZCPP HILC.C HILC.I\r")
            out_pp = drv.read_until(b"J>", timeout=45.0)
            if b"SEZCPP: OK" not in out_pp:
                print(f"[-] Step 3: Native SEZCPP.COM failed on RC2014. "
                      f"Buffer: {repr(out_pp[-300:])}", flush=True)
                return 1
            drv.reset_buffers()
            drv.write(b"SEZP1 -C HILC.I HILC.IR\r")
            out_p1 = drv.read_until(b"J>", timeout=45.0)
            if b"SEZP1: OK" not in out_p1:
                print(f"[-] Step 3: Native SEZP1.COM failed on RC2014. "
                      f"Buffer: {repr(out_p1[-300:])}", flush=True)
                return 1
            drv.reset_buffers()
            drv.write(b"SEZCG -C HILC.IR HILC.ASM\r")
            out_cg = drv.read_until(b"J>", timeout=45.0)
            t_cc = time.monotonic() - t_cc0
            if b"SEZCG: OK" not in out_cg:
                print(f"[-] Step 3: Native SEZCG.COM failed on RC2014. "
                      f"Buffer: {repr(out_cg[-300:])}", flush=True)
                return 1
            print(f"[+] Step 3: Native SEZP1+SEZCG compiled HILC.C -> "
                  f"HILC.ASM on physical RC2014 in {t_cc:.2f}s.", flush=True)

            print("[*] Step 4: Assembling and linking HILC.ASM -> HILC.COM "
                  "on RC2014 via SEZAS.COM + SEZLD.COM...", flush=True)
            t_al0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SEZAS HILC.ASM HILC.OBJ\r")
            out_as = drv.read_until(b"J>", timeout=45.0)
            if b"SEZAS: OK" not in out_as:
                print(f"[-] Step 4: Native SEZAS.COM failed on RC2014. "
                      f"Buffer: {repr(out_as[-300:])}", flush=True)
                return 1
            drv.reset_buffers()
            drv.write(b"SEZLD -O HILC.COM CRT0.OBJ HILC.OBJ LIBC.LIB\r")
            out_ld = drv.read_until(b"J>", timeout=45.0)
            t_al = time.monotonic() - t_al0
            if b"SEZLD: OK" not in out_ld:
                print(f"[-] Step 4: Native SEZLD.COM failed on RC2014. "
                      f"Buffer: {repr(out_ld[-300:])}", flush=True)
                return 1
            print(f"[+] Step 4: SEZAS+SEZLD built HILC.COM on RC2014 "
                  f"in {t_al:.2f}s.", flush=True)

            print("[*] Step 5: Executing natively compiled HILC.COM on "
                  "physical RC2014 silicon...", flush=True)
            drv.drain(0.2)
            drv.write(b"HILC\r")
            out_run = drv.read_until(b"J>", timeout=12.0)
            if (b"HELLO FROM RC2014 SECZ80!" not in out_run or
                    b"21 5040 0022" not in out_run):
                print(f"[-] Step 5: HILC.COM output mismatch. "
                      f"Buffer: {repr(out_run[-300:])}", flush=True)
                return 1
            print("[+] Step 5: HILC.COM executed on RC2014 and printed "
                  "'HELLO FROM RC2014 SECZ80!' and '21 5040 0022'!",
                  flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 Phase 1 RC2014 HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
