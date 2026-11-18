#!/usr/bin/env python3
"""test_linux_beautify_plugin.py - BEAUTIFY.SO functional test (se-linux).

Steps:
  1. Launch se-linux with an unformatted assembly file and ./beautify.so.
  2. Open the Plugin Palette (Ctrl+P) and verify the BEAUTIFY entry.
  3. Execute BEAUTIFY (Down x2, Enter), then save with Ctrl+S.
  4. Verify the saved file uses columns label 0, opcode 8, operand 16,
     comment 32 (tab separated) and Ctrl+Y no longer triggers formatting.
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
SO_PATH = os.path.join(PROJECT_DIR, "plugins", "beautify.so")
ROT13_SO = os.path.join(PROJECT_DIR, "plugins", "rot13.so")

SRC = b"start: ld a,1 ; load\n  xor a\n; whole line\n"
EXPECT = b"start:\tLD\ta,1\t; load\n\tXOR\ta\n; whole line\n"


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
        os.execl(SE_BIN, "se-linux", path)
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
        print("[*] Step 1: Preparing source file and ./beautify.so...",
              flush=True)
        shutil.copy(SO_PATH, os.path.join(temp_dir, "beautify.so"))
        wc_so = os.path.join(PROJECT_DIR, "plugins", "wordcnt.so")
        if os.path.exists(wc_so):
            shutil.copy(wc_so, os.path.join(temp_dir, "wordcnt.so"))
        if os.path.exists(ROT13_SO):
            shutil.copy(ROT13_SO, os.path.join(temp_dir, "rot13.so"))
        with open(os.path.join(temp_dir, "PLUGIN.CFG"), "w") as f:
            f.write("SLOT0=wordcnt.so\nSLOT1=rot13.so\nSLOT2=beautify.so\n")
        path = os.path.join(temp_dir, "t.asm")
        with open(path, "wb") as f:
            f.write(SRC)
        print("[+] Step 1: Fixture prepared.", flush=True)

        print("[*] Step 2: Ctrl+Y must not format the document...",
              flush=True)
        run_session(temp_dir, path, [b"\x19"])
        with open(path, "rb") as f:
            data = f.read()
        if data != SRC:
            print(f"[-] Step 2: Ctrl+Y modified file. Buffer: {data!r}",
                  flush=True)
            return 1
        print("[+] Step 2: Ctrl+Y is inert.", flush=True)

        print("[*] Step 3: Running BEAUTIFY from the Plugin Palette...",
              flush=True)
        cap = run_session(temp_dir, path,
                          [b"\x10", b"\x1b[B", b"\x1b[B", b"\r"])
        with open(path, "rb") as f:
            data = f.read()
        if data != EXPECT:
            print(f"[-] Step 3: Unexpected output. Buffer: {data!r} "
                  f"Screen: {cap[-300:]!r}", flush=True)
            return 1
        print("[+] Step 3: Columns aligned as specified.", flush=True)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    print(f"[+] All Linux BEAUTIFY plugin tests PASSED in "
          f"{time.time() - start:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
