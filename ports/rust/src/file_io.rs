/*
 * file_io.rs - File loading, insertion, saving, and block export
 *
 * Part of SE.COM / Linux Native Rust Profile (se-rs).
 * Adheres strictly to UI_UX_DESIGN.md Section 7.5-7.8 and Section 13.2.
 */

use crate::buffer::*;
use crate::config::*;
use crate::hal_linux::*;
use std::fs;
use std::path::Path;

fn resolve_save_path(path: &str) -> String {
    if path.is_empty() {
        return String::new();
    }
    let bytes = path.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' && !Path::new(path).exists() {
        return String::from(&path[2..]);
    }
    if bytes.len() >= 3 && bytes[2] == b':' && !Path::new(path).exists() {
        return String::from(&path[3..]);
    }
    String::from(path)
}

pub fn file_load(filename: &str) -> i32 {
    if filename.is_empty() {
        return -1;
    }
    let real_path = case_insensitive_resolve(filename);
    let data = match fs::read(Path::new(&real_path)) {
        Ok(d) => d,
        Err(_) => {
            buffer_reset_empty();
            let mut b = buf_state().lock().unwrap();
            b.current_filename = String::from(filename);
            b.file_format = FMT_LINUX;
            return 0;
        }
    };

    let base_name = Path::new(&real_path)
        .file_name()
        .map(|s| s.to_string_lossy().into_owned())
        .unwrap_or_else(|| real_path.clone());
    let fbytes = filename.as_bytes();
    let disp_name = if fbytes.len() >= 2 && fbytes[1] == b':' {
        format!("{}{}", &filename[..2], base_name)
    } else if fbytes.len() >= 3 && fbytes[2] == b':' {
        format!("{}{}", &filename[..3], base_name)
    } else if let Some(par) = Path::new(filename).parent() {
        if !par.as_os_str().is_empty() {
            format!(
                "{}/{}",
                par.to_string_lossy().trim_end_matches('/'),
                base_name
            )
        } else {
            base_name
        }
    } else {
        base_name
    };

    buffer_reset_empty();
    {
        let mut b = buf_state().lock().unwrap();
        b.current_filename = disp_name;
        b.is_loading_file = 1;
    }

    let mut parsed_lines: Vec<Vec<u8>> = Vec::new();
    let mut cur = Vec::new();
    let mut saw_crlf = false;
    let mut saw_lf = false;

    let mut i = 0usize;
    while i < data.len() {
        let ch = data[i];
        if ch == 0x1A {
            break;
        }
        if ch == b'\r' {
            if i + 1 < data.len() && data[i + 1] == b'\n' {
                saw_crlf = true;
                i += 1;
            }
            parsed_lines.push(cur);
            cur = Vec::new();
        } else if ch == b'\n' {
            saw_lf = true;
            parsed_lines.push(cur);
            cur = Vec::new();
        } else {
            if cur.len() < MAX_INPUT_LINE_CHARS {
                cur.push(ch);
            }
        }
        i += 1;
    }
    if !cur.is_empty() || parsed_lines.is_empty() {
        parsed_lines.push(cur);
    }

    {
        let mut b = buf_state().lock().unwrap();
        if parsed_lines.len() > b.max_doc_lines {
            parsed_lines.truncate(b.max_doc_lines);
        }
        b.lines = parsed_lines;
        b.file_format = if saw_crlf {
            FMT_CPM
        } else if saw_lf {
            FMT_LINUX
        } else {
            FMT_LINUX
        };
        b.is_loading_file = 0;
        b.file_modified = 0;
        b.cur_row = 0;
        b.cur_col = 0;
        b.target_vis_col = 0;
        b.view_top_row = 0;
        b.view_left_col = 0;
    }
    unpack_line(0);
    0
}

pub fn file_insert(filename: &str) -> i32 {
    if filename.is_empty() {
        return -1;
    }
    let resolved = case_insensitive_resolve(filename);
    let data = match fs::read(Path::new(&resolved)) {
        Ok(d) => d,
        Err(_) => return -1,
    };

    let (cr, _) = get_cur_pos();
    pack_line(cr);

    let mut cur = Vec::new();
    let mut insert_idx = cr;
    let mut i = 0usize;
    while i < data.len() {
        let ch = data[i];
        if ch == 0x1A {
            break;
        }
        if ch == b'\r' {
            if i + 1 < data.len() && data[i + 1] == b'\n' {
                i += 1;
            }
            if insert_line_at(insert_idx, &cur) == 0 {
                insert_idx += 1;
            }
            cur.clear();
        } else if ch == b'\n' {
            if insert_line_at(insert_idx, &cur) == 0 {
                insert_idx += 1;
            }
            cur.clear();
        } else if cur.len() < MAX_INPUT_LINE_CHARS {
            cur.push(ch);
        }
        i += 1;
    }
    if !cur.is_empty() {
        let _ = insert_line_at(insert_idx, &cur);
    }

    buf_state().lock().unwrap().file_modified = 1;
    unpack_line(cr);
    0
}

pub fn file_save(filename: Option<&str>, format: u8) -> i32 {
    let (cr, _) = get_cur_pos();
    pack_line(cr);

    let (target, lines) = {
        let b = buf_state().lock().unwrap();
        let t = match filename {
            Some(f) if !f.is_empty() => String::from(f),
            _ => b.current_filename.clone(),
        };
        (t, b.lines.clone())
    };
    if target.is_empty() {
        return -1;
    }

    let mut out = Vec::new();
    for line in &lines {
        out.extend_from_slice(line);
        if format == FMT_CPM {
            out.extend_from_slice(b"\r\n");
        } else {
            out.push(b'\n');
        }
    }

    let disk_path = resolve_save_path(&target);
    if fs::write(Path::new(&disk_path), &out).is_err() {
        return -1;
    }

    let mut b = buf_state().lock().unwrap();
    if let Some(f) = filename {
        if !f.is_empty() {
            b.current_filename = String::from(f);
        }
    }
    b.file_modified = 0;
    0
}

pub fn file_save_block(
    filename: &str,
    start_row: usize,
    end_row: usize,
    format: u8,
) -> i32 {
    if filename.is_empty() {
        return -1;
    }
    let (cr, _) = get_cur_pos();
    pack_line(cr);

    let lines = buf_state().lock().unwrap().lines.clone();
    if lines.is_empty() {
        return -1;
    }
    let sr = start_row.min(lines.len() - 1);
    let er = end_row.min(lines.len() - 1);
    if sr > er {
        return -1;
    }

    let mut out = Vec::new();
    for line in &lines[sr..=er] {
        out.extend_from_slice(line);
        if format == FMT_CPM {
            out.extend_from_slice(b"\r\n");
        } else {
            out.push(b'\n');
        }
    }

    let disk_path = resolve_save_path(filename);
    if fs::write(Path::new(&disk_path), &out).is_ok() {
        0
    } else {
        -1
    }
}
