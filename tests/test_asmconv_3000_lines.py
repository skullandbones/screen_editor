#!/usr/bin/env python3
"""test_asmconv_3000_lines.py - 3000-Line Z80 Assembly Dialect Conversion Test.

Validates the ASMCONV plugin processing a full 3,000-line Z80 assembly document:
  1. Build verification of se-linux and plugins/asmconv.so.
  2. Generates a valid, syntactically rich 3,000-line Z80 assembly program
     in z88dk-z80asm dialect containing instructions, directives (SECTION, ORG,
     EQU, DEFB, DEFW, DEFS), registers, labels, and radix notations.
  3. Assembles the 3,000-line original source with z88dk-z80asm into a reference
     binary.
  4. Launches se-linux with the 3,000-line document, executes ASMCONV via
     Plugin Palette (Ctrl+P), and converts the entire source to Microsoft M80
     dialect (Option [1]).
  5. Validates converted M80 source syntax: confirms translation of SECTION to
     CSEG, ORG radix to 0100H, EQU radix to 55H, DEFB/DEFW/DEFS to DB/DW/DS,
     and verifies absence of leftover z88dk tokens across all 3,000 lines.
  6. Re-opens converted M80 document in se-linux and executes ASMCONV to convert
     back to z88dk-z80asm dialect (Option [2]).
  7. Assembles round-trip 3,000-line source with z88dk-z80asm and asserts 100%
     byte-for-byte binary fidelity against the reference binary.
  8. Asserts 100% exact text round-trip fidelity between original and
     round-trip 3,000-line assembly source files.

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
SUITE_NAME = "ASMCONV 3000-Line Dialect Conversion"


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

    time.sleep(0.4)
    captured = drain_stream(master, 0.4)

    for keys in key_sequence:
        os.write(master, keys)
        time.sleep(0.3)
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


def generate_3000_line_z88_source():
    """Generates exactly 3,000 lines of valid z88dk Z80 assembly code."""
    lines = []
    lines.append("        .Z80")
    lines.append("        SECTION code")
    lines.append("        ORG     0x0100")
    lines.append("CONST   EQU     0x55")
    lines.append("START:  LD      A, CONST")
    lines.append("        LD      HL, 0x1234")
    lines.append("        ADD     A, (HL)")
    lines.append("        LD      BC, 0x0020")
    lines.append("        CP      CONST")
    lines.append("        JR      Z, SKIP")
    lines.append("        INC     A")
    lines.append("SKIP:   RET")
    lines.append("DATA1:  DEFB    0x01, 0x02, 0x03")
    lines.append("DATA2:  DEFW    0xABCD, 0x1234")
    lines.append("BUF:    DEFS    4")

    # Generate repeated subroutines to reach 3000 lines
    sub_count = 210
    for i in range(sub_count):
        lines.append(f"SUB_{i:04d}:")
        lines.append("        LD      A, CONST")
        lines.append("        LD      HL, 0x1234")
        lines.append("        ADD     A, (HL)")
        lines.append("        LD      BC, 0x0020")
        lines.append("        CP      CONST")
        lines.append(f"        JR      Z, SK_{i:04d}")
        lines.append("        INC     A")
        lines.append(f"SK_{i:04d}: RET")
        lines.append(f"D1_{i:04d}: DEFB   0x01, 0x02, 0x03")
        lines.append(f"D2_{i:04d}: DEFW   0xABCD, 0x1234")
        lines.append(f"BF_{i:04d}: DEFS   4")
        lines.append("")

    if len(lines) < 3000:
        needed = 3000 - len(lines)
        for k in range(needed):
            lines.append(f"; Padding comment line {k+1:04d} for testing")
    elif len(lines) > 3000:
        lines = lines[:3000]

    return "\n".join(lines) + "\n"


def main():
    start_time = time.time()
    print("==================================================================",
          flush=True)
    print("      ASMCONV 3000-Line Z80 Assembly Dialect Conversion Suite",
          flush=True)
    print("==================================================================",
          flush=True)

    # Step 1: Verify prerequisites
    print("[*] Step 1: Verifying se-linux and plugins/asmconv.so binaries...",
          flush=True)
    subprocess.run(["make", "-C", PROJECT_DIR, "se-linux", "plugins-linux"],
                   check=True, stdout=subprocess.DEVNULL)
    if not os.path.exists(SE_BIN):
        print(f"[-] Step 1: se-linux binary missing at {SE_BIN}.", flush=True)
        sys.exit(1)
    if not os.path.exists(SO_PATH):
        print(f"[-] Step 1: asmconv.so missing at {SO_PATH}.", flush=True)
        sys.exit(1)
    if not os.path.exists(Z88DK_BIN):
        print(f"[-] Step 1: z88dk assembler missing at {Z88DK_BIN}.",
              flush=True)
        sys.exit(1)
    print("[+] Step 1: Build prerequisites and assemblers verified.",
          flush=True)

    tmp_dir = tempfile.mkdtemp(prefix="test_asmconv_3000_")
    try:
        shutil.copy(SO_PATH, os.path.join(tmp_dir, "asmconv.so"))
        with open(os.path.join(tmp_dir, "PLUGIN.CFG"), "w") as f:
            f.write("SLOT0=asmconv.so\n")

        # Step 2: Generate 3000-line canonical Z80 assembly source
        print("[*] Step 2: Generating 3,000-line Z80 assembly test file...",
              flush=True)
        z88_src_path = os.path.join(tmp_dir, "test3000.asm")
        canonical_source = generate_3000_line_z88_source()
        with open(z88_src_path, "w") as f:
            f.write(canonical_source)

        line_count = len(canonical_source.splitlines())
        if line_count != 3000:
            print(f"[-] Step 2: Line count mismatch: {line_count} != 3000.",
                  flush=True)
            sys.exit(1)
        print(f"[+] Step 2: Generated exactly {line_count} lines of "
              "Z80 source.", flush=True)

        # Step 3: Assemble reference binary with z88dk-z80asm
        print("[*] Step 3: Assembling reference binary with z88dk-z80asm...",
              flush=True)
        ref_bin_path = os.path.join(tmp_dir, "ref_z88.bin")
        cmd_z88 = [Z88DK_BIN, "-b", f"-o={ref_bin_path}", z88_src_path]
        res_z88 = subprocess.run(cmd_z88, capture_output=True, text=True)
        if res_z88.returncode != 0:
            print(f"[-] Step 3: z88dk assembly failed: {res_z88.stderr}",
                  flush=True)
            sys.exit(1)

        cand_bin = ref_bin_path
        if not os.path.exists(cand_bin) or os.path.getsize(cand_bin) == 0:
            code_bin = os.path.join(tmp_dir, "ref_z88_code.bin")
            if os.path.exists(code_bin):
                cand_bin = code_bin

        with open(cand_bin, "rb") as f:
            ref_bin = f.read()

        if len(ref_bin) == 0:
            print("[-] Step 3: Reference binary is empty.", flush=True)
            sys.exit(1)
        print(f"[+] Step 3: Reference binary assembled successfully "
              f"({len(ref_bin)} B).", flush=True)

        # Step 4: Convert 3000-line source to M80 in se-linux
        print("[*] Step 4: Converting 3,000-line document to Microsoft M80...",
              flush=True)
        run_se_session(tmp_dir, z88_src_path, [
            b"\x10",  # Ctrl+P (Plugin Palette)
            b"\r",    # Enter (Execute ASMCONV)
            b"1",     # Option [1]: Convert to Microsoft M80
            b"\r",    # Enter: Clear top completion modal
            b"\x1b",  # ESC: Exit dialect main modal
            b"\x13",  # Ctrl+S (Save)
            b"\r",    # Enter (Confirm path)
            b"y",     # 'y' (Confirm overwrite)
            b"\x11",  # Ctrl+Q (Quit SE)
        ])

        with open(z88_src_path, "r") as f:
            m80_source = f.read()

        m80_lines = len(m80_source.splitlines())
        if m80_lines != 3000:
            print(f"[-] Step 4: Converted line count mismatch: "
                  f"{m80_lines} != 3000.", flush=True)
            sys.exit(1)
        print(f"[+] Step 4: Converted 3,000 lines to M80 dialect.", flush=True)

        # Step 5: Validate converted M80 source syntax
        print("[*] Step 5: Validating converted M80 syntax across 3,000 "
              "lines...", flush=True)
        if "CSEG" not in m80_source or "ORG     0100H" not in m80_source:
            print("[-] Step 5: Missing CSEG or ORG 0100H in M80 source.",
                  flush=True)
            sys.exit(1)
        if "CONST   EQU     55H" not in m80_source:
            print("[-] Step 5: Missing CONST EQU 55H in M80 source.",
                  flush=True)
            sys.exit(1)
        if ("DB" not in m80_source or "DW" not in m80_source or
            "DS" not in m80_source):
            print("[-] Step 5: Missing DB/DW/DS directives in M80 source.",
                  flush=True)
            sys.exit(1)
        if "SECTION" in m80_source or "DEFB" in m80_source:
            print("[-] Step 5: Leftover z88dk tokens in M80 source.",
                  flush=True)
            sys.exit(1)
        if "0x1234" in m80_source or "1234H" not in m80_source:
            print("[-] Step 5: Incomplete radix conversion in M80 source.",
                  flush=True)
            sys.exit(1)
        print("[+] Step 5: Converted M80 syntax verified across all "
              "3,000 lines.", flush=True)

        # Step 6: Convert 3000-line source back to z88dk in se-linux
        print("[*] Step 6: Converting 3,000-line document back to z88dk...",
              flush=True)
        run_se_session(tmp_dir, z88_src_path, [
            b"\x10",  # Ctrl+P (Plugin Palette)
            b"\r",    # Enter (Execute ASMCONV)
            b"2",     # Option [2]: Convert to z88dk-z80asm
            b"\r",    # Enter: Clear top completion modal
            b"\x1b",  # ESC: Exit dialect main modal
            b"\x13",  # Ctrl+S (Save)
            b"\r",    # Enter (Confirm path)
            b"y",     # 'y' (Confirm overwrite)
            b"\x11",  # Ctrl+Q (Quit SE)
        ])

        with open(z88_src_path, "r") as f:
            roundtrip_source = f.read()

        rt_lines = len(roundtrip_source.splitlines())
        if rt_lines != 3000:
            print(f"[-] Step 6: Round-trip line count mismatch: "
                  f"{rt_lines} != 3000.", flush=True)
            sys.exit(1)
        print(f"[+] Step 6: Converted 3,000 lines back to z88dk dialect.",
              flush=True)

        # Step 7: Assemble round-trip source and assert binary fidelity
        print("[*] Step 7: Assembling round-trip source with z88dk-z80asm...",
              flush=True)
        rt_bin_path = os.path.join(tmp_dir, "roundtrip.bin")
        cmd_rt = [Z88DK_BIN, "-b", f"-o={rt_bin_path}", z88_src_path]
        res_rt = subprocess.run(cmd_rt, capture_output=True, text=True)
        if res_rt.returncode != 0:
            print(f"[-] Step 7: Round-trip z88dk assembly failed: "
                  f"{res_rt.stderr}", flush=True)
            sys.exit(1)

        cand_rt = rt_bin_path
        if not os.path.exists(cand_rt) or os.path.getsize(cand_rt) == 0:
            code_rt = os.path.join(tmp_dir, "roundtrip_code.bin")
            if os.path.exists(code_rt):
                cand_rt = code_rt

        with open(cand_rt, "rb") as f:
            rt_bin = f.read()

        if rt_bin != ref_bin:
            print("[-] Step 7: Binary mismatch between original and "
                  "roundtrip!\n"
                  f"    Reference length: {len(ref_bin)} B\n"
                  f"    Roundtrip length: {len(rt_bin)} B", flush=True)
            sys.exit(1)
        print(f"[+] Step 7: Round-trip binary matches reference 100% "
              f"byte-for-byte ({len(rt_bin)} B).", flush=True)

        # Step 8: Assert 100% source text round-trip match
        print("[*] Step 8: Asserting 100% exact source text round-trip...",
              flush=True)
        if roundtrip_source != canonical_source:
            diff_lines = 0
            for i, (l1, l2) in enumerate(zip(canonical_source.splitlines(),
                                             roundtrip_source.splitlines())):
                if l1 != l2:
                    if diff_lines < 3:
                        print(f"    Line {i+1} mismatch:\n"
                              f"      orig: {repr(l1)}\n"
                              f"      rt  : {repr(l2)}", flush=True)
                    diff_lines += 1
            print(f"[-] Step 8: Source mismatch across {diff_lines} lines.",
                  flush=True)
            sys.exit(1)
        print("[+] Step 8: Source text matches original 100% identically "
              "across all 3,000 lines.", flush=True)

    finally:
        shutil.rmtree(tmp_dir)

    elapsed = time.time() - start_time
    print(f"[+] All {SUITE_NAME} tests PASSED in {elapsed:.2f}s!",
          flush=True)


if __name__ == "__main__":
    main()
