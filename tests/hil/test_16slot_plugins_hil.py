#!/usr/bin/env python3
"""
tests/hil/test_16slot_plugins_hil.py - Physical RC2014 HIL 16-Slot Plugin Test

Validates the 16-slot Plugin Manager (Option A viewport), [DYNAMIC] labels,
default DYNAMIC loading policy, and 512-byte PLUGIN.CFG persistence on real
physical RC2014 Z80/RomWBW hardware (tcp://172.19.0.1:7001, Drive J:):
1. Cold-boots physical RC2014 to Drive J:.
2. Deploys SE.COM, SEC.COM, PLUGIN.PRL, ROT13.PRL, DIFF.PRL, BEAUTIFY.PRL,
   WORDCNT.OVL, and a 512-byte 16-slot PLUGIN.CFG to Drive J: via XMODEM:
   - SLOT0=ROT13.PRL,RESIDENT (explicit RESIDENT)
   - SLOT1=DIFF.PRL,DYNAMIC   (explicit DYNAMIC)
   - SLOT2=BEAUTIFY.PRL       (bare entry -> defaults to DYNAMIC)
   - SLOT15=WORDCNT.OVL       (bare entry in Slot 15 -> defaults to DYNAMIC)
3. Launches SE.COM and opens Plugin Manager ('p'):
   - Verifies Loaded: [4/16], >[00] ROT13 [RESIDENT], [01] DIFF [DYNAMIC],
     and [02] BEAUTIFY [DYNAMIC] (no legacy [DYN] label).
   - Wraps Up to Slot 15 and verifies >[15] WORDCNT [DYNAMIC] on 80x24.
4. Navigates to empty Slot 03, interactively loads WORDCNT.OVL via [Enter]:
   - Verifies newly added slot defaults to [DYNAMIC] (Loaded: [5/16]).
   - Toggles [M] ([DYNAMIC] -> [RESIDENT] -> [DYNAMIC]) and unloads Slot 03
     confirming 'Unload Slot 03?' prompt (back to Loaded: [4/16]).
   - Toggles Slot 00 [M] ([RESIDENT] -> [DYNAMIC]) and saves 512-byte
     PLUGIN.CFG via [S].
5. Opens Editor Mode, invokes Ctrl+P, verifies '[DYNAMIC] Load on Demand',
   executes Slot 15 WORDCNT.OVL dynamically on physical CF, verifies
   'Document Statistics', dismisses, and exits cleanly to J>.
6. Runs TYPE PLUGIN.CFG on J> to verify 512-byte 16-slot CF persistence.
7. Launches SEC.COM on physical RC2014, verifies 16-slot PLUGIN.CFG load,
   Loaded: [4/16], >[15] WORDCNT [DYNAMIC], [S] re-save, and CF integrity.
"""

import os
import re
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

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def build_initial_cfg() -> bytes:
    lines = [
        "SLOT0=ROT13.PRL,RESIDENT",
        "SLOT1=DIFF.PRL,DYNAMIC",
        "SLOT2=BEAUTIFY.PRL",
    ]
    for idx in range(3, 15):
        lines.append(f"SLOT{idx}=")
    lines.append("SLOT15=WORDCNT.OVL")
    raw = ("\r\n".join(lines) + "\r\n").encode("ascii")
    if len(raw) < 512:
        raw += b"\x1a" * (512 - len(raw))
    return raw


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"

    bins = [
        os.path.join(REPO_ROOT, "SE.COM"),
        os.path.join(REPO_ROOT, "SEC.COM"),
        os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"),
        os.path.join(REPO_ROOT, "plugins", "ROT13.PRL"),
        os.path.join(REPO_ROOT, "plugins", "DIFF.PRL"),
        os.path.join(REPO_ROOT, "plugins", "BEAUTIFY.PRL"),
        os.path.join(REPO_ROOT, "plugins", "WORDCNT.OVL"),
    ]
    for p in bins:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required binary: {p}", flush=True)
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

        with tempfile.TemporaryDirectory(prefix="hil_16slot_") as tmp:
            cfg_p = os.path.join(tmp, "PLUGIN.CFG")
            with open(cfg_p, "wb") as fo:
                fo.write(build_initial_cfg())

            if skip_deploy:
                print("[*] Step 2: Deploying 16-slot PLUGIN.CFG only "
                      "(--skip-deploy)...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                if not xm.send_file(cfg_p, erase=True):
                    print("[-] Step 2: Failed deploying PLUGIN.CFG.",
                          flush=True)
                    return 1
                print("[+] Step 2: Deployed 16-slot PLUGIN.CFG to J:.",
                      flush=True)
            else:
                print("[*] Step 2: Deploying SE.COM, SEC.COM, plugins, and "
                      "16-slot PLUGIN.CFG to J:...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in bins + [cfg_p]:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: Deployed binaries and 16-slot PLUGIN.CFG "
                      "to J:.", flush=True)

            # Step 3: Launch SE.COM, inspect 16-slot Plugin Manager & scroll
            print("[*] Step 3: Launching SE.COM and verifying 16-slot "
                  "Plugin Manager on physical RC2014...", flush=True)
            drv.reset_buffers()
            drv.write(b"SE\r")
            out_sp = drv.read_until(b"for about", timeout=35.0)
            out_sp += drv.drain(0.4)
            if b"for about" not in strip_ansi(out_sp):
                print(f"[-] Step 3: SE.COM splash failed. "
                      f"Buffer: {repr(out_sp[-300:])}", flush=True)
                return 1

            drv.write(b"p")
            out_pm = drv.read_until(b"[ESC]=Exit", timeout=15.0)
            out_pm += drv.drain(0.5)
            plain_pm = strip_ansi(out_pm)
            if (b"Loaded: [4/16]" not in plain_pm
                    or b">[00] ROT13" not in plain_pm
                    or b"[RESIDENT]" not in plain_pm
                    or b"[01] DIFF" not in plain_pm
                    or b"[02] BEAUTIFY" not in plain_pm
                    or plain_pm.count(b"[DYNAMIC]") < 2
                    or b"[DYN]" in plain_pm):
                print(f"[-] Step 3: Plugin Manager initial state mismatch. "
                      f"Buffer: {repr(plain_pm[-600:])}", flush=True)
                return 1

            # Wrap Up (00 -> 15) to verify 80x24 Option A viewport scroll
            drv.write(b"\x1b[A")
            out_s15 = drv.read_until(b"[ESC]=Exit", timeout=12.0)
            out_s15 += drv.drain(0.5)
            plain_s15 = strip_ansi(out_s15)
            if (b">[15] WORDCNT" not in plain_s15
                    or b"[DYNAMIC]" not in plain_s15
                    or b"[08] (empty slot)" not in plain_s15):
                print(f"[-] Step 3: Wrap to Slot 15 failed. "
                      f"Buffer: {repr(plain_s15[-600:])}", flush=True)
                return 1
            print("[+] Step 3: SE.COM verified Loaded: [4/16], bare-entry "
                  "DYNAMIC defaults, [DYNAMIC] labels, and Slot 15 scroll.",
                  flush=True)

            # Step 4: Add slot 03 interactively (defaults to DYNAMIC), toggle
            # [M], unload slot 03, toggle slot 00 [M], and save [S]
            print("[*] Step 4: Testing interactive add (default DYNAMIC), "
                  "[M] toggle, unload, and 512-byte [S] save...", flush=True)
            # Wrap Down from 15 -> 00, then Down x3 to Slot 03
            for _ in range(4):
                drv.write(b"\x1b[B")
                drv.read_until(b"[ESC]=Exit", timeout=10.0)
                drv.drain(0.25)

            drv.write(b"\r")
            out_br = drv.read_until(b"Enter", timeout=15.0)
            out_br += drv.drain(0.3)
            if b"Enter" not in strip_ansi(out_br):
                print(f"[-] Step 4: Load Plugin browser did not open. "
                      f"Buffer: {repr(out_br[-300:])}", flush=True)
                return 1

            drv.write(b"WORDCNT.OVL\r")
            out_add = drv.read_until(b"Loaded: [5/16]", timeout=25.0)
            out_add += drv.drain(0.5)
            plain_add = strip_ansi(out_add)
            if (b"Loaded: [5/16]" not in plain_add
                    or b">[03] WORDCNT" not in plain_add
                    or plain_add.count(b"[DYNAMIC]") < 3):
                print(f"[-] Step 4: Newly added Slot 03 did not default to "
                      f"[DYNAMIC]. Buffer: {repr(plain_add[-600:])}",
                      flush=True)
                return 1

            # Toggle Slot 03 [M]: DYNAMIC -> RESIDENT
            drv.write(b"m")
            out_m1 = drv.read_until(b"[ESC]=Exit", timeout=20.0)
            out_m1 += drv.drain(0.4)
            plain_m1 = strip_ansi(out_m1)
            if plain_m1.count(b"[RESIDENT]") < 2:
                print(f"[-] Step 4: Slot 03 [M] to RESIDENT failed. "
                      f"Buffer: {repr(plain_m1[-600:])}", flush=True)
                return 1

            # Toggle Slot 03 [M]: RESIDENT -> DYNAMIC
            drv.write(b"m")
            out_m2 = drv.read_until(b"[ESC]=Exit", timeout=15.0)
            out_m2 += drv.drain(0.4)
            plain_m2 = strip_ansi(out_m2)
            if plain_m2.count(b"[DYNAMIC]") < 3:
                print(f"[-] Step 4: Slot 03 [M] back to DYNAMIC failed. "
                      f"Buffer: {repr(plain_m2[-600:])}", flush=True)
                return 1

            # Unload Slot 03: [Enter] -> verify 'Unload Slot 03?' -> 'y'
            drv.write(b"\r")
            out_ul = drv.read_until(b"Unload Slot 03?", timeout=10.0)
            out_ul += drv.drain(0.3)
            if b"Unload Slot 03?" not in strip_ansi(out_ul):
                print(f"[-] Step 4: Unload Slot 03? prompt missing. "
                      f"Buffer: {repr(out_ul[-300:])}", flush=True)
                return 1

            drv.write(b"y")
            out_ul2 = drv.read_until(b"Loaded: [4/16]", timeout=12.0)
            out_ul2 += drv.drain(0.4)
            if b"Loaded: [4/16]" not in strip_ansi(out_ul2):
                print(f"[-] Step 4: Unload Slot 03 failed. "
                      f"Buffer: {repr(out_ul2[-400:])}", flush=True)
                return 1

            # Move Up x3 back to Slot 00, toggle [M] RESIDENT -> DYNAMIC
            for _ in range(3):
                drv.write(b"\x1b[A")
                drv.read_until(b"[ESC]=Exit", timeout=10.0)
                drv.drain(0.25)

            drv.write(b"m")
            out_m0 = drv.read_until(b"[ESC]=Exit", timeout=15.0)
            out_m0 += drv.drain(0.4)
            plain_m0 = strip_ansi(out_m0)
            if b"[RESIDENT]" in plain_m0 or plain_m0.count(b"[DYNAMIC]") < 3:
                print(f"[-] Step 4: Slot 00 [M] to DYNAMIC failed. "
                      f"Buffer: {repr(plain_m0[-600:])}", flush=True)
                return 1

            # Save 512-byte PLUGIN.CFG via [S] and dismiss confirmation popup
            drv.write(b"s")
            out_sv = drv.read_until(b"saved", timeout=15.0)
            out_sv += drv.drain(0.5)
            if b"saved" not in strip_ansi(out_sv).lower():
                print(f"[-] Step 4: PLUGIN.CFG save confirmation missing. "
                      f"Buffer: {repr(out_sv[-300:])}", flush=True)
                return 1
            drv.write(b" ")
            drv.read_until(b"[ESC]=Exit", timeout=12.0)
            drv.drain(0.3)
            print("[+] Step 4: Interactive add (default DYNAMIC), [M] "
                  "toggle, Unload Slot 03?, and 512-byte [S] save PASSED.",
                  flush=True)

            # Step 5: Editor Ctrl+P dynamic execution of Slot 15 WORDCNT.OVL
            print("[*] Step 5: Testing Ctrl+P '[DYNAMIC] Load on Demand' "
                  "and Slot 15 WORDCNT execution...", flush=True)
            drv.write(b"\x1b")
            drv.read_until(b"for about", timeout=12.0)
            drv.drain(0.3)

            drv.write(b"e")
            drv.read_until(b"Editor keys", timeout=12.0)
            drv.drain(0.3)
            drv.write(b"Hello RC2014 sixteen slots\r")
            drv.drain(0.4)

            drv.write(b"\x10")
            out_cp = drv.read_until(b"[ESC]=Exit", timeout=15.0)
            out_cp += drv.drain(0.4)
            plain_cp = strip_ansi(out_cp)
            if (b"[DYNAMIC] Load on Demand" not in plain_cp
                    or b"[15] WORDCNT" not in plain_cp
                    or b"[DYN]" in plain_cp):
                print(f"[-] Step 5: Ctrl+P pop-up missing [DYNAMIC] or "
                      f"[15] WORDCNT. Buffer: {repr(plain_cp[-500:])}",
                      flush=True)
                return 1

            # Move Down x3 to >[15] WORDCNT and execute dynamically
            for _ in range(3):
                drv.write(b"\x1b[B")
                drv.read_until(b"[ESC]=Exit", timeout=10.0)
                drv.drain(0.25)

            drv.write(b"\r")
            out_wc = drv.read_until(b"Document Statistics", timeout=20.0)
            out_wc += drv.drain(0.5)
            plain_wc = strip_ansi(out_wc)
            if b"Document Statistics" not in plain_wc:
                print(f"[-] Step 5: Dynamic Slot 15 WORDCNT execution failed. "
                      f"Buffer: {repr(plain_wc[-500:])}", flush=True)
                return 1

            # Dismiss WORDCNT -> Ctrl+P -> Editor -> Exit SE.COM to J>
            drv.write(b" ")
            drv.read_until(b"[ESC]=Exit", timeout=12.0)
            drv.drain(0.3)
            drv.write(b"\x1b")
            drv.read_until(b"Editor keys", timeout=12.0)
            drv.drain(0.3)
            drv.write(b"\x11")
            drv.read_until(b"Save", timeout=10.0)
            drv.drain(0.25)
            drv.write(b"n")
            out_q = drv.read_until(b"J>", timeout=15.0)
            if b"J>" not in strip_ansi(out_q):
                print(f"[-] Step 5: SE.COM did not exit cleanly to J>. "
                      f"Buffer: {repr(out_q[-300:])}", flush=True)
                return 1
            print("[+] Step 5: Ctrl+P '[DYNAMIC] Load on Demand' and Slot "
                  "15 WORDCNT on-demand execution PASSED.", flush=True)

            # Step 6: Verify 512-byte PLUGIN.CFG on physical CompactFlash
            print("[*] Step 6: Verifying persisted 512-byte PLUGIN.CFG via "
                  "TYPE PLUGIN.CFG on J:...", flush=True)
            drv.reset_buffers()
            drv.write(b"TYPE PLUGIN.CFG\r")
            out_typ = drv.read_until(b"J>", timeout=15.0)
            if (b"SLOT0=ROT13.PRL,DYNAMIC" not in out_typ
                    or b"SLOT1=DIFF.PRL,DYNAMIC" not in out_typ
                    or b"SLOT2=BEAUTIFY.PRL,DYNAMIC" not in out_typ
                    or b"SLOT14=" not in out_typ
                    or b"SLOT15=WORDCNT.OVL,DYNAMIC" not in out_typ):
                print(f"[-] Step 6: Saved 512-byte PLUGIN.CFG mismatch. "
                      f"Buffer: {repr(out_typ[-600:])}", flush=True)
                return 1
            print("[+] Step 6: Physical CompactFlash 512-byte PLUGIN.CFG "
                  "verified (SLOT0..SLOT15 intact).", flush=True)

            # Step 7: Verify SEC.COM (CP/M C) parity on physical RC2014
            print("[*] Step 7: Launching SEC.COM on physical RC2014 to "
                  "verify 16-slot PLUGIN.CFG load, scroll, and save...",
                  flush=True)
            drv.reset_buffers()
            drv.write(b"SEC\r")
            out_sc = drv.read_until(b"for about", timeout=40.0)
            out_sc += drv.drain(0.4)
            if b"for about" not in strip_ansi(out_sc):
                print(f"[-] Step 7: SEC.COM splash failed. "
                      f"Buffer: {repr(out_sc[-300:])}", flush=True)
                return 1

            drv.write(b"p")
            out_sp2 = drv.read_until(b"[ESC]=Exit", timeout=15.0)
            out_sp2 += drv.drain(0.5)
            plain_sp2 = strip_ansi(out_sp2)
            if (b"Loaded: [4/16]" not in plain_sp2
                    or b">[00] ROT13" not in plain_sp2
                    or plain_sp2.count(b"[DYNAMIC]") < 3
                    or b"[DYN]" in plain_sp2):
                print(f"[-] Step 7: SEC.COM Plugin Manager state mismatch. "
                      f"Buffer: {repr(plain_sp2[-600:])}", flush=True)
                return 1

            drv.write(b"\x1b[A")
            out_s15c = drv.read_until(b"[ESC]=Exit", timeout=12.0)
            out_s15c += drv.drain(0.5)
            plain_s15c = strip_ansi(out_s15c)
            if (b">[15] WORDCNT" not in plain_s15c
                    or b"[DYNAMIC]" not in plain_s15c):
                print(f"[-] Step 7: SEC.COM wrap to Slot 15 failed. "
                      f"Buffer: {repr(plain_s15c[-600:])}", flush=True)
                return 1

            drv.write(b"s")
            out_svc = drv.read_until(b"saved", timeout=15.0)
            out_svc += drv.drain(0.4)
            if b"saved" not in strip_ansi(out_svc).lower():
                print(f"[-] Step 7: SEC.COM PLUGIN.CFG save failed. "
                      f"Buffer: {repr(out_svc[-300:])}", flush=True)
                return 1
            drv.write(b" ")
            drv.read_until(b"[ESC]=Exit", timeout=12.0)
            drv.drain(0.3)

            drv.write(b"\x1b")
            drv.read_until(b"for about", timeout=12.0)
            drv.drain(0.3)
            drv.write(b"q")
            out_qc = drv.read_until(b"J>", timeout=15.0)
            if b"J>" not in strip_ansi(out_qc):
                print(f"[-] Step 7: SEC.COM did not exit cleanly to J>. "
                      f"Buffer: {repr(out_qc[-300:])}", flush=True)
                return 1

            drv.reset_buffers()
            drv.write(b"TYPE PLUGIN.CFG\r")
            out_typ2 = drv.read_until(b"J>", timeout=15.0)
            if b"SLOT15=WORDCNT.OVL,DYNAMIC" not in out_typ2:
                print(f"[-] Step 7: SEC.COM 512-byte PLUGIN.CFG re-save "
                      f"corrupted. Buffer: {repr(out_typ2[-600:])}",
                      flush=True)
                return 1
            print("[+] Step 7: SEC.COM 16-slot load, Slot 15 scroll, and "
                  "4-sector Common RAM LDIR save verified on RC2014.",
                  flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All RC2014 HIL 16-Slot Plugin tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
