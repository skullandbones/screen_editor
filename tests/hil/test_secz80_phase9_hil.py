#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase9_hil.py - Physical RC2014/SC131 HIL Test (Phase 9)

Validates SECZ80 Phase 9A, 9B, and 9C end-to-end on physical RC2014 silicon
(Z80 by default; pass --z180 when a Z180/SC131 HIL rig is connected):
1. Builds HIL9A.COM (-O2, plus -Z180 under --z180) and SECCZ.COM (--opt-hot,
   plus --z180 under --z180) on the host, then cold-boots physical RC2014 to J:.
2. Deploys HIL9A.COM, SECCZ.COM, SE.COM, PLUGIN.PRL, SECZ80.PRL, Z80ASM.PRL,
   PLUGIN.CFG, P9B.TXT, P9C.C, and P9CW.C via XMODEM to Drive J:.
3. Phase 9A: Executes HIL9A.COM on physical silicon, validating 16/32-bit
   integer multiplication (Z80 fast path or Z180 hardware MLT under --z180)
   and SEZP1 ANSI C89 octal/hex/single-char escapes.
4. Phase 9B: Runs SECCZ.COM (SEC.COM compiled by SECZ80 --opt-hot) on physical
   silicon across Splash, About, Memory Info, Config, File Browser, Open
   P9B.TXT, text insertion, Save As P9BOUT.TXT, Quit, and verifies P9BOUT.TXT.
5. Phase 9C (Part 1): Opens P9C.C in SE.COM, compiles via SECZ80.PRL, opens
   P9C.ASM via [O], assembles via Z80ASM.PRL, executes P9C.COM on physical
   silicon, and verifies C89 escapes, anonymous nested structs, and LDIR
   whole-struct copies.
6. Phase 9C (Part 2): Enables SECZ80.PRL Config [5] Warnings (-Wall) resident
   in Far RAM, opens P9CW.C, compiles via SECZ80.PRL, and verifies exact
   Build Report counts (Warn : 1, Err : 0) on physical silicon.
"""

import os
import subprocess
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


HIL9A_C = (
    "#include <stdio.h>\n"
    "\n"
    "int main(void)\n"
    "{\n"
    "    int a = 7, b = 9;\n"
    "    int c = 300, d = 100;\n"
    "    int e = -123, f = 45;\n"
    "    unsigned int ua = 255u, ub = 255u;\n"
    "    long la = 100000L, lb = 12345L;\n"
    "    long lc = -70000L, ld = 3000L;\n"
    "    long le = 46340L;\n"
    "    const char *esc1 = \"\\033[7m\";\n"
    "    const char *esc2 = \"\\0001\";\n"
    "    int ctrl = '\\a' + '\\b' + '\\f' + '\\v';\n"
    "\n"
    "    puts(\"SECZ80_P9A_HIL_OK\");\n"
    "    printf(\"%d %d %d %u \", a * b, c * d, e * f, ua * ub);\n"
    "    printf(\"%ld %ld %ld \", la * lb, lc * ld, le * le);\n"
    "    printf(\"%d %d %d %d\\n\",\n"
    "           (int)esc1[0], (int)esc2[0], (int)esc2[1], ctrl);\n"
    "    return 0;\n"
    "}\n"
)

EXPECTED_P9A_1 = b"SECZ80_P9A_HIL_OK"
EXPECTED_P9A_2 = (
    b"63 30000 -5535 65025 1234500000 -210000000 2147395600 27 0 49 38"
)

P9B_TXT = (
    "Line 1 of P9B\r\n"
    "Line 2 of P9B\r\n"
    "Line 3 of P9B\r\n"
)

P9C_C = (
    "struct Pt {\r\n"
    "    int x;\r\n"
    "    int y;\r\n"
    "};\r\n"
    "struct Box {\r\n"
    "    int id;\r\n"
    "    struct Pt inner;\r\n"
    "    int tag;\r\n"
    "};\r\n"
    "struct Anon {\r\n"
    "    int a;\r\n"
    "    struct {\r\n"
    "        int u;\r\n"
    "        struct {\r\n"
    "            int p;\r\n"
    "            int q;\r\n"
    "        };\r\n"
    "    };\r\n"
    "    int b;\r\n"
    "};\r\n"
    "struct Pt g_pt;\r\n"
    "int main(void) {\r\n"
    "    char *s1 = \"\\033[7m\";\r\n"
    "    char *s2 = \"\\0001\";\r\n"
    "    char *s3 = \"\\x41\\x42\\x0f\";\r\n"
    "    unsigned char *su = \"\\377\";\r\n"
    "    struct Anon an;\r\n"
    "    struct Pt a;\r\n"
    "    struct Pt b;\r\n"
    "    struct Pt c;\r\n"
    "    struct Pt e;\r\n"
    "    struct Pt f;\r\n"
    "    struct Pt *ptr;\r\n"
    "    struct Box b1;\r\n"
    "    struct Box b2;\r\n"
    "    print_int(s1[0]); putchar(' ');\r\n"
    "    print_int(s1[1]); putchar(' ');\r\n"
    "    print_int(s2[0]); putchar(' ');\r\n"
    "    print_int(s2[1]); putchar(' ');\r\n"
    "    print_int(s3[0]); putchar(' ');\r\n"
    "    print_int(s3[1]); putchar(' ');\r\n"
    "    print_int(s3[2]); putchar(' ');\r\n"
    "    print_int(su[0]); putchar(' ');\r\n"
    "    print_int('\\033'); putchar(' ');\r\n"
    "    print_int('\\x1b'); putchar(' ');\r\n"
    "    print_int('\\a'); putchar(' ');\r\n"
    "    print_int('\\b'); putchar(' ');\r\n"
    "    print_int('\\f'); putchar(' ');\r\n"
    "    print_int('\\v'); putchar(10);\r\n"
    "    an.a = 1; an.u = 2; an.p = 3; an.q = 4; an.b = 5;\r\n"
    "    print_int(sizeof(struct Anon)); putchar(' ');\r\n"
    "    print_int(an.a); putchar(' ');\r\n"
    "    print_int(an.u); putchar(' ');\r\n"
    "    print_int(an.p); putchar(' ');\r\n"
    "    print_int(an.q); putchar(' ');\r\n"
    "    print_int(an.b); putchar(10);\r\n"
    "    a.x = 11; a.y = 22;\r\n"
    "    b = a;\r\n"
    "    struct Pt d = a;\r\n"
    "    print_int(b.x); putchar(' ');\r\n"
    "    print_int(b.y); putchar(' ');\r\n"
    "    print_int(d.x); putchar(' ');\r\n"
    "    print_int(d.y); putchar(10);\r\n"
    "    a.x = 33; a.y = 44;\r\n"
    "    c = b = a;\r\n"
    "    g_pt = c;\r\n"
    "    e = g_pt;\r\n"
    "    print_int(b.x); putchar(' ');\r\n"
    "    print_int(c.y); putchar(' ');\r\n"
    "    print_int(e.x); putchar(' ');\r\n"
    "    print_int(e.y); putchar(10);\r\n"
    "    b1.id = 7; b1.inner.x = 55; b1.inner.y = 66; b1.tag = 9;\r\n"
    "    b2.id = 1; b2.inner.x = 0; b2.inner.y = 0; b2.tag = 2;\r\n"
    "    b2.inner = b1.inner;\r\n"
    "    ptr = &f;\r\n"
    "    *ptr = b1.inner;\r\n"
    "    a = *ptr;\r\n"
    "    print_int(b2.id); putchar(' ');\r\n"
    "    print_int(b2.inner.x); putchar(' ');\r\n"
    "    print_int(b2.inner.y); putchar(' ');\r\n"
    "    print_int(b2.tag); putchar(' ');\r\n"
    "    print_int(a.x); putchar(' ');\r\n"
    "    print_int(a.y); putchar(10);\r\n"
    "    puts(\"P9C OK\");\r\n"
    "    return 0;\r\n"
    "}\r\n"
)

P9CW_C = (
    "void ok_void(int a) {\r\n"
    "    print_int(a);\r\n"
    "}\r\n"
    "int ok_ret(int a) {\r\n"
    "    return a + 1;\r\n"
    "}\r\n"
    "int missing_ret(int a) {\r\n"
    "    ok_void(a);\r\n"
    "}\r\n"
    "int main(void) {\r\n"
    "    ok_void(ok_ret(5));\r\n"
    "    missing_ret(2);\r\n"
    "}\r\n"
)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
    for b in data:
        drv.write(bytes([b]))
        time.sleep(delay)


def erase_stale(drv: SerialDriver, names) -> None:
    for name in names:
        drv.write(f"ERA {name}\r".encode("ascii"))
        drv.read_until(b"J>", timeout=5.0)
        drv.drain(0.1)


def main() -> int:
    t0 = time.monotonic()
    args = sys.argv[1:]
    skip_deploy = "--skip-deploy" in args
    use_z180 = "--z180" in args
    port_a = "tcp://172.19.0.1:7001"
    for i, a in enumerate(args):
        if a == "--port" and i + 1 < len(args):
            port_a = args[i + 1]

    bins = [
        os.path.join(REPO_ROOT, "SE.COM"),
        os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"),
        os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"),
        os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"),
        os.path.join(REPO_ROOT, "sezcc"),
    ]
    for p in bins:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1

    mode_lbl = "Z180 (--z180)" if use_z180 else "Z80 (default)"
    print(f"[*] Step 1: Building Phase 9A/9B binaries ({mode_lbl}) and "
          f"cold-booting {port_a}...", flush=True)

    with tempfile.TemporaryDirectory(prefix="hil_secz80_p9_") as tmp:
        hil9a_c = os.path.join(tmp, "HIL9A.C")
        hil9a_com = os.path.join(tmp, "HIL9A.COM")
        seccz_com = os.path.join(tmp, "SECCZ.COM")

        if not skip_deploy:
            with open(hil9a_c, "w", encoding="ascii") as fo:
                fo.write(HIL9A_C)
            cmd_9a = [
                os.path.join(REPO_ROOT, "sezcc"),
                "-O2",
                "-I", os.path.join(REPO_ROOT, "tools", "secz80", "include"),
                "-o", hil9a_com,
                hil9a_c,
            ]
            if use_z180:
                cmd_9a.insert(2, "-Z180")
            r9a = subprocess.run(
                cmd_9a, cwd=REPO_ROOT, capture_output=True, text=True
            )
            if r9a.returncode != 0 or not os.path.isfile(hil9a_com):
                print(f"[-] Step 1: Failed building HIL9A.COM. "
                      f"Stderr: {r9a.stderr[-300:]}", flush=True)
                return 1

            cmd_9b = [
                sys.executable,
                os.path.join(
                    REPO_ROOT, "tools", "secz80", "build_sec_secz80.py"
                ),
                "--opt-hot",
                "-o", seccz_com,
            ]
            if use_z180:
                cmd_9b.append("--z180")
            r9b = subprocess.run(
                cmd_9b, cwd=REPO_ROOT, capture_output=True, text=True
            )
            if r9b.returncode != 0 or not os.path.isfile(seccz_com):
                print(f"[-] Step 1: Failed building SECCZ.COM. "
                      f"Output: {(r9b.stdout + r9b.stderr)[-300:]}",
                      flush=True)
                return 1

        drv = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
        drv.open()
        ctrl = RC2014Controller(drv, target_drive="J:")

        try:
            if not ctrl.cold_boot(timeout=35.0):
                print("[-] Step 1: Physical target cold boot failed.",
                      flush=True)
                return 1
            print(f"[+] Step 1: Physical target booted cleanly to J: "
                  f"({mode_lbl}).", flush=True)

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

                p9b_p = os.path.join(tmp, "P9B.TXT")
                with open(p9b_p, "wb") as fo:
                    fo.write(P9B_TXT.encode("ascii"))

                p9c_p = os.path.join(tmp, "P9C.C")
                with open(p9c_p, "wb") as fo:
                    fo.write(P9C_C.encode("ascii"))

                p9cw_p = os.path.join(tmp, "P9CW.C")
                with open(p9cw_p, "wb") as fo:
                    fo.write(P9CW_C.encode("ascii"))

                deploy_list = [
                    hil9a_com,
                    seccz_com,
                    os.path.join(REPO_ROOT, "SE.COM"),
                    os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"),
                    os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"),
                    os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"),
                    cfg_p,
                    p9b_p,
                    p9c_p,
                    p9cw_p,
                ]
                print("[*] Step 2: Deploying Phase 9 binaries, plugins, and "
                      "fixtures to J: via XMODEM...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in deploy_list:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: All Phase 9 binaries and fixtures deployed "
                      "to J:.", flush=True)

            erase_stale(drv, (
                "SE.CFG", "P9BOUT.TXT", "P9C.ASM", "P9C.COM",
                "P9CW.ASM", "P9CW.COM",
            ))

            # Step 3: Phase 9A (integer multiply + SEZP1 C89 escapes)
            mul_note = (
                "Z180 MLT hardware multiply" if use_z180
                else "Z80 -O2 multiply (Z180 MLT skipped without --z180)"
            )
            print(f"[*] Step 3: Running HIL9A.COM on physical silicon "
                  f"({mul_note})...", flush=True)
            drv.drain(0.2)
            drv.write(b"HIL9A\r")
            out_9a = drv.read_until(b"J>", timeout=20.0)
            if (EXPECTED_P9A_1 not in out_9a or
                    EXPECTED_P9A_2 not in out_9a):
                print(f"[-] Step 3: HIL9A.COM output mismatch. "
                      f"Buffer: {repr(out_9a[-350:])}", flush=True)
                return 1
            print(f"[+] Step 3: HIL9A.COM verified on silicon ({mul_note}).",
                  flush=True)

            # Step 4: Phase 9B (SECCZ.COM interactive screens + edit/save)
            print("[*] Step 4: Running SECCZ.COM (--opt-hot) interactive "
                  "screens and edit/save on physical silicon...", flush=True)
            t_9b0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SECCZ\r")
            out_sp = drv.read_until(b"Max Lines", timeout=25.0)
            if b"Max Lines" not in out_sp:
                print(f"[-] Step 4: SECCZ splash screen missing. "
                      f"Buffer: {repr(out_sp[-300:])}", flush=True)
                return 1
            drv.drain(0.3)

            drv.write(b"a")
            out_ab = drv.read_until(b"Press any key to continue", timeout=15.0)
            if b"Press any key to continue" not in out_ab:
                print(f"[-] Step 4: SECCZ About screen missing. "
                      f"Buffer: {repr(out_ab[-300:])}", flush=True)
                return 1
            drv.drain(0.5)
            drv.write(b" ")
            out_r1 = drv.read_until(b"Max Lines", timeout=15.0)
            if b"Max Lines" not in out_r1:
                print(f"[-] Step 4: SECCZ Splash return after About missing. "
                      f"Buffer: {repr(out_r1[-300:])}", flush=True)
                return 1
            drv.drain(0.5)

            drv.write(b"m")
            out_mm = drv.read_until(b"Press any key to continue", timeout=15.0)
            if b"Press any key to continue" not in out_mm:
                print(f"[-] Step 4: SECCZ Memory Info screen missing. "
                      f"Buffer: {repr(out_mm[-300:])}", flush=True)
                return 1
            drv.drain(0.5)
            drv.write(b" ")
            out_r2 = drv.read_until(b"Max Lines", timeout=15.0)
            if b"Max Lines" not in out_r2:
                print(f"[-] Step 4: SECCZ Splash return after MemInfo missing. "
                      f"Buffer: {repr(out_r2[-300:])}", flush=True)
                return 1
            drv.drain(0.5)

            drv.write(b"c")
            out_cf = drv.read_until(b"[1-5]=Toggle Option", timeout=15.0)
            if b"[1-5]=Toggle Option" not in out_cf:
                print(f"[-] Step 4: SECCZ Config screen missing. "
                      f"Buffer: {repr(out_cf[-300:])}", flush=True)
                return 1
            drv.drain(0.5)
            drv.write(b"\x1b")
            out_r3 = drv.read_until(b"Max Lines", timeout=15.0)
            if b"Max Lines" not in out_r3:
                print(f"[-] Step 4: SECCZ Splash return after Config missing. "
                      f"Buffer: {repr(out_r3[-300:])}", flush=True)
                return 1
            drv.drain(0.5)

            drv.write(b"o")
            out_br = drv.read_until(b"[TAB]=Select File", timeout=15.0)
            if b"[TAB]=Select File" not in out_br:
                print(f"[-] Step 4: SECCZ File Browser missing. "
                      f"Buffer: {repr(out_br[-300:])}", flush=True)
                return 1
            drv.drain(0.2)
            send_slow(drv, b"P9B.TXT\r")
            out_ed = drv.read_until(b"1/3", timeout=25.0)
            if b"1/3" not in out_ed or b"Line 1 of P9B" not in out_ed:
                print(f"[-] Step 4: SECCZ failed opening P9B.TXT. "
                      f"Buffer: {repr(out_ed[-300:])}", flush=True)
                return 1
            drv.drain(0.4)

            send_slow(drv, b"HIL9B_")
            drv.drain(0.3)
            drv.write(b"\x13")
            out_sv = drv.read_until(b"Enter filename to save:", timeout=15.0)
            if b"Enter filename to save:" not in out_sv:
                print(f"[-] Step 4: SECCZ Ctrl+S save prompt missing. "
                      f"Buffer: {repr(out_sv[-300:])}", flush=True)
                return 1
            drv.drain(0.2)
            send_slow(drv, (b"\x08" * 16) + b"P9BOUT.TXT\r", delay=0.02)
            out_sd = drv.read_until(b"P9BOUT.TXT", timeout=25.0)
            if b"P9BOUT.TXT" not in out_sd:
                print(f"[-] Step 4: SECCZ save to P9BOUT.TXT failed. "
                      f"Buffer: {repr(out_sd[-300:])}", flush=True)
                return 1
            drv.drain(0.4)

            drv.write(b"\x11")
            out_q = drv.read_until(b"J>", timeout=15.0)
            if b"J>" not in out_q:
                print(f"[-] Step 4: SECCZ Ctrl+Q exit failed. "
                      f"Buffer: {repr(out_q[-250:])}", flush=True)
                return 1
            drv.drain(0.2)
            drv.write(b"TYPE P9BOUT.TXT\r")
            out_ty = drv.read_until(b"J>", timeout=15.0)
            t_9b = time.monotonic() - t_9b0
            if (b"HIL9B_Line 1 of P9B" not in out_ty or
                    b"Line 3 of P9B" not in out_ty):
                print(f"[-] Step 4: P9BOUT.TXT disk content mismatch. "
                      f"Buffer: {repr(out_ty[-350:])}", flush=True)
                return 1
            print(f"[+] Step 4: SECCZ.COM interactive UI & save verified on "
                  f"silicon in {t_9b:.2f}s.", flush=True)

            # Step 5: Phase 9C Part 1 (SECZ80.PRL escapes/anon/LDIR -> P9C.COM)
            print("[*] Step 5: Compiling P9C.C via SECZ80.PRL, assembling via "
                  "Z80ASM.PRL, and executing P9C.COM on silicon...",
                  flush=True)
            t_9c0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SE P9C.C\r")
            out_se = drv.read_until(b"1/86", timeout=35.0)
            if b"1/86" not in out_se:
                print(f"[-] Step 5: SE.COM failed opening P9C.C. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return 1
            drv.drain(0.6)

            drv.write(b"\x10")
            out_pm = drv.read_until(b"SECZ80", timeout=15.0)
            if b"SECZ80" not in out_pm:
                print(f"[-] Step 5: SECZ80 missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return 1
            drv.drain(0.4)
            drv.write(b"\r")
            out_rep = drv.read_until(b"Errors : 0", timeout=60.0)
            out_rep += drv.drain(0.5)
            if (b"SECZ80 C COMPILER REPORT" not in out_rep or
                    b"P9C.ASM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 5: SECZ80.PRL report mismatch on P9C.C. "
                      f"Buffer: {repr(out_rep[-350:])}", flush=True)
                return 1

            drv.write(b"o")
            out_op = drv.read_until(b"^K: Editor keys", timeout=60.0)
            out_op += drv.drain(0.8)
            if b"P9C.ASM" not in out_op:
                print(f"[-] Step 5: [O] failed opening P9C.ASM. "
                      f"Buffer: {repr(out_op[-350:])}", flush=True)
                return 1

            drv.write(b"\x10")
            out_pm2 = drv.read_until(b"Z80ASM", timeout=15.0)
            if b"Z80ASM" not in out_pm2:
                print(f"[-] Step 5: Z80ASM missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm2[-300:])}", flush=True)
                return 1
            drv.drain(0.3)
            drv.write(b"\x1b[B")
            drv.drain(0.3)
            drv.write(b"\r")
            out_z = drv.read_until(b"Errors : 0", timeout=90.0)
            out_z += drv.drain(0.5)
            if (b"Z80 ASSEMBLER REPORT" not in out_z or
                    b"P9C.COM (OK)" not in out_z or
                    b"Errors : 0" not in out_z):
                print(f"[-] Step 5: Z80ASM.PRL failed on P9C.ASM. "
                      f"Buffer: {repr(out_z[-350:])}", flush=True)
                return 1
            drv.write(b"\r")
            drv.drain(0.5)
            drv.write(b"\x11")
            out_ex = drv.read_until(b"J>", timeout=15.0)
            if b"J>" not in out_ex:
                print(f"[-] Step 5: Failed exiting SE.COM to J>. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return 1

            drv.drain(0.2)
            drv.write(b"P9C\r")
            out_run = drv.read_until(b"J>", timeout=20.0)
            t_9c = time.monotonic() - t_9c0
            expected_p9c = [
                b"27 91 0 49 65 66 15 255 27 27 7 8 12 11",
                b"10 1 2 3 4 5",
                b"11 22 11 22",
                b"33 44 33 44",
                b"1 55 66 2 55 66",
                b"P9C OK",
            ]
            for exp in expected_p9c:
                if exp not in out_run:
                    print(f"[-] Step 5: P9C.COM missing expected line {exp!r}. "
                          f"Buffer: {repr(out_run[-400:])}", flush=True)
                    return 1
            print(f"[+] Step 5: P9C.C -> P9C.COM built & verified on silicon "
                  f"in {t_9c:.2f}s.", flush=True)

            # Step 6: Phase 9C Part 2 (-Wall missing-return warning in PRL)
            print("[*] Step 6: Enabling SECZ80.PRL -Wall ([5] Warnings) and "
                  "verifying missing-return warning on P9CW.C...", flush=True)
            drv.drain(0.2)
            drv.write(b"SE\r")
            out_s2 = drv.read_until(b"Plugin System", timeout=25.0)
            if b"Plugin System" not in out_s2:
                print(f"[-] Step 6: SE.COM splash screen missing. "
                      f"Buffer: {repr(out_s2[-300:])}", flush=True)
                return 1
            drv.drain(0.5)

            drv.write(b"p")
            out_pm3 = drv.read_until(b"SECZ80", timeout=15.0)
            if b"SECZ80" not in out_pm3:
                print(f"[-] Step 6: Plugin Manager missing SECZ80. "
                      f"Buffer: {repr(out_pm3[-300:])}", flush=True)
                return 1
            drv.drain(0.3)
            drv.write(b"m")
            out_ld = drv.read_until(b"FAR (32KB)", timeout=25.0)
            if b"FAR (32KB)" not in out_ld:
                print(f"[-] Step 6: Failed toggling SECZ80 resident. "
                      f"Buffer: {repr(out_ld[-300:])}", flush=True)
                return 1
            drv.drain(0.3)

            drv.write(b"c")
            out_c = drv.read_until(
                b"SECZ80 COMPILER CONFIGURATION", timeout=15.0
            )
            if b"SECZ80 COMPILER CONFIGURATION" not in out_c:
                print(f"[-] Step 6: Config modal missing. "
                      f"Buffer: {repr(out_c[-300:])}", flush=True)
                return 1
            drv.drain(0.2)
            drv.write(b"5")
            out_c5 = drv.read_until(b"ON (-Wall)", timeout=10.0)
            if b"ON (-Wall)" not in out_c5:
                print(f"[-] Step 6: [5] Warnings toggle failed. "
                      f"Buffer: {repr(out_c5[-300:])}", flush=True)
                return 1
            drv.write(b"\r")
            drv.drain(0.4)
            drv.write(b"q")
            drv.read_until(b"Plugin System", timeout=15.0)
            drv.drain(0.4)

            drv.write(b"o")
            out_bo = drv.read_until(b"Enter filename to open:", timeout=15.0)
            if b"Enter filename to open:" not in out_bo:
                print(f"[-] Step 6: Open File browser prompt missing. "
                      f"Buffer: {repr(out_bo[-300:])}", flush=True)
                return 1
            drv.drain(0.2)
            send_slow(drv, b"P9CW.C\r")
            out_w = drv.read_until(b"1/13", timeout=25.0)
            if b"1/13" not in out_w:
                print(f"[-] Step 6: Opening P9CW.C failed. "
                      f"Buffer: {repr(out_w[-300:])}", flush=True)
                return 1
            drv.drain(0.5)

            drv.write(b"\x10")
            drv.read_until(b"SECZ80", timeout=15.0)
            drv.drain(0.3)
            drv.write(b"\r")
            out_wr = drv.read_until(b"Err : 0", timeout=35.0)
            out_wr += drv.drain(0.5)
            if (b"P9CW.ASM (OK)" not in out_wr or
                    b"Warn : 1" not in out_wr or
                    b"Err : 0" not in out_wr):
                print(f"[-] Step 6: Missing-return warning mismatch. "
                      f"Buffer: {repr(out_wr[-350:])}", flush=True)
                return 1
            drv.write(b"\r")
            drv.drain(0.4)
            drv.write(b"\x11")
            drv.read_until(b"J>", timeout=15.0)
            print("[+] Step 6: SECZ80.PRL -Wall missing-return warning "
                  "verified on silicon (Warn : 1, Err : 0).", flush=True)

            elapsed = time.monotonic() - t0
            print(f"[+] All SECZ80 Phase 9 RC2014 HIL tests ({mode_lbl}) "
                  f"PASSED in {elapsed:.2f}s!", flush=True)
            return 0
        finally:
            drv.close()


if __name__ == "__main__":
    sys.exit(main())
