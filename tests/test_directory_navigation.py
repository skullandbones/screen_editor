#!/usr/bin/env python3
"""Verification test suite for Tier 1 directory navigation across SE profiles.

Validates docs/UI_UX_DESIGN.md §7.9 and §14.2:
  1. Subdirectories are listed with a trailing slash (e.g. 'subdir/').
  2. Parent directory is listed as '../' (except at filesystem root).
  3. Highlight bar navigation (<Tab> + arrows) on directory entries:
     - Pressing <Enter> enters the subdirectory (or '../').
     - Title banner updates to show the new directory path.
     - Grid resets to Page 1 with highlight bar positioned at entry 0.
     - Filename input text box is updated/cleared without exiting browser.
  4. Text box navigation:
     - Typing a directory path (e.g. 'subdir_b/') and pressing <Enter> enters
       the target directory instead of opening it as a regular file.
  5. Confirmation to open:
     - Only pressing <Enter> on a regular file opens it into document memory.

Supported profiles:
  --c / --se-linux     Profile 4: Linux Native C
  --rust / --se-rs     Profile 6: Linux Native Rust
  --python / --se-py   Profile 7: Linux Native Python
  --pascal / --se-pas  Profile 9: Linux Native Pascal
  --ada / --se-ada     Profile 10: Linux Native Ada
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


def create_test_directory_tree(base_dir: str):
    """Create a structured test directory tree."""
    os.makedirs(os.path.join(base_dir, "subdir_a", "sub_sub"), exist_ok=True)
    os.makedirs(os.path.join(base_dir, "subdir_b"), exist_ok=True)

    with open(os.path.join(base_dir, "file_root.txt"), "w") as f:
        f.write("ROOT_LEVEL_DATA\n")
    with open(os.path.join(base_dir, "subdir_a", "file_a.txt"), "w") as f:
        f.write("SUBDIR_A_DATA\n")
    with open(
        os.path.join(base_dir, "subdir_a", "sub_sub", "file_deep.txt"), "w"
    ) as f:
        f.write("DEEP_LEVEL_DATA\n")
    with open(os.path.join(base_dir, "subdir_b", "file_b.txt"), "w") as f:
        f.write("SUBDIR_B_DATA\n")


def run_navigation_test(profile_key: str, bin_path: str, env_extra=None):
    """Execute interactive directory navigation test against a profile."""
    print(f"[*] Running directory navigation test for {profile_key}...")
    temp_dir = tempfile.mkdtemp(prefix="se_dir_test_")
    try:
        create_test_directory_tree(temp_dir)
        master, slave = pty.openpty()
        winsize = struct.pack("HHHH", 24, 80, 0, 0)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, winsize)

        pid = os.fork()
        if pid == 0:
            os.close(master)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            os.close(slave)
            os.chdir(temp_dir)
            run_env = dict(os.environ)
            if env_extra:
                run_env.update(env_extra)
            os.environ.clear()
            os.environ.update(run_env)
            os.execl(bin_path, bin_path)
        else:
            os.close(slave)
            try:
                # 1. Wait for splash screen
                out = read_available(master, 0.6)
                clean = clean_ansi(out)
                assert (
                    b"Screen Editor" in clean or b"SE" in clean
                ), f"Failed to reach splash screen:\n{clean!r}"

                # 2. Press 'o' to open File Open screen
                os.write(master, b"o")
                out = read_available(master, 0.5)
                clean = clean_ansi(out)
                assert (
                    b"OPEN FILE (DIRECTORY" in clean
                ), f"Missing OPEN FILE directory title banner:\n{clean!r}"

                # 3. Check subdirectory trailing slashes
                assert (
                    b"subdir_a/" in clean
                ), f"Directory 'subdir_a/' missing trailing slash:\n{clean!r}"
                assert (
                    b"subdir_b/" in clean
                ), f"Directory 'subdir_b/' missing trailing slash:\n{clean!r}"
                assert (
                    b"file_root.txt" in clean
                ), f"Root file 'file_root.txt' missing from grid:\n{clean!r}"

                # 4. Activate highlight bar via <Tab>
                os.write(master, b"\t")
                out = read_available(master, 0.3)
                clean = clean_ansi(out)
                assert (
                    b"[TAB]=Edit Name" in clean or b"[Enter]=OK" in clean
                ), f"Missing highlight mode hint in prompt:\n{clean!r}"

                # 5. Move highlight to 'subdir_a/' (index 1, after '../') and
                # press Enter to navigate down.
                os.write(master, b"\x1b[C")
                time.sleep(0.1)
                os.write(master, b"\r")
                out = read_available(master, 0.5)
                clean = clean_ansi(out)
                clean_last = clean.split(b"OPEN FILE (DIRECTORY")[-1]

                assert (
                    b"subdir_a" in clean_last
                ), f"Title or grid missing 'subdir_a':\n{clean!r}"
                assert (
                    b"../" in clean_last
                ), f"Parent entry '../' missing in subdir grid:\n{clean!r}"
                assert (
                    b"sub_sub/" in clean_last
                ), f"Subdirectory 'sub_sub/' missing in grid:\n{clean!r}"
                assert (
                    b"file_a.txt" in clean_last
                ), f"File 'file_a.txt' missing in grid:\n{clean!r}"
                assert (
                    b"file_root.txt" not in clean_last
                ), f"Stale file_root.txt found in subdir_a listing:\n{clean!r}"

                # 6. Navigate further down into 'sub_sub/'
                # In subdir_a, entries are: ../, sub_sub/, file_a.txt
                # Move highlight to sub_sub/ (Right arrow \x1b[C)
                os.write(master, b"\x1b[C")
                time.sleep(0.1)
                os.write(master, b"\r")
                out = read_available(master, 0.5)
                clean = clean_ansi(out)
                assert (
                    b"sub_sub" in clean
                ), f"Title or grid missing 'sub_sub':\n{clean!r}"
                assert (
                    b"file_deep.txt" in clean
                ), f"File 'file_deep.txt' missing in sub_sub:\n{clean!r}"

                # 7. Navigate back up using '../'
                # Highlight bar resets to index 0 on directory change ('../')
                os.write(master, b"\r")
                out = read_available(master, 0.5)
                clean = clean_ansi(out)
                assert (
                    b"subdir_a" in clean
                ), f"Failed to return to 'subdir_a' via '../':\n{clean!r}"
                assert (
                    b"file_a.txt" in clean
                ), f"Missing 'file_a.txt' after navigating up:\n{clean!r}"

                # 8. Navigate back up to root using '../'
                os.write(master, b"\r")
                out = read_available(master, 0.5)
                clean = clean_ansi(clean_ansi(out))
                assert (
                    b"subdir_a/" in clean and b"file_root.txt" in clean
                ), f"Failed to return to root directory:\n{clean!r}"

                # 9. Test text box navigation: type 'subdir_b/' + Enter
                # First switch back to text box via <Tab>
                os.write(master, b"\t")
                time.sleep(0.1)
                # Clear any text in the input box using backspaces
                os.write(master, b"\x08" * 10 + b"\x7f" * 10)
                time.sleep(0.1)
                # Type directory name 'subdir_b/' and Enter
                os.write(master, b"subdir_b/\r")
                out = read_available(master, 0.5)
                clean = clean_ansi(out)
                assert (
                    b"subdir_b" in clean
                ), f"Failed text box navigation to 'subdir_b/':\n{clean!r}"
                assert (
                    b"file_b.txt" in clean
                ), f"Missing 'file_b.txt' in subdir_b:\n{clean!r}"

                # 10. Open regular file 'file_b.txt'
                # Switch to highlight bar and select file_b.txt (index 1)
                os.write(master, b"\t")
                time.sleep(0.1)
                os.write(master, b"\x1b[C")
                time.sleep(0.1)
                os.write(master, b"\r")
                out = read_available(master, 0.6)
                clean = clean_ansi(out)

                # Editor screen must be active with file_b.txt contents
                assert (
                    b"SUBDIR_B_DATA" in clean
                ), f"Editor failed to load 'file_b.txt' content:\n{clean!r}"
                assert (
                    b"file_b.txt" in clean
                ), f"Status bar missing loaded filename:\n{clean!r}"

                # 11. Exit editor cleanly via Ctrl+Q
                os.write(master, b"\x11\n")
                exit_code = wait_process(pid, 2.0)
                assert (
                    exit_code == 0
                ), f"Process exited with non-zero status: {exit_code}"
                print(f"    [+] {profile_key} directory navigation PASSED!")

            finally:
                os.close(master)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    """Run directory navigation verification across selected SE profiles."""
    profiles = {
        "Profile 4 (se-linux)": {
            "bin": os.path.join(PROJECT_DIR, "se-linux"),
            "env": None,
            "flag": "--c",
            "alias": "--se-linux",
        },
        "Profile 6 (se-rs)": {
            "bin": os.path.join(PROJECT_DIR, "se-rs"),
            "env": None,
            "flag": "--rust",
            "alias": "--se-rs",
        },
        "Profile 7 (se-py)": {
            "bin": os.path.join(PROJECT_DIR, "ports", "python", "bin", "se"),
            "env": {
                "PYTHONPATH": os.path.join(PROJECT_DIR, "ports", "python")
            },
            "flag": "--python",
            "alias": "--se-py",
        },
        "Profile 9 (se-pas)": {
            "bin": os.path.join(PROJECT_DIR, "se-pas"),
            "env": None,
            "flag": "--pascal",
            "alias": "--se-pas",
        },
        "Profile 10 (se-ada)": {
            "bin": os.path.join(PROJECT_DIR, "se-ada"),
            "env": None,
            "flag": "--ada",
            "alias": "--se-ada",
        },
    }

    selected = []
    for name, pinfo in profiles.items():
        if pinfo["flag"] in sys.argv or pinfo["alias"] in sys.argv:
            selected.append((name, pinfo))

    if not selected:
        selected = list(profiles.items())

    passed = 0
    failed = 0
    failed_names = []

    for name, pinfo in selected:
        if not os.path.isfile(pinfo["bin"]):
            print(f"[-] Executable not found: {pinfo['bin']} (skipping {name})")
            continue
        try:
            run_navigation_test(name, pinfo["bin"], pinfo["env"])
            passed += 1
        except Exception as e:
            print(f"    [!] {name} FAILED: {e}")
            failed += 1
            failed_names.append(name)

    print("\n" + "=" * 60)
    print(f"Directory Navigation: {passed} passed, {failed} failed")
    if failed_names:
        print(f"Failed Profiles: {', '.join(failed_names)}")
    print("=" * 60)

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
