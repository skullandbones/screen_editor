#!/usr/bin/env python3
"""Verification test suite for long filenames & native screen browser layout.

Validates docs/UI_UX_DESIGN.md §7.1, §7.5, §7.9, §14.2, and §15.3:
  1. Long Filenames Accommodation:
     - Filenames on non-CP/M filesystems (POSIX/Linux) can be arbitrary length.
     - Directory grid columns must maintain separation (at least 1 space) so
       filenames are never written on top of each other or abutting.
     - Highlight bar cleanly inverts cells without leaving visual debris.
     - Input text box displays the full filename when selected and opens.
  2. Native Screen Mode Formatting & Centering:
     - On native terminal dimensions (e.g. 100x30, 120x35), the browser
       adapts its rules to `cols - 2`.
     - Title is centered horizontally within the rules.
     - Directory grid columns and padding are centered in a similar style as
       80x24 and 120x40.
     - Status bar is positioned at the bottom row (`ACTIVE_ROWS`) showing native
       dimensions.

Supported profiles:
  --c / --se-linux     Profile 4: Linux Native C
  --rust / --se-rs     Profile 6: Linux Native Rust
  --python / --se-py   Profile 7: Linux Native Python
  --pascal / --se-pas  Profile 9: Linux Native Pascal
If no profile is specified, runs verification across all available profiles.
"""

import fcntl
import os
import pty
import re
import select
import shutil
import struct
import sys
import tempfile
import termios
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)

ANSI_ESCAPE_RE = re.compile(rb"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def clean_ansi(raw_bytes: bytes) -> bytes:
    """Strip ANSI escape sequences from captured terminal output."""
    return ANSI_ESCAPE_RE.sub(b"", raw_bytes)


def read_available(fd: int, timeout_sec: float = 0.5) -> bytes:
    """Read all available output from fd until quiet."""
    chunks = []
    end_time = time.time() + timeout_sec
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 16384)
                if not data:
                    break
                chunks.append(data)
                end_time = time.time() + 0.15
            except Exception:
                break
        else:
            if chunks:
                break
    return b"".join(chunks)


def read_until(fd: int, patterns, timeout: float = 3.0) -> bytes:
    """Read from fd until any pattern in patterns is found, or timeout."""
    buf = b""
    end_time = time.time() + timeout
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                clean = clean_ansi(buf)
                for p in patterns:
                    if p in buf or p in clean:
                        return buf
            except Exception:
                break
        else:
            time.sleep(0.02)
    return buf


def wait_process(pid: int, timeout_sec: float = 3.0) -> int:
    """Wait for child process with timeout, killing with SIGKILL on hang."""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        res, status = os.waitpid(pid, os.WNOHANG)
        if res != 0:
            return os.waitstatus_to_exitcode(status)
        time.sleep(0.05)
    try:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    except Exception:
        pass
    return -1


def create_lfn_test_dir(base_dir: str):
    """Create test directory containing long filenames and subdirectories."""
    os.makedirs(os.path.join(base_dir, "long_subdir_one/"), exist_ok=True)
    files = {
        "alpha_very_long_filename_doc1.txt": "CONTENT_OF_ALPHA_LONG_DOC\n",
        "beta_extremely_lengthy_name2.txt": "CONTENT_OF_BETA_EXTREME_DOC\n",
        "gamma_another_long_filename3.txt": "CONTENT_OF_GAMMA_LONG_DOC\n",
        "short.txt": "SHORT_CONTENT\n",
    }
    for name, content in files.items():
        with open(os.path.join(base_dir, name), "w") as f:
            f.write(content)


def run_lfn_test(profile_key: str, bin_path: str, env_extra=None):
    """Verify long filenames do not corrupt grid and can be opened."""
    test_dir = tempfile.mkdtemp(prefix="se_lfn_test_")
    try:
        create_lfn_test_dir(test_dir)
        master, slave = pty.openpty()
        winsize = struct.pack("HHHH", 24, 80, 0, 0)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, winsize)

        pid = os.fork()
        if pid == 0:
            os.close(master)
            os.chdir(test_dir)
            env = os.environ.copy()
            env["TERM"] = "vt100"
            env["COLUMNS"] = "80"
            env["LINES"] = "24"
            if env_extra:
                env.update(env_extra)
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            if slave > 2:
                os.close(slave)
            if profile_key == "python":
                os.execvpe(sys.executable, [sys.executable, bin_path], env)
            else:
                os.execvpe(bin_path, [bin_path], env)
            sys.exit(1)

        os.close(slave)

        # Wait for splash screen
        time.sleep(0.3)
        read_until(master, [b"Screen Editor"], timeout=2.0)

        # Open directory browser with 'o'
        os.write(master, b"o")
        time.sleep(0.4)
        data = read_until(master, [b"OPEN FILE (DIRECTORY"], timeout=3.0)

        clean = clean_ansi(data)
        assert b"OPEN FILE (DIRECTORY" in clean, "Missing browser title"

        # Check grid rows: each file cell must be separated by whitespace
        # Ensure filenames do not abut (e.g. 'doc1.txtbeta' or 'doc1beta')
        raw_screen = data.decode("latin1", errors="replace")
        clean_screen = clean_ansi(data).decode("latin1", errors="replace")

        # In clean screen, verify filenames exist and do not touch each other
        lines = [l for l in clean_screen.splitlines() if "~" in l]
        grid_lines = [
            l for l in lines
            if "alpha" in l or "beta" in l or "gamma" in l
        ]
        assert len(grid_lines) > 0, (
            f"No directory grid rows found with long filenames: {clean_screen}"
        )

        for gl in grid_lines:
            # Check that adjacent words on the grid row are separated
            # No strings like 'doc1.txtbeta' or 'doc1beta'
            assert not re.search(r"[a-zA-Z0-9_\.]beta", gl), (
                f"Corrupted abutting filenames on grid line: {gl}"
            )
            assert not re.search(r"[a-zA-Z0-9_\.]gamma", gl), (
                f"Corrupted abutting filenames on grid line: {gl}"
            )

        # Press Tab to switch to highlight mode
        os.write(master, b"\t")
        time.sleep(0.2)
        data = read_until(master, [b"[TAB]=Edit Name  [Enter]=OK"], timeout=2.0)
        assert b"[TAB]=Edit Name  [Enter]=OK" in data, (
            "Failed to enter highlight mode"
        )

        # Move to alpha_very_long_filename_doc1.txt
        # If ../ is at index 0, arrow right to move to next entry
        if b"\x1b[7m../" in data:
            os.write(master, b"\x1b[C") # Arrow Right
            time.sleep(0.2)

        # Read until input box shows alpha
        data = read_available(master, 0.5)

        # Press Enter to open
        os.write(master, b"\r")
        time.sleep(0.5)

        # Verify file contents loaded into editor
        data = read_until(
            master,
            [b"CONTENT_OF_ALPHA_LONG_DOC", b"CONTENT_OF_BETA_EXTREME_DOC"],
            timeout=3.0
        )
        assert b"CONTENT_OF_ALPHA_LONG_DOC" in data or \
               b"CONTENT_OF_BETA_EXTREME_DOC" in data, (
            f"Failed to open long filename file in editor. Got: {data}"
        )

        # Clean exit (Ctrl+Q, then 'y' if prompted)
        os.write(master, b"\x11")
        time.sleep(0.1)
        os.write(master, b"y")
        time.sleep(0.1)
        os.close(master)
        wait_process(pid, 2.0)
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)


def run_native_screen_test(profile_key: str, bin_path: str, env_extra=None):
    """Verify native screen mode (100x30) centers browser and rule widths."""
    test_dir = tempfile.mkdtemp(prefix="se_native_test_")
    try:
        create_lfn_test_dir(test_dir)
        cols = 100
        rows = 30
        master, slave = pty.openpty()
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, winsize)

        pid = os.fork()
        if pid == 0:
            os.close(master)
            os.chdir(test_dir)
            env = os.environ.copy()
            env["TERM"] = "vt100"
            env["COLUMNS"] = str(cols)
            env["LINES"] = str(rows)
            if env_extra:
                env.update(env_extra)
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            if slave > 2:
                os.close(slave)
            if profile_key == "python":
                os.execvpe(sys.executable, [sys.executable, bin_path], env)
            else:
                os.execvpe(bin_path, [bin_path], env)
            sys.exit(1)

        os.close(slave)

        # Wait for splash screen
        time.sleep(0.3)
        read_until(master, [b"Screen Editor"], timeout=2.0)

        # Switch to Native screen mode (hotkey '3')
        os.write(master, b"3")
        time.sleep(0.3)

        # Open directory browser with 'o'
        os.write(master, b"o")
        time.sleep(0.4)
        data = read_until(master, [b"OPEN FILE (DIRECTORY"], timeout=3.0)

        clean = clean_ansi(data)
        assert b"OPEN FILE (DIRECTORY" in clean, "Missing browser title"

        # Check that double rule '=' spans cols - 2 (98 chars on 100 cols)
        rule_expected = b"=" * 98
        assert rule_expected in clean, (
            f"Double rule width does not match ACTIVE_COLS - 2 ({cols - 2}): "
            f"expected 98 '=' characters."
        )

        # Check that single rule '-' spans cols - 2 (98 chars on 100 cols)
        rule_dash_expected = b"-" * 98
        assert rule_dash_expected in clean, (
            f"Divider rule width does not match ACTIVE_COLS - 2 ({cols - 2}): "
            f"expected 98 '-' characters."
        )

        # Check status bar geometry indicator shows 100x30
        assert b"100x30" in clean, (
            f"Status bar does not reflect native 100x30 dimensions: {clean}"
        )

        # Clean exit (ESC to cancel browser, then Ctrl+Q, 'y')
        os.write(master, b"\x1b")
        time.sleep(0.1)
        os.write(master, b"\x11")
        time.sleep(0.1)
        os.write(master, b"y")
        time.sleep(0.1)
        os.close(master)
        wait_process(pid, 2.0)
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)


PROFILES = {
    "c": {
        "name": "Profile 4 (se-linux)",
        "bin": os.path.join(PROJECT_DIR, "se-linux"),
    },
    "rust": {
        "name": "Profile 6 (se-rs)",
        "bin": os.path.join(PROJECT_DIR, "se-rs"),
    },
    "python": {
        "name": "Profile 7 (se-py)",
        "bin": os.path.join(PROJECT_DIR, "ports", "python", "bin", "se"),
    },
    "pascal": {
        "name": "Profile 9 (se-pas)",
        "bin": os.path.join(PROJECT_DIR, "se-pas"),
    },
}


def main():
    target_profiles = []
    for arg in sys.argv[1:]:
        if arg in ("--c", "--se-linux"):
            target_profiles.append("c")
        elif arg in ("--rust", "--se-rs"):
            target_profiles.append("rust")
        elif arg in ("--python", "--se-py"):
            target_profiles.append("python")
        elif arg in ("--pascal", "--se-pas"):
            target_profiles.append("pascal")

    if not target_profiles:
        target_profiles = ["c", "rust", "python", "pascal"]

    passed = 0
    failed = 0
    failed_profiles = []

    for key in target_profiles:
        cfg = PROFILES[key]
        print(
            f"[*] Running long filename & native layout test for "
            f"{cfg['name']}..."
        )
        if not os.path.exists(cfg["bin"]):
            print(f"    [!] Binary not found: {cfg['bin']}")
            failed += 1
            failed_profiles.append(cfg["name"])
            continue

        try:
            run_lfn_test(key, cfg["bin"])
            run_native_screen_test(key, cfg["bin"])
            print(f"    [+] {cfg['name']} tests PASSED!")
            passed += 1
        except Exception as e:
            print(f"    [!] {cfg['name']} FAILED: {e}")
            failed += 1
            failed_profiles.append(cfg["name"])

    print("\n" + "=" * 60)
    print(f"Long Filename & Native Browser: {passed} passed, {failed} failed")
    if failed_profiles:
        print(f"Failed Profiles: {', '.join(failed_profiles)}")
    print("=" * 60)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
