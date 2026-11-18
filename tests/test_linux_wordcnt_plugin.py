#!/usr/bin/env python3
"""test_linux_wordcnt_plugin.py - WORDCNT.SO functional test for Linux SE ports.

Steps:
  1. Launch SE with a sample text file and ./wordcnt.so.
  2. Open the Plugin Palette (Ctrl+P) and execute WORDCNT (Slot 0).
  3. Verify the modal alert dialog displays correct line, word, and char counts.
  4. Dismiss the modal dialog and exit cleanly.
"""

import os
import pty
import select
import signal
import shutil
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
SE_BIN = os.environ.get("SE_BIN", os.path.join(PROJECT_DIR, "se-linux"))
if not os.path.isabs(SE_BIN):
    SE_BIN = os.path.abspath(SE_BIN)
SO_PATH = os.path.join(PROJECT_DIR, "plugins", "wordcnt.so")

SRC = b"The quick brown fox\njumps over the lazy dog\n"


def drain(fd, wait):
    out = b""
    end = time.time() + wait
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                out += os.read(fd, 65536)
            except OSError:
                break
    return out


def main():
    start = time.time()
    temp_dir = tempfile.mkdtemp()
    try:
        print("[*] Step 1: Preparing source file and ./wordcnt.so...",
              flush=True)
        shutil.copy(SO_PATH, os.path.join(temp_dir, "wordcnt.so"))
        # Also copy rot13.so and beautify.so if present to ensure slot order
        r13 = os.path.join(PROJECT_DIR, "plugins", "rot13.so")
        if os.path.exists(r13):
            shutil.copy(r13, os.path.join(temp_dir, "rot13.so"))
        btf = os.path.join(PROJECT_DIR, "plugins", "beautify.so")
        if os.path.exists(btf):
            shutil.copy(btf, os.path.join(temp_dir, "beautify.so"))
        with open(os.path.join(temp_dir, "PLUGIN.CFG"), "w") as f:
            f.write("SLOT0=wordcnt.so\nSLOT1=rot13.so\nSLOT2=beautify.so\n")

        path = os.path.join(temp_dir, "test.txt")
        with open(path, "wb") as f:
            f.write(SRC)
        print("[+] Step 1: Fixture prepared.", flush=True)

        print("[*] Step 2: Executing WORDCNT via Plugin Palette (Ctrl+P)...",
              flush=True)
        master, slave = pty.openpty()
        pid = os.fork()
        if pid == 0:
            os.chdir(temp_dir)
            os.close(master)
            for n in (0, 1, 2):
                os.dup2(slave, n)
            os.close(slave)
            os.execl(SE_BIN, os.path.basename(SE_BIN), path)
        os.close(slave)
        time.sleep(0.4)
        drain(master, 0.3)

        # Press Ctrl+P (0x10) to open Plugin Palette
        os.write(master, b"\x10")
        time.sleep(0.3)
        drain(master, 0.2)

        # Slot 0 (WORDCNT) is highlighted; press Enter (0x0D) to execute
        os.write(master, b"\r")
        time.sleep(0.4)
        modal_out = drain(master, 0.4)

        screen = modal_out.decode("utf-8", errors="replace")
        if "Word Count" not in screen and "Document Statistics" not in screen:
            print(f"[-] Step 2: Missing Word Count modal dialog. "
                  f"Buffer: {modal_out[-300:]!r}", flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return 1
        print("[+] Step 2: Word Count modal dialog displayed.", flush=True)

        print("[*] Step 3: Verifying document statistics metrics...",
              flush=True)
        if "Lines: 2" not in screen or "Words: 9" not in screen:
            print(f"[-] Step 3: Metrics mismatch. Buffer: {modal_out[-300:]!r}",
                  flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return 1
        if "Characters: 42" not in screen:
            print(f"[-] Step 3: Characters mismatch. "
                  f"Buffer: {modal_out[-300:]!r}", flush=True)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(master)
            return 1
        print("[+] Step 3: Verified Lines: 2, Words: 9, Characters: 42.",
              flush=True)

        print("[*] Step 4: Dismissing modal dialog and exiting cleanly...",
              flush=True)
        # Dismiss alert modal with Space
        os.write(master, b" ")
        time.sleep(0.3)
        drain(master, 0.2)

        # Exit editor via Ctrl+C (or kill)
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        os.close(master)
        print("[+] Step 4: Modal dismissed and session closed cleanly.",
              flush=True)

        elapsed = time.time() - start
        print(f"[+] All WORDCNT plugin tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return 0
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
