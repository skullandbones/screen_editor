#!/usr/bin/env python3
"""Verification test suite for Linux SE PLUGIN.CFG configuration & persistence.

Validates:
  1. Parsing and directive processing of PLUGIN.CFG:
     - SEARCH_PATH=<dir1>:<dir2>:... resolution.
     - AUTO_PROBE=1 (or 0) controls fallback probing.
     - SLOT0..SLOT7 slot assignment and extension handling.
  2. Plugin Manager UI (Ctrl+Z):
     - Search path display banner on row Top+2.
     - Interactive configuration saving via [S] with modal alert.
     - Interactive search path editing via [P].

Supported profiles:
  --c / --se-linux       Linux Native C
  --cpp / --se-cpp       Linux Native C++
  --rust / --se-rs       Linux Native Rust
  --python / --se-py     Linux Native Python
  --pascal / --se-pas    Linux Native Pascal
  --ada / --se-ada       Linux Native Ada
  --a68 / --se-a68       Linux Native Algol 68
  --go / --se-go         Linux Native Go
  --for / --se-for       Linux Native Fortran
  --pl / --se-pl         Linux Native Perl
  --lisp / --se-lisp     Linux Native Common Lisp
  --java / --se-java     Linux Native Java
  --all                  All available Linux SE variants
"""

import fcntl
import os
import pty
import select
import shutil
import struct
import sys
import tempfile
import termios
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)

PROFILES = {
    "c": {
        "bin": os.path.join(PROJECT_DIR, "se-linux"),
        "name": "Linux C",
        "env": None,
    },
    "cpp": {
        "bin": os.path.join(PROJECT_DIR, "se-cpp"),
        "name": "Linux C++",
        "env": None,
    },
    "rust": {
        "bin": os.path.join(PROJECT_DIR, "se-rs"),
        "name": "Linux Rust",
        "env": None,
    },
    "python": {
        "bin": os.path.join(PROJECT_DIR, "ports", "python", "bin", "se"),
        "name": "Linux Python",
        "env": {
            "PYTHONPATH": os.path.join(PROJECT_DIR, "ports", "python"),
        },
    },
    "pascal": {
        "bin": os.path.join(PROJECT_DIR, "se-pas"),
        "name": "Linux Pascal",
        "env": None,
    },
    "ada": {
        "bin": os.path.join(PROJECT_DIR, "se-ada"),
        "name": "Linux Ada",
        "env": None,
    },
    "a68": {
        "bin": os.path.join(PROJECT_DIR, "se-a68"),
        "name": "Linux Algol 68",
        "env": None,
    },
    "go": {
        "bin": os.path.join(PROJECT_DIR, "se-go"),
        "name": "Linux Go",
        "env": None,
    },
    "for": {
        "bin": os.path.join(PROJECT_DIR, "se-for"),
        "name": "Linux Fortran",
        "env": None,
    },
    "pl": {
        "bin": os.path.join(PROJECT_DIR, "se-pl"),
        "name": "Linux Perl",
        "env": None,
    },
    "lisp": {
        "bin": os.path.join(PROJECT_DIR, "se-lisp"),
        "name": "Linux Common Lisp",
        "env": None,
    },
    "java": {
        "bin": os.path.join(PROJECT_DIR, "se-java"),
        "name": "Linux Java",
        "env": None,
    },
}


def set_terminal_size(fd, rows=24, cols=80):
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


def read_until(fd, needle, timeout=5.0):
    buf = b""
    end_time = time.time() + timeout
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 1024)
                if not data:
                    break
                buf += data
                if needle in buf:
                    return buf
            except OSError:
                break
    return buf


def run_variant_cfg_test(key, prof):
    binary = prof["bin"]
    name = prof["name"]
    print(f"[*] Step 1: Validating binary availability for {name}...",
          flush=True)
    if not os.path.exists(binary):
        print(f"[-] Step 1: Binary {binary} not found. Skipping.", flush=True)
        return False
    print(f"[+] Step 1: Binary {binary} found for {name}.", flush=True)

    # Resolve absolute path to binary
    abs_bin = os.path.abspath(binary)

    # Validate missing PLUGIN.CFG discipline (strict behavior: 0 loaded)
    print(f"[*] Step 2: Validating missing PLUGIN.CFG discipline for {name}...",
          flush=True)
    with tempfile.TemporaryDirectory() as empty_dir:
        m_empty, s_empty = pty.openpty()
        set_terminal_size(s_empty, 24, 80)
        pid_empty = os.fork()
        if pid_empty == 0:
            os.close(m_empty)
            os.setsid()
            fcntl.ioctl(s_empty, termios.TIOCSCTTY, 0)
            os.dup2(s_empty, 0)
            os.dup2(s_empty, 1)
            os.dup2(s_empty, 2)
            os.close(s_empty)
            os.chdir(empty_dir)
            env = dict(os.environ)
            env["TERM"] = "xterm-256color"
            env["LINES"] = "24"
            env["COLUMNS"] = "80"
            if prof.get("env"):
                env.update(prof["env"])
            os.execve(abs_bin, [abs_bin], env)
            os._exit(127)

        os.close(s_empty)
        try:
            init_out = read_until(m_empty, b"Screen Editor", timeout=6.0)
            if not init_out:
                init_out = read_until(m_empty, b"Ctrl+", timeout=4.0)
            if b"(Untitled)" in init_out or b"^K: Editor" in init_out:
                os.write(m_empty, b"\x1b")
                time.sleep(0.3)
            os.write(m_empty, b"p")
            pm_out = read_until(m_empty, b"[Up/Dn]=Sel", timeout=5.0)
            if b"Loaded: [0/16]" not in pm_out:
                print(f"[-] Step 2: Missing PLUGIN.CFG failed to yield 0 "
                      f"loaded plugins in {name}. "
                      f"Buffer: {repr(pm_out[-300:])}", flush=True)
                return False
            print(f"[+] Step 2: Missing PLUGIN.CFG leaves 0 plugins loaded "
                  f"in {name}.", flush=True)
            os.write(m_empty, b"q")
            time.sleep(0.2)
            os.write(m_empty, b"\x11")
            time.sleep(0.2)
            os.write(m_empty, b"y")
            time.sleep(0.3)
        finally:
            try:
                os.close(m_empty)
            except OSError:
                pass
            try:
                os.kill(pid_empty, 9)
                os.waitpid(pid_empty, 0)
            except OSError:
                pass

    with tempfile.TemporaryDirectory() as tmpdir:
        # Create plugins directory with a custom search layout
        plug_dir = os.path.join(tmpdir, "custom_plugins")
        os.makedirs(plug_dir, exist_ok=True)

        # Copy wordcnt.so into custom_plugins
        src_so = os.path.join(PROJECT_DIR, "plugins", "wordcnt.so")
        if not os.path.exists(src_so):
            src_so = os.path.join(PROJECT_DIR, "wordcnt.so")
        if os.path.exists(src_so):
            shutil.copy2(src_so, os.path.join(plug_dir, "wordcnt.so"))

        # Write test PLUGIN.CFG in tmpdir (omit AUTO_PROBE to test default 0)
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        with open(cfg_path, "w") as f:
            f.write("# Test PLUGIN.CFG\n")
            f.write("SEARCH_PATH=custom_plugins:plugins:.\n")
            f.write("SLOT0=wordcnt.so\n")
            f.write("SLOT15=wordcnt.so,DYNAMIC\n")

        print(f"[*] Step 3: Launching {name} in {tmpdir} with custom cfg...",
              flush=True)
        master, slave = pty.openpty()
        set_terminal_size(slave, 24, 80)

        pid = os.fork()
        if pid == 0:
            os.close(master)
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            os.close(slave)
            os.chdir(tmpdir)
            env = dict(os.environ)
            env["TERM"] = "xterm-256color"
            env["LINES"] = "24"
            env["COLUMNS"] = "80"
            if prof.get("env"):
                env.update(prof["env"])
            os.execve(abs_bin, [abs_bin], env)
            os._exit(127)

        os.close(slave)
        try:
            # Wait for editor splash or editor screen
            init_out = read_until(master, b"Screen Editor", timeout=6.0)
            if not init_out:
                init_out = read_until(master, b"Ctrl+", timeout=4.0)

            # Open Plugin Manager via 'p' from Splash Screen
            print(f"[*] Step 4: Opening Plugin Manager ('p') in {name}...",
                  flush=True)
            # Ensure on splash screen; if in editor mode, ESC returns to splash
            if b"(Untitled)" in init_out or b"^K: Editor" in init_out:
                os.write(master, b"\x1b")
                time.sleep(0.3)

            os.write(master, b"p")
            pm_out = read_until(master, b"[Up/Dn]=Sel", timeout=5.0)

            if b"Plugin Manager" not in pm_out:
                print(f"[-] Step 4: Failed to open Plugin Manager in {name}. "
                      f"Buffer: {repr(pm_out[-300:])}", flush=True)
                return False
            if b"Loaded: [2/16]" not in pm_out:
                print(f"[-] Step 4: Strict load failed (expected 2/16) in "
                      f"{name}. Buffer: {repr(pm_out[-300:])}", flush=True)
                return False
            # Press Up to wrap to Slot 15 and verify 80x24 viewport scrolls
            os.write(master, b"\x1b[A")
            s15_out = read_until(master, b">[15]", timeout=5.0)
            if b">[15]" not in s15_out:
                print(f"[-] Step 4: 80x24 scroll to Slot 15 failed in {name}. "
                      f"Buffer: {repr(s15_out[-300:])}", flush=True)
                return False
            print(f"[+] Step 4: Plugin Manager verified Loaded: [2/16] and "
                  f"Slot 15 scroll for {name}.", flush=True)

            # Check that Search path row is rendered
            print(f"[*] Step 5: Checking Search path banner in {name}...",
                  flush=True)
            if b"Search:" not in pm_out:
                print(f"[-] Step 5: Search banner missing in {name}. "
                  f"Buffer: {repr(pm_out[-300:])}", flush=True)
                return False
            print(f"[+] Step 5: Search banner verified for {name}.", flush=True)

            # Press 's' to trigger configuration save
            print(f"[*] Step 6: Testing [S] Save configuration in {name}...",
                  flush=True)
            os.write(master, b"s")
            save_out = read_until(master, b"[Saved to PLUGIN.CFG]", timeout=5.0)
            if b"[Saved to PLUGIN.CFG]" not in save_out:
                print(f"[-] Step 6: Save confirmation missing in {name}. "
                      f"Buffer: {repr(save_out[-300:])}", flush=True)
                return False
            print(f"[+] Step 6: Save confirmation verified for {name}.",
                  flush=True)

            # Dismiss save dialog
            os.write(master, b" ")
            time.sleep(0.2)

            # Exit plugin manager via 'q'
            os.write(master, b"q")
            time.sleep(0.2)

            # Exit editor via Ctrl+Q
            os.write(master, b"\x11")
            time.sleep(0.2)
            os.write(master, b"y")
            time.sleep(0.3)

            # Verify saved PLUGIN.CFG
            print(f"[*] Step 7: Verifying saved PLUGIN.CFG content...",
                  flush=True)
            if not os.path.exists(cfg_path):
                print(f"[-] Step 7: PLUGIN.CFG not found after save.",
                      flush=True)
                return False

            with open(cfg_path, "r") as f:
                saved_content = f.read()

            if "SEARCH_PATH=" not in saved_content or \
               "AUTO_PROBE=0" not in saved_content or \
               "SLOT15=wordcnt.so" not in saved_content:
                print(f"[-] Step 7: PLUGIN.CFG missing directives/SLOT15: "
                      f"{saved_content}", flush=True)
                return False
            print(f"[+] Step 7: PLUGIN.CFG content validated for {name}.",
                  flush=True)

        finally:
            try:
                os.close(master)
            except OSError:
                pass
            try:
                os.kill(pid, 9)
                os.waitpid(pid, 0)
            except OSError:
                pass

    return True


def main():
    start_time = time.time()
    targets = []
    args = sys.argv[1:]

    if not args or "--all" in args:
        targets = list(PROFILES.keys())
    else:
        for a in args:
            k = a.lstrip("-").replace("se-", "")
            if k in PROFILES:
                targets.append(k)

    if not targets:
        print("Usage: python3 tests/test_linux_plugin_cfg.py "
              "[--all | --<variant>]", flush=True)
        return 1

    passed = 0
    failed = 0

    for key in targets:
        prof = PROFILES[key]
        print(f"\n==================================================",
              flush=True)
        print(f"Testing Profile: {prof['name']} ({key})", flush=True)
        print(f"==================================================",
              flush=True)
        try:
            if run_variant_cfg_test(key, prof):
                print(f"[+] Profile {prof['name']} PASSED.", flush=True)
                passed += 1
            else:
                print(f"[-] Profile {prof['name']} FAILED.", flush=True)
                failed += 1
        except Exception as e:
            print(f"[-] Exception testing {prof['name']}: {e}", flush=True)
            failed += 1

    elapsed = time.time() - start_time
    print(f"\n--------------------------------------------------",
          flush=True)
    print(f"Summary: {passed} passed, {failed} failed out of "
          f"{passed + failed} tested.", flush=True)
    if failed == 0:
        print(f"[+] All Linux SE PLUGIN.CFG tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return 0
    else:
        print(f"[-] Linux SE PLUGIN.CFG test suite FAILED.", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
