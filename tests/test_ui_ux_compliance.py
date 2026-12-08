#!/usr/bin/env python3
"""UI/UX Design System Specification Comprehensive Compliance Test Suite.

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


def read_available(fd: int, timeout_sec: float = 0.5,
                   max_total_sec: float = 3.0) -> bytes:
    """Read all available output from fd until quiet or hard ceiling."""
    chunks = []
    hard_deadline = time.time() + max_total_sec
    end_time = time.time() + timeout_sec
    while time.time() < end_time and time.time() < hard_deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 16384)
                if not data:
                    break
                chunks.append(data)
                end_time = min(hard_deadline, time.time() + 0.25)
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


def verify_status_bar_invariants(sb_row: str, filename_substr: str = "",
                                 expected_context: str = "") -> tuple:
    """Verify Universal Status Bar 78-character budget & fixed fields."""
    if len(sb_row) < 78:
        return False, f"Status bar length {len(sb_row)} < 78 chars"
    if not (sb_row.startswith(" | ") or sb_row.startswith("| ")):
        return False, f"Status bar left enclosure invalid: {repr(sb_row[:5])}"
    if not (sb_row.endswith(" | ") or sb_row.endswith(" |") or
            sb_row.endswith("|")):
        return False, f"Status bar right enclosure invalid: {repr(sb_row[-5:])}"
    if "80x24" not in sb_row and "120x40" not in sb_row:
        return False, f"Field 2 missing geometry indicator: {repr(sb_row)}"
    if filename_substr and filename_substr not in sb_row:
        return False, f"Field 1 missing {filename_substr}: {repr(sb_row)}"
    if expected_context and expected_context not in sb_row:
        return False, f"Field 4 missing {expected_context}: {repr(sb_row)}"
    return True, "OK"


def verify_modal_box_geometry(grid: list, expected_title: str) -> tuple:
    """Verify 50x7 modal box geometry, centering, and title separator."""
    box_rows = []
    for idx, row_text in enumerate(grid):
        if "+------------------------------------------------+" in row_text:
            box_rows.append(idx)
    if len(box_rows) < 2:
        return False, f"50-col modal borders not found in grid: {grid[8:18]}"
    top_border = box_rows[0]
    bot_border = box_rows[-1]
    height = (bot_border - top_border) + 1
    if height != 7:
        return False, f"Modal height is {height} rows (must be exactly 7)"
    if expected_title not in grid[top_border + 1]:
        return False, f"Title {expected_title} missing on row {top_border + 2}"
    if "+------------------------------------------------+" not in \
       grid[top_border + 2]:
        return False, f"Title divider rule missing on row {top_border + 3}"
    return True, (top_border, bot_border)


def run_compliance_tests(profile_name: str, cmd_args: list,
                         expected_lang: str = "") -> bool:
    """Execute complete UI_UX_DESIGN.md compliance test suite on target."""
    print(f"[*] Starting Comprehensive UI/UX Compliance Suite: {profile_name}",
          flush=True)
    t0 = time.time()

    test_dir = tempfile.mkdtemp(prefix="se_compliance_")
    try:
        # Create test directory with subdirectories and sample files
        os.makedirs(os.path.join(test_dir, "test_subdir/"), exist_ok=True)
        sample_path = os.path.join(test_dir, "sample.txt")
        with open(sample_path, "w") as f:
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
        startup_to = 4.0 if "se-a68" in cmd_args[0] else 2.5
        out = read_until(master, b"(Untitled)", timeout_sec=startup_to)
        out += read_available(master, timeout_sec=0.25)
        clean = clean_ansi(out)
        if b"Screen Editor" not in clean and b"SE" not in clean:
            print(f"[-] Step 1: Missing 'Screen Editor' on splash screen. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        grid = parse_screen_grid(out, 24, 80)
        # Splash Row 1 margin tilde
        if not grid[0].startswith("~"):
            print(f"[-] Step 1: Splash screen Row 1 missing margin '~': "
                  f"{repr(grid[0])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Status Bar on Row 24
        ok, msg = verify_status_bar_invariants(grid[23], "(Untitled)")
        if not ok:
            print(f"[-] Step 1: Status bar invalid: {msg}. Row: "
                  f"{repr(grid[23])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Clean Header Mandate (§7.2): No version or programming language
        # on the Splash Screen (those belong on About screen)
        splash_text = "\n".join(grid[:18])
        if "version 1.1" in splash_text:
            print(f"[-] Step 1: Splash screen displays version (violates §7.2)",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        # Prohibition of "Enter option:" prompt on splash
        if "Enter option:" in splash_text or "Enter choice:" in splash_text:
            print(f"[-] Step 1: Splash displays prohibited interactive prompt",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        print("[+] Step 1: Terminal startup and splash screen layout verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 2: About Screen Centering & Predominant Language (§7.12)
        # -------------------------------------------------------------
        print("[*] Step 2: Auditing About Screen Centering & Language...",
              flush=True)
        os.write(master, b"a")  # Show About screen
        out = read_available(master, timeout_sec=0.5)
        clean = clean_ansi(out)
        grid = parse_screen_grid(out, 24, 80)

        # Content height is 9 lines mathematically centered vertically
        # TopRow = max(1, ((23 - 9) // 2) + 1) = 8 (Screen Rows 8..16)
        # Rows 1..7 must contain strictly margin '~'
        for r in range(0, 7):
            if grid[r].strip() != "~":
                print(f"[-] Step 2: About margin Row {r + 1} not empty tilde: "
                      f"{repr(grid[r])}", flush=True)
                os.close(master)
                wait_process(pid, 1.0)
                return False

        # Rows 17..23 must contain strictly margin '~'
        for r in range(16, 23):
            if grid[r].strip() != "~":
                print(f"[-] Step 2: About margin Row {r + 1} not empty tilde: "
                      f"{repr(grid[r])}", flush=True)
                os.close(master)
                wait_process(pid, 1.0)
                return False

        # Verify predominant programming language display mandate
        about_body = "\n".join(grid[7:16])
        if expected_lang and f"({expected_lang})" not in about_body:
            print(f"[-] Step 2: About missing language '({expected_lang})': "
                  f"{repr(about_body)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        if "Dean Jenkins" not in about_body:
            print(f"[-] Step 2: About missing author: {repr(about_body)}",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Single key dismissal back to splash
        os.write(master, b" ")
        read_until(master, b"Screen Editor", timeout_sec=2.0)
        print("[+] Step 2: About screen centering and language verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 3: Configuration Manager Workspace (§7.4)
        # -------------------------------------------------------------
        print("[*] Step 3: Auditing Configuration Manager Workspace...",
              flush=True)
        os.write(master, b"c")  # Open Config
        out = read_available(master, timeout_sec=0.5)
        clean = clean_ansi(out)
        grid = parse_screen_grid(out, 24, 80)

        # Verify vertical centering (Row 1 margin tilde)
        if grid[0].strip() != "~":
            print(f"[-] Step 3: Config workspace Row 1 missing margin '~': "
                  f"{repr(grid[0])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Verify hotkey toggle options present
        config_text = "\n".join(grid)
        if "Screen Geometry" not in config_text or \
           "Tab Width" not in config_text:
            print(f"[-] Step 3: Config missing expected options: "
                  f"{repr(config_text[:300])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Verify instant hotkey prompt line (no 'Enter option:')
        if "Enter option:" in config_text:
            print(f"[-] Step 3: Config displays prohibited prompt line",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Exit config with ESC back to splash
        os.write(master, b"\x1b")
        read_until(master, b"Screen Editor", timeout_sec=2.0)
        print("[+] Step 3: Configuration Manager layout verified.", flush=True)

        # -------------------------------------------------------------
        # Step 4: Tier 1 Open File Workspace Centering & Framing (§7.5, §14.2)
        # -------------------------------------------------------------
        print("[*] Step 4: Auditing Open File Workspace Centering & Framing...",
              flush=True)
        os.write(master, b"o")
        out = read_available(master, timeout_sec=0.6)
        clean = clean_ansi(out)
        if b"OPEN FILE (DIRECTORY" not in clean:
            print(f"[-] Step 4: Missing 'OPEN FILE (DIRECTORY' title banner. "
                  f"Buffer: {repr(clean[-300:])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        grid = parse_screen_grid(out, 24, 80)
        # Verify Row 1 margin tilde (not top-justified, Anti-Pattern 11)
        if grid[0].strip() != "~":
            print(f"[-] Step 4: Open File workspace top-justified at Row 1 "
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
            print(f"[-] Step 4: Title row not vertically centered (row "
                  f"{title_idx + 1}): {repr(grid[:4])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        top_rule = grid[title_idx - 1]
        bot_rule = grid[title_idx + 1]
        if "=" * 40 not in top_rule or "=" * 40 not in bot_rule:
            print(f"[-] Step 4: Title row not framed by double rules ('='): "
                  f"Top: {repr(top_rule)}, Bot: {repr(bot_rule)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Verify subdirectory formatted with trailing slash '/'
        if b"test_subdir/" not in clean:
            print(f"[-] Step 4: Subdirectory missing trailing slash '/': "
                  f"Buffer: {repr(clean)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Verify single-page pagination footer suppression (§7.5):
        # When file count <= 1 page, '[Page %d/%d]' must be suppressed
        if "[Page " in "\n".join(grid):
            print(f"[-] Step 4: Premature pagination footer on single page",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Verify directory highlight bar toggle via TAB (§7.9)
        # Initially displays [TAB]=Select File
        if "[TAB]=Select File" not in "\n".join(grid):
            print(f"[-] Step 4: Missing '[TAB]=Select File' prompt hint",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Press TAB to activate directory highlight bar
        os.write(master, b"\t")
        out_tab = read_available(master, 0.4)
        grid_tab = parse_screen_grid(out_tab, 24, 80)
        # Should now show [TAB]=Edit Name
        if "[TAB]=Edit Name" not in "\n".join(grid_tab):
            print(f"[-] Step 4: Pressing TAB failed to toggle to Edit Name "
                  f"mode hint: {repr(out_tab[-300:])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Press TAB again to return to filename edit mode
        os.write(master, b"\t")
        read_available(master, 0.3)

        # Cancel back to splash with ESC
        os.write(master, b"\x1b")
        read_until(master, b"Screen Editor", timeout_sec=2.0)
        print("[+] Step 4: Open File workspace centering and navigation "
              "verified.", flush=True)

        # -------------------------------------------------------------
        # Step 5: Editor Viewport & Column 0 Tilde Discipline (§5, §6)
        # -------------------------------------------------------------
        print("[*] Step 5: Auditing Editor Viewport & Column 0 Tildes...",
              flush=True)
        os.write(master, b"e")  # Edit (Untitled)
        out = read_until(master, b"^K: Editor keys", timeout_sec=3.0)
        grid = parse_screen_grid(out, 24, 80)

        # In a new untitled document, Row 1 is the single document line.
        # Row 1 must NOT start with '~' (Anti-Pattern 10).
        if grid[0].startswith("~"):
            print(f"[-] Step 5: Document line Row 1 has invalid tilde: "
                  f"{repr(grid[0])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Rows 2 to 23 are unallocated document margin rows and MUST have '~'
        for r in range(1, 23):
            if not grid[r].startswith("~"):
                print(f"[-] Step 5: Unallocated Row {r + 1} missing '~': "
                      f"{repr(grid[r])}", flush=True)
                os.close(master)
                wait_process(pid, 1.0)
                return False

        # Status Bar on Row 24 must NOT have '~'
        if grid[23].startswith("~"):
            print(f"[-] Step 5: Universal Status Bar has invalid tilde '~': "
                  f"{repr(grid[23])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Check Field 5 fixed coordinate layout: 'Line    1/1    Col 0'
        sb = grid[23]
        if not re.search(r"Line\s+\d+/\d+\s+Col\s+\d+", sb):
            print(f"[-] Step 5: Status bar Field 5 coordinate layout invalid: "
                  f"{repr(sb)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        print("[+] Step 5: Editor viewport and column 0 tilde rules verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 6: Full-Screen Help Workspace Layout (§7.3)
        # -------------------------------------------------------------
        print("[*] Step 6: Auditing Full-Screen Help Workspace Layout...",
              flush=True)
        # Open Help workspace via Ctrl+K (\x0b)
        os.write(master, b"\x0b")
        out = read_until(master, b"Press any key to continue", timeout_sec=2.0)
        grid = parse_screen_grid(out, 24, 80)

        # Locate 'EDITOR MODE KEYS' title row (Row 2 for 22-line Help or
        # Row 3 for vertically centered 21-line Help after Ctrl+Z/Ctrl+Y
        # removal) and verify '=' double-rules immediately above and below.
        title_idx = -1
        for idx in (1, 2):
            if "EDITOR MODE KEYS" in grid[idx]:
                title_idx = idx
                break
        if title_idx < 0:
            print(f"[-] Step 6: Help missing 'EDITOR MODE KEYS' on Row 2/3: "
                  f"{repr(grid[:4])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        for pad_r in range(0, title_idx - 1):
            if grid[pad_r].strip() != "~":
                print(f"[-] Step 6: Help top padding Row {pad_r + 1} invalid: "
                      f"{repr(grid[pad_r])}", flush=True)
                os.close(master)
                wait_process(pid, 1.0)
                return False
        if "=" * 40 not in grid[title_idx - 1] or \
           "=" * 40 not in grid[title_idx + 1]:
            print(f"[-] Step 6: Help title not framed by '=' rules: "
                  f"Top={repr(grid[title_idx - 1])}, "
                  f"Bot={repr(grid[title_idx + 1])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        # Functional category headers
        help_text = "\n".join(grid)
        for cat in ["FILE & SYSTEM:", "NAVIGATION & SEARCH:",
                    "EDITING & BLOCK:"]:
            if cat not in help_text:
                print(f"[-] Step 6: Help missing category header '{cat}'",
                      flush=True)
                os.close(master)
                wait_process(pid, 1.0)
                return False

        # Footer return prompt: 'Press any key to continue' (no ellipsis)
        if "Press any key to continue" not in help_text:
            print(f"[-] Step 6: Help missing canonical return prompt: "
                  f"{repr(help_text[-300:])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        if "Press any key to continue..." in help_text:
            print(f"[-] Step 6: Help return prompt has invalid ellipsis",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Dismiss Help with Space back to editor
        os.write(master, b" ")
        read_until(master, b"^K: Editor keys", timeout_sec=2.0)
        print("[+] Step 6: Full-screen Help workspace layout verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 7: Tier 2 Modal Pop-up Archetypes A, B, C, D (§8.2, §8.3)
        # -------------------------------------------------------------
        print("[*] Step 7: Auditing Tier 2 Modal Pop-up Archetypes...",
              flush=True)

        # Archetype C: Goto Line modal via Ctrl+L (\x0c)
        os.write(master, b"\x0c")
        out = read_available(master, timeout_sec=0.5)
        grid = parse_screen_grid(out, 24, 80)
        ok, res = verify_modal_box_geometry(grid, "Goto Line")
        if not ok:
            print(f"[-] Step 7: Goto Line modal failed: {res}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        top_b, bot_b = res
        # Canonical action verb footer: [Enter]=Goto Line     [ESC]=Cancel
        action_row = grid[bot_b - 1]
        if "[Enter]=Goto Line" not in action_row or \
           "[ESC]=Cancel" not in action_row:
            print(f"[-] Step 7: Goto Line missing canonical footer: "
                  f"{repr(action_row)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        # Cancel with ESC
        os.write(master, b"\x1b")
        out = read_available(master, 0.4)
        grid = parse_screen_grid(out, 24, 80)
        # Verify surface refresh on dismissal (Section 8.5): zero modal debris
        for row_text in grid[top_b:bot_b + 1]:
            if "+------------------------------------------------+" in row_text:
                print(f"[-] Step 7: Modal debris lingering after dismissal",
                      flush=True)
                os.close(master)
                wait_process(pid, 1.0)
                return False

        # Archetype C: Find Text modal via Ctrl+F (\x06)
        os.write(master, b"\x06")
        out = read_available(master, timeout_sec=0.5)
        grid = parse_screen_grid(out, 24, 80)
        ok, res = verify_modal_box_geometry(grid, "Find Text")
        if not ok:
            print(f"[-] Step 7: Find Text modal failed: {res}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        top_b, bot_b = res
        action_row = grid[bot_b - 1]
        if "[Enter]=Find" not in action_row or "[ESC]=Cancel" not in action_row:
            print(f"[-] Step 7: Find Text missing canonical footer: "
                  f"{repr(action_row)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        # Cancel with ESC
        os.write(master, b"\x1b")
        read_available(master, 0.3)

        # Archetype D: Plugin Palette via Ctrl+P (\x10)
        os.write(master, b"\x10")
        out = read_available(master, timeout_sec=0.5)
        grid = parse_screen_grid(out, 24, 80)
        # Palette uses 50-col border
        found_palette = False
        for r_text in grid:
            if "Plugin" in r_text and ("Palette" in r_text or
                                       "Plugins for Editor" in r_text):
                found_palette = True
                break
        if not found_palette:
            print(f"[-] Step 7: Plugin Palette missing title: "
                  f"{repr(grid[8:18])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        # Dismiss Palette with ESC
        os.write(master, b"\x1b")
        read_available(master, 0.3)

        print("[+] Step 7: Tier 2 Modal Pop-up Archetypes verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 8: Block Selection Highlighting & Status Metrics (§9)
        # -------------------------------------------------------------
        print("[*] Step 8: Auditing Block Selection & Status Metrics...",
              flush=True)
        # Type some text into line 1
        os.write(master, b"Hello World Testing SE UI Compliance\r")
        out = read_available(master, 0.4)

        # Start block selection via Ctrl+B (\x02)
        os.write(master, b"\x02")
        # Move right a few chars
        os.write(master, b"\x1b[C\x1b[C\x1b[C")
        out = read_available(master, 0.4)
        grid = parse_screen_grid(out, 24, 80)

        # Status Bar Field 4 should show dynamic selection: 'Sel: '
        sb = grid[23]
        if "Sel:" not in sb and "Block:" not in sb:
            print(f"[-] Step 8: Status bar missing block metric in Field 4: "
                  f"{repr(sb)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Clear block via ESC
        os.write(master, b"\x1b")
        out = read_available(master, 0.3)
        grid = parse_screen_grid(out, 24, 80)
        if "Sel:" in grid[23]:
            print(f"[-] Step 8: Block metric lingering after ESC: "
                  f"{repr(grid[23])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        print("[+] Step 8: Block selection mechanics and status metrics "
              "verified.", flush=True)

        # -------------------------------------------------------------
        # Step 9: Save File Workspace & Format Override (§7.7)
        # -------------------------------------------------------------
        print("[*] Step 9: Auditing Save File Workspace & Format Toggle...",
              flush=True)
        # Open Save workspace via Ctrl+S (\x13)
        os.write(master, b"\x13")
        out = read_until(master, b"[TAB]=Select File", timeout_sec=2.0)
        grid = parse_screen_grid(out, 24, 80)

        save_text = "\n".join(grid)
        if "Format:" not in save_text:
            print(f"[-] Step 9: Save workspace missing Format indicator: "
                  f"{repr(save_text[:300])}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        if "[^F]=Toggle Format" not in save_text:
            print(f"[-] Step 9: Save workspace missing [^F]=Toggle Format hint",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Cancel Save with ESC back to editor
        os.write(master, b"\x1b")
        read_until(master, b"^K: Editor keys", timeout_sec=2.0)
        print("[+] Step 9: Save File workspace and format toggle verified.",
              flush=True)

        # -------------------------------------------------------------
        # Step 10: Archetype B Confirmation (Unsaved Edits) & Clean Exit (§8.3)
        # -------------------------------------------------------------
        print("[*] Step 10: Auditing Confirmation Modal & Exit...", flush=True)
        # Document was modified above; Ctrl+W (\x17) triggers Archetype B modal
        os.write(master, b"\x17")
        out = read_available(master, 0.5)
        grid = parse_screen_grid(out, 24, 80)

        ok, res = verify_modal_box_geometry(grid, "Unsaved Modifications")
        if not ok:
            print(f"[-] Step 10: Unsaved Modifications modal failed: {res}",
                  flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False
        top_b, bot_b = res
        decision_row = grid[bot_b - 1]
        # Decisions formatted with spaces only - no slashes or pipes
        if "[Y]es" not in decision_row or "[N]o" not in decision_row or \
           "[ESC]=Cancel" not in decision_row:
            print(f"[-] Step 10: Unsaved modal decision options invalid: "
                  f"{repr(decision_row)}", flush=True)
            os.close(master)
            wait_process(pid, 1.0)
            return False

        # Press 'n' to discard edits and return to splash screen
        os.write(master, b"n")
        read_until(master, b"Screen Editor", timeout_sec=2.0)

        # Quit SE via 'q'
        os.write(master, b"q")
        time.sleep(0.2)
        out = read_available(master, 0.5)
        exit_code = wait_process(pid, 2.0)
        os.close(master)

        clean = clean_ansi(out)
        if b"Exiting" not in clean and b"Returned" not in clean:
            print(f"[-] Step 10: Missing canonical exit banner. Buffer: "
                  f"{repr(clean[-300:])}", flush=True)
            return False
        if exit_code != 0:
            print(f"[-] Step 10: Program exited with non-zero: {exit_code}",
                  flush=True)
            return False
        print("[+] Step 10: Unsaved confirmation and clean exit verified.",
              flush=True)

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
              [os.path.join(PROJECT_DIR, "se-linux")],
              "C"),
        "rust": ("Profile 6: Linux Native Rust (se-rs)",
                 [os.path.join(PROJECT_DIR, "se-rs")],
                 "Rust"),
        "python": ("Profile 7: Linux Native Python (se-py)",
                   [sys.executable,
                    os.path.join(PROJECT_DIR, "ports", "python", "bin", "se")],
                   "Python"),
        "pascal": ("Profile 9: Linux Native Pascal (se-pas)",
                   [os.path.join(PROJECT_DIR, "se-pas")],
                   "Pascal"),
        "ada": ("Profile 10: Linux Native Ada (se-ada)",
                [os.path.join(PROJECT_DIR, "se-ada")],
                "Ada"),
        "a68": ("Profile 11: Linux Native Algol 68 (se-a68)",
                [os.path.join(PROJECT_DIR, "se-a68")],
                "Algol-68"),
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
        for k, (name, args, lang) in profiles.items():
            if os.path.exists(args[0]):
                selected.append(k)

    if not selected:
        print("[-] No valid profile executables found to test.", flush=True)
        sys.exit(1)

    passed = 0
    failed = 0
    for k in selected:
        name, args, lang = profiles[k]
        if not os.path.exists(args[0]):
            print(f"[-] Binary not found: {args[0]} (skipping {name})",
                  flush=True)
            failed += 1
            continue
        ok = run_compliance_tests(name, args, lang)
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
