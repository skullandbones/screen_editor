// se_block.cpp - Block selection and manipulation implementation
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_block.hpp"
#include "../include/se_buffer.hpp"
#include "../include/se_hal.hpp"
#include "../include/se_ui_render.hpp"
#include "../include/se_ui_modal.hpp"
#include "../include/se_ui_browser.hpp"
#include "../include/se_fileio.hpp"
#include <algorithm>

namespace se {

static BlockState g_block;

BlockState& get_block() {
    return g_block;
}

BlockMode get_block_mode() {
    return g_block.block_mode;
}

void get_norm_bounds(size_t& sr, size_t& sc, size_t& er, size_t& ec) {
    sr = g_block.norm_start_row;
    sc = g_block.norm_start_col;
    er = g_block.norm_end_row;
    ec = g_block.norm_end_col;
}

void normalize_block_bounds() {
    if (g_block.block_mode == BLOCK_OFF) {
        g_block.norm_start_row = 0;
        g_block.norm_start_col = 0;
        g_block.norm_end_row = 0;
        g_block.norm_end_col = 0;
        return;
    }

    if (g_block.block_mode == BLOCK_SOLIDIFIED) {
        g_block.norm_start_row = g_block.block_start_row;
        g_block.norm_start_col = g_block.block_start_col;
        g_block.norm_end_row = g_block.block_end_row;
        g_block.norm_end_col = g_block.block_end_col;
        return;
    }

    if (g_block.block_start_row < g_block.block_end_row) {
        g_block.norm_start_row = g_block.block_start_row;
        g_block.norm_start_col = g_block.block_start_col;
        g_block.norm_end_row = g_block.block_end_row;
        g_block.norm_end_col = g_block.block_end_col;
    } else if (g_block.block_start_row == g_block.block_end_row) {
        if (g_block.block_start_col <= g_block.block_end_col) {
            g_block.norm_start_row = g_block.block_start_row;
            g_block.norm_start_col = g_block.block_start_col;
            g_block.norm_end_row = g_block.block_end_row;
            g_block.norm_end_col = g_block.block_end_col;
        } else {
            g_block.norm_start_row = g_block.block_start_row;
            g_block.norm_start_col = g_block.block_end_col + 1;
            g_block.norm_end_row = g_block.block_start_row;
            g_block.norm_end_col = g_block.block_start_col + 1;
        }
    } else {
        g_block.norm_start_row = g_block.block_end_row;
        g_block.norm_start_col = g_block.block_end_col + 1;
        g_block.norm_end_row = g_block.block_start_row;
        g_block.norm_end_col = g_block.block_start_col + 1;
    }
}

void set_block_bounds(BlockMode mode, size_t sr, size_t sc,
                      size_t er, size_t ec) {
    g_block.block_mode = mode;
    g_block.block_start_row = sr;
    g_block.block_start_col = sc;
    g_block.block_end_row = er;
    g_block.block_end_col = ec;
    g_block.norm_start_row = sr;
    g_block.norm_start_col = sc;
    g_block.norm_end_row = er;
    g_block.norm_end_col = ec;
}

void cancel_block() {
    g_block.block_mode = BLOCK_OFF;
    normalize_block_bounds();
}

void start_new_block_at_cursor() {
    const auto& b = get_buffer();
    g_block.block_mode = BLOCK_SELECTING;
    g_block.block_start_row = b.cur_row;
    g_block.block_start_col = b.cur_col;
    g_block.block_end_row = b.cur_row;
    g_block.block_end_col = b.cur_col;
    normalize_block_bounds();
}

void solidify_block() {
    if (g_block.block_mode == BLOCK_SELECTING) {
        normalize_block_bounds();
        g_block.block_start_row = g_block.norm_start_row;
        g_block.block_start_col = g_block.norm_start_col;
        g_block.block_end_row = g_block.norm_end_row;
        g_block.block_end_col = g_block.norm_end_col;
        g_block.block_mode = BLOCK_SOLIDIFIED;
    }
}

void toggle_block_mode() {
    if (g_block.block_mode == BLOCK_OFF) {
        start_new_block_at_cursor();
    } else {
        cancel_block();
    }
}

void update_selecting_block_cursor() {
    if (g_block.block_mode == BLOCK_SELECTING) {
        const auto& b = get_buffer();
        g_block.block_end_row = b.cur_row;
        g_block.block_end_col = b.cur_col;
        normalize_block_bounds();
    }
}

int is_line_in_block(size_t row) {
    if (g_block.block_mode == BLOCK_OFF) return 0;
    return (row >= g_block.norm_start_row && row <= g_block.norm_end_row)
               ? 1 : 0;
}

int is_char_in_block(size_t row, size_t col) {
    if (g_block.block_mode == BLOCK_OFF) return 0;
    if (row < g_block.norm_start_row || row > g_block.norm_end_row) return 0;

    if (g_block.norm_start_row == g_block.norm_end_row) {
        return (col >= g_block.norm_start_col &&
                col < g_block.norm_end_col) ? 1 : 0;
    }

    if (row == g_block.norm_start_row) {
        return (col >= g_block.norm_start_col) ? 1 : 0;
    }
    if (row == g_block.norm_end_row) {
        return (col < g_block.norm_end_col) ? 1 : 0;
    }
    return 1;
}

static int is_cursor_in_block() {
    const auto& b = get_buffer();
    return is_char_in_block(b.cur_row, b.cur_col);
}

std::optional<std::string> get_selected_text() {
    if (g_block.block_mode == BLOCK_OFF) return std::nullopt;
    size_t sr = 0, sc = 0, er = 0, ec = 0;
    get_norm_bounds(sr, sc, er, ec);
    auto& b = get_buffer();
    if (b.cur_row < sr || b.cur_row > er ||
        (b.cur_row == sr && b.cur_col < sc) ||
        (b.cur_row == er && b.cur_col > ec)) {
        cancel_block();
        return std::nullopt;
    }
    pack_line(b.cur_row);

    std::string line = get_line_text(sr);
    size_t start_col = std::min(sc, line.size());
    size_t end_col = (sr == er) ? std::min(ec, line.size()) : line.size();
    if (end_col > start_col) {
        size_t len = std::min(end_col - start_col, static_cast<size_t>(63));
        return line.substr(start_col, len);
    }
    return std::nullopt;
}

void do_delete_block() {
    if (g_block.block_mode == BLOCK_OFF) return;
    auto& b = get_buffer();
    pack_line(b.cur_row);

    size_t sr = g_block.norm_start_row;
    size_t sc = g_block.norm_start_col;
    size_t er = g_block.norm_end_row;
    size_t ec = g_block.norm_end_col;

    if (sr == er) {
        unpack_line(sr);
        size_t line_len = b.active_line_buf.size();
        size_t s = std::min(sc, line_len);
        size_t e = std::min(ec, line_len);
        if (e > s) {
            b.active_line_buf.erase(s, e - s);
            b.active_line_dirty = 1;
            b.file_modified = 1;
        }
        b.cur_row = sr;
        b.cur_col = s;
        pack_line(sr);
    } else {
        std::string end_line = get_line_text(er);
        std::string tail = (ec < end_line.size()) ? end_line.substr(ec) : "";

        for (size_t r = er; r > sr; --r) {
            delete_line_at(r);
        }

        unpack_line(sr);
        if (sc < b.active_line_buf.size()) {
            b.active_line_buf.resize(sc);
        }
        if (b.active_line_buf.size() + tail.size() <= MAX_INPUT_CHARS) {
            b.active_line_buf += tail;
        }
        b.active_line_dirty = 1;
        b.file_modified = 1;
        b.cur_row = sr;
        b.cur_col = std::min(sc, b.active_line_buf.size());
        pack_line(sr);
    }

    b.target_vis_col = calc_visual_col();
    cancel_block();
    render_all_lines();
}

void do_copy_block() {
    if (g_block.block_mode == BLOCK_OFF) return;
    if (g_block.block_mode == BLOCK_SELECTING) {
        solidify_block();
        if (g_block.block_mode == BLOCK_OFF) return;
    }
    if (is_cursor_in_block()) return;

    auto& b = get_buffer();
    pack_line(b.cur_row);

    size_t sr = g_block.norm_start_row;
    size_t sc = g_block.norm_start_col;
    size_t er = g_block.norm_end_row;
    size_t ec = g_block.norm_end_col;

    std::string extracted;
    for (size_t r = sr; r <= er; ++r) {
        std::string line = get_line_text(r);
        size_t c_start = (r == sr) ? std::min(sc, line.size()) : 0;
        size_t c_end = (r == er) ? std::min(ec, line.size()) : line.size();
        if (c_end > c_start) {
            extracted.append(line, c_start, c_end - c_start);
        }
        if (r < er) {
            extracted.push_back('\n');
        }
    }

    if (extracted.empty()) return;

    for (char ch : extracted) {
        if (ch == '\n') {
            size_t row = b.cur_row;
            size_t col = b.cur_col;
            pack_line(row);
            std::string line = get_line_text(row);
            size_t cl = std::min(col, line.size());
            std::string left = line.substr(0, cl);
            std::string right = line.substr(cl);
            if (insert_line_at(row + 1, right) == 0) {
                set_line_text(row, left);
                b.cur_row = row + 1;
                b.cur_col = 0;
                b.file_modified = 1;
                unpack_line(row + 1);
            }
        } else {
            if (b.insert_mode != 0) {
                if (b.active_line_buf.size() < MAX_INPUT_CHARS) {
                    size_t c = std::min(b.cur_col, b.active_line_buf.size());
                    b.active_line_buf.insert(c, 1, ch);
                    b.cur_col = c + 1;
                    b.active_line_dirty = 1;
                    b.file_modified = 1;
                }
            } else {
                size_t c = b.cur_col;
                if (c < MAX_INPUT_CHARS) {
                    if (c >= b.active_line_buf.size()) {
                        b.active_line_buf.push_back(ch);
                    } else {
                        b.active_line_buf[c] = ch;
                    }
                    b.cur_col = c + 1;
                    b.active_line_dirty = 1;
                    b.file_modified = 1;
                }
            }
        }
    }

    pack_line(b.cur_row);
    b.target_vis_col = calc_visual_col();
    render_all_lines();
}

void do_move_block() {
    if (g_block.block_mode == BLOCK_OFF) return;
    if (g_block.block_mode == BLOCK_SELECTING) {
        solidify_block();
        if (g_block.block_mode == BLOCK_OFF) return;
    }
    if (is_cursor_in_block()) return;

    auto& b = get_buffer();
    size_t orig_cr = b.cur_row;
    size_t orig_cc = b.cur_col;
    pack_line(orig_cr);

    size_t sr = g_block.norm_start_row;
    size_t sc = g_block.norm_start_col;
    size_t er = g_block.norm_end_row;
    size_t ec = g_block.norm_end_col;

    std::string extracted;
    for (size_t r = sr; r <= er; ++r) {
        std::string line = get_line_text(r);
        size_t c_start = (r == sr) ? std::min(sc, line.size()) : 0;
        size_t c_end = (r == er) ? std::min(ec, line.size()) : line.size();
        if (c_end > c_start) {
            extracted.append(line, c_start, c_end - c_start);
        }
        if (r < er) {
            extracted.push_back('\n');
        }
    }

    if (extracted.empty()) return;

    size_t target_row = orig_cr;
    size_t target_col = orig_cc;
    if (orig_cr > er || (orig_cr == er && orig_cc >= ec)) {
        if (orig_cr == er) {
            if (sr == er) {
                target_col = orig_cc - (ec - sc);
            } else {
                target_row = sr;
                target_col = sc + (orig_cc - ec);
            }
        } else {
            target_row = orig_cr - (er - sr);
        }
    }

    do_delete_block();

    size_t tot = get_total_lines();
    if (target_row >= tot) {
        target_row = (tot > 0) ? tot - 1 : 0;
    }
    b.cur_row = target_row;
    unpack_line(target_row);

    if (target_col > b.active_line_buf.size()) {
        target_col = b.active_line_buf.size();
    }
    b.cur_col = target_col;

    size_t new_sr = target_row;
    size_t new_sc = target_col;

    for (char ch : extracted) {
        if (ch == '\n') {
            size_t row = b.cur_row;
            size_t col = b.cur_col;
            pack_line(row);
            std::string line = get_line_text(row);
            size_t cl = std::min(col, line.size());
            std::string left = line.substr(0, cl);
            std::string right = line.substr(cl);
            if (insert_line_at(row + 1, right) == 0) {
                set_line_text(row, left);
                b.cur_row = row + 1;
                b.cur_col = 0;
                b.file_modified = 1;
                unpack_line(row + 1);
            }
        } else {
            if (b.insert_mode != 0) {
                if (b.active_line_buf.size() < MAX_INPUT_CHARS) {
                    size_t c = std::min(b.cur_col, b.active_line_buf.size());
                    b.active_line_buf.insert(c, 1, ch);
                    b.cur_col = c + 1;
                    b.active_line_dirty = 1;
                    b.file_modified = 1;
                }
            } else {
                size_t c = b.cur_col;
                if (c < MAX_INPUT_CHARS) {
                    if (c >= b.active_line_buf.size()) {
                        b.active_line_buf.push_back(ch);
                    } else {
                        b.active_line_buf[c] = ch;
                    }
                    b.cur_col = c + 1;
                    b.active_line_dirty = 1;
                    b.file_modified = 1;
                }
            }
        }
    }

    size_t end_r = b.cur_row;
    size_t end_c = b.cur_col;
    pack_line(end_r);
    set_block_bounds(BLOCK_SOLIDIFIED, new_sr, new_sc, end_r, end_c);

    // Bug 2.13.6 fix: Position cursor at insertion start
    b.cur_row = new_sr;
    b.cur_col = new_sc;
    unpack_line(b.cur_row);
    b.target_vis_col = calc_visual_col();
    render_all_lines();
}

void do_block_menu_popup() {
    if (g_block.block_mode == BLOCK_OFF) return;

    size_t sr = g_block.norm_start_row;
    size_t sc = g_block.norm_start_col;
    size_t er = g_block.norm_end_row;
    size_t ec = g_block.norm_end_col;
    BlockMode mode = g_block.block_mode;

    int active_rows = 24, active_cols = 80;
    hal_console_get_size(active_rows, active_cols);

    int width = 50;
    int height = 7;
    int top = (active_rows > height) ? ((active_rows - height) / 2) + 1 : 1;
    int left = (active_cols > width) ? ((active_cols - width) / 2) + 1 : 1;

    modal_draw_frame(top, left, width, height, "Block Operations");

    const char* prefix = (mode == BLOCK_SOLIDIFIED) ? "Marked Block:"
                                                    : "Selection:";
    std::string line4;
    if (sr == er) {
        size_t chars = (ec >= sc) ? ec - sc : 0;
        line4 = "  " + std::string(prefix) + " " + std::to_string(chars) +
                (chars == 1 ? " char" : " chars");
    } else {
        size_t lines = (er - sr) + 1;
        line4 = "  " + std::string(prefix) + " " + std::to_string(lines) +
                (lines == 1 ? " line" : " lines");
    }

    const char* line5 = (mode == BLOCK_SOLIDIFIED)
        ? "  [^C]=Copy Block  [^X]=Move  [^D]=Del"
        : "  [Enter]=Lock/Set  [^X]=Move  [^D]=Del";
    const char* line6 = "  [^S]=Save  [^B]=Clear  [ESC]=Close";

    modal_draw_row_left(top + 3, left, width, line4);
    modal_draw_row_left(top + 4, left, width, line5);
    modal_draw_row_left(top + 5, left, width, line6);
    hal_console_set_cursor_vis(false);
    hal_console_flush();

    while (true) {
        int k = hal_keyboard_wait_key();
        if (k == KEY_ESC) {
            hal_console_set_cursor_vis(true);
            render_all_lines();
            return;
        }
        if (k == KEY_ENTER && mode == BLOCK_SELECTING) {
            hal_console_set_cursor_vis(true);
            solidify_block();
            render_all_lines();
            return;
        }
        if (k == KEY_CTRL_B || k == 'b' || k == 'B') {
            hal_console_set_cursor_vis(true);
            cancel_block();
            render_all_lines();
            return;
        }
        if (k == KEY_CTRL_C || k == 'c' || k == 'C') {
            hal_console_set_cursor_vis(true);
            if (mode == BLOCK_SELECTING) solidify_block();
            if (g_block.block_mode != BLOCK_OFF) {
                do_copy_block();
            } else {
                render_all_lines();
            }
            return;
        }
        if (k == KEY_CTRL_X || k == 'x' || k == 'X' || k == 'm' || k == 'M') {
            hal_console_set_cursor_vis(true);
            if (mode == BLOCK_SELECTING) solidify_block();
            if (g_block.block_mode != BLOCK_OFF) {
                do_move_block();
            } else {
                render_all_lines();
            }
            return;
        }
        if (k == KEY_CTRL_D || k == KEY_DEL || k == 'd' || k == 'D') {
            hal_console_set_cursor_vis(true);
            do_delete_block();
            return;
        }
        if (k == KEY_CTRL_S || k == 's' || k == 'S') {
            hal_console_set_cursor_vis(true);
            if (mode == BLOCK_SELECTING) solidify_block();
            if (g_block.block_mode != BLOCK_OFF) {
                auto fname = ui_browser_save_block_dialog();
                if (fname) {
                    auto& b = get_buffer();
                    pack_line(b.cur_row);
                    size_t bsr = g_block.norm_start_row;
                    size_t ber = g_block.norm_end_row;
                    if (file_save_block(*fname, bsr, ber,
                                        b.file_format) == 0) {
                        render_all_lines();
                        modal_notify_status("Save Complete",
                                            "Block saved to disk.");
                    }
                }
            }
            render_all_lines();
            return;
        }
        if (k == KEY_CTRL_O || k == 'r' || k == 'R') {
            hal_console_set_cursor_vis(true);
            auto fname = ui_browser_insert_dialog();
            if (fname) {
                cancel_block();
                auto& b = get_buffer();
                pack_line(b.cur_row);
                file_insert(*fname);
            }
            render_all_lines();
            return;
        }
    }
}

} // namespace se
