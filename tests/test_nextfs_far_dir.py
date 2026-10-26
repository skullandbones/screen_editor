#!/usr/bin/env python3
"""test_nextfs_far_dir.py - Automated test for NEXTFS.PRL in Far RAM.

Validates that NEXTFS.PRL loaded into ZX Spectrum Next Far RAM (Slot 3)
can acquire the FAT32 SD card root directory on Drive C: via NextCPM BIOS
USERF Function 30 (NextZXOS DOS_CATALOG 0x011E) and format standard 13-byte
records into common upper memory.

Adheres strictly to AGENTS.md Rule 9 three-tier sequential logging standards.
"""

import os
import subprocess
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, "tools"))
sys.path.insert(0, os.path.join(PROJECT_DIR, "plugins"))

from build_plugins import find_z80asm  # noqa: E402
import next_cpm_setup as ns  # noqa: E402
import test_next_cpm_open_c_drive as t  # noqa: E402


def run_test() -> bool:
    start_time = time.time()
    testfar_asm = os.path.join(SCRIPT_DIR, "testfar.asm")
    testfar_com = os.path.join(SCRIPT_DIR, "TESTFAR.COM")
    nextfs_prl = os.path.join(PROJECT_DIR, "plugins", "NEXTFS.PRL")
    z80asm = find_z80asm(PROJECT_DIR)

    # Step 1: Assemble testfar.asm
    print("[*] Step 1: Assembling testfar.asm to TESTFAR.COM...", flush=True)
    cmd = [z80asm, "-b", "-r0x0100", testfar_asm, f"-o{testfar_com}"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not os.path.isfile(testfar_com):
        print(f"[-] Step 1: Assembly failed. Buffer: {repr(res.stderr)}",
              flush=True)
        return False
    print("[+] Step 1: Assembled TESTFAR.COM successfully.", flush=True)

    # Step 2: Inject binaries onto MMC image
    print("[*] Step 2: Staging TESTFAR.COM and NEXTFS.PRL onto MMC...",
          flush=True)
    target = f"{t.MMC}@@1M"
    ns.mtools("mcopy", "-o", "-i", target, testfar_com, "::/")
    ns.mtools("mcopy", "-o", "-i", target, nextfs_prl, "::/")
    print("[+] Step 2: Test binaries staged onto MMC image.", flush=True)

    # Step 3: Boot NextCPM emulator
    print("[*] Step 3: Booting NextCPM emulator to A> prompt...", flush=True)
    emu = t.Emu(t.MMC)
    try:
        ok, out = emu.wait_for("A>", 120)
        if not ok:
            print(f"[-] Step 3: Failed to reach A> prompt. Buffer: "
                  f"{repr(out[-300:])}", flush=True)
            return False
        print("[+] Step 3: NextCPM reached A> prompt successfully.", flush=True)

        # Step 4: Import binaries into CP/M drive A:
        print("[*] Step 4: Importing test binaries to drive A:...", flush=True)
        emu.type("ERASE A:TESTFAR.COM")
        time.sleep(2)
        emu.type("ERASE A:NEXTFS.PRL")
        time.sleep(2)
        emu.type("IMPORT C:/TESTFAR.COM A:")
        ok, out = emu.wait_for("A>", 60)
        if not ok:
            print(f"[-] Step 4: Failed to import TESTFAR.COM. Buffer: "
                  f"{repr(out[-300:])}", flush=True)
            return False

        emu.type("IMPORT C:/NEXTFS.PRL A:")
        ok, out = emu.wait_for("A>", 60)
        if not ok:
            print(f"[-] Step 4: Failed to import NEXTFS.PRL. Buffer: "
                  f"{repr(out[-300:])}", flush=True)
            return False
        print("[+] Step 4: Test binaries imported into drive A:.", flush=True)

        # Step 5: Execute TESTFAR.COM and verify directory listing
        print("[*] Step 5: Executing TESTFAR in Far RAM to list C:...",
              flush=True)
        emu.type("TESTFAR")
        ok, out = emu.wait_for("--- TESTFAR COMPLETE ---", 40)
        if not ok:
            print(f"[-] Step 5: TESTFAR did not complete. Buffer: "
                  f"{repr(out[-300:])}", flush=True)
            return False

        scr = emu.screen()
        if "Far RAM VFS_CMD_LIST_DIR succeeded!" not in scr:
            print(f"[-] Step 5: VFS_CMD_LIST_DIR success tag missing. "
                  f"Buffer: {repr(scr[-300:])}", flush=True)
            return False

        if "CONTRI~1.MD" not in scr or "NEXTFS  .PRL" not in scr:
            print(f"[-] Step 5: Expected files missing from directory. "
                  f"Buffer: {repr(scr[-300:])}", flush=True)
            return False

        print("[+] Step 5: Verified clean directory listing from Far RAM.",
              flush=True)

        elapsed = time.time() - start_time
        print(f"[+] All NextFS Far RAM Directory tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True

    finally:
        emu.stop()
        if os.path.isfile(testfar_com):
            try:
                os.remove(testfar_com)
            except OSError:
                pass


if __name__ == "__main__":
    if not run_test():
        sys.exit(1)
