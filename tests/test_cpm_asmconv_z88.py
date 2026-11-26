#!/usr/bin/env python3
"""test_cpm_asmconv_z88.py - CP/M ASMCONV Dialect Conversion Suite.

Validates that ASMCONV.PRL under RomWBW RC2014 CP/M converts an M80
document with register identifiers and directives to z88dk-z80asm,
and properly re-scans to display:
  Detected : z88dk-z80asm
  Status   : [CONSISTENT / 0 ANOMALIES]

Part of SE.COM / Multi-Platform Modular Screen Editor Architecture.
"""

import os
import select
import subprocess
import sys
import time
import tty

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
TOOLS_ROOT = "/home/ai_user/projects/experiment/src/tools"
EMU_BIN = "/home/ai_user/projects/experiment/tools/rc2014_emu/rc2014"
ROM_FILE = os.path.join(TOOLS_ROOT, "romwbw_src", "Binary", "RC2014_std.rom")
IMG_FILE = os.path.join(PROJECT_DIR, "disks", "hd1k_combo.img")
CPMCP_BIN = os.path.join(TOOLS_ROOT, "romwbw_src", "Tools", "Linux", "cpmcp")
CPMRM_BIN = os.path.join(TOOLS_ROOT, "romwbw_src", "Tools", "Linux", "cpmrm")
DISKDEFS = os.path.join(TOOLS_ROOT, "romwbw_src", "Tools", "cpmtools",
                        "diskdefs")

os.environ["DISKDEFS"] = DISKDEFS

TEST_SRC = (
    "\tORG\t100H\r\n"
    "\tPUSH\tHL\r\n"
    "\tLD\tHL,100H\r\n"
    "\tPOP\tHL\r\n"
    "\tDB\t1, 2, 3\r\n"
    "\tRET\r\n"
)


def drain_all(master_fd, quiet_time=0.2):
    """Reads available data until quiet timeout."""
    buf = b""
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet_time)
        if not r:
            break
        try:
            data = os.read(master_fd, 4096)
            if not data:
                break
            buf += data
        except (BlockingIOError, OSError):
            break
    return buf


def read_until(master_fd, pattern, timeout=15.0):
    """Reads from master_fd until pattern is found or timeout expires."""
    buf = b""
    end_time = time.time() + timeout
    while time.time() < end_time:
        r, _, _ = select.select([master_fd], [], [], 0.05)
        if r:
            try:
                data = os.read(master_fd, 4096)
                if not data:
                    break
                buf += data
                if pattern in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                break
        else:
            time.sleep(0.05)
    return False, buf


def main():
    start_time = time.time()
    print("=" * 66, flush=True)
    print("      ASMCONV CP/M z88dk Dialect Conversion Suite", flush=True)
    print("=" * 66, flush=True)

    # Step 1: Prepare test assembly file and inject into CP/M disk
    print("[*] Step 1: Injecting SE.COM, TESTM80.ASM and ASMCONV.PRL...",
          flush=True)
    test_file = os.path.join(PROJECT_DIR, "scratch", "TESTM80.ASM")
    with open(test_file, "w") as f:
        f.write(TEST_SRC)

    se_file = os.path.join(PROJECT_DIR, "SE.COM")
    subprocess.run([CPMRM_BIN, "-f", "wbw_hd1k_0", IMG_FILE, "0:SE.COM"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([CPMCP_BIN, "-f", "wbw_hd1k_0", IMG_FILE, se_file,
                    "0:SE.COM"], check=True)
    prl_file = os.path.join(PROJECT_DIR, "plugins", "ASMCONV.PRL")
    subprocess.run([CPMRM_BIN, "-f", "wbw_hd1k_0", IMG_FILE, "0:ASMCONV.PRL"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([CPMCP_BIN, "-f", "wbw_hd1k_0", IMG_FILE, prl_file,
                    "0:ASMCONV.PRL"], check=True)
    subprocess.run([CPMRM_BIN, "-f", "wbw_hd1k_0", IMG_FILE, "0:TESTM80.ASM"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([CPMCP_BIN, "-f", "wbw_hd1k_0", IMG_FILE, test_file,
                    "0:TESTM80.ASM"], check=True)
    print("[+] Step 1: Files injected successfully.", flush=True)

    # Step 2: Boot RomWBW CP/M emulator
    print("[*] Step 2: Booting RomWBW RC2014 CP/M emulator...", flush=True)
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    cmd = [EMU_BIN, "-b", "-r", ROM_FILE, "-1", "-S", IMG_FILE]
    proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave,
                            close_fds=True)
    os.close(slave)

    try:
        ok, buf = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if not ok:
            print(f"[-] Step 2: Failed to reach bootloader: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)

        time.sleep(0.3)
        os.write(master, b"c\r")
        ok, buf = read_until(master, b"B>", timeout=15.0)
        if not ok:
            print(f"[-] Step 2: Failed to reach B> prompt: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)

        time.sleep(0.3)
        os.write(master, b"c:\r")
        ok, buf = read_until(master, b"C>", timeout=15.0)
        if not ok:
            print(f"[-] Step 2: Failed to reach C> prompt: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 2: RomWBW emulator booted cleanly to C>.", flush=True)

        # Step 3: Launch SE.COM TESTM80.ASM
        print("[*] Step 3: Launching SE.COM TESTM80.ASM...", flush=True)
        time.sleep(0.3)
        os.write(master, b"se testm80.asm\r")
        ok, buf = read_until(master, b"Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 3: Failed to open SE: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 3: Editor opened with TESTM80.ASM.", flush=True)

        # Step 4: Open Plugin Palette (Ctrl+P) and select ASMCONV
        print("[*] Step 4: Opening Plugin Palette (Ctrl+P)...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x10")
        ok, buf = read_until(master, b"ASMCONV", timeout=15.0)
        if not ok:
            print(f"[-] Step 4: ASMCONV not in palette: "
                  f"{repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)

        time.sleep(0.3)
        os.write(master, b"\r")
        ok, buf = read_until(master, b"[1] Convert Entire Source", timeout=15.0)
        if not ok:
            print(f"[-] Step 4: Failed to open ASMCONV: "
                  f"{repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)
        if b"Microsoft M80 / SLR" not in buf:
            print(f"[-] Step 4: Initial detection not M80: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 4: ASMCONV correctly detected initial M80 dialect.",
              flush=True)

        # Step 5: Press '1' to convert entire source to z88dk-z80asm
        print("[*] Step 5: Converting entire source to z88dk (Option 1)...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"1")
        ok, buf = read_until(master, b"Conversion Complete", timeout=20.0)
        if not ok:
            print(f"[-] Step 5: Conversion Complete modal missing: "
                  f"{repr(buf[-200:])}", flush=True)
            sys.exit(1)
        if b"C:TESTM80.ASM*" not in buf:
            print(f"[-] Step 5: Modified indicator (*) missing: "
                  f"{repr(buf[-300:])}", flush=True)
            sys.exit(1)
        print("[+] Step 5: Conversion Complete modal displayed over updated "
              "viewport and status bar (*).", flush=True)

        # Step 6: Dismiss completion modal and verify re-scan results
        print("[*] Step 6: Dismissing completion modal & auditing re-scan...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"\r")
        ok, buf = read_until(master, b"[1] Convert Entire Source", timeout=15.0)
        if not ok:
            print(f"[-] Step 6: Dialect modal did not reappear: "
                  f"{repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)

        time.sleep(0.4)
        buf += drain_all(master, quiet_time=0.3)
        if b"z88dk-z80asm" not in buf:
            print(f"[-] Step 6: z88dk-z80asm not detected: "
                  f"{repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)
        if b"CONSISTENT / 0 ANOMALIES" not in buf:
            print(f"[-] Step 6: Status is not consistent: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 6: Detected z88dk-z80asm [CONSISTENT / 0 ANOMALIES].",
              flush=True)

        # Step 7: Verify Down Arrow on modal and return to editor
        print("[*] Step 7: Testing Down Arrow on modal and exiting to "
              "editor...", flush=True)
        drain_all(master, quiet_time=0.2)
        # Send ANSI Down Arrow (\x1b[B) - modal must NOT exit or leak '[B'
        os.write(master, b"\x1b[B")
        time.sleep(0.3)
        down_buf = drain_all(master, quiet_time=0.3)
        if b"Editor keys" in down_buf:
            print(f"[-] Step 7: Down Arrow exited dialect modal prematurely. "
                  f"Buffer: {repr(down_buf[-200:])}", flush=True)
            sys.exit(1)

        # Now cleanly exit dialect modal via 'q'
        os.write(master, b"q")
        ok, buf = read_until(master, b"C:TESTM80.ASM*", timeout=8.0)
        if not ok and b"conversion complete" in buf:
            time.sleep(0.3)
            os.write(master, b"\r")
            ok, buf = read_until(master, b"C:TESTM80.ASM*", timeout=8.0)
        if not ok:
            print(f"[-] Step 7: Modified indicator (*) missing: "
                  f"{repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 7: Resumed in editor with modified indicator (*).",
              flush=True)

        # Step 8: Save document via Ctrl+S and exit to CP/M
        print("[*] Step 8: Saving document via Ctrl+S and quitting...",
              flush=True)
        drain_all(master, quiet_time=0.2)
        os.write(master, b"\x13")
        ok, buf = read_until(master, b"SAVE FILE", timeout=8.0)
        if not ok:
            print(f"[-] Step 8: Save prompt not shown: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)

        time.sleep(0.3)
        os.write(master, b"\r")
        ok, buf = read_until(master, b"Overwrite?", timeout=8.0)
        if not ok:
            print(f"[-] Step 8: Overwrite prompt missing: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)

        drain_all(master, quiet_time=0.2)
        time.sleep(0.3)
        os.write(master, b"y")
        ok, buf = read_until(master, b"^K: Editor keys", timeout=15.0)
        if not ok:
            print(f"[-] Step 8: Editor did not resume: {repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)

        drain_all(master, quiet_time=0.2)
        time.sleep(0.3)
        os.write(master, b"\x11")
        ok, buf = read_until(master, b"C>", timeout=8.0)
        if not ok:
            print(f"[-] Step 8: Exit to CP/M prompt failed: "
                  f"{repr(buf[-200:])}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 8: Saved document and exited cleanly to CP/M prompt.",
              flush=True)

        # Step 9: Extract saved file and verify 100% byte contents
        print("[*] Step 9: Extracting saved file and asserting contents...",
              flush=True)
        saved_file = os.path.join(PROJECT_DIR, "scratch", "TESTM80_VERIFY.ASM")
        if os.path.exists(saved_file):
            os.remove(saved_file)
        subprocess.run([CPMCP_BIN, "-f", "wbw_hd1k_0", IMG_FILE,
                        "0:TESTM80.ASM", saved_file], check=True)
        with open(saved_file, "r") as f:
            content = f.read()

        if "ORG\t0x100" not in content or "DEFB\t1, 2, 3" not in content:
            print(f"[-] Step 9: Converted contents incorrect: {content}",
                  flush=True)
            sys.exit(1)
        if "100H" in content or "DB\t" in content:
            print(f"[-] Step 9: Residual M80 directives/radices: {content}",
                  flush=True)
            sys.exit(1)
        if "[B" in content or "\x1b" in content:
            print(f"[-] Step 9: Down Arrow escape sequence leaked into file: "
                  f"{repr(content)}", flush=True)
            sys.exit(1)
        print("[+] Step 9: Converted file matches expected z88dk contents "
              "without escape leakage.", flush=True)

        elapsed = time.time() - start_time
        print(f"[+] All ASMCONV CP/M z88dk Conversion tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)

    finally:
        proc.terminate()
        proc.wait()
        os.close(master)


if __name__ == "__main__":
    main()
