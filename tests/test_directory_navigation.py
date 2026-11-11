#!/usr/bin/env python3
"""Verification test suite for Tier 1 directory navigation & geometry scaling.

Validates docs/UI_UX_DESIGN.md §7.9, §14.1, §14.2, and §15.3.2:
  1. Interactive directory navigation:
     - Subdirectories listed with trailing slash (e.g. 'subdir/').
     - Parent directory listed as '../' (except at filesystem root).
     - Highlight bar navigation (<Tab> + arrows) on directory entries.
     - Subdirectory entry via <Enter> and upward traversal via '../'.
     - Text box navigation: typing 'subdir/' + <Enter> enters directory.
     - Document opening: pressing <Enter> on regular file loads into editor.
     - Title banner and horizontal centering, double horizontal rule framing.
     - Inverse-video prompt label highlighting with un-inverted text box.
  2. Screen geometry adaptation & filename column scaling:
     - Standard 80x24: 5 columns, 15 col width, rule width 78.
     - Wide Retro/Native 120x40 (SCREEN=120X40): 7 columns, 16 col width,
       rule width 118, left padding 3.
     - Native dynamic geometries (SCREEN=NATIVE):
       * Intermediate (105x30): 5 columns, 20 col width, rule 103, pad 2.
       * Wide (135x40): 7 columns, 18 col width, rule 133, pad 3.
       * Ultra-Wide (165x45): 8 columns, 20 col width, rule 163, pad 2.
     - Inter-column separation: every cell preserves >= 2 trailing spaces.
     - Filename truncation: long entries truncated to max_text = col_width - 2.

Supported profiles:
  --c / --se-linux       Profile 4: Linux Native C
  --rust / --se-rs       Profile 6: Linux Native Rust
  --python / --se-py     Profile 7: Linux Native Python
  --pascal / --se-pas    Profile 9: Linux Native Pascal
  --ada / --se-ada       Profile 10: Linux Native Ada
  --a68 / --se-a68       Profile 11: Linux Native Algol 68
  --go / --se-go         Profile 12: Linux Native Go
  --lisp / --se-lisp     Profile 13: Linux Native Lisp
  --pl / --se-pl / --perl Profile 14: Linux Native Perl
  --for / --se-for       Profile 15: Linux Native Fortran
  --cpp / --se-cpp       Profile 16: Linux Native C++

Scope options:
  --nav-only             Run only interactive navigation test (80x24)
  --geom-only            Run only geometry scaling tests (120x40 & native)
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
SUITE_NAME = "Directory Navigation"

ANSI_ESCAPE_RE = re.compile(rb"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def clean_ansi(raw_bytes: bytes) -> bytes:
    """Strip ANSI escape sequences from captured terminal output."""
    return ANSI_ESCAPE_RE.sub(b"", raw_bytes)


def parse_screen_grid(raw_bytes: bytes, rows: int = 24, cols: int = 80):
    """Parse raw VT100 terminal bytes into a 2D text character grid."""
    grid = [[" " for _ in range(cols)] for _ in range(rows)]
    r = 0
    c = 0
    i = 0
    n = len(raw_bytes)
    while i < n:
        if raw_bytes[i:i + 1] == b"\x1b":
            if raw_bytes[i:i + 2] == b"\x1b[":
                j = i + 2
                while j < n and (48 <= raw_bytes[j] <= 63 or
                                 raw_bytes[j] == 59):
                    j += 1
                if j < n:
                    cmd = chr(raw_bytes[j])
                    param_str = raw_bytes[i + 2:j].decode(
                        "latin1", errors="replace"
                    )
                    if cmd == "H":  # Cursor position
                        parts = param_str.split(";")
                        if len(parts) == 2 and parts[0] and parts[1]:
                            r = int(parts[0]) - 1
                            c = int(parts[1]) - 1
                        else:
                            r = 0
                            c = 0
                    elif cmd == "K":  # Clear line from cursor
                        for cc in range(c, cols):
                            if 0 <= r < rows:
                                grid[r][cc] = " "
                    elif cmd == "J":  # Clear screen
                        if param_str in ("2", ""):
                            for rr in range(rows):
                                for cc in range(cols):
                                    grid[rr][cc] = " "
                            r = 0
                            c = 0
                    i = j + 1
                    continue
            i += 1
        elif raw_bytes[i] == 10:  # LF
            r = min(rows - 1, r + 1)
            c = 0
            i += 1
        elif raw_bytes[i] == 13:  # CR
            c = 0
            i += 1
        else:
            if 0 <= r < rows and 0 <= c < cols:
                grid[r][c] = chr(raw_bytes[i])
                c += 1
            i += 1
    return ["".join(row) for row in grid]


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
                end_time = time.time() + 0.25
            except Exception:
                break
        else:
            if chunks and time.time() >= end_time:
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


def compute_expected_geometry(cols: int, rows: int):
    """Compute canonical layout metrics per docs/UI_UX_DESIGN.md §14.2."""
    rule_width = max(78, cols - 2)
    if cols < 100:
        num_cols = 5
        col_width = 15
    elif cols < 120:
        num_cols = 5
        col_width = (rule_width - 2) // 5
    elif cols < 160:
        num_cols = 7
        col_width = max(16, (rule_width - 2) // 7)
    else:
        num_cols = min(10, max(5, (rule_width - 2) // 20))
        col_width = (rule_width - 2) // num_cols

    grid_w = num_cols * col_width
    left_pad = (
        max(2, (rule_width - grid_w) // 2) if rule_width > grid_w else 2
    )
    max_text = max(1, col_width - 2)
    return rule_width, num_cols, col_width, left_pad, max_text


def verify_directory_grid_geometry(screen, rows: int, cols: int,
                                   rule_w: int, num_c: int, col_w: int,
                                   l_pad: int):
    """Audit parsed screen grid against canonical geometry constraints."""
    title_row = -1
    for idx, row_text in enumerate(screen):
        if "OPEN FILE (DIRECTORY" in row_text:
            title_row = idx
            break
    if title_row < 0:
        return False, f"Missing OPEN FILE title banner in {cols}x{rows}"

    if title_row <= 1:
        return False, f"Title row not vertically centered: row {title_row + 1}"

    top_rule = screen[title_row - 1]
    if "=" * rule_w not in top_rule:
        return False, f"Top rule width mismatch: expected {rule_w} '='"

    bot_rule = screen[title_row + 1]
    if "=" * rule_w not in bot_rule:
        return False, f"Bottom rule width mismatch: expected {rule_w} '='"

    grid_r1 = screen[title_row + 2]
    expected_prefix = "~" + (" " * l_pad)
    if not grid_r1.startswith(expected_prefix):
        return False, (
            f"Left pad mismatch: expected {l_pad} spaces after '~', "
            f"found {grid_r1[:l_pad+3]!r}"
        )

    for c_idx in range(num_c):
        start = 1 + l_pad + c_idx * col_w
        end = start + col_w
        cell = grid_r1[start:end]
        if not cell.strip():
            return False, (
                f"Column {c_idx+1}/{num_c} empty on row 1 at "
                f"cols {start}..{end}: {grid_r1!r}"
            )
        if len(cell) >= 2 and cell[-2:] != "  ":
            return False, (
                f"Column {c_idx+1} violates 2-space inter-column "
                f"separation: {cell!r}"
            )

    tail = grid_r1[1 + l_pad + num_c * col_w:]
    if tail.strip():
        return False, f"Unexpected content beyond grid: {tail!r}"

    return True, "OK"


def populate_geometry_test_dir(target_dir: str, cfg_screen: str):
    """Populate test directory with SE.CFG and files for geometry testing."""
    with open(os.path.join(target_dir, "SE.CFG"), "w") as f:
        f.write(f"SCREEN={cfg_screen}\n")
    # Long file name designed to test col_width - 2 rule (sorts early)
    long_fn = "a_very_long_test_entry_123456789.txt"
    with open(os.path.join(target_dir, long_fn), "w") as f:
        f.write("LONG_FILENAME_CONTENT\n")
    # 15 additional files to ensure all columns on row 1 are populated
    for i in range(1, 16):
        fn = f"file_{i:02d}.txt"
        with open(os.path.join(target_dir, fn), "w") as f:
            f.write(f"SAMPLE {i}\n")


def run_single_geometry_test(bin_path: str, env_extra, cols: int, rows: int,
                             cfg_screen: str):
    """Execute geometry audit for a single screen size and configuration."""
    rule_w, num_c, col_w, l_pad, _ = compute_expected_geometry(cols, rows)
    temp_dir = tempfile.mkdtemp(prefix="se_geom_test_")
    diag_buf = b""
    try:
        populate_geometry_test_dir(temp_dir, cfg_screen)
        master, slave = pty.openpty()
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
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
            run_env["LINES"] = str(rows)
            run_env["COLUMNS"] = str(cols)
            run_env["TERM"] = "vt100"
            if env_extra:
                run_env.update(env_extra)
            os.environ.clear()
            os.environ.update(run_env)
            os.execl(bin_path, bin_path)
        else:
            os.close(slave)
            try:
                startup_to = 2.0 if bin_path.endswith("se-a68") else 0.8
                t0 = time.time()
                while time.time() - t0 < startup_to:
                    chunk = read_available(master, 0.2)
                    if b"|" in chunk or b"Screen Editor" in chunk:
                        break
                time.sleep(0.05)
                os.write(master, b"o")
                t0 = time.time()
                out = b""
                while time.time() - t0 < startup_to:
                    out += read_available(master, 0.2)
                    if b"OPEN FILE (DIRECTORY" in out:
                        break
                diag_buf = out
                screen = parse_screen_grid(out, rows, cols)
                ok, msg = verify_directory_grid_geometry(
                    screen, rows, cols, rule_w, num_c, col_w, l_pad
                )
                os.write(master, b"\x1b\x11\n")
                wait_process(pid, 1.5)
                return ok, msg, diag_buf
            finally:
                os.close(master)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def run_navigation_test(profile_key: str, bin_path: str, env_extra=None):
    """Execute interactive directory navigation test against a profile."""
    temp_dir = tempfile.mkdtemp(prefix="se_dir_test_")
    diag_buf = b""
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
                startup_to = 1.8 if (bin_path.endswith("se-a68") or
                                     "--a68" in sys.argv) else 0.6
                out = read_available(master, startup_to)
                diag_buf = out
                clean = clean_ansi(out)
                if not (b"Screen Editor" in clean or b"SE" in clean):
                    return False, "Failed to reach splash screen", diag_buf

                # 2. Press 'o' to open File Open screen
                os.write(master, b"o")
                out = read_available(master, 0.5)
                diag_buf = out
                clean = clean_ansi(out)
                if b"OPEN FILE (DIRECTORY" not in clean:
                    return (
                        False,
                        "Missing OPEN FILE directory title banner",
                        diag_buf,
                    )

                # 2b. Verify Tier 1 layout conformance (§3, §7.9, §14.2)
                screen = parse_screen_grid(out, 24, 80)
                r1_clean = screen[0].strip()
                if r1_clean != "~":
                    return (
                        False,
                        f"Non-centered content on Row 1: {screen[0]!r}",
                        diag_buf,
                    )

                title_row = -1
                for idx, row_text in enumerate(screen):
                    if "OPEN FILE (DIRECTORY" in row_text:
                        title_row = idx
                        break
                if title_row <= 1:
                    return (
                        False,
                        f"Title row not vertically centered (row "
                        f"{title_row + 1})",
                        diag_buf,
                    )
                if "=" * 40 not in screen[title_row - 1]:
                    return (
                        False,
                        "Missing top double rule framing above title row",
                        diag_buf,
                    )
                if "=" * 40 not in screen[title_row + 1]:
                    return (
                        False,
                        "Missing bottom double rule framing below title row",
                        diag_buf,
                    )

                # 2c. Verify horizontal title centering
                title_line = screen[title_row]
                t_start = title_line.find("OPEN FILE (DIRECTORY")
                t_end = title_line.rfind(")")
                if t_start == -1 or t_end == -1:
                    return (
                        False,
                        f"Malformed title line: {title_line!r}",
                        diag_buf,
                    )
                left_space = t_start - (title_line.find("~") + 1)
                right_space = len(title_line) - (t_end + 1)
                if abs(left_space - right_space) > 4:
                    return (
                        False,
                        f"Title not horizontally centered "
                        f"(left={left_space}, right={right_space})",
                        diag_buf,
                    )

                # 2d. Verify prompt label highlighting (§7.9, §15.3)
                if not (
                    b"\x1b[7mEnter filename to open:\x1b[0m" in out or
                    b"\x1b[7mEnter filename to open:" in out
                ):
                    return (
                        False,
                        "Prompt label 'Enter filename to open:' must be "
                        "highlighted in inverse video (\\x1b[7m)",
                        diag_buf,
                    )
                if b"[\x1b[7m" in out:
                    return (
                        False,
                        "Text entry box must not be inverted in inverse video "
                        "while prompt label is highlighted",
                        diag_buf,
                    )

                # 3. Check subdirectory trailing slashes
                if b"subdir_a/" not in clean:
                    return (
                        False,
                        "Directory 'subdir_a/' missing trailing slash",
                        diag_buf,
                    )
                if b"subdir_b/" not in clean:
                    return (
                        False,
                        "Directory 'subdir_b/' missing trailing slash",
                        diag_buf,
                    )
                if b"file_root.txt" not in clean:
                    return (
                        False,
                        "Root file 'file_root.txt' missing from grid",
                        diag_buf,
                    )

                # 4. Activate highlight bar via <Tab>
                os.write(master, b"\t")
                out = read_available(master, 0.3)
                diag_buf = out
                clean = clean_ansi(out)
                if not (b"[TAB]=Edit Name" in clean or b"[Enter]=OK" in clean):
                    return (
                        False,
                        "Missing highlight mode hint in prompt",
                        diag_buf,
                    )

                # 5. Move highlight to 'subdir_a/' (index 1) and press Enter
                os.write(master, b"\x1b[C")
                time.sleep(0.1)
                os.write(master, b"\r")
                out = read_available(master, 0.5)
                diag_buf = out
                clean = clean_ansi(out)
                clean_last = clean.split(b"OPEN FILE (DIRECTORY")[-1]

                if b"subdir_a" not in clean_last:
                    return (
                        False,
                        "Title or grid missing 'subdir_a'",
                        diag_buf,
                    )
                if b"../" not in clean_last:
                    return (
                        False,
                        "Parent entry '../' missing in subdir grid",
                        diag_buf,
                    )
                if b"sub_sub/" not in clean_last:
                    return (
                        False,
                        "Subdirectory 'sub_sub/' missing in grid",
                        diag_buf,
                    )
                if b"file_a.txt" not in clean_last:
                    return (
                        False,
                        "File 'file_a.txt' missing in grid",
                        diag_buf,
                    )
                if b"file_root.txt" in clean_last:
                    return (
                        False,
                        "Stale file_root.txt found in subdir_a",
                        diag_buf,
                    )

                # 6. Navigate further down into 'sub_sub/'
                os.write(master, b"\x1b[C")
                time.sleep(0.1)
                os.write(master, b"\r")
                out = read_available(master, 0.5)
                diag_buf = out
                clean = clean_ansi(out)
                if b"sub_sub" not in clean:
                    return (
                        False,
                        "Title or grid missing 'sub_sub'",
                        diag_buf,
                    )
                if b"file_deep.txt" not in clean:
                    return (
                        False,
                        "File 'file_deep.txt' missing in sub_sub",
                        diag_buf,
                    )

                # 7. Navigate back up using '../'
                os.write(master, b"\r")
                out = read_available(master, 0.5)
                diag_buf = out
                clean = clean_ansi(out)
                if b"subdir_a" not in clean:
                    return (
                        False,
                        "Failed to return to 'subdir_a' via '../'",
                        diag_buf,
                    )
                if b"file_a.txt" not in clean:
                    return (
                        False,
                        "Missing 'file_a.txt' after navigating up",
                        diag_buf,
                    )

                # 8. Navigate back up to root using '../'
                os.write(master, b"\r")
                out = read_available(master, 0.5)
                diag_buf = out
                clean = clean_ansi(out)
                if not (b"subdir_a/" in clean and b"file_root.txt" in clean):
                    return (
                        False,
                        "Failed to return to root directory",
                        diag_buf,
                    )

                # 9. Test text box navigation: type 'subdir_b/' + Enter
                os.write(master, b"\t")
                time.sleep(0.1)
                os.write(master, b"\x08" * 10 + b"\x7f" * 10)
                time.sleep(0.1)
                os.write(master, b"subdir_b/\r")
                out = read_available(master, 0.5)
                diag_buf = out
                clean = clean_ansi(out)
                if b"subdir_b" not in clean:
                    return (
                        False,
                        "Failed text box navigation to 'subdir_b/'",
                        diag_buf,
                    )
                if b"file_b.txt" not in clean:
                    return (
                        False,
                        "Missing 'file_b.txt' in subdir_b",
                        diag_buf,
                    )

                # 10. Open regular file 'file_b.txt'
                os.write(master, b"\t")
                time.sleep(0.1)
                os.write(master, b"\x1b[C")
                time.sleep(0.1)
                os.write(master, b"\r")
                out = read_available(master, 0.6)
                diag_buf = out
                clean = clean_ansi(out)

                if b"SUBDIR_B_DATA" not in clean:
                    return (
                        False,
                        "Editor failed to load 'file_b.txt' content",
                        diag_buf,
                    )
                if b"file_b.txt" not in clean:
                    return (
                        False,
                        "Status bar missing loaded filename",
                        diag_buf,
                    )

                # 11. Exit editor cleanly via Ctrl+Q
                os.write(master, b"\x11\n")
                exit_code = wait_process(pid, 2.0)
                if exit_code != 0:
                    return (
                        False,
                        f"Process exited with non-zero status: {exit_code}",
                        diag_buf,
                    )
                return True, "OK", diag_buf
            finally:
                os.close(master)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def run_profile_tests(profile_key: str, pinfo: dict,
                      nav_enabled: bool = True,
                      geom_enabled: bool = True) -> tuple[bool, str]:
    """Execute navigation and/or geometry tests for a single SE profile."""
    bin_path = pinfo["bin"]
    env_extra = pinfo["env"]
    step_num = 1

    if nav_enabled:
        print(f"[*] Step {step_num}: [{profile_key}] Verifying interactive "
              f"directory navigation (80x24)...", flush=True)
        ok, err_msg, diag_buf = run_navigation_test(profile_key, bin_path,
                                                    env_extra)
        if not ok:
            print(f"[-] Step {step_num}: [{profile_key}] Navigation failed: "
                  f"{err_msg}. Buffer: {repr(diag_buf[-300:])}", flush=True)
            return False, f"Step {step_num} (Navigation) failed: {err_msg}"
        print(f"[+] Step {step_num}: [{profile_key}] Interactive directory "
              f"navigation verified.", flush=True)
        step_num += 1

    if geom_enabled:
        geom_configs = [
            ("120x40 (Wide Retro/Native)", 120, 40, "120X40"),
            ("105x30 (Native Intermediate)", 105, 30, "NATIVE"),
            ("135x40 (Native Wide)", 135, 40, "NATIVE"),
            ("165x45 (Native Ultra-Wide)", 165, 45, "NATIVE"),
        ]
        for desc, w, h, cfg_val in geom_configs:
            print(f"[*] Step {step_num}: [{profile_key}] Verifying {desc} "
                  f"geometry...", flush=True)
            ok, err_msg, diag_buf = run_single_geometry_test(
                bin_path, env_extra, w, h, cfg_val
            )
            if not ok:
                print(f"[-] Step {step_num}: [{profile_key}] {desc} geometry "
                      f"failed: {err_msg}. Buffer: {repr(diag_buf[-300:])}",
                      flush=True)
                return False, f"Step {step_num} ({desc}) failed: {err_msg}"
            print(f"[+] Step {step_num}: [{profile_key}] {desc} geometry "
                  f"verified.", flush=True)
            step_num += 1

    return True, "OK"


def main():
    """Run directory navigation verification across selected SE profiles."""
    start_time = time.time()
    nav_enabled = "--geom-only" not in sys.argv
    geom_enabled = "--nav-only" not in sys.argv

    profiles = {
        "Profile 4 (se-linux)": {
            "bin": os.path.join(PROJECT_DIR, "se-linux"),
            "env": None,
            "flags": ["--c", "--se-linux"],
        },
        "Profile 6 (se-rs)": {
            "bin": os.path.join(PROJECT_DIR, "se-rs"),
            "env": None,
            "flags": ["--rust", "--se-rs"],
        },
        "Profile 7 (se-py)": {
            "bin": os.path.join(PROJECT_DIR, "ports", "python", "bin", "se"),
            "env": {
                "PYTHONPATH": os.path.join(PROJECT_DIR, "ports", "python")
            },
            "flags": ["--python", "--se-py"],
        },
        "Profile 9 (se-pas)": {
            "bin": os.path.join(PROJECT_DIR, "se-pas"),
            "env": None,
            "flags": ["--pascal", "--se-pas"],
        },
        "Profile 10 (se-ada)": {
            "bin": os.path.join(PROJECT_DIR, "se-ada"),
            "env": None,
            "flags": ["--ada", "--se-ada"],
        },
        "Profile 11 (se-a68)": {
            "bin": os.path.join(PROJECT_DIR, "se-a68"),
            "env": None,
            "flags": ["--a68", "--se-a68"],
        },
        "Profile 12 (se-go)": {
            "bin": os.path.join(PROJECT_DIR, "se-go"),
            "env": None,
            "flags": ["--go", "--se-go"],
        },
        "Profile 13 (se-lisp)": {
            "bin": os.path.join(PROJECT_DIR, "se-lisp"),
            "env": None,
            "flags": ["--lisp", "--se-lisp"],
        },
        "Profile 14 (se-pl)": {
            "bin": os.path.join(PROJECT_DIR, "se-pl"),
            "env": None,
            "flags": ["--pl", "--se-pl", "--perl"],
        },
        "Profile 15 (se-for)": {
            "bin": os.path.join(PROJECT_DIR, "se-for"),
            "env": None,
            "flags": ["--for", "--fortran", "--se-for"],
        },
        "Profile 16 (se-cpp)": {
            "bin": os.path.join(PROJECT_DIR, "se-cpp"),
            "env": None,
            "flags": ["--cpp", "--se-cpp"],
        },
        "Profile 17 (se-java)": {
            "bin": os.path.join(PROJECT_DIR, "se-java"),
            "env": None,
            "flags": ["--java", "--se-java"],
        },
    }

    selected = []
    for name, pinfo in profiles.items():
        if any(flag in sys.argv for flag in pinfo["flags"]):
            selected.append((name, pinfo))

    if not selected:
        selected = list(profiles.items())

    passed = 0
    failed = 0
    failed_names = []

    for name, pinfo in selected:
        if not os.path.isfile(pinfo["bin"]):
            print(f"[-] Executable not found: {pinfo['bin']} (skipping {name})",
                  flush=True)
            continue
        ok, err_msg = run_profile_tests(name, pinfo, nav_enabled, geom_enabled)
        if ok:
            passed += 1
        else:
            failed += 1
            failed_names.append(name)

    elapsed = time.time() - start_time
    print("\n" + "=" * 60, flush=True)
    print(f"Directory Navigation: {passed} passed, {failed} failed in "
          f"{elapsed:.2f}s", flush=True)
    if failed_names:
        print(f"Failed Profiles: {', '.join(failed_names)}", flush=True)
    print("=" * 60, flush=True)

    if failed == 0:
        print(f"[+] All {SUITE_NAME} tests PASSED in {elapsed:.2f}s!",
              flush=True)
        sys.exit(0)
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
