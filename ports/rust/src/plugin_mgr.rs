/*
 * plugin_mgr.rs - Dynamic Shared Object (.so) Plugin Architecture
 *
 * Conforms strictly to 64-bit System V C ABI Contract (se_plugin_abi.h).
 * Implements dlopen/dlsym/dlclose loader, trampoline callbacks,
 * Context Plugin Palette (Ctrl+P), and Plugin Manager UI (Ctrl+Z).
 *
 * Part of SE.COM / Linux Native Rust Profile (se-rs).
 */

use crate::block::*;
use crate::buffer::*;
use crate::config::*;
use crate::hal_linux::*;
use crate::ui_browser::*;
use crate::ui_modal::*;
use crate::ui_render::*;
use std::ffi::{c_char, c_int, c_void, CStr, CString};
use std::path::Path;
use std::ptr;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, OnceLock};

static PLUGIN_SEARCH_PATH: Mutex<Option<String>> = Mutex::new(None);
static PLUGIN_AUTO_PROBE: AtomicBool = AtomicBool::new(false);

pub fn get_plugin_search_path() -> String {
    let guard = PLUGIN_SEARCH_PATH.lock().unwrap();
    guard.clone().unwrap_or_else(|| "plugins:./plugins:.".to_string())
}

pub fn set_plugin_search_path(val: &str) {
    let mut guard = PLUGIN_SEARCH_PATH.lock().unwrap();
    if val == "default" || val.is_empty() {
        *guard = Some("plugins:./plugins:.".to_string());
    } else {
        *guard = Some(val.to_string());
    }
}

pub fn resolve_so_path(name: &str) -> Option<String> {
    if name.is_empty() {
        return None;
    }
    if name.contains('/') {
        if Path::new(name).exists() {
            return Some(name.to_string());
        }
        return None;
    }
    let base = name.split('.').next().unwrap_or(name).to_lowercase();
    let sp = get_plugin_search_path();
    for dir in sp.split(':') {
        let dir = dir.trim();
        if dir.is_empty() {
            continue;
        }
        if name.ends_with(".so") {
            let p = format!("{}/{}", dir, name);
            if Path::new(&p).exists() {
                return Some(p);
            }
        }
        let p = format!("{}/{}.so", dir, base);
        if Path::new(&p).exists() {
            return Some(p);
        }
    }
    None
}

pub fn save_plugin_cfg() -> bool {
    let cfg_path = if Path::new("plugins").is_dir() {
        "plugins/PLUGIN.CFG"
    } else {
        "PLUGIN.CFG"
    };
    let sp = get_plugin_search_path();
    let ap = PLUGIN_AUTO_PROBE.load(Ordering::SeqCst);
    let mut content = String::new();
    content.push_str("# Linux Screen Editor (SE) Plugin Configuration\n");
    content.push_str(&format!("SEARCH_PATH={}\n", sp));
    content.push_str(&format!("AUTO_PROBE={}\n\n", if ap { 1 } else { 0 }));

    {
        let reg = get_registry().lock().unwrap();
        for i in 0..PLUGIN_MAX_SLOTS {
            if reg[i].active && !reg[i].so_path.is_empty() {
                let fname = Path::new(&reg[i].so_path)
                    .file_name()
                    .and_then(|f| f.to_str())
                    .unwrap_or(&reg[i].so_path);
                content.push_str(&format!("SLOT{}={}\n", i, fname));
            } else {
                content.push_str(&format!("SLOT{}=\n", i));
            }
        }
    }

    std::fs::write(cfg_path, content).is_ok()
}

/* Identification Constants */
pub const SE_PLUGIN_MAGIC: u32 = 0x4C504553;
pub const SE_PLUGIN_ABI_VERSION: u16 = 0x0117;
pub const SE_PLUGIN_ENTRY_SYM: &str = "se_plugin_get_descriptor";

/* Capability Bitflags */
pub const SE_CAP_DOC_MUTATE: u16 = 0x0004;
pub const SE_CAP_MODAL_UI: u16 = 0x0008;
#[allow(dead_code)]
pub const SE_CAP_HAS_ABOUT: u16 = 0x0010;
#[allow(dead_code)]
pub const SE_CAP_HAS_CONFIG: u16 = 0x0020;
#[allow(dead_code)]
pub const SE_CAP_HAS_VFS: u16 = 0x0100;

/* Execution Return Codes */
pub const SE_PLUGIN_OK: c_int = 0;
pub const SE_PLUGIN_LINE_MOD: c_int = 1;
pub const SE_PLUGIN_DOC_MOD: c_int = 2;
#[allow(dead_code)]
pub const SE_PLUGIN_ERR: c_int = -1;

pub const PLUGIN_MAX_SLOTS: usize = 16;

pub const PLUG_CTX_EDITOR: u8 = 0;
pub const PLUG_CTX_SPLASH: u8 = 1;
pub const PLUG_CTX_CONFIG: u8 = 2;
pub const PLUG_CTX_MEM_INFO: u8 = 3;
pub const PLUG_CTX_PLUGIN_MGR: u8 = 4;
pub const PLUG_CTX_HELP: u8 = 5;

const RTLD_NOW: c_int = 2;

extern "C" {
    fn dlopen(filename: *const c_char, flags: c_int) -> *mut c_void;
    fn dlsym(handle: *mut c_void, symbol: *const c_char) -> *mut c_void;
    fn dlclose(handle: *mut c_void) -> c_int;
    fn dlerror() -> *mut c_char;
}

#[repr(C)]
pub struct SeHostApi {
    pub struct_size: u32,
    pub abi_version: u16,
    pub reserved: u16,

    pub fetch_line: Option<
        unsafe extern "C" fn(
            row: u16,
            dest: *mut c_char,
            max_len: usize,
        ) -> u16,
    >,
    pub store_line: Option<
        unsafe extern "C" fn(row: u16, src: *const c_char) -> c_int,
    >,
    pub insert_line: Option<
        unsafe extern "C" fn(row: u16, src: *const c_char) -> c_int,
    >,
    pub delete_line: Option<unsafe extern "C" fn(row: u16) -> c_int>,
    pub clear_document: Option<unsafe extern "C" fn()>,
    pub get_total_lines: Option<unsafe extern "C" fn() -> u16>,

    pub active_line_buf: *mut c_char,
    pub active_line_len: *mut u16,
    pub cur_doc_row: *mut u16,
    pub cur_col: *mut u16,
    pub doc_modified: *mut u8,

    pub get_cursor: Option<unsafe extern "C" fn(row: *mut u16, col: *mut u16)>,
    pub set_cursor: Option<unsafe extern "C" fn(row: u16, col: u16)>,
    pub get_geometry: Option<
        unsafe extern "C" fn(rows: *mut u8, cols: *mut u8),
    >,

    pub putc: Option<unsafe extern "C" fn(c: c_char)>,
    pub print_str: Option<unsafe extern "C" fn(s: *const c_char)>,
    pub get_key: Option<unsafe extern "C" fn() -> c_int>,
    pub check_key: Option<unsafe extern "C" fn() -> c_int>,
    pub locate: Option<unsafe extern "C" fn(row: u8, col: u8)>,
    pub hide_cursor: Option<unsafe extern "C" fn()>,
    pub show_cursor: Option<unsafe extern "C" fn()>,

    pub set_status_msg: Option<unsafe extern "C" fn(msg: *const c_char)>,
    pub redraw_screen: Option<unsafe extern "C" fn()>,
    pub render_status_bar: Option<unsafe extern "C" fn()>,
    pub modal_alert: Option<
        unsafe extern "C" fn(
            title: *const c_char,
            msg1: *const c_char,
            msg2: *const c_char,
        ),
    >,
    pub modal_confirm: Option<
        unsafe extern "C" fn(
            title: *const c_char,
            msg: *const c_char,
            btn1: *const c_char,
            btn2: *const c_char,
        ) -> c_int,
    >,

    pub get_block_bounds: Option<
        unsafe extern "C" fn(
            r1: *mut u16,
            c1: *mut u16,
            r2: *mut u16,
            c2: *mut u16,
        ) -> c_int,
    >,

    pub get_doc_filename: Option<unsafe extern "C" fn() -> *const c_char>,

    pub save_file_dialog: Option<
        unsafe extern "C" fn(dest: *mut c_char, max_len: usize) -> c_int,
    >,
}

unsafe impl Sync for SeHostApi {}
unsafe impl Send for SeHostApi {}

#[repr(C)]
pub struct SePluginDesc {
    pub magic: u32,
    pub abi_version: u16,
    pub capabilities: u16,
    pub name: [c_char; 16],
    pub description: [c_char; 48],
    pub execute: Option<
        unsafe extern "C" fn(
            host: *const SeHostApi,
            arg: *mut c_void,
        ) -> c_int,
    >,
    pub about: Option<
        unsafe extern "C" fn(
            host: *const SeHostApi,
            arg: *mut c_void,
        ) -> c_int,
    >,
    pub config: Option<
        unsafe extern "C" fn(
            host: *const SeHostApi,
            arg: *mut c_void,
        ) -> c_int,
    >,
    pub vfs_dispatch: Option<
        unsafe extern "C" fn(
            host: *const SeHostApi,
            arg: *mut c_void,
        ) -> c_int,
    >,
}

unsafe impl Sync for SePluginDesc {}
unsafe impl Send for SePluginDesc {}

/* Host API Workspace Buffers */
static mut G_ACTIVE_LINE_BUF: [c_char; 1024] = [0; 1024];
static mut G_ACTIVE_LINE_LEN: u16 = 0;
static mut G_CUR_DOC_ROW: u16 = 0;
static mut G_CUR_COL: u16 = 0;
static mut G_DOC_MODIFIED: u8 = 0;
static mut G_DOC_FILENAME: [c_char; 256] = [0; 256];
static mut G_STATUS_MSG: [c_char; 128] = [0; 128];

/* Trampoline Callbacks */
unsafe extern "C" fn host_fetch_line(
    row: u16,
    dest: *mut c_char,
    max_len: usize,
) -> u16 {
    if dest.is_null() || max_len == 0 {
        return 0;
    }
    let r = row as usize;
    let tot = get_total_lines();
    if r >= tot {
        *dest = 0;
        return 0;
    }
    let bytes = get_line_bytes(r);
    let copy_len = bytes.len().min(max_len.saturating_sub(1));
    for i in 0..copy_len {
        *dest.add(i) = bytes[i] as c_char;
    }
    *dest.add(copy_len) = 0;
    copy_len as u16
}

unsafe extern "C" fn host_store_line(
    row: u16,
    src: *const c_char,
) -> c_int {
    let r = row as usize;
    if r >= get_total_lines() {
        return -1;
    }
    let slice = if src.is_null() {
        &[][..]
    } else {
        CStr::from_ptr(src).to_bytes()
    };
    set_line_bytes(r, slice);
    buf_state().lock().unwrap().file_modified = 1;
    0
}

unsafe extern "C" fn host_insert_line(
    row: u16,
    src: *const c_char,
) -> c_int {
    let r = row as usize;
    let slice = if src.is_null() {
        &[][..]
    } else {
        CStr::from_ptr(src).to_bytes()
    };
    if insert_line_at(r, slice) == 0 {
        buf_state().lock().unwrap().file_modified = 1;
        0
    } else {
        -1
    }
}

unsafe extern "C" fn host_delete_line(row: u16) -> c_int {
    let r = row as usize;
    if delete_line_at(r) == 0 {
        buf_state().lock().unwrap().file_modified = 1;
        0
    } else {
        -1
    }
}

unsafe extern "C" fn host_clear_document() {
    buffer_reset_empty();
}

unsafe extern "C" fn host_get_total_lines() -> u16 {
    get_total_lines() as u16
}

unsafe extern "C" fn host_get_cursor(row: *mut u16, col: *mut u16) {
    let (r, c) = get_cur_pos();
    if !row.is_null() {
        *row = r as u16;
    }
    if !col.is_null() {
        *col = c as u16;
    }
}

unsafe extern "C" fn host_set_cursor(row: u16, col: u16) {
    let mut b = buf_state().lock().unwrap();
    let r = (row as usize).min(b.lines.len().saturating_sub(1));
    b.cur_row = r;
    b.cur_col = col as usize;
}

unsafe extern "C" fn host_get_geometry(rows: *mut u8, cols: *mut u8) {
    let (r, c) = get_active_dims();
    if !rows.is_null() {
        *rows = r;
    }
    if !cols.is_null() {
        *cols = c;
    }
}

unsafe extern "C" fn host_putc(c: c_char) {
    hal_console_putc(c as u8);
}

unsafe extern "C" fn host_print_str(s: *const c_char) {
    if !s.is_null() {
        let cstr = CStr::from_ptr(s);
        let s_lossy = String::from_utf8_lossy(cstr.to_bytes());
        hal_console_puts(&s_lossy);
    }
}

unsafe extern "C" fn host_get_key() -> c_int {
    let k = hal_keyboard_get_key();
    if k == 0 {
        return 0;
    }
    match k {
        KEY_UP => 256,
        KEY_DOWN => 257,
        KEY_LEFT => 258,
        KEY_RIGHT => 259,
        KEY_HOME => 260,
        KEY_END => 261,
        KEY_PGUP => 262,
        KEY_PGDN => 263,
        KEY_INS => 264,
        KEY_DEL => 127,
        _ => k as c_int,
    }
}

unsafe extern "C" fn host_check_key() -> c_int {
    hal_keyboard_check_key()
}

unsafe extern "C" fn host_locate(row: u8, col: u8) {
    hal_console_locate(row, col);
}

unsafe extern "C" fn host_hide_cursor() {
    hal_console_set_cursor_vis(0);
}

unsafe extern "C" fn host_show_cursor() {
    hal_console_set_cursor_vis(1);
}

unsafe extern "C" fn host_set_status_msg(msg: *const c_char) {
    if !msg.is_null() {
        let bytes = CStr::from_ptr(msg).to_bytes();
        let len = bytes.len().min(127);
        for i in 0..len {
            G_STATUS_MSG[i] = bytes[i] as c_char;
        }
        G_STATUS_MSG[len] = 0;
    } else {
        G_STATUS_MSG[0] = 0;
    }
}

unsafe extern "C" fn host_redraw_screen() {
    render_all_lines();
    hal_console_flush();
}

unsafe extern "C" fn host_render_status_bar() {
    crate::ui_render::render_status_bar();
    hal_console_flush();
}

unsafe extern "C" fn host_modal_alert(
    title: *const c_char,
    msg1: *const c_char,
    msg2: *const c_char,
) {
    let t = if title.is_null() {
        ""
    } else {
        CStr::from_ptr(title).to_str().unwrap_or("")
    };
    let m1 = if msg1.is_null() {
        ""
    } else {
        CStr::from_ptr(msg1).to_str().unwrap_or("")
    };
    let m2 = if msg2.is_null() {
        ""
    } else {
        CStr::from_ptr(msg2).to_str().unwrap_or("")
    };
    modal_alert(t, m1, m2);
}

unsafe extern "C" fn host_modal_confirm(
    title: *const c_char,
    msg: *const c_char,
    btn1: *const c_char,
    _btn2: *const c_char,
) -> c_int {
    let t = if title.is_null() {
        ""
    } else {
        CStr::from_ptr(title).to_str().unwrap_or("")
    };
    let m = if msg.is_null() {
        ""
    } else {
        CStr::from_ptr(msg).to_str().unwrap_or("")
    };
    let b1 = if btn1.is_null() {
        ""
    } else {
        CStr::from_ptr(btn1).to_str().unwrap_or("")
    };
    if modal_confirm(t, m, b1) == MODAL_RES_YES {
        1
    } else {
        0
    }
}

unsafe extern "C" fn host_get_block_bounds(
    r1: *mut u16,
    c1: *mut u16,
    r2: *mut u16,
    c2: *mut u16,
) -> c_int {
    if get_block_mode() == BLOCK_MODE_OFF {
        return 0;
    }
    let (sr, sc, er, ec) = get_norm_bounds();
    if !r1.is_null() {
        *r1 = sr as u16;
    }
    if !c1.is_null() {
        *c1 = sc as u16;
    }
    if !r2.is_null() {
        *r2 = er as u16;
    }
    if !c2.is_null() {
        *c2 = ec as u16;
    }
    1
}

unsafe extern "C" fn host_get_doc_filename() -> *const c_char {
    let b = buf_state().lock().unwrap();
    let fn_bytes = b.current_filename.as_bytes();
    let len = fn_bytes.len().min(255);
    for i in 0..len {
        G_DOC_FILENAME[i] = fn_bytes[i] as c_char;
    }
    G_DOC_FILENAME[len] = 0;
    ptr::addr_of!(G_DOC_FILENAME) as *const c_char
}

unsafe extern "C" fn host_save_file_dialog(
    dest: *mut c_char,
    max_len: usize,
) -> c_int {
    if dest.is_null() || max_len == 0 {
        return 0;
    }
    let prefill = if *dest != 0 {
        CStr::from_ptr(dest).to_str().ok()
    } else {
        None
    };
    if let Some(fname) = ui_browser_save_dialog_prefill(prefill) {
        let bytes = fname.as_bytes();
        let copy_len = bytes.len().min(max_len.saturating_sub(1));
        for i in 0..copy_len {
            *dest.add(i) = bytes[i] as c_char;
        }
        *dest.add(copy_len) = 0;
        1
    } else {
        *dest = 0;
        0
    }
}

fn get_host_api() -> &'static SeHostApi {
    static HOST_API_LOCK: OnceLock<SeHostApi> = OnceLock::new();
    HOST_API_LOCK.get_or_init(|| {
        SeHostApi {
            struct_size: std::mem::size_of::<SeHostApi>() as u32,
            abi_version: SE_PLUGIN_ABI_VERSION,
            reserved: 0,
            fetch_line: Some(host_fetch_line),
            store_line: Some(host_store_line),
            insert_line: Some(host_insert_line),
            delete_line: Some(host_delete_line),
            clear_document: Some(host_clear_document),
            get_total_lines: Some(host_get_total_lines),
            active_line_buf: ptr::addr_of_mut!(G_ACTIVE_LINE_BUF)
                as *mut c_char,
            active_line_len: ptr::addr_of_mut!(G_ACTIVE_LINE_LEN),
            cur_doc_row: ptr::addr_of_mut!(G_CUR_DOC_ROW),
            cur_col: ptr::addr_of_mut!(G_CUR_COL),
            doc_modified: ptr::addr_of_mut!(G_DOC_MODIFIED),
            get_cursor: Some(host_get_cursor),
            set_cursor: Some(host_set_cursor),
            get_geometry: Some(host_get_geometry),
            putc: Some(host_putc),
            print_str: Some(host_print_str),
            get_key: Some(host_get_key),
            check_key: Some(host_check_key),
            locate: Some(host_locate),
            hide_cursor: Some(host_hide_cursor),
            show_cursor: Some(host_show_cursor),
            set_status_msg: Some(host_set_status_msg),
            redraw_screen: Some(host_redraw_screen),
            render_status_bar: Some(host_render_status_bar),
            modal_alert: Some(host_modal_alert),
            modal_confirm: Some(host_modal_confirm),
            get_block_bounds: Some(host_get_block_bounds),
            get_doc_filename: Some(host_get_doc_filename),
            save_file_dialog: Some(host_save_file_dialog),
        }
    })
}

/* Built-in Plugin Execution Stubs */

/* Plugin Slot Tracking */
#[derive(Clone)]
pub struct PluginSlot {
    pub active: bool,
    pub is_builtin: bool,
    pub handle: *mut c_void,
    pub desc: *const SePluginDesc,
    pub so_path: String,
    pub name: String,
    pub version: String,
    pub description: String,
    pub capabilities: u16,
    pub file_size: u64,
}

unsafe impl Send for PluginSlot {}
unsafe impl Sync for PluginSlot {}

static PLUGIN_REGISTRY: OnceLock<Mutex<Vec<PluginSlot>>> = OnceLock::new();

fn get_registry() -> &'static Mutex<Vec<PluginSlot>> {
    PLUGIN_REGISTRY.get_or_init(|| {
        let mut slots = Vec::with_capacity(PLUGIN_MAX_SLOTS);
        for _ in 0..PLUGIN_MAX_SLOTS {
            slots.push(PluginSlot {
                active: false,
                is_builtin: false,
                handle: ptr::null_mut(),
                desc: ptr::null(),
                so_path: String::new(),
                name: String::new(),
                version: "--".to_string(),
                description: String::new(),
                capabilities: 0,
                file_size: 0,
            });
        }
        Mutex::new(slots)
    })
}

pub fn plugin_init_registry() {
    let mut reg = get_registry().lock().unwrap();
    for slot in reg.iter_mut() {
        if !slot.handle.is_null() {
            unsafe {
                dlclose(slot.handle);
            }
        }
        slot.active = false;
        slot.is_builtin = false;
        slot.handle = ptr::null_mut();
        slot.desc = ptr::null();
        slot.so_path.clear();
        slot.name.clear();
        slot.description.clear();
        slot.capabilities = 0;
    }
}

pub fn plugin_load_so_into_slot(slot: usize, so_path: &str) -> i32 {
    if slot >= PLUGIN_MAX_SLOTS || so_path.is_empty() {
        return -1;
    }
    let c_path = match CString::new(so_path) {
        Ok(c) => c,
        Err(_) => return -1,
    };
    unsafe {
        dlerror();
        let handle = dlopen(c_path.as_ptr(), RTLD_NOW);
        if handle.is_null() {
            return -1;
        }
        dlerror();
        let sym_name = match CString::new(SE_PLUGIN_ENTRY_SYM) {
            Ok(c) => c,
            Err(_) => {
                dlclose(handle);
                return -1;
            }
        };
        let sym = dlsym(handle, sym_name.as_ptr());
        let err = dlerror();
        if !err.is_null() || sym.is_null() {
            dlclose(handle);
            return -1;
        }
        type GetDescFn = unsafe extern "C" fn() -> *const SePluginDesc;
        let get_desc: GetDescFn = std::mem::transmute(sym);
        let desc_ptr = get_desc();
        if desc_ptr.is_null() {
            dlclose(handle);
            return -1;
        }
        let desc = &*desc_ptr;
        if desc.magic != SE_PLUGIN_MAGIC
            || desc.abi_version != SE_PLUGIN_ABI_VERSION
            || desc.execute.is_none()
        {
            dlclose(handle);
            return -1;
        }
        let name_bytes: Vec<u8> = desc.name
            .iter()
            .take_while(|&&c| c != 0)
            .map(|&c| c as u8)
            .collect();
        let desc_bytes: Vec<u8> = desc.description
            .iter()
            .take_while(|&&c| c != 0)
            .map(|&c| c as u8)
            .collect();
        let name = String::from_utf8_lossy(&name_bytes).into_owned();
        let description = String::from_utf8_lossy(&desc_bytes).into_owned();
        let mut version = "--".to_string();
        if let Ok(ver_sym) = CString::new("se_plugin_get_version") {
            dlerror();
            let vsym = dlsym(handle, ver_sym.as_ptr());
            let verr = dlerror();
            if verr.is_null() && !vsym.is_null() {
                type GetVerFn = unsafe extern "C" fn() -> *const c_char;
                let get_ver: GetVerFn = std::mem::transmute(vsym);
                let vptr = get_ver();
                if !vptr.is_null() {
                    let s = CStr::from_ptr(vptr).to_string_lossy();
                    if !s.is_empty() {
                        version = s.into_owned();
                    }
                }
            }
        }
        let caps = desc.capabilities;
        let file_size = std::fs::metadata(so_path)
            .map(|m| m.len())
            .unwrap_or(0);

        let mut reg = get_registry().lock().unwrap();
        if !reg[slot].handle.is_null() {
            dlclose(reg[slot].handle);
        }
        reg[slot] = PluginSlot {
            active: true,
            is_builtin: false,
            handle,
            desc: desc_ptr,
            so_path: so_path.to_string(),
            name,
            version,
            description,
            capabilities: caps,
            file_size,
        };
    }
    slot as i32
}

#[allow(dead_code)]
pub fn plugin_load_so(so_path: &str) -> i32 {
    let reg = get_registry().lock().unwrap();
    for slot in 0..PLUGIN_MAX_SLOTS {
        if !reg[slot].active {
            drop(reg);
            return plugin_load_so_into_slot(slot, so_path);
        }
    }
    -1
}

pub fn plugin_unload_slot(slot: usize) {
    if slot >= PLUGIN_MAX_SLOTS {
        return;
    }
    let mut reg = get_registry().lock().unwrap();
    if reg[slot].active {
        if !reg[slot].handle.is_null() {
            unsafe {
                dlclose(reg[slot].handle);
            }
        }
        reg[slot] = PluginSlot {
            active: false,
            is_builtin: false,
            handle: ptr::null_mut(),
            desc: ptr::null(),
            so_path: String::new(),
            name: String::new(),
            version: "--".to_string(),
            description: String::new(),
            capabilities: 0,
            file_size: 0,
        };
    }
}

pub fn plugin_cleanup() {
    for i in 0..PLUGIN_MAX_SLOTS {
        plugin_unload_slot(i);
    }
}

pub fn plugin_autoload_mgr() {
    plugin_init_registry();

    let cfg_paths = ["plugins/PLUGIN.CFG", "PLUGIN.CFG"];
    let mut found_cfg = false;
    for path in &cfg_paths {
        if let Ok(content) = std::fs::read_to_string(path) {
            found_cfg = true;
            for line in content.lines() {
                let trimmed = line.trim();
                if trimmed.starts_with('#') || trimmed.starts_with(';') ||
                    trimmed.is_empty() {
                    continue;
                }
                if trimmed.starts_with("SEARCH_PATH=") {
                    let val = trimmed["SEARCH_PATH=".len()..].trim();
                    set_plugin_search_path(val);
                    continue;
                }
                if trimmed.starts_with("AUTO_PROBE=") {
                    let val = trimmed["AUTO_PROBE=".len()..].trim();
                    PLUGIN_AUTO_PROBE.store(
                        val == "1" || val == "y" || val == "Y",
                        Ordering::SeqCst,
                    );
                    continue;
                }
                if let Some(rest) = trimmed.strip_prefix("SLOT") {
                    if let Some((slot_str, raw_val)) = rest.split_once('=') {
                        if let Ok(slot) = slot_str.parse::<usize>() {
                            if slot < PLUGIN_MAX_SLOTS {
                                let val = raw_val
                                    .split(',')
                                    .next()
                                    .unwrap_or("")
                                    .trim();
                                if !val.is_empty() {
                                    if let Some(resolved) = resolve_so_path(val)
                                    {
                                        plugin_load_so_into_slot(
                                            slot, &resolved,
                                        );
                                    }
                                }
                            }
                        }
                    }
                }
            }
            break;
        }
    }

    if !found_cfg {
        return;
    }

    if PLUGIN_AUTO_PROBE.load(Ordering::SeqCst) {
        let slot0_empty = {
            let reg = get_registry().lock().unwrap();
            !reg[0].active
        };
        if slot0_empty {
            if let Some(p) = resolve_so_path("wordcnt.so") {
                plugin_load_so_into_slot(0, &p);
            }
        }

        let slot1_empty = {
            let reg = get_registry().lock().unwrap();
            !reg[1].active
        };
        if slot1_empty {
            if let Some(p) = resolve_so_path("rot13.so") {
                plugin_load_so_into_slot(1, &p);
            }
        }

        let slot2_empty = {
            let reg = get_registry().lock().unwrap();
            !reg[2].active
        };
        if slot2_empty {
            if let Some(p) = resolve_so_path("beautify.so") {
                plugin_load_so_into_slot(2, &p);
            }
        }

        let slot3_empty = {
            let reg = get_registry().lock().unwrap();
            !reg[3].active
        };
        if slot3_empty {
            if let Some(p) = resolve_so_path("markdown.so") {
                plugin_load_so_into_slot(3, &p);
            }
        }
    }
}

pub fn plugin_exec_slot(slot: usize, action: u8) -> i32 {
    if slot >= PLUGIN_MAX_SLOTS {
        return -1;
    }
    let (desc_ptr, is_active, name, description) = {
        let reg = get_registry().lock().unwrap();
        if !reg[slot].active || reg[slot].desc.is_null() {
            return -1;
        }
        (
            reg[slot].desc,
            reg[slot].active,
            reg[slot].name.clone(),
            reg[slot].description.clone(),
        )
    };
    if !is_active || desc_ptr.is_null() {
        return -1;
    }

    let desc = unsafe { &*desc_ptr };
    let host = get_host_api();

    let (cr, _) = get_cur_pos();
    pack_line(cr);
    unpack_line(cr);
    unsafe {
        let b = buf_state().lock().unwrap();
        let len = b.active_line_buf.len().min(1023);
        for i in 0..len {
            G_ACTIVE_LINE_BUF[i] = b.active_line_buf[i] as c_char;
        }
        G_ACTIVE_LINE_BUF[len] = 0;
        G_ACTIVE_LINE_LEN = len as u16;
        G_CUR_DOC_ROW = b.cur_row as u16;
        G_CUR_COL = b.cur_col as u16;
        G_DOC_MODIFIED = b.file_modified;

        let fn_bytes = b.current_filename.as_bytes();
        let fn_len = fn_bytes.len().min(255);
        for i in 0..fn_len {
            G_DOC_FILENAME[i] = fn_bytes[i] as c_char;
        }
        G_DOC_FILENAME[fn_len] = 0;
    }

    let mut res = SE_PLUGIN_OK;
    if action == 0 {
        if let Some(exec_fn) = desc.execute {
            res = unsafe {
                exec_fn(host as *const SeHostApi, ptr::null_mut())
            };
        }
    } else if action == 1 {
        if let Some(about_fn) = desc.about {
            res = unsafe {
                about_fn(host as *const SeHostApi, ptr::null_mut())
            };
        } else {
            modal_alert(
                &format!("About {}", name),
                &description,
                "Native Linux Dynamic Shared Object",
            );
        }
    } else if action == 2 {
        if let Some(cfg_fn) = desc.config {
            res = unsafe {
                cfg_fn(host as *const SeHostApi, ptr::null_mut())
            };
        } else {
            modal_alert(
                "Configuration",
                "This plugin has no configurable settings.",
                "Default parameters are active.",
            );
        }
    }

    if res == SE_PLUGIN_LINE_MOD {
        unsafe {
            let mut b = buf_state().lock().unwrap();
            let len = (G_ACTIVE_LINE_LEN as usize).min(1023);
            b.active_line_buf.clear();
            for i in 0..len {
                b.active_line_buf.push(G_ACTIVE_LINE_BUF[i] as u8);
            }
            b.active_line_dirty = 1;
            b.file_modified = 1;
        }
        let (ncr, _) = get_cur_pos();
        pack_line(ncr);
        render_all_lines();
    } else if res == SE_PLUGIN_DOC_MOD {
        let (ncr, _) = get_cur_pos();
        unpack_line(ncr);
        render_all_lines();
    }

    res
}

pub fn show_plugin_palette_ctx(ctx: u8) {
    let (active_rows, active_cols) = get_active_dims();
    let mut active_indices = Vec::new();
    let mut items = Vec::new();

    {
        let reg = get_registry().lock().unwrap();
        for i in 0..PLUGIN_MAX_SLOTS {
            if reg[i].active && !reg[i].desc.is_null() {
                active_indices.push(i);
                items.push((reg[i].name.clone(), reg[i].description.clone()));
            }
        }
    }

    if items.is_empty() {
        modal_alert(
            "Plugin Palette",
            "No plugins are currently loaded.",
            "Use Ctrl+Z to load dynamic plugins.",
        );
        return;
    }

    let num_items = items.len();
    let max_vis = if active_rows >= 32 {
        PLUGIN_MAX_SLOTS
    } else {
        8
    };
    let vis_rows = num_items.min(max_vis);
    let width: u8 = 50;
    let height: u8 = (vis_rows as u8) + 6;
    let top = if active_rows > height {
        ((active_rows - height) / 2) + 1
    } else {
        1
    };
    let left = if active_cols > width {
        ((active_cols - width) / 2) + 1
    } else {
        1
    };

    let title = match ctx {
        PLUG_CTX_EDITOR => "        Plugins for Editor (Run Plugin)         ",
        PLUG_CTX_SPLASH => "          All Available Installed Plugins       ",
        PLUG_CTX_CONFIG => "       Plugins with Configurable Settings       ",
        PLUG_CTX_MEM_INFO => "        Plugins with Far RAM Memory Usage       ",
        PLUG_CTX_PLUGIN_MGR => {
            "            Installed Plugin Catalog            "
        }
        PLUG_CTX_HELP => "       Plugins with Embedded Documentation      ",
        _ => "          All Available Installed Plugins       ",
    };

    let mut sel = 0usize;
    let mut scroll_top = 0usize;
    hal_console_set_cursor_vis(0);

    loop {
        if sel < scroll_top {
            scroll_top = sel;
        } else if sel >= scroll_top + vis_rows {
            scroll_top = sel - vis_rows + 1;
        }

        modal_draw_frame(top, left, width, height, title);

        for row in 0..vis_rows {
            let idx = scroll_top + row;
            let (ref name, ref desc) = items[idx];
            let slot_idx = active_indices[idx];
            let marker = if idx == sel { '>' } else { ' ' };
            let line_str = format!(
                "{}[{:02}] {:<12.12}{:<30.30}",
                marker, slot_idx, name, desc
            );
            modal_draw_row_left(top + 3 + row as u8, left, width, &line_str);
        }

        modal_draw_horiz_border(top + 3 + vis_rows as u8, left, width);
        modal_draw_row_centered(
            top + 4 + vis_rows as u8,
            left,
            width,
            " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ",
        );
        hal_console_flush();

        let mut k = hal_keyboard_get_key();
        while k == 0 {
            std::thread::sleep(std::time::Duration::from_millis(10));
            k = hal_keyboard_get_key();
        }
        if k == KEY_ESC || k == KEY_CTRL_P || k == b'q' || k == b'Q' {
            if get_is_splash_screen() == 0 {
                hal_console_set_cursor_vis(1);
                render_all_lines();
            }
            return;
        }
        if k == KEY_UP {
            sel = if sel > 0 { sel - 1 } else { num_items - 1 };
            continue;
        }
        if k == KEY_DOWN || k == KEY_TAB {
            sel = (sel + 1) % num_items;
            continue;
        }
        if (b'0'..=b'9').contains(&k) {
            let target = (k - b'0') as usize;
            for (idx, &slot_idx) in active_indices.iter().enumerate() {
                if slot_idx == target || idx == target {
                    sel = idx;
                    break;
                }
            }
            while hal_keyboard_check_key() != 0 {
                let ch = hal_keyboard_get_key();
                if ch != b'\r' && ch != b'\n' && ch != KEY_ENTER && ch > 0 {
                    break;
                }
            }
            break;
        }
        if k == KEY_ENTER {
            while hal_keyboard_check_key() != 0 {
                let ch = hal_keyboard_get_key();
                if ch != b'\r' && ch != b'\n' && ch != KEY_ENTER && ch > 0 {
                    break;
                }
            }
            break;
        }
    }

    let slot_to_exec = active_indices[sel];
    let res = plugin_exec_slot(slot_to_exec, 0);
    if res == KEY_CTRL_Q as c_int || res == 17 {
        if modal_confirm_save_changes() != MODAL_RES_CANCEL {
            set_exit_flag(1);
            return;
        }
    }

    if get_is_splash_screen() == 0 {
        hal_console_set_cursor_vis(1);
        clear_screen();
        render_all_lines();
    }
}

pub fn show_plugin_palette() {
    let ctx = if get_is_splash_screen() != 0 {
        PLUG_CTX_SPLASH
    } else {
        PLUG_CTX_EDITOR
    };
    show_plugin_palette_ctx(ctx);
}

pub fn plugin_manager_ui() {
    let mut selected: usize = 0;
    let mut scroll_top: usize = 0;

    hal_console_set_cursor_vis(0);

    loop {
        let (active_rows, _) = get_active_dims();
        let vis_rows: usize = if active_rows >= 32 {
            PLUGIN_MAX_SLOTS
        } else {
            8
        };
        if vis_rows >= PLUGIN_MAX_SLOTS {
            scroll_top = 0;
        } else if selected < scroll_top {
            scroll_top = selected;
        } else if selected >= scroll_top + vis_rows {
            scroll_top = selected - vis_rows + 1;
        }

        let sp = get_plugin_search_path();
        let (active_count, slot_lines) = {
            let reg = get_registry().lock().unwrap();
            let mut count = 0;
            for i in 0..PLUGIN_MAX_SLOTS {
                if reg[i].active {
                    count += 1;
                }
            }
            let mut rows = Vec::with_capacity(vis_rows);
            for row in 0..vis_rows {
                let i = scroll_top + row;
                let marker = if i == selected { '>' } else { ' ' };
                if reg[i].active {
                    let ver_str = if reg[i].version.is_empty() {
                        "--"
                    } else {
                        reg[i].version.as_str()
                    };
                    let type_str = if reg[i].is_builtin {
                        "BLTN"
                    } else {
                        "SO"
                    };
                    let mode_str = if reg[i].is_builtin {
                        "BUILTIN"
                    } else {
                        "SHARED LIB"
                    };
                    let size_str = if reg[i].file_size > 0 {
                        format!("{}B", reg[i].file_size)
                    } else {
                        "--".to_string()
                    };
                    let caps = reg[i].capabilities;
                    let cap_str = if (caps & 0x0004 != 0) &&
                                     (caps & 0x0008 != 0) {
                        "Doc, Modal"
                    } else if caps & 0x0004 != 0 {
                        "Doc Mutate"
                    } else if caps & 0x0008 != 0 {
                        "Modal UI"
                    } else if caps & 0x0001 != 0 {
                        "Filter"
                    } else if caps & 0x0002 != 0 {
                        "Read Only"
                    } else {
                        "Standard"
                    };
                    rows.push(format!(
                        "  {}[{:02}] {:<12.12} {:<6.6} {:<4.4} {:<7.7} \
                         {:<10.10} {:<13.13} [Ready] ",
                        marker, i, reg[i].name, ver_str, type_str, size_str,
                        mode_str, cap_str
                    ));
                } else {
                    rows.push(format!(
                        "  {}[{:02}] {:<12.12} {:<6.6} {:<4.4} {:<7.7} \
                         {:<10.10} {:<13.13} [Free]  ",
                        marker, i, "(empty slot)", "--", "--", "--", "--", "--"
                    ));
                }
            }
            (count, rows)
        };

        let l0 = "              SE - Plugin Manager \
                  (64-Bit Dynamic Shared Objects)".to_string();
        let l1 = String::new();
        let l2 = format!(
            "   Search: [{:<32.32}]               Loaded: [{}/16]",
            sp, active_count
        );
        let l3 = String::new();
        let l4 = "  Slot  Plugin Name  Ver    Type Size    Exec Mode  \
                  Capabilities  Status  ".to_string();
        let l5 = "  -----+------------+------+----+-------+----------+\
                  -------------+--------".to_string();
        let l14 = String::new();
        let l15 = " [Up/Dn]=Sel   [L]=Load   [U]=Unload   [P]=Path   \
                   [S]=Save Config   [Q]=Exit".to_string();

        let mut lines = Vec::with_capacity(8 + vis_rows);
        lines.push(l0.as_str());
        lines.push(l1.as_str());
        lines.push(l2.as_str());
        lines.push(l3.as_str());
        lines.push(l4.as_str());
        lines.push(l5.as_str());
        for r in &slot_lines {
            lines.push(r.as_str());
        }
        lines.push(l14.as_str());
        lines.push(l15.as_str());

        crate::ui_render::render_centered_text_block(&lines, 75);
        hal_console_flush();
        hal_console_flush();

        let mut k = hal_keyboard_get_key();
        while k == 0 {
            std::thread::sleep(std::time::Duration::from_millis(10));
            k = hal_keyboard_get_key();
        }

        if k == KEY_ESC || k == b'q' || k == b'Q' {
            break;
        }

        if k == KEY_UP {
            selected = if selected == 0 {
                PLUGIN_MAX_SLOTS - 1
            } else {
                selected - 1
            };
        } else if k == KEY_DOWN {
            selected = (selected + 1) % PLUGIN_MAX_SLOTS;
        } else if (b'0'..=b'9').contains(&k) {
            selected = (k - b'0') as usize;
        } else if k == b'u' || k == b'U' {
            plugin_unload_slot(selected);
        } else if k == b'l' || k == b'L' {
            if let Some(path) =
                crate::ui_browser::ui_browser_load_plugin_dialog()
            {
                if !path.trim().is_empty() {
                    let to_load = resolve_so_path(path.trim())
                        .unwrap_or_else(|| path.trim().to_string());
                    if plugin_load_so_into_slot(selected, &to_load) < 0 {
                        modal_alert(
                            "Load Failed",
                            "Could not load shared object.",
                            "Check file path and ABI version.",
                        );
                    }
                }
            }
        } else if k == b'p' || k == b'P' {
            let mut path_buf = get_plugin_search_path();
            let res = modal_prompt_text(
                "Edit Search Path",
                "Enter search path:",
                &mut path_buf,
                256,
            );
            if res == KEY_ENTER && !path_buf.trim().is_empty() {
                set_plugin_search_path(path_buf.trim());
            }
        } else if k == b's' || k == b'S' {
            let ok = save_plugin_cfg();
            modal_alert(
                "Save Plugin Configuration",
                if ok {
                    "[Saved to PLUGIN.CFG]"
                } else {
                    "[Error saving PLUGIN.CFG]"
                },
                "",
            );
        } else if k == b'a' || k == b'A' {
            plugin_exec_slot(selected, 1);
        } else if k == KEY_ENTER {
            let active = {
                let reg = get_registry().lock().unwrap();
                reg[selected].active
            };
            if active {
                let res = plugin_exec_slot(selected, 0);
                if res == KEY_CTRL_Q as c_int || res == 17 {
                    if modal_confirm_save_changes() != MODAL_RES_CANCEL {
                        set_exit_flag(1);
                    }
                }
                break;
            } else {
                if let Some(path) =
                    crate::ui_browser::ui_browser_load_plugin_dialog()
                {
                    if !path.trim().is_empty() {
                        let to_load = resolve_so_path(path.trim())
                            .unwrap_or_else(|| path.trim().to_string());
                        if plugin_load_so_into_slot(selected, &to_load) < 0 {
                            modal_alert(
                                "Load Failed",
                                "Could not load shared object.",
                                "Check file path and ABI version.",
                            );
                        }
                    }
                }
            }
        }
    }

    if get_is_splash_screen() == 0 {
        hal_console_set_cursor_vis(1);
        render_all_lines();
    }
}
