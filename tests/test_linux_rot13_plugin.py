#!/usr/bin/env python3
"""test_linux_rot13_plugin.py - ROT13.SO functional test for Linux SE ports.

Steps:
  1. Launch SE with a sample text file and ./rot13.so.
  2. Open the Plugin Palette (Ctrl+P) and execute ROT13 (Action 1).
  3. Verify the text is transformed via Caesar cipher ('Hello' -> 'Uryyb').
  4. Execute ROT13 a second time and verify reversible round-trip restoration.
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
SO_PATH = os.path.join(PROJECT_DIR, "plugins", "rot13.so")

SRC = b"Hello World 123\n"
EXPECT_ROT = b"Uryyb Jbeyq 123\n"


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


def run_session(temp_dir, path, keys_before_save):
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
    captured = b""
    for key in keys_before_save:
        os.write(master, key)
        time.sleep(0.25)
        captured += drain(master, 0.3)
    os.write(master, b"\x13")
    time.sleep(0.4)
    captured += drain(master, 0.3)
    os.write(master, b"\r")
    time.sleep(0.4)
    captured += drain(master, 0.3)
    os.write(master, b"y")
    time.sleep(0.4)
    captured += drain(master, 0.3)
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    os.close(master)
    return captured


def main():
    start = time.time()
    temp_dir = tempfile.mkdtemp()
    try:
        print("[*] Step 1: Preparing source file and ./rot13.so...",
              flush=True)
        shutil.copy(SO_PATH, os.path.join(temp_dir, "rot13.so"))
        wc_path = os.path.join(PROJECT_DIR, "plugins", "wordcnt.so")
        if os.path.exists(wc_path):
            shutil.copy(wc_path, os.path.join(temp_dir, "wordcnt.so"))
        with open(os.path.join(temp_dir, "PLUGIN.CFG"), "w") as f:
            f.write("SLOT0=wordcnt.so\nSLOT1=rot13.so\n")
        path = os.path.join(temp_dir, "test.txt")
        with open(path, "wb") as f:
            f.write(SRC)
        print("[+] Step 1: Fixture prepared.", flush=True)

        print("[*] Step 2: Executing ROT13 via Plugin Palette (Ctrl+P -> 1)...",
              flush=True)
        # Ctrl+P, Down Arrow to item 1 (ROT13), Enter
        cap = run_session(temp_dir, path, [b"\x10", b"\x1b[B", b"\r"])
        with open(path, "rb") as f:
            data = f.read()
        if data != EXPECT_ROT:
            print(f"[-] Step 2: Unexpected ROT13 output. Buffer: {data!r} "
                  f"Screen: {cap[-300:]!r}", flush=True)
            return 1
        print("[+] Step 2: Text transformed via rot13.so.", flush=True)

        print("[*] Step 3: Executing ROT13 second time (round-trip)...",
              flush=True)
        cap = run_session(temp_dir, path, [b"\x10", b"\x1b[B", b"\r"])
        with open(path, "rb") as f:
            data = f.read()
        if data != SRC:
            print(f"[-] Step 3: Reversible round-trip failed. Buffer: {data!r} "
                  f"Screen: {cap[-300:]!r}", flush=True)
            return 1
        print("[+] Step 3: Reversible round-trip restored original text.",
              flush=True)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    print(f"[+] All Linux ROT13 plugin tests PASSED in "
          f"{time.time() - start:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
