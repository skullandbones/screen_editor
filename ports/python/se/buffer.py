"""
Document buffer, line storage, and text editing engine for SE editor.
Enforces 120-column line limits, block selection, and file streaming.
"""

import os
from typing import List, Optional, Tuple

MAX_LINE_CHARS = 1000
MAX_INPUT_LINE_CHARS = 1000
MAX_LINE_LENGTH = MAX_LINE_CHARS
LINE_JOIN_LIMIT = MAX_INPUT_LINE_CHARS


def calc_visual_col(line: str, cur_col: int, tab_width: int = 8) -> int:
    """
    Map buffer byte offset cur_col to 0-indexed document visual column.
    Expands tab characters (0x09) to tab stops according to tab_width.
    """
    vis_col = 0
    line_len = len(line)
    limit = max(0, min(cur_col, line_len))
    for i in range(limit):
        if line[i] == "\t":
            vis_col += tab_width - (vis_col % tab_width)
        else:
            vis_col += 1
    if cur_col > line_len:
        vis_col += cur_col - line_len
    return min(vis_col, MAX_LINE_CHARS)


def expand_tabs_visual(line: str, tab_width: int = 8) -> str:
    """
    Expand tab characters in line into visual space for terminal display.
    """
    result = []
    vis_col = 0
    for ch in line:
        if ch == "\t":
            spaces = tab_width - (vis_col % tab_width)
            result.append(" " * spaces)
            vis_col += spaces
        else:
            result.append(ch)
            vis_col += 1
    return "".join(result)


def adjust_col_to_target(
    line: str, target_col: int, tab_width: int = 8
) -> int:
    """
    Compute buffer column offset aligned with target visual column
    according to docs/UI_UX_DESIGN.md Section 6.4 algorithm.
    """
    char_idx = 0
    vis_acc = 0
    while char_idx < len(line) and vis_acc < target_col:
        if line[char_idx] == "\t":
            spaces = tab_width - (vis_acc % tab_width)
            vis_acc += spaces
            char_idx += 1
        else:
            vis_acc += 1
            char_idx += 1
    return char_idx


class DocumentBuffer:
    """
    Manages document lines, cursor positioning, and block selections.
    """

    def __init__(
        self, filename: Optional[str] = None, tab_width: int = 8
    ):
        self.filename: str = filename if filename else "(Untitled)"
        self.has_file: bool = bool(filename)
        self.lines: List[str] = [""]
        self.cursor_row: int = 0
        self.cursor_col: int = 0
        self.target_col: int = 0
        self.top_row: int = 0
        self.pan_col: int = 0
        self.tab_width: int = tab_width
        self.modified: bool = False
        self.format_cpm: bool = False  # False = Linux LF, True = CP/M CRLF
        self.clipboard: str = ""

        # Block selection state: 0 = none, 1 = dynamic, 2 = solidified
        self.block_active: int = 0
        self.block_start_row: int = 0
        self.block_start_col: int = 0
        self.block_end_row: int = 0
        self.block_end_col: int = 0
        self.overwrite_mode: bool = False

    @property
    def total_lines(self) -> int:
        """Return total number of lines in the document."""
        return len(self.lines)

    @property
    def current_line(self) -> str:
        """Return text of line currently under the cursor."""
        if 0 <= self.cursor_row < len(self.lines):
            return self.lines[self.cursor_row]
        return ""

    def get_line(self, row: int) -> str:
        """Get text of line at 0-based row index."""
        if 0 <= row < len(self.lines):
            return self.lines[row]
        return ""

    def set_line(self, row: int, text: str):
        """Set text of line at 0-based row index."""
        if 0 <= row < len(self.lines):
            self.lines[row] = text[:MAX_LINE_LENGTH]
            self.modified = True

    def get_visual_col(self, col: Optional[int] = None) -> int:
        """Return visual column for cursor_col or specified col."""
        c = self.cursor_col if col is None else col
        return calc_visual_col(self.current_line, c, self.tab_width)

    def adjust_col_to_target(self, target_vis_col: Optional[int] = None):
        """
        Adjust cursor_col to align with sticky target_col visual column.
        """
        target = self.target_col if target_vis_col is None else target_vis_col
        self.cursor_col = adjust_col_to_target(
            self.current_line, target, self.tab_width
        )

    def update_pan(self, view_cols: int):
        """
        Calculate horizontal viewport pan offset [Pan +40] based on visual col
        and lookahead edge trigger according to docs/UI_UX_DESIGN.md §6.6.
        """
        if view_cols >= MAX_LINE_LENGTH:
            self.pan_col = 0
            return

        vis_col = self.get_visual_col()

        # 1. Pan Right
        while vis_col >= self.pan_col + view_cols:
            self.pan_col += 40

        # Lookahead Edge Trigger: if at VIEW_RIGHT_COL - 1 and active line
        # continues beyond CUR_COL (character at CUR_COL and next are non-null)
        view_right = self.pan_col + view_cols
        if (
            vis_col == view_right - 1
            and self.cursor_col + 1 < len(self.current_line)
        ):
            self.pan_col += 40

        # 2. Pan Left
        if self.pan_col > 0 and vis_col <= self.pan_col:
            if vis_col <= 0:
                self.pan_col = 0
            else:
                self.pan_col = max(0, ((vis_col - 1) // 40) * 40)

    def insert_char(self, ch: str) -> bool:
        """
        Insert a printable character at cursor position.
        Enforces 1,000-character maximum line capacity limit.
        """
        line = self.current_line
        col = min(len(line), self.cursor_col)
        if self.overwrite_mode and ch != "\t" and col < len(line):
            new_line = line[:col] + ch + line[col + 1 :]
        else:
            if len(line) >= MAX_LINE_CHARS:
                return False
            new_line = line[:col] + ch + line[col:]
        self.lines[self.cursor_row] = new_line
        self.cursor_col = col + 1
        self.target_col = self.get_visual_col()
        self.modified = True
        return True

    def split_line(self) -> bool:
        """
        Split current line at cursor position (Enter key).
        """
        line = self.current_line
        col = min(len(line), self.cursor_col)
        left = line[:col]
        right = line[col:]

        self.lines[self.cursor_row] = left
        self.lines.insert(self.cursor_row + 1, right)
        self.cursor_row += 1
        self.cursor_col = 0
        self.target_col = 0
        self.modified = True
        return True

    def delete_char(self) -> bool:
        """
        Delete character under cursor (Delete key).
        If at end of line, joins current line with next line if within limits.
        """
        line = self.current_line
        if self.cursor_col < len(line):
            self.lines[self.cursor_row] = (
                line[: self.cursor_col] + line[self.cursor_col + 1 :]
            )
            self.target_col = self.get_visual_col()
            self.modified = True
            return True

        # At end of line: join with next line
        if self.cursor_row < len(self.lines) - 1:
            next_line = self.lines[self.cursor_row + 1]
            if len(line) + len(next_line) <= LINE_JOIN_LIMIT:
                self.cursor_col = len(line)
                self.lines[self.cursor_row] = line + next_line
                self.lines.pop(self.cursor_row + 1)
                self.target_col = self.get_visual_col()
                self.modified = True
                return True
        return False

    def backspace(self) -> bool:
        """
        Delete character preceding cursor (Backspace key).
        If at column 0, joins current line with previous line.
        """
        if self.cursor_col > 0:
            line = self.current_line
            col = min(len(line), self.cursor_col)
            self.lines[self.cursor_row] = line[: col - 1] + line[col:]
            self.cursor_col = col - 1
            self.target_col = self.get_visual_col()
            self.modified = True
            return True

        # At column 0: join with previous line
        if self.cursor_row > 0:
            prev_line = self.lines[self.cursor_row - 1]
            cur_line = self.current_line
            if len(prev_line) + len(cur_line) <= LINE_JOIN_LIMIT:
                join_col = len(prev_line)
                self.lines[self.cursor_row - 1] = prev_line + cur_line
                self.lines.pop(self.cursor_row)
                self.cursor_row -= 1
                self.cursor_col = join_col
                self.target_col = self.get_visual_col()
                self.modified = True
                return True
        return False

    def move_left(self):
        """Move cursor left one column or wrap to end of previous line."""
        if self.cursor_col > 0:
            self.cursor_col -= 1
        elif self.cursor_row > 0:
            self.cursor_row -= 1
            self.cursor_col = len(self.lines[self.cursor_row])
        self.target_col = self.get_visual_col()

    def move_right(self):
        """Move cursor right one column or wrap to start of next line."""
        line_len = len(self.current_line)
        if self.cursor_col < line_len:
            self.cursor_col += 1
        elif self.cursor_row < len(self.lines) - 1:
            self.cursor_row += 1
            self.cursor_col = 0
        self.target_col = self.get_visual_col()

    def move_up(self):
        """Move cursor up one line, preserving target column."""
        if self.cursor_row > 0:
            self.cursor_row -= 1
            self.adjust_col_to_target()

    def move_down(self):
        """Move cursor down one line, preserving target column."""
        if self.cursor_row < len(self.lines) - 1:
            self.cursor_row += 1
            self.adjust_col_to_target()

    def move_home(self):
        """Move cursor to beginning of current line."""
        self.cursor_col = 0
        self.target_col = 0

    def move_end(self):
        """Move cursor to end of current line."""
        self.cursor_col = len(self.current_line)
        self.target_col = self.get_visual_col()

    def move_top(self):
        """Jump to top of document (Line 1, Col 0)."""
        self.cursor_row = 0
        self.cursor_col = 0
        self.target_col = 0
        self.top_row = 0

    def move_bottom(self):
        """Jump to bottom of document (Last Line, Col 0)."""
        self.cursor_row = max(0, len(self.lines) - 1)
        self.cursor_col = 0
        self.target_col = 0

    def page_up(self, page_size: int):
        """Navigate up by page_size lines."""
        self.cursor_row = max(0, self.cursor_row - page_size)
        self.adjust_col_to_target()

    def page_down(self, page_size: int):
        """Navigate down by page_size lines."""
        self.cursor_row = min(len(self.lines) - 1, self.cursor_row + page_size)
        self.adjust_col_to_target()

    def toggle_block(self):
        """Toggle block selection state (Ctrl+B)."""
        if self.block_active == 0:
            self.block_active = 1
            self.block_start_row = self.cursor_row
            self.block_start_col = self.cursor_col
            self.block_end_row = self.cursor_row
            self.block_end_col = self.cursor_col
        else:
            self.block_active = 0

    def cancel_block(self):
        """Cancel active block selection."""
        self.block_active = 0

    def solidify_block(self):
        """Solidify dynamic block selection to locked bounds."""
        if self.block_active == 1:
            sr, sc, er, ec = self.get_normalized_block()
            self.block_start_row = sr
            self.block_start_col = sc
            self.block_end_row = er
            self.block_end_col = ec
            self.block_active = 2

    def get_normalized_block(self) -> Tuple[int, int, int, int]:
        """
        Return normalized (start_row, start_col, end_row, end_col)
        where start <= end. Dynamic blocks follow the active cursor.
        """
        if self.block_active == 2:
            return (
                self.block_start_row,
                self.block_start_col,
                self.block_end_row,
                self.block_end_col,
            )

        r1, c1 = self.block_start_row, self.block_start_col
        r2, c2 = self.cursor_row, self.cursor_col

        if r1 < r2 or (r1 == r2 and c1 <= c2):
            return r1, c1, r2, c2
        elif r1 > r2:
            return r2, c2 + 1, r1, c1 + 1
        else:
            return r1, c2 + 1, r1, c1 + 1

    def get_selected_text(self) -> str:
        """Return selected block text without modifying clipboard."""
        if self.block_active == 0:
            return ""
        r1, c1, r2, c2 = self.get_normalized_block()
        if r1 == r2:
            return self.lines[r1][c1:c2]
        parts = [self.lines[r1][c1:]]
        for r in range(r1 + 1, r2):
            parts.append(self.lines[r])
        parts.append(self.lines[r2][:c2])
        return "\n".join(parts)

    def is_cursor_in_block(
        self, row: Optional[int] = None, col: Optional[int] = None
    ) -> bool:
        """Check if given or current cursor position is inside active block."""
        if self.block_active == 0:
            return False
        r = self.cursor_row if row is None else row
        c = self.cursor_col if col is None else col
        r1, c1, r2, c2 = self.get_normalized_block()
        if r < r1 or r > r2:
            return False
        if r1 == r2:
            return c1 <= c < c2
        if r == r1:
            return c >= c1
        if r == r2:
            return c < c2
        return True

    def copy_block_to_cursor(self) -> bool:
        """
        Direct in-place copy: copy marked block directly to cursor position.
        Does not use an intermediary clipboard (UI_UX_DESIGN.md Section 9.3).
        """
        if self.block_active == 0:
            return False
        if self.block_active == 1:
            self.solidify_block()

        r1, c1, r2, c2 = self.get_normalized_block()
        if self.is_cursor_in_block():
            return False

        text = self.get_selected_text()
        if not text:
            return False

        orig_cur_row = self.cursor_row
        orig_cur_col = self.cursor_col

        parts = text.split("\n")
        lines_added = len(parts) - 1

        if lines_added == 0:
            line = self.current_line
            col = min(len(line), self.cursor_col)
            rem = MAX_LINE_LENGTH - len(line)
            to_insert = parts[0][:rem]
            self.lines[self.cursor_row] = (
                line[:col] + to_insert + line[col:]
            )[:MAX_LINE_LENGTH]
            self.cursor_col = col + len(to_insert)
            self.target_col = self.get_visual_col()
        else:
            line = self.current_line
            col = min(len(line), self.cursor_col)
            prefix = line[:col]
            suffix = line[col:]
            self.lines[self.cursor_row] = (prefix + parts[0])[:MAX_LINE_LENGTH]
            for i in range(1, len(parts) - 1):
                self.lines.insert(
                    self.cursor_row + i, parts[i][:MAX_LINE_LENGTH]
                )
            last_idx = self.cursor_row + len(parts) - 1
            self.lines.insert(
                last_idx, (parts[-1] + suffix)[:MAX_LINE_LENGTH]
            )
            self.cursor_row = last_idx
            self.cursor_col = len(parts[-1])
            self.target_col = self.get_visual_col()

        # Adjust source block coordinates if copy was inserted before/on block
        if orig_cur_row < r1:
            if lines_added > 0:
                self.block_start_row = r1 + lines_added
                self.block_end_row = r2 + lines_added
                self.block_start_col = c1
                self.block_end_col = c2
        elif orig_cur_row == r1 and orig_cur_col <= c1:
            if lines_added > 0:
                shift_col = len(parts[-1]) + (c1 - orig_cur_col)
                self.block_start_row = r1 + lines_added
                self.block_start_col = shift_col
                self.block_end_row = r2 + lines_added
                if r1 == r2:
                    self.block_end_col = len(parts[-1]) + (c2 - orig_cur_col)
                else:
                    self.block_end_col = c2
            else:
                span = len(parts[0])
                self.block_start_row = r1
                self.block_start_col = c1 + span
                self.block_end_row = r2
                self.block_end_col = c2 + span

        self.modified = True
        return True

    def move_block_to_cursor(self) -> bool:
        """
        Direct in-place move: relocate marked block directly to cursor.
        Does not use an intermediary clipboard (UI_UX_DESIGN.md Section 9.3).
        """
        if self.block_active == 0:
            return False
        if self.block_active == 1:
            self.solidify_block()

        if self.is_cursor_in_block():
            return False

        move_dest_row = self.cursor_row
        move_dest_col = self.cursor_col
        r1, c1, r2, c2 = self.get_normalized_block()

        dest_is_before = (
            move_dest_row < r1 or (move_dest_row == r1 and move_dest_col < c1)
        )

        # 1. Copy block to destination
        if not self.copy_block_to_cursor():
            return False

        # 2. Delete original block
        if dest_is_before:
            # Source block coordinates were shifted by copy_block_to_cursor
            self.delete_block()
            self.cursor_row = move_dest_row
            self.cursor_col = move_dest_col
        else:
            # Source block is before destination. Restore source bounds
            self.block_start_row = r1
            self.block_start_col = c1
            self.block_end_row = r2
            self.block_end_col = c2
            self.block_active = 2
            self.delete_block()

            if r1 == r2:
                if move_dest_row == r1:
                    blk_len = c2 - c1
                    self.cursor_row = move_dest_row
                    self.cursor_col = max(0, move_dest_col - blk_len)
                else:
                    self.cursor_row = move_dest_row
                    self.cursor_col = move_dest_col
            else:
                k = r2 - r1
                self.cursor_row = max(0, move_dest_row - k)
                self.cursor_col = move_dest_col

        # 3. Restore solidified block around the moved text at destination
        self.block_active = 2
        self.block_start_row = self.cursor_row
        self.block_start_col = self.cursor_col
        if r1 == r2:
            self.block_end_row = self.cursor_row
            self.block_end_col = self.cursor_col + (c2 - c1)
        else:
            k = r2 - r1
            self.block_end_row = self.cursor_row + k
            self.block_end_col = c2

        self.target_col = self.get_visual_col()
        self.modified = True
        return True

    def copy_block(self) -> str:
        """Copy selected block text into clipboard buffer."""
        if self.block_active == 0:
            return ""
        if self.block_active == 1:
            self.solidify_block()
        text = self.get_selected_text()
        self.clipboard = text
        return text

    def save_block(
        self, path: str, format_cpm: Optional[bool] = None
    ) -> bool:
        """
        Save selected block text to target file without modifying document.
        """
        if self.block_active == 0:
            return False
        if self.block_active == 1:
            self.solidify_block()
        if format_cpm is None:
            format_cpm = self.format_cpm

        r1, c1, r2, c2 = self.get_normalized_block()
        if r1 == r2:
            parts = [self.lines[r1][c1:c2]]
        else:
            parts = [self.lines[r1][c1:]]
            for r in range(r1 + 1, r2):
                parts.append(self.lines[r])
            parts.append(self.lines[r2][:c2])

        sep = b"\r\n" if format_cpm else b"\n"
        try:
            with open(path, "wb") as f:
                for idx, line in enumerate(parts):
                    if idx > 0:
                        f.write(sep)
                    f.write(line.encode("ascii", errors="replace"))
                if format_cpm:
                    f.write(b"\x1a")
            return True
        except OSError:
            return False

    def delete_block(self) -> bool:
        """
        Delete selected block text without modifying clipboard buffer.
        """
        if self.block_active == 0:
            return False
        if self.block_active == 1:
            self.solidify_block()
        r1, c1, r2, c2 = self.get_normalized_block()
        if r1 == r2:
            line = self.lines[r1]
            self.lines[r1] = line[:c1] + line[c2:]
        else:
            first = self.lines[r1][:c1]
            last = self.lines[r2][c2:]
            combined = first + last
            del self.lines[r1 + 1 : r2 + 1]
            self.lines[r1] = combined[:MAX_LINE_LENGTH]

        if not self.lines:
            self.lines = [""]
        self.cursor_row = r1
        self.cursor_col = c1
        self.target_col = self.get_visual_col()
        self.block_active = 0
        self.modified = True
        return True

    def cut_block(self) -> str:
        """Cut selected block text, deleting it from document."""
        if self.block_active == 0:
            return ""
        text = self.copy_block()
        self.delete_block()
        return text

    def paste_block(self) -> bool:
        """Paste clipboard text at cursor position."""
        if not self.clipboard:
            return False
        parts = self.clipboard.split("\n")
        if len(parts) == 1:
            line = self.current_line
            col = min(len(line), self.cursor_col)
            rem = MAX_LINE_LENGTH - len(line)
            to_insert = parts[0][:rem]
            self.lines[self.cursor_row] = (
                line[:col] + to_insert + line[col:]
            )[:MAX_LINE_LENGTH]
            self.cursor_col = col + len(to_insert)
            self.target_col = self.get_visual_col()
        else:
            line = self.current_line
            col = min(len(line), self.cursor_col)
            prefix = line[:col]
            suffix = line[col:]
            self.lines[self.cursor_row] = (prefix + parts[0])[:MAX_LINE_LENGTH]
            for i in range(1, len(parts) - 1):
                self.lines.insert(
                    self.cursor_row + i, parts[i][:MAX_LINE_LENGTH]
                )
            last_idx = self.cursor_row + len(parts) - 1
            self.lines.insert(
                last_idx, (parts[-1] + suffix)[:MAX_LINE_LENGTH]
            )
            self.cursor_row = last_idx
            self.cursor_col = len(parts[-1])
            self.target_col = self.get_visual_col()

        self.modified = True
        return True

    def insert_file(self, path: str) -> bool:
        """
        Insert disk file contents into document buffer at cursor position.
        """
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "rb") as f:
                content = f.read()
            content = content.split(b"\x1a")[0]
            if b"\r\n" in content:
                raw_lines = content.split(b"\r\n")
            else:
                raw_lines = content.split(b"\n")
            if raw_lines and raw_lines[-1] == b"":
                raw_lines.pop()
            if not raw_lines:
                return True
            parts = [
                ln.decode("ascii", errors="replace")[:MAX_LINE_LENGTH]
                for ln in raw_lines
            ]
            if len(parts) == 1:
                line = self.current_line
                col = min(len(line), self.cursor_col)
                rem = MAX_LINE_LENGTH - len(line)
                to_insert = parts[0][:rem]
                self.lines[self.cursor_row] = (
                    line[:col] + to_insert + line[col:]
                )[:MAX_LINE_LENGTH]
                self.cursor_col = col + len(to_insert)
                self.target_col = self.get_visual_col()
            else:
                line = self.current_line
                col = min(len(line), self.cursor_col)
                prefix = line[:col]
                suffix = line[col:]
                self.lines[self.cursor_row] = (
                    prefix + parts[0]
                )[:MAX_LINE_LENGTH]
                for i in range(1, len(parts) - 1):
                    self.lines.insert(
                        self.cursor_row + i, parts[i][:MAX_LINE_LENGTH]
                    )
                last_idx = self.cursor_row + len(parts) - 1
                self.lines.insert(
                    last_idx, (parts[-1] + suffix)[:MAX_LINE_LENGTH]
                )
                self.cursor_row = last_idx
                self.cursor_col = len(parts[-1])
                self.target_col = self.get_visual_col()

            self.modified = True
            return True
        except OSError:
            return False

    def load_file(self, path: str) -> bool:
        """
        Load document from filesystem, auto-detecting CRLF vs LF format.
        """
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "rb") as f:
                content = f.read()

            # Strip EOF marker (Ctrl+Z / 0x1A) common in CP/M text files
            content = content.split(b"\x1a")[0]

            # Detect line format
            if b"\r\n" in content:
                self.format_cpm = True
                lines = content.split(b"\r\n")
            else:
                self.format_cpm = False
                lines = content.split(b"\n")

            # Remove trailing empty item from final newline
            if lines and lines[-1] == b"":
                lines.pop()

            self.lines = [
                ln.decode("ascii", errors="replace")[:MAX_LINE_LENGTH]
                for ln in lines
            ]
            if not self.lines:
                self.lines = [""]

            self.filename = os.path.basename(path)
            self.has_file = True
            self.cursor_row = 0
            self.cursor_col = 0
            self.target_col = 0
            self.top_row = 0
            self.pan_col = 0
            self.modified = False
            self.block_active = 0
            return True
        except OSError:
            return False

    def save_file(self, path: str, format_cpm: Optional[bool] = None) -> bool:
        """
        Save document to filesystem using requested or detected line format.
        """
        if format_cpm is None:
            format_cpm = self.format_cpm

        sep = b"\r\n" if format_cpm else b"\n"
        try:
            with open(path, "wb") as f:
                for line in self.lines:
                    f.write(line.encode("ascii", errors="replace") + sep)
                if format_cpm:
                    f.write(b"\x1a")  # CP/M EOF marker

            self.filename = os.path.basename(path)
            self.has_file = True
            self.format_cpm = format_cpm
            self.modified = False
            return True
        except OSError:
            return False
