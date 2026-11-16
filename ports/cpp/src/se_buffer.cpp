// se_buffer.cpp - Implementation of document line buffer and coordinates
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_buffer.hpp"
#include "../include/se_config.hpp"
#include <algorithm>

namespace se {

static BufferState g_buffer;

BufferState& get_buffer() {
    return g_buffer;
}

void buffer_reset_empty() {
    g_buffer.lines.clear();
    g_buffer.lines.push_back("");
    g_buffer.view_top_row = 0;
    g_buffer.view_left_col = 0;
    g_buffer.cur_row = 0;
    g_buffer.cur_col = 0;
    g_buffer.target_vis_col = 0;
    g_buffer.insert_mode = 1;
    g_buffer.file_modified = 0;
    g_buffer.active_line_buf.clear();
    g_buffer.active_line_dirty = 0;
    g_buffer.current_filename.clear();
    g_buffer.file_format = FMT_LINUX;
    g_buffer.is_loading_file = 0;
}

void buffer_init() {
    buffer_reset_empty();
}

void unpack_line(size_t row) {
    if (row >= g_buffer.lines.size() && !g_buffer.lines.empty()) {
        row = g_buffer.lines.size() - 1;
    }
    if (row >= g_buffer.lines.size()) {
        g_buffer.active_line_buf.clear();
        g_buffer.active_line_dirty = 0;
        return;
    }
    g_buffer.active_line_buf = g_buffer.lines[row];
    if (g_buffer.active_line_buf.size() > MAX_LINE_CHARS) {
        g_buffer.active_line_buf.resize(MAX_LINE_CHARS);
    }
    g_buffer.active_line_dirty = 0;
}

void pack_line(size_t row) {
    if (g_buffer.active_line_dirty == 0 || row >= g_buffer.lines.size()) {
        return;
    }
    std::string line = g_buffer.active_line_buf;
    if (line.size() > MAX_LINE_CHARS) {
        line.resize(MAX_LINE_CHARS);
    }
    g_buffer.lines[row] = std::move(line);
    g_buffer.active_line_dirty = 0;
}

int insert_line_at(size_t row, const std::string& text) {
    if (g_buffer.lines.size() >= g_buffer.max_doc_lines ||
        row > g_buffer.lines.size()) {
        return -1;
    }
    std::string copy_str = text;
    if (copy_str.size() > MAX_LINE_CHARS) {
        copy_str.resize(MAX_LINE_CHARS);
    }
    g_buffer.lines.insert(g_buffer.lines.begin() + row, std::move(copy_str));
    return 0;
}

int delete_line_at(size_t row) {
    if (g_buffer.lines.size() <= 1 || row >= g_buffer.lines.size()) {
        return -1;
    }
    g_buffer.lines.erase(g_buffer.lines.begin() + row);
    return 0;
}

size_t get_line_len(size_t row) {
    if (row >= g_buffer.lines.size()) return 0;
    if (row == g_buffer.cur_row) {
        return g_buffer.active_line_buf.size();
    }
    return g_buffer.lines[row].size();
}

std::string get_line_text(size_t row) {
    if (row >= g_buffer.lines.size()) return "";
    if (row == g_buffer.cur_row) {
        return g_buffer.active_line_buf;
    }
    return g_buffer.lines[row];
}

void set_line_text(size_t row, const std::string& text) {
    if (row >= g_buffer.lines.size()) return;
    std::string copy_str = text;
    if (copy_str.size() > MAX_LINE_CHARS) {
        copy_str.resize(MAX_LINE_CHARS);
    }
    g_buffer.lines[row] = copy_str;
    if (row == g_buffer.cur_row) {
        g_buffer.active_line_buf = std::move(copy_str);
        g_buffer.active_line_dirty = 0;
    }
}

size_t get_total_lines() {
    return g_buffer.lines.size();
}

size_t calc_visual_col() {
    int tab_w = get_config().tab_width;
    if (tab_w <= 0) tab_w = 8;

    size_t max_idx = std::min(g_buffer.cur_col,
                              g_buffer.active_line_buf.size());
    size_t vis = 0;
    for (size_t i = 0; i < max_idx; ++i) {
        if (g_buffer.active_line_buf[i] == '\t') {
            size_t spaces = tab_w - (vis % tab_w);
            vis += spaces;
        } else {
            vis += 1;
        }
    }
    return std::min(vis, static_cast<size_t>(MAX_LINE_CHARS));
}

void adjust_col_to_target() {
    int tab_w = get_config().tab_width;
    if (tab_w <= 0) tab_w = 8;

    size_t target = g_buffer.target_vis_col;
    size_t vis_acc = 0;
    size_t char_idx = 0;
    size_t line_len = g_buffer.active_line_buf.size();

    while (char_idx < line_len && vis_acc < target) {
        if (g_buffer.active_line_buf[char_idx] == '\t') {
            size_t spaces = tab_w - (vis_acc % tab_w);
            vis_acc += spaces;
            char_idx += 1;
        } else {
            vis_acc += 1;
            char_idx += 1;
        }
    }
    g_buffer.cur_col = char_idx;
}

int update_horizontal_pan(int active_cols) {
    size_t vis_col = calc_visual_col();
    size_t cols = static_cast<size_t>(active_cols);
    size_t pan_step = 40;

    size_t old_pan = g_buffer.view_left_col;
    size_t view_right = g_buffer.view_left_col + cols;

    if (view_right > 0 && vis_col == view_right - 1 &&
        g_buffer.cur_col < g_buffer.active_line_buf.size() &&
        (g_buffer.cur_col + 1) < g_buffer.active_line_buf.size()) {
        g_buffer.view_left_col += pan_step;
        view_right = g_buffer.view_left_col + cols;
    }

    while (vis_col >= view_right) {
        g_buffer.view_left_col += pan_step;
        view_right = g_buffer.view_left_col + cols;
    }

    if (g_buffer.view_left_col + cols > MAX_LINE_CHARS) {
        if (MAX_LINE_CHARS > cols) {
            g_buffer.view_left_col = MAX_LINE_CHARS - cols;
        } else {
            g_buffer.view_left_col = 0;
        }
    }

    if (g_buffer.view_left_col > 0 && vis_col <= g_buffer.view_left_col) {
        if (vis_col > 0) {
            g_buffer.view_left_col = ((vis_col - 1) / pan_step) * pan_step;
        } else {
            g_buffer.view_left_col = 0;
        }
    }

    return (g_buffer.view_left_col != old_pan) ? 1 : 0;
}

} // namespace se
