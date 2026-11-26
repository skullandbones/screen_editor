#!/usr/bin/env python3
"""test_asmconv_plugin.py - ASMCONV Plugin Spec Conformance Test Suite.

Validates the ASMCONV plugin (both plugins/asmconv.so and ASMCONV.PRL):
  1. Build verification of se-linux, asmconv.so, and ASMCONV.PRL.
  2. Standalone C test runner verifying tokenizer, scoring, and anomalies.
  3. Interactive execution in se-linux: Plugin Palette (Ctrl+P) and modal UI.
  4. Empty and neutral document detection (Generic Zilog, 0 anomalies).
  5. Whole-file batch harmonization ([H]) converting mixed tokens to M80.
  6. Interactive step-through resolver ([S]) with live [Tab] flip/toggle.
  7. Batch dialect conversion to z88dk-z80asm ([1]..[3]).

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
PRL_PATH = os.path.join(PROJECT_DIR, "plugins", "ASMCONV.PRL")


def drain(fd, wait=0.3):
    out = b""
    end = time.time() + wait
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                out += chunk
            except OSError:
                break
    return out


def run_session(temp_dir, path, key_sequence):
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
    captured = drain(master, 0.4)

    for keys in key_sequence:
        os.write(master, keys)
        time.sleep(0.2)
        captured += drain(master, 0.3)

    try:
        os.kill(pid, signal.SIGTERM)
        time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    os.waitpid(pid, 0)
    os.close(master)
    return captured


def main():
    start_time = time.time()

    # Step 1: Build verification
    print("[*] Step 1: Verifying se-linux, asmconv.so, and ASMCONV.PRL...",
          flush=True)
    subprocess.run(["make", "-C", PROJECT_DIR, "se-linux", "plugins-linux"],
                   check=True, stdout=subprocess.DEVNULL)
    if not os.path.exists(SE_BIN):
        print("[-] Step 1: se-linux binary missing.", flush=True)
        sys.exit(1)
    if not os.path.exists(SO_PATH):
        print("[-] Step 1: plugins/asmconv.so missing.", flush=True)
        sys.exit(1)
    if not os.path.exists(PRL_PATH):
        print("[-] Step 1: plugins/ASMCONV.PRL missing.", flush=True)
        sys.exit(1)
    print("[+] Step 1: Build artifacts verified successfully.", flush=True)

    # Step 2: Standalone C engine validation
    print("[*] Step 2: Compiling and executing standalone C test runner...",
          flush=True)
    scratch_dir = os.path.join(PROJECT_DIR, "scratch")
    runner_src = os.path.join(scratch_dir, "test_phase1_runner.c")
    runner_bin = os.path.join(scratch_dir, "test_phase1_runner")
    c_files = [
        os.path.join(PROJECT_DIR, "plugins", "asmconv", "asm_tokenizer.c"),
        os.path.join(PROJECT_DIR, "plugins", "asmconv", "dialect_scanner.c"),
        os.path.join(PROJECT_DIR, "plugins", "asmconv", "anomaly_checker.c"),
        os.path.join(PROJECT_DIR, "plugins", "asmconv", "dialect_conv.c"),
        runner_src
    ]
    cmd = ["gcc", "-Wall", "-Wextra", "-Werror",
           f"-I{os.path.join(PROJECT_DIR, 'plugins', 'asmconv')}",
           f"-I{os.path.join(PROJECT_DIR, 'src', 'include')}",
           *c_files, "-o", runner_bin]
    subprocess.run(cmd, check=True)
    res = subprocess.run([runner_bin], capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[-] Step 2: Standalone runner failed. Output: {res.stderr}",
              flush=True)
        sys.exit(1)
    print("[+] Step 2: Tokenizer, scanner, and anomaly engine verified.",
          flush=True)

    # Step 3: Interactive execution in se-linux (Palette & Dialog UI)
    print("[*] Step 3: Launching se-linux and testing Plugin Palette...",
          flush=True)
    tmp_dir = tempfile.mkdtemp()
    try:
        shutil.copy(SO_PATH, os.path.join(tmp_dir, "asmconv.so"))
        with open(os.path.join(tmp_dir, "PLUGIN.CFG"), "w") as f:
            f.write("SLOT0=asmconv.so\n")

        test_file = os.path.join(tmp_dir, "test.asm")
        sample_asm = (
            "START:  LD      HL, 0100H       ; M80 style\n"
            "        DB      10H, 20H\n"
            "        DEFB    30H             ; Incompatible directive\n"
            "        LD      DE, 0x1200      ; Incompatible radix\n"
        )
        with open(test_file, "w") as f:
            f.write(sample_asm)

        # Open Ctrl+P, select ASMCONV (Enter), press Down Arrow, then ESC
        cap = run_session(tmp_dir, test_file, [
            b"\x10",        # Ctrl+P (Plugin Palette)
            b"\r",          # Enter (Execute ASMCONV)
            b"\x1b[B",      # Down Arrow key on modal (must NOT exit or corrupt)
            b"\x1b",        # ESC (Cancel modal)
            b"\x13",        # Ctrl+S (Save file)
            b"\r",          # Enter (Confirm filename)
            b"y",           # Confirm overwrite
            b"\x11",        # Ctrl+Q (Quit SE)
        ])
        if b"CONVERT ASSEMBLER DIALECT" not in cap:
            print(f"[-] Step 3: Modal not rendered. Buffer: {repr(cap[-300:])}",
                  flush=True)
            sys.exit(1)
        if b"Microsoft M80" not in cap:
            print(f"[-] Step 3: Detection missing. Buffer: {repr(cap[-300:])}",
                  flush=True)
            sys.exit(1)

        # Verify file was not corrupted with escape sequence leakage ("[B")
        with open(test_file, "r") as f:
            post_arrow_src = f.read()
        if post_arrow_src != sample_asm:
            print(f"[-] Step 3: File corrupted after Down Arrow on modal: "
                  f"{repr(post_arrow_src)}", flush=True)
            sys.exit(1)
        print("[+] Step 3: Palette opened, Down Arrow handled without "
              "leakage, and ASMCONV modal rendered.", flush=True)

        # Step 4: Testing empty and neutral file detection
        print("[*] Step 4: Testing empty and neutral document detection...",
              flush=True)
        empty_file = os.path.join(tmp_dir, "empty.asm")
        with open(empty_file, "w") as f:
            f.write("\n")

        cap = run_session(tmp_dir, empty_file, [
            b"\x10",        # Ctrl+P
            b"\r",          # Execute ASMCONV
            b"\x1b",        # ESC
            b"\x11",        # Ctrl+Q
        ])
        if b"87%" in cap:
            print("[-] Step 4: Hardcoded 87% detected in empty file.",
                  flush=True)
            sys.exit(1)
        if b"Generic Zilog" not in cap:
            print(f"[-] Step 4: Neutral dialect missing. Buffer: "
                  f"{repr(cap[-300:])}", flush=True)
            sys.exit(1)
        if b"0 ANOMALIES" not in cap:
            print("[-] Step 4: Expected 0 anomalies on empty file.",
                  flush=True)
            sys.exit(1)

        neutral_file = os.path.join(tmp_dir, "neutral.asm")
        with open(neutral_file, "w") as f:
            f.write("START:  NOP\n        RET\n")

        cap = run_session(tmp_dir, neutral_file, [
            b"\x10",        # Ctrl+P
            b"\r",          # Execute ASMCONV
            b"\x1b",        # ESC
            b"\x11",        # Ctrl+Q
        ])
        if b"87%" in cap or b"Generic Zilog" not in cap:
            print("[-] Step 4: Neutral file detection failed.", flush=True)
            sys.exit(1)
        print("[+] Step 4: Empty and neutral files classified correctly.",
              flush=True)

        # Step 5: Whole-file batch harmonization ([H])
        print("[*] Step 5: Testing whole-file harmonization ([H])...",
              flush=True)
        with open(test_file, "w") as f:
            f.write(sample_asm)

        # Open Ctrl+P, Execute ASMCONV, press 'H', then Ctrl+S, Enter, 'y'
        cap = run_session(tmp_dir, test_file, [
            b"\x10",        # Ctrl+P
            b"\r",          # Execute ASMCONV
            b"H",           # Harmonize all anomalies
            b"\r",          # Clear completion modal
            b"\x1b",        # Exit dialect main modal
            b"\x13",        # Ctrl+S (Save)
            b"\r",          # Confirm filename
            b"y",           # Confirm overwrite
            b"\x11",        # Ctrl+Q
        ])
        with open(test_file, "r") as f:
            saved_content = f.read()

        if "DEFB" in saved_content:
            print("[-] Step 5: Harmonization failed; DEFB still present.",
                  flush=True)
            sys.exit(1)
        if "0x1200" in saved_content:
            print("[-] Step 5: Harmonization failed; 0x1200 still present.",
                  flush=True)
            sys.exit(1)
        if "DB" not in saved_content or "1200H" not in saved_content:
            print(f"[-] Step 5: Unexpected content: {saved_content}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 5: Batch harmonization successfully converted to M80.",
              flush=True)

        # Step 6: Interactive step-through resolver ([S]) with [Tab] flip
        print("[*] Step 6: Testing step-through resolver ([S]) and toggle...",
              flush=True)
        with open(test_file, "w") as f:
            f.write(sample_asm)

        # Open Ctrl+P, Execute ASMCONV, press 'S', toggle [Tab], accept Enter
        cap = run_session(tmp_dir, test_file, [
            b"\x10",        # Ctrl+P
            b"\r",          # Execute ASMCONV
            b"S",           # Step-through resolver
            b"\t",          # [Tab] Flip to [ORIGINAL LINE]
            b"\t",          # [Tab] Flip to [PROPOSED FIX]
            b"\r",          # Enter (Accept first anomaly)
            b"a",           # 'A' (Accept all remaining)
            b"\x1b",        # ESC (Exit dialect main modal)
            b"\x13",        # Ctrl+S
            b"\r",
            b"y",
            b"\x11",
        ])
        if b"RESOLVE DIALECT ANOMALY" not in cap:
            print("[-] Step 6: Step-through dialog not displayed.", flush=True)
            sys.exit(1)
        with open(test_file, "r") as f:
            saved_content = f.read()
        if "DEFB" in saved_content or "0x1200" in saved_content:
            print("[-] Step 6: Step-through resolver did not apply fixes.",
                  flush=True)
            sys.exit(1)
        print("[+] Step 6: Step-through resolver with [Tab] toggle passed.",
              flush=True)

        # Step 7: Full dialect conversion to z88dk ([1])
        print("[*] Step 7: Testing dialect conversion to z88dk-z80asm...",
              flush=True)
        pure_m80 = (
            "START:  LD      HL, 0100H\n"
            "        DB      10H, 20H\n"
            "        DW      0ABCDH\n"
        )
        with open(test_file, "w") as f:
            f.write(pure_m80)

        # Open Ctrl+P, Execute ASMCONV, press '1' (convert to z88dk)
        cap = run_session(tmp_dir, test_file, [
            b"\x10",        # Ctrl+P
            b"\r",          # Execute ASMCONV
            b"1",           # Option [1]: Convert to z88dk-z80asm
            b"\r",          # Clear completion modal
            b"\x1b",        # Exit dialect main modal
            b"\x13",        # Ctrl+S
            b"\r",
            b"y",
            b"\x11",
        ])
        if b"Conversion Complete" not in cap:
            print("[-] Step 7: Conversion Complete modal missing.", flush=True)
            sys.exit(1)
        if b"* |  80x24" not in cap and b"* |" not in cap:
            print("[-] Step 7: Modified indicator (*) missing from status bar.",
                  flush=True)
            sys.exit(1)
        with open(test_file, "r") as f:
            saved_content = f.read()
        if "DEFB" not in saved_content or "0x0100" not in saved_content:
            print(f"[-] Step 7: Conversion to z88dk failed: {saved_content}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 7: Full dialect conversion to z88dk passed.",
              flush=True)

    finally:
        shutil.rmtree(tmp_dir)

    elapsed = time.time() - start_time
    print(f"[+] All ASMCONV Plugin tests PASSED in {elapsed:.2f}s!",
          flush=True)


if __name__ == "__main__":
    main()
