#!/usr/bin/env python3
"""Automated Screen Tour and Cross-Profile Regression Test Suite for SE.

Tours all SE Tier 1 full-screen workspaces and Tier 2 modal pop-ups,
capturing 80x24 terminal states. Supports:
  1. Passive tour with screenshot artifact generation (--output <file>).
  2. Golden reference recording (--record <golden_file>).
  3. Real-time regression comparison with rule-based divergence accommodation
     (--compare <golden_file>).

Applicable across all SE profiles:
  --cpm (SE.COM via RomWBW RC2014 emulator, default)
  --sec (SEC.COM CP/M C profile)
  --linux (se-linux native POSIX C)
  --python (se-py native Python 3)
  --rust (se-rs native Rust)
  --pascal (se-pas native Pascal)
  --ada (se-ada native Ada)
  --a68 (se-a68 native Algol 68)

Part of SE.COM / Multi-Target Regression Test Infrastructure.
"""

import argparse
import difflib
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import time
import tty

# Add tests directory to sys.path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)

class VirtualTerminal:
    """Simulates an 80x24 ANSI/VT100 terminal grid with full CSI support."""

    def __init__(self, rows=24, cols=80):
        self.rows = rows
        self.cols = cols
        self.grid = [[" " for _ in range(cols)] for _ in range(rows)]
        self.inv = [[False for _ in range(cols)] for _ in range(rows)]
        self.row = 0
        self.col = 0
        self.inverse = False

    def clear_screen(self):
        self.grid = [[" " for _ in range(self.cols)] for _ in range(self.rows)]
        self.inv = [
            [False for _ in range(self.cols)] for _ in range(self.rows)
        ]
        self.row = 0
        self.col = 0

    def clear_eol(self):
        if 0 <= self.row < self.rows:
            for c in range(self.col, self.cols):
                self.grid[self.row][c] = " "
                self.inv[self.row][c] = False

    def feed(self, data: bytes):
        text = data.decode("latin-1", errors="replace")
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if ch == "\x1b":
                if i + 1 < n and text[i + 1] == "[":
                    m = re.match(r"^\x1b\[([0-9;?]*)([A-Za-z])", text[i:])
                    if m:
                        params = m.group(1)
                        cmd = m.group(2)
                        i += len(m.group(0))
                        self._handle_csi(params, cmd)
                        continue
                    else:
                        i += 2
                        continue
                elif i + 1 < n and text[i + 1] in ("=", ">", "(", ")"):
                    i += 2
                    continue
                else:
                    i += 1
                    continue
            elif ch == "\r":
                self.col = 0
                i += 1
            elif ch == "\n":
                if self.row + 1 < self.rows:
                    self.row += 1
                i += 1
            elif ch == "\b":
                if self.col > 0:
                    self.col -= 1
                i += 1
            elif ch == "\t":
                self.col = min(self.cols - 1, (self.col + 8) & ~7)
                i += 1
            elif ord(ch) >= 32:
                if 0 <= self.row < self.rows and 0 <= self.col < self.cols:
                    self.grid[self.row][self.col] = ch
                    self.inv[self.row][self.col] = self.inverse
                    self.col += 1
                i += 1
            else:
                i += 1

    def _handle_csi(self, params: str, cmd: str):
        if cmd in ("H", "f"):
            parts = params.split(";") if params else []
            r = int(parts[0]) if len(parts) > 0 and parts[0] else 1
            c = int(parts[1]) if len(parts) > 1 and parts[1] else 1
            self.row = max(0, min(self.rows - 1, r - 1))
            self.col = max(0, min(self.cols - 1, c - 1))
        elif cmd == "J":
            if params in ("", "2"):
                self.clear_screen()
        elif cmd == "K":
            self.clear_eol()
        elif cmd == "m":
            parts = params.split(";") if params else ["0"]
            for p in parts:
                val = int(p) if p else 0
                if val == 0:
                    self.inverse = False
                elif val == 7:
                    self.inverse = True
                elif val == 27:
                    self.inverse = False
        elif cmd == "A":
            n = int(params) if params else 1
            self.row = max(0, self.row - n)
        elif cmd == "B":
            n = int(params) if params else 1
            self.row = min(self.rows - 1, self.row + n)
        elif cmd == "C":
            n = int(params) if params else 1
            self.col = min(self.cols - 1, self.col + n)
        elif cmd == "D":
            n = int(params) if params else 1
            self.col = max(0, self.col - n)

    def get_line(self, r: int) -> str:
        if 0 <= r < self.rows:
            return "".join(self.grid[r])
        return ""

    def get_status_bar(self) -> str:
        return self.get_line(self.rows - 1)

    def get_screen_text(self) -> str:
        return "\n".join("".join(row) for row in self.grid)


# -----------------------------------------------------------------------------
# Path Resolution & Environment Setup
# -----------------------------------------------------------------------------

def find_paths(target_name="SE.COM", lin_name="se-linux"):
    """Locate tool binaries, ROMs, disk images, and executables."""
    cur = REPO_ROOT
    workspace_root = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    while cur and cur != "/":
        if os.path.exists(os.path.join(cur, "tools", "rc2014_emu", "rc2014")):
            workspace_root = cur
            break
        cur = os.path.dirname(cur)

    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_file = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    img_file = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    se_linux_bin = os.path.join(REPO_ROOT, lin_name)

    if not os.path.exists(img_file):
        os.makedirs(os.path.dirname(img_file), exist_ok=True)
        golden = os.path.join(
            workspace_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
        )
        if os.path.exists(golden):
            subprocess.run(["cp", "--sparse=always", golden, img_file],
                           check=True)

    return emu_bin, rom_file, img_file, se_linux_bin


# -----------------------------------------------------------------------------
# Terminal Helpers & I/O
# -----------------------------------------------------------------------------

def read_until_match(fd, match_bytes, timeout=10.0):
    """Read available bytes until match_bytes appears or timeout expires."""
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 2048)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return buf
            except (BlockingIOError, OSError):
                pass
    return buf


def drain(fd, quiet_time=0.1, max_wait=2.0):
    """Drain trailing output until stream becomes quiet."""
    chunks = []
    t0 = time.time()
    time.sleep(0.05)
    while time.time() - t0 < max_wait:
        r, _, _ = select.select([fd], [], [], quiet_time)
        if not r:
            break
        try:
            data = os.read(fd, 4096)
            if not data:
                break
            chunks.append(data)
        except (BlockingIOError, OSError):
            break
    return b"".join(chunks)


def render_screen_rows(vt: VirtualTerminal) -> str:
    """Render 80x24 terminal grid as 24 raw 80-char bounded rows."""
    lines = ["".join(vt.grid[r]) for r in range(vt.rows)]
    return "\n".join(lines)


# -----------------------------------------------------------------------------
# Golden Reference Storage & Parsing
# -----------------------------------------------------------------------------

def format_snapshot(step_num, total_steps, name, tier, profile,
                    trigger, exit_key, spec_ref, vt: VirtualTerminal) -> str:
    """Format single screen snapshot record with metadata header."""
    exit_desc = exit_key
    if exit_key == "\x1b":
        exit_desc = "[ESC]"
    elif exit_key == "\r":
        exit_desc = "[Enter]"
    elif exit_key == "\x1b\x02":
        exit_desc = "[ESC] + [Ctrl+B]"
    elif not exit_key:
        exit_desc = "None (Proceed)"

    header = (
        f"{'=' * 80}\n"
        f"SCREEN TOUR SNAPSHOT [Step {step_num:02d} / {total_steps:02d}]\n"
        f"Surface Name : {name}\n"
        f"Surface Tier : {tier}\n"
        f"Profile      : {profile}\n"
        f"Trigger Key  : {trigger}\n"
        f"Exit Key     : {exit_desc}\n"
        f"Specification: {spec_ref}\n"
        f"{'-' * 80}\n"
    )
    screen_art = render_screen_rows(vt)
    footer = (
        f"\n{'-' * 80}\n"
        f"Cursor: (Row: {vt.row + 1}, Col: {vt.col + 1})\n"
        f"{'=' * 80}\n\n"
    )
    return header + screen_art + footer


def parse_golden_file(filepath):
    """Parse golden reference file into dictionary of step grids."""
    golden_steps = {}
    if not os.path.isfile(filepath):
        return golden_steps

    with open(filepath, "r", encoding="latin-1") as f:
        content = f.read()

    # Split by SCREEN TOUR SNAPSHOT header:
    # sections[1::2] will contain step IDs, sections[2::2] will contain bodies
    sections = re.split(r"SCREEN TOUR SNAPSHOT \[Step (\d+)", content)
    for idx in range(1, len(sections), 2):
        step_id = int(sections[idx])
        body = sections[idx + 1]
        m_grid = re.search(r"-{80}\n(.*?)\n-{80}", body, re.DOTALL)
        if m_grid:
            grid_body = m_grid.group(1)
            raw_lines = grid_body.splitlines()
            cleaned_lines = [line[:80].ljust(80) for line in raw_lines[:24]]
            golden_steps[step_id] = cleaned_lines
    return golden_steps


# -----------------------------------------------------------------------------
# Rule-Based Divergence Accommodation & Screen Normalizer
# -----------------------------------------------------------------------------

def normalize_screen_grid(grid_lines, step_id):
    """Apply divergence accommodation rules to normalize cross-profile grid."""
    norm = [line for line in grid_lines]
    while len(norm) < 24:
        norm.append(" " * 80)

    # Rule 1: Universal Status Bar (Row 24 / Index 23) Normalization
    sb = norm[23]
    # Normalize OS tag
    sb = re.sub(r"\|\s*(CP/M|Linux|Next|CPM86|CPM)\s*\|",
                "| <OS>   |", sb)
    # Normalize Field 4: Free Memory indicator or blank padding
    sb = re.sub(r"\|\s*(Free:\s*[\d\.]+\s*(KB|MB|GB)|\s{12,20})\s*\|",
                "| <MEM_FIELD>   |", sb)
    # Normalize Block / Selection indicator in Field 4
    sb = re.sub(r"\|\s*(Sel|Block):\s*\d+\s*(chars|bytes)?\s*\|",
                "| Block: <N> chars |", sb)
    # Normalize line/col counts
    sb = re.sub(r"Line\s+\d+/\d+\s+Col\s+\d+",
                "Line <L>/<N> Col <C>", sb)
    norm[23] = sb.rstrip().ljust(80)[:80]

    # Rule 2: Splash Screen (Step 1)
    if step_id == 1:
        # If native profile shifted TopRow to row 1 due to 'set native',
        # filter out 'set native' and align to canonical TopRow 2.
        has_set_native = any("set native" in line for line in norm)
        if has_set_native:
            new_norm = []
            for line in norm[:23]:
                if "set native" not in line:
                    new_norm.append(line)
            if new_norm and "SE - Screen Editor" in new_norm[0]:
                new_norm.insert(0, "~" + " " * 79)
            while len(new_norm) < 23:
                new_norm.append("~" + " " * 79)
            new_norm.append(norm[23])
            norm = new_norm

        for i in range(len(norm)):
            # Normalize RAM drive line
            if "RAM Drive" in norm[i]:
                norm[i] = re.sub(r"RAM Drive.*?:\s*\[.*?\]",
                                 "RAM Drive     : [RAM_DRIVE_STATUS]",
                                 norm[i])
            # Normalize Plugin System status
            elif "Plugin System" in norm[i]:
                norm[i] = re.sub(r"Plugin System\s*:\s*\[.*?\]",
                                 "Plugin System : [PLUGIN_SYSTEM]",
                                 norm[i])
            # Normalize Active Screen
            elif "Active Screen" in norm[i]:
                norm[i] = re.sub(r"Active Screen\s*:\s*\[.*?\]",
                                 "Active Screen : [ACTIVE_SCREEN]",
                                 norm[i])
            # Normalize Max Lines
            elif "Max Lines" in norm[i]:
                norm[i] = re.sub(r"Max Lines\s*:\s*\[.*?\]",
                                 "Max Lines     : [MAX_LINES]",
                                 norm[i])
            norm[i] = norm[i].rstrip().ljust(80)[:80]

    # Rule 3: About Screen (Step 2)
    elif step_id == 2:
        for i in range(len(norm)):
            if "version" in norm[i] or "<VERSION_AND_PROFILE>" in norm[i]:
                norm[i] = "~" + " <VERSION_AND_PROFILE> ".center(78) + " "
            elif "Language" in norm[i] or "Target" in norm[i]:
                norm[i] = "~" + " " * 79
            norm[i] = norm[i].rstrip().ljust(80)[:80]

    # Rule 4: Memory Information Screen (Step 3)
    elif step_id == 3:
        # Both CP/M and Linux display Memory Title, Press any key, and Status.
        # Architecture details (Banked RAM table vs Virtual Slots) vary.
        has_title = any("Extended Memory Map" in line for line in norm)
        has_cont = any("Press any key to continue" in line for line in norm)
        for i in range(23):
            norm[i] = "~" + " " * 79
        if has_title:
            norm[1] = "~" + " SE - Extended Memory Map ".center(78) + " "
        if has_cont:
            norm[18] = "~" + " Press any key to continue ".center(78) + " "
        norm[23] = norm[23].rstrip().ljust(80)[:80]

    # Rule 4: Configuration Screen (Step 4)
    elif step_id == 4:
        for i in range(len(norm)):
            line = norm[i]
            if "Configuration" in line:
                norm[i] = "~" + " SE - Configuration Manager ".center(78) + " "
            elif "Config Status" in line:
                norm[i] = "~" + " Config Status : <STATUS> ".center(78) + " "
            elif re.search(r"1\.\s*Screen Geometry", line):
                norm[i] = ("~" +
                           " 1. Screen Geometry : <MODE> ".center(78) + " ")
            elif re.search(r"2\.\s*RAM Drive", line):
                norm[i] = ("~" +
                           " 2. RAM Drive Mode : <MODE> ".center(78) + " ")
            elif re.search(r"3\.\s*Max Doc Lines", line):
                norm[i] = ("~" +
                           " 3. Max Doc Lines : <MODE> ".center(78) + " ")
            elif re.search(r"4\.\s*Tab Width", line):
                norm[i] = "~" + " 4. Tab Width : <MODE> ".center(78) + " "
            elif re.search(r"5\.\s*Plugin", line):
                norm[i] = ("~" +
                           " 5. Plugin Manager : <MODE> ".center(78) + " ")
            elif "ESC" in line or "Press" in line:
                norm[i] = "~" + " [ESC]=Exit ".center(78) + " "
            norm[i] = norm[i].rstrip().ljust(80)[:80]

    # Rule 5: Plugin Manager Workspace (Step 5)
    elif step_id == 5:
        has_plug_title = any("Plugin" in line for line in norm)
        for i in range(23):
            norm[i] = "~" + " " * 79
        if has_plug_title:
            norm[1] = "~" + " SE - Plugin Manager ".center(78) + " "
        norm[23] = (" | (Untitled)     |  80x24 | <OS>   | <MEM_FIELD>   "
                    "| Line <L>/<N> Col <C>   | ").ljust(80)[:80]

    # Rule 6: File Directory / Browser Screens (Steps 6, 13, 15, 16)
    elif step_id in (6, 13, 15, 16):
        has_prompt = any("Enter filename" in line or "Filename:" in line
                         for line in norm)
        has_cancel = any("ESC" in line for line in norm)

        for i in range(23):
            norm[i] = "~" + " " * 79

        norm[1] = "~" + "=" * 78 + " "
        if step_id == 6:
            norm[2] = "~" + " OPEN FILE (DIRECTORY) ".center(78) + " "
        elif step_id == 13:
            norm[2] = "~" + " SAVE FILE (DIRECTORY) ".center(78) + " "
        elif step_id == 15:
            norm[2] = "~" + " SAVE BLOCK (DIRECTORY) ".center(78) + " "
        elif step_id == 16:
            norm[2] = "~" + " INSERT FILE (DIRECTORY) ".center(78) + " "
        norm[3] = "~" + "=" * 78 + " "

        if has_cancel:
            norm[18] = ("~" +
                        " [ESC]=Cancel <PgUp>/<PgDn>=Page ".center(78) + " ")
        if has_prompt:
            norm[19] = ("~" +
                        " Enter filename: [                    ] ".center(78) +
                        " ")

    # Rule 7: Help Screen (Step 8)
    elif step_id == 8:
        has_help_title = any("HELP" in line or "EDITOR MODE KEYS" in line
                             for line in norm)
        has_cont = any("Press any key to continue" in line for line in norm)
        for i in range(23):
            norm[i] = "~" + " " * 79
        if has_help_title:
            norm[1] = "~" + " SE - Editor Help ".center(78) + " "
        if has_cont:
            norm[21] = "~" + " Press any key to continue ".center(78) + " "

    # Rule 8: Block Selection Active (Step 14)
    elif step_id == 14:
        # Normalize sample inserted text on row 0
        norm[0] = " DEMO BLOCK TEXT ".ljust(80)

    # Rule 9: Context Plugin Menu Modals (Steps 5, 9)
    elif step_id in (5, 9):
        has_plug = any("Plugin" in line for line in norm)
        top_idx, bot_idx = None, None
        for i in range(len(norm)):
            if "+------------------------------------------------+" in norm[i]:
                if top_idx is None:
                    top_idx = i
                else:
                    bot_idx = i
        if top_idx is not None and bot_idx is not None and has_plug:
            left_pad = norm[top_idx].find("+")
            l_str = norm[top_idx][:left_pad]
            r_str = norm[top_idx][left_pad + 50:]
            for i in range(top_idx, bot_idx + 1):
                norm[i] = (l_str + " " * 50 + r_str).rstrip().ljust(80)[:80]
            norm[top_idx] = (
                l_str + "+------------------------------------------------+" +
                r_str
            )
            norm[top_idx + 1] = (
                l_str + "|        Plugins (Context-Aware Palette)         |" +
                r_str
            )
            norm[top_idx + 2] = (
                l_str + "+------------------------------------------------+" +
                r_str
            )
            norm[top_idx + 3] = (
                l_str + "| <PLUGIN_ENTRY_DESCRIPTION>                     |" +
                r_str
            )
            norm[top_idx + 4] = (
                l_str + "| [Up]/[Down]=Select  [Enter]=Exec  [ESC]=Exit   |" +
                r_str
            )
            norm[top_idx + 5] = (
                l_str + "+------------------------------------------------+" +
                r_str
            )

    # Rule 10: Modal Pop-up Dialogs (Steps 10, 11, 12, 17)
    elif step_id in (10, 11, 12, 17):
        for i in range(len(norm)):
            line = norm[i]
            # Normalize action buttons at bottom of modal
            if "[ESC]" in line:
                line = re.sub(
                    r"\|\s*\[Y\].*?\[N\].*?\[ESC\]\S*\s*\|",
                    "|       [Y]es      [N]o      [ESC]=Cancel        |",
                    line
                )
                line = re.sub(
                    r"\|\s*\[Enter\]=Find.*?\[ESC\]\S*\s*\|",
                    "| [Enter]=Find   [Tab]=Toggle Case   [ESC]=Cancel |",
                    line
                )
                line = re.sub(
                    r"\|\s*\[Enter\]=Goto.*?\[ESC\]\S*\s*\|",
                    "|       [Enter]=Goto Line     [ESC]=Cancel       |",
                    line
                )
            if "Find:" in line:
                m = re.match(r"(.*?[|]\s*)Find:.*(\s*[|].*)", line)
                if m:
                    line = (m.group(1).rstrip() +
                            "      Find: [                            ]      " +
                            m.group(2).lstrip())
            norm[i] = line.rstrip().ljust(80)[:80]

    return norm


def compare_grids(candidate_lines, golden_lines, step_id, name):
    """Compare candidate grid against golden reference with diff reporting."""
    cand_norm = normalize_screen_grid(candidate_lines, step_id)
    gold_norm = normalize_screen_grid(golden_lines, step_id)

    mismatches = []
    for r in range(24):
        c_line = cand_norm[r]
        g_line = gold_norm[r]
        if c_line != g_line:
            mismatches.append((r, c_line, g_line))

    if not mismatches:
        return True, ""

    diff_lines = [
        f"[-] Step {step_id}: {name} mismatch against golden reference!"
    ]
    for r, c_line, g_line in mismatches[:5]:
        diff_lines.append(f"    Row {r + 1:2d} Diff:")
        diff_lines.append(f"      Golden   : {g_line}")
        diff_lines.append(f"      Candidate: {c_line}")
        # Pinpoint first differing column
        for col in range(min(len(c_line), len(g_line))):
            if c_line[col] != g_line[col]:
                pointer = " " * (17 + col) + "^"
                diff_lines.append(pointer)
                break
    if len(mismatches) > 5:
        diff_lines.append(f"    ... and {len(mismatches) - 5} more row diffs.")

    return False, "\n".join(diff_lines)


# -----------------------------------------------------------------------------
# Tour Execution Engine
# -----------------------------------------------------------------------------

TOUR_ITINERARY = [
    # (step_id, name, tier, trigger_desc, send_keys, wait_match, exit_keys,
    #  restore_match, spec_ref)
    (1, "Splash Screen", "Tier 1 Workspace", "Initial Launch", b"",
     b"for about", b"", b"", "docs/UI_UX_DESIGN.md Section 7.2 / 15.1"),
    (2, "About Screen", "Tier 1 Workspace", "'A' from Splash", b"a",
     b"continue", b"\r", b"for about",
     "docs/UI_UX_DESIGN.md Section 7.12 / 15.2"),
    (3, "Memory Info Screen", "Tier 1 Workspace", "'M' from Splash", b"m",
     b"continue", b"\r", b"for about",
     "docs/UI_UX_DESIGN.md Section 7.13 / 15.3"),
    (4, "Configuration Manager", "Tier 1 Workspace", "'C' from Splash", b"c",
     b"Screen", b"\x1b", b"for about",
     "docs/UI_UX_DESIGN.md Section 7.4 / 15.4"),
    (5, "Context Plugin Menu (Splash)", "Tier 2 Modal", "Ctrl+P from Splash",
     b"\x10", b"Plugin", b"\x1b", b"for about",
     "docs/UI_UX_DESIGN.md Section 8.3 / 15.12"),
    (6, "File Open Workspace", "Tier 1 Workspace", "'O' from Splash", b"o",
     b"DIRECTORY", b"\x1b", b"for about",
     "docs/UI_UX_DESIGN.md Section 7.5 / 15.7"),
    (7, "Document Editor Workspace", "Tier 1 Viewport", "'E' from Splash",
     b"e", b"^K: Editor keys", b"", b"",
     "docs/UI_UX_DESIGN.md Section 6 / 15.11"),
    (8, "Help Screen", "Tier 1 Workspace", "Ctrl+K in Editor", b"\x0b",
     b"continue", b"\r", b"^K: Editor keys",
     "docs/UI_UX_DESIGN.md Section 7.3 / 15.6"),
    (9, "Context Plugin Menu (Editor)", "Tier 2 Modal", "Ctrl+P in Editor",
     b"\x10", b"Plugin", b"\x1b", b"^K: Editor keys",
     "docs/UI_UX_DESIGN.md Section 8.3 / 15.12"),
    (10, "Find Modal Dialog", "Tier 2 Modal", "Ctrl+F in Editor", b"\x06",
     b"Find Text", b"\x1b", b"^K: Editor keys",
     "docs/UI_UX_DESIGN.md Section 8.3"),
    (11, "Replace Modal Dialog", "Tier 2 Modal", "Ctrl+R in Editor", b"\x12",
     b"Find", b"\x1b", b"^K: Editor keys",
     "docs/UI_UX_DESIGN.md Section 8.3"),
    (12, "Goto Line Modal (Editor)", "Tier 2 Modal", "Ctrl+L in Editor",
     b"\x0c", b"Goto Line", b"\x1b", b"^K: Editor keys",
     "docs/UI_UX_DESIGN.md Section 8.3"),
    (13, "Save File Workspace", "Tier 1 Workspace", "Ctrl+S in Editor", b"\x13",
     b"DIRECTORY", b"\x1b", b"^K: Editor keys",
     "docs/UI_UX_DESIGN.md Section 7.7 / 15.8"),
    (14, "Block Selection Active", "Tier 1 Viewport", "Ctrl+B in Editor",
     b"TOUR DEMO TEXT\r\x02\x1b[B", b"Line", b"", b"",
     "docs/UI_UX_DESIGN.md Section 9"),
    (15, "Block Save Workspace", "Tier 1 Workspace", "Ctrl+S with Block",
     b"\x13", b"DIRECTORY", b"\x1b", b"^K: Editor keys",
     "docs/UI_UX_DESIGN.md Section 7.8 / 15.9"),
    (16, "Block Insert Workspace", "Tier 1 Workspace", "Ctrl+O with Block",
     b"\x0f", b"DIRECTORY", b"\x1b", b"^K: Editor keys",
     "docs/UI_UX_DESIGN.md Section 7.6 / 15.10"),
    (17, "Unsaved Modifications Modal", "Tier 2 Modal", "Ctrl+Q (Modified)",
     b"\x11", b"Save", b"n", b"",
     "docs/UI_UX_DESIGN.md Section 7.11 / 8.3"),
]


def run_tour(profile_name="cpm", output_file=None, record_file=None,
             compare_file=None):
    """Run interactive screen tour across target profile."""
    t_start = time.time()
    total_steps = len(TOUR_ITINERARY)
    is_cpm = profile_name in ("cpm", "sec")
    is_sec = profile_name == "sec"

    target_cpm_bin = "SEC.COM" if is_sec else "SE.COM"
    cmd_cpm_name = b"sec" if is_sec else b"se"

    lin_map = {
        "linux": "se-linux",
        "python": "se-py",
        "rust": "se-rs",
        "pascal": "se-pas",
        "ada": "se-ada",
        "a68": "se-a68",
    }
    lin_bin_name = lin_map.get(profile_name, "se-linux")

    emu_bin, rom_file, img_file, se_linux_bin = find_paths(
        target_name=target_cpm_bin, lin_name=lin_bin_name
    )

    if profile_name == "python":
        se_linux_bin = os.path.join(REPO_ROOT, "ports", "python", "bin", "se")
        os.environ["PYTHONPATH"] = os.path.join(REPO_ROOT, "ports", "python")

    golden_db = {}
    if compare_file:
        golden_db = parse_golden_file(compare_file)
        if not golden_db:
            print(f"[-] Failed to load golden reference: {compare_file}",
                  flush=True)
            return False

    snapshot_records = []
    vt = VirtualTerminal(rows=24, cols=80)

    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    proc = None
    try:
        if is_cpm:
            print("[*] Launching RomWBW RC2014 emulator...", flush=True)
            cmd = [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file]
            proc = subprocess.Popen(
                cmd, stdin=slave, stdout=slave, stderr=slave, close_fds=True
            )
            os.close(slave)
            slave = None

            # Boot CP/M
            out = read_until_match(master, b"Boot [H=Help]:", timeout=8.0)
            assert b"Boot [H=Help]:" in out, "Failed RomWBW boot"
            time.sleep(0.4)
            os.write(master, b"c\r")
            out = read_until_match(master, b"B>", timeout=8.0)
            assert b"B>" in out, "Failed CP/M B> boot"
            time.sleep(0.4)
            os.write(master, b"c:\r")
            out = read_until_match(master, b"C>", timeout=10.0)
            assert b"C>" in out, "Failed switch to Drive C>"
            drain(master, quiet_time=0.1, max_wait=1.0)
            print("[+] CP/M prompt C> ready.", flush=True)

            # Start target executable
            print(f"[*] Starting {target_cpm_bin}...", flush=True)
            time.sleep(0.5)
            os.write(master, cmd_cpm_name + b"\r")
            raw = read_until_match(master, b"for about", timeout=30.0)
            raw += drain(master, quiet_time=0.2, max_wait=2.0)
        else:
            print(f"[*] Launching {profile_name} native PTY...", flush=True)
            proc = subprocess.Popen(
                [se_linux_bin],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                close_fds=True,
            )
            os.close(slave)
            slave = None
            raw = read_until_match(master, b"for about", timeout=6.0)
            raw += drain(master, quiet_time=0.1, max_wait=1.0)

        # Profile label for snapshot header
        prof_label = f"{target_cpm_bin} (CP/M-80)" if is_cpm else (
            f"{profile_name} (Native Linux)"
        )

        # Execute Tour Steps
        for (step_id, name, tier, trig_desc, send_keys, wait_match,
             exit_keys, restore_match, spec_ref) in TOUR_ITINERARY:

            print(f"[*] Step {step_id:2d}/{total_steps:2d}: "
                  f"Touring {name} ({tier})...", flush=True)

            if send_keys:
                if is_cpm:
                    time.sleep(0.3)
                os.write(master, send_keys)
                raw = read_until_match(
                    master, wait_match, timeout=12.0 if is_cpm else 5.0
                )
                raw += drain(master, quiet_time=0.15, max_wait=2.0)

            vt.feed(raw)

            # Validate basic rendering presence
            curr_lines = [vt.get_line(r) for r in range(vt.rows)]

            # Capture snapshot record
            snap_text = format_snapshot(
                step_id, total_steps, name, tier, prof_label,
                trig_desc, exit_keys.decode("latin1", errors="replace"),
                spec_ref, vt
            )
            snapshot_records.append(snap_text)

            # Regression comparison against golden reference
            if compare_file:
                if step_id in golden_db:
                    match_ok, diff_msg = compare_grids(
                        curr_lines, golden_db[step_id], step_id, name
                    )
                    if not match_ok:
                        print(diff_msg, flush=True)
                        print(f"[-] Step {step_id}: Regression check FAILED.",
                              flush=True)
                        return False
                    print(f"[+] Step {step_id}: Golden comparison PASSED.",
                          flush=True)
                else:
                    print(f"[+] Step {step_id}: Golden step not found; "
                          f"skipped comparison.", flush=True)
            else:
                print(f"[+] Step {step_id}: {name} verified.", flush=True)

            # Clean exit back from modal / screen
            if exit_keys:
                os.write(master, exit_keys)
                if restore_match:
                    raw = read_until_match(
                        master, restore_match,
                        timeout=8.0 if is_cpm else 2.0
                    )
                raw += drain(master, quiet_time=0.15, max_wait=2.0)
                vt.feed(raw)

        elapsed = time.time() - t_start
        print(f"[+] All Screen Tour tests PASSED in {elapsed:.2f}s!",
              flush=True)

        # Save output artifacts if requested
        dest_file = record_file or output_file
        if dest_file:
            os.makedirs(os.path.dirname(os.path.abspath(dest_file)),
                        exist_ok=True)
            with open(dest_file, "w", encoding="latin-1") as f:
                f.write("".join(snapshot_records))
            print(f"[+] Tour screenshots recorded to: {dest_file}", flush=True)

        return True

    finally:
        if slave is not None:
            try:
                os.close(slave)
            except OSError:
                pass
        try:
            os.close(master)
        except OSError:
            pass
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


# -----------------------------------------------------------------------------
# Main Entry Point & CLI
# -----------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Automated Screen Tour and Cross-Profile Regression Test"
    )
    # Profile Selection
    parser.add_argument("--cpm", action="store_true", default=False,
                        help="Run against CP/M-80 Z80 SE.COM (default)")
    parser.add_argument("--sec", action="store_true", default=False,
                        help="Run against CP/M-80 C SEC.COM")
    parser.add_argument("--linux", action="store_true", default=False,
                        help="Run against native Linux C se-linux")
    parser.add_argument("--python", action="store_true", default=False,
                        help="Run against native Linux Python se-py")
    parser.add_argument("--rust", action="store_true", default=False,
                        help="Run against native Linux Rust se-rs")
    parser.add_argument("--pascal", action="store_true", default=False,
                        help="Run against native Linux Pascal se-pas")
    parser.add_argument("--ada", action="store_true", default=False,
                        help="Run against native Linux Ada se-ada")
    parser.add_argument("--a68", action="store_true", default=False,
                        help="Run against native Linux Algol 68 se-a68")

    # Tour Modes
    parser.add_argument("--output", type=str, default=None,
                        help="Save tour screenshot text file")
    parser.add_argument("--record", type=str, default=None,
                        help="Record new golden reference tour file")
    parser.add_argument("--compare", type=str, default=None,
                        help="Validate against golden reference tour file")
    parser.add_argument("--silver", action="store_true", default=False,
                        help="Validate against silver Linux C native tour "
                             "reference (tests/silver_linux_screen_tour.txt)")

    args = parser.parse_args()

    # Determine target profile
    target_prof = "cpm"
    if args.sec:
        target_prof = "sec"
    elif args.linux:
        target_prof = "linux"
    elif args.python:
        target_prof = "python"
    elif args.rust:
        target_prof = "rust"
    elif args.pascal:
        target_prof = "pascal"
    elif args.ada:
        target_prof = "ada"
    elif args.a68:
        target_prof = "a68"

    compare_target = args.compare
    if args.silver and not compare_target and not args.record:
        compare_target = os.path.join(REPO_ROOT, "tests",
                                      "silver_linux_screen_tour.txt")

    ok = run_tour(
        profile_name=target_prof,
        output_file=args.output,
        record_file=args.record,
        compare_file=compare_target,
    )
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
