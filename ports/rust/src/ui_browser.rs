/*
 * ui_browser.rs - Tier 1 Full-Screen File Open, Insert, Save, and Save Block
 *
 * Part of SE.COM / Linux Native Rust Profile (se-rs).
 * Adheres strictly to UI_UX_DESIGN.md Section 7.5-7.10 and golden SE.COM.
 */

use crate::buffer::*;
use crate::config::*;
use crate::hal_linux::*;
use crate::ui_modal::*;
use crate::ui_render::*;
use std::sync::atomic::{AtomicUsize, Ordering};

const BROWSER_MODE_OPEN: u8 = 0;
const BROWSER_MODE_SAVE: u8 = 1;
const BROWSER_MODE_INSERT: u8 = 2;
const BROWSER_MODE_SAVE_BLOCK: u8 = 3;
const BROWSER_MODE_LOAD_PLUGIN: u8 = 4;

const MAX_BROWSER_FILES: usize = 256;

static BROWSER_TARGET_LINE: AtomicUsize = AtomicUsize::new(0);

pub fn get_browser_target_line() -> usize {
    BROWSER_TARGET_LINE.load(Ordering::SeqCst)
}

pub fn set_browser_target_line(line: usize) {
    BROWSER_TARGET_LINE.store(line, Ordering::SeqCst);
}

fn split_filename_and_line(input: &str) -> (String, usize) {
    if let Some(colon) = input.rfind(':') {
        if colon > 0 && colon + 1 < input.len() {
            let suffix = &input[colon + 1..];
            if suffix.bytes().all(|b| b.is_ascii_digit()) {
                if let Ok(n) = suffix.parse::<usize>() {
                    return (String::from(&input[..colon]), n);
                }
            }
        }
    }
    (String::from(input), 0)
}

fn match_wildcard(pattern: &[u8], text: &[u8]) -> bool {
    let mut pi = 0usize;
    let mut ti = 0usize;
    let mut star_p: Option<usize> = None;
    let mut star_t = 0usize;

    while ti < text.len() {
        if pi < pattern.len()
            && (pattern[pi] == b'?'
                || pattern[pi].eq_ignore_ascii_case(&text[ti]))
        {
            pi += 1;
            ti += 1;
        } else if pi < pattern.len() && pattern[pi] == b'*' {
            star_p = Some(pi);
            pi += 1;
            star_t = ti;
        } else if let Some(sp) = star_p {
            pi = sp + 1;
            star_t += 1;
            ti = star_t;
        } else {
            return false;
        }
    }
    while pi < pattern.len() && pattern[pi] == b'*' {
        pi += 1;
    }
    pi == pattern.len()
}

fn is_filter_spec(input: &str) -> bool {
    if input.is_empty() {
        return false;
    }
    if input.contains('*') || input.contains('?') {
        return true;
    }
    let bytes = input.as_bytes();
    if bytes.len() == 2 && bytes[1] == b':' {
        return true;
    }
    if bytes.len() >= 2 && bytes.len() <= 3 && bytes[bytes.len() - 1] == b':' {
        let mut all_digits = true;
        for &b in &bytes[..bytes.len() - 1] {
            if !b.is_ascii_digit() {
                all_digits = false;
                break;
            }
        }
        if all_digits {
            return true;
        }
    }
    false
}

fn scan_filtered_files(dir_path: &str, filter_spec: &str) -> Vec<String> {
    let raw_list = hal_storage_list_dir(dir_path, MAX_BROWSER_FILES);
    let mut pat = filter_spec;
    while let Some(idx) = pat.find(':') {
        pat = &pat[idx + 1..];
    }
    if pat.is_empty() || pat == "*.*" || pat == "*" {
        return raw_list;
    }
    let pat_bytes = pat.as_bytes();
    raw_list
        .into_iter()
        .filter(|name| {
            name == "../"
                || name.ends_with('/')
                || match_wildcard(pat_bytes, name.as_bytes())
        })
        .collect()
}

fn render_browser_prompt(
    prompt_row: u8,
    left_pad: usize,
    box_width: usize,
    mode: u8,
    input_buf: &[u8],
    input_pos: usize,
    focus_grid: bool,
) {
    let prompt_txt = match mode {
        BROWSER_MODE_LOAD_PLUGIN => "Load Plugin (.so):",
        BROWSER_MODE_SAVE | BROWSER_MODE_SAVE_BLOCK => {
            "Enter filename to save:"
        }
        BROWSER_MODE_INSERT => "Enter filename to insert:",
        _ => "Enter filename to open:",
    };

    let mut scroll_off = 0usize;
    if input_pos >= box_width {
        scroll_off = input_pos - box_width + 1;
    }
    let mut box_str = String::with_capacity(box_width);
    for i in 0..box_width {
        let idx = scroll_off + i;
        if idx < input_buf.len() {
            box_str.push(input_buf[idx] as char);
        } else {
            box_str.push(' ');
        }
    }
    let mode_hint = if focus_grid {
        "]  [TAB]=Edit Name  [Enter]=OK"
    } else {
        "]  [TAB]=Select File          "
    };

    hal_console_locate(prompt_row, 1);
    hal_console_putc(b'~');
    for _ in 0..left_pad {
        hal_console_putc(b' ');
    }
    hal_console_set_attr(ATTR_INVERSE);
    hal_console_puts(prompt_txt);
    hal_console_set_attr(ATTR_NORMAL);
    hal_console_puts(" [");
    hal_console_puts(&box_str);
    hal_console_puts(mode_hint);
    hal_console_clear_eol();

    if focus_grid {
        hal_console_set_cursor_vis(0);
    } else {
        let prompt_col =
            (left_pad + prompt_txt.len() + 4 + (input_pos - scroll_off)) as u8;
        hal_console_locate(prompt_row, prompt_col);
        hal_console_set_cursor_vis(1);
    }
}

struct PrevBrowserGuard {
    prev_splash: u8,
}

impl Drop for PrevBrowserGuard {
    fn drop(&mut self) {
        set_is_splash_screen(self.prev_splash);
    }
}

#[allow(clippy::too_many_arguments)]
fn reposition_hl_on(
    target_name: &str,
    files: &[String],
    grid_sel: &mut usize,
    cur_page: &mut usize,
    page_items: usize,
    focus_grid: &mut bool,
    input_buf: &mut Vec<u8>,
    input_pos: &mut usize,
) {
    if !target_name.is_empty() {
        for (i, f) in files.iter().enumerate() {
            if f == target_name {
                *grid_sel = i;
                *cur_page = if page_items > 0 { i / page_items } else { 0 };
                *focus_grid = true;
                input_buf.clear();
                input_buf.extend_from_slice(files[*grid_sel].as_bytes());
                *input_pos = input_buf.len();
                return;
            }
        }
    }
    if !files.is_empty() {
        if *grid_sel >= files.len() {
            *grid_sel = files.len() - 1;
        }
        *cur_page = if page_items > 0 {
            *grid_sel / page_items
        } else {
            0
        };
        *focus_grid = true;
        input_buf.clear();
        input_buf.extend_from_slice(files[*grid_sel].as_bytes());
        *input_pos = input_buf.len();
    } else {
        *grid_sel = 0;
        *cur_page = 0;
        *focus_grid = false;
        input_buf.clear();
        *input_pos = 0;
    }
}

#[allow(clippy::too_many_arguments)]
fn browser_linux_delete(
    current_dir: &str,
    filter_spec: &str,
    files: &mut Vec<String>,
    grid_sel: &mut usize,
    cur_page: &mut usize,
    page_items: usize,
    focus_grid: &mut bool,
    input_buf: &mut Vec<u8>,
    input_pos: &mut usize,
) {
    if *grid_sel >= files.len() {
        return;
    }
    let entry_name = files[*grid_sel].clone();
    if entry_name == "../" {
        return;
    }

    if entry_name.ends_with('/') {
        let msg1 = format!(" Delete directory: {}?", entry_name);
        if modal_confirm_50x7(
            "Delete Directory",
            &msg1,
            "Directory must be empty. Cannot be undone.",
        ) != MODAL_RES_YES
        {
            return;
        }
        let clean_name = entry_name.trim_end_matches('/');
        let full_path = format!("{}/{}", current_dir, clean_name);
        if std::fs::remove_dir(&full_path).is_err() {
            modal_alert(
                "Directory Deletion Failed",
                "Directory is not empty or access denied.",
                "",
            );
            return;
        }
    } else {
        let msg1 = format!(" Delete file: {}?", entry_name);
        if modal_confirm_50x7(
            "Delete File",
            &msg1,
            "This action is permanent and cannot be undone.",
        ) != MODAL_RES_YES
        {
            return;
        }
        let full_path = format!("{}/{}", current_dir, entry_name);
        if std::fs::remove_file(&full_path).is_err() {
            modal_alert(
                "File Deletion Failed",
                "File is read-only or access denied.",
                "",
            );
            return;
        }
    }

    *files = scan_filtered_files(current_dir, filter_spec);
    reposition_hl_on(
        "", files, grid_sel, cur_page, page_items, focus_grid, input_buf,
        input_pos,
    );
}

#[allow(clippy::too_many_arguments)]
fn browser_linux_rename(
    current_dir: &str,
    filter_spec: &str,
    files: &mut Vec<String>,
    grid_sel: &mut usize,
    cur_page: &mut usize,
    page_items: usize,
    focus_grid: &mut bool,
    input_buf: &mut Vec<u8>,
    input_pos: &mut usize,
) {
    if *grid_sel >= files.len() {
        return;
    }
    let entry_name = files[*grid_sel].clone();
    if entry_name == "../" {
        return;
    }

    if entry_name.ends_with('/') {
        let orig_name = entry_name.trim_end_matches('/').to_string();
        let mut edit_buf = orig_name.clone();
        let desc = format!(" Enter new name for directory '{}'", orig_name);
        if modal_prompt_input_50x7(
            "Rename Directory",
            &desc,
            "| New name: [",
            "| [Enter]=Rename                [ESC]=Cancel     |",
            &mut edit_buf,
            256,
        ) != MODAL_RES_YES
        {
            return;
        }
        if edit_buf.is_empty() || edit_buf == orig_name {
            return;
        }
        let old_path = format!("{}/{}", current_dir, orig_name);
        let new_path = format!("{}/{}", current_dir, edit_buf);
        if std::path::Path::new(&new_path).exists() {
            if modal_confirm_50x7(
                "Overwrite Directory",
                " Directory already exists. Overwrite?",
                "Existing contents will be replaced.",
            ) != MODAL_RES_YES
            {
                return;
            }
        }
        if std::fs::rename(&old_path, &new_path).is_err() {
            modal_alert(
                "Directory Rename Failed",
                "Target exists, read-only, or access denied.",
                "",
            );
            return;
        }
        let final_entry = format!("{}/", edit_buf);
        *files = scan_filtered_files(current_dir, filter_spec);
        reposition_hl_on(
            &final_entry,
            files,
            grid_sel,
            cur_page,
            page_items,
            focus_grid,
            input_buf,
            input_pos,
        );
    } else {
        let mut edit_buf = entry_name.clone();
        let desc = format!(" Enter new filename for '{}'", entry_name);
        if modal_prompt_input_50x7(
            "Rename File",
            &desc,
            "| New name: [",
            "| [Enter]=Rename                [ESC]=Cancel     |",
            &mut edit_buf,
            256,
        ) != MODAL_RES_YES
        {
            return;
        }
        if edit_buf.is_empty() || edit_buf == entry_name {
            return;
        }
        let old_path = format!("{}/{}", current_dir, entry_name);
        let new_path = format!("{}/{}", current_dir, edit_buf);
        if std::path::Path::new(&new_path).exists() {
            if modal_confirm_50x7(
                "Overwrite File",
                " File already exists. Overwrite?",
                "Existing contents will be replaced.",
            ) != MODAL_RES_YES
            {
                return;
            }
        }
        if std::fs::rename(&old_path, &new_path).is_err() {
            modal_alert(
                "File Rename Failed",
                "Target exists, read-only, or access denied.",
                "",
            );
            return;
        }
        *files = scan_filtered_files(current_dir, filter_spec);
        reposition_hl_on(
            &edit_buf, files, grid_sel, cur_page, page_items, focus_grid,
            input_buf, input_pos,
        );
    }
}

#[allow(clippy::too_many_arguments)]
fn browser_linux_copy(
    current_dir: &str,
    filter_spec: &str,
    files: &mut Vec<String>,
    grid_sel: &mut usize,
    cur_page: &mut usize,
    page_items: usize,
    focus_grid: &mut bool,
    input_buf: &mut Vec<u8>,
    input_pos: &mut usize,
) {
    if *grid_sel >= files.len() {
        return;
    }
    let entry_name = files[*grid_sel].clone();
    if entry_name == "../" || entry_name.ends_with('/') {
        return;
    }

    let mut default_dest = if let Some(dot) = entry_name.rfind('.') {
        if dot > 0 {
            format!("{}.BAK", &entry_name[..dot])
        } else {
            format!("{}.BAK", entry_name)
        }
    } else {
        format!("{}.BAK", entry_name)
    };

    if modal_prompt_input_50x7(
        "Copy File",
        " Enter destination copy filename",
        "| Copy to:  [",
        "| [Enter]=Copy                  [ESC]=Cancel     |",
        &mut default_dest,
        256,
    ) != MODAL_RES_YES
    {
        return;
    }
    if default_dest.is_empty() {
        return;
    }

    let src_path = format!("{}/{}", current_dir, entry_name);
    let dst_path = format!("{}/{}", current_dir, default_dest);
    if src_path == dst_path {
        return;
    }

    if std::path::Path::new(&dst_path).exists() {
        if modal_confirm_50x7(
            "Overwrite File",
            " File already exists. Overwrite?",
            "Existing contents will be replaced.",
        ) != MODAL_RES_YES
        {
            return;
        }
    }

    if std::fs::copy(&src_path, &dst_path).is_err() {
        let _ = std::fs::remove_file(&dst_path);
        modal_alert(
            "File Copy Failed",
            "Disk full, read-only, or access denied.",
            "",
        );
        return;
    }

    *files = scan_filtered_files(current_dir, filter_spec);
    reposition_hl_on(
        &default_dest,
        files,
        grid_sel,
        cur_page,
        page_items,
        focus_grid,
        input_buf,
        input_pos,
    );
}

#[allow(clippy::too_many_arguments)]
fn browser_linux_newdir(
    current_dir: &str,
    filter_spec: &str,
    files: &mut Vec<String>,
    grid_sel: &mut usize,
    cur_page: &mut usize,
    page_items: usize,
    focus_grid: &mut bool,
    input_buf: &mut Vec<u8>,
    input_pos: &mut usize,
) {
    let mut dir_buf = String::new();
    if modal_prompt_input_50x7(
        "Create Directory",
        " Enter new directory name to create",
        "| Directory: [",
        "| [Enter]=Create                [ESC]=Cancel     |",
        &mut dir_buf,
        256,
    ) != MODAL_RES_YES
    {
        return;
    }
    if dir_buf.is_empty() {
        return;
    }

    let full_path = format!("{}/{}", current_dir, dir_buf);
    if std::fs::create_dir(&full_path).is_err() {
        modal_alert(
            "Create Directory Failed",
            "Directory exists, invalid name, or access denied.",
            "",
        );
        return;
    }

    let final_entry = format!("{}/", dir_buf);
    *files = scan_filtered_files(current_dir, filter_spec);
    reposition_hl_on(
        &final_entry,
        files,
        grid_sel,
        cur_page,
        page_items,
        focus_grid,
        input_buf,
        input_pos,
    );
}

fn ui_browser_workspace(
    mode: u8,
    prefill: Option<&str>,
) -> Option<String> {
    let prev_splash = get_is_splash_screen();
    set_is_splash_screen(1);
    let _guard = PrevBrowserGuard { prev_splash };

    let mut current_dir = std::env::current_dir()
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_else(|_| String::from("."));
    let mut filter_spec = if mode == BROWSER_MODE_LOAD_PLUGIN {
        String::from("*.so")
    } else {
        String::from("*.*")
    };
    let mut files = scan_filtered_files(&current_dir, &filter_spec);
    set_browser_target_line(0);

    let mut input_buf: Vec<u8> = Vec::new();
    let mut input_pos: usize = 0;

    if mode == BROWSER_MODE_SAVE {
        if let Some(p) = prefill {
            if !p.is_empty() {
                let bytes = p.as_bytes();
                let copy_len = bytes.len().min(MAX_FILENAME_LEN - 1);
                input_buf.extend_from_slice(&bytes[..copy_len]);
                input_pos = input_buf.len();
            }
        } else {
            let cur_name = buf_state().lock().unwrap().current_filename.clone();
            if !cur_name.is_empty() {
                let bytes = cur_name.as_bytes();
                let copy_len = bytes.len().min(MAX_FILENAME_LEN - 1);
                input_buf.extend_from_slice(&bytes[..copy_len]);
                input_pos = input_buf.len();
            }
        }
    }

    let mut cur_page: usize = 0;
    let mut grid_sel: usize = 0;
    let mut focus_grid = false;
    let mut need_full_render = true;

    let mut saved_prompt_row: u8 = 20;
    let mut saved_left_pad: usize = 2;
    let mut saved_box_width: usize = 20;

    let title_prefix = match mode {
        BROWSER_MODE_LOAD_PLUGIN => "LOAD PLUGIN",
        BROWSER_MODE_SAVE => "SAVE FILE",
        BROWSER_MODE_SAVE_BLOCK => "SAVE BLOCK",
        BROWSER_MODE_INSERT => "INSERT FILE",
        _ => "OPEN FILE",
    };

    loop {
        let (active_rows, active_cols) = get_active_dims();
        let rule_width = (active_cols.saturating_sub(2) as usize).max(78);

        let (num_cols, col_width) = if active_cols < 100 {
            (5usize, 15usize)
        } else if active_cols < 120 {
            (5usize, (rule_width - 2) / 5)
        } else if active_cols < 160 {
            let mut cw = (rule_width - 2) / 7;
            if cw < 16 {
                cw = 16;
            }
            (7usize, cw)
        } else {
            let mut nc = (rule_width - 2) / 20;
            if nc > 10 {
                nc = 10;
            }
            if nc < 5 {
                nc = 5;
            }
            (nc, (rule_width - 2) / nc)
        };

        let grid_w = num_cols * col_width;
        let left_pad = if rule_width > grid_w {
            ((rule_width - grid_w) / 2).max(2)
        } else {
            2
        };

        let max_rows = if active_rows > 26 {
            (active_rows - 12) as usize
        } else {
            12usize
        };
        let grid_rows = if active_rows >= 40 && max_rows < 28 {
            28usize
        } else {
            max_rows
        };
        let page_items = num_cols * grid_rows;

        let total_pages = if files.is_empty() {
            1
        } else {
            (files.len() + page_items - 1) / page_items
        };
        if cur_page >= total_pages {
            cur_page = total_pages - 1;
        }

        let prompt_txt = match mode {
            BROWSER_MODE_LOAD_PLUGIN => "Load Plugin (.so):",
            BROWSER_MODE_SAVE | BROWSER_MODE_SAVE_BLOCK => {
                "Enter filename to save:"
            }
            BROWSER_MODE_INSERT => "Enter filename to insert:",
            _ => "Enter filename to open:",
        };
        let box_col = left_pad + prompt_txt.len() + 4;
        let avail_box =
            (active_cols as usize).saturating_sub(box_col + 32);
        let box_width = avail_box.clamp(20, 45);

        let double_rule = "=".repeat(rule_width);
        let single_rule = "-".repeat(rule_width);

        if need_full_render {
            for r in 1..active_rows {
                hal_console_locate(r, 1);
                hal_console_putc(b'~');
                hal_console_clear_eol();
            }

            let page_start = cur_page * page_items;
            let page_files_count =
                files.len().saturating_sub(page_start).min(page_items);
            let actual_grid_rows = if page_files_count > 0 {
                (page_files_count + num_cols - 1) / num_cols
            } else {
                0
            };
            let file_area_rows = if page_files_count == 0 {
                2usize
            } else {
                actual_grid_rows + 1
            };
            let is_save = mode == BROWSER_MODE_SAVE
                || mode == BROWSER_MODE_SAVE_BLOCK;
            let prompt_rows = 3usize
                + (if total_pages >= 2 { 1 } else { 0 })
                + (if is_save { 1 } else { 0 });
            let body_rows = file_area_rows + prompt_rows;
            let avail_rows =
                (active_rows as usize).saturating_sub(4 + body_rows);
            let top_pad = avail_rows / 2;

            for r in 1..=top_pad {
                hal_console_locate(r as u8, 1);
                hal_console_putc(b'~');
                hal_console_clear_eol();
            }

            let mut cur_row: u8 = (top_pad + 1) as u8;

            hal_console_locate(cur_row, 1);
            hal_console_putc(b'~');
            hal_console_puts(&double_rule);
            hal_console_clear_eol();
            cur_row += 1;

            hal_console_locate(cur_row, 1);
            hal_console_putc(b'~');
            let title_full = format!(
                "{} (DIRECTORY - {})",
                title_prefix, current_dir
            );
            let title = if title_full.len() > rule_width.saturating_sub(4) {
                format!("{}...)", &title_full[..rule_width.saturating_sub(8)])
            } else {
                title_full
            };
            let title_spaces = if (active_cols as usize) > title.len() + 2 {
                (((active_cols as usize - title.len()) / 2) - 1).max(1)
            } else {
                1
            };
            for _ in 0..title_spaces {
                hal_console_putc(b' ');
            }
            hal_console_puts(&title);
            hal_console_clear_eol();
            cur_row += 1;

            hal_console_locate(cur_row, 1);
            hal_console_putc(b'~');
            hal_console_puts(&double_rule);
            hal_console_clear_eol();
            cur_row += 1;

            if page_files_count == 0 {
                hal_console_locate(cur_row, 1);
                hal_console_putc(b'~');
                for _ in 0..left_pad {
                    hal_console_putc(b' ');
                }
                hal_console_puts("[No files found in directory]");
                hal_console_clear_eol();
                cur_row += 1;
            } else {
                for gr in 0..actual_grid_rows {
                    hal_console_locate(cur_row, 1);
                    hal_console_putc(b'~');
                    for _ in 0..left_pad {
                        hal_console_putc(b' ');
                    }
                    for gc in 0..num_cols {
                        let idx = page_start + gr * num_cols + gc;
                        if idx < page_start + page_files_count {
                            let fname = &files[idx];
                            let max_text = col_width.saturating_sub(2).max(1);
                            let trunc_fn = if fname.len() > max_text {
                                if fname.ends_with('/') {
                                    format!("{}/", &fname[..max_text - 1])
                                } else {
                                    fname[..max_text].to_string()
                                }
                            } else {
                                fname.clone()
                            };
                            let is_sel = focus_grid && idx == grid_sel;
                            if is_sel {
                                hal_console_set_attr(ATTR_INVERSE);
                            }
                            hal_console_puts(&trunc_fn);
                            let pad = max_text.saturating_sub(trunc_fn.len());
                            for _ in 0..pad {
                                hal_console_putc(b' ');
                            }
                            if is_sel {
                                hal_console_set_attr(ATTR_NORMAL);
                            }
                            hal_console_puts("  ");
                        }
                    }
                    hal_console_clear_eol();
                    cur_row += 1;
                }
            }

            hal_console_locate(cur_row, 1);
            hal_console_putc(b'~');
            hal_console_clear_eol();
            cur_row += 1;

            hal_console_locate(cur_row, 1);
            hal_console_putc(b'~');
            hal_console_puts(&single_rule);
            hal_console_clear_eol();
            cur_row += 1;

            if total_pages >= 2 {
                hal_console_locate(cur_row, 1);
                hal_console_putc(b'~');
                for _ in 0..left_pad {
                    hal_console_putc(b' ');
                }
                let page_str = format!(
                    "[Page {}/{}]  <PgUp>/<PgDn>=Page",
                    cur_page + 1,
                    total_pages
                );
                hal_console_puts(&page_str);
                hal_console_clear_eol();
                cur_row += 1;
            }

            if is_save {
                hal_console_locate(cur_row, 1);
                hal_console_putc(b'~');
                for _ in 0..left_pad {
                    hal_console_putc(b' ');
                }
                let fmt = buf_state().lock().unwrap().file_format;
                let fmt_lbl = if fmt == FMT_LINUX {
                    "Linux"
                } else {
                    "CP/M"
                };
                let guide = format!(
                    "Format: [{}]   [^F]=Toggle Format",
                    fmt_lbl
                );
                hal_console_puts(&guide);
                hal_console_clear_eol();
                cur_row += 1;
            }

            hal_console_locate(cur_row, 1);
            hal_console_putc(b'~');
            for _ in 0..left_pad {
                hal_console_putc(b' ');
            }
            if focus_grid {
                hal_console_puts(
                    "[ESC]=Cancel [D]=Del [R]=Ren [C]=Copy [N]=NewDir ",
                );
                if total_pages >= 2 {
                    hal_console_puts("<PgUp>/<PgDn>");
                } else {
                    hal_console_puts("Enter [path/]");
                }
            } else {
                hal_console_puts(
                    "[ESC]=Cancel  Enter [path/][pattern] to list \
                     (e.g. src/, *.c, *.txt)",
                );
            }
            hal_console_clear_eol();
            cur_row += 1;

            saved_prompt_row = cur_row;
            saved_left_pad = left_pad;
            saved_box_width = box_width;

            render_browser_prompt(
                saved_prompt_row,
                saved_left_pad,
                saved_box_width,
                mode,
                &input_buf,
                input_pos,
                focus_grid,
            );

            for r in (saved_prompt_row + 1)..active_rows {
                hal_console_locate(r, 1);
                hal_console_putc(b'~');
                hal_console_clear_eol();
            }

            render_status_bar();
            need_full_render = false;
        }

        let k = hal_keyboard_get_key();
        if k == 0 {
            continue;
        }

        if k == KEY_ESC {
            hal_console_set_cursor_vis(1);
            return None;
        }

        if (mode == BROWSER_MODE_SAVE || mode == BROWSER_MODE_SAVE_BLOCK)
            && k == KEY_CTRL_F
        {
            {
                let mut b = buf_state().lock().unwrap();
                b.file_format = if b.file_format == FMT_CPM {
                    FMT_LINUX
                } else {
                    FMT_CPM
                };
            }
            need_full_render = true;
            continue;
        }

        if k == KEY_PGUP || k == KEY_CTRL_U {
            if cur_page > 0 {
                cur_page -= 1;
                grid_sel = cur_page * page_items;
                need_full_render = true;
            }
            continue;
        }
        if k == KEY_PGDN || k == KEY_CTRL_V {
            if cur_page + 1 < total_pages {
                cur_page += 1;
                grid_sel = cur_page * page_items;
                need_full_render = true;
            }
            continue;
        }

        if k == KEY_TAB {
            if !files.is_empty() {
                focus_grid = !focus_grid;
                if focus_grid {
                    let page_start = cur_page * page_items;
                    if grid_sel < page_start
                        || grid_sel >= page_start + page_items
                        || grid_sel >= files.len()
                    {
                        grid_sel = page_start;
                    }
                    input_buf.clear();
                    input_buf.extend_from_slice(files[grid_sel].as_bytes());
                    input_pos = input_buf.len();
                }
                need_full_render = true;
            }
            continue;
        }

        if focus_grid {
            if k == b'd' || k == b'D' || k == KEY_DEL {
                browser_linux_delete(
                    &current_dir,
                    &filter_spec,
                    &mut files,
                    &mut grid_sel,
                    &mut cur_page,
                    page_items,
                    &mut focus_grid,
                    &mut input_buf,
                    &mut input_pos,
                );
                need_full_render = true;
                continue;
            } else if k == b'r' || k == b'R' {
                browser_linux_rename(
                    &current_dir,
                    &filter_spec,
                    &mut files,
                    &mut grid_sel,
                    &mut cur_page,
                    page_items,
                    &mut focus_grid,
                    &mut input_buf,
                    &mut input_pos,
                );
                need_full_render = true;
                continue;
            } else if k == b'c' || k == b'C' {
                browser_linux_copy(
                    &current_dir,
                    &filter_spec,
                    &mut files,
                    &mut grid_sel,
                    &mut cur_page,
                    page_items,
                    &mut focus_grid,
                    &mut input_buf,
                    &mut input_pos,
                );
                need_full_render = true;
                continue;
            } else if k == b'n' || k == b'N' {
                browser_linux_newdir(
                    &current_dir,
                    &filter_spec,
                    &mut files,
                    &mut grid_sel,
                    &mut cur_page,
                    page_items,
                    &mut focus_grid,
                    &mut input_buf,
                    &mut input_pos,
                );
                need_full_render = true;
                continue;
            }

            let prev_sel = grid_sel;
            if k == KEY_LEFT {
                if grid_sel > 0 {
                    grid_sel -= 1;
                }
                cur_page = grid_sel / page_items;
                need_full_render = true;
            } else if k == KEY_RIGHT {
                if grid_sel + 1 < files.len() {
                    grid_sel += 1;
                }
                cur_page = grid_sel / page_items;
                need_full_render = true;
            } else if k == KEY_UP {
                if grid_sel >= num_cols {
                    grid_sel -= num_cols;
                }
                cur_page = grid_sel / page_items;
                need_full_render = true;
            } else if k == KEY_DOWN {
                if grid_sel + num_cols < files.len() {
                    grid_sel += num_cols;
                }
                cur_page = grid_sel / page_items;
                need_full_render = true;
            }
            if grid_sel != prev_sel && grid_sel < files.len() {
                input_buf.clear();
                input_buf.extend_from_slice(files[grid_sel].as_bytes());
                input_pos = input_buf.len();
            }
            if k == KEY_ENTER {
                let selected = files[grid_sel].clone();
                if selected.ends_with('/') {
                    let target_path = if selected == "../" {
                        String::from("..")
                    } else {
                        selected.trim_end_matches('/').to_string()
                    };
                    if std::env::set_current_dir(&target_path).is_ok() {
                        if let Ok(new_dir) = std::env::current_dir() {
                            current_dir =
                                new_dir.to_string_lossy().into_owned();
                        }
                    }
                    files = scan_filtered_files(&current_dir, &filter_spec);
                    cur_page = 0;
                    grid_sel = 0;
                    input_buf.clear();
                    if !files.is_empty() {
                        input_buf.extend_from_slice(files[0].as_bytes());
                        input_pos = input_buf.len();
                    } else {
                        input_pos = 0;
                    }
                    need_full_render = true;
                    continue;
                }
                if mode == BROWSER_MODE_SAVE || mode == BROWSER_MODE_SAVE_BLOCK
                {
                    if hal_storage_file_exists(&selected) != 0 {
                        let ow = modal_confirm_overwrite();
                        if ow != MODAL_RES_YES {
                            need_full_render = true;
                            continue;
                        }
                    }
                }
                hal_console_set_cursor_vis(1);
                return Some(selected);
            }
            continue;
        }

        if k == KEY_ENTER {
            if input_buf.is_empty() {
                continue;
            }
            let mut entered =
                String::from_utf8_lossy(&input_buf).into_owned();
            set_browser_target_line(0);
            if mode == BROWSER_MODE_OPEN {
                let (base_name, tgt_line) = split_filename_and_line(&entered);
                if tgt_line > 0 {
                    entered = base_name;
                    set_browser_target_line(tgt_line);
                }
            }
            if is_filter_spec(&entered) {
                filter_spec = entered;
                files = scan_filtered_files(&current_dir, &filter_spec);
                cur_page = 0;
                grid_sel = 0;
                input_buf.clear();
                input_pos = 0;
                need_full_render = true;
                continue;
            }
            if entered.ends_with('/')
                || entered == ".."
                || std::path::Path::new(&entered).is_dir()
            {
                let target_path = if entered == "../" || entered == ".." {
                    String::from("..")
                } else if entered.ends_with('/') {
                    entered.trim_end_matches('/').to_string()
                } else {
                    entered
                };
                if std::env::set_current_dir(&target_path).is_ok() {
                    if let Ok(new_dir) = std::env::current_dir() {
                        current_dir =
                            new_dir.to_string_lossy().into_owned();
                    }
                }
                files = scan_filtered_files(&current_dir, &filter_spec);
                cur_page = 0;
                grid_sel = 0;
                input_buf.clear();
                input_pos = 0;
                need_full_render = true;
                continue;
            }
            if mode == BROWSER_MODE_OPEN || mode == BROWSER_MODE_INSERT
                || mode == BROWSER_MODE_LOAD_PLUGIN
            {
                if hal_storage_file_exists(&entered) == 0 {
                    modal_file_not_found(&entered);
                    need_full_render = true;
                    continue;
                }
            } else if mode == BROWSER_MODE_SAVE
                || mode == BROWSER_MODE_SAVE_BLOCK
            {
                if hal_storage_file_exists(&entered) != 0 {
                    let ow = modal_confirm_overwrite();
                    if ow != MODAL_RES_YES {
                        need_full_render = true;
                        continue;
                    }
                }
            }
            hal_console_set_cursor_vis(1);
            return Some(entered);
        }

        let mut prompt_changed = false;

        if k == KEY_LEFT {
            if input_pos > 0 {
                input_pos -= 1;
                prompt_changed = true;
            }
        } else if k == KEY_RIGHT {
            if input_pos < input_buf.len() {
                input_pos += 1;
                prompt_changed = true;
            }
        } else if k == KEY_HOME || k == KEY_CTRL_A {
            input_pos = 0;
            prompt_changed = true;
        } else if k == KEY_END || k == KEY_CTRL_E {
            input_pos = input_buf.len();
            prompt_changed = true;
        } else if k == KEY_UP || k == KEY_DOWN {
            if !files.is_empty() {
                focus_grid = true;
                need_full_render = true;
            }
        } else if k == KEY_BS || k == KEY_BS_ALT {
            if input_pos > 0 {
                input_buf.remove(input_pos - 1);
                input_pos -= 1;
                prompt_changed = true;
            }
        } else if k == KEY_DEL || k == KEY_CTRL_D {
            if input_pos < input_buf.len() {
                input_buf.remove(input_pos);
                prompt_changed = true;
            }
        } else if (0x20..=0x7E).contains(&k) {
            if input_buf.len() + 1 < MAX_FILENAME_LEN {
                input_buf.insert(input_pos, k);
                input_pos += 1;
                prompt_changed = true;
            }
        }

        if prompt_changed && !need_full_render {
            render_browser_prompt(
                saved_prompt_row,
                saved_left_pad,
                saved_box_width,
                mode,
                &input_buf,
                input_pos,
                focus_grid,
            );
        }
    }
}

pub fn ui_browser_open_dialog() -> Option<String> {
    ui_browser_workspace(BROWSER_MODE_OPEN, None)
}

pub fn ui_browser_save_dialog() -> Option<String> {
    ui_browser_workspace(BROWSER_MODE_SAVE, None)
}

pub fn ui_browser_save_dialog_prefill(
    prefill: Option<&str>,
) -> Option<String> {
    ui_browser_workspace(BROWSER_MODE_SAVE, prefill)
}

pub fn ui_browser_insert_dialog() -> Option<String> {
    ui_browser_workspace(BROWSER_MODE_INSERT, None)
}

pub fn ui_browser_save_block_dialog() -> Option<String> {
    ui_browser_workspace(BROWSER_MODE_SAVE_BLOCK, None)
}

pub fn ui_browser_load_plugin_dialog() -> Option<String> {
    ui_browser_workspace(BROWSER_MODE_LOAD_PLUGIN, None)
}
