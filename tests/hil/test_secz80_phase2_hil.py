#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase2_hil.py - Live Physical RC2014 HIL Test (Phase 2)

End-to-end 100% native optimizing C pipeline on physical RC2014 hardware:
1. Cold-boot physical RC2014 via PDU to Drive J:.
2. Deploy SEZCC1.COM, SEZOPT.COM, STDIO.H, CPM.H, IO.H, HILP2.C, SE.COM,
   PLUGIN.PRL, Z80ASM.PRL, and DYNAMIC PLUGIN.CFG.
3. Run native SEZCC1.COM on physical silicon: SEZCC1 HILP2.C HILP20.ASM.
4. Run native SEZOPT.COM on physical silicon: SEZOPT HILP20.ASM HILP2.ASM.
5. Assemble HILP2.ASM -> HILP2.COM via SE.COM + Z80ASM.PRL (Ctrl+P).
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
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    sezcc1_bin = os.path.join(REPO_ROOT, "SEZCC1.COM")
    sezopt_bin = os.path.join(REPO_ROOT, "SEZOPT.COM")
    plugin_prl = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    z80asm_prl = os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    stdio_h = os.path.join(inc_dir, "stdio.h")
    cpm_h = os.path.join(inc_dir, "cpm.h")
    io_h = os.path.join(inc_dir, "io.h")

    for p in (se_bin, sezcc1_bin, sezopt_bin, plugin_prl, z80asm_prl,
              stdio_h, cpm_h, io_h):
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
                cfg_path = os.path.join(tmp, "PLUGIN.CFG")
                cfg_data = (
                    b"SLOT0=Z80ASM.PRL,DYNAMIC\r\n"
                    b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                    b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
                )
                cfg_data += b"\x1a" * (256 - len(cfg_data))
                with open(cfg_path, "wb") as fp:
                    fp.write(cfg_data)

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

                print("[*] Step 2: Deploying SEZCC1.COM, SEZOPT.COM, headers, "
                      "HILP2.C, SE.COM, and Z80ASM.PRL to J:...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                deploy_list = [sezcc1_bin, sezopt_bin, se_bin, plugin_prl,
                               z80asm_prl, cfg_path, hilp2_path] + hdr_paths
                for fpath in deploy_list:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: All Phase 2 binaries and sources "
                      "deployed to J:.", flush=True)

            for stale in ("HILP20.ASM", "HILP2.ASM", "HILP2.COM"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Running native SEZCC1.COM on physical RC2014 "
                  "(HILP2.C -> HILP20.ASM)...", flush=True)
            t_cc0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SEZCC1 HILP2.C HILP20.ASM\r")
            out_cc = drv.read_until(b"J>", timeout=45.0)
            t_cc = time.monotonic() - t_cc0
            if b"SEZCC1: OK" not in out_cc:
                print(f"[-] Step 3: Native SEZCC1.COM failed on RC2014. "
                      f"Buffer: {repr(out_cc[-300:])}", flush=True)
                return 1
            print(f"[+] Step 3: Native SEZCC1.COM compiled HILP2.C -> "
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

            print("[*] Step 5: Assembling HILP2.ASM -> HILP2.COM on RC2014 "
                  "via SE.COM + Z80ASM.PRL...", flush=True)
            drv.drain(0.2)
            drv.write(b"SE HILP2.ASM\r")
            out_se = drv.read_until(b"Line    1/", timeout=30.0)
            if b"Line    1/" not in out_se:
                print(f"[-] Step 5: SE.COM failed opening HILP2.ASM. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return 1
            drv.drain(0.6)

            drv.write(b"\x10")
            out_pm = drv.read_until(b"Z80ASM", timeout=15.0)
            if b"Z80ASM" not in out_pm:
                print(f"[-] Step 5: Z80ASM missing in Ctrl+P menu. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return 1
            drv.drain(0.2)

            t_asm0 = time.monotonic()
            drv.write(b"\r")
            out_rep = drv.read_until(b"Z80 ASSEMBLER REPORT", timeout=25.0)
            out_rep += drv.drain(0.6)
            t_asm = time.monotonic() - t_asm0
            if (b"Z80 ASSEMBLER REPORT" not in out_rep or
                    b"HILP2.COM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 5: Z80ASM.PRL failed assembling HILP2.ASM. "
                      f"Buffer: {repr(out_rep[:1200])}", flush=True)
                return 1

            drv.write(b"\r")
            drv.read_until(b"J:HILP2.ASM", timeout=15.0)
            drv.drain(0.4)
            drv.write(b"\x11")
            out_ex = drv.read_until(b"J>", timeout=12.0)
            if b"J>" not in out_ex:
                print(f"[-] Step 5: Failed exiting SE.COM to J>. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return 1
            print(f"[+] Step 5: Z80ASM.PRL assembled HILP2.ASM -> HILP2.COM "
                  f"on RC2014 in {t_asm:.2f}s (0 errors).", flush=True)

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
