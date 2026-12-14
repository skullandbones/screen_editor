#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase3_hil.py - Live Physical RC2014 HIL Test (Phase 3)

100% self-contained multi-file native C build on physical RC2014 silicon
driven by a single SECZ80.COM command (zero host assembler, zero SE.COM):
1. Cold-boot physical RC2014 via PDU to Drive J:.
2. Deploy SECZ80.COM, SEZCPP.COM, SEZP1.COM, SEZCG.COM, SEZOPT.COM, SEZAS.COM,
   SEZLD.COM, CRT0.OBJ, LIBC.LIB, headers, and a 2-file C project (HIL3A.C +
   HIL3B.C + HIL3.H).
3. Run single command on physical RC2014:
     SECZ80 -O1 -CPP -T A: -M -O HIL3.COM HIL3A.C HIL3B.C
   Verifies A:$$$.SUB batch chaining across all 9 native passes using the
   physical RC2014 A: RAM disk for intermediates.
4. Execute HIL3.COM on physical RC2014 silicon and verify exact multi-file,
   static-scope, BSS-init, <string.h>/<stdlib.h>, 32-bit long & BDOS output.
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


HIL3_H = (
    "extern int g_mul;\r\n"
    "extern int g_buf[4];\r\n"
    "int helper_calc(int a, int b);\r\n"
    "int helper_str(void);\r\n"
)

HIL3B_C = (
    "#include <string.h>\r\n"
    "#include <stdlib.h>\r\n"
    "#include \"HIL3.H\"\r\n"
    "\r\n"
    "int g_mul = 6;\r\n"
    "\r\n"
    "static int tag(int x)\r\n"
    "{\r\n"
    "    return x + 10;\r\n"
    "}\r\n"
    "\r\n"
    "int helper_calc(int a, int b)\r\n"
    "{\r\n"
    "    return (a + b) * g_mul + tag(2);\r\n"
    "}\r\n"
    "\r\n"
    "int helper_str(void)\r\n"
    "{\r\n"
    "    char s[16];\r\n"
    "    strcpy(s, \"RC2014\");\r\n"
    "    g_buf[1] = (int)strlen(s) + abs(-14) + atoi(\"22\");\r\n"
    "    return (strcmp(s, \"RC2014\") == 0) ? g_buf[1] : -1;\r\n"
    "}\r\n"
)

HIL3A_C = (
    "#include <stdio.h>\r\n"
    "#include <cpm.h>\r\n"
    "#include \"HIL3.H\"\r\n"
    "\r\n"
    "int g_buf[4];\r\n"
    "\r\n"
    "static int tag(int x)\r\n"
    "{\r\n"
    "    return x + 100;\r\n"
    "}\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    int bss0;\r\n"
    "    unsigned long q;\r\n"
    "    int v;\r\n"
    "    bss0 = (g_buf[0] == 0 && g_buf[1] == 0);\r\n"
    "    q = 0xFFFFFFFFUL / 65537UL;\r\n"
    "    v = bdos(BDOS_GETVER, 0);\r\n"
    "    puts(\"SECZ80 PHASE3 RC2014 OK!\");\r\n"
    "    print_int(bss0); putchar(' ');\r\n"
    "    print_int(helper_calc(3, 4)); putchar(' ');\r\n"
    "    print_int(helper_str()); putchar(' ');\r\n"
    "    print_int(tag(5)); putchar(' ');\r\n"
    "    print_ulong(q); putchar(' ');\r\n"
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
        "SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM",
        "SEZOPT.COM", "SEZAS.COM", "SEZLD.COM"
    )]
    libs = [os.path.join(lib_dir, "CRT0.OBJ"),
            os.path.join(lib_dir, "LIBC.LIB")]
    hdrs = [os.path.join(inc_dir, h) for h in (
        "stdio.h", "cpm.h", "string.h", "stdlib.h"
    )]

    for p in bins + libs + hdrs:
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

        with tempfile.TemporaryDirectory(prefix="hil_secz80_p3_") as tmp:
            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                deploy_files = list(bins) + list(libs)
                for src_h in hdrs:
                    dst_h = os.path.join(tmp, os.path.basename(src_h).upper())
                    with open(src_h, "r") as fi, open(dst_h, "wb") as fo:
                        fo.write(fi.read().replace("\n", "\r\n")
                                 .encode("ascii"))
                    deploy_files.append(dst_h)
                for fname, body in (("HIL3.H", HIL3_H),
                                    ("HIL3A.C", HIL3A_C),
                                    ("HIL3B.C", HIL3B_C)):
                    dst = os.path.join(tmp, fname)
                    with open(dst, "wb") as fo:
                        fo.write(body.encode("ascii"))
                    deploy_files.append(dst)

                print("[*] Step 2: Deploying SECZ80 toolchain, CRT0.OBJ, "
                      "LIBC.LIB, headers & 2-file C project to J:...",
                      flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in deploy_files:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: Full Phase 3 toolchain & sources "
                      "deployed to J:.", flush=True)

            for stale in ("HIL3.COM", "HIL3.MAP", "HIL3A.OBJ", "HIL3B.OBJ"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Running single-command native multi-file build "
                  "(SECZ80 -O1 -CPP -T A: -M -O HIL3.COM HIL3A.C HIL3B.C)...",
                  flush=True)
            t_b0 = time.monotonic()
            drv.reset_buffers()
            drv.write(
                b"SECZ80 -O1 -CPP -T A: -M -O HIL3.COM HIL3A.C HIL3B.C\r"
            )
            out_b = drv.read_until(b"SEZLD: OK -> HIL3.COM", timeout=180.0)
            out_b += drv.read_until(b"J>", timeout=15.0)
            t_b = time.monotonic() - t_b0
            if b"SEZLD: OK -> HIL3.COM" not in out_b:
                print(f"[-] Step 3: Native SECZ80.COM multi-file build failed. "
                      f"Buffer: {repr(out_b[-450:])}", flush=True)
                return 1
            print(f"[+] Step 3: All 9 native passes (SEZP1->SEZCG->SEZOPT->"
                  f"SEZAS->SEZLD via A: RAM disk) completed on RC2014 in "
                  f"{t_b:.2f}s.", flush=True)

            print("[*] Step 4: Executing natively compiled & linked "
                  "HIL3.COM on physical RC2014 silicon...", flush=True)
            drv.drain(0.2)
            drv.write(b"HIL3\r")
            out_run = drv.read_until(b"J>", timeout=15.0)
            exp_vals = b"1 54 42 105 65535 0022"
            if (b"SECZ80 PHASE3 RC2014 OK!" not in out_run or
                    exp_vals not in out_run):
                print(f"[-] Step 4: HIL3.COM output mismatch. "
                      f"Buffer: {repr(out_run[-350:])}", flush=True)
                return 1
            print("[+] Step 4: HIL3.COM executed on physical RC2014 and "
                  "printed 'SECZ80 PHASE3 RC2014 OK!' and "
                  "'1 54 42 105 65535 0022'!", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 Phase 3 RC2014 HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
