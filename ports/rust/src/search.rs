/*
 * search.rs - Text search, find next, and search & replace engine
 *
 * Part of SE.COM / Linux Native Rust Profile (se-rs).
 * Adheres strictly to UI_UX_DESIGN.md Section 8.3 and Section 9.
 */

use crate::block::*;
use crate::buffer::*;
use crate::config::*;
use crate::editor::*;
use crate::hal_linux::*;
use crate::ui_modal::*;
use crate::ui_render::*;
use std::sync::{Mutex, OnceLock};

struct SearchState {
    query: String,
    replace_str: String,
    case_sensitive: bool,
    had_previous_match: bool,
}

static SEARCH_STATE: OnceLock<Mutex<SearchState>> = OnceLock::new();

fn search_state() -> &'static Mutex<SearchState> {
    SEARCH_STATE.get_or_init(|| {
        Mutex::new(SearchState {
            query: String::new(),
            replace_str: String::new(),
            case_sensitive: true,
            had_previous_match: false,
        })
    })
}

const FIND_MODE_SENS: &str = "Search Pattern: [Case Sensitive  ]";
const FIND_MODE_INSENS: &str = "Search Pattern: [Case Insensitive]";

fn find_subslice(
    haystack: &[u8],
    needle: &[u8],
    start_idx: usize,
    case_sensitive: bool,
) -> Option<usize> {
    if needle.is_empty() || start_idx + needle.len() > haystack.len() {
        return None;
    }
    let end_limit = haystack.len() - needle.len();
    for i in start_idx..=end_limit {
        let mut matched = true;
        for j in 0..needle.len() {
            let eq = if case_sensitive {
                haystack[i + j] == needle[j]
            } else {
                haystack[i + j].eq_ignore_ascii_case(&needle[j])
            };
            if !eq {
                matched = false;
                break;
            }
        }
        if matched {
            return Some(i);
        }
    }
    None
}

fn find_next_bounded(
    start_row: usize,
    start_col: usize,
    stop_row: usize,
    stop_col: usize,
    query: &str,
) -> Option<(usize, usize)> {
    let q_bytes = query.as_bytes();
    if q_bytes.is_empty() {
        return None;
    }
    let case_sens = search_state().lock().unwrap().case_sensitive;
    let (cr, _) = get_cur_pos();
    pack_line(cr);
    let tot = get_total_lines();
    if tot == 0 {
        return None;
    }

    for r in start_row..tot {
        let line = get_line_bytes(r);
        let c_start = if r == start_row { start_col } else { 0 };
        if let Some(col) = find_subslice(&line, q_bytes, c_start, case_sens) {
            return Some((r, col));
        }
    }

    let end_r = stop_row.min(tot - 1);
    for r in 0..=end_r {
        let line = get_line_bytes(r);
        if let Some(col) = find_subslice(&line, q_bytes, 0, case_sens) {
            if r < stop_row || col < stop_col {
                return Some((r, col));
            }
        }
    }
    None
}

fn last_match_in_line(
    line: &[u8],
    q_bytes: &[u8],
    max_col: usize,
    case_sens: bool,
) -> Option<usize> {
    let mut last = None;
    let mut c = 0usize;
    while c <= max_col && c < line.len() {
        match find_subslice(line, q_bytes, c, case_sens) {
            Some(f) if f <= max_col => {
                last = Some(f);
                c = f + 1;
            }
            _ => break,
        }
    }
    last
}

fn find_prev_bounded(
    start_row: usize,
    start_col: usize,
    stop_row: usize,
    stop_col: usize,
    query: &str,
) -> Option<(usize, usize)> {
    let q_bytes = query.as_bytes();
    if q_bytes.is_empty() {
        return None;
    }
    let case_sens = search_state().lock().unwrap().case_sensitive;
    let (cr, _) = get_cur_pos();
    pack_line(cr);
    let tot = get_total_lines();
    if tot == 0 {
        return None;
    }

    if start_row < tot {
        for r in (0..=start_row).rev() {
            let line = get_line_bytes(r);
            let max_col = if r == start_row { start_col } else { line.len() };
            let lm = last_match_in_line(&line, q_bytes, max_col, case_sens);
            if let Some(f) = lm {
                return Some((r, f));
            }
        }
    }

    for r in (stop_row..tot).rev() {
        let line = get_line_bytes(r);
        let mut last = None;
        let mut c = 0usize;
        while c < line.len() {
            let Some(f) = find_subslice(&line, q_bytes, c, case_sens) else {
                break;
            };
            if r > stop_row || f > stop_col {
                last = Some(f);
            }
            c = f + 1;
        }
        if let Some(f) = last {
            return Some((r, f));
        }
    }
    None
}

pub fn search_query_active() -> bool {
    !search_state().lock().unwrap().query.is_empty()
}

fn jump_and_highlight_match(m_row: usize, m_col: usize, qlen: usize) {
    let (_, _, text_rows) = get_active_dims_with_text();
    let t_rows = text_rows as usize;
    {
        let mut b = buf_state().lock().unwrap();
        b.cur_row = m_row;
        b.cur_col = m_col + qlen;
        if b.cur_row < b.view_top_row
            || b.cur_row >= b.view_top_row + t_rows
        {
            let half = t_rows / 2;
            b.view_top_row = b.cur_row.saturating_sub(half);
        }
    }
    unpack_line(m_row);
    set_block_bounds(BLOCK_MODE_SOLIDIFIED, m_row, m_col, m_row, m_col + qlen);
    let vis = calc_visual_col();
    buf_state().lock().unwrap().target_vis_col = vis;
    update_horizontal_pan();
}

fn draw_search_input_chars(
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

fn prompt_search_box(is_rep: bool, initial: &str) -> Option<String> {
    let (active_rows, active_cols) = get_active_dims();
    let width: u8 = 50;
    let height: u8 = 7;
    let flen: usize = if is_rep { 29 } else { 28 };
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
    let col = left + if is_rep { 17 } else { 14 };

    hal_console_set_cursor_vis(0);
    modal_draw_frame(
        top,
        left,
        width,
        height,
        if is_rep { "Replace Text" } else { "Find Text" },
    );

    let case_sens = search_state().lock().unwrap().case_sensitive;
    modal_draw_row_centered(
        top + 3,
        left,
        width,
        if is_rep {
            "Enter replacement text to substitute for match"
        } else if case_sens {
            FIND_MODE_SENS
        } else {
            FIND_MODE_INSENS
        },
    );

    let mut buf = initial.as_bytes().to_vec();
    if buf.len() > 63 {
        buf.truncate(63);
    }
    let mut cursor_pos = buf.len();
    let mut init_off = 0usize;
    if cursor_pos >= flen {
        init_off = cursor_pos - flen + 1;
    }
    let mut field_str = String::with_capacity(flen);
    for i in 0..flen {
        let idx = init_off + i;
        if idx < buf.len() {
            field_str.push(buf[idx] as char);
        } else {
            field_str.push(' ');
        }
    }
    hal_console_locate(top + 4, left);
    if is_rep {
        hal_console_puts(&format!("|  Replace with: [{}] |", field_str));
    } else {
        hal_console_puts(&format!("|      Find: [{}]      |", field_str));
    }

    modal_draw_row_centered(
        top + 5,
        left,
        width,
        if is_rep {
            "[Enter]=Replace [Tab]=Toggle Case [ESC]=Cancel"
        } else {
            "[Enter]=Find  [Tab]=Toggle Case   [ESC]=Cancel"
        },
    );

    let init_vis = (cursor_pos - init_off) as u8;
    hal_console_locate(top + 4, col + init_vis);
    hal_console_set_cursor_vis(1);

    loop {
        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }
        if k == KEY_ESC {
            render_all_lines();
            return None;
        }
        if k == KEY_ENTER {
            return Some(String::from_utf8_lossy(&buf).into_owned());
        }
        if k == KEY_TAB {
            let new_sens = {
                let mut st = search_state().lock().unwrap();
                st.case_sensitive = !st.case_sensitive;
                st.case_sensitive
            };
            if !is_rep {
                modal_draw_row_centered(
                    top + 3,
                    left,
                    width,
                    if new_sens {
                        FIND_MODE_SENS
                    } else {
                        FIND_MODE_INSENS
                    },
                );
            }
            draw_search_input_chars(top + 4, col, &buf, cursor_pos, flen);
            continue;
        }
        if k == KEY_LEFT {
            if cursor_pos > 0 {
                cursor_pos -= 1;
                draw_search_input_chars(top + 4, col, &buf, cursor_pos, flen);
            }
        } else if k == KEY_RIGHT {
            if cursor_pos < buf.len() {
                cursor_pos += 1;
                draw_search_input_chars(top + 4, col, &buf, cursor_pos, flen);
            }
        } else if k == KEY_HOME || k == KEY_CTRL_A {
            if cursor_pos > 0 {
                cursor_pos = 0;
                draw_search_input_chars(top + 4, col, &buf, cursor_pos, flen);
            }
        } else if k == KEY_END || k == KEY_CTRL_E {
            if cursor_pos < buf.len() {
                cursor_pos = buf.len();
                draw_search_input_chars(top + 4, col, &buf, cursor_pos, flen);
            }
        } else if k == KEY_BS || k == KEY_BS_ALT {
            if cursor_pos > 0 {
                buf.remove(cursor_pos - 1);
                cursor_pos -= 1;
                draw_search_input_chars(top + 4, col, &buf, cursor_pos, flen);
            }
        } else if k == KEY_DEL || k == KEY_CTRL_D {
            if cursor_pos < buf.len() {
                buf.remove(cursor_pos);
                draw_search_input_chars(top + 4, col, &buf, cursor_pos, flen);
            }
        } else if (0x20..=0x7E).contains(&k) && buf.len() < 63 {
            buf.insert(cursor_pos, k);
            cursor_pos += 1;
            draw_search_input_chars(top + 4, col, &buf, cursor_pos, flen);
        }
    }
}

pub fn do_ctrl_f_find() -> bool {
    let mut prefill = get_selected_text().unwrap_or_default();
    if prefill.len() > 28 {
        prefill.truncate(28);
    }

    let Some(entered) = prompt_search_box(false, &prefill) else {
        return false;
    };

    let query = if entered.is_empty() {
        search_state().lock().unwrap().query.clone()
    } else {
        let mut st = search_state().lock().unwrap();
        st.query = entered.clone();
        st.had_previous_match = false;
        entered
    };

    if query.is_empty() {
        render_all_lines();
        return false;
    }

    let (cr, cc) = get_cur_pos();
    if let Some((mr, mc)) = find_next_bounded(cr, cc, cr, cc, &query) {
        search_state().lock().unwrap().had_previous_match = true;
        jump_and_highlight_match(mr, mc, query.len());
        render_all_lines();
        true
    } else if search_state().lock().unwrap().had_previous_match {
        modal_alert("Search Completed", "Search completed.", "");
        false
    } else {
        cancel_block();
        render_all_lines();
        modal_alert("Pattern Not Found", "Pattern not found.", "");
        false
    }
}

pub fn do_ctrl_n_next() {
    let query = search_state().lock().unwrap().query.clone();
    if query.is_empty() {
        let _ = do_ctrl_f_find();
        return;
    }
    let (cr, cc) = get_cur_pos();
    let mut start_col = cc + 1;
    let mut stop_row = cr;
    let mut stop_col = cc;
    if get_block_mode() == BLOCK_MODE_SOLIDIFIED {
        let (sr, sc, _, _) = get_norm_bounds();
        if cr == sr {
            stop_row = sr;
            stop_col = sc;
            start_col = sc + 1;
        }
    }
    if let Some((mr, mc)) =
        find_next_bounded(cr, start_col, stop_row, stop_col, &query)
    {
        search_state().lock().unwrap().had_previous_match = true;
        jump_and_highlight_match(mr, mc, query.len());
        render_all_lines();
    } else if search_state().lock().unwrap().had_previous_match {
        modal_alert("Search Completed", "Search completed.", "");
    } else {
        cancel_block();
        render_all_lines();
        modal_alert("Pattern Not Found", "Pattern not found.", "");
    }
}

pub fn do_ctrl_p_prev() {
    let query = search_state().lock().unwrap().query.clone();
    if query.is_empty() {
        let _ = do_ctrl_f_find();
        return;
    }
    let (cr, cc) = get_cur_pos();
    let mut start_row = cr;
    let mut start_col = cc as i64 - 1;
    let mut stop_row = cr;
    let mut stop_col = cc;
    if get_block_mode() == BLOCK_MODE_SOLIDIFIED {
        let (sr, sc, _, _) = get_norm_bounds();
        if cr == sr {
            stop_row = sr;
            stop_col = sc;
            start_col = sc as i64 - 1;
        }
    }
    let tot = get_total_lines();
    if start_col < 0 {
        if start_row > 0 {
            start_row -= 1;
        } else {
            start_row = tot.saturating_sub(1);
        }
        start_col = 9999;
    }
    if let Some((mr, mc)) = find_prev_bounded(
        start_row,
        start_col as usize,
        stop_row,
        stop_col,
        &query,
    ) {
        search_state().lock().unwrap().had_previous_match = true;
        jump_and_highlight_match(mr, mc, query.len());
        render_all_lines();
    } else if search_state().lock().unwrap().had_previous_match {
        modal_alert("Search Completed", "Search completed.", "");
    } else {
        cancel_block();
        render_all_lines();
        modal_alert("Pattern Not Found", "Pattern not found.", "");
    }
}

pub fn do_ctrl_r_replace() {
    if !do_ctrl_f_find() {
        return;
    }

    let Some(r_buf) = prompt_search_box(true, "") else {
        return;
    };

    let q_buf = {
        let mut st = search_state().lock().unwrap();
        st.replace_str = r_buf.clone();
        st.query.clone()
    };

    let qlen = q_buf.len();
    let r_bytes = r_buf.as_bytes();
    let rlen = r_bytes.len();
    let mut replace_all = false;
    let mut replaced_count = 0usize;
    let mut forward = true;
    let (mut cur_r, mut cur_c) = {
        let bs = blk_state().lock().unwrap();
        if bs.block_mode == BLOCK_MODE_SOLIDIFIED {
            (bs.norm_start_row, bs.norm_start_col)
        } else {
            let (r, c) = get_cur_pos();
            (r, c.saturating_sub(qlen))
        }
    };

    let (orig_r, orig_c) = (cur_r, cur_c);

    loop {
        let found = if forward {
            find_next_bounded(cur_r, cur_c, orig_r, orig_c, &q_buf)
        } else {
            find_prev_bounded(cur_r, cur_c, orig_r, orig_c, &q_buf)
        };
        let Some((mr, mc)) = found else {
            break;
        };
        jump_and_highlight_match(mr, mc, qlen);
        render_all_lines();

        let mut do_rep = true;
        let mut toggled = false;
        if !replace_all {
            let (active_rows, active_cols) = get_active_dims();
            let width: u8 = 50;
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
            modal_draw_frame(top, left, width, height, "Replace Confirmation");
            modal_draw_row_centered(top + 3, left, width, "Pattern matched");
            modal_draw_row_centered(
                top + 4,
                left,
                width,
                "Replace this occurrence?",
            );
            modal_draw_row_centered(
                top + 5,
                left,
                width,
                "[Y]es  [N]o  [A]ll  [R]everse   [ESC]=Cancel",
            );
            hal_console_locate(top + 4, left + 36);
            hal_console_set_cursor_vis(1);

            loop {
                let k = hal_keyboard_get_key();
                if k == b'y' || k == b'Y' || k == KEY_ENTER {
                    do_rep = true;
                    break;
                } else if k == b'n' || k == b'N' {
                    do_rep = false;
                    break;
                } else if k == b'a' || k == b'A' {
                    replace_all = true;
                    do_rep = true;
                    forward = true;
                    break;
                } else if k == b'r' || k == b'R' || k == b'p' || k == b'P' {
                    forward = !forward;
                    cur_r = mr;
                    cur_c = if forward { mc + 1 } else { mc.saturating_sub(1) };
                    do_rep = false;
                    toggled = true;
                    break;
                } else if k == KEY_ESC || k == b'q' || k == b'Q' {
                    cancel_block();
                    render_all_lines();
                    let msg = format!(
                        "Replace done: {} replacement(s).",
                        replaced_count
                    );
                    modal_alert("Replace Done", &msg, "");
                    return;
                }
            }
        }

        if do_rep {
            unpack_line(mr);
            let mut next_col = mc + qlen;
            {
                let mut b = buf_state().lock().unwrap();
                if b.active_line_buf.len() + rlen - qlen <= MAX_INPUT_LINE_CHARS
                {
                    b.active_line_buf.splice(
                        mc..mc + qlen,
                        r_bytes.iter().copied(),
                    );
                    b.active_line_dirty = 1;
                    b.file_modified = 1;
                    b.cur_col = mc + rlen;
                    next_col = mc + rlen;
                    replaced_count += 1;
                }
            }
            pack_line(mr);
            cur_r = mr;
            cur_c = if forward { next_col } else { mc.saturating_sub(1) };
        } else if toggled {
            // direction toggle already repositioned the cursor
        } else {
            cur_r = mr;
            cur_c = if forward { mc + 1 } else { mc.saturating_sub(1) };
        }

        if replaced_count > 10000 {
            break;
        }
    }

    cancel_block();
    render_all_lines();
    let msg = format!("Replace done: {} replacement(s).", replaced_count);
    modal_alert("Replace Done", &msg, "");
}
