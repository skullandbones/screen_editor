/*
 * plugin_mgr.rs - Built-in plugins, Archetype D Plugin Palette, and Manager
 *
 * Part of SE.COM / Linux Native Rust Profile (se-rs).
 * Adheres strictly to UI_UX_DESIGN.md Section 8.4 and Section 12.
 */

use crate::beautify::*;
use crate::buffer::*;
use crate::config::*;
use crate::hal_linux::*;
use crate::ui_modal::*;
use crate::ui_render::*;

fn run_rot13_line() {
    let mut b = buf_state().lock().unwrap();
    for ch in &mut b.active_line_buf {
        if *ch >= b'a' && *ch <= b'z' {
            *ch = b'a' + ((*ch - b'a' + 13) % 26);
        } else if *ch >= b'A' && *ch <= b'Z' {
            *ch = b'A' + ((*ch - b'A' + 13) % 26);
        }
    }
    b.active_line_dirty = 1;
    b.file_modified = 1;
    let cr = b.cur_row;
    drop(b);
    pack_line(cr);
}

fn run_wordcount() {
    let (cr, _) = get_cur_pos();
    pack_line(cr);
    let tot = get_total_lines();
    let mut words = 0usize;
    let mut chars = 0usize;

    for r in 0..tot {
        let line = get_line_bytes(r);
        chars += line.len();
        let mut in_word = false;
        for &c in &line {
            if c == b' ' || c == b'\t' {
                in_word = false;
            } else if !in_word {
                in_word = true;
                words += 1;
            }
        }
    }

    let msg = format!(
        "Lines: {}  Words: {}  Chars: {}",
        tot, words, chars
    );
    modal_alert("Document Statistics", &msg, "");
}

pub const PLUG_CTX_EDITOR: u8 = 0;
pub const PLUG_CTX_SPLASH: u8 = 1;
pub const PLUG_CTX_CONFIG: u8 = 2;
pub const PLUG_CTX_MEM_INFO: u8 = 3;
pub const PLUG_CTX_PLUGIN_MGR: u8 = 4;
pub const PLUG_CTX_HELP: u8 = 5;

const PALETTE_ITEMS: [(&str, &str); 3] = [
    ("WORDCNT", "Modal Dialog Summary"),
    ("ROT13", "Mutates Active Document"),
    ("BEAUTIFY", "Mutates Active Document"),
];

pub fn show_plugin_palette_ctx(ctx: u8) {
    let (active_rows, active_cols) = get_active_dims();
    let width: u8 = 50;
    let height: u8 = 9;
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
    hal_console_set_cursor_vis(0);

    loop {
        modal_draw_frame(top, left, width, height, title);

        for i in 0..3 {
            let marker = if i == sel { '>' } else { ' ' };
            let (name, desc) = PALETTE_ITEMS[i];
            let line_str = format!(
                "{}[{}] {:<13}{:<30}",
                marker, i, name, desc
            );
            modal_draw_row_left(top + 3 + i as u8, left, width, &line_str);
        }

        modal_draw_horiz_border(top + 6, left, width);
        modal_draw_row_centered(
            top + 7,
            left,
            width,
            " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ",
        );

        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }
        if k == KEY_ESC || k == KEY_CTRL_P || k == b'q' || k == b'Q' {
            if get_is_splash_screen() == 0 {
                hal_console_set_cursor_vis(1);
                render_all_lines();
            }
            return;
        }
        if k == KEY_UP {
            sel = if sel > 0 { sel - 1 } else { 2 };
            continue;
        }
        if k == KEY_DOWN || k == KEY_TAB {
            sel = (sel + 1) % 3;
            continue;
        }
        if (b'0'..=b'2').contains(&k) {
            sel = (k - b'0') as usize;
            break;
        }
        if k == KEY_ENTER {
            break;
        }
    }

    if get_is_splash_screen() == 0 {
        hal_console_set_cursor_vis(1);
    }
    if sel == 0 {
        if get_is_splash_screen() == 0 {
            render_all_lines();
        }
        run_wordcount();
    } else if sel == 1 {
        run_rot13_line();
        if get_is_splash_screen() == 0 {
            render_all_lines();
        }
    } else if sel == 2 {
        beautify_buffer();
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

const PLUG_LINES: [&str; 12] = [
    "            SE.COM - Modular Plugin Manager           ",
    "            -------------------------------           ",
    "",
    "  Slot 1 (4KB)  : ROT13     [Built-in: Line ROT13]    ",
    "  Slot 2 (4KB)  : WORDCNT   [Built-in: Word Count]    ",
    "  Slot 3 (16KB) : BEAUTIFY  [Built-in: Code Format]   ",
    "  Slot 4 (32KB) : (Empty)                             ",
    "",
    "  [1] Run ROT13 on Active Line                        ",
    "  [2] Run Document Word Count                         ",
    "  [3] Run Code Beautifier (^Y)                        ",
    "  [ESC] Return to Editor                              ",
];

pub fn plugin_manager_ui() {
    let prev_splash = get_is_splash_screen();
    set_is_splash_screen(1);
    hal_console_set_cursor_vis(0);
    render_centered_text_block(&PLUG_LINES, 54);
    loop {
        let k = hal_keyboard_get_key();
        if k == KEY_ESC || k == KEY_ENTER || k == b'q' || k == b'Q' {
            break;
        }
        if k == b'1' {
            run_rot13_line();
            break;
        }
        if k == b'2' {
            set_is_splash_screen(prev_splash);
            hal_console_set_cursor_vis(1);
            if prev_splash == 0 {
                render_all_lines();
            }
            run_wordcount();
            return;
        }
        if k == b'3' {
            set_is_splash_screen(prev_splash);
            hal_console_set_cursor_vis(1);
            beautify_buffer();
            return;
        }
    }
    set_is_splash_screen(prev_splash);
    hal_console_set_cursor_vis(1);
    if prev_splash == 0 {
        render_all_lines();
    }
}
