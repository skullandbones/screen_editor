"""
Plugin subsystem and Host API bridge for native Python SE editor.
Supports dynamic shared object (.so) plugins conforming to se_plugin_abi.h,
along with built-in modules and legacy Python plugin extensions.
"""

import ctypes
import os
import sys
from typing import Callable, List, Optional, Tuple

from se.terminal import (
    KEY_ESC,
    KEY_ENTER,
    KEY_TAB,
    KEY_BACKSPACE,
    KEY_DELETE,
    KEY_UP,
    KEY_DOWN,
    KEY_LEFT,
    KEY_RIGHT,
    KEY_HOME,
    KEY_END,
    KEY_PGUP,
    KEY_PGDN,
    KEY_INSERT,
    KEY_CTRL_A,
    KEY_CTRL_D,
    KEY_CTRL_E,
    KEY_CTRL_G,
    KEY_CTRL_P,
    KEY_CTRL_T,
)

# Identification Constants conforming to se_plugin_abi.h
SE_PLUGIN_MAGIC = 0x4C504553
SE_PLUGIN_ABI_VERSION = 0x0117
SE_PLUGIN_ENTRY_SYM = "se_plugin_get_descriptor"

# Capability Bitflags
SE_CAP_DOC_MUTATE = 0x0004
SE_CAP_MODAL_UI = 0x0008
SE_CAP_HAS_ABOUT = 0x0010
SE_CAP_HAS_CONFIG = 0x0020
SE_CAP_HAS_VFS = 0x0100

# Execution Return Codes
SE_PLUGIN_OK = 0
SE_PLUGIN_LINE_MOD = 1
SE_PLUGIN_DOC_MOD = 2
SE_PLUGIN_ERR = -1

PLUGIN_MAX_SLOTS = 16

# Key mapping from Python terminal symbolic keys to C config.h keycodes
KEY_MAP = {
    KEY_UP: 256,
    KEY_DOWN: 257,
    KEY_LEFT: 258,
    KEY_RIGHT: 259,
    KEY_HOME: 260,
    KEY_END: 261,
    KEY_PGUP: 262,
    KEY_PGDN: 263,
    KEY_INSERT: 264,
    KEY_DELETE: 127,
    "SHIFT_UP": 265,
    "SHIFT_DOWN": 266,
    "SHIFT_LEFT": 267,
    "SHIFT_RIGHT": 268,
    "JUMP_TOP": 20,
    "JUMP_BOTTOM": 7,
}

# Host API Callback Function Prototypes (64-Bit System V ABI)
FN_FETCH_LINE = ctypes.CFUNCTYPE(
    ctypes.c_uint16, ctypes.c_uint16, ctypes.c_void_p, ctypes.c_size_t
)
FN_STORE_LINE = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_uint16, ctypes.c_char_p
)
FN_INSERT_LINE = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_uint16, ctypes.c_char_p
)
FN_DELETE_LINE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_uint16)
FN_CLEAR_DOC = ctypes.CFUNCTYPE(None)
FN_GET_TOTAL_LINES = ctypes.CFUNCTYPE(ctypes.c_uint16)

FN_GET_CURSOR = ctypes.CFUNCTYPE(
    None, ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(ctypes.c_uint16)
)
FN_SET_CURSOR = ctypes.CFUNCTYPE(None, ctypes.c_uint16, ctypes.c_uint16)
FN_GET_GEOMETRY = ctypes.CFUNCTYPE(
    None, ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_uint8)
)

FN_PUTC = ctypes.CFUNCTYPE(None, ctypes.c_char)
FN_PRINT_STR = ctypes.CFUNCTYPE(None, ctypes.c_char_p)
FN_GET_KEY = ctypes.CFUNCTYPE(ctypes.c_int)
FN_CHECK_KEY = ctypes.CFUNCTYPE(ctypes.c_int)
FN_LOCATE = ctypes.CFUNCTYPE(None, ctypes.c_uint8, ctypes.c_uint8)
FN_HIDE_CURSOR = ctypes.CFUNCTYPE(None)
FN_SHOW_CURSOR = ctypes.CFUNCTYPE(None)

FN_SET_STATUS_MSG = ctypes.CFUNCTYPE(None, ctypes.c_char_p)
FN_REDRAW_SCREEN = ctypes.CFUNCTYPE(None)
FN_RENDER_STATUS_BAR = ctypes.CFUNCTYPE(None)
FN_MODAL_ALERT = ctypes.CFUNCTYPE(
    None, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p
)
FN_MODAL_CONFIRM = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_char_p,
)

FN_GET_BLOCK_BOUNDS = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_uint16),
    ctypes.POINTER(ctypes.c_uint16),
    ctypes.POINTER(ctypes.c_uint16),
    ctypes.POINTER(ctypes.c_uint16),
)
FN_GET_DOC_FILENAME = ctypes.CFUNCTYPE(ctypes.c_char_p)
FN_SAVE_FILE_DIALOG = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t
)

FN_PLUGIN_ACTION = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p
)


class SeHostAPI(ctypes.Structure):
    """
    Host API Dispatch Table matching se_host_api_t in se_plugin_abi.h.
    """

    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint16),
        ("reserved", ctypes.c_uint16),
        ("fetch_line", FN_FETCH_LINE),
        ("store_line", FN_STORE_LINE),
        ("insert_line", FN_INSERT_LINE),
        ("delete_line", FN_DELETE_LINE),
        ("clear_document", FN_CLEAR_DOC),
        ("get_total_lines", FN_GET_TOTAL_LINES),
        ("active_line_buf", ctypes.c_void_p),
        ("active_line_len", ctypes.POINTER(ctypes.c_uint16)),
        ("cur_doc_row", ctypes.POINTER(ctypes.c_uint16)),
        ("cur_col", ctypes.POINTER(ctypes.c_uint16)),
        ("doc_modified", ctypes.POINTER(ctypes.c_uint8)),
        ("get_cursor", FN_GET_CURSOR),
        ("set_cursor", FN_SET_CURSOR),
        ("get_geometry", FN_GET_GEOMETRY),
        ("putc", FN_PUTC),
        ("print_str", FN_PRINT_STR),
        ("get_key", FN_GET_KEY),
        ("check_key", FN_CHECK_KEY),
        ("locate", FN_LOCATE),
        ("hide_cursor", FN_HIDE_CURSOR),
        ("show_cursor", FN_SHOW_CURSOR),
        ("set_status_msg", FN_SET_STATUS_MSG),
        ("redraw_screen", FN_REDRAW_SCREEN),
        ("render_status_bar", FN_RENDER_STATUS_BAR),
        ("modal_alert", FN_MODAL_ALERT),
        ("modal_confirm", FN_MODAL_CONFIRM),
        ("get_block_bounds", FN_GET_BLOCK_BOUNDS),
        ("get_doc_filename", FN_GET_DOC_FILENAME),
        ("save_file_dialog", FN_SAVE_FILE_DIALOG),
    ]


class SePluginDesc(ctypes.Structure):
    """
    Plugin Descriptor Record matching se_plugin_desc_t in se_plugin_abi.h.
    """

    _fields_ = [
        ("magic", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint16),
        ("capabilities", ctypes.c_uint16),
        ("name", ctypes.c_char * 16),
        ("description", ctypes.c_char * 48),
        ("execute", FN_PLUGIN_ACTION),
        ("about", FN_PLUGIN_ACTION),
        ("config", FN_PLUGIN_ACTION),
        ("vfs_dispatch", FN_PLUGIN_ACTION),
    ]


class PluginSlot:
    """Represents a single plugin slot within the 8-slot registry."""

    def __init__(self, slot_id: int):
        self.slot_id = slot_id
        self.active = False
        self.is_builtin = False
        self.name = "--------"
        self.version = "--"
        self.description = ""
        self.capabilities = 0
        self.cdll = None
        self.desc: Optional[SePluginDesc] = None
        self.so_path = ""
        self.file_size = 0
        self.builtin_exec: Optional[Callable[[], int]] = None


class HostAPI:
    """
    Host API interface exposed to legacy Python plugins.
    Mirrors Z80 Upper Memory Host API trampoline vector table.
    """

    def __init__(self, editor):
        self._editor = editor

    def checkout_line(self, row: int) -> str:
        """Fetch line text at 0-based row index."""
        return self._editor.buffer.get_line(row)

    def commit_line(self, row: int, text: str):
        """Update line text at 0-based row index."""
        self._editor.buffer.set_line(row, text)

    def get_total_lines(self) -> int:
        """Return total document lines."""
        return self._editor.buffer.total_lines

    def get_cursor(self) -> Tuple[int, int]:
        """Return current cursor (row, col)."""
        return self._editor.buffer.cursor_row, self._editor.buffer.cursor_col

    def set_cursor(self, row: int, col: int):
        """Set current cursor (row, col)."""
        self._editor.buffer.cursor_row = max(
            0, min(self._editor.buffer.total_lines - 1, row)
        )
        self._editor.buffer.cursor_col = max(0, col)
        self._editor.buffer.target_col = self._editor.buffer.cursor_col

    def get_block_bounds(self) -> Optional[Tuple[int, int, int, int]]:
        """
        Return normalized (start_row, start_col, end_row, end_col) if active.
        """
        if self._editor.buffer.block_active > 0:
            return self._editor.buffer.get_normalized_block()
        return None

    def set_status_msg(self, msg: str):
        """Set transient status message displayed in status bar."""
        self._editor.status_msg = msg

    def show_modal(self, title: str, message: str):
        """Display a Tier 2 notification modal dialog."""
        self._editor.modal.show_notification(title, message)


class PluginBase:
    """Abstract base class for Python SE plugins."""

    NAME: str = "PLUGIN"
    DESCRIPTION: str = "Base SE Plugin"

    def run(self, api: HostAPI) -> bool:
        """Execute plugin action. Returns True on success."""
        raise NotImplementedError


class PluginManager:
    """
    Manages discovery, dynamic loading, and execution of SE plugins.
    Conforms strictly to 64-bit System V C ABI (se_plugin_abi.h).
    """

    def __init__(self, editor):
        self.editor = editor
        self.api = HostAPI(editor)
        self.search_path: str = "plugins:./plugins:."
        self.auto_probe: bool = False
        self.slots: List[PluginSlot] = [
            PluginSlot(i) for i in range(PLUGIN_MAX_SLOTS)
        ]
        self._init_builtins()
        self._init_host_api()
        self.autoload_plugins()

    def resolve_so_path(self, name: str) -> Optional[str]:
        if not name:
            return None
        if "/" in name:
            return name if os.path.isfile(name) else None
        base = os.path.splitext(name)[0].lower()
        for d in self.search_path.split(":"):
            d = d.strip()
            if not d:
                continue
            if name.endswith(".so"):
                p = os.path.join(d, name)
                if os.path.isfile(p):
                    return p
            p = os.path.join(d, f"{base}.so")
            if os.path.isfile(p):
                return p
        return None

    def save_plugin_cfg(self) -> bool:
        cfg_path = (
            "plugins/PLUGIN.CFG" if os.path.isdir("plugins") else "PLUGIN.CFG"
        )
        try:
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.write("# Linux Screen Editor (SE) Plugin Configuration\n")
                f.write(f"SEARCH_PATH={self.search_path}\n")
                f.write(f"AUTO_PROBE={'1' if self.auto_probe else '0'}\n\n")
                for i in range(PLUGIN_MAX_SLOTS):
                    s = self.slots[i]
                    if s.active and s.so_path:
                        fname = os.path.basename(s.so_path)
                        f.write(f"SLOT{i}={fname}\n")
                    else:
                        f.write(f"SLOT{i}=\n")
            return True
        except OSError:
            return False

    def _init_builtins(self):
        """Register permanent built-in plugins."""
        pass

    def _sync_host_api(self):
        """Sync host API workspace pointers with current editor state."""
        row = self.editor.buffer.cursor_row
        line = self.editor.buffer.get_line(row)
        encoded = line.encode("latin1", errors="replace")[:255]
        self._c_active_line_buf.value = encoded
        self._c_active_line_len.value = len(encoded)
        self._c_cur_doc_row.value = row
        self._c_cur_col.value = self.editor.buffer.cursor_col
        self._c_doc_modified.value = 1 if self.editor.buffer.modified else 0

    def _init_host_api(self):
        """Initialize ctypes SeHostAPI structure and callbacks."""
        self._c_active_line_buf = ctypes.create_string_buffer(256)
        self._c_active_line_len = ctypes.c_uint16(0)
        self._c_cur_doc_row = ctypes.c_uint16(0)
        self._c_cur_col = ctypes.c_uint16(0)
        self._c_doc_modified = ctypes.c_uint8(0)
        self._cached_fn_bytes = b""

        def cb_fetch_line(row, dest, max_len):
            if (
                row >= self.editor.buffer.total_lines
                or not dest
                or max_len == 0
            ):
                return 0
            line = self.editor.buffer.get_line(row)
            encoded = line.encode("utf-8", errors="replace")[: max_len - 1]
            ctypes.memmove(dest, encoded, len(encoded))
            ctypes.memset(dest + len(encoded), 0, 1)
            return len(encoded)

        def cb_store_line(row, src):
            if row >= self.editor.buffer.total_lines:
                return -1
            text = src.decode("utf-8", errors="replace") if src else ""
            self.editor.buffer.set_line(row, text)
            self.editor.buffer.modified = True
            return 0

        def cb_insert_line(row, src):
            if row > self.editor.buffer.total_lines:
                return -1
            text = src.decode("utf-8", errors="replace") if src else ""
            self.editor.buffer.lines.insert(row, text)
            self.editor.buffer.modified = True
            return 0

        def cb_delete_line(row):
            if row >= self.editor.buffer.total_lines:
                return -1
            self.editor.buffer.lines.pop(row)
            if not self.editor.buffer.lines:
                self.editor.buffer.lines = [""]
            self.editor.buffer.modified = True
            return 0

        def cb_clear_doc():
            self.editor.buffer.lines = [""]
            self.editor.buffer.cursor_row = 0
            self.editor.buffer.cursor_col = 0
            self.editor.buffer.target_col = 0
            self.editor.buffer.modified = False

        def cb_get_total_lines():
            return max(1, min(65535, self.editor.buffer.total_lines))

        def cb_get_cursor(row_p, col_p):
            if row_p:
                row_p[0] = max(0, min(65535, self.editor.buffer.cursor_row))
            if col_p:
                col_p[0] = max(0, min(65535, self.editor.buffer.cursor_col))

        def cb_set_cursor(row, col):
            self.editor.buffer.cursor_row = max(
                0, min(self.editor.buffer.total_lines - 1, row)
            )
            self.editor.buffer.cursor_col = max(0, col)
            self.editor.buffer.target_col = self.editor.buffer.cursor_col

        def cb_get_geometry(rows_p, cols_p):
            cols = self.editor.terminal.cols
            rows = self.editor.terminal.rows
            if rows_p:
                rows_p[0] = max(1, min(255, rows))
            if cols_p:
                cols_p[0] = max(1, min(255, cols))

        def cb_putc(c):
            if isinstance(c, bytes):
                sys.stdout.write(c.decode("latin1", errors="replace"))
            elif isinstance(c, int):
                sys.stdout.write(chr(c & 0xFF))
            else:
                sys.stdout.write(str(c))
            sys.stdout.flush()

        def cb_print_str(s):
            if s:
                if isinstance(s, bytes):
                    sys.stdout.write(s.decode("latin1", errors="replace"))
                else:
                    sys.stdout.write(str(s))
                sys.stdout.flush()

        def cb_get_key():
            k = self.editor.terminal.get_key(timeout=0.0)
            if k is None:
                return 0
            if k in KEY_MAP:
                return KEY_MAP[k]
            if len(k) == 1:
                return ord(k)
            return 0

        def cb_check_key():
            return 1 if self.editor.terminal.is_key_ready(timeout=0.0) else 0

        def cb_locate(row, col):
            self.editor.terminal.locate(row, col)
            self.editor.terminal.flush()

        def cb_hide_cursor():
            self.editor.terminal.hide_cursor()
            self.editor.terminal.flush()

        def cb_show_cursor():
            self.editor.terminal.show_cursor()
            self.editor.terminal.flush()

        def cb_set_status_msg(msg):
            if msg:
                text = (
                    msg.decode("utf-8", errors="replace")
                    if isinstance(msg, bytes)
                    else str(msg)
                )
                self.editor.status_msg = text
            else:
                self.editor.status_msg = ""

        def cb_redraw_screen():
            geom = f"{self.editor.terminal.cols}x{self.editor.terminal.rows}"
            self.editor.renderer.render_editor(
                self.editor.buffer, geometry_str=geom
            )
            self.editor.terminal.flush()

        def cb_render_status_bar():
            geom = f"{self.editor.terminal.cols}x{self.editor.terminal.rows}"
            self.editor.renderer.render_status_bar(
                self.editor.buffer, geometry_str=geom
            )
            self.editor.terminal.flush()

        def cb_modal_alert(title, msg1, msg2):
            t_str = (
                title.decode("utf-8", errors="replace")
                if isinstance(title, bytes)
                else str(title or "")
            )
            m1_str = (
                msg1.decode("utf-8", errors="replace")
                if isinstance(msg1, bytes)
                else str(msg1 or "")
            )
            m2_str = (
                msg2.decode("utf-8", errors="replace")
                if isinstance(msg2, bytes)
                else str(msg2 or "")
            )
            self.editor.modal.show_alert_50x7(t_str, m1_str, m2_str)

        def cb_modal_confirm(title, msg, btn1, btn2):
            t_str = (
                title.decode("utf-8", errors="replace")
                if isinstance(title, bytes)
                else str(title or "")
            )
            m_str = (
                msg.decode("utf-8", errors="replace")
                if isinstance(msg, bytes)
                else str(msg or "")
            )
            res = self.editor.modal.show_confirm(
                title=t_str,
                desc=m_str,
                query="",
            )
            return 1 if res == "y" else 0

        def cb_get_block_bounds(r1_p, c1_p, r2_p, c2_p):
            if self.editor.buffer.block_active <= 0:
                return 0
            bounds = self.editor.buffer.get_normalized_block()
            if bounds:
                sr, sc, er, ec = bounds
                if r1_p:
                    r1_p[0] = sr
                if c1_p:
                    c1_p[0] = sc
                if r2_p:
                    r2_p[0] = er
                if c2_p:
                    c2_p[0] = ec
                return 1
            return 0

        def cb_get_doc_filename():
            fn = self.editor.buffer.filename or ""
            self._cached_fn_bytes = fn.encode("utf-8")
            return self._cached_fn_bytes

        def cb_save_file_dialog(dest, max_len):
            if not dest or max_len == 0:
                return 0
            prefill = ""
            try:
                raw_bytes = ctypes.string_at(dest)
                prefill = raw_bytes.decode("latin1", errors="replace")
            except Exception:
                pass
            res = self.editor.action_directory_browser(
                mode="save",
                initial_text=prefill,
            )
            if res is not None:
                fn, _ = res
                if fn and fn.strip():
                    encoded = fn.strip().encode("latin1")[: max_len - 1]
                    ctypes.memmove(dest, encoded, len(encoded))
                    ctypes.memset(dest + len(encoded), 0, 1)
                    return 1
            return 0

        self._cbs = [
            FN_FETCH_LINE(cb_fetch_line),
            FN_STORE_LINE(cb_store_line),
            FN_INSERT_LINE(cb_insert_line),
            FN_DELETE_LINE(cb_delete_line),
            FN_CLEAR_DOC(cb_clear_doc),
            FN_GET_TOTAL_LINES(cb_get_total_lines),
            FN_GET_CURSOR(cb_get_cursor),
            FN_SET_CURSOR(cb_set_cursor),
            FN_GET_GEOMETRY(cb_get_geometry),
            FN_PUTC(cb_putc),
            FN_PRINT_STR(cb_print_str),
            FN_GET_KEY(cb_get_key),
            FN_CHECK_KEY(cb_check_key),
            FN_LOCATE(cb_locate),
            FN_HIDE_CURSOR(cb_hide_cursor),
            FN_SHOW_CURSOR(cb_show_cursor),
            FN_SET_STATUS_MSG(cb_set_status_msg),
            FN_REDRAW_SCREEN(cb_redraw_screen),
            FN_RENDER_STATUS_BAR(cb_render_status_bar),
            FN_MODAL_ALERT(cb_modal_alert),
            FN_MODAL_CONFIRM(cb_modal_confirm),
            FN_GET_BLOCK_BOUNDS(cb_get_block_bounds),
            FN_GET_DOC_FILENAME(cb_get_doc_filename),
            FN_SAVE_FILE_DIALOG(cb_save_file_dialog),
        ]

        active_ptr = ctypes.cast(
            self._c_active_line_buf, ctypes.c_void_p
        ).value
        self.c_host_api = SeHostAPI(
            struct_size=ctypes.sizeof(SeHostAPI),
            abi_version=SE_PLUGIN_ABI_VERSION,
            reserved=0,
            fetch_line=self._cbs[0],
            store_line=self._cbs[1],
            insert_line=self._cbs[2],
            delete_line=self._cbs[3],
            clear_document=self._cbs[4],
            get_total_lines=self._cbs[5],
            active_line_buf=active_ptr,
            active_line_len=ctypes.pointer(self._c_active_line_len),
            cur_doc_row=ctypes.pointer(self._c_cur_doc_row),
            cur_col=ctypes.pointer(self._c_cur_col),
            doc_modified=ctypes.pointer(self._c_doc_modified),
            get_cursor=self._cbs[6],
            set_cursor=self._cbs[7],
            get_geometry=self._cbs[8],
            putc=self._cbs[9],
            print_str=self._cbs[10],
            get_key=self._cbs[11],
            check_key=self._cbs[12],
            locate=self._cbs[13],
            hide_cursor=self._cbs[14],
            show_cursor=self._cbs[15],
            set_status_msg=self._cbs[16],
            redraw_screen=self._cbs[17],
            render_status_bar=self._cbs[18],
            modal_alert=self._cbs[19],
            modal_confirm=self._cbs[20],
            get_block_bounds=self._cbs[21],
            get_doc_filename=self._cbs[22],
            save_file_dialog=self._cbs[23],
        )

    def autoload_plugins(self):
        """
        Autoload dynamic shared libraries from PLUGIN.CFG or standard paths.
        """
        cfg_paths = [
            "plugins/PLUGIN.CFG",
            "PLUGIN.CFG",
        ]
        found = False
        for cfg_path in cfg_paths:
            if os.path.isfile(cfg_path):
                self._parse_plugin_cfg(cfg_path)
                found = True
                break

        if not found:
            return

        if self.auto_probe:
            for slot_id, mod_name in enumerate(
                ("wordcnt.so", "rot13.so", "beautify.so", "markdown.so")
            ):
                if not self.slots[slot_id].active:
                    p = self.resolve_so_path(mod_name)
                    if p:
                        self.load_so_into_slot(slot_id, p)

    def _parse_plugin_cfg(self, cfg_path: str):
        """Parse directives and slot assignments from PLUGIN.CFG."""
        try:
            with open(cfg_path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or line.startswith(";"):
                        continue
                    if line.startswith("SEARCH_PATH="):
                        val = line[len("SEARCH_PATH=") :].strip()
                        self.search_path = (
                            "plugins:./plugins:."
                            if val == "default" or not val
                            else val
                        )
                        continue
                    if line.startswith("AUTO_PROBE="):
                        val = line[len("AUTO_PROBE=") :].strip()
                        self.auto_probe = val in ("1", "y", "Y")
                        continue
                    if line.startswith("SLOT") and "=" in line:
                        slot_part, raw_target = line[4:].split("=", 1)
                        if slot_part.isdigit():
                            slot_id = int(slot_part)
                            target = raw_target.split(",", 1)[0].strip()
                            if target and 0 <= slot_id < PLUGIN_MAX_SLOTS:
                                p = self.resolve_so_path(target)
                                if p:
                                    self.load_so_into_slot(slot_id, p)
        except Exception:
            pass

    def load_so_into_slot(self, slot_id: int, so_path: str) -> bool:
        """
        Dynamically load a shared object library (.so) into a specified slot.
        """
        if not (0 <= slot_id < PLUGIN_MAX_SLOTS) or not so_path:
            return False
        if not os.path.isfile(so_path):
            return False

        try:
            cdll = ctypes.CDLL(so_path)
            get_desc = getattr(cdll, SE_PLUGIN_ENTRY_SYM, None)
            if not get_desc:
                return False
            get_desc.restype = ctypes.POINTER(SePluginDesc)
            get_desc.argtypes = []
            desc_ptr = get_desc()
            if not desc_ptr:
                return False
            desc = desc_ptr.contents
            if (
                desc.magic != SE_PLUGIN_MAGIC
                or desc.abi_version != SE_PLUGIN_ABI_VERSION
                or not desc.execute
            ):
                return False

            slot = self.slots[slot_id]
            slot.cdll = cdll
            slot.desc = desc
            slot.so_path = so_path
            slot.is_builtin = False
            raw_name = desc.name.decode("latin1", errors="replace")
            slot.name = raw_name.split("\x00")[0].strip()
            slot.version = "--"
            get_ver = getattr(cdll, "se_plugin_get_version", None)
            if get_ver:
                get_ver.restype = ctypes.c_char_p
                get_ver.argtypes = []
                raw_v = get_ver()
                if raw_v:
                    v_str = raw_v.decode("ascii", errors="replace").strip()
                    if v_str:
                        slot.version = v_str
            raw_desc = desc.description.decode("latin1", errors="replace")
            slot.description = raw_desc.split("\x00")[0].strip()
            slot.capabilities = desc.capabilities
            try:
                slot.file_size = os.path.getsize(so_path)
            except OSError:
                slot.file_size = 0
            slot.active = True
            return True
        except Exception:
            return False

    def unload_slot(self, slot_id: int):
        """Unload plugin at slot_id and reset slot to empty state."""
        if 0 <= slot_id < PLUGIN_MAX_SLOTS:
            slot = self.slots[slot_id]
            slot.active = False
            slot.is_builtin = False
            slot.name = "--------"
            slot.version = "--"
            slot.description = ""
            slot.capabilities = 0
            slot.file_size = 0
            slot.cdll = None
            slot.desc = None
            slot.so_path = ""

    def exec_slot(self, slot_id: int, action: int = 0) -> int:
        """Execute action on slot (0=execute, 1=about, 2=config)."""
        if not (0 <= slot_id < PLUGIN_MAX_SLOTS):
            return -1
        slot = self.slots[slot_id]
        if not slot.active:
            return -1

        if slot.is_builtin:
            if action == 0 and slot.builtin_exec:
                return slot.builtin_exec()
            elif action == 1:
                self.editor.modal.show_alert_50x7(
                    f"About {slot.name}",
                    slot.description,
                    "Builtin Native Subsystem Plugin",
                )
                return SE_PLUGIN_OK
            return SE_PLUGIN_OK

        if not slot.desc:
            return -1

        self._sync_host_api()
        host_ptr = ctypes.byref(self.c_host_api)

        res = SE_PLUGIN_OK
        try:
            if action == 0:
                if slot.desc.execute:
                    res = slot.desc.execute(host_ptr, None)
            elif action == 1:
                if slot.desc.about:
                    res = slot.desc.about(host_ptr, None)
                else:
                    self.editor.modal.show_alert_50x7(
                        f"About {slot.name}",
                        slot.description,
                        "Native Linux Dynamic Shared Object",
                    )
            elif action == 2:
                if slot.desc.config:
                    res = slot.desc.config(host_ptr, None)
                else:
                    self.editor.modal.show_alert_50x7(
                        "Configuration",
                        "This plugin has no configurable settings.",
                        "Default parameters are active.",
                    )
        except Exception:
            res = SE_PLUGIN_ERR

        if self._c_doc_modified.value:
            self.editor.buffer.modified = True

        return res

    def show_palette(self):
        """
        Display Archetype D Context Plugin Palette (Ctrl+P).
        """
        active_slots = [
            (i, s) for i, s in enumerate(self.slots) if s.active
        ]
        if not active_slots:
            self.editor.modal.show_alert_50x7(
                "Plugin Palette",
                "No plugins are currently loaded.",
                "Use Ctrl+Z to load dynamic plugins.",
            )
            return

        width = 50
        num_items = len(active_slots)
        cols, rows = self.editor.terminal.cols, self.editor.terminal.rows
        max_vis = PLUGIN_MAX_SLOTS if rows >= 32 else 8
        vis_rows = min(num_items, max_vis)
        height = vis_rows + 6
        top = max(1, ((rows - height) // 2) + 1)
        left = max(1, ((cols - width) // 2) + 1)
        title = "        Plugins for Editor (Run Plugin)         "
        selected = 0
        scroll_top = 0

        self.editor.terminal.hide_cursor()

        border_h = "+" + ("-" * (width - 2)) + "+"
        footer = " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit "

        while True:
            if selected < scroll_top:
                scroll_top = selected
            elif selected >= scroll_top + vis_rows:
                scroll_top = selected - vis_rows + 1

            self.editor.terminal.locate(top, left)
            self.editor.terminal.write(border_h)
            self.editor.terminal.locate(top + 1, left)
            self.editor.terminal.write(f"|{title.center(width - 2)}|")
            self.editor.terminal.locate(top + 2, left)
            self.editor.terminal.write(border_h)

            for row in range(vis_rows):
                idx = scroll_top + row
                slot_idx, slot = active_slots[idx]
                marker = ">" if idx == selected else " "
                row_str = (
                    f"{marker}[{slot_idx:02d}] "
                    f"{slot.name:<12.12}{slot.description:<30.30}"
                )
                padded = f"|{row_str.ljust(width - 2)}|"
                self.editor.terminal.locate(top + 3 + row, left)
                self.editor.terminal.write(padded)

            self.editor.terminal.locate(top + 3 + vis_rows, left)
            self.editor.terminal.write(border_h)
            self.editor.terminal.locate(top + 4 + vis_rows, left)
            self.editor.terminal.write(f"|{footer.center(width - 2)}|")
            self.editor.terminal.locate(top + 5 + vis_rows, left)
            self.editor.terminal.write(border_h)
            self.editor.terminal.flush()

            k = self.editor.terminal.get_key()
            if not k:
                continue

            if k in (KEY_ESC, KEY_CTRL_P, "q", "Q"):
                break

            if k == KEY_UP:
                selected = (selected - 1) % num_items
            elif k in (KEY_DOWN, KEY_TAB):
                selected = (selected + 1) % num_items
            elif k.isdigit():
                digit = int(k)
                target = None
                for idx, (s_i, _) in enumerate(active_slots):
                    if s_i == digit:
                        target = (idx, s_i)
                        break
                if target is not None:
                    selected = target[0]
                    slot_to_exec = target[1]
                    while self.editor.terminal.is_key_ready(0.0):
                        ch = self.editor.terminal.get_char(timeout=0.0)
                        if ch not in ("\r", "\n", None):
                            break
                    res = self.exec_slot(slot_to_exec, action=0)
                    if res == 17:
                        self.editor.action_quit()
                        return
                    break
            elif k in (KEY_ENTER, "\r", "\n"):
                slot_to_exec = active_slots[selected][0]
                while self.editor.terminal.is_key_ready(0.0):
                    ch = self.editor.terminal.get_char(timeout=0.0)
                    if ch not in ("\r", "\n", None):
                        break
                res = self.exec_slot(slot_to_exec, action=0)
                if res == 17:
                    self.editor.action_quit()
                    return
                break

        if self.editor.running:
            self.editor._refresh_editor_screen()

    def show_manager_ui(self):
        """
        Display interactive Plugin Manager UI (Ctrl+Z).
        """
        selected = 0
        scroll_top = 0
        self.editor.terminal.hide_cursor()

        while True:
            vis_rows = (
                PLUGIN_MAX_SLOTS if self.editor.terminal.rows >= 32 else 8
            )
            if vis_rows >= PLUGIN_MAX_SLOTS:
                scroll_top = 0
            elif selected < scroll_top:
                scroll_top = selected
            elif selected >= scroll_top + vis_rows:
                scroll_top = selected - vis_rows + 1

            active_count = sum(1 for s in self.slots if s.active)
            slot_lines = []
            for row in range(vis_rows):
                i = scroll_top + row
                slot = self.slots[i]
                marker = ">" if i == selected else " "
                if slot.active:
                    name_str = slot.name
                    ver_str = slot.version if slot.version else "--"
                    type_str = "BLTN" if slot.is_builtin else "SO"
                    mode_str = "BUILTIN" if slot.is_builtin else "SHARED LIB"
                    size_str = (
                        f"{slot.file_size}B" if slot.file_size > 0 else "--"
                    )
                    caps = slot.capabilities
                    if (caps & 0x0004) and (caps & 0x0008):
                        cap_str = "Doc, Modal"
                    elif caps & 0x0004:
                        cap_str = "Doc Mutate"
                    elif caps & 0x0008:
                        cap_str = "Modal UI"
                    elif caps & 0x0001:
                        cap_str = "Filter"
                    elif caps & 0x0002:
                        cap_str = "Read Only"
                    else:
                        cap_str = "Standard"
                    slot_lines.append(
                        f"  {marker}[{i:02d}] {name_str:<12.12} "
                        f"{ver_str:<6.6} {type_str:<4.4} {size_str:<7.7} "
                        f"{mode_str:<10.10} {cap_str:<13.13} [Ready] "
                    )
                else:
                    slot_lines.append(
                        f"  {marker}[{i:02d}] {'(empty slot)':<12.12} "
                        f"{'--':<6.6} {'--':<4.4} {'--':<7.7} {'--':<10.10} "
                        f"{'--':<13.13} [Free]  "
                    )

            lines = [
                "              SE - Plugin Manager "
                "(64-Bit Dynamic Shared Objects)",
                "",
                f"   Search: [{self.search_path:<32.32}]               "
                f"Loaded: [{active_count}/16]",
                "",
                "  Slot  Plugin Name  Ver    Type Size    Exec Mode  "
                "Capabilities  Status  ",
                "  -----+------------+------+----+-------+----------+"
                "-------------+--------",
            ] + slot_lines + [
                "",
                " [Up/Dn]=Sel   [L]=Load   [U]=Unload   [P]=Path   "
                "[S]=Save Config   [Q]=Exit",
            ]

            geom = f"{self.editor.terminal.cols}x{self.editor.terminal.rows}"
            self.editor.renderer.render_centered_workspace(
                lines, self.editor.buffer, geometry_str=geom
            )
            self.editor.terminal.flush()

            k = self.editor.terminal.get_key()
            if not k:
                continue

            if k in (KEY_ESC, "q", "Q"):
                break

            if k == KEY_UP:
                selected = (selected - 1) % PLUGIN_MAX_SLOTS
            elif k in (KEY_DOWN, KEY_TAB):
                selected = (selected + 1) % PLUGIN_MAX_SLOTS
            elif k in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9"):
                selected = int(k)
            elif k in ("u", "U"):
                self.unload_slot(selected)
            elif k in ("l", "L"):
                res = self.editor.action_directory_browser(mode="load_plugin")
                if res and res[0] and res[0].strip():
                    so_path = res[0].strip()
                    resolved = self.resolve_so_path(so_path) or so_path
                    if not self.load_so_into_slot(selected, resolved):
                        self.editor.modal.show_alert_50x7(
                            "Load Failed",
                            "Could not load shared object.",
                            so_path,
                        )
            elif k in ("p", "P"):
                path = self.editor.modal.prompt_text(
                    title="Edit Search Path",
                    prompt="Enter search path:",
                    initial_text=self.search_path,
                    max_len=256,
                )
                if path and path.strip():
                    self.search_path = path.strip()
            elif k in ("s", "S"):
                ok = self.save_plugin_cfg()
                self.editor.modal.show_alert_50x7(
                    "Save Plugin Configuration",
                    "[Saved to PLUGIN.CFG]"
                    if ok
                    else "[Error saving PLUGIN.CFG]",
                    "",
                )
            elif k in ("a", "A"):
                if self.slots[selected].active:
                    self.exec_slot(selected, action=1)
            elif k in (KEY_ENTER, "\r", "\n"):
                if self.slots[selected].active:
                    self.editor._refresh_editor_screen()
                    res = self.exec_slot(selected, action=0)
                    if res == 17:
                        self.editor.action_quit()
                    break
                else:
                    res = self.editor.action_directory_browser(
                        mode="load_plugin"
                    )
                    if res and res[0] and res[0].strip():
                        so_path = res[0].strip()
                        resolved = self.resolve_so_path(so_path) or so_path
                        if not self.load_so_into_slot(selected, resolved):
                            self.editor.modal.show_alert_50x7(
                                "Load Failed",
                                "Could not load shared object.",
                                so_path,
                            )

        self.editor._refresh_editor_screen()

    def list_plugins(self) -> List[Tuple[str, str]]:
        """Return list of (NAME, DESCRIPTION) for active registered plugins."""
        return [(s.name, s.description) for s in self.slots if s.active]

    def execute(self, name: str) -> bool:
        """Execute named plugin."""
        norm_name = name.strip().upper()
        for i, s in enumerate(self.slots):
            if s.active and s.name.upper() == norm_name:
                res = self.exec_slot(i, action=0)
                return res >= 0
        return False
