/*
 * ui_modal.rs - Tier 2 Centered Framed Modal Dialogs (Archetypes A, B, C)
 *
 * Part of SE.COM / Linux Native Rust Profile (se-rs).
 * Adheres strictly to UI_UX_DESIGN.md Section 8 and golden SE.COM.
 */

use crate::buffer::*;
use crate::config::*;
use crate::editor::*;
use crate::file_io::*;
use crate::hal_linux::*;
use crate::ui_browser::*;
use crate::ui_render::*;

pub const MODAL_RES_YES: u8 = 1;
pub const MODAL_RES_NO: u8 = 2;
pub const MODAL_RES_CANCEL: u8 = 3;

const MODAL_BOX_WIDTH: u8 = 50;

pub fn modal_draw_horiz_border(row: u8, left: u8, width: u8) {
    let inner_w = (width as usize).saturating_sub(2);
    hal_console_locate(row, left);
    hal_console_puts(&format!("+{}+", "-".repeat(inner_w)));
}

pub fn modal_draw_row_centered(row: u8, left: u8, width: u8, s: &str) {
    let inner_w = (width as usize).saturating_sub(2);
    let trunc = if s.len() > inner_w { &s[..inner_w] } else { s };
    let pad = (inner_w - trunc.len()) / 2;
    let rpad = inner_w - pad - trunc.len();
    hal_console_locate(row, left);
    hal_console_puts(&format!(
        "|{}{}{}|",
        " ".repeat(pad),
        trunc,
        " ".repeat(rpad)
    ));
}

pub fn modal_draw_row_left(row: u8, left: u8, width: u8, s: &str) {
    let inner_w = (width as usize).saturating_sub(2);
    let trunc = if s.len() > inner_w { &s[..inner_w] } else { s };
    let rpad = inner_w - trunc.len();
    hal_console_locate(row, left);
    hal_console_puts(&format!("|{}{}|", trunc, " ".repeat(rpad)));
}

pub fn modal_draw_frame(
    top: u8,
    left: u8,
    width: u8,
    height: u8,
    title: &str,
) {
    modal_draw_horiz_border(top, left, width);
    modal_draw_row_centered(top + 1, left, width, title);
    modal_draw_horiz_border(top + 2, left, width);
    for r in 3..height.saturating_sub(1) {
        modal_draw_row_centered(top + r, left, width, "");
    }
    modal_draw_horiz_border(top + height - 1, left, width);
}

pub fn modal_alert(title: &str, line1: &str, line2: &str) {
    let (active_rows, active_cols) = get_active_dims();
    let width = MODAL_BOX_WIDTH;
    let height: u8 = 7;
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

    hal_console_set_cursor_vis(0);
    modal_draw_frame(top, left, width, height, title);

    if !line1.is_empty() {
        modal_draw_row_centered(top + 3, left, width, line1);
    }
    if !line2.is_empty() {
        modal_draw_row_centered(top + 4, left, width, line2);
    }
    modal_draw_row_centered(
        top + 5,
        left,
        width,
        "Press any key to continue",
    );

    while hal_keyboard_get_key() == 0 {}
    if get_is_splash_screen() == 0 {
        hal_console_set_cursor_vis(1);
        render_all_lines();
    }
}

pub fn modal_notify_status(title: &str, msg: &str) {
    modal_alert(title, msg, "");
}

pub fn modal_file_not_found(filename: &str) {
    let (active_rows, active_cols) = get_active_dims();
    let width = MODAL_BOX_WIDTH;
    let height: u8 = 7;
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

    hal_console_set_cursor_vis(0);
    modal_draw_frame(top, left, width, height, "File Not Found");

    let fname = if filename.is_empty() {
        "(none)"
    } else {
        filename
    };
    let line1 = format!("'{}' was not found.", fname);
    modal_draw_row_centered(top + 3, left, width, &line1);
    modal_draw_row_centered(
        top + 4,
        left,
        width,
        "Specified file not found on disk.",
    );
    modal_draw_row_centered(
        top + 5,
        left,
        width,
        "Press any key to continue",
    );

    while hal_keyboard_get_key() == 0 {}
    hal_console_set_cursor_vis(1);
}

pub fn modal_confirm(title: &str, desc: &str, question: &str) -> u8 {
    let (active_rows, active_cols) = get_active_dims();
    let width = MODAL_BOX_WIDTH;
    let height: u8 = 7;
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

    hal_console_set_cursor_vis(0);
    modal_draw_frame(top, left, width, height, title);

    if !desc.is_empty() {
        modal_draw_row_centered(top + 3, left, width, desc);
    }
    if !question.is_empty() {
        modal_draw_row_centered(top + 4, left, width, question);
    }
    modal_draw_row_centered(
        top + 5,
        left,
        width,
        " [Y]es      [N]o      [ESC]=Cancel",
    );

    let mut sel = 0u8;
    loop {
        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }
        if k == b'y' || k == b'Y' {
            hal_console_set_cursor_vis(1);
            return MODAL_RES_YES;
        }
        if k == b'n' || k == b'N' {
            hal_console_set_cursor_vis(1);
            return MODAL_RES_NO;
        }
        if k == KEY_ESC {
            hal_console_set_cursor_vis(1);
            return MODAL_RES_CANCEL;
        }
        if k == KEY_LEFT {
            sel = if sel > 0 { sel - 1 } else { 2 };
        } else if k == KEY_RIGHT || k == KEY_TAB {
            sel = (sel + 1) % 3;
        } else if k == KEY_ENTER {
            hal_console_set_cursor_vis(1);
            return match sel {
                0 => MODAL_RES_YES,
                1 => MODAL_RES_NO,
                _ => MODAL_RES_CANCEL,
            };
        }
    }
}

pub fn modal_confirm_50x7(title: &str, msg1: &str, msg2: &str) -> u8 {
    let (active_rows, active_cols) = get_active_dims();
    let width = MODAL_BOX_WIDTH;
    let height: u8 = 7;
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

    hal_console_set_cursor_vis(0);
    modal_draw_frame(top, left, width, height, title);

    if !msg1.is_empty() {
        modal_draw_row_left(top + 3, left, width, msg1);
    }
    if !msg2.is_empty() {
        modal_draw_row_centered(top + 4, left, width, msg2);
    }
    modal_draw_row_centered(
        top + 5,
        left,
        width,
        " [Y]es      [N]o      [ESC]=Cancel",
    );

    let mut sel = 0u8;
    loop {
        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }
        if k == b'y' || k == b'Y' {
            hal_console_set_cursor_vis(1);
            return MODAL_RES_YES;
        }
        if k == b'n' || k == b'N' {
            hal_console_set_cursor_vis(1);
            return MODAL_RES_NO;
        }
        if k == KEY_ESC {
            hal_console_set_cursor_vis(1);
            return MODAL_RES_CANCEL;
        }
        if k == KEY_LEFT {
            sel = if sel > 0 { sel - 1 } else { 2 };
        } else if k == KEY_RIGHT || k == KEY_TAB {
            sel = (sel + 1) % 3;
        } else if k == KEY_ENTER {
            hal_console_set_cursor_vis(1);
            return match sel {
                0 => MODAL_RES_YES,
                1 => MODAL_RES_NO,
                _ => MODAL_RES_CANCEL,
            };
        }
    }
}

pub fn modal_prompt_input_50x7(
    title: &str,
    desc: &str,
    box_prompt: &str,
    keys: &str,
    buf_str: &mut String,
    max_len: usize,
) -> u8 {
    let (active_rows, active_cols) = get_active_dims();
    let width = MODAL_BOX_WIDTH;
    let height: u8 = 7;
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

    let mut buf: Vec<u8> = buf_str.as_bytes().to_vec();
    if buf.len() > 24 {
        buf.truncate(24);
    }
    let mut cursor_pos = buf.len();

    hal_console_set_cursor_vis(0);
    modal_draw_frame(top, left, width, height, title);
    modal_draw_row_left(top + 3, left, width, desc);
    hal_console_locate(top + 5, left);
    hal_console_puts(keys);

    loop {
        hal_console_locate(top + 4, left);
        hal_console_puts(box_prompt);
        for i in 0..24 {
            if i < buf.len() {
                hal_console_putc(buf[i]);
            } else {
                hal_console_putc(b' ');
            }
        }
        let suffix_pad =
            (width as usize).saturating_sub(box_prompt.len() + 24 + 2);
        hal_console_putc(b']');
        for _ in 0..suffix_pad {
            hal_console_putc(b' ');
        }
        hal_console_putc(b'|');

        hal_console_locate(
            top + 4,
            left + (box_prompt.len() as u8) + (cursor_pos as u8),
        );
        hal_console_set_cursor_vis(1);

        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }
        if k == KEY_ENTER {
            hal_console_set_cursor_vis(0);
            if buf.is_empty() {
                continue;
            }
            *buf_str = String::from_utf8_lossy(&buf).into_owned();
            return MODAL_RES_YES;
        }
        if k == KEY_ESC {
            hal_console_set_cursor_vis(0);
            return MODAL_RES_CANCEL;
        }
        if k == KEY_LEFT {
            if cursor_pos > 0 {
                cursor_pos -= 1;
            }
        } else if k == KEY_RIGHT {
            if cursor_pos < buf.len() {
                cursor_pos += 1;
            }
        } else if k == KEY_HOME || k == KEY_CTRL_A {
            cursor_pos = 0;
        } else if k == KEY_END || k == KEY_CTRL_E {
            cursor_pos = buf.len();
        } else if k == KEY_BS || k == KEY_BS_ALT {
            if cursor_pos > 0 {
                buf.remove(cursor_pos - 1);
                cursor_pos -= 1;
            }
        } else if k == KEY_DEL || k == KEY_CTRL_D {
            if cursor_pos < buf.len() {
                buf.remove(cursor_pos);
            }
        } else if (0x20..=0x7E).contains(&k)
            && buf.len() + 1 < max_len
            && buf.len() < 24
        {
            buf.insert(cursor_pos, k);
            cursor_pos += 1;
        }
    }
}

pub fn modal_confirm_overwrite() -> u8 {
    modal_confirm(
        "Overwrite File",
        "Existing file contents will be lost",
        "File already exists. Overwrite?",
    )
}

#[allow(dead_code)]
fn draw_input_field(
    row: u8,
    col: u8,
    buf: &[u8],
    cursor_pos: usize,
    max_vis: usize,
) {
    hal_console_locate(row, col);
    hal_console_putc(b'[');
    hal_console_set_attr(ATTR_INVERSE);
    let mut scroll_off = 0usize;
    if cursor_pos >= max_vis {
        scroll_off = cursor_pos - max_vis + 1;
    }
    for i in 0..max_vis {
        let idx = scroll_off + i;
        if idx < buf.len() {
            hal_console_putc(buf[idx]);
        } else {
            hal_console_putc(b' ');
        }
    }
    hal_console_set_attr(ATTR_NORMAL);
    hal_console_putc(b']');
    let cur_vis = (cursor_pos - scroll_off) as u8;
    hal_console_locate(row, col + 1 + cur_vis);
}

#[allow(dead_code)]
pub fn modal_prompt_text(
    title: &str,
    prompt_label: &str,
    buf_str: &mut String,
    max_len: usize,
) -> u8 {
    let (active_rows, active_cols) = get_active_dims();
    let width = MODAL_BOX_WIDTH;
    let height: u8 = 7;
    let max_vis: usize = 24;
    let avail_rows = active_rows.saturating_sub(1);
    let top = if avail_rows > height {
        ((avail_rows - height) / 2) + 1
    } else {
        1
    };
    let left = if active_cols > width {
        ((active_cols - width) / 2) + 1
    } else {
        1
    };
    let inner_w = (width - 2) as usize;

    modal_draw_frame(top, left, width, height, title);

    hal_console_locate(top + 3, left + 3);
    hal_console_puts(prompt_label);

    let field_col = left + 4 + prompt_label.len() as u8;
    let footer = "[Enter]=Confirm        [ESC]=Cancel";
    let f_pad = (inner_w.saturating_sub(footer.len())) / 2;
    hal_console_locate(top + 5, left + 1 + f_pad as u8);
    hal_console_puts(footer);

    let mut buf = buf_str.as_bytes().to_vec();
    if buf.len() > max_len {
        buf.truncate(max_len);
    }
    let mut cursor_pos = buf.len();
    hal_console_set_cursor_vis(1);
    draw_input_field(top + 3, field_col, &buf, cursor_pos, max_vis);

    loop {
        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }
        if k == KEY_ENTER || k == KEY_ESC {
            *buf_str = String::from_utf8_lossy(&buf).into_owned();
            return k;
        }
        if k == KEY_LEFT {
            if cursor_pos > 0 {
                cursor_pos -= 1;
                draw_input_field(
                    top + 3,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_RIGHT {
            if cursor_pos < buf.len() {
                cursor_pos += 1;
                draw_input_field(
                    top + 3,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_HOME || k == KEY_CTRL_A {
            if cursor_pos > 0 {
                cursor_pos = 0;
                draw_input_field(
                    top + 3,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_END || k == KEY_CTRL_E {
            if cursor_pos < buf.len() {
                cursor_pos = buf.len();
                draw_input_field(
                    top + 3,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_BS || k == KEY_BS_ALT {
            if cursor_pos > 0 {
                buf.remove(cursor_pos - 1);
                cursor_pos -= 1;
                draw_input_field(
                    top + 3,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_DEL || k == KEY_CTRL_D {
            if cursor_pos < buf.len() {
                buf.remove(cursor_pos);
                draw_input_field(
                    top + 3,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if (0x20..=0x7E).contains(&k) && buf.len() < max_len {
            buf.insert(cursor_pos, k);
            cursor_pos += 1;
            draw_input_field(top + 3, field_col, &buf, cursor_pos, max_vis);
        }
    }
}

fn draw_goto_field(
    row: u8,
    col: u8,
    buf: &[u8],
    cursor_pos: usize,
    max_vis: usize,
) {
    let mut scroll_off = 0usize;
    if cursor_pos >= max_vis {
        scroll_off = cursor_pos - max_vis + 1;
    }
    hal_console_locate(row, col);
    for i in 0..max_vis {
        let idx = scroll_off + i;
        if idx < buf.len() {
            hal_console_putc(buf[idx]);
        } else {
            hal_console_putc(b' ');
        }
    }
    let cur_vis = (cursor_pos - scroll_off) as u8;
    hal_console_locate(row, col + cur_vis);
}

pub fn modal_goto_line() -> bool {
    let (active_rows, active_cols) = get_active_dims();
    let width = MODAL_BOX_WIDTH;
    let height: u8 = 7;
    let max_vis: usize = 5;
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

    hal_console_set_cursor_vis(0);
    modal_draw_frame(top, left, width, height, "Goto Line");
    modal_draw_row_centered(
        top + 3,
        left,
        width,
        "Enter line number to jump to",
    );
    modal_draw_row_centered(top + 4, left, width, "Goto line: [     ]");
    modal_draw_row_centered(
        top + 5,
        left,
        width,
        "[Enter]=Goto Line     [ESC]=Cancel",
    );

    let field_col = left + 28;
    let mut buf: Vec<u8> = Vec::new();
    let mut cursor_pos = 0usize;
    hal_console_locate(top + 4, field_col);
    hal_console_set_cursor_vis(1);

    loop {
        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }
        if k == KEY_ESC {
            hal_console_set_cursor_vis(0);
            if get_is_splash_screen() == 0 {
                hal_console_set_cursor_vis(1);
                render_all_lines();
            }
            return false;
        }
        if k == KEY_ENTER {
            hal_console_set_cursor_vis(0);
            break;
        }
        if k == KEY_LEFT {
            if cursor_pos > 0 {
                cursor_pos -= 1;
                draw_goto_field(
                    top + 4,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_RIGHT {
            if cursor_pos < buf.len() {
                cursor_pos += 1;
                draw_goto_field(
                    top + 4,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_HOME || k == KEY_CTRL_A {
            if cursor_pos > 0 {
                cursor_pos = 0;
                draw_goto_field(
                    top + 4,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_END || k == KEY_CTRL_E {
            if cursor_pos < buf.len() {
                cursor_pos = buf.len();
                draw_goto_field(
                    top + 4,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_BS || k == KEY_BS_ALT {
            if cursor_pos > 0 {
                buf.remove(cursor_pos - 1);
                cursor_pos -= 1;
                draw_goto_field(
                    top + 4,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k == KEY_DEL || k == KEY_CTRL_D {
            if cursor_pos < buf.len() {
                buf.remove(cursor_pos);
                draw_goto_field(
                    top + 4,
                    field_col,
                    &buf,
                    cursor_pos,
                    max_vis,
                );
            }
        } else if k.is_ascii_digit() && buf.len() < max_vis {
            buf.insert(cursor_pos, k);
            cursor_pos += 1;
            draw_goto_field(top + 4, field_col, &buf, cursor_pos, max_vis);
        }
    }

    let mut jumped = false;
    let s = String::from_utf8_lossy(&buf);
    if let Ok(target) = s.trim().parse::<usize>() {
        if target > 0 {
            let (cr, _) = get_cur_pos();
            pack_line(cr);
            let (_, _, text_rows) = get_active_dims_with_text();
            let t_rows = text_rows as usize;
            let new_row;
            {
                let mut b = buf_state().lock().unwrap();
                let tot = b.lines.len();
                let clamped = target.min(tot);
                new_row = clamped - 1;
                b.cur_row = new_row;
                b.cur_col = 0;
                b.target_vis_col = 0;
                b.view_left_col = 0;
                if b.cur_row < b.view_top_row
                    || b.cur_row >= b.view_top_row + t_rows
                {
                    let half = t_rows / 2;
                    b.view_top_row = b.cur_row.saturating_sub(half);
                }
            }
            unpack_line(new_row);
            update_horizontal_pan();
            jumped = true;
        }
    }
    if get_is_splash_screen() == 0 {
        hal_console_set_cursor_vis(1);
        render_all_lines();
    }
    jumped
}

pub fn modal_confirm_save_changes() -> u8 {
    let modified = buf_state().lock().unwrap().file_modified;
    if modified == 0 {
        return MODAL_RES_NO;
    }

    let res = modal_confirm(
        "Unsaved Modifications",
        "Any unsaved edits will be lost if discarded.",
        "Save changes?",
    );
    if res == MODAL_RES_YES {
        let (cr, _) = get_cur_pos();
        pack_line(cr);
        let (has_name, fmt) = {
            let b = buf_state().lock().unwrap();
            (!b.current_filename.is_empty(), b.file_format)
        };
        if !has_name {
            if let Some(fname) = ui_browser_save_dialog() {
                let fmt_now = buf_state().lock().unwrap().file_format;
                let _ = file_save(Some(&fname), fmt_now);
            } else {
                return MODAL_RES_CANCEL;
            }
        } else {
            let _ = file_save(None, fmt);
        }
    } else if res == MODAL_RES_NO {
        buf_state().lock().unwrap().file_modified = 0;
    }
    res
}
