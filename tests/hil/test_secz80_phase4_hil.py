#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase4_hil.py - Live Physical RC2014 HIL Test (Phase 4)

Full 6-pass native C build on physical RC2014 silicon driven by SECZ80.COM:
  SEZCPP.COM -> SEZP1.COM -> SEZCG.COM -> SEZOPT.COM -> SEZAS.COM -> SEZLD.COM
  + LIBFLOAT.LIB + LIBC.LIB + CRT0.OBJ (using physical A: RAM disk!)
Exercises:
- SEZCPP function-like macros, # stringize, ## token pasting, #if defined(),
  and CLI -D REV=4.
- RomWBW <hbios.h> on physical RC2014 512KB RAM silicon: hb_present, hb_ver,
  hb_meminfo, hb_poke/hb_peek, and hb_bnkcpy Far-RAM block round-trip.
- Self-compiled IEEE-754 single-precision LIBFLOAT.LIB (-lfloat):
  f32_sqrt(2.0), F32_PI, f32_mul, f32_div, f32_print on real Z80/Z180.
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


HIL4_C = (
    "#include <stdio.h>\r\n"
    "#include <string.h>\r\n"
    "#include <hbios.h>\r\n"
    "#include <float32.h>\r\n"
    "\r\n"
    "#define ADD_M(a, b) ((a) + (b))\r\n"
    "#define STR(x)      #x\r\n"
    "#define MKFN(n)     calc_##n\r\n"
    "\r\n"
    "#if defined(REV) && (REV == 4)\r\n"
    "int MKFN(4)(int x) { return ADD_M(x * 10, REV); }\r\n"
    "#else\r\n"
    "int MKFN(4)(int x) { return 0; }\r\n"
    "#endif\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    unsigned int ver, mem, cur, app, bnk, pk;\r\n"
    "    char src[16], dst[16];\r\n"
    "    f32_t s2;\r\n"
    "\r\n"
    "    ver = hb_ver();\r\n"
    "    mem = hb_meminfo();\r\n"
    "    cur = hb_curbank();\r\n"
    "    app = hb_appbanks();\r\n"
    "    bnk = (HB_APP_COUNT(app) > 0) ? HB_APP_FIRST(app) : (cur - 1);\r\n"
    "    hb_poke(bnk, 0x1000, 0x5A);\r\n"
    "    pk = hb_peek(bnk, 0x1000);\r\n"
    "    strcpy(src, \"RC2014-FAR\");\r\n"
    "    memset(dst, 0, 16);\r\n"
    "    hb_bnkcpy(bnk, 0x1100, cur, (unsigned int)src, 11);\r\n"
    "    hb_bnkcpy(cur, (unsigned int)dst, bnk, 0x1100, 11);\r\n"
    "    s2 = f32_sqrt(F32_TWO);\r\n"
    "\r\n"
    "    puts(STR(SECZ80_PHASE4_RC2014_OK));\r\n"
    "    print_int(calc_4(4)); putchar(' ');\r\n"
    "    print_int(hb_present()); putchar(' ');\r\n"
    "    print_int((int)HB_VER_MAJ(ver)); putchar(' ');\r\n"
    "    print_int((int)(HB_RAM_BANKS(mem) >= 4)); putchar(' ');\r\n"
    "    print_hex(pk); putchar(' ');\r\n"
    "    print_int(strcmp(src, dst) == 0); putchar(' ');\r\n"
    "    f32_print(s2, 4); putchar(' ');\r\n"
    "    f32_print(F32_PI, 4); putchar('\\n');\r\n"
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
        "SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
        "SEZAS.COM", "SEZLD.COM"
    )]
    libs = [os.path.join(lib_dir, "CRT0.OBJ"),
            os.path.join(lib_dir, "LIBC.LIB"),
            os.path.join(lib_dir, "LIBFLOAT.LIB")]
    hdrs = [os.path.join(inc_dir, h) for h in (
        "stdio.h", "string.h", "hbios.h", "float32.h"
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

        with tempfile.TemporaryDirectory(prefix="hil_secz80_p4_") as tmp:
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
                hil4_p = os.path.join(tmp, "HIL4.C")
                with open(hil4_p, "wb") as fo:
                    fo.write(HIL4_C.encode("ascii"))
                deploy_files.append(hil4_p)

                print("[*] Step 2: Deploying Phase 4 toolchain, LIBFLOAT.LIB, "
                      "LIBC.LIB, headers & HIL4.C to J:...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in deploy_files:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: Full Phase 4 toolchain & sources "
                      "deployed to J:.", flush=True)

            for stale in ("HIL4.COM", "HIL4.OBJ"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Running 6-pass native build on physical RC2014 "
                  "(SECZ80 -O1 -T A: -CPP -D REV=4 -LFLOAT -O HIL4.COM "
                  "HIL4.C)...", flush=True)
            t_b0 = time.monotonic()
            drv.reset_buffers()
            drv.write(
                b"SECZ80 -O1 -T A: -CPP -D REV=4 -LFLOAT -O HIL4.COM HIL4.C\r"
            )
            out_b = drv.read_until(b"SEZLD: OK -> HIL4.COM", timeout=180.0)
            out_b += drv.read_until(b"J>", timeout=15.0)
            t_b = time.monotonic() - t_b0
            if b"SEZLD: OK -> HIL4.COM" not in out_b:
                print(f"[-] Step 3: Native 6-pass SECZ80.COM build failed. "
                      f"Buffer: {repr(out_b[-450:])}", flush=True)
                return 1
            print(f"[+] Step 3: All 6 native passes (SEZCPP->SEZP1->SEZCG->"
                  f"SEZOPT->SEZAS->SEZLD + LIBFLOAT) done on RC2014 in "
                  f"{t_b:.2f}s.", flush=True)

            print("[*] Step 4: Executing HIL4.COM on physical RC2014 "
                  "silicon (HBIOS Far-RAM + IEEE-754 float)...", flush=True)
            drv.drain(0.2)
            drv.write(b"HIL4\r")
            out_run = drv.read_until(b"J>", timeout=20.0)
            exp_vals = b"44 1 3 1 005A 1 1.4142 3.1416"
            if (b"SECZ80_PHASE4_RC2014_OK" not in out_run or
                    exp_vals not in out_run):
                print(f"[-] Step 4: HIL4.COM output mismatch. "
                      f"Buffer: {repr(out_run[-350:])}", flush=True)
                return 1
            print("[+] Step 4: HIL4.COM executed on physical RC2014 and "
                  "printed 'SECZ80_PHASE4_RC2014_OK' and "
                  "'44 1 3 1 005A 1 1.4142 3.1416'!", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 Phase 4 RC2014 HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
