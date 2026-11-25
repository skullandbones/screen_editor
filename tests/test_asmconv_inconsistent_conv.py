#!/usr/bin/env python3
"""test_asmconv_inconsistent_conv.py - Inconsistent Dialect Conversion Suite.

Validates whole-file dialect conversion options on inconsistent / mixed files:
  1. Verifies build artifacts (se-linux, plugins/asmconv.so, z88dk assembler).
  2. Generates an inconsistent assembly source containing conflicting directives
     and radices across M80, z88dk, and sjasmplus dialects.
  3. Verifies ASMCONV modal dialog flags inconsistent status and anomalies.
  4. Tests Option [1]: converts entire inconsistent file to z88dk-z80asm.
  5. Assembles converted z88dk source with z88dk-z80asm into valid binary.
  6. Tests Option [3]: converts entire inconsistent file to Microsoft M80.
  7. Tests Option [2]: converts entire inconsistent file to sjasmplus.
  8. Tests Option [1] on large multi-block inconsistent file (500 lines).

Part of SE.COM / Multi-Platform Modular Screen Editor Architecture.
"""

import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
SE_BIN = os.path.join(PROJECT_DIR, "se-linux")
SO_PATH = os.path.join(PROJECT_DIR, "plugins", "asmconv.so")
Z88DK_BIN = "/home/ai_user/projects/experiment/src/tools/z88dk/bin/z88dk-z80asm"
SUITE_NAME = "ASMCONV Inconsistent Document Conversion"

INCONSISTENT_SRC = (
    "        SECTION code\n"
    "        ORG     0100H\n"
    "CONST:  EQU     0x55\n"
    "START:  LD      A, CONST\n"
    "        LD      HL, 1200H\n"
    "        ADD     A, (HL)\n"
    "        DB      10H, 20H\n"
    "        DEFB    0x30, 0x40\n"
    "        DW      0ABCDH\n"
    "        DEFW    0x1234\n"
    "        DS      2\n"
    "        DEFS    4\n"
    "        RET\n"
)


def drain_stream(fd, quiet_timeout=0.3):
    """Reads available bytes from file descriptor until quiet timeout."""
    buf = b""
    end_time = time.time() + quiet_timeout
    while time.time() < end_time:
        r_list, _, _ = select.select([fd], [], [], 0.05)
        if r_list:
            try:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf += chunk
            except OSError:
                break
    return buf


def run_se_session(temp_dir, path, key_sequence):
    """Runs an interactive se-linux session driving keys via virtual PTY."""
    master, slave = pty.openpty()
    pid = os.fork()
    if pid == 0:
        os.chdir(temp_dir)
        os.close(master)
        for n in (0, 1, 2):
            os.dup2(slave, n)
        os.close(slave)
        os.execl(SE_BIN, "se-linux", path)
    os.close(slave)

    time.sleep(0.3)
    captured = drain_stream(master, 0.4)

    for keys in key_sequence:
        os.write(master, keys)
        time.sleep(0.2)
        captured += drain_stream(master, 0.3)

    try:
        os.kill(pid, signal.SIGTERM)
        time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    os.waitpid(pid, 0)
    os.close(master)
    return captured


def generate_large_inconsistent_source(line_target=500):
    """Generates an inconsistent source with alternating dialect patterns."""
    lines = []
    lines.append("        SECTION code")
    lines.append("        ORG     0100H")
    lines.append("BASE:   EQU     0x8000")

    idx = 0
    while len(lines) < line_target - 2:
        if idx % 2 == 0:
            lines.append(f"BLOCK_{idx:03d}:")
            lines.append("        LD      HL, 1200H")
            lines.append("        DB      10H, 20H")
            lines.append("        DW      0ABCDH")
            lines.append("        DS      2")
        else:
            lines.append(f"Z_BLK_{idx:03d}:")
            lines.append("        LD      DE, 0x3400")
            lines.append("        DEFB    0x30, 0x40")
            lines.append("        DEFW    0x5678")
            lines.append("        DEFS    4")
        lines.append("        RET")
        idx += 1

    lines.append("FINAL:  RET")
    return "\n".join(lines) + "\n"


def main():
    start_time = time.time()
    print("==================================================================",
          flush=True)
    print(f"      {SUITE_NAME} Suite", flush=True)
    print("==================================================================",
          flush=True)

    # Step 1: Verify prerequisites
    print("[*] Step 1: Verifying se-linux, asmconv.so, and assemblers...",
          flush=True)
    subprocess.run(["make", "-C", PROJECT_DIR, "se-linux", "plugins-linux"],
                   check=True, stdout=subprocess.DEVNULL)
    if not os.path.exists(SE_BIN):
        print(f"[-] Step 1: se-linux binary missing at {SE_BIN}.", flush=True)
        sys.exit(1)
    if not os.path.exists(SO_PATH):
        print(f"[-] Step 1: plugins/asmconv.so missing at {SO_PATH}.",
              flush=True)
        sys.exit(1)
    if not os.path.exists(Z88DK_BIN):
        print(f"[-] Step 1: z88dk-z80asm missing at {Z88DK_BIN}.", flush=True)
        sys.exit(1)
    print("[+] Step 1: Prerequisites verified successfully.", flush=True)

    tmp_dir = tempfile.mkdtemp()
    try:
        shutil.copy(SO_PATH, os.path.join(tmp_dir, "asmconv.so"))
        with open(os.path.join(tmp_dir, "PLUGIN.CFG"), "w") as f:
            f.write("SLOT0=asmconv.so\n")

        # Step 2: Initialize workspace and write inconsistent source
        print("[*] Step 2: Initializing test workspace and inconsistent "
              "file...", flush=True)
        test_file = os.path.join(tmp_dir, "inconsistent.asm")
        with open(test_file, "w") as f:
            f.write(INCONSISTENT_SRC)
        print("[+] Step 2: Inconsistent test file prepared.", flush=True)

        # Step 3: Verify inconsistent detection in modal UI
        print("[*] Step 3: Inspecting modal UI on inconsistent document...",
              flush=True)
        cap = run_se_session(tmp_dir, test_file, [
            b"\x10",  # Ctrl+P
            b"\r",    # Select ASMCONV
            b"\x1b",  # ESC (Cancel modal)
            b"\x11",  # Ctrl+Q (Exit SE)
        ])
        if b"CONVERT ASSEMBLER DIALECT" not in cap:
            print(f"[-] Step 3: Modal dialog missing. Buffer: "
                  f"{repr(cap[-300:])}", flush=True)
            sys.exit(1)
        if b"MIXED" not in cap:
            print(f"[-] Step 3: Status not flagged as MIXED. Buffer: "
                  f"{repr(cap[-300:])}", flush=True)
            sys.exit(1)
        if b"[1] Convert Entire Source to z88dk" not in cap:
            print(f"[-] Step 3: Option [1] z88dk missing in mixed menu. "
                  f"Buffer: {repr(cap[-300:])}", flush=True)
            sys.exit(1)
        print("[+] Step 3: Modal UI correctly flagged inconsistent document.",
              flush=True)

        # Step 4: Option [1] - Convert inconsistent file to z88dk-z80asm
        print("[*] Step 4: Converting inconsistent file to z88dk (Option 1)...",
              flush=True)
        with open(test_file, "w") as f:
            f.write(INCONSISTENT_SRC)

        cap = run_se_session(tmp_dir, test_file, [
            b"\x10",  # Ctrl+P (Plugin Palette)
            b"\r",    # Execute ASMCONV
            b"1",     # Option [1]: Convert Entire Source to z88dk-z80asm
            b"\r",    # Enter: Clear top completion modal
            b"\x1b",  # ESC: Exit dialect main modal
            b"\x13",  # Ctrl+S (Save)
            b"\r",    # Enter (Confirm path)
            b"y",     # 'y' (Confirm overwrite)
            b"\x11",  # Ctrl+Q (Quit SE)
        ])

        if b"Converting to z88dk-z80asm" not in cap:
            print(f"[-] Step 4: Converting wait modal text missing: "
                  f"{repr(cap[-300:])}", flush=True)
            sys.exit(1)
        if b"Conversion Complete" not in cap:
            print(f"[-] Step 4: Top completion modal missing: "
                  f"{repr(cap[-300:])}", flush=True)
            sys.exit(1)
        if b"z88dk-z80asm" not in cap:
            print(f"[-] Step 4: Dialect main modal did not show z88dk: "
                  f"{repr(cap[-300:])}", flush=True)
            sys.exit(1)
        if b"0 ANOMALIES" not in cap:
            print(f"[-] Step 4: Dialect main modal did not show 0 anomalies: "
                  f"{repr(cap[-300:])}", flush=True)
            sys.exit(1)

        with open(test_file, "r") as f:
            z88_converted = f.read()

        if "DB" in z88_converted or "DW" in z88_converted:
            print(f"[-] Step 4: Leftover DB/DW in z88dk source: "
                  f"{z88_converted}", flush=True)
            sys.exit(1)
        if "DS " in z88_converted or " 0100H" in z88_converted:
            print(f"[-] Step 4: Leftover DS or 0100H in z88dk source: "
                  f"{z88_converted}", flush=True)
            sys.exit(1)
        if "1200H" in z88_converted or "0ABCDH" in z88_converted:
            print(f"[-] Step 4: Unconverted M80 hex radices in z88dk: "
                  f"{z88_converted}", flush=True)
            sys.exit(1)
        if "DEFB    0x10, 0x20" not in z88_converted:
            print(f"[-] Step 4: Missing expected DEFB 0x10, 0x20: "
                  f"{z88_converted}", flush=True)
            sys.exit(1)
        if "DEFW    0xABCD" not in z88_converted:
            print(f"[-] Step 4: Missing expected DEFW 0xABCD: "
                  f"{z88_converted}", flush=True)
            sys.exit(1)
        print("[+] Step 4: Converted inconsistent file to z88dk successfully.",
              flush=True)

        # Step 5: Assemble converted z88dk source with z88dk-z80asm
        print("[*] Step 5: Assembling converted z88dk source...", flush=True)
        z88_bin = os.path.join(tmp_dir, "test_z88.bin")
        cmd = [Z88DK_BIN, "-b", f"-o={z88_bin}", test_file]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"[-] Step 5: z88dk assembly failed: {res.stderr}",
                  flush=True)
            sys.exit(1)
        cand_bin = z88_bin
        if not os.path.exists(cand_bin) or os.path.getsize(cand_bin) == 0:
            alt_bin = os.path.join(tmp_dir, "test_z88_code.bin")
            if os.path.exists(alt_bin):
                cand_bin = alt_bin
        bin_sz = os.path.getsize(cand_bin)
        if bin_sz == 0:
            print("[-] Step 5: Assembled binary is empty.", flush=True)
            sys.exit(1)
        print(f"[+] Step 5: Assembled converted z88dk binary ({bin_sz} B).",
              flush=True)

        # Step 6: Option [3] - Convert inconsistent file to Microsoft M80
        print("[*] Step 6: Converting inconsistent file to M80 (Option 3)...",
              flush=True)
        with open(test_file, "w") as f:
            f.write(INCONSISTENT_SRC)

        cap_m80 = run_se_session(tmp_dir, test_file, [
            b"\x10",  # Ctrl+P
            b"\r",    # Execute ASMCONV
            b"3",     # Option [3]: Convert Entire Source to Microsoft M80
            b"\r",    # Clear completion modal
            b"\x1b",  # Exit dialect main modal
            b"\x13",  # Ctrl+S
            b"\r",
            b"y",
            b"\x11",
        ])

        if b"Converting to Microsoft M80" not in cap_m80:
            print(f"[-] Step 6: Converting to M80 wait modal text missing: "
                  f"{repr(cap_m80[-300:])}", flush=True)
            sys.exit(1)

        with open(test_file, "r") as f:
            m80_converted = f.read()

        if "SECTION" in m80_converted or "CSEG" not in m80_converted:
            print(f"[-] Step 6: SECTION not converted to CSEG: "
                  f"{m80_converted}", flush=True)
            sys.exit(1)
        if "DEFB" in m80_converted or "DEFW" in m80_converted:
            print(f"[-] Step 6: Leftover DEFB/DEFW in M80 source: "
                  f"{m80_converted}", flush=True)
            sys.exit(1)
        if "0x55" in m80_converted or "55H" not in m80_converted:
            print(f"[-] Step 6: 0x55 not converted to 55H in M80: "
                  f"{m80_converted}", flush=True)
            sys.exit(1)
        if "CONST:" in m80_converted:
            print(f"[-] Step 6: EQU label colon not stripped: "
                  f"{m80_converted}", flush=True)
            sys.exit(1)
        if "DB      30H, 40H" not in m80_converted:
            print(f"[-] Step 6: Missing expected DB 30H, 40H: "
                  f"{m80_converted}", flush=True)
            sys.exit(1)
        print("[+] Step 6: Converted inconsistent file to M80 successfully.",
              flush=True)

        # Step 7: Option [2] - Convert inconsistent file to sjasmplus
        print("[*] Step 7: Converting inconsistent file to sjasmplus "
              "(Option 2)...", flush=True)
        with open(test_file, "w") as f:
            f.write(INCONSISTENT_SRC)

        cap_sjasm = run_se_session(tmp_dir, test_file, [
            b"\x10",  # Ctrl+P
            b"\r",    # Execute ASMCONV
            b"2",     # Option [2]: Convert Entire Source to sjasmplus
            b"\r",    # Clear completion modal
            b"\x1b",  # Exit dialect main modal
            b"\x13",  # Ctrl+S
            b"\r",
            b"y",
            b"\x11",
        ])

        if b"Converting to sjasmplus" not in cap_sjasm:
            print(f"[-] Step 7: Converting to sjasmplus wait modal text "
                  f"missing: {repr(cap_sjasm[-300:])}", flush=True)
            sys.exit(1)

        with open(test_file, "r") as f:
            sjasm_converted = f.read()

        if "DEFB" in sjasm_converted or "DEFW" in sjasm_converted:
            print(f"[-] Step 7: Leftover DEFB/DEFW in sjasmplus source: "
                  f"{sjasm_converted}", flush=True)
            sys.exit(1)
        if "DB      0x10, 0x20" not in sjasm_converted:
            print(f"[-] Step 7: Missing expected DB 0x10, 0x20: "
                  f"{sjasm_converted}", flush=True)
            sys.exit(1)
        if "0ABCDH" in sjasm_converted or "0xABCD" not in sjasm_converted:
            print(f"[-] Step 7: Radix not converted to 0x... in sjasmplus: "
                  f"{sjasm_converted}", flush=True)
            sys.exit(1)
        print("[+] Step 7: Converted inconsistent file to sjasmplus "
              "successfully.", flush=True)

        # Step 8: Multi-block inconsistent file conversion (500 lines)
        print("[*] Step 8: Converting multi-block inconsistent file (500 "
              "lines)...", flush=True)
        large_file = os.path.join(tmp_dir, "large_inconsistent.asm")
        large_src = generate_large_inconsistent_source(500)
        with open(large_file, "w") as f:
            f.write(large_src)

        run_se_session(tmp_dir, large_file, [
            b"\x10",  # Ctrl+P
            b"\r",    # Execute ASMCONV
            b"1",     # Option [1]: Convert Entire Source to z88dk-z80asm
            b"\r",    # Clear completion modal
            b"\x1b",  # Exit dialect main modal
            b"\x13",  # Ctrl+S
            b"\r",
            b"y",
            b"\x11",
        ])

        with open(large_file, "r") as f:
            large_converted = f.read()

        lines = large_converted.splitlines()
        if len(lines) != len(large_src.splitlines()):
            print(f"[-] Step 8: Line count changed: {len(lines)} vs "
                  f"{len(large_src.splitlines())}.", flush=True)
            sys.exit(1)
        if "DB " in large_converted or "DW " in large_converted:
            print("[-] Step 8: Leftover DB/DW directives in large source.",
                  flush=True)
            sys.exit(1)
        if "1200H" in large_converted or "0ABCDH" in large_converted:
            print("[-] Step 8: Leftover ...H radices in large source.",
                  flush=True)
            sys.exit(1)

        # Assemble large converted source with z88dk
        large_bin = os.path.join(tmp_dir, "large_z88.bin")
        cmd = [Z88DK_BIN, "-b", f"-o={large_bin}", large_file]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"[-] Step 8: Large source z88dk assembly failed: "
                  f"{res.stderr}", flush=True)
            sys.exit(1)
        cand_large_bin = large_bin
        if not os.path.exists(cand_large_bin) or \
           os.path.getsize(cand_large_bin) == 0:
            alt_large = os.path.join(tmp_dir, "large_z88_code.bin")
            if os.path.exists(alt_large):
                cand_large_bin = alt_large
        large_sz = os.path.getsize(cand_large_bin)
        print(f"[+] Step 8: Large inconsistent source converted and "
              f"assembled ({large_sz} B).", flush=True)

        # Step 9: Verify [H] Harmonize resolves all anomalies to consistent
        print("[*] Step 9: Testing [H] Harmonize on inconsistent document...",
              flush=True)
        harm_file = os.path.join(tmp_dir, "harm_test.asm")
        with open(harm_file, "w") as f:
            f.write(INCONSISTENT_SRC)

        cap_h = run_se_session(tmp_dir, harm_file, [
            b"\x10",  # Ctrl+P
            b"\r",    # Execute ASMCONV
            b"H",     # Option [H]: Harmonize Anomalies
            b"\r",    # Clear completion modal
            b"\x1b",  # Exit dialect main modal
            b"\x13",  # Ctrl+S
            b"\r",
            b"y",
            b"\x11",
        ])

        if b"Harmonizing Dialect Anomalies" not in cap_h:
            print(f"[-] Step 9: Harmonize wait modal missing: "
                  f"{repr(cap_h[-300:])}", flush=True)
            sys.exit(1)
        if b"Harmonization Complete" not in cap_h:
            print(f"[-] Step 9: Harmonization complete modal missing: "
                  f"{repr(cap_h[-300:])}", flush=True)
            sys.exit(1)
        if b"0 ANOMALIES" not in cap_h:
            print(f"[-] Step 9: Re-scan did not report 0 ANOMALIES after [H]: "
                  f"{repr(cap_h[-300:])}", flush=True)
            sys.exit(1)
        if b"CONSISTENT" not in cap_h:
            print(f"[-] Step 9: Re-scan did not report CONSISTENT after [H]: "
                  f"{repr(cap_h[-300:])}", flush=True)
            sys.exit(1)

        with open(harm_file, "r") as f:
            harm_converted = f.read()

        if "DB " in harm_converted or "DW " in harm_converted:
            print(f"[-] Step 9: Leftover DB/DW in harmonized file: "
                  f"{harm_converted}", flush=True)
            sys.exit(1)
        if "1200H" in harm_converted or "0ABCDH" in harm_converted:
            print(f"[-] Step 9: Leftover ...H in harmonized file: "
                  f"{harm_converted}", flush=True)
            sys.exit(1)
        print("[+] Step 9: Harmonize successfully produced 100% consistent "
              "document.", flush=True)

    finally:
        shutil.rmtree(tmp_dir)

    elapsed = time.time() - start_time
    print(f"[+] All {SUITE_NAME} tests PASSED in {elapsed:.2f}s!", flush=True)


if __name__ == "__main__":
    main()
