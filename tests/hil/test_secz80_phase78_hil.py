#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase78_hil.py - Physical RC2014/SC131 HIL Test (P7/P8)

End-to-end 100% native Phase 7 & Phase 8 C89 build on physical Z80/Z180 silicon
driven by a single SECZ80.COM -O2 command (optional --z180 flag for SC131):
1. Cold-boot physical RC2014/SC131 via PDU to Drive J:.
2. Deploy SECZ80.COM, SEZCPP.COM, SEZP1.COM, SEZCG.COM, SEZOPT.COM, SEZAS.COM,
   SEZLD.COM, CRT0.OBJ, LIBC.LIB, LIBFLOAT.LIB, headers, and HIL78.C.
3. Run native build on physical silicon:
     SECZ80 -O2 [-Z180] -CPP -LFLOAT -T A: -O HIL78.COM HIL78.C
4. Execute HIL78.COM on physical silicon and verify:
   - Phase 7A: whole-struct assignment (LDIR) & nested/anonymous structs.
   - Phase 7B: -O2 speed optimizer & 8-bit __cz_mul16 fast path.
   - Phase 7C/8B: hand-tuned IEEE-754 LIBFLOAT (plus Z180 MLT f32_mul_z180
     under --z180).
   - Phase 8C: ANSI C89 struct/union pass-by-value, hidden-sret return-by-value,
     self-aliasing (p = swap_v(p)), nested call rvalues, and odd-size (5B) args.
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


HIL78_C = (
    "#include <stdio.h>\r\n"
    "#include <math.h>\r\n"
    "\r\n"
    "struct Vec { int x; int y; };\r\n"
    "struct Box {\r\n"
    "    struct { int id; char tag; };\r\n"
    "    struct Vec pos;\r\n"
    "};\r\n"
    "struct Odd5 { char a; int b; int c; };\r\n"
    "\r\n"
    "struct Vec make_v(int x, int y)\r\n"
    "{\r\n"
    "    struct Vec v;\r\n"
    "    v.x = x;\r\n"
    "    v.y = y;\r\n"
    "    return v;\r\n"
    "}\r\n"
    "\r\n"
    "struct Vec swap_v(struct Vec v)\r\n"
    "{\r\n"
    "    int t = v.x;\r\n"
    "    v.x = v.y;\r\n"
    "    v.y = t;\r\n"
    "    return v;\r\n"
    "}\r\n"
    "\r\n"
    "int dot_v(struct Vec a, struct Vec b)\r\n"
    "{\r\n"
    "    return a.x * b.x + a.y * b.y;\r\n"
    "}\r\n"
    "\r\n"
    "int sum_odd(struct Odd5 o, int k)\r\n"
    "{\r\n"
    "    return (int)o.a + o.b + o.c + k;\r\n"
    "}\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    struct Box b1, b2;\r\n"
    "    struct Vec v;\r\n"
    "    struct Odd5 o;\r\n"
    "    float a, b, c;\r\n"
    "    int i, acc;\r\n"
    "\r\n"
    "    b1.id = 7;\r\n"
    "    b1.tag = 'Z';\r\n"
    "    b1.pos = make_v(3, 4);\r\n"
    "    b2 = b1;\r\n"
    "    v = make_v(11, 22);\r\n"
    "    v = swap_v(v);\r\n"
    "    o.a = 5;\r\n"
    "    o.b = 100;\r\n"
    "    o.c = 200;\r\n"
    "    acc = 0;\r\n"
    "    for (i = 1; i <= 10; i++) acc += i * 9;\r\n"
    "    a = 3.1415927f;\r\n"
    "    b = 2.7182818f;\r\n"
    "    c = (a * b) / sqrt(4.0f);\r\n"
    "\r\n"
    "    puts(\"SECZ80_P78_HIL_OK\");\r\n"
    "    printf(\"%d %c %d %d %d %d %d %d \",\r\n"
    "           b2.id, b2.tag, b2.pos.x, b2.pos.y,\r\n"
    "           v.x, v.y,\r\n"
    "           dot_v(make_v(3, 4), make_v(5, 6)),\r\n"
    "           sum_odd(o, 15));\r\n"
    "    printf(\"%d %ld\\n\", acc, (long)(c * 10000.0f + 0.5f));\r\n"
    "    return 0;\r\n"
    "}\r\n"
)

EXPECTED_LINE1 = b"SECZ80_P78_HIL_OK"
EXPECTED_LINE2 = b"7 Z 3 4 22 11 39 320 495 42699"


def main() -> int:
    t0 = time.monotonic()
    args = sys.argv[1:]
    skip_deploy = "--skip-deploy" in args
    use_z180 = "--z180" in args
    port_a = "tcp://172.19.0.1:7001"
    for i, a in enumerate(args):
        if a == "--port" and i + 1 < len(args):
            port_a = args[i + 1]

    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    bins = [os.path.join(REPO_ROOT, b) for b in (
        "SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM",
        "SEZOPT.COM", "SEZAS.COM", "SEZLD.COM",
    )]
    libs = [
        os.path.join(lib_dir, "CRT0.OBJ"),
        os.path.join(lib_dir, "LIBC.LIB"),
        os.path.join(lib_dir, "LIBFLOAT.LIB"),
    ]
    hdrs = [os.path.join(inc_dir, h) for h in (
        "stdio.h", "math.h", "float32.h",
    )]

    for p in bins + libs + hdrs:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1

    mode_lbl = "Z180 (-O2 -Z180)" if use_z180 else "Z80 (-O2)"
    print(f"[*] Step 1: Connecting to {port_a} ({mode_lbl}) and "
          f"cold-booting...", flush=True)
    drv = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv.open()
    ctrl = RC2014Controller(drv, target_drive="J:")

    try:
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: Physical target cold boot failed.", flush=True)
            return 1
        print("[+] Step 1: Physical target booted cleanly to Drive J:.",
              flush=True)

        with tempfile.TemporaryDirectory(prefix="hil_secz80_p78_") as tmp:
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
                src_p = os.path.join(tmp, "HIL78.C")
                with open(src_p, "wb") as fo:
                    fo.write(HIL78_C.encode("ascii"))
                deploy_files.append(src_p)

                print("[*] Step 2: Deploying Phase 7/8 toolchain, libraries, "
                      "headers & HIL78.C to J:...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in deploy_files:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: Full Phase 7/8 toolchain & HIL78.C "
                      "deployed to J:.", flush=True)

            for stale in ("HIL78.COM", "HIL78.OBJ"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            zflag = "-Z180 " if use_z180 else ""
            build_cmd = (
                f"SECZ80 -O2 {zflag}-CPP -LFLOAT -T A: -O HIL78.COM HIL78.C"
            )
            print(f"[*] Step 3: Running native build ({build_cmd})...",
                  flush=True)
            t_b0 = time.monotonic()
            drv.reset_buffers()
            drv.write(f"{build_cmd}\r".encode("ascii"))
            out_b = drv.read_until(b"SEZLD: OK -> HIL78.COM", timeout=180.0)
            out_b += drv.read_until(b"J>", timeout=15.0)
            t_b = time.monotonic() - t_b0
            if b"SEZLD: OK -> HIL78.COM" not in out_b:
                print(f"[-] Step 3: Native SECZ80.COM build failed. "
                      f"Buffer: {repr(out_b[-450:])}", flush=True)
                return 1
            print(f"[+] Step 3: Native {mode_lbl} build completed on silicon "
                  f"in {t_b:.2f}s.", flush=True)

            print("[*] Step 4: Executing HIL78.COM on physical silicon...",
                  flush=True)
            drv.drain(0.2)
            drv.write(b"HIL78\r")
            out_run = drv.read_until(b"J>", timeout=20.0)
            if (EXPECTED_LINE1 not in out_run or
                    EXPECTED_LINE2 not in out_run):
                print(f"[-] Step 4: HIL78.COM output mismatch. "
                      f"Buffer: {repr(out_run[-350:])}", flush=True)
                return 1
            print("[+] Step 4: HIL78.COM verified on silicon: "
                  f"'{EXPECTED_LINE1.decode()}' / "
                  f"'{EXPECTED_LINE2.decode()}'!", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 Phase 7/8 RC2014 HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
