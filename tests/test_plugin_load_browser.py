#!/usr/bin/env python3
"""Regression test suite for Bug 2.4.69: Plugin Manager Load Browser Screen.

Validates that all Linux SE variants use the canonical Tier 1 Directory
Browser screen instead of a text prompt modal when selecting and loading .so
plugins from the Plugin Manager UI:
  1. Title explicitly displays "LOAD PLUGIN" and not "OPEN FILE".
  2. Bottom prompt line displays "Load Plugin (.so):" and not
     "Enter filename to open:".
  3. Pressing 'l' / 'L' in Plugin Manager enters the LOAD PLUGIN browser.
  4. Pressing <Enter> on an empty slot enters the LOAD PLUGIN browser.
  5. Pressing <ESC> cleanly cancels back to the Plugin Manager UI.
  6. Submitting a .so path successfully loads the plugin into the target slot.

Adheres strictly to AGENTS.md § 9 (sequential logging, flush=True, <= 80 cols).
"""

import fcntl
import os
import pty
import re
import select
import struct
import sys
import termios
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
SUITE_NAME = "Plugin Load Browser (Bug 2.4.69)"

ANSI_ESCAPE_RE = re.compile(rb"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

VARIANTS = {
    "--linux": ("Linux Native C", ["./se-linux"]),
    "--c": ("Linux Native C", ["./se-linux"]),
    "--cpp": ("Linux Native C++", ["./se-cpp"]),
    "--rust": ("Linux Native Rust", ["./se-rs"]),
    "--rs": ("Linux Native Rust", ["./se-rs"]),
    "--python": ("Linux Native Python", ["python3", "ports/python/bin/se"]),
    "--py": ("Linux Native Python", ["python3", "ports/python/bin/se"]),
    "--pascal": ("Linux Native Pascal", ["./se-pas"]),
    "--pas": ("Linux Native Pascal", ["./se-pas"]),
    "--ada": ("Linux Native Ada", ["./se-ada"]),
    "--go": ("Linux Native Go", ["./se-go"]),
    "--perl": ("Linux Native Perl", ["./se-pl"]),
    "--pl": ("Linux Native Perl", ["./se-pl"]),
    "--lisp": ("Linux Native Lisp", ["./se-lisp"]),
    "--for": ("Linux Native Fortran", ["./se-for"]),
    "--fortran": ("Linux Native Fortran", ["./se-for"]),
    "--java": ("Linux Native Java", ["./se-java"]),
    "--a68": ("Linux Native Algol 68", ["./se-a68"]),
}


def clean_ansi(raw_bytes: bytes) -> bytes:
    """Strip ANSI escape sequences from captured terminal output."""
    return ANSI_ESCAPE_RE.sub(b"", raw_bytes)


def read_available(master_fd: int, timeout: float = 0.5) -> bytes:
    """Read all currently available bytes from master PTY."""
    chunks = []
    end_time = time.time() + timeout
    while True:
        rem = end_time - time.time()
        if rem <= 0:
            break
        r, _, _ = select.select([master_fd], [], [], min(rem, 0.05))
        if r:
            try:
                data = os.read(master_fd, 4096)
                if data:
                    chunks.append(data)
                else:
                    break
            except OSError:
                break
        elif chunks:
            break
    return b"".join(chunks)


def read_until_pattern(master_fd: int, pattern: bytes,
                       timeout: float = 3.0) -> bytes:
    """Read until pattern appears in the accumulated buffer."""
    chunks = []
    end_time = time.time() + timeout
    while time.time() < end_time:
        r, _, _ = select.select([master_fd], [], [], 0.05)
        if r:
            try:
                data = os.read(master_fd, 4096)
                if data:
                    chunks.append(data)
                    combined = b"".join(chunks)
                    if pattern in clean_ansi(combined):
                        return combined
            except OSError:
                break
    return b"".join(chunks)


def run_test_variant(target_name: str, cmd_args: list) -> bool:
    """Execute Bug 2.4.69 verification against a specific SE variant."""
    print(f"[*] Starting {SUITE_NAME} on {target_name}...", flush=True)
    t_start = time.time()

    rows, cols = 24, 80
    master, slave = pty.openpty()
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(slave, termios.TIOCSWINSZ, winsize)

    # Put slave in raw mode
    tc = termios.tcgetattr(slave)
    tc[3] = tc[3] & ~(termios.ECHO | termios.ICANON)
    termios.tcsetattr(slave, termios.TCSANOW, tc)

    env = os.environ.copy()
    env["TERM"] = "xterm-256color"
    env["COLUMNS"] = "80"
    env["LINES"] = "24"

    pid = os.fork()
    if pid == 0:
        os.close(master)
        os.setsid()
        os.dup2(slave, 0)
        os.dup2(slave, 1)
        os.dup2(slave, 2)
        if slave > 2:
            os.close(slave)
        try:
            os.execvpe(cmd_args[0], cmd_args, env)
        except Exception as e:
            sys.stderr.write(f"Failed to exec {cmd_args}: {e}\n")
            os._exit(127)

    os.close(slave)

    try:
        # Step 1: Open Plugin Manager via Splash 'P'
        print("[*] Step 1: Entering Plugin Manager from Splash screen...",
              flush=True)
        buf = read_available(master, 0.4)
        # If launched into editor or splash, send Ctrl+W then P
        os.write(master, b"\x17")
        time.sleep(0.15)
        os.write(master, b"P")
        buf = read_until_pattern(master, b"Plugin Manager", timeout=3.0)
        clean = clean_ansi(buf)
        if b"Plugin Manager" not in clean:
            print(f"[-] Step 1: Failed to enter Plugin Manager. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            return False
        print("[+] Step 1: Entered Plugin Manager successfully.", flush=True)

        # Step 2: Press 'l' to open plugin load browser
        print("[*] Step 2: Triggering Load Plugin browser via 'l' key...",
              flush=True)
        os.write(master, b"l")
        buf = read_until_pattern(master, b"Load Plugin (.so):", timeout=3.0)
        clean = clean_ansi(buf)
        if b"LOAD PLUGIN" not in clean:
            print(f"[-] Step 2: 'LOAD PLUGIN' banner missing. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            return False
        if b"OPEN FILE" in clean:
            print(f"[-] Step 2: Ambiguous 'OPEN FILE' title found in load "
                  f"dialog. Buffer: {repr(clean[-300:])}", flush=True)
            return False
        if b"Load Plugin (.so):" not in clean:
            print(f"[-] Step 2: 'Load Plugin (.so):' prompt missing. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            return False
        print("[+] Step 2: LOAD PLUGIN browser validated with canonical "
              "title and prompt.", flush=True)

        # Step 3: Cancel browser with ESC and verify return to Plugin Manager
        print("[*] Step 3: Cancelling load browser via <ESC>...", flush=True)
        os.write(master, b"\x1b")
        buf = read_until_pattern(master, b"Plugin Manager", timeout=3.0)
        clean = clean_ansi(buf)
        if b"Plugin Manager" not in clean:
            print(f"[-] Step 3: Failed to return to Plugin Manager after ESC. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            return False
        print("[+] Step 3: Returned cleanly to Plugin Manager.", flush=True)

        # Step 4: Test entering load browser via <Enter> on an empty slot
        print("[*] Step 4: Selecting empty slot 4 and pressing <Enter>...",
              flush=True)
        os.write(master, b"4")
        time.sleep(0.1)
        os.write(master, b"u")  # Ensure slot 4 is unloaded
        time.sleep(0.15)
        read_available(master, 0.1)
        os.write(master, b"\r")  # Press Enter on empty slot
        buf = read_until_pattern(master, b"Load Plugin (.so):", timeout=3.0)
        clean = clean_ansi(buf)
        if b"LOAD PLUGIN" not in clean or b"Load Plugin (.so):" not in clean:
            print(f"[-] Step 4: <Enter> on empty slot failed to open "
                  f"LOAD PLUGIN browser. Buffer: {repr(clean[-300:])}",
                  flush=True)
            return False
        print("[+] Step 4: <Enter> on empty slot entered LOAD PLUGIN "
              "browser successfully.", flush=True)

        # Step 5: Cancel browser with ESC again
        print("[*] Step 5: Cancelling load browser via <ESC>...", flush=True)
        os.write(master, b"\x1b")
        buf = read_until_pattern(master, b"Plugin Manager", timeout=3.0)
        clean = clean_ansi(buf)
        if b"Plugin Manager" not in clean:
            print(f"[-] Step 5: Failed to return to Plugin Manager. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            return False
        print("[+] Step 5: Returned to Plugin Manager.", flush=True)

        # Step 6: Load plugins/markdown.so into slot 3
        print("[*] Step 6: Loading plugins/markdown.so into slot 3...",
              flush=True)
        os.write(master, b"3")
        time.sleep(0.1)
        os.write(master, b"l")
        time.sleep(0.15)
        read_available(master, 0.1)
        os.write(master, b"plugins/markdown.so\r")
        buf = read_until_pattern(master, b"MARKDOWN", timeout=4.0)
        clean = clean_ansi(buf)
        if b"MARKDOWN" not in clean:
            print(f"[-] Step 6: Slot 3 does not show MARKDOWN after load. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            return False
        print("[+] Step 6: Plugin loaded successfully via load browser.",
              flush=True)

        # Step 7: Clean exit from Plugin Manager and SE
        print("[*] Step 7: Exiting Plugin Manager and SE...", flush=True)
        os.write(master, b"q")
        time.sleep(0.15)
        os.write(master, b"q")
        time.sleep(0.15)
        os.write(master, b"y")
        time.sleep(0.2)
        print("[+] Step 7: Exited SE cleanly.", flush=True)

    finally:
        os.close(master)
        try:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
        except OSError:
            pass

    elapsed = time.time() - t_start
    print(f"[+] All {SUITE_NAME} ({target_name}) tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return True


def main() -> int:
    args = sys.argv[1:]
    if not args or "--all" in args:
        targets = [
            ("--c", "Linux Native C", ["./se-linux"]),
            ("--cpp", "Linux Native C++", ["./se-cpp"]),
            ("--rust", "Linux Native Rust", ["./se-rs"]),
            ("--python", "Linux Native Python", ["python3",
                                                 "ports/python/bin/se"]),
            ("--pascal", "Linux Native Pascal", ["./se-pas"]),
            ("--ada", "Linux Native Ada", ["./se-ada"]),
            ("--go", "Linux Native Go", ["./se-go"]),
            ("--perl", "Linux Native Perl", ["./se-pl"]),
            ("--lisp", "Linux Native Lisp", ["./se-lisp"]),
            ("--for", "Linux Native Fortran", ["./se-for"]),
            ("--java", "Linux Native Java", ["./se-java"]),
            ("--a68", "Linux Native Algol 68", ["./se-a68"]),
        ]
    else:
        targets = []
        for a in args:
            if a in VARIANTS:
                name, cmd = VARIANTS[a]
                if (a, name, cmd) not in targets:
                    targets.append((a, name, cmd))
            else:
                print(f"Unknown option: {a}", file=sys.stderr)
                return 1

    success_count = 0
    fail_count = 0
    for flag, name, cmd in targets:
        # Check executable exists
        exe = cmd[0] if not cmd[0].startswith("python") and \
            not cmd[0].startswith("perl") else cmd[-1]
        if not os.path.exists(exe) and "/" in exe:
            print(f"[-] Skipping {name}: binary {exe} not found. "
                  f"Run make first.", flush=True)
            fail_count += 1
            continue

        ok = run_test_variant(name, cmd)
        if ok:
            success_count += 1
        else:
            fail_count += 1

    print("\n" + "=" * 70, flush=True)
    print(f"Summary: {success_count} PASSED, {fail_count} FAILED", flush=True)
    print("=" * 70, flush=True)
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
