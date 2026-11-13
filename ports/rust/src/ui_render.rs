/*
 * ui_render.rs - Viewport, Universal Status Bar, and Tier 1 Workspaces
 *
 * Part of SE.COM / Linux Native Rust Profile (se-rs).
 * Adheres strictly to UI_UX_DESIGN.md Section 4, 5, 7 and golden SE.COM.
 */

use crate::block::*;
use crate::buffer::*;
use crate::config::*;
use crate::editor::*;
use crate::file_io::*;
use crate::hal_linux::*;
use crate::plugin_mgr::*;
use crate::ui_browser::*;
use crate::ui_modal::*;
use std::sync::atomic::{AtomicBool, AtomicU8, Ordering};

static ACTIVE_ROWS: AtomicU8 = AtomicU8::new(ROWS_24);
static ACTIVE_COLS: AtomicU8 = AtomicU8::new(COLS_80);
static ACTIVE_TEXT_ROWS: AtomicU8 = AtomicU8::new(TEXT_ROWS_24);
static IS_SPLASH_SCREEN: AtomicU8 = AtomicU8::new(1);
static EXIT_FLAG: AtomicU8 = AtomicU8::new(0);
static RESIZE_PENDING: AtomicBool = AtomicBool::new(false);

pub fn get_active_dims() -> (u8, u8) {
    (
        ACTIVE_ROWS.load(Ordering::Relaxed),
        ACTIVE_COLS.load(Ordering::Relaxed),
    )
}

pub fn get_active_dims_with_text() -> (u8, u8, u8) {
    (
        ACTIVE_ROWS.load(Ordering::Relaxed),
        ACTIVE_COLS.load(Ordering::Relaxed),
        ACTIVE_TEXT_ROWS.load(Ordering::Relaxed),
    )
}

pub fn set_active_dims(rows: u8, cols: u8) {
    ACTIVE_ROWS.store(rows, Ordering::Relaxed);
    ACTIVE_COLS.store(cols, Ordering::Relaxed);
    ACTIVE_TEXT_ROWS.store(rows.saturating_sub(1), Ordering::Relaxed);
}

pub fn get_is_splash_screen() -> u8 {
    IS_SPLASH_SCREEN.load(Ordering::Relaxed)
}

pub fn set_is_splash_screen(val: u8) {
    IS_SPLASH_SCREEN.store(val, Ordering::Relaxed);
}

pub fn get_exit_flag() -> u8 {
    EXIT_FLAG.load(Ordering::Relaxed)
}

pub fn set_exit_flag(val: u8) {
    EXIT_FLAG.store(val, Ordering::Relaxed);
}

pub fn get_resize_pending() -> bool {
    RESIZE_PENDING.load(Ordering::Relaxed)
}

pub fn set_resize_pending(val: bool) {
    RESIZE_PENDING.store(val, Ordering::Relaxed);
}

pub fn clear_screen() {
    hal_console_set_attr(ATTR_NORMAL);
    hal_console_clear();
}

pub fn locate_cursor() {
    if get_is_splash_screen() != 0 {
        return;
    }
    let (active_rows, active_cols, active_text_rows) =
        get_active_dims_with_text();
    let (cur_row, view_top_row, view_left_col) = {
        let b = buf_state().lock().unwrap();
        (b.cur_row, b.view_top_row, b.view_left_col)
    };

    let mut screen_row = 1i32 + (cur_row as i32 - view_top_row as i32);
    if screen_row < 1 {
        screen_row = 1;
    }
    if screen_row > active_text_rows as i32 {
        screen_row = active_text_rows as i32;
    }

    let vis_col = calc_visual_col();
    let mut screen_col = 1i32 + (vis_col as i32 - view_left_col as i32);
    if screen_col < 1 {
        screen_col = 1;
    }
    if screen_col > active_cols as i32 {
        screen_col = active_cols as i32;
    }
    let _ = active_rows;
    hal_console_locate(screen_row as u8, screen_col as u8);
}

pub fn render_line(doc_row: usize) {
    let (_, active_cols, active_text_rows) = get_active_dims_with_text();
    let (view_top_row, view_left_col, tot_lines) = {
        let b = buf_state().lock().unwrap();
        (b.view_top_row, b.view_left_col, b.lines.len())
    };

    if doc_row < view_top_row {
        return;
    }
    let rel = doc_row - view_top_row;
    if rel >= active_text_rows as usize {
        return;
    }
    let screen_row = (rel + 1) as u8;
    if doc_row >= tot_lines {
        hal_console_set_attr(ATTR_NORMAL);
        hal_console_locate(screen_row, 1);
        hal_console_putc(b'~');
        hal_console_clear_eol();
        return;
    }
    hal_console_locate(screen_row, 1);

    let text = get_line_bytes(doc_row);
    let len = text.len();
    let mut tab_w = get_config().tab_width as usize;
    if tab_w == 0 {
        tab_w = 8;
    }

    let max_vis = active_cols as usize;
    let pan_left = view_left_col;
    let mut vis_col = 0usize;
    let mut printed = 0usize;
    let mut in_inv = false;
    let blk_off = get_block_mode() == BLOCK_MODE_OFF;
    let row_in_blk = is_line_in_block(doc_row) != 0;

    for i in 0..len {
        if printed >= max_vis {
            break;
        }
        let ch = text[i];
        let base_inv = row_in_blk && (is_char_in_block(doc_row, i) != 0);

        if ch == b'\t' {
            let spaces = tab_w - (vis_col % tab_w);
            for s in 0..spaces {
                if vis_col >= pan_left && printed < max_vis {
                    let more_follow = (s + 1 < spaces) || (i + 1 < len);
                    let edge_inv = blk_off
                        && ((pan_left > 0 && printed == 0)
                            || (printed + 1 == max_vis && more_follow));
                    let char_inv = base_inv || edge_inv;
                    if char_inv && !in_inv {
                        hal_console_set_attr(ATTR_INVERSE);
                        in_inv = true;
                    } else if !char_inv && in_inv {
                        hal_console_set_attr(ATTR_NORMAL);
                        in_inv = false;
                    }
                    hal_console_putc(b' ');
                    printed += 1;
                }
                vis_col += 1;
            }
        } else {
            if vis_col >= pan_left && printed < max_vis {
                let more_follow = (i + 1) < len;
                let edge_inv = blk_off
                    && ((pan_left > 0 && printed == 0)
                        || (printed + 1 == max_vis && more_follow));
                let char_inv = base_inv || edge_inv;
                if char_inv && !in_inv {
                    hal_console_set_attr(ATTR_INVERSE);
                    in_inv = true;
                } else if !char_inv && in_inv {
                    hal_console_set_attr(ATTR_NORMAL);
                    in_inv = false;
                }
                hal_console_putc(ch);
                printed += 1;
            }
            vis_col += 1;
        }
    }

    if in_inv {
        hal_console_set_attr(ATTR_NORMAL);
    }
    if printed < max_vis {
        hal_console_clear_eol();
    }
}

pub fn render_all_lines() {
    let (_, _, active_text_rows) = get_active_dims_with_text();
    let view_top_row = buf_state().lock().unwrap().view_top_row;
    for r in 0..active_text_rows as usize {
        render_line(view_top_row + r);
    }
    render_status_bar();
    locate_cursor();
}

pub fn render_status_bar() {
    let (active_rows, active_cols) = get_active_dims();

    let (
        cur_name,
        file_modified,
        is_loading,
        file_format,
        view_left_col,
        insert_mode,
        cur_row,
        tot_lines,
    ) = {
        let b = buf_state().lock().unwrap();
        (
            b.current_filename.clone(),
            b.file_modified,
            b.is_loading_file,
            b.file_format,
            b.view_left_col,
            b.insert_mode,
            b.cur_row,
            b.lines.len(),
        )
    };

    let base_name = if cur_name.is_empty() {
        "(Untitled)"
    } else {
        cur_name.rsplit('/').next().unwrap_or(&cur_name)
    };

    let mut raw_name = String::from(base_name);
    if file_modified != 0 {
        if raw_name.len() > 13 {
            raw_name.truncate(13);
        }
        raw_name.push('*');
    } else if raw_name.len() > 14 {
        raw_name.truncate(14);
    }

    let geom_str = if active_cols == COLS_120 && active_rows == ROWS_40 {
        String::from("120x40")
    } else if active_cols == COLS_80 && active_rows == ROWS_24 {
        String::from(" 80x24")
    } else {
        format!("{:>3}x{:<2}", active_cols, active_rows)
    };

    let fmt_str = if is_loading != 0 {
        "     "
    } else if file_format == FMT_CPM {
        "CP/M "
    } else {
        "Linux"
    };

    let blk_mode = get_block_mode();
    let field4 = if get_is_splash_screen() != 0 {
        String::new()
    } else if blk_mode == BLOCK_MODE_SELECTING {
        let (sr, sc, er, ec) = get_norm_bounds();
        if sr == er {
            let chars = ec.saturating_sub(sc);
            format!(
                "Sel: {} {}",
                chars,
                if chars == 1 { "char" } else { "chars" }
            )
        } else {
            let mut lines = er.saturating_sub(sr);
            if ec > 0 {
                lines += 1;
            } else if lines == 0 {
                lines = 1;
            }
            format!(
                "Sel: {} {}",
                lines,
                if lines == 1 { "line" } else { "lines" }
            )
        }
    } else if blk_mode == BLOCK_MODE_SOLIDIFIED {
        let (sr, sc, er, ec) = get_norm_bounds();
        if sr == er {
            let chars = ec.saturating_sub(sc);
            if chars == 1 {
                String::from("Block: 1 char")
            } else if chars >= 100 {
                format!("Block: {}c", chars)
            } else {
                format!("Block: {} chars", chars)
            }
        } else {
            let mut lines = er.saturating_sub(sr);
            if ec > 0 {
                lines += 1;
            } else if lines == 0 {
                lines = 1;
            }
            if lines == 1 {
                String::from("Block: 1 line")
            } else if lines >= 100 {
                format!("Block: {}L", lines)
            } else {
                format!("Block: {} lines", lines)
            }
        }
    } else if view_left_col > 0 {
        format!("[Pan +{}]", view_left_col)
    } else if insert_mode == 0 {
        String::from("Overwrite mode")
    } else {
        String::from("^K: Editor keys")
    };

    let vis_col = calc_visual_col().min(999);
    let cur_line = (cur_row + 1).min(9999);
    let tot_disp = tot_lines.max(1).min(9999);

    let field5 = if is_loading != 0 {
        String::from("Line    1/---- Col   0")
    } else {
        format!("Line {:>4}/{:<4} Col {:<3}", cur_line, tot_disp, vis_col)
    };

    let core = format!(
        "| {:<14.14} | {:<6.6} | {} | {:<15.15} | {:<22.22} |",
        raw_name, geom_str, fmt_str, field4, field5
    );

    let cols = active_cols as usize;
    let core_len = core.len();
    let left_pad = if cols > core_len {
        (cols - core_len) / 2
    } else {
        0
    };
    let right_pad = cols.saturating_sub(core_len + left_pad);

    let mut full_bar = String::with_capacity(cols);
    for _ in 0..left_pad {
        full_bar.push(' ');
    }
    if core_len <= cols {
        full_bar.push_str(&core);
    } else {
        full_bar.push_str(&core[..cols]);
    }
    for _ in 0..right_pad {
        full_bar.push(' ');
    }

    hal_console_locate(active_rows, 1);
    hal_console_set_attr(ATTR_INVERSE);
    hal_console_puts(&full_bar);
    hal_console_set_attr(ATTR_NORMAL);
}

pub fn render_centered_text_block(lines: &[&str], block_width: u8) {
    let (active_rows, active_cols) = get_active_dims();
    let avail_rows = if active_rows > 1 {
        (active_rows - 1) as usize
    } else {
        23
    };
    let line_count = lines.len();
    let top_row = if avail_rows > line_count {
        ((avail_rows - line_count) / 2) + 1
    } else {
        1
    };
    let bw = block_width as usize;
    let left_col = if (active_cols as usize) > bw {
        (((active_cols as usize) - bw) / 2) + 1
    } else {
        2
    }
    .max(2);

    clear_screen();
    for r in 1..=avail_rows {
        hal_console_locate(r as u8, 1);
        hal_console_putc(b'~');
        if r >= top_row && r < top_row + line_count {
            let line = lines[r - top_row];
            if line == "=" || line == "-" {
                let ch = line.as_bytes()[0];
                for _ in 1..active_cols {
                    hal_console_putc(ch);
                }
            } else if !line.is_empty() {
                hal_console_locate(r as u8, left_col as u8);
                hal_console_puts(line);
            }
        }
        hal_console_clear_eol();
    }
    render_status_bar();
}

pub fn show_splash_screen() {
    set_is_splash_screen(1);
    hal_console_set_cursor_vis(0);

    let mut need_render = true;
    loop {
        if get_resize_pending() {
            set_resize_pending(false);
            clear_screen();
            editor_apply_winch();
            need_render = true;
        }

        if need_render {
            let cfg = get_config();
            let screen_line = if cfg.screen_mode == MODE_120X40 {
                "Active Screen : [120x40 (Modern Default)]"
            } else if cfg.screen_mode == MODE_NATIVE {
                "Active Screen : [Native (Dynamic Console)]"
            } else {
                "Active Screen : [80x24 (Classic Terminal)]"
            };

            let ram_line = "RAM Drive     : [None Detected]";
            let plug_line = "Plugin System : [Builtin]";

            let lines_line = if cfg.lines_mode != 0 {
                "Max Lines     : [32,768 lines]"
            } else {
                "Max Lines     : [16,384 lines]"
            };

            let splash_lines: [&str; 22] = [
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
                screen_line,
                ram_line,
                plug_line,
                lines_line,
            ];

            render_centered_text_block(&splash_lines, 40);
            need_render = false;
        }

        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }

        if k == b'e' || k == b'E' || k == KEY_ENTER {
            constrain_cursor_viewport();
            clear_screen();
            hal_console_set_cursor_vis(1);
            set_is_splash_screen(0);
            render_all_lines();
            return;
        } else if k == b'n' || k == b'N' {
            buffer_reset_empty();
            clear_screen();
            hal_console_set_cursor_vis(1);
            set_is_splash_screen(0);
            render_all_lines();
            return;
        } else if k == b'w' || k == b'W' || k == KEY_CTRL_W {
            if modal_confirm_save_changes() != MODAL_RES_CANCEL {
                buffer_reset_empty();
            }
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        } else if k == b'l' || k == b'L' || k == KEY_CTRL_L {
            if modal_goto_line() {
                clear_screen();
                hal_console_set_cursor_vis(1);
                set_is_splash_screen(0);
                render_all_lines();
                return;
            }
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        } else if k == b'1' {
            clear_screen();
            set_config(|c| c.screen_mode = MODE_80X24);
            set_active_dims(ROWS_24, COLS_80);
            constrain_cursor_viewport();
            need_render = true;
        } else if k == b'2' {
            clear_screen();
            set_config(|c| c.screen_mode = MODE_120X40);
            set_active_dims(ROWS_40, COLS_120);
            constrain_cursor_viewport();
            need_render = true;
        } else if k == b'3' {
            clear_screen();
            set_config(|c| c.screen_mode = MODE_NATIVE);
            editor_apply_winch();
            need_render = true;
        } else if k == b'q' || k == b'Q' || k == KEY_CTRL_Q {
            let modified = buf_state().lock().unwrap().file_modified;
            if modified != 0 {
                constrain_cursor_viewport();
                clear_screen();
                set_is_splash_screen(0);
                hal_console_set_cursor_vis(1);
                render_all_lines();
                let res = modal_confirm_save_changes();
                if res != MODAL_RES_CANCEL {
                    set_exit_flag(1);
                    return;
                }
                render_all_lines();
                return;
            } else {
                set_exit_flag(1);
                return;
            }
        } else if k == b'm' || k == b'M' {
            show_mem_info_screen();
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        } else if k == b'c' || k == b'C' {
            show_config_screen();
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        } else if k == b'a' || k == b'A' {
            show_about_screen();
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        } else if k == b'p' || k == b'P' {
            plugin_manager_ui();
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        } else if k == KEY_CTRL_P {
            show_plugin_palette();
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        } else if k == b'o' || k == b'O' || k == KEY_CTRL_O {
            let res = modal_confirm_save_changes();
            if res != MODAL_RES_CANCEL {
                if let Some(fname) = ui_browser_open_dialog() {
                    if file_load(&fname) == 0 {
                        let tgt = get_browser_target_line();
                        if tgt > 0 {
                            set_browser_target_line(0);
                            editor_jump_to_line(tgt);
                        }
                        clear_screen();
                        set_is_splash_screen(0);
                        hal_console_set_cursor_vis(1);
                        render_all_lines();
                        return;
                    }
                }
            }
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        } else if k == b's' || k == b'S' || k == KEY_CTRL_S {
            if let Some(fname) = ui_browser_save_dialog() {
                let (cr, _) = get_cur_pos();
                pack_line(cr);
                let fmt = buf_state().lock().unwrap().file_format;
                if file_save(Some(&fname), fmt) == 0 {
                    modal_notify_status(
                        "Save Complete",
                        "Document saved to disk.",
                    );
                }
            }
            set_is_splash_screen(1);
            hal_console_set_cursor_vis(0);
            need_render = true;
        }
    }
}

const HELP_LINES: [&str; 22] = [
    "=",
    "                               EDITOR MODE KEYS",
    "=",
    "  FILE & SYSTEM:",
    "    Ctrl+O           Open file screen        \
     Ctrl+S          Save file screen",
    "    Ctrl+W           Close file to splash    \
     Ctrl+Q          Quit to OS",
    "    Ctrl+K           Help / Solidify block   \
     Ctrl+P          Plugins pop-up",
    "    Ctrl+Y           Beautify text",
    "  NAVIGATION & SEARCH:",
    "    Arrow Keys       Move Up/Down/Left/Right \
     Ctrl+A / Home   Start of line",
    "    Ctrl+U / PgUp    Page Up                 \
     Ctrl+E / End    End of line",
    "    Ctrl+V / PgDn    Page Down               \
     Ctrl+T / ^Home  Top of file",
    "    Ctrl+L           Goto line number        \
     Ctrl+G / ^End   Bottom of file",
    "    Ctrl+F           Find text               \
     Ctrl+N          Find next",
    "    Ctrl+R           Search and Replace      \
     Ctrl+I / Tab    Toggle find case",
    "  EDITING & BLOCK:",
    "    Insert           Toggle Insert/Overwrite \
     Enter           New line / Lock",
    "    ASCII 32..126    Insert/Overwrite text   \
     Backspace       Delete left / join",
    "    Delete / Ctrl+D  Delete char or block    \
     Ctrl+B          Start/Toggle block",
    "    Ctrl+C / Ctrl+X  Copy / Move block       \
     ESC             Clear block",
    "-",
    "                          Press any key to continue",
];

pub fn show_help_screen() {
    let prev_splash = get_is_splash_screen();
    set_is_splash_screen(1);
    hal_console_set_cursor_vis(0);
    loop {
        render_centered_text_block(&HELP_LINES, 78);
        let mut k = hal_keyboard_get_key();
        while k == 0 {
            k = hal_keyboard_get_key();
        }
        if k == KEY_CTRL_P {
            show_plugin_palette_ctx(PLUG_CTX_HELP);
            continue;
        }
        break;
    }
    clear_screen();
    set_is_splash_screen(prev_splash);
    if prev_splash == 0 {
        hal_console_set_cursor_vis(1);
        render_all_lines();
    }
}

const ABOUT_LINES: [&str; 9] = [
    "               SE - Screen Editor",
    "        version 1.2.1 (2026-11-04) (Rust)",
    "                 by Dean Jenkins",
    "",
    "  Google Antigravity 2.26.0 & Gemini 3.8 FLASH",
    "",
    "   Open source software under the MIT License",
    "",
    "            Press any key to continue",
];

pub fn show_about_screen() {
    let prev_splash = get_is_splash_screen();
    set_is_splash_screen(1);
    hal_console_set_cursor_vis(0);
    loop {
        render_centered_text_block(&ABOUT_LINES, 48);
        let mut k = hal_keyboard_get_key();
        while k == 0 {
            k = hal_keyboard_get_key();
        }
        if k == KEY_CTRL_P {
            show_plugin_palette();
            continue;
        }
        break;
    }
    clear_screen();
    set_is_splash_screen(prev_splash);
    if prev_splash == 0 {
        hal_console_set_cursor_vis(1);
        render_all_lines();
    }
}

pub fn show_mem_info_screen() {
    let prev_splash = get_is_splash_screen();
    set_is_splash_screen(1);
    hal_console_set_cursor_vis(0);
    let _ = hal_storage_get_free_kb();
    let mem_lines: [&str; 6] = [
        "          SE - Extended Memory Map",
        "",
        "       Free Virtual Slots: 4096",
        "       Free Document Buffer: 512 KB",
        "",
        "          Press any key to continue",
    ];
    loop {
        render_centered_text_block(&mem_lines, 46);
        let mut k = hal_keyboard_get_key();
        while k == 0 {
            k = hal_keyboard_get_key();
        }
        if k == KEY_CTRL_P {
            show_plugin_palette_ctx(PLUG_CTX_MEM_INFO);
            continue;
        }
        break;
    }
    clear_screen();
    set_is_splash_screen(prev_splash);
    if prev_splash == 0 {
        hal_console_set_cursor_vis(1);
        render_all_lines();
    }
}

pub fn show_config_screen() {
    let prev_splash = get_is_splash_screen();
    set_is_splash_screen(1);
    hal_console_set_cursor_vis(0);
    let mut cfg_saved = false;

    let mut need_render = true;
    loop {
        if need_render {
            let (_, active_cols) = get_active_dims();
            let cols_u = active_cols as usize;
            let title_pad = if cols_u > 33 {
                (cols_u - 1 - 32) / 2
            } else {
                1
            };
            let opt_pad = if cols_u > 60 { (cols_u - 59) / 2 } else { 1 };
            let foot_pad = if cols_u > 50 {
                ((cols_u - 1 - 49) / 2) - 1
            } else {
                1
            };

            let cfg = get_config();
            let status_val = if cfg_saved {
                "[Saved to local drive (SE.CFG)]"
            } else if cfg.config_loaded != 0 {
                "[Loaded from local drive (SE.CFG)]"
            } else {
                "[Default (No SE.CFG found)]"
            };

            let geom_val = match cfg.screen_mode {
                MODE_120X40 => "[120x40 (Modern Default)]",
                MODE_NATIVE => "[Native (Dynamic Console)]",
                _ => "[80x24 (Classic Terminal)]",
            };

            let ram_val = match cfg.ramdrive_mode {
                RAMDRV_MODE_OVERWRITE => "[Overwrite]",
                RAMDRV_MODE_HIBERNATE => "[Hibernate]",
                _ => "[Protected]",
            };

            let lines_val = if cfg.lines_mode != 0 {
                "[32K (32,768 Lines)]"
            } else {
                "[16K (16,384 Lines)]"
            };

            let tab_val = if cfg.tab_width == 8 {
                "[8 Spaces (Default)]"
            } else {
                "[4 Spaces]"
            };

            let plug_val = "[Builtin]";

            let title_str = format!(
                "{}SE - Screen Editor Configuration",
                " ".repeat(title_pad)
            );
            let status_line = format!(
                "{}Config Status      : {}",
                " ".repeat(opt_pad),
                status_val
            );
            let geom_line = format!(
                "{}1. Screen Geometry : {}",
                " ".repeat(opt_pad),
                geom_val
            );
            let ram_line = format!(
                "{}2. RAM Drive Mode   : {}",
                " ".repeat(opt_pad),
                ram_val
            );
            let lines_line = format!(
                "{}3. Max Doc Lines   : {}",
                " ".repeat(opt_pad),
                lines_val
            );
            let tab_line = format!(
                "{}4. Tab Width       : {}",
                " ".repeat(opt_pad),
                tab_val
            );
            let plug_line = format!(
                "{}5. Plugin Manager  : {}",
                " ".repeat(opt_pad),
                plug_val
            );
            let foot_line = format!(
                "{}[1-5]=Toggle Option   [S]=Save Config   [ESC]=Exit",
                " ".repeat(foot_pad)
            );

            let cfg_lines: [&str; 11] = [
                &title_str,
                "",
                &status_line,
                "",
                &geom_line,
                &ram_line,
                &lines_line,
                &tab_line,
                &plug_line,
                "",
                &foot_line,
            ];

            let bw = active_cols.saturating_sub(2).max(78);
            render_centered_text_block(&cfg_lines, bw);
            need_render = false;
        }

        let k = hal_keyboard_get_key();
        if k == 0 {
            std::thread::sleep(std::time::Duration::from_millis(10));
            continue;
        }
        if k == KEY_ESC || k == KEY_ENTER || k == b'q' || k == b'Q' {
            break;
        }
        if k == KEY_CTRL_P {
            show_plugin_palette_ctx(PLUG_CTX_CONFIG);
            need_render = true;
            continue;
        }
        if k == b'1' {
            clear_screen();
            set_config(|c| {
                c.screen_mode = if c.screen_mode == MODE_80X24 {
                    MODE_120X40
                } else {
                    MODE_80X24
                };
            });
            editor_sync_geometry();
            need_render = true;
        } else if k == b'2' {
            set_config(|c| {
                c.ramdrive_mode = match c.ramdrive_mode {
                    RAMDRV_MODE_PROTECTED => RAMDRV_MODE_HIBERNATE,
                    RAMDRV_MODE_HIBERNATE => RAMDRV_MODE_OVERWRITE,
                    _ => RAMDRV_MODE_PROTECTED,
                };
            });
            need_render = true;
        } else if k == b'3' {
            set_config(|c| {
                c.lines_mode = if c.lines_mode != 0 { 0 } else { 1 };
            });
            need_render = true;
        } else if k == b'4' {
            set_config(|c| {
                c.tab_width = if c.tab_width == 4 { 8 } else { 4 };
            });
            need_render = true;
        } else if k == b's' || k == b'S' {
            let _ = config_save();
            cfg_saved = true;
            need_render = true;
        }
    }

    clear_screen();
    set_is_splash_screen(prev_splash);
    if prev_splash == 0 {
        hal_console_set_cursor_vis(1);
        render_all_lines();
    }
}
