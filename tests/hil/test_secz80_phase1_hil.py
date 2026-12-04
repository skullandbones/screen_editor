#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase1_hil.py - Live Physical RC2014 HIL Test for SEZCC1

End-to-end 100% native compilation on physical RC2014 hardware (Drive J:):
1. Cold-boot RC2014 via PDU to Drive J:.
2. Deploy SEZCC1.COM, STDIO.H, CPM.H, HILC.C, SE.COM, PLUGIN.PRL, Z80ASM.PRL,
   and DYNAMIC PLUGIN.CFG.
3. Run native SEZCC1.COM on physical RC2014 silicon: SEZCC1 HILC.C HILC.ASM.
4. Open HILC.ASM in SE.COM and assemble to HILC.COM via Z80ASM.PRL (Ctrl+P).
5. Execute HILC.COM directly on physical RC2014 silicon and verify output
   matches expected math/sort/CP/M results.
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
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    sezcc1_bin = os.path.join(REPO_ROOT, "SEZCC1.COM")
    plugin_prl = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    z80asm_prl = os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL")
    stdio_h = os.path.join(REPO_ROOT, "tools", "secz80", "include", "stdio.h")
    cpm_h = os.path.join(REPO_ROOT, "tools", "secz80", "include", "cpm.h")

    for p in (se_bin, sezcc1_bin, plugin_prl, z80asm_prl, stdio_h, cpm_h):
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
                cfg_path = os.path.join(tmp, "PLUGIN.CFG")
                cfg_data = (
                    b"SLOT0=Z80ASM.PRL,DYNAMIC\r\n"
                    b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                    b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
                )
                cfg_data += b"\x1a" * (256 - len(cfg_data))
                with open(cfg_path, "wb") as fp:
                    fp.write(cfg_data)

                hilc_path = os.path.join(tmp, "HILC.C")
                with open(hilc_path, "wb") as fp:
                    fp.write(HILC_C.encode("ascii"))

                stdio_cpm = os.path.join(tmp, "STDIO.H")
                with open(stdio_h, "r") as fi, open(stdio_cpm, "wb") as fo:
                    fo.write(fi.read().replace("\n", "\r\n").encode("ascii"))

                cpm_cpm = os.path.join(tmp, "CPM.H")
                with open(cpm_h, "r") as fi, open(cpm_cpm, "wb") as fo:
                    fo.write(fi.read().replace("\n", "\r\n").encode("ascii"))

                print("[*] Step 2: Deploying SEZCC1.COM, headers, HILC.C, "
                      "SE.COM, PLUGIN.PRL, and Z80ASM.PRL to J:...",
                      flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in (sezcc1_bin, se_bin, plugin_prl, z80asm_prl,
                              cfg_path, stdio_cpm, cpm_cpm, hilc_path):
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: All binaries and C sources deployed to J:.",
                      flush=True)

            for stale in ("HILC.ASM", "HILC.COM"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Running native SEZCC1.COM on physical RC2014 "
                  "(HILC.C -> HILC.ASM)...", flush=True)
            t_cc0 = time.monotonic()
            drv.reset_buffers()
            drv.write(b"SEZCC1 HILC.C HILC.ASM\r")
            out_cc = drv.read_until(b"J>", timeout=30.0)
            t_cc = time.monotonic() - t_cc0
            if b"SEZCC1: OK" not in out_cc:
                print(f"[-] Step 3: Native SEZCC1.COM failed on RC2014. "
                      f"Buffer: {repr(out_cc[-300:])}", flush=True)
                return 1
            print(f"[+] Step 3: Native SEZCC1.COM compiled HILC.C -> HILC.ASM "
                  f"on physical RC2014 in {t_cc:.2f}s.", flush=True)

            print("[*] Step 4: Assembling HILC.ASM -> HILC.COM on RC2014 "
                  "via SE.COM + Z80ASM.PRL...", flush=True)
            drv.drain(0.2)
            drv.write(b"SE HILC.ASM\r")
            out_se = drv.read_until(b"Line    1/", timeout=30.0)
            if b"Line    1/" not in out_se:
                print(f"[-] Step 4: SE.COM failed opening HILC.ASM. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return 1
            drv.drain(0.6)

            drv.write(b"\x10")
            out_pm = drv.read_until(b"Z80ASM", timeout=15.0)
            if b"Z80ASM" not in out_pm:
                print(f"[-] Step 4: Z80ASM missing in Ctrl+P menu. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return 1
            drv.drain(0.2)

            t_asm0 = time.monotonic()
            drv.write(b"\r")
            out_rep = drv.read_until(b"Z80 ASSEMBLER REPORT", timeout=15.0)
            out_rep += drv.drain(0.6)
            t_asm = time.monotonic() - t_asm0
            if (b"Z80 ASSEMBLER REPORT" not in out_rep or
                    b"HILC.COM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 4: Z80ASM.PRL failed assembling HILC.ASM. "
                      f"Buffer: {repr(out_rep[:1200])}", flush=True)
                return 1

            drv.write(b"\r")
            drv.read_until(b"J:HILC.ASM", timeout=15.0)
            drv.drain(0.4)
            drv.write(b"\x11")
            out_ex = drv.read_until(b"J>", timeout=12.0)
            if b"J>" not in out_ex:
                print(f"[-] Step 4: Failed exiting SE.COM to J>. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return 1
            print(f"[+] Step 4: Z80ASM.PRL assembled HILC.ASM -> HILC.COM "
                  f"on RC2014 in {t_asm:.2f}s (0 errors).", flush=True)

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
                  "'HELLO FROM RC2014 SECZ80!' and '21 5040 0022'!", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 Phase 1 RC2014 HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
