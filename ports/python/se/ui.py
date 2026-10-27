"""
UI rendering engine, universal status bar, and surface taxonomy for SE editor.
Enforces column 0 tilde discipline, viewport clipping, and screen centering.
"""

import os
from typing import List, Optional, Tuple
from se.buffer import (
    DocumentBuffer,
    calc_visual_col,
    expand_tabs_visual,
)
from se.terminal import Terminal


def compute_centering(
    screen_cols: int, screen_rows: int, content_w: int, content_h: int
) -> Tuple[int, int]:
    """
    Calculate top row and left column for centered content blocks.
    Available rows exclude the bottom status bar row (HOST_ROWS).
    """
    avail_rows = max(1, screen_rows - 1)
    top_row = max(1, (avail_rows - content_h) // 2 + 1)
    left_col = max(2, (screen_cols - content_w) // 2 + 1)
    return top_row, left_col


class UIRenderer:
    """
    Coordinates terminal rendering for editor, workspaces, and status bar.
    """

    def __init__(self, terminal: Terminal):
        self.term = terminal

    def render_status_bar(
        self,
        buf: DocumentBuffer,
        geometry_str: str = "80x24",
        status_msg: Optional[str] = None,
        is_editor: bool = True,
    ):
        """
        Render universal status bar on bottom row (HOST_ROWS).
        Guaranteed to appear on all screens without a column 0 tilde.
        """
        cols = self.term.cols
        rows = self.term.rows

        # Filename section (padded and truncated to 14 chars)
        mod_char = "*" if buf.modified else " "
        raw_name = buf.filename + mod_char
        name_field = f"| {raw_name:<14.14} |"

        # Geometry and format fields (8 chars each)
        geom_field = f" {geometry_str:>6} |"
        fmt_str = "CP/M " if buf.format_cpm else "Linux"
        fmt_field = f" {fmt_str} |"

        # Field 4 (Help Hint / Context, 18 chars)
        if not is_editor:
            help_field = "                 |"
        elif getattr(buf, "overwrite_mode", False):
            help_field = " Overwrite mode  |"
        else:
            help_field = " ^K: Editor keys |"

        # Cursor, pan position, and block mode field (Field 5)
        cur_line = buf.cursor_row + 1
        tot_lines = buf.total_lines
        cur_col = buf.get_visual_col()
        pan_str = f" [Pan +{buf.pan_col}]" if buf.pan_col > 0 else ""
        if buf.block_active == 1:
            blk_str = " [SEL]"
        elif buf.block_active == 2:
            blk_str = " [BLK LOCK]"
        else:
            blk_str = ""

        pos_field = (
            f" Line {cur_line:>4}/{tot_lines:<4} "
            f"Col {cur_col:<3}{pan_str}{blk_str} |"
        )

        # Assemble full status bar content
        core = (
            f"{name_field}{geom_field}{fmt_field}{help_field}{pos_field}"
        )

        # In 80-col mode with mode flags, compact column spacing if needed
        if len(core) > cols and (pan_str or blk_str):
            compact_pos = (
                f" Line {cur_line}/{tot_lines} "
                f"Col {cur_col}{pan_str}{blk_str} |"
            )
            compact_geom = f" {geometry_str} |"
            compact_core = (
                f"{name_field}{compact_geom}{fmt_field}"
                f"{help_field}{compact_pos}"
            )
            if len(compact_core) > cols:
                max_n = max(4, 14 - (len(compact_core) - cols))
                short_name = f"| {raw_name:<{max_n}.{max_n}} |"
                compact_core = (
                    f"{short_name}{compact_geom}{fmt_field}"
                    f"{help_field}{compact_pos}"
                )
            core = compact_core

        # Pad or center across terminal width
        if len(core) < cols:
            padding = cols - len(core)
            left_pad = padding // 2
            right_pad = padding - left_pad
            status_text = (" " * left_pad) + core + (" " * right_pad)
        else:
            status_text = core[:cols]

        self.term.locate(rows, 1)
        self.term.inverse_on()
        self.term.write(status_text)
        self.term.inverse_off()
        self.term.flush()

    def render_editor(
        self,
        buf: DocumentBuffer,
        geometry_str: str = "80x24",
        status_msg: Optional[str] = None,
        tab_width: Optional[int] = None,
        is_editor: bool = True,
    ):
        """
        Render active document editor workspace with column 0 tildes.
        """
        cols = self.term.cols
        rows = self.term.rows
        body_rows = rows - 1  # Exclude status bar row
        tab_w = tab_width if tab_width is not None else buf.tab_width

        # Adjust vertical scroll window
        if buf.cursor_row < buf.top_row:
            buf.top_row = buf.cursor_row
        elif buf.cursor_row >= buf.top_row + body_rows:
            buf.top_row = buf.cursor_row - body_rows + 1

        buf.update_pan(cols)

        # Render document lines and unallocated tilde rows
        for screen_r in range(1, body_rows + 1):
            doc_r = buf.top_row + (screen_r - 1)
            self.term.locate(screen_r, 1)

            if doc_r < buf.total_lines:
                # Render line sliced by horizontal pan in visual space
                raw_line = buf.get_line(doc_r)
                vis_line = expand_tabs_visual(raw_line, tab_w)
                if buf.pan_col < len(vis_line):
                    visible = vis_line[buf.pan_col : buf.pan_col + cols]
                else:
                    visible = ""

                # Handle block selection highlighting if active
                if buf.block_active > 0:
                    r1, c1, r2, c2 = buf.get_normalized_block()
                    if r1 <= doc_r <= r2:
                        self._render_highlighted_line(
                            visible,
                            raw_line,
                            doc_r,
                            buf.pan_col,
                            r1,
                            c1,
                            r2,
                            c2,
                            tab_w,
                        )
                    else:
                        self.term.write(visible)
                elif (
                    len(vis_line) > buf.pan_col + cols
                    and len(visible) == cols
                ):
                    self.term.write(visible[:-1])
                    self.term.inverse_on()
                    self.term.write(visible[-1])
                    self.term.inverse_off()
                else:
                    self.term.write(visible)

                self.term.clear_eol()
            else:
                # Column 0 tilde discipline for unallocated rows
                self.term.write("~")
                self.term.clear_eol()

        # Render status bar on row HOST_ROWS
        self.render_status_bar(
            buf,
            geometry_str=geometry_str,
            status_msg=status_msg,
            is_editor=is_editor,
        )

        # Reposition terminal cursor at active document character
        sc_r = (buf.cursor_row - buf.top_row) + 1
        vis_c = calc_visual_col(buf.current_line, buf.cursor_col, tab_w)
        sc_c = (vis_c - buf.pan_col) + 1
        sc_r = max(1, min(body_rows, sc_r))
        sc_c = max(1, min(cols, sc_c))
        self.term.locate(sc_r, sc_c)
        self.term.show_cursor()
        self.term.flush()

    def _render_highlighted_line(
        self,
        visible_text: str,
        raw_line: str,
        doc_r: int,
        pan_col: int,
        r1: int,
        c1: int,
        r2: int,
        c2: int,
        tab_w: int,
    ):
        """Render line with inverse video applied to selected block range."""
        start_c = c1 if doc_r == r1 else 0
        end_c = c2 if doc_r == r2 else len(raw_line)

        # Map buffer byte offsets to document visual columns
        start_vis_col = calc_visual_col(raw_line, start_c, tab_w)
        end_vis_col = calc_visual_col(raw_line, end_c, tab_w)

        # Adjust for horizontal pan
        start_vis = max(0, start_vis_col - pan_col)
        end_vis = max(0, min(len(visible_text), end_vis_col - pan_col))

        if start_vis >= len(visible_text):
            self.term.write(visible_text)
            return

        prefix = visible_text[:start_vis]
        selected = visible_text[start_vis:end_vis]
        suffix = visible_text[end_vis:]

        self.term.write(prefix)
        self.term.inverse_on()
        self.term.write(selected)
        self.term.inverse_off()
        self.term.write(suffix)

    def render_centered_workspace(
        self,
        lines: List[str],
        buf: DocumentBuffer,
        geometry_str: str = "80x24",
    ):
        """
        Render a full-screen centered workspace (Splash, Open, Save, Help).
        Applies column 0 tilde discipline to all rows above status bar.
        """
        cols = self.term.cols
        rows = self.term.rows
        body_rows = rows - 1

        content_h = len(lines)
        is_splash = any("Active Screen :" in ln for ln in lines)
        is_about = any("by Dean Jenkins" in ln for ln in lines)
        if is_splash:
            content_w = 40
        else:
            content_w = max((len(ln) for ln in lines), default=0)
        top_row, left_col = compute_centering(
            cols, rows, content_w, content_h
        )

        prompt_row = None
        prompt_col = None

        for screen_r in range(1, body_rows + 1):
            self.term.locate(screen_r, 1)
            # Column 0 tilde on all workspace rows; clear full row first
            # so columns 2..left_col-1 retain no debris (Bug 2.7.92)
            self.term.write("~")
            self.term.clear_eol()

            # Check if this row is within content block
            content_idx = screen_r - top_row
            if 0 <= content_idx < content_h:
                line_str = lines[content_idx]
                if line_str:
                    if is_about:
                        left_pad = max(0, (cols - 1 - len(line_str)) // 2)
                        line_col = 2 + left_pad
                    else:
                        line_col = left_col
                    self.term.locate(screen_r, line_col)
                    self.term.write(line_str)
                    if any(
                        p in line_str
                        for p in ("Enter choice:", "Enter option:")
                    ):
                        prompt_row = screen_r
                        prompt_col = line_col + len(line_str)
                self.term.clear_eol()

        # Bottom row status bar (blank Field 4 on non-editor screens)
        self.render_status_bar(
            buf, geometry_str=geometry_str, is_editor=False
        )

        # Reposition cursor adjacent to prompt if present (Bug 2.7.9)
        if prompt_row is not None and prompt_col is not None:
            self.term.locate(prompt_row, prompt_col)
            self.term.show_cursor()
        else:
            self.term.hide_cursor()

        self.term.flush()

    def render_directory_workspace(
        self,
        mode: str,
        current_dir: str,
        files: List[str],
        page_idx: int,
        page_count: int,
        input_text: str,
        cursor_pos: int,
        buf: DocumentBuffer,
        format_cpm: bool = True,
        geometry_str: str = "80x24",
        hl_active: bool = False,
        hl_index: int = 0,
    ):
        """
        Render full-screen Tier 1 Directory Browser workspace.
        Supports Open, Save, Insert, and Block Save modes.
        """
        cols = self.term.cols
        rows = self.term.rows
        body_rows = rows - 1

        num_cols = 7 if cols >= 120 else 5
        col_width = 16 if cols >= 120 else 15
        grid_rows = 28 if rows >= 40 else 12
        rule_width = min(cols - 2, 108 if cols >= 120 else 68)
        page_capacity = num_cols * grid_rows

        mode_titles = {
            "open": "OPEN FILE",
            "save": "SAVE FILE",
            "insert": "INSERT FILE",
            "save_block": "SAVE BLOCK",
        }
        title_mode = mode_titles.get(mode, "DIRECTORY")
        dir_label = os.path.basename(current_dir) or current_dir
        title_str = f"{title_mode} (DIRECTORY - {dir_label}/)"
        if len(title_str) > rule_width:
            title_str = title_str[: rule_width - 4] + "...)"

        hr_eq = "=" * rule_width
        hr_dash = "-" * rule_width
        title_centered = title_str.center(rule_width)

        start_idx = page_idx * page_capacity
        page_files = files[start_idx : start_idx + page_capacity]

        grid_lines = []
        for r in range(grid_rows):
            r_files = page_files[r * num_cols : (r + 1) * num_cols]
            if r_files:
                line_parts = []
                for c, f in enumerate(r_files):
                    item_idx = r * num_cols + c
                    disp = f[: col_width - 1].ljust(col_width)
                    if hl_active and item_idx == hl_index:
                        bar_len = min(12, len(disp))
                        bar = (
                            f"\x1b[7m{disp[:bar_len]}\x1b[0m{disp[bar_len:]}"
                        )
                        line_parts.append(bar)
                    else:
                        line_parts.append(disp)
                grid_lines.append("  " + "".join(line_parts).rstrip())
            elif r == 0 and not files:
                grid_lines.append("  [No files found on current drive]")
            else:
                grid_lines.append("")

        if mode in ("save", "save_block"):
            fmt_str = "CP/M" if format_cpm else "Linux"
            if page_count > 1:
                info_line = (
                    f"  [Page {page_idx + 1}/{page_count}]"
                    f"  <PgUp>/<PgDn>=Page   "
                    f"Format: [{fmt_str}]   [^F]=Toggle Format"
                )
            else:
                info_line = f"  Format: [{fmt_str}]   [^F]=Toggle Format"
        else:
            if page_count > 1:
                info_line = (
                    f"  [Page {page_idx + 1}/{page_count}]"
                    f"  <PgUp>/<PgDn>=Page"
                )
            else:
                info_line = ""

        verb_map = {
            "open": "open",
            "insert": "insert",
            "save": "save",
            "save_block": "save",
        }
        verb = verb_map.get(mode, "open")
        prompt_prefix = f"  Enter filename to {verb}: ["
        box_width = min(20, max(12, cols - len(prompt_prefix) - 30))
        offset = max(0, cursor_pos - box_width + 1)
        visible_text = input_text[offset : offset + box_width].ljust(box_width)
        mode_hint = (
            "  [TAB]=Edit Name  [Enter]=OK"
            if hl_active
            else "  [TAB]=Select File"
        )
        prompt_line = f"{prompt_prefix} {visible_text} ]{mode_hint}"

        esc_line = (
            "  [ESC]=Cancel  [d:][u:][pattern] to list (e.g. B:, C1:, *.TXT)"
        )

        content = (
            [hr_eq, title_centered, hr_eq]
            + grid_lines
            + [info_line, hr_dash, esc_line, prompt_line]
        )

        content_h = len(content)
        top_row = max(1, (body_rows - content_h) // 2 + 1)
        prompt_screen_row = top_row + content_h - 1
        cursor_offset = cursor_pos - offset
        prompt_cursor_col = len(prompt_prefix) + cursor_offset + 3

        for screen_r in range(1, body_rows + 1):
            self.term.locate(screen_r, 1)
            self.term.write("~")
            content_idx = screen_r - top_row
            if 0 <= content_idx < content_h:
                ln = content[content_idx]
                if ln:
                    self.term.write(ln)
            self.term.clear_eol()

        self.render_status_bar(
            buf, geometry_str=geometry_str, is_editor=False
        )
        if hl_active:
            self.term.hide_cursor()
        else:
            self.term.locate(prompt_screen_row, prompt_cursor_col)
            self.term.show_cursor()
        self.term.flush()

    def render_directory_prompt(
        self,
        mode: str,
        input_text: str,
        cursor_pos: int,
        grid_rows: Optional[int] = None,
        hl_active: bool = False,
    ):
        """
        Redraw only prompt row and update hardware cursor in-place,
        avoiding full-screen redraws on typing per Section 7.10.
        """
        cols = self.term.cols
        rows = self.term.rows
        body_rows = rows - 1
        if grid_rows is None:
            grid_rows = 28 if rows >= 40 else 12

        content_h = 3 + grid_rows + 4
        top_row = max(1, (body_rows - content_h) // 2 + 1)
        prompt_screen_row = top_row + content_h - 1

        verb_map = {
            "open": "open",
            "insert": "insert",
            "save": "save",
            "save_block": "save",
        }
        verb = verb_map.get(mode, "open")
        prompt_prefix = f"  Enter filename to {verb}: ["
        box_width = min(20, max(12, cols - len(prompt_prefix) - 30))
        offset = max(0, cursor_pos - box_width + 1)
        visible_text = input_text[offset : offset + box_width].ljust(box_width)
        mode_hint = (
            "  [TAB]=Edit Name  [Enter]=OK"
            if hl_active
            else "  [TAB]=Select File"
        )
        prompt_line = f"{prompt_prefix} {visible_text} ]{mode_hint}"

        cursor_offset = cursor_pos - offset
        prompt_cursor_col = len(prompt_prefix) + cursor_offset + 3

        self.term.locate(prompt_screen_row, 1)
        self.term.write("~" + prompt_line)
        self.term.clear_eol()
        if hl_active:
            self.term.hide_cursor()
        else:
            self.term.locate(prompt_screen_row, prompt_cursor_col)
            self.term.show_cursor()
        self.term.flush()

