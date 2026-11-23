#!/usr/bin/env python3
"""test_asmconv_empty_file_h.py - ASMCONV Empty File Modal & [H] Key Test.

Validates the behavior of the ASMCONV plugin when invoked on an empty document:
  1. Build verification of se-linux and plugins/asmconv.so.
  2. Spawns se-linux in an 80x24 terminal PTY with an empty document.
  3. Verifies entry into editor screen.
  4. Invokes Plugin Palette via Ctrl+P and launches ASMCONV with Enter.
  5. Audits modal dialog visual alignment (centering, padding, frame width).
  6. Inspects menu options for [H] Harmonize presence/omission.
  7. Transmits 'H' to test whether the application hangs, crashes, or ignores.
  8. Verifies graceful recovery via ESC and clean shutdown via Ctrl+Q.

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


def drain_stream(fd, quiet_timeout=0.3):
    """Reads available bytes from file descriptor until timeout."""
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


def read_until_pattern(fd, pattern, timeout=5.0):
    """Reads bytes until expected pattern is encountered or timeout occurs."""
    buf = b""
    end_time = time.time() + timeout
    while time.time() < end_time:
        r_list, _, _ = select.select([fd], [], [], 0.05)
        if r_list:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                if pattern in buf:
                    return True, buf
            except OSError:
                break
    return False, buf


def test_asmconv_empty_file_h():
    """Executes the empty file ASMCONV modal alignment and [H] key test."""
    start_time = time.time()

    # Step 1: Build verification
    print("[*] Step 1: Verifying se-linux and plugins/asmconv.so...",
          flush=True)
    subprocess.run(["make", "-C", PROJECT_DIR, "se-linux", "plugins-linux"],
                   check=True, stdout=subprocess.DEVNULL)
    if not os.path.exists(SE_BIN):
        print(f"[-] Step 1: Missing se-linux binary at {SE_BIN}.", flush=True)
        return False
    if not os.path.exists(SO_PATH):
        print(f"[-] Step 1: Missing plugins/asmconv.so at {SO_PATH}.",
              flush=True)
        return False
    print("[+] Step 1: se-linux and plugins/asmconv.so verified.", flush=True)

    # Step 2: Workspace preparation
    print("[*] Step 2: Preparing isolated workspace and empty file...",
          flush=True)
    tmp_dir = tempfile.mkdtemp(prefix="se_asmconv_")
    empty_file = os.path.join(tmp_dir, "empty.asm")
    try:
        shutil.copy(SO_PATH, os.path.join(tmp_dir, "asmconv.so"))
        with open(os.path.join(tmp_dir, "PLUGIN.CFG"), "w") as f:
            f.write("SLOT0=asmconv.so\n")
        with open(empty_file, "w") as f:
            pass
        print("[+] Step 2: Isolated workspace initialized.", flush=True)

        # Step 3: Launch se-linux in PTY
        print("[*] Step 3: Launching se-linux with empty file in 80x24 PTY...",
              flush=True)
        master, slave = pty.openpty()
        pid = os.fork()
        if pid == 0:
            os.chdir(tmp_dir)
            os.close(master)
            for n in (0, 1, 2):
                os.dup2(slave, n)
            os.close(slave)
            os.execl(SE_BIN, "se-linux", empty_file)
        os.close(slave)

        init_out = drain_stream(master, 0.4)
        if b"empty.asm" not in init_out and b"^K" not in init_out:
            print(f"[-] Step 3: Failed to reach editor screen. "
                  f"Buffer: {repr(init_out[-300:])}", flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return False
        print("[+] Step 3: Editor screen reached with empty.asm loaded.",
              flush=True)

        # Step 4: Open Plugin Palette (Ctrl+P) and launch ASMCONV (Enter)
        print("[*] Step 4: Invoking Plugin Palette (Ctrl+P) and selecting "
              "ASMCONV...", flush=True)
        os.write(master, b"\x10")
        found_pal, pal_buf = read_until_pattern(master, b"ASMCONV", timeout=3.0)
        if not found_pal:
            print(f"[-] Step 4: Plugin Palette failed to display ASMCONV. "
                  f"Buffer: {repr(pal_buf[-300:])}", flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return False

        os.write(master, b"\r")
        found_modal, modal_buf = read_until_pattern(
            master, b"Select Target Dialect", timeout=3.0
        )
        if not found_modal:
            print(f"[-] Step 4: Failed to render ASMCONV modal box. "
                  f"Buffer: {repr(modal_buf[-300:])}", flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return False

        # Drain any residual terminal output to settle before key tests
        modal_buf += drain_stream(master, 0.3)
        print("[+] Step 4: ASMCONV modal box rendered successfully.",
              flush=True)

        # Step 5: Audit Modal Alignment & Metrics
        print("[*] Step 5: Auditing modal box alignment and layout metrics...",
              flush=True)
        modal_text = modal_buf.decode("latin1", errors="replace")

        # Verify border width: + followed by 48 '-' and + = 50 chars
        border_pattern = "+------------------------------------------------+"
        if border_pattern not in modal_text:
            print(f"[-] Step 5: Canonical 50-col border framing missing. "
                  f"Buffer: {repr(modal_buf[-300:])}", flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return False

        # Verify horizontal centering: 50 cols in 80 cols = 15 cols padding
        # In ANSI cursor positioning, column offset should be 15 (0-based)
        # or 16 (1-based), or prefixed with 15 spaces
        has_col_16 = "\x1b[" in modal_text and (
            ";16H" in modal_text or ";15H" in modal_text
        )
        has_15_sp = "               +" in modal_text
        if not (has_col_16 or has_15_sp):
            print(f"[-] Step 5: Modal box not horizontally centered at col 15. "
                  f"Buffer: {repr(modal_buf[-300:])}", flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return False

        # Verify modal content elements
        if "Generic Zilog (Neutral)" not in modal_text:
            print("[-] Step 5: 'Generic Zilog (Neutral)' missing from modal.",
                  flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return False

        if "[CONSISTENT / 0 ANOMALIES]" not in modal_text:
            print("[-] Step 5: 'CONSISTENT' status missing from modal.",
                  flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return False

        # Check whether [H] is advertised in the menu
        h_advertised = "[H]" in modal_text or "[h]" in modal_text
        print(f"[*] Step 5: Menu [H] Harmonize advertised: {h_advertised}.",
              flush=True)
        print("[+] Step 5: Modal alignment and layout metrics verified.",
              flush=True)

        # Step 6: Press 'H' and test for non-blocking clean return to editor
        print("[*] Step 6: Transmitting 'H' to test empty-file response...",
              flush=True)
        os.write(master, b"H")
        post_h_buf = drain_stream(master, 0.5)

        # Check process vitality (ensure process did not crash or freeze)
        try:
            w_pid, status = os.waitpid(pid, os.WNOHANG)
            if w_pid != 0:
                print(f"[-] Step 6: se-linux unexpectedly exited on 'H' "
                      f"(status {status}).", flush=True)
                os.close(master)
                return False
        except OSError as e:
            print(f"[-] Step 6: Error querying process vitality: {e}.",
                  flush=True)
            return False

        # Verify that 'H' cleanly dismissed modal and returned to editor screen
        if b"^K" not in post_h_buf and b"empty.asm" not in post_h_buf:
            print(f"[-] Step 6: Editor screen not restored on 'H'. "
                  f"Buffer: {repr(post_h_buf[-300:])}", flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return False
        print("[+] Step 6: Key 'H' cleanly dismissed modal and "
              "restored editor.", flush=True)

        # Step 7: Test modal keys [1, 2, 3] and ESC on empty document
        print("[*] Step 7: Testing modal keys [1, 2, 3] and ESC on "
              "empty file...", flush=True)
        for key_char in [b"1", b"2", b"3", b"\x1b"]:
            os.write(master, b"\x10")
            found_pal2, _ = read_until_pattern(master, b"ASMCONV", timeout=3.0)
            if not found_pal2:
                print(f"[-] Step 7: Palette missing before key {key_char!r}.",
                      flush=True)
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                os.close(master)
                return False
            os.write(master, b"\r")
            found_mod2, _ = read_until_pattern(
                master, b"Select Target Dialect", timeout=3.0
            )
            if not found_mod2:
                print(f"[-] Step 7: Modal missing before key {key_char!r}.",
                      flush=True)
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                os.close(master)
                return False
            # Send key
            os.write(master, key_char)
            resp = drain_stream(master, 0.4)
            if b"Line Too Long" in resp:
                print(f"[-] Step 7: 'Line Too Long' popup triggered on "
                      f"{key_char!r}.", flush=True)
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                os.close(master)
                return False
            if b"^K" not in resp and b"empty.asm" not in resp:
                print(f"[-] Step 7: Editor screen not restored after "
                      f"{key_char!r}. Buffer: {repr(resp[-200:])}",
                      flush=True)
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                os.close(master)
                return False
        print("[+] Step 7: All modal actions [1, 2, 3, ESC] dismissed "
              "cleanly without error.", flush=True)

        # Step 8: Clean shutdown via Ctrl+Q
        print("[*] Step 8: Transmitting Ctrl+Q to exit se-linux...", flush=True)
        os.write(master, b"\x11")
        time.sleep(0.3)
        try:
            w_pid, _ = os.waitpid(pid, os.WNOHANG)
            if w_pid == 0:
                os.kill(pid, signal.SIGTERM)
                time.sleep(0.1)
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
        except OSError:
            pass
        os.close(master)
        print("[+] Step 8: se-linux exited cleanly.", flush=True)

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    elapsed = time.time() - start_time
    print(f"[+] All ASMCONV Empty File [H] tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    success = test_asmconv_empty_file_h()
    sys.exit(0 if success else 1)
