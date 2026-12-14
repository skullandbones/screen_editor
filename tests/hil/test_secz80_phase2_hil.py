#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase2_hil.py - Live Physical RC2014 HIL Test (Phase 2)

End-to-end 100% native optimizing C pipeline on physical RC2014 hardware:
1. Cold-boot physical RC2014 via PDU to Drive J:.
2. Deploy SEZCPP.COM, SEZP1.COM, SEZCG.COM, SEZOPT.COM, SEZAS.COM, SEZLD.COM,
   CRT0.OBJ, LIBC.LIB, STDIO.H, CPM.H, IO.H, and HILP2.C.
3. Run native SEZCPP.COM -> SEZP1.COM -> SEZCG.COM on physical silicon:
     SEZCPP HILP2.C HILP2.I
     SEZP1 -C HILP2.I HILP2.IR
     SEZCG -C HILP2.IR HILP20.ASM
4. Run native SEZOPT.COM on physical silicon: SEZOPT HILP20.ASM HILP2.ASM.
5. Assemble and link HILP2.ASM -> HILP2.COM via SEZAS.COM + SEZLD.COM.
6. Execute HILP2.COM directly on physical RC2014 silicon and verify exact
   enum/typedef/struct/switch/goto/fnptr/fastcall/32-bit long output.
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


HILP2_C = (
    "#include <stdio.h>\r\n"
    "#include <cpm.h>\r\n"
    "#include <io.h>\r\n"
    "\r\n"
    "enum Op { OP_ADD = 1, OP_MUL = 2 };\r\n"
    "struct Pair { short x; short y; };\r\n"
    "typedef struct Pair Pair;\r\n"
    "\r\n"
    "int __fastcall leaf_sum(int a)\r\n"
    "{\r\n"
    "    return a + 7;\r\n"
    "}\r\n"
    "\r\n"
    "int op_add(int a, int b) { return a + b; }\r\n"
    "int op_mul(int a, int b) { return a * b; }\r\n"
    "\r\n"
    "int apply(int (*fn)(int, int), Pair *p)\r\n"
    "{\r\n"
    "    return fn(p->x, p->y);\r\n"
    "}\r\n"
    "\r\n"
    "int dispatch(int k, Pair *p)\r\n"
    "{\r\n"
    "    int r;\r\n"
    "    switch (k) {\r\n"
    "    case OP_ADD: r = apply(op_add, p); break;\r\n"
    "    case OP_MUL: r = apply(op_mul, p); break;\r\n"
    "    default: goto fail;\r\n"
    "    }\r\n"
    "    return r;\r\n"
    "fail:\r\n"
    "    return -1;\r\n"
    "}\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    Pair pt;\r\n"
    "    unsigned long ux, uy, prod;\r\n"
    "    int v;\r\n"
    "    ux = 0xFFFFFFFFUL;\r\n"
    "    uy = 65537UL;\r\n"
    "    prod = 100000UL * 300UL;\r\n"
    "    v = bdos(BDOS_GETVER, 0);\r\n"
    "    pt.x = 6;\r\n"
    "    pt.y = 7;\r\n"
    "    puts(\"SECZ80 PHASE2 RC2014 OK!\");\r\n"
    "    print_int(dispatch(OP_ADD, &pt)); putchar(' ');\r\n"
    "    print_int(dispatch(OP_MUL, &pt)); putchar(' ');\r\n"
    "    print_int(leaf_sum(35)); putchar(' ');\r\n"
    "    print_ulong(ux / uy); putchar(' ');\r\n"
    "    print_ulong(prod); putchar(' ');\r\n"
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
        "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM",
        "SEZOPT.COM", "SEZAS.COM", "SEZLD.COM"
    )]
    libs = [
        os.path.join(lib_dir, "CRT0.OBJ"),
        os.path.join(lib_dir, "LIBC.LIB"),
    ]
    stdio_h = os.path.join(inc_dir, "stdio.h")
    cpm_h = os.path.join(inc_dir, "cpm.h")
    io_h = os.path.join(inc_dir, "io.h")

    for p in bins + libs + [stdio_h, cpm_h, io_h]:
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

        with tempfile.TemporaryDirectory(prefix="hil_secz80_p2_") as tmp:
            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                hilp2_path = os.path.join(tmp, "HILP2.C")
                with open(hilp2_path, "wb") as fp:
                    fp.write(HILP2_C.encode("ascii"))

                hdr_paths = []
                for src_h, dst_name in ((stdio_h, "STDIO.H"),
                                        (cpm_h, "CPM.H"),
                                        (io_h, "IO.H")):
                    dst_h = os.path.join(tmp, dst_name)
                    with open(src_h, "r") as fi, open(dst_h, "wb") as fo:
                        fo.write(fi.read().replace("\n", "\r\n")
                                 .encode("ascii"))
                    hdr_paths.append(dst_h)

                print("[*] Step 2: Deploying SEZCPP, SEZP1, SEZCG, SEZOPT, "
                      "SEZAS, SEZLD, CRT0.OBJ, LIBC.LIB, headers & HILP2.C...",
                      flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                deploy_list = bins + libs + [hilp2_path] + hdr_paths
                for fpath in deploy_list:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: All Phase 2 binaries and sources "
                      "deployed to J:.", flush=True)

            for stale in ("HILP2.I", "HILP2.IR", "HILP20.ASM", "HILP2.ASM",
                          "HILP2.OBJ", "HILP2.COM"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Running native SEZCPP -> SEZP1 -> SEZCG on "
                  "physical RC2014 (HILP2.C -> HILP20.ASM)...", flush=True)
            t_cc0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SEZCPP HILP2.C HILP2.I\r")
            out_pp = drv.read_until(b"J>", timeout=45.0)
            if b"SEZCPP: OK" not in out_pp:
                print(f"[-] Step 3: Native SEZCPP.COM failed on RC2014. "
                      f"Buffer: {repr(out_pp[-300:])}", flush=True)
                return 1
            drv.reset_buffers()
            drv.write(b"SEZP1 -C HILP2.I HILP2.IR\r")
            out_p1 = drv.read_until(b"J>", timeout=45.0)
            if b"SEZP1: OK" not in out_p1:
                print(f"[-] Step 3: Native SEZP1.COM failed on RC2014. "
                      f"Buffer: {repr(out_p1[-300:])}", flush=True)
                return 1
            drv.reset_buffers()
            drv.write(b"SEZCG -C HILP2.IR HILP20.ASM\r")
            out_cg = drv.read_until(b"J>", timeout=45.0)
            t_cc = time.monotonic() - t_cc0
            if b"SEZCG: OK" not in out_cg:
                print(f"[-] Step 3: Native SEZCG.COM failed on RC2014. "
                      f"Buffer: {repr(out_cg[-300:])}", flush=True)
                return 1
            print(f"[+] Step 3: Native SEZP1+SEZCG compiled HILP2.C -> "
                  f"HILP20.ASM on RC2014 in {t_cc:.2f}s.", flush=True)

            print("[*] Step 4: Running native SEZOPT.COM on physical RC2014 "
                  "(HILP20.ASM -> HILP2.ASM)...", flush=True)
            t_opt0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SEZOPT HILP20.ASM HILP2.ASM\r")
            out_opt = drv.read_until(b"J>", timeout=45.0)
            t_opt = time.monotonic() - t_opt0
            if b"SEZOPT: OK" not in out_opt:
                print(f"[-] Step 4: Native SEZOPT.COM failed on RC2014. "
                      f"Buffer: {repr(out_opt[-300:])}", flush=True)
                return 1
            print(f"[+] Step 4: Native SEZOPT.COM optimized HILP20.ASM -> "
                  f"HILP2.ASM on RC2014 in {t_opt:.2f}s.", flush=True)

            print("[*] Step 5: Assembling and linking HILP2.ASM -> HILP2.COM "
                  "on RC2014 via SEZAS.COM + SEZLD.COM...", flush=True)
            t_al0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SEZAS HILP2.ASM HILP2.OBJ\r")
            out_as = drv.read_until(b"J>", timeout=45.0)
            if b"SEZAS: OK" not in out_as:
                print(f"[-] Step 5: Native SEZAS.COM failed on RC2014. "
                      f"Buffer: {repr(out_as[-300:])}", flush=True)
                return 1
            drv.reset_buffers()
            drv.write(b"SEZLD -O HILP2.COM CRT0.OBJ HILP2.OBJ LIBC.LIB\r")
            out_ld = drv.read_until(b"J>", timeout=45.0)
            t_al = time.monotonic() - t_al0
            if b"SEZLD: OK" not in out_ld:
                print(f"[-] Step 5: Native SEZLD.COM failed on RC2014. "
                      f"Buffer: {repr(out_ld[-300:])}", flush=True)
                return 1
            print(f"[+] Step 5: SEZAS+SEZLD built HILP2.COM on RC2014 "
                  f"in {t_al:.2f}s.", flush=True)

            print("[*] Step 6: Executing natively compiled & optimized "
                  "HILP2.COM on physical RC2014 silicon...", flush=True)
            drv.drain(0.2)
            drv.write(b"HILP2\r")
            out_run = drv.read_until(b"J>", timeout=15.0)
            exp_vals = b"13 42 42 65535 30000000 0022"
            if (b"SECZ80 PHASE2 RC2014 OK!" not in out_run or
                    exp_vals not in out_run):
                print(f"[-] Step 6: HILP2.COM output mismatch. "
                      f"Buffer: {repr(out_run[-350:])}", flush=True)
                return 1
            print("[+] Step 6: HILP2.COM executed on physical RC2014 and "
                  "printed 'SECZ80 PHASE2 RC2014 OK!' and "
                  "'13 42 42 65535 30000000 0022'!", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 Phase 2 RC2014 HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
