"""
Core Editor controller and interactive command dispatch loop for SE editor.
Implements WordStar keybindings, workspace transitions, and modal workflows.
"""

import errno
import fnmatch
import os
import shutil
from typing import List, Optional, Tuple
from se.buffer import DocumentBuffer, MAX_LINE_LENGTH
from se.config import Config
from se.modal import ModalDialog
from se.plugin import PluginManager
from se.terminal import (
    Terminal,
    KEY_UP,
    KEY_DOWN,
    KEY_LEFT,
    KEY_RIGHT,
    KEY_HOME,
    KEY_END,
    KEY_PGUP,
    KEY_PGDN,
    KEY_DELETE,
    KEY_INSERT,
    KEY_ESC,
    KEY_ENTER,
    KEY_TAB,
    KEY_BACKSPACE,
    KEY_CTRL_A,
    KEY_CTRL_B,
    KEY_CTRL_C,
    KEY_CTRL_D,
    KEY_CTRL_E,
    KEY_CTRL_F,
    KEY_CTRL_G,
    KEY_CTRL_K,
    KEY_CTRL_L,
    KEY_CTRL_N,
    KEY_CTRL_O,
    KEY_CTRL_P,
    KEY_CTRL_Q,
    KEY_CTRL_R,
    KEY_CTRL_S,
    KEY_CTRL_T,
    KEY_CTRL_U,
    KEY_CTRL_V,
    KEY_CTRL_W,
    KEY_CTRL_X,
    KEY_CTRL_Y,
)
from se.ui import UIRenderer


class Editor:
    """
    Main editor application controller.
    """

    def __init__(
        self,
        filename: Optional[str] = None,
        config_path: Optional[str] = None,
    ):
        self.config = Config()
        self.loaded_config_path = self.config.discover_and_load(config_path)
        cols, rows = self.config.screen_geometry
        is_fixed = not self.config.is_native_screen
        self.terminal = Terminal(
            default_cols=cols, default_rows=rows, fixed_geometry=is_fixed
        )
        self.renderer = UIRenderer(self.terminal)
        self.modal = ModalDialog(self.terminal)
        if filename:
            filename = self._resolve_existing_file(filename)
        self.buffer = DocumentBuffer(
            filename=filename, tab_width=self.config.tab_width
        )
        self.search_query: str = ""
        self.replace_query: str = ""
        self.case_sensitive: bool = True
        self.running: bool = False
        self.status_msg: Optional[str] = None
        self.plugin_mgr = PluginManager(self)

        if filename and os.path.isfile(filename):
            self.buffer.load_file(filename)

    @staticmethod
    def _resolve_existing_file(path: str) -> str:
        """Resolve existing file path with case-insensitive fallback."""
        if os.path.exists(path):
            return path
        parent = os.path.dirname(path) or "."
        base = os.path.basename(path)
        try:
            for name in os.listdir(parent):
                if name.lower() == base.lower():
                    cand = (
                        name
                        if parent == "." and not os.path.dirname(path)
                        else os.path.join(parent, name)
                    )
                    if os.path.isfile(cand):
                        return cand
        except OSError:
            pass
        return path

    def run(self):
        """Run the main interactive editor event loop."""
        self.terminal.enter_raw_mode()
        self.terminal.term_init()
        self.running = True

        if not self.buffer.has_file:
            self.action_splash_screen()

        try:
            self._skip_render = False
            while self.running:
                if not self._skip_render:
                    geom_str = f"{self.terminal.cols}x{self.terminal.rows}"
                    self.renderer.render_editor(
                        self.buffer,
                        geometry_str=geom_str,
                        status_msg=self.status_msg,
                    )
                    self.status_msg = None
                self._skip_render = False

                key = self.terminal.get_key()
                if key is None:
                    continue

                self.dispatch_key(key)
        finally:
            self.terminal.term_exit()
            self.terminal.exit_raw_mode()

    def dispatch_key(self, key: str):
        """Dispatch a single keypress or symbolic action."""
        # 1. Navigation Keys
        if key == KEY_LEFT:
            self.buffer.move_left()
        elif key == KEY_RIGHT:
            self.buffer.move_right()
        elif key == KEY_UP:
            self.buffer.move_up()
        elif key == KEY_DOWN:
            self.buffer.move_down()
        elif key == KEY_HOME or key == KEY_CTRL_A:
            self.buffer.move_home()
        elif key == KEY_END or key == KEY_CTRL_E:
            self.buffer.move_end()
        elif key == KEY_CTRL_T or key == "JUMP_TOP":
            self.buffer.move_top()
        elif key == KEY_CTRL_G or key == "JUMP_BOTTOM":
            self.buffer.move_bottom()
        elif key == KEY_PGUP or key == KEY_CTRL_U:
            self.buffer.page_up(self.terminal.rows - 2)
        elif key in (KEY_PGDN, KEY_CTRL_V):
            self.buffer.page_down(self.terminal.rows - 2)
        elif key in ("SHIFT_LEFT", "SHIFT_RIGHT", "SHIFT_UP", "SHIFT_DOWN"):
            if self.buffer.block_active != 1:
                self.buffer.block_active = 1
                self.buffer.block_start_row = self.buffer.cursor_row
                self.buffer.block_start_col = self.buffer.cursor_col
                self.buffer.block_end_row = self.buffer.cursor_row
                self.buffer.block_end_col = self.buffer.cursor_col
            if key == "SHIFT_LEFT":
                self.buffer.move_left()
            elif key == "SHIFT_RIGHT":
                self.buffer.move_right()
            elif key == "SHIFT_UP":
                self.buffer.move_up()
            elif key == "SHIFT_DOWN":
                self.buffer.move_down()

        # 2. Text Editing & Layout
        elif key == KEY_INSERT:
            self.buffer.overwrite_mode = not self.buffer.overwrite_mode
        elif key == KEY_ENTER:
            if self.buffer.block_active == 1:
                self.buffer.solidify_block()
            else:
                if self.buffer.block_active > 0:
                    self.buffer.cancel_block()
                self.buffer.split_line()
        elif key == KEY_BACKSPACE:
            if self.buffer.block_active == 1:
                self.buffer.cancel_block()
            else:
                if self.buffer.block_active > 0:
                    self.buffer.cancel_block()
                self.buffer.backspace()
        elif key == KEY_DELETE or key == KEY_CTRL_D:
            if self.buffer.block_active > 0:
                self.buffer.delete_block()
            else:
                self.buffer.delete_char()
        elif key == KEY_TAB:
            if self.buffer.block_active == 1:
                self.buffer.cancel_block()
            else:
                if self.buffer.block_active > 0:
                    self.buffer.cancel_block()
                self.buffer.insert_char("\t")

        # 3. Block Selection & Manipulation
        elif key == KEY_CTRL_B:
            self.buffer.toggle_block()
        elif key == KEY_CTRL_C:
            prev_active = self.buffer.block_active
            if not self.buffer.copy_block_to_cursor() and prev_active != 1:
                self._skip_render = True
        elif key == KEY_CTRL_X:
            prev_active = self.buffer.block_active
            if not self.buffer.move_block_to_cursor() and prev_active != 1:
                self._skip_render = True

        # 4. Modals and Workspaces
        elif key == KEY_CTRL_F:
            self.action_find()
        elif key == KEY_CTRL_N:
            self.action_find_next()
        elif key == KEY_CTRL_R:
            self.action_replace()
        elif key == KEY_CTRL_L:
            self.action_goto_line()
        elif key == KEY_CTRL_K:
            if self.buffer.block_active > 0:
                self.action_block_popup()
            elif self.terminal.is_key_ready(timeout=0.1):
                next_k = self.terminal.get_key()
                if next_k in ("r", "R"):
                    self.action_insert_file()
                elif next_k in ("s", "S"):
                    self.action_block_save()
                elif next_k in ("q", "Q", "x", "X"):
                    self.action_quit()
                elif next_k == KEY_ESC:
                    pass
                else:
                    self.action_help()
            else:
                self.action_help()
        elif key == KEY_CTRL_O:
            if self.buffer.block_active > 0:
                self.action_insert_file()
            else:
                self.action_open_file()
        elif key == KEY_CTRL_S:
            if self.buffer.block_active > 0:
                self.action_block_save()
            else:
                self.action_save_file()
        elif key == KEY_CTRL_W:
            self.action_close_file(to_splash=True)
        elif key == KEY_CTRL_P:
            if self.search_query:
                self.action_find_prev()
            else:
                self.action_plugin_palette()
        elif key == KEY_CTRL_Y:
            self.action_beautify()
        elif key == KEY_CTRL_Q:
            self.action_quit()
        elif key == KEY_ESC:
            if self.buffer.block_active > 0:
                self.buffer.cancel_block()
            else:
                self.action_splash_screen()

        # 5. Printable Character Insertion
        elif len(key) == 1 and 32 <= ord(key) <= 126:
            if self.buffer.block_active == 1:
                self.buffer.cancel_block()
            else:
                if self.buffer.block_active > 0:
                    self.buffer.cancel_block()
                self.buffer.insert_char(key)

    def _refresh_editor_screen(self):
        """Redraw active editor viewport to clear prior screen/modal debris."""
        geom = f"{self.terminal.cols}x{self.terminal.rows}"
        self.renderer.render_editor(
            self.buffer, geometry_str=geom, is_editor=True
        )

    def action_quit(self):
        """Prompt to save changes if modified, then exit cleanly."""
        if self.buffer.modified:
            ans = self.modal.show_confirm(
                title="Unsaved Modifications",
                desc="Any unsaved edits will be lost if discarded.",
                query="Save changes?",
                options_text="[Y]es      [N]o      [ESC]=Cancel",
            )
            if ans is None:
                return  # Cancelled
            if ans == "y":
                if not self.action_save_file():
                    return  # Save cancelled or failed

        self.running = False

    def action_goto_line(self):
        """Prompt for line number in Tier 2 modal and jump cursor."""
        ans = self.modal.show_input(
            title="Goto Line",
            desc="Enter line number to jump to",
            label="Goto line:",
            max_len=5,
            options_text="[Enter]=Goto Line     [ESC]=Cancel",
        )
        if ans and ans.strip().isdigit():
            target_line = int(ans.strip())
            # Convert 1-based line number to 0-based row
            target_row = max(
                0, min(self.buffer.total_lines - 1, target_line - 1)
            )
            self.buffer.cursor_row = target_row
            self.buffer.cursor_col = 0
            self.buffer.target_col = 0

    def _search_forward(
        self,
        cur_row: int,
        cur_col: int,
        stop_row: int,
        stop_col: int,
        query: Optional[str] = None,
    ) -> Optional[Tuple[int, int]]:
        """Search forward wrapping around document, stopping at stop pos."""
        tot = self.buffer.total_lines
        if tot == 0:
            return None
        q = query if query is not None else self.search_query
        if not q:
            return None
        target = q if self.case_sensitive else q.lower()
        qlen = len(q)

        row = cur_row
        first_line = True
        wrapped = False

        while True:
            line = self.buffer.get_line(row)
            comp_line = line if self.case_sensitive else line.lower()
            llen = len(comp_line)
            if llen >= qlen:
                max_col = llen - qlen
                cand_col = cur_col if first_line else 0
                while cand_col <= max_col:
                    if wrapped and row == stop_row and cand_col >= stop_col:
                        return None
                    if comp_line[cand_col:cand_col + qlen] == target:
                        return (row, cand_col)
                    cand_col += 1

            first_line = False
            row += 1
            if row >= tot:
                if wrapped:
                    return None
                wrapped = True
                row = 0
            if wrapped and row > stop_row:
                return None

    def _search_backward(
        self,
        cur_row: int,
        cur_col: int,
        stop_row: int,
        stop_col: int,
        query: Optional[str] = None,
    ) -> Optional[Tuple[int, int]]:
        """Search backward wrapping around document, stopping at stop pos."""
        tot = self.buffer.total_lines
        if tot == 0:
            return None
        q = query if query is not None else self.search_query
        if not q:
            return None
        target = q if self.case_sensitive else q.lower()
        qlen = len(q)

        row = cur_row
        first_line = True
        wrapped = False

        while True:
            line = self.buffer.get_line(row)
            comp_line = line if self.case_sensitive else line.lower()
            llen = len(comp_line)
            if llen >= qlen:
                max_col = llen - qlen
                cand_col = min(cur_col, max_col) if first_line else max_col
                while cand_col >= 0:
                    if wrapped and row == stop_row and cand_col <= stop_col:
                        return None
                    if comp_line[cand_col:cand_col + qlen] == target:
                        return (row, cand_col)
                    if cand_col == 0:
                        break
                    cand_col -= 1

            first_line = False
            if row == 0:
                if wrapped:
                    return None
                wrapped = True
                row = tot - 1
            else:
                row -= 1
            if wrapped and row < stop_row:
                return None

    def action_find(self):
        """Prompt for search text with Tab case toggle and search forward."""
        orig_pos = (self.buffer.cursor_row, self.buffer.cursor_col)
        initial = ""
        if self.buffer.block_active == 2:
            r1, c1, r2, c2 = self.buffer.get_normalized_block()
            row, col = orig_pos
            if (
                row < r1
                or row > r2
                or (r1 == r2 and (col < c1 or col > c2))
            ):
                self.buffer.cancel_block()
                initial = ""
            else:
                selected = self.buffer.get_selected_text()
                if selected:
                    initial = selected.split("\n")[0][:20]
        elif self.buffer.block_active == 1:
            self.buffer.solidify_block()
            selected = self.buffer.get_selected_text()
            if selected:
                initial = selected.split("\n")[0][:20]

        query, case_sens = self.modal.show_find_dialog(
            initial_text=initial,
            initial_case_sensitive=self.case_sensitive,
        )
        self.case_sensitive = case_sens
        if query is None:
            return
        if not query:
            if self.search_query:
                query = self.search_query
            else:
                return

        self.search_query = query
        self._find_from_current = True
        self._search_had_match = False
        self._last_find_found = False
        self.action_find_next()
        if not self._last_find_found:
            self.buffer.cancel_block()
            self.buffer.cursor_row, self.buffer.cursor_col = orig_pos

    def action_find_next(self):
        """Find next occurrence of search_query."""
        if not self.search_query:
            return

        from_current = getattr(self, "_find_from_current", False)
        self._find_from_current = False

        if not from_current and self.buffer.block_active == 2:
            sr, sc, _, _ = self.buffer.get_normalized_block()
            stop_row = sr
            stop_col = sc
            start_row = sr
            start_col = sc + 1
        else:
            stop_row = self.buffer.cursor_row
            stop_col = self.buffer.cursor_col
            start_row = self.buffer.cursor_row
            start_col = (
                self.buffer.cursor_col if from_current
                else (self.buffer.cursor_col + 1)
            )

        match = self._search_forward(
            start_row, start_col, stop_row, stop_col
        )
        if match is not None:
            mr, mc = match
            self.buffer.cursor_row = mr
            self.buffer.cursor_col = mc + len(self.search_query)
            self.buffer.target_col = self.buffer.cursor_col

            self.buffer.block_active = 2
            self.buffer.block_start_row = mr
            self.buffer.block_start_col = mc
            self.buffer.block_end_row = mr
            self.buffer.block_end_col = mc + len(self.search_query)

            self._search_had_match = True
            self._last_find_found = True
            self._refresh_editor_screen()
        else:
            self._last_find_found = False
            if getattr(self, "_search_had_match", False):
                msg = "Search completed."
            else:
                msg = "Pattern not found."
                self.search_query = ""
            self._refresh_editor_screen()
            self.modal.show_notification(title="Search Result", message=msg)

    def action_find_prev(self):
        """Find previous occurrence of search_query."""
        if not self.search_query:
            return

        tot = self.buffer.total_lines
        if self.buffer.block_active == 2:
            sr, sc, _, _ = self.buffer.get_normalized_block()
            stop_row = sr
            stop_col = sc
            start_row = sr
            start_col = sc - 1
        else:
            stop_row = self.buffer.cursor_row
            stop_col = self.buffer.cursor_col
            start_row = self.buffer.cursor_row
            start_col = self.buffer.cursor_col - 1

        if start_col < 0:
            if start_row > 0:
                start_row -= 1
            else:
                start_row = tot - 1
            start_col = len(self.buffer.get_line(start_row))

        match = self._search_backward(
            start_row, start_col, stop_row, stop_col
        )
        if match is not None:
            mr, mc = match
            self.buffer.cursor_row = mr
            self.buffer.cursor_col = mc + len(self.search_query)
            self.buffer.target_col = self.buffer.cursor_col

            self.buffer.block_active = 2
            self.buffer.block_start_row = mr
            self.buffer.block_start_col = mc
            self.buffer.block_end_row = mr
            self.buffer.block_end_col = mc + len(self.search_query)

            self._search_had_match = True
            self._refresh_editor_screen()
        else:
            msg = "Search completed."
            self._refresh_editor_screen()
            self.modal.show_notification(title="Search Result", message=msg)

    def action_replace(self):
        """Search and replace prompt workflow with interactive confirmation."""
        orig_pos = (self.buffer.cursor_row, self.buffer.cursor_col)
        initial = ""
        if self.buffer.block_active == 2:
            r1, c1, r2, c2 = self.buffer.get_normalized_block()
            row, col = orig_pos
            if (
                row < r1
                or row > r2
                or (r1 == r2 and (col < c1 or col > c2))
            ):
                self.buffer.cancel_block()
                initial = ""
            else:
                selected = self.buffer.get_selected_text()
                if selected:
                    initial = selected.split("\n")[0][:20]
        elif self.buffer.block_active == 1:
            self.buffer.solidify_block()
            selected = self.buffer.get_selected_text()
            if selected:
                initial = selected.split("\n")[0][:20]

        find_q, case_sens = self.modal.show_find_dialog(
            initial_text=initial,
            initial_case_sensitive=self.case_sensitive,
        )
        self.case_sensitive = case_sens
        if find_q is None:
            return
        if not find_q:
            if self.search_query:
                find_q = self.search_query
            else:
                return

        self.search_query = find_q
        self._refresh_editor_screen()

        # Find first match from current position
        first_match = self._search_forward(
            self.buffer.cursor_row,
            self.buffer.cursor_col,
            self.buffer.cursor_row,
            self.buffer.cursor_col,
            query=find_q,
        )
        if not first_match:
            self.buffer.cancel_block()
            self.buffer.cursor_row, self.buffer.cursor_col = orig_pos
            self._refresh_editor_screen()
            self.modal.show_notification(
                title="Search Result", message="Pattern not found."
            )
            return

        mr, mc = first_match
        self.buffer.cursor_row = mr
        self.buffer.cursor_col = mc + len(find_q)
        self.buffer.target_col = self.buffer.cursor_col
        self.buffer.block_active = 2
        self.buffer.block_start_row = mr
        self.buffer.block_start_col = mc
        self.buffer.block_end_row = mr
        self.buffer.block_end_col = mc + len(find_q)
        self._refresh_editor_screen()

        rep_q = self.modal.show_input(
            title="Replace Text",
            desc="Enter replacement text to substitute for match",
            label="Replace with:",
            initial_text=self.replace_query,
            options_text="[Enter]=Replace     [ESC]=Cancel",
        )
        if rep_q is None:
            return
        self.replace_query = rep_q

        stop_row, stop_col = mr, mc
        replace_all = False
        replaced_count = 0
        forward = True

        while True:
            if not replace_all:
                ans = self.modal.show_replace_confirmation()
                if ans is None:
                    break
                if ans == "a":
                    replace_all = True
                    do_rep = True
                elif ans == "r":
                    forward = not forward
                    if forward:
                        cur_row = mr
                        cur_col = mc + 1
                    else:
                        cur_row = mr
                        cur_col = mc - 1
                    if forward:
                        nm = self._search_forward(
                            cur_row, cur_col, stop_row, stop_col, query=find_q
                        )
                    else:
                        nm = self._search_backward(
                            cur_row, cur_col, stop_row, stop_col, query=find_q
                        )
                    if not nm:
                        break
                    mr, mc = nm
                    self.buffer.cursor_row = mr
                    self.buffer.cursor_col = mc + len(find_q)
                    self.buffer.target_col = self.buffer.cursor_col
                    self.buffer.block_active = 2
                    self.buffer.block_start_row = mr
                    self.buffer.block_start_col = mc
                    self.buffer.block_end_row = mr
                    self.buffer.block_end_col = mc + len(find_q)
                    self._refresh_editor_screen()
                    continue
                elif ans == "y":
                    do_rep = True
                else:
                    do_rep = False
            else:
                do_rep = True

            if do_rep:
                line = self.buffer.get_line(mr)
                new_line = (
                    line[:mc] + rep_q + line[mc + len(find_q):]
                )[:MAX_LINE_LENGTH]
                self.buffer.set_line(mr, new_line)
                self.buffer.modified = True
                replaced_count += 1
                if forward:
                    cur_row = mr
                    cur_col = mc + len(rep_q)
                else:
                    cur_row = mr
                    cur_col = mc - 1
            else:
                if forward:
                    cur_row = mr
                    cur_col = mc + 1
                else:
                    cur_row = mr
                    cur_col = mc - 1

            self.buffer.cursor_row = cur_row
            self.buffer.cursor_col = cur_col
            self.buffer.target_col = cur_col

            if forward:
                nm = self._search_forward(
                    cur_row, cur_col, stop_row, stop_col, query=find_q
                )
            else:
                tot = self.buffer.total_lines
                if cur_col < 0:
                    if cur_row > 0:
                        cur_row -= 1
                    else:
                        cur_row = tot - 1
                    cur_col = len(self.buffer.get_line(cur_row))
                nm = self._search_backward(
                    cur_row, cur_col, stop_row, stop_col, query=find_q
                )

            if not nm:
                break

            mr, mc = nm
            self.buffer.cursor_row = mr
            self.buffer.cursor_col = mc + len(find_q)
            self.buffer.target_col = self.buffer.cursor_col
            self.buffer.block_active = 2
            self.buffer.block_start_row = mr
            self.buffer.block_start_col = mc
            self.buffer.block_end_row = mr
            self.buffer.block_end_col = mc + len(find_q)
            self._refresh_editor_screen()

        self.buffer.cancel_block()
        self._refresh_editor_screen()
        self.modal.show_notification(
            title="Replace Complete",
            message=f"Replace done: {replaced_count} replacement(s).",
        )
        self._refresh_editor_screen()

    def action_help(self):
        """Display canonical 22-line Help workspace (Section 7.3, 15.6)."""
        lines = [
            "=",
            "                               EDITOR MODE KEYS",
            "=",
            "  FILE & SYSTEM:",
            "    Ctrl+O           Open file screen        "
            "Ctrl+S          Save file screen",
            "    Ctrl+W           Close file to splash    "
            "Ctrl+Q          Quit to OS",
            "    Ctrl+K           Help / Solidify block   "
            "Ctrl+P          Plugins pop-up",
            "    Ctrl+Z           Plugin Manager          "
            "Ctrl+Y          Beautify text",
            "  NAVIGATION & SEARCH:",
            "    Arrow Keys       Move Up/Down/Left/Right "
            "Ctrl+A / Home   Start of line",
            "    Ctrl+U / PgUp    Page Up                 "
            "Ctrl+E / End    End of line",
            "    Ctrl+V / PgDn    Page Down               "
            "Ctrl+T / ^Home  Top of file",
            "    Ctrl+L           Goto line number        "
            "Ctrl+G / ^End   Bottom of file",
            "    Ctrl+F           Find text               "
            "Ctrl+N          Find next",
            "    Ctrl+R           Search and Replace      "
            "Ctrl+I / Tab    Toggle find case",
            "  EDITING & BLOCK:",
            "    Insert           Toggle Insert/Overwrite "
            "Enter           New line / Lock",
            "    ASCII 32..126    Insert/Overwrite text   "
            "Backspace       Delete left / join",
            "    Delete / Ctrl+D  Delete char or block    "
            "Ctrl+B          Start/Toggle block",
            "    Ctrl+C / Ctrl+X  Copy / Move block       "
            "ESC             Clear block",
            "-",
            "                          Press any key to continue",
        ]
        geom = f"{self.terminal.cols}x{self.terminal.rows}"
        self.renderer.render_centered_workspace(
            lines, self.buffer, geometry_str=geom
        )
        self.terminal.get_key()

    @staticmethod
    def _get_dir_entries(
        dir_path: str, pattern: Optional[str] = None
    ) -> List[str]:
        """List subdirectories and files matching optional filter pattern."""
        try:
            raw_entries = os.listdir(dir_path)
        except OSError:
            return []
        dirs = []
        files = []
        if dir_path != "/":
            dirs.append("../")
        for name in sorted(raw_entries, key=lambda s: s.lower()):
            if name.startswith(".") and not (
                pattern and pattern.startswith(".")
            ):
                continue
            full = os.path.join(dir_path, name)
            if os.path.isdir(full):
                dirs.append(name + "/")
            else:
                if pattern:
                    if fnmatch.fnmatch(name.lower(), pattern.lower()):
                        files.append(name)
                else:
                    files.append(name)
        return dirs + files

    @staticmethod
    def _reposition_browser_hl(
        all_entries: List[str],
        target_name: str,
        page_capacity: int,
        page_idx: int,
        hl_index: int,
    ) -> Tuple[int, int, bool]:
        """Reposition browser highlight onto target_name or clamp to bounds."""
        if target_name and target_name in all_entries:
            idx = all_entries.index(target_name)
            cap = max(1, page_capacity)
            return idx // cap, idx % cap, True
        if all_entries:
            cap = max(1, page_capacity)
            total_pages = max(1, (len(all_entries) + cap - 1) // cap)
            page_idx = max(0, min(page_idx, total_pages - 1))
            page_start = page_idx * cap
            page_files = min(cap, len(all_entries) - page_start)
            hl_index = max(0, min(hl_index, max(0, page_files - 1)))
            return page_idx, hl_index, True
        return 0, 0, False

    def _browser_delete(self, current_dir: str, entry: str) -> bool:
        """Delete highlighted file or empty directory in browser."""
        if not entry or entry == "../":
            return False
        is_dir = entry.endswith("/")
        ans = self.modal.show_confirm_delete(entry, is_dir=is_dir)
        if ans != "y":
            return False
        if is_dir:
            clean_name = entry.rstrip("/")
            full_path = os.path.join(current_dir, clean_name)
            try:
                os.rmdir(full_path)
            except OSError as exc:
                if exc.errno in (errno.ENOTEMPTY, errno.EEXIST):
                    self.modal.show_alert_50x7(
                        "Directory Deletion Failed",
                        "Directory must be empty to delete.",
                    )
                else:
                    self.modal.show_alert_50x7(
                        "Directory Deletion Failed",
                        "Directory is not empty or access denied.",
                    )
                return False
        else:
            full_path = os.path.join(current_dir, entry)
            try:
                os.unlink(full_path)
            except OSError:
                self.modal.show_alert_50x7(
                    "File Deletion Failed",
                    "File is read-only or access denied.",
                )
                return False
        return True

    def _browser_rename(self, current_dir: str, entry: str) -> Optional[str]:
        """Rename highlighted file or directory in browser."""
        if not entry or entry == "../":
            return None
        is_dir = entry.endswith("/")
        orig_name = entry.rstrip("/") if is_dir else entry
        new_name = self.modal.show_input_rename(entry, is_dir=is_dir)
        if not new_name:
            return None
        new_name = new_name.strip().rstrip("/")
        if not new_name or new_name == orig_name:
            return None
        old_path = os.path.join(current_dir, orig_name)
        new_path = os.path.join(current_dir, new_name)
        if os.path.exists(new_path):
            if is_dir:
                ans = self.modal.show_confirm(
                    title="Overwrite Directory",
                    desc="Existing contents will be replaced.",
                    query="Directory already exists. Overwrite?",
                )
            else:
                ans = self.modal.show_overwrite_dialog()
            if ans != "y":
                return None
        try:
            os.rename(old_path, new_path)
        except OSError:
            alert_title = (
                "Directory Rename Failed" if is_dir else "File Rename Failed"
            )
            self.modal.show_alert_50x7(
                alert_title, "Target exists, read-only, or access denied."
            )
            return None
        return (new_name + "/") if is_dir else new_name

    def _browser_copy(self, current_dir: str, entry: str) -> Optional[str]:
        """Copy highlighted regular file in browser."""
        if not entry or entry == "../" or entry.endswith("/"):
            return None
        if "." in entry and not entry.startswith("."):
            stem, _ = entry.rsplit(".", 1)
            default_dest = f"{stem}.BAK"
        else:
            default_dest = f"{entry}.BAK"
        dest_name = self.modal.show_input_copy(default_dest)
        if not dest_name:
            return None
        dest_name = dest_name.strip()
        if not dest_name:
            return None
        src_path = os.path.join(current_dir, entry)
        dst_path = os.path.join(current_dir, dest_name)
        if os.path.abspath(src_path) == os.path.abspath(dst_path):
            return None
        if os.path.exists(dst_path):
            ans = self.modal.show_overwrite_dialog()
            if ans != "y":
                return None
        try:
            shutil.copy2(src_path, dst_path)
        except OSError:
            self.modal.show_alert_50x7(
                "File Copy Failed",
                "Disk full, read-only, or access denied.",
            )
            return None
        return dest_name

    def _browser_mkdir(self, current_dir: str) -> Optional[str]:
        """Create new directory in browser."""
        dir_name = self.modal.show_input_mkdir()
        if not dir_name:
            return None
        dir_name = dir_name.strip().rstrip("/")
        if not dir_name:
            return None
        full_path = os.path.join(current_dir, dir_name)
        try:
            os.mkdir(full_path, 0o755)
        except OSError:
            self.modal.show_alert_50x7(
                "Create Directory Failed",
                "Directory exists, invalid name, or access denied.",
            )
            return None
        return dir_name + "/"

    def action_directory_browser(
        self,
        mode: str = "open",
        initial_text: str = "",
    ) -> Optional[Tuple[str, bool]]:
        """
        Interactive full-screen Tier 1 Directory Browser workspace.
        Supports Open, Save, Insert, and Block Save modes.
        """
        current_dir = os.path.abspath(os.getcwd())
        filter_pattern: Optional[str] = None
        input_text = initial_text
        cursor_pos = len(input_text)
        page_idx = 0
        hl_active = False
        hl_index = 0
        fmt_cpm = self.buffer.format_cpm
        geometry_str = f"{self.terminal.cols}x{self.terminal.rows}"

        need_full_render = True
        all_entries: List[str] = []
        page_capacity = 60
        grid_rows = 12

        while True:
            if self.terminal.resized:
                self.terminal.update_geometry()
                geometry_str = f"{self.terminal.cols}x{self.terminal.rows}"
                need_full_render = True

            rule_w = max(78, self.terminal.cols - 2)
            if self.terminal.cols < 100:
                num_cols = 5
            elif self.terminal.cols < 120:
                num_cols = 5
            elif self.terminal.cols < 160:
                num_cols = 7
            else:
                num_cols = min(10, max(5, (rule_w - 2) // 20))

            max_rows = (
                (self.terminal.rows - 12) if self.terminal.rows > 26 else 12
            )
            if self.terminal.rows >= 40 and max_rows < 28:
                max_rows = 28
            grid_rows = max_rows
            page_capacity = num_cols * grid_rows

            if need_full_render:
                all_entries = self._get_dir_entries(
                    current_dir, filter_pattern
                )
                page_count = max(
                    1, (len(all_entries) + page_capacity - 1) // page_capacity
                )
                page_idx = max(0, min(page_idx, page_count - 1))

                self.renderer.render_directory_workspace(
                    mode=mode,
                    current_dir=current_dir,
                    files=all_entries,
                    page_idx=page_idx,
                    page_count=page_count,
                    input_text=input_text,
                    cursor_pos=cursor_pos,
                    buf=self.buffer,
                    format_cpm=fmt_cpm,
                    geometry_str=geometry_str,
                    hl_active=hl_active,
                    hl_index=hl_index,
                )
                need_full_render = False
            else:
                self.renderer.render_directory_prompt(
                    mode=mode,
                    input_text=input_text,
                    cursor_pos=cursor_pos,
                    grid_rows=grid_rows,
                    hl_active=hl_active,
                )

            key = self.terminal.get_key()
            if key is None:
                continue

            if key == KEY_ESC:
                return None
            elif key == KEY_TAB:
                if all_entries:
                    hl_active = not hl_active
                    if hl_active:
                        hl_index = 0
                        start_idx = page_idx * page_capacity
                        if start_idx + hl_index < len(all_entries):
                            input_text = all_entries[start_idx + hl_index]
                            cursor_pos = len(input_text)
                    need_full_render = True
                continue

            if hl_active:
                start_idx = page_idx * page_capacity
                page_files_len = min(
                    page_capacity, len(all_entries) - start_idx
                )
                sel_entry = (
                    all_entries[start_idx + hl_index]
                    if 0 <= start_idx + hl_index < len(all_entries)
                    else ""
                )

                if key in ("d", "D", KEY_DELETE):
                    if sel_entry and sel_entry != "../":
                        if self._browser_delete(current_dir, sel_entry):
                            all_entries = self._get_dir_entries(
                                current_dir, filter_pattern
                            )
                            page_idx, hl_index, hl_active = (
                                self._reposition_browser_hl(
                                    all_entries,
                                    "",
                                    page_capacity,
                                    page_idx,
                                    hl_index,
                                )
                            )
                            if hl_active:
                                idx = page_idx * page_capacity + hl_index
                                input_text = all_entries[idx]
                            else:
                                input_text = ""
                            cursor_pos = len(input_text)
                        need_full_render = True
                    continue
                elif key in ("r", "R"):
                    if sel_entry and sel_entry != "../":
                        renamed = self._browser_rename(current_dir, sel_entry)
                        if renamed:
                            all_entries = self._get_dir_entries(
                                current_dir, filter_pattern
                            )
                            page_idx, hl_index, hl_active = (
                                self._reposition_browser_hl(
                                    all_entries,
                                    renamed,
                                    page_capacity,
                                    page_idx,
                                    hl_index,
                                )
                            )
                            if hl_active:
                                idx = page_idx * page_capacity + hl_index
                                input_text = all_entries[idx]
                                cursor_pos = len(input_text)
                        need_full_render = True
                    continue
                elif key in ("c", "C"):
                    if (
                        sel_entry
                        and sel_entry != "../"
                        and not sel_entry.endswith("/")
                    ):
                        copied = self._browser_copy(current_dir, sel_entry)
                        if copied:
                            all_entries = self._get_dir_entries(
                                current_dir, filter_pattern
                            )
                            page_idx, hl_index, hl_active = (
                                self._reposition_browser_hl(
                                    all_entries,
                                    copied,
                                    page_capacity,
                                    page_idx,
                                    hl_index,
                                )
                            )
                            if hl_active:
                                idx = page_idx * page_capacity + hl_index
                                input_text = all_entries[idx]
                                cursor_pos = len(input_text)
                        need_full_render = True
                    continue
                elif key in ("n", "N"):
                    created = self._browser_mkdir(current_dir)
                    if created:
                        all_entries = self._get_dir_entries(
                            current_dir, filter_pattern
                        )
                        page_idx, hl_index, hl_active = (
                            self._reposition_browser_hl(
                                all_entries,
                                created,
                                page_capacity,
                                page_idx,
                                hl_index,
                            )
                        )
                        if hl_active:
                            idx = page_idx * page_capacity + hl_index
                            input_text = all_entries[idx]
                            cursor_pos = len(input_text)
                    need_full_render = True
                    continue

                prev_hl = hl_index
                if key == KEY_LEFT and hl_index > 0:
                    hl_index -= 1
                elif key == KEY_RIGHT and hl_index + 1 < page_files_len:
                    hl_index += 1
                elif key == KEY_UP and hl_index >= num_cols:
                    hl_index -= num_cols
                elif key == KEY_DOWN and hl_index + num_cols < page_files_len:
                    hl_index += num_cols

                if hl_index != prev_hl:
                    input_text = all_entries[start_idx + hl_index]
                    cursor_pos = len(input_text)
                    need_full_render = True
                    continue

                if key != KEY_ENTER:
                    if key in (KEY_PGUP, KEY_CTRL_U):
                        if page_idx > 0:
                            page_idx -= 1
                            hl_index = 0
                            input_text = all_entries[page_idx * page_capacity]
                            cursor_pos = len(input_text)
                            need_full_render = True
                    elif key in (KEY_PGDN, KEY_CTRL_V):
                        if (page_idx + 1) * page_capacity < len(all_entries):
                            page_idx += 1
                            hl_index = 0
                            input_text = all_entries[page_idx * page_capacity]
                            cursor_pos = len(input_text)
                            need_full_render = True
                    continue

            if key == KEY_ENTER:
                cleaned = input_text.strip()
                if not cleaned:
                    continue
                self._open_target_line = None
                if mode == "open" and ":" in cleaned:
                    base_part, line_part = cleaned.rsplit(":", 1)
                    if base_part and line_part.isdigit():
                        cleaned = base_part
                        self._open_target_line = int(line_part)
                if (
                    len(cleaned) >= 2
                    and cleaned[0].isalpha()
                    and cleaned[1] == ":"
                    and not os.path.exists(os.path.join(current_dir, cleaned))
                ):
                    cleaned = cleaned[2:]
                    if not cleaned:
                        input_text = ""
                        cursor_pos = 0
                        need_full_render = True
                        continue
                if any(ch in cleaned for ch in ("*", "?")):
                    filter_pattern = cleaned
                    input_text = ""
                    cursor_pos = 0
                    page_idx = 0
                    need_full_render = True
                    continue
                target = self._resolve_existing_file(
                    os.path.abspath(os.path.join(current_dir, cleaned))
                )
                if os.path.isdir(target):
                    current_dir = target
                    try:
                        os.chdir(current_dir)
                    except OSError:
                        pass
                    page_idx = 0
                    hl_index = 0
                    all_entries = self._get_dir_entries(
                        current_dir, filter_pattern
                    )
                    if hl_active and all_entries:
                        input_text = all_entries[0]
                    else:
                        input_text = ""
                    cursor_pos = len(input_text)
                    need_full_render = True
                    continue
                if mode in ("open", "insert") and not os.path.isfile(target):
                    self.modal.show_file_not_found(cleaned)
                    need_full_render = True
                    continue
                try:
                    os.chdir(current_dir)
                except OSError:
                    pass
                return (target, fmt_cpm)
            elif key == KEY_PGUP or key == KEY_CTRL_U:
                if page_idx > 0:
                    page_idx -= 1
                    need_full_render = True
            elif key == KEY_PGDN or key == KEY_CTRL_V:
                if (page_idx + 1) * page_capacity < len(all_entries):
                    page_idx += 1
                    need_full_render = True
            elif key == KEY_CTRL_F and mode in ("save", "save_block"):
                fmt_cpm = not fmt_cpm
                need_full_render = True
            elif key == KEY_LEFT:
                cursor_pos = max(0, cursor_pos - 1)
            elif key == KEY_RIGHT:
                cursor_pos = min(len(input_text), cursor_pos + 1)
            elif key in (KEY_HOME, KEY_CTRL_A):
                cursor_pos = 0
            elif key in (KEY_END, KEY_CTRL_E):
                cursor_pos = len(input_text)
            elif key in (KEY_BACKSPACE, KEY_DELETE):
                if cursor_pos > 0:
                    input_text = (
                        input_text[: cursor_pos - 1] + input_text[cursor_pos:]
                    )
                    cursor_pos -= 1
            elif key == KEY_CTRL_D:
                if cursor_pos < len(input_text):
                    input_text = (
                        input_text[:cursor_pos] + input_text[cursor_pos + 1 :]
                    )
            elif len(key) == 1 and 32 <= ord(key) <= 126:
                input_text = (
                    input_text[:cursor_pos] + key + input_text[cursor_pos:]
                )
                cursor_pos += 1

        return None

    def action_open_file(self) -> bool:
        """Display Tier 1 Directory Browser and open selected file."""
        if self.buffer.modified:
            ans = self.modal.show_confirm(
                title="Unsaved Modifications",
                desc="Any unsaved edits will be lost if discarded.",
                query="Save changes?",
                options_text="[Y]es      [N]o      [ESC]=Cancel",
            )
            if ans is None:
                return False
            if ans == "y":
                if not self.action_save_file():
                    return False
            else:
                self.buffer.modified = False
        self._open_target_line = None
        target = self.action_directory_browser(mode="open")
        if not target:
            return False
        filename, _fmt = target
        if os.path.isfile(filename):
            self.buffer.load_file(filename)
            target_line = getattr(self, "_open_target_line", None)
            if target_line is not None:
                self.buffer.cursor_row = max(
                    0, min(self.buffer.total_lines - 1, target_line - 1)
                )
                self._open_target_line = None
            return True
        return False

    def action_insert_file(self):
        """Insert disk file contents into document buffer at cursor."""
        if self.buffer.block_active == 1:
            self.buffer.solidify_block()

        target = self.action_directory_browser(mode="insert")
        if not target:
            return
        filename, _fmt = target
        if not os.path.isfile(filename):
            return

        ok = self.buffer.insert_file(filename)
        self._refresh_editor_screen()
        if ok:
            self.modal.show_notification(
                title="Insert Complete",
                message=f"Inserted {os.path.basename(filename)}",
            )
        else:
            self.modal.show_notification(
                title="Insert Error",
                message=f"Could not read {os.path.basename(filename)}",
            )

    def action_save_file(self) -> bool:
        """Display Tier 1 Save File workspace and save document."""
        initial = (
            "" if self.buffer.filename == "(Untitled)" else self.buffer.filename
        )
        target = self.action_directory_browser(
            mode="save", initial_text=initial
        )
        if not target:
            return False
        target_name, fmt_cpm = target
        if os.path.exists(target_name) and target_name != self.buffer.filename:
            ans = self.modal.show_overwrite_dialog()
            if ans != "y":
                return False

        self.buffer.format_cpm = fmt_cpm
        ok = self.buffer.save_file(target_name, format_cpm=fmt_cpm)
        self._refresh_editor_screen()
        if ok:
            self.modal.show_notification(
                title="Save Complete",
                message=f"Saved to {os.path.basename(target_name)}",
            )
            return True
        else:
            self.modal.show_notification(
                title="Save Error", message=f"Could not write to {target_name}"
            )
            return False

    def action_block_save(self) -> bool:
        """Display Tier 1 Save Block workspace and save block to file."""
        if self.buffer.block_active == 0:
            return False
        if self.buffer.block_active == 1:
            self.buffer.solidify_block()

        target = self.action_directory_browser(
            mode="save_block", initial_text=""
        )
        if not target:
            return False
        target_name, fmt_cpm = target
        if os.path.exists(target_name) and target_name != self.buffer.filename:
            ans = self.modal.show_overwrite_dialog()
            if ans != "y":
                return False

        ok = self.buffer.save_block(target_name, format_cpm=fmt_cpm)
        self._refresh_editor_screen()
        if ok:
            self.modal.show_notification(
                title="Save Complete",
                message=f"Block saved to {os.path.basename(target_name)}",
            )
            return True
        else:
            self.modal.show_notification(
                title="Save Error", message=f"Could not write to {target_name}"
            )
            return False

    def action_block_popup(self):
        """
        Display canonical Tier 2 Block Operations modal dialog (Ctrl+K
        when block_active > 0) and dispatch the selected action.
        """
        if self.buffer.block_active == 0:
            return

        action = self.modal.show_block_operations_dialog(self.buffer)
        if action == "enter":
            self.buffer.solidify_block()
        elif action == "clear":
            self.buffer.cancel_block()
        elif action == "copy":
            self.buffer.copy_block_to_cursor()
        elif action in ("cut", "move"):
            self.buffer.move_block_to_cursor()
        elif action == "delete":
            self.buffer.delete_block()
        elif action == "save":
            self.buffer.solidify_block()
            self.action_block_save()

        self.terminal.show_cursor()

    def action_new_file(self):
        """Create new empty document (prompting if unsaved edits)."""
        if self.buffer.modified:
            ans = self.modal.show_confirm(
                title="Unsaved Modifications",
                desc="Any unsaved edits will be lost if discarded.",
                query="Save changes?",
                options_text="[Y]es      [N]o      [ESC]=Cancel",
            )
            if ans is None:
                return
            if ans == "y":
                if not self.action_save_file():
                    return
        self.buffer = DocumentBuffer(
            filename="(Untitled)", tab_width=self.config.tab_width
        )
        self.buffer.has_file = False

    def action_close_file(self, to_splash: bool = True) -> bool:
        """Close active document and return to Splash Screen workspace."""
        if self.buffer.modified:
            ans = self.modal.show_confirm(
                title="Unsaved Modifications",
                desc="Any unsaved edits will be lost if discarded.",
                query="Save changes?",
                options_text="[Y]es      [N]o      [ESC]=Cancel",
            )
            if ans is None:
                return False  # Cancelled with ESC, keep document state intact
            if ans == "y":
                if not self.action_save_file():
                    return False  # Save cancelled or failed

        self.buffer = DocumentBuffer(
            filename="(Untitled)", tab_width=self.config.tab_width
        )
        self.buffer.has_file = False

        if to_splash:
            self.action_splash_screen()
        return True

    def action_about(self):
        """Display Tier 1 About screen workspace."""
        lines = [
            "SE - Screen Editor",
            "version 1.2.1 (2026-11-04) (Python)",
            "by Dean Jenkins",
            "",
            "Google Antigravity 2.26.0 & Gemini 3.8 FLASH",
            "",
            "Open source software under the MIT License",
            "",
            "Press any key to continue",
        ]
        geom = f"{self.terminal.cols}x{self.terminal.rows}"
        self.renderer.render_centered_workspace(
            lines, self.buffer, geometry_str=geom
        )
        self.terminal.get_key()

    def action_mem_info(self):
        """Display Tier 1 Memory Information workspace."""
        ram_lbl = (
            "Preserved (Active)"
            if self.config.ramdrive_enabled
            else "None Detected"
        )
        plugin_lbl = (
            "Operational" if self.plugin_mgr.list_plugins() else "Disabled"
        )
        lines = [
            "SE - Extended Memory Map",
            f"OS: Linux | RAM: Dynamic Heap | Plugins: {plugin_lbl}",
            "",
            "Bank  Phys   Size   System / OS Role        SE Usage",
            "----  ----   ----   ---------------------   "
            "----------------------------",
            "0     0x00   64KB   Linux OS / Python VM    Code & Runtime Buffer",
            "1     0x01   64KB   Document Buffer         Active Lines & Cache",
            "2     0x02   32KB   Plugin Subsystem        Dynamic Plugin Memory",
            "3     0x03   32KB   Clipboard Buffer        Cut/Copy Storage",
            f"4     0x04   RAM    RAM Drive Storage       {ram_lbl}",
            "",
            "Press any key to continue",
        ]
        geom = f"{self.terminal.cols}x{self.terminal.rows}"
        self.renderer.render_centered_workspace(
            lines, self.buffer, geometry_str=geom
        )
        self.terminal.get_key()

    def action_splash_screen(self):
        """
        Display canonical Tier 1 Splash screen workspace (14 lines x 50 cols).
        Supports bare hotkeys and colon-prefixed command syntax (:e, :o, etc.).
        """
        need_render = True
        while True:
            if need_render:
                screen_mode_label = (
                    f"{self.terminal.cols}x{self.terminal.rows}"
                )
                if getattr(self.config, "is_native_screen", False):
                    geom_tag = f"{screen_mode_label} (Native Terminal)"
                elif self.terminal.cols >= 120:
                    geom_tag = f"{screen_mode_label} (Modern Default)"
                else:
                    geom_tag = f"{screen_mode_label} (Classic Terminal)"

                if self.config.max_lines == "16K":
                    max_lines_str = "16,384 lines"
                elif self.config.max_lines == "32K":
                    max_lines_str = "32,768 lines"
                else:
                    max_lines_str = f"{self.config.max_lines} lines"
                cur_ram = self.config.get("RAMDRIVE", "PRESERVE").upper()
                if cur_ram in ("DISABLED", "NONE", "OFF"):
                    ram_line = "RAM Drive     : [None Detected]"
                elif cur_ram in ("OVERWRITE", "ENABLED"):
                    ram_line = "RAM Drive (A:): [Overwritten (Max RAM)]"
                elif cur_ram == "HIBERNATE":
                    ram_line = "RAM Drive (A:): [Hibernated (Temp Image)]"
                else:
                    ram_line = "RAM Drive (A:): [Preserved (Active)]"

                cur_plg = self.config.get("PLUGIN", "AUTOLOAD").upper()
                if cur_plg in ("DISABLED", "OFF"):
                    plg_line = "Plugin System : [Disabled]"
                elif cur_plg in ("DEMAND", "ONDEMAND"):
                    plg_line = "Plugin System : [On Demand]"
                else:
                    plg_line = "Plugin System : [Operational]"

                lines = [
                    "           SE - Screen Editor",
                    "",
                    "  type   [E]  or  [Enter] to edit",
                    "  type   [N]              to new file",
                    "  type   [O]  or  [^O]    to open file",
                    "  type   [S]  or  [^S]    to save file",
                    "  type   [W]  or  [^W]    to close file",
                    "  type   [L]  or  [^L]    to goto line",
                    "  type   [A]              for about",
                    "  type   [M]              for memory info",
                    "  type   [P]              for plugins",
                    "  type   [^P]             for context plugin menu",
                    "  type   [C]              to configure",
                    "  type   [1]              set 80x24",
                    "  type   [2]              set 120x40",
                    "  type   [3]              set native",
                    "  type   [Q]  or  [^Q]    to exit",
                    "",
                    f"Active Screen : [{geom_tag}]",
                    ram_line,
                    plg_line,
                    f"Max Lines     : [{max_lines_str}]",
                ]
                geom = f"{self.terminal.cols}x{self.terminal.rows}"
                self.renderer.render_centered_workspace(
                    lines, self.buffer, geometry_str=geom
                )
                need_render = False

            k = self.terminal.get_key()
            if not k:
                continue

            ch = k.lower() if isinstance(k, str) else ""
            if ch == "e" or k == KEY_ENTER or k == "\r":
                return  # Return to editor
            elif ch == "n":
                self.action_new_file()
                return
            elif ch == "o" or k == KEY_CTRL_O:
                was_modified = self.buffer.modified
                opened = self.action_open_file()
                if opened or was_modified:
                    return
                need_render = True
            elif ch == "s" or k == KEY_CTRL_S:
                self.action_save_file()
                need_render = True
            elif ch == "w" or k == KEY_CTRL_W:
                if not self.action_close_file(to_splash=False):
                    if ch == "w":
                        return
                need_render = True
            elif ch == "l" or k == KEY_CTRL_L:
                self.action_goto_line()
                return
            elif ch == "a":
                self.action_about()
                need_render = True
            elif ch == "m":
                self.action_mem_info()
                need_render = True
            elif ch == "p" or k == KEY_CTRL_P:
                self.action_plugin_palette()
                need_render = True
            elif ch == "c":
                self.action_config_screen()
                need_render = True
            elif ch in ("?", "h") or k == KEY_CTRL_K:
                self.action_help()
                need_render = True
            elif ch == "1":
                self.terminal.term_init()
                self.config.set("SCREEN", "80x24")
                self.terminal.fixed_geometry = True
                self.terminal.default_cols = 80
                self.terminal.default_rows = 24
                self.terminal.cols = 80
                self.terminal.rows = 24
                if self.buffer.cursor_row >= self.buffer.top_row + 23:
                    self.buffer.cursor_row = max(0, self.buffer.top_row + 22)
                need_render = True
            elif ch == "2":
                self.terminal.term_init()
                self.config.set("SCREEN", "120x40")
                self.terminal.fixed_geometry = True
                self.terminal.default_cols = 120
                self.terminal.default_rows = 40
                self.terminal.cols = 120
                self.terminal.rows = 40
                need_render = True
            elif ch == "3":
                self.terminal.term_init()
                self.config.set("SCREEN", "NATIVE")
                self.terminal.fixed_geometry = False
                self.terminal.update_geometry()
                need_render = True
            elif ch == "q" or k == KEY_CTRL_Q:
                self.action_quit()
                return
            else:
                # Non-entry key exclusion: silently ignore Space, ESC, arrows
                continue

    def action_plugin_palette(self):
        """Display context-aware plugin palette modal and execute choice."""
        plugins = self.plugin_mgr.list_plugins()
        if not plugins:
            self.modal.show_notification(
                title="Plugin Palette",
                message="No plugins loaded.",
            )
            return

        choice = self.modal.show_menu(
            title="Plugin Palette",
            desc="Select a plugin to execute:",
            items=plugins,
        )
        if choice is not None and 0 <= choice < len(plugins):
            # Child pop-up isolation protocol (Section 8.4): clear parent menu
            geom = f"{self.terminal.cols}x{self.terminal.rows}"
            self.renderer.render_editor(self.buffer, geometry_str=geom)
            plugin_name, _ = plugins[choice]
            self.plugin_mgr.execute(plugin_name)

    def action_beautify(self):
        """Execute BEAUTIFY plugin on current block or document."""
        if not self.plugin_mgr.execute("BEAUTIFY"):
            self.modal.show_notification(
                title="Plugin Error",
                message="BEAUTIFY plugin not loaded.",
            )
        else:
            self.buffer.block_active = 0

    def action_config_screen(self):
        """Display centered Configuration Screen workspace."""
        self.terminal.hide_cursor()
        try:
            while True:
                cols = self.terminal.cols
                rows = self.terminal.rows
                cur_ram = self.config.get("RAMDRIVE", "PRESERVE").upper()
                if cur_ram == "PRESERVE":
                    ram_lbl = "Protected"
                elif cur_ram == "DISABLED":
                    ram_lbl = "Disabled"
                else:
                    ram_lbl = cur_ram.capitalize()

                geom_lbl = (
                    f"{cols}x{rows} (Native)"
                    if self.config.is_native_screen
                    else f"{cols}x{rows}"
                )

                cur_plg = self.config.get("PLUGIN", "AUTOLOAD").upper()
                if cur_plg in ("DEMAND", "ONDEMAND"):
                    plugin_lbl = "Demand"
                elif cur_plg in ("DISABLED", "OFF"):
                    plugin_lbl = "Disabled"
                else:
                    plugin_lbl = "Autoload"

                cfg_origin = (
                    "Loaded from SE.CFG"
                    if os.path.exists("SE.CFG")
                    else "Defaults"
                )

                lines = [
                    "SE - Configuration Manager",
                    "",
                    f"Config Status: {cfg_origin}",
                    "",
                    f"1. Screen Geometry  : {geom_lbl}",
                    f"2. RAM Drive Mode   : {ram_lbl}",
                    f"3. Max Doc Lines    : {self.config.max_lines}",
                    f"4. Tab Width        : {self.config.tab_width}",
                    f"5. Plugin Manager   : {plugin_lbl}",
                    "",
                    "[1-5]=Toggle Option  [S]=Save Config  [ESC]=Exit",
                ]
                geom = f"{self.terminal.cols}x{self.terminal.rows}"
                self.renderer.render_centered_workspace(
                    lines, self.buffer, geometry_str=geom
                )

                k = self.terminal.get_key()
                if not k:
                    continue
                ch = k.lower() if isinstance(k, str) else ""
                if k in (KEY_ESC, KEY_ENTER, "\r", "\x1b") or ch == "q":
                    return
                elif ch == "1":
                    self.terminal.term_init()
                    cur_screen = self.config.get("SCREEN", "120X40").upper()
                    if cur_screen == "80X24":
                        self.config.set("SCREEN", "120x40")
                        self.terminal.fixed_geometry = True
                        self.terminal.default_cols = 120
                        self.terminal.default_rows = 40
                        self.terminal.cols = 120
                        self.terminal.rows = 40
                    elif cur_screen == "120X40":
                        self.config.set("SCREEN", "NATIVE")
                        self.terminal.fixed_geometry = False
                        self.terminal.update_geometry()
                    else:
                        self.config.set("SCREEN", "80x24")
                        self.terminal.fixed_geometry = True
                        self.terminal.default_cols = 80
                        self.terminal.default_rows = 24
                        self.terminal.cols = 80
                        self.terminal.rows = 24
                elif ch == "2":
                    new_ram = (
                        "DISABLED" if cur_ram != "DISABLED" else "PRESERVE"
                    )
                    self.config.set("RAMDRIVE", new_ram)
                elif ch == "3":
                    cur_cap = self.config.max_lines
                    new_cap = "32K" if cur_cap == "16K" else "16K"
                    self.config.set("MAXLINES", new_cap)
                elif ch == "4":
                    new_tab = "4" if self.config.tab_width == 8 else "8"
                    self.config.set("TAB", new_tab)
                elif ch == "5":
                    cur_plg = self.config.get("PLUGIN", "AUTOLOAD").upper()
                    if cur_plg in ("AUTOLOAD", "AUTO"):
                        new_plg = "DEMAND"
                    elif cur_plg in ("DEMAND", "ONDEMAND"):
                        new_plg = "DISABLED"
                    else:
                        new_plg = "AUTOLOAD"
                    self.config.set("PLUGIN", new_plg)
                elif ch == "s":
                    self.config.save_config()
        finally:
            self.terminal.show_cursor()

