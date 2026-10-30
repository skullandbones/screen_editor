#!/usr/bin/env python3
"""UI/UX Design System Specification Compliance Test Suite.

Validates that any Screen Editor (SE) implementation strictly conforms
to the authoritative visual layouts, screen surface hierarchies, modal
geometries, status bar formats, column 0 tilde disciplines, and keybinding
rules codified in docs/UI_UX_DESIGN.md.

Adheres strictly to the 3-tier sequential test logging standard ([*], [+], [-])
and 80-character visual line limits defined in AGENTS.md.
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


def read_until(fd: int, pattern: bytes, timeout_sec: float = 3.0) -> bytes:
    """Read from fd until pattern is encountered or timeout occurs."""
    buf = []
    end_time = time.time() + timeout_sec
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf.append(chunk)
                current = b"".join(buf)
                if pattern in current or pattern in clean_ansi(current):
                    return current
            except Exception:
                break
    return b"".join(buf)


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


def run_compliance_tests(profile_name: str, cmd_args: list) -> bool:
    """Execute complete UI_UX_DESIGN.md compliance test suite on target."""
    print(f"[*] Starting UI/UX Design System Compliance Suite: {profile_name}",
          flush=True)
    t0 = time.time()

    test_dir = tempfile.mkdtemp(prefix="se_compliance_")
    try:
        # Create test directory with subdirectory and files
        os.makedirs(os.path.join(test_dir, "test_subdir/"), exist_ok=True)
        with open(os.path.join(test_dir, "sample.txt"), "w") as f:
            f.write("Line 1 of sample text.\nLine 2 of sample text.\n")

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
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            if slave > 2:
                os.close(slave)
            os.execvpe(cmd_args[0], cmd_args, env)
            sys.exit(1)

        os.close(slave)

        # -------------------------------------------------------------
        # Step 1: Terminal Startup Hygiene & Splash Screen (§2.5, §7.2)
        # -------------------------------------------------------------
        print("[*] Step 1: Auditing Terminal Startup & Splash Screen...",
              flush=True)
        startup_to = 1.5 if "se-a68" in cmd_args[0] else 0.6
        out = read_available(master, timeout_sec=startup_to)
        clean = clean_ansi(out)
        if b"Screen Editor" not in clean and b"SE" not in clean:
            print(f"[-] Step 1: Missing 'Screen Editor' on splash screen. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        grid = parse_screen_grid(out, 24, 80)
        # Verify Splash Screen Presence: contains '~' on Column 1 of Row 1
        if not grid[0].startswith("~"):
            print(f"[-] Step 1: Splash screen Row 1 missing margin '~': "
                  f"{repr(grid[0])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Verify Universal Status Bar on Row 24 (§4.1, §4.2, §4.3)
        sb_row = grid[23]
        if not (sb_row.startswith(" | ") or sb_row.startswith("| ")):
            print(f"[-] Step 1: Universal Status Bar missing on Row 24: "
                  f"{repr(sb_row)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        if "80x24" not in sb_row:
            print(f"[-] Step 1: Status bar missing '80x24' geometry indicator: "
                  f"{repr(sb_row)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        print("[+] Step 1: Startup hygiene and splash screen layout verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 2: Tier 1 Open File Workspace Centering & Framing (§7.5, §14.2)
        # -------------------------------------------------------------
        print("[*] Step 2: Auditing Open File Workspace Centering & Framing...",
              flush=True)
        os.write(master, b"o")
        out = read_available(master, timeout_sec=0.6)
        clean = clean_ansi(out)
        if b"OPEN FILE (DIRECTORY" not in clean:
            print(f"[-] Step 2: Missing 'OPEN FILE (DIRECTORY' title banner. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        grid = parse_screen_grid(out, 24, 80)
        # Verify Row 1 margin tilde (not top-justified, Anti-Pattern 11)
        if grid[0].strip() != "~":
            print(f"[-] Step 2: Open File workspace top-justified at Row 1 "
                  f"(Anti-Pattern 11 violation): {repr(grid[0])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Find title banner row and assert double-rule framing
        title_idx = -1
        for idx, row_text in enumerate(grid):
            if "OPEN FILE (DIRECTORY" in row_text:
                title_idx = idx
                break
        if title_idx < 2:
            print(f"[-] Step 2: Title row not vertically centered (row "
                  f"{title_idx + 1}): {repr(grid[:4])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        top_rule = grid[title_idx - 1]
        bot_rule = grid[title_idx + 1]
        if "=" * 40 not in top_rule or "=" * 40 not in bot_rule:
            print(f"[-] Step 2: Title row not framed by double rules ('='): "
                  f"Top: {repr(top_rule)}, Bot: {repr(bot_rule)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Verify subdirectory formatted with trailing slash '/'
        if b"test_subdir/" not in clean:
            print(f"[-] Step 2: Subdirectory missing trailing slash '/': "
                  f"Buffer: {repr(clean)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Cancel back to splash with ESC
        os.write(master, b"\x1b")
        read_until(master, b"Screen Editor", timeout_sec=2.0)
        print("[+] Step 2: Open File workspace centering and framing verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 3: Editor Viewport & Column 0 Tilde Discipline (§5, §6)
        # -------------------------------------------------------------
        print("[*] Step 3: Auditing Editor Viewport & Column 0 Tildes...",
              flush=True)
        os.write(master, b"e")  # Edit (Untitled)
        out = read_until(master, b"^K: Editor keys", timeout_sec=3.0)
        grid = parse_screen_grid(out, 24, 80)

        # In a new untitled document, Row 1 is the single document line.
        # Row 1 must NOT start with '~' (Anti-Pattern 10).
        if grid[0].startswith("~"):
            print(f"[-] Step 3: Document line Row 1 has invalid tilde: "
                  f"{repr(grid[0])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Rows 2 to 23 are unallocated document margin rows and MUST have '~'
        for r in range(1, 23):
            if not grid[r].startswith("~"):
                print(f"[-] Step 3: Unallocated Row {r + 1} missing '~': "
                      f"{repr(grid[r])}", flush=True)
                os.close(master)
                wait_process(pid, 1.0)
                return False

        # Status Bar on Row 24 must NOT have '~'
        if grid[23].startswith("~"):
            print(f"[-] Step 3: Universal Status Bar has invalid tilde '~': "
                  f"{repr(grid[23])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Check Field 5 fixed coordinate layout: 'Line    1/1    Col 0'
        sb = grid[23]
        if not re.search(r"Line\s+\d+/\d+\s+Col\s+\d+", sb):
            print(f"[-] Step 3: Status bar Field 5 coordinate layout invalid: "
                  f"{repr(sb)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        print("[+] Step 3: Editor viewport and column 0 tilde rules verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 4: Tier 2 Modal Pop-up Geometry (50x7, §8.2, §8.3)
        # -------------------------------------------------------------
        print("[*] Step 4: Auditing Tier 2 Modal Pop-up Geometry (50x7)...",
              flush=True)
        # Open Goto Line modal via Ctrl+L (\x0c)
        os.write(master, b"\x0c")
        out = read_available(master, timeout_sec=0.5)
        clean = clean_ansi(out)
        if b"Goto Line" not in clean:
            print(f"[-] Step 4: Failed to open Goto Line modal dialog. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        grid = parse_screen_grid(out, 24, 80)
        # Find modal box borders (+---+ and |)
        box_rows = []
        for idx, row_text in enumerate(grid):
            if "+------------------------------------------------+" in row_text:
                box_rows.append(idx)
        if len(box_rows) < 2:
            print(f"[-] Step 4: Modal 50-col borders not found in grid: "
                  f"{repr(grid[8:18])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Exactly 7 rows total height (top border to bottom border)
        top_border = box_rows[0]
        bot_border = box_rows[-1]
        modal_height = (bot_border - top_border) + 1
        if modal_height != 7:
            print(f"[-] Step 4: Modal height is {modal_height} rows (must be "
                  f"exactly 7 rows for 50x7 geometry): "
                  f"{repr(grid[top_border:bot_border + 1])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Assert action footer uses explicit action verb: [Enter]=Goto Line
        action_row = grid[bot_border - 1]
        if "[Enter]=Goto Line" not in action_row or \
           "[ESC]=Cancel" not in action_row:
            print(f"[-] Step 4: Action footer missing canonical phrasing: "
                  f"{repr(action_row)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Cancel modal with ESC (\x1b)
        os.write(master, b"\x1b")
        out = read_available(master, 0.4)
        grid = parse_screen_grid(out, 24, 80)
        # Verify surface refresh on dismissal (Section 8.5): zero modal debris
        for row_text in grid[top_border:bot_border + 1]:
            if "+------------------------------------------------+" in row_text:
                print(f"[-] Step 4: Modal debris lingering after dismissal "
                      f"(Section 8.5 violation): {repr(row_text)}", flush=True)
                os.close(master)
                wait_process(pid, 1.0)
                return False
        print("[+] Step 4: Modal 50x7 geometry and surface refresh verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 5: Clean Exit Discipline (§2.5)
        # -------------------------------------------------------------
        print("[*] Step 5: Auditing Clean Session Exit Discipline...",
              flush=True)
        # Close document via Ctrl+W (\x17)
        os.write(master, b"\x17")
        read_until(master, b"Screen Editor", timeout_sec=2.0)
        # Exit program via 'q' from splash
        os.write(master, b"q")
        time.sleep(0.2)
        out = read_available(master, 0.5)

        exit_code = wait_process(pid, 2.0)
        os.close(master)

        clean = clean_ansi(out)
        if b"Exiting" not in clean and b"Returned" not in clean:
            print(f"[-] Step 5: Missing canonical exit banner. Buffer: "
                  f"{repr(clean[-300:])}", flush=True)
            return False
        if exit_code != 0:
            print(f"[-] Step 5: Program exited with non-zero code: {exit_code}",
                  flush=True)
            return False
        print("[+] Step 5: Clean session exit discipline verified.", flush=True)

        elapsed = time.time() - t0
        print(f"[+] All UI/UX Compliance tests PASSED for {profile_name} "
              f"in {elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)


def main():
    """CLI dispatcher supporting individual or multi-profile test runs."""
    profiles = {
        "c": ("Profile 4: Linux Native C (se-linux)",
              [os.path.join(PROJECT_DIR, "se-linux")]),
        "rust": ("Profile 6: Linux Native Rust (se-rs)",
                 [os.path.join(PROJECT_DIR, "se-rs")]),
        "python": ("Profile 7: Linux Native Python (se-py)",
                   [sys.executable,
                    os.path.join(PROJECT_DIR, "ports", "python", "bin", "se")]),
        "pascal": ("Profile 9: Linux Native Pascal (se-pas)",
                   [os.path.join(PROJECT_DIR, "se-pas")]),
        "ada": ("Profile 10: Linux Native Ada (se-ada)",
                [os.path.join(PROJECT_DIR, "se-ada")]),
        "a68": ("Profile 11: Linux Native Algol 68 (se-a68)",
                [os.path.join(PROJECT_DIR, "se-a68")]),
    }

    selected = []
    if "--all" in sys.argv:
        selected = list(profiles.keys())
    else:
        for k in profiles:
            if f"--{k}" in sys.argv or (k == "c" and "--se-linux" in sys.argv):
                selected.append(k)

    if not selected:
        # Default: test all existing executable profiles
        for k, (name, args) in profiles.items():
            if os.path.exists(args[0]):
                selected.append(k)

    if not selected:
        print("[-] No valid profile executables found to test.", flush=True)
        sys.exit(1)

    passed = 0
    failed = 0
    for k in selected:
        name, args = profiles[k]
        if not os.path.exists(args[0]):
            print(f"[-] Binary not found: {args[0]} (skipping {name})",
                  flush=True)
            failed += 1
            continue
        ok = run_compliance_tests(name, args)
        if ok:
            passed += 1
        else:
            failed += 1

    print("\n" + "=" * 60, flush=True)
    print(f"UI/UX Compliance Summary: {passed} passed, {failed} failed",
          flush=True)
    print("=" * 60, flush=True)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
