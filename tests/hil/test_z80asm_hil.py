#!/usr/bin/env python3
"""
tests/hil/test_z80asm_hil.py - Live Physical RC2014 HIL Test for Z80ASM.PRL

Validates Z80ASM.PRL (32K Far RAM, DYNAMIC) on real RC2014 hardware
(Drive J:, Port A tcp://172.19.0.1:7001):
1. Cold-boot RC2014 via PDU to Drive J:.
2. Deploy SE.COM, PLUGIN.PRL, Z80ASM.PRL, DYNAMIC PLUGIN.CFG, DEFS.INC,
   HILASM.ASM (INCLUDE + IF/IFDEF/IFNDEF/ELSE/ENDIF), and HILBAD.ASM.
3. Open HILASM.ASM in SE.COM, run DYNAMIC Z80ASM.PRL via Ctrl+P, verify
   Build Report modal, press [S] to export HILASM.SYM, exit to J>.
4. Execute freshly assembled HILASM.COM directly on physical Z80/Z180 silicon
   and verify console output "HELLO FROM RC2014 Z80ASM!".
5. Verify HILASM.SYM contents via CP/M TYPE command.
6. Open HILBAD.ASM, verify Error Modal (Undefined symbol + JR out of range)
   and Down-arrow + Enter jump-to-line-3 cursor placement.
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


DEFS_INC = (
    "BDOS    EQU     0005H\r\n"
    "PRNSTR  EQU     9\r\n"
    "USE_OK  EQU     1\r\n"
)

HILASM_ASM = (
    "        ORG     0100H\r\n"
    "        INCLUDE \"DEFS.INC\"\r\n"
    "START:\r\n"
    "        LD      B, 3\r\n"
    "LOOP1:\r\n"
    "        NOP\r\n"
    "        DJNZ    LOOP1\r\n"
    "        LD      HL, MSG\r\n"
    "        PUSH    HL\r\n"
    "        POP     DE\r\n"
    "        IF      USE_OK\r\n"
    "        LD      A, 1\r\n"
    "        ELSE\r\n"
    "        LD      A, 0\r\n"
    "        ENDIF\r\n"
    "        IFDEF   PRNSTR\r\n"
    "        SET     2, A\r\n"
    "        ENDIF\r\n"
    "        IFNDEF  UNDEF_SYM\r\n"
    "        BIT     2, A\r\n"
    "        ENDIF\r\n"
    "        JR      Z, DONE\r\n"
    "        LD      C, PRNSTR\r\n"
    "        CALL    BDOS\r\n"
    "DONE:\r\n"
    "        RET\r\n"
    "MSG:\r\n"
    "        DB      \"HELLO FROM RC2014 Z80ASM!\", 0DH, 0AH, \"$\"\r\n"
    "TABLE:\r\n"
    "        DW      START, MSG\r\n"
    "        DS      4, 55H\r\n"
)

HILBAD_ASM = (
    "        ORG     0100H\r\n"
    "        LD      HL, NO_SUCH_SYM\r\n"
    "        JR      FAR_LBL\r\n"
    "        DS      140, 0\r\n"
    "FAR_LBL:\r\n"
    "        RET\r\n"
)


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plugin_prl = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    z80asm_prl = os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL")

    for p in (se_bin, plugin_prl, z80asm_prl):
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing binary: {p}", flush=True)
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

        with tempfile.TemporaryDirectory(prefix="hil_z80asm_") as tmp:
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

                defs_path = os.path.join(tmp, "DEFS.INC")
                with open(defs_path, "wb") as fp:
                    fp.write(DEFS_INC.encode("ascii"))

                asm_path = os.path.join(tmp, "HILASM.ASM")
                with open(asm_path, "wb") as fp:
                    fp.write(HILASM_ASM.encode("ascii"))

                bad_path = os.path.join(tmp, "HILBAD.ASM")
                with open(bad_path, "wb") as fp:
                    fp.write(HILBAD_ASM.encode("ascii"))

                print("[*] Step 2: Deploying SE.COM, PLUGIN.PRL, Z80ASM.PRL, "
                      "and ASM fixtures to J:...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in (se_bin, plugin_prl, z80asm_prl, cfg_path,
                              defs_path, asm_path, bad_path):
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: All binaries and test fixtures deployed "
                      "to J:.", flush=True)

            for stale in ("HILASM.COM", "HILASM.SYM", "HILBAD.COM"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            print("[*] Step 3: Opening HILASM.ASM in SE.COM and running "
                  "DYNAMIC Z80ASM.PRL...", flush=True)
            drv.reset_buffers()
            drv.write(b"SE HILASM.ASM\r")
            out_se = drv.read_until(b"^K: Editor keys", timeout=25.0)
            if b"^K: Editor keys" not in out_se:
                print(f"[-] Step 3: SE.COM failed opening HILASM.ASM. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return 1
            drv.drain(0.3)

            drv.write(b"\x10")
            out_pm = drv.read_until(b"Z80ASM", timeout=15.0)
            if b"Z80ASM" not in out_pm:
                print(f"[-] Step 3: Z80ASM missing in Ctrl+P menu. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return 1
            drv.drain(0.2)

            t_asm0 = time.monotonic()
            drv.write(b"\r")
            out_rep = drv.read_until(b"Z80 ASSEMBLER REPORT", timeout=25.0)
            out_rep += drv.drain(0.6)
            t_asm = time.monotonic() - t_asm0
            if (b"Z80 ASSEMBLER REPORT" not in out_rep or
                    b"HILASM.COM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 3: Build Report modal mismatch. "
                      f"Buffer: {repr(out_rep[-350:])}", flush=True)
                return 1

            drv.write(b"s")
            out_sym = drv.read_until(b"Wrote .SYM file", timeout=10.0)
            if b"Wrote .SYM file" not in out_sym:
                print(f"[-] Step 3: .SYM export failed. "
                      f"Buffer: {repr(out_sym[-250:])}", flush=True)
                return 1
            drv.drain(0.3)

            drv.write(b"\r")
            drv.read_until(b"J:HILASM.ASM", timeout=15.0)
            drv.drain(0.5)
            drv.write(b"\x11")
            out_ex = drv.read_until(b"J>", timeout=12.0)
            if b"J>" not in out_ex:
                print(f"[-] Step 3: Failed exiting SE.COM to J>. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return 1
            print(f"[+] Step 3: Z80ASM.PRL built HILASM.COM + HILASM.SYM "
                  f"on RC2014 in {t_asm:.2f}s.", flush=True)

            print("[*] Step 4: Executing HILASM.COM directly on physical "
                  "RC2014 silicon...", flush=True)
            drv.drain(0.2)
            drv.write(b"HILASM\r")
            out_run = drv.read_until(b"J>", timeout=10.0)
            if b"HELLO FROM RC2014 Z80ASM!" not in out_run:
                print(f"[-] Step 4: HILASM.COM output mismatch. "
                      f"Buffer: {repr(out_run[-300:])}", flush=True)
                return 1
            print("[+] Step 4: HILASM.COM executed on RC2014 and printed "
                  "'HELLO FROM RC2014 Z80ASM!'.", flush=True)

            print("[*] Step 5: Verifying HILASM.SYM via CP/M TYPE...",
                  flush=True)
            drv.drain(0.2)
            drv.write(b"TYPE HILASM.SYM\r")
            out_typ = drv.read_until(b"J>", timeout=10.0)
            if (b"BDOS" not in out_typ or b"0005H" not in out_typ or
                    b"START" not in out_typ or b"0100H" not in out_typ):
                print(f"[-] Step 5: HILASM.SYM missing expected symbols. "
                      f"Buffer: {repr(out_typ[-350:])}", flush=True)
                return 1
            print("[+] Step 5: HILASM.SYM verified on Drive J:.", flush=True)

            print("[*] Step 6: Testing Error Modal and jump-to-line-3 on "
                  "RC2014 with HILBAD.ASM...", flush=True)
            drv.drain(0.2)
            drv.write(b"SE HILBAD.ASM\r")
            out_b = drv.read_until(b"^K: Editor keys", timeout=25.0)
            if b"^K: Editor keys" not in out_b:
                print(f"[-] Step 6: SE.COM failed opening HILBAD.ASM. "
                      f"Buffer: {repr(out_b[-300:])}", flush=True)
                return 1
            drv.drain(0.3)

            drv.write(b"\x10")
            drv.read_until(b"Z80ASM", timeout=15.0)
            drv.drain(0.2)
            drv.write(b"\r")
            out_er = drv.read_until(b"2 ERROR(S)", timeout=20.0)
            out_er += drv.drain(0.6)
            if (b"Undefined symbol" not in out_er or
                    b"Relative jump out of range" not in out_er):
                print(f"[-] Step 6: Expected error messages missing. "
                      f"Buffer: {repr(out_er[-350:])}", flush=True)
                return 1

            drv.write(b"\x1b[B")
            drv.drain(0.4)
            drv.write(b"\r")
            out_jp = drv.read_until(b"3/6", timeout=15.0)
            if b"3/6" not in out_jp:
                print(f"[-] Step 6: Cursor did not jump to line 3. "
                      f"Buffer: {repr(out_jp[-300:])}", flush=True)
                return 1
            drv.drain(0.4)
            drv.write(b"\x11")
            drv.read_until(b"J>", timeout=12.0)
            print("[+] Step 6: Error Modal and jump-to-line-3 verified on "
                  "physical RC2014.", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All RC2014 Physical HIL Z80ASM.PRL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
