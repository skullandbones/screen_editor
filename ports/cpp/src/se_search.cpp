// se_search.cpp - Search and Replace engine implementation
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_search.hpp"
#include "../include/se_buffer.hpp"
#include "../include/se_block.hpp"
#include "../include/se_hal.hpp"
#include "../include/se_ui_modal.hpp"
#include "../include/se_ui_render.hpp"
#include <algorithm>
#include <optional>
#include <cctype>

namespace se {

static std::string g_search_query;
static std::string g_replace_str;
static bool g_case_sensitive = true;
static bool g_had_previous_match = false;

std::string get_search_query() {
    return g_search_query;
}

void set_search_query(const std::string& q) {
    g_search_query = q;
}

static int find_subslice(std::string_view haystack, std::string_view needle,
                         size_t start_idx, bool case_sensitive) {
    if (needle.empty() || start_idx + needle.size() > haystack.size()) {
        return -1;
    }
    size_t end_limit = haystack.size() - needle.size();
    for (size_t i = start_idx; i <= end_limit; ++i) {
        bool matched = true;
        for (size_t j = 0; j < needle.size(); ++j) {
            char h = haystack[i + j];
            char n = needle[j];
            if (!case_sensitive) {
                h = static_cast<char>(
                    std::tolower(static_cast<unsigned char>(h)));
                n = static_cast<char>(
                    std::tolower(static_cast<unsigned char>(n)));
            }
            if (h != n) {
                matched = false;
                break;
            }
        }
        if (matched) return static_cast<int>(i);
    }
    return -1;
}

bool find_next_bounded(size_t start_row, size_t start_col,
                       size_t stop_row, size_t stop_col,
                       const std::string& query,
                       size_t& out_row, size_t& out_col) {
    if (query.empty()) return false;
    auto& b = get_buffer();
    pack_line(b.cur_row);
    size_t tot = get_total_lines();
    if (tot == 0) return false;

    for (size_t r = start_row; r < tot; ++r) {
        std::string line = get_line_text(r);
        size_t c_start = (r == start_row) ? start_col : 0;
        int col = find_subslice(line, query, c_start, g_case_sensitive);
        if (col >= 0) {
            out_row = r;
            out_col = static_cast<size_t>(col);
            return true;
        }
    }

    size_t end_r = std::min(stop_row, tot - 1);
    for (size_t r = 0; r <= end_r; ++r) {
        std::string line = get_line_text(r);
        int col = find_subslice(line, query, 0, g_case_sensitive);
        if (col >= 0) {
            if (r < stop_row || static_cast<size_t>(col) < stop_col) {
                out_row = r;
                out_col = static_cast<size_t>(col);
                return true;
            }
        }
    }
    return false;
}

bool find_prev_bounded(size_t start_row, size_t start_col,
                       size_t stop_row, size_t stop_col,
                       const std::string& query,
                       size_t& out_row, size_t& out_col) {
    if (query.empty()) return false;
    auto& b = get_buffer();
    pack_line(b.cur_row);
    size_t tot = get_total_lines();
    if (tot == 0) return false;

    if (start_row < tot) {
        for (int r = static_cast<int>(start_row); r >= 0; --r) {
            std::string line = get_line_text(static_cast<size_t>(r));
            int last_col = -1;
            size_t c = 0;
            size_t max_col = (static_cast<size_t>(r) == start_row) ?
                start_col : line.size();
            while (c <= max_col && c < line.size()) {
                int found = find_subslice(line, query, c, g_case_sensitive);
                if (found < 0 || static_cast<size_t>(found) > max_col) break;
                last_col = found;
                c = static_cast<size_t>(found) + 1;
            }
            if (last_col >= 0) {
                out_row = static_cast<size_t>(r);
                out_col = static_cast<size_t>(last_col);
                return true;
            }
        }
    }

    for (int r = static_cast<int>(tot) - 1;
         r >= static_cast<int>(stop_row); --r) {
        std::string line = get_line_text(static_cast<size_t>(r));
        int last_col = -1;
        size_t c = 0;
        while (c < line.size()) {
            int found = find_subslice(line, query, c, g_case_sensitive);
            if (found < 0) break;
            if (static_cast<size_t>(r) > stop_row ||
                static_cast<size_t>(found) > stop_col) {
                last_col = found;
            }
            c = static_cast<size_t>(found) + 1;
        }
        if (last_col >= 0) {
            out_row = static_cast<size_t>(r);
            out_col = static_cast<size_t>(last_col);
            return true;
        }
    }
    return false;
}

static void jump_and_highlight_match(size_t m_row, size_t m_col, size_t qlen) {
    int active_rows = 24, active_cols = 80, active_text_rows = 23;
    get_active_dims_with_text(active_rows, active_cols, active_text_rows);
    size_t t_rows = static_cast<size_t>(active_text_rows);

    auto& b = get_buffer();
    b.cur_row = m_row;
    b.cur_col = m_col + qlen;
    if (b.cur_row < b.view_top_row || b.cur_row >= b.view_top_row + t_rows) {
        size_t half = t_rows / 2;
        b.view_top_row = (b.cur_row > half) ? b.cur_row - half : 0;
    }
    unpack_line(m_row);
    set_block_bounds(BLOCK_SOLIDIFIED, m_row, m_col, m_row, m_col + qlen);
    b.target_vis_col = calc_visual_col();
}

static std::optional<std::string> prompt_search_box(
    bool is_rep, const std::string& initial) {
    int active_rows = 24, active_cols = 80;
    hal_console_get_size(active_rows, active_cols);
    int width = 50;
    int height = 7;
    int flen = is_rep ? 29 : 28;
    int top = (active_rows > height) ? ((active_rows - height) / 2) + 1 : 1;
    int left = (active_cols > width) ? ((active_cols - width) / 2) + 1 : 1;
    int col = left + (is_rep ? 17 : 14);

    hal_console_set_cursor_vis(false);
    modal_draw_frame(top, left, width, height,
                     is_rep ? "Replace Text" : "Find Text");

    const char* find_sens_str = "Search Pattern: [Case Sensitive  ]";
    const char* find_insens_str = "Search Pattern: [Case Insensitive]";
    const char* rep_desc = "Enter replacement text to substitute for match";

    const char* pat_str = is_rep ? rep_desc :
        (g_case_sensitive ? find_sens_str : find_insens_str);
    modal_draw_row_centered(top + 3, left, width, pat_str);

    std::string buf = initial;
    if (buf.size() > 63) buf.resize(63);
    size_t cursor_pos = buf.size();

    size_t init_off = (cursor_pos >= static_cast<size_t>(flen))
                          ? (cursor_pos - flen + 1) : 0;
    std::string field_str;
    field_str.reserve(flen);
    for (int i = 0; i < flen; ++i) {
        size_t idx = init_off + i;
        if (idx < buf.size()) {
            field_str.push_back(buf[idx]);
        } else {
            field_str.push_back(' ');
        }
    }

    hal_console_locate(top + 4, left);
    if (is_rep) {
        hal_console_puts("|  Replace with: [" + field_str + "] |");
    } else {
        hal_console_puts("|      Find: [" + field_str + "]      |");
    }

    const char* rep_keys = "[Enter]=Replace [Tab]=Toggle Case [ESC]=Cancel";
    const char* find_keys = "[Enter]=Find  [Tab]=Toggle Case   [ESC]=Cancel";
    modal_draw_row_centered(top + 5, left, width,
                            is_rep ? rep_keys : find_keys);

    int vis_pos = static_cast<int>(cursor_pos - init_off);
    hal_console_locate(top + 4, col + vis_pos);
    hal_console_set_cursor_vis(true);
    hal_console_flush();

    while (true) {
        int k = hal_keyboard_wait_key();
        if (k == KEY_ESC) {
            hal_console_set_cursor_vis(false);
            render_all_lines();
            return std::nullopt;
        }
        if (k == KEY_ENTER) {
            hal_console_set_cursor_vis(false);
            return buf;
        }
        if (k == KEY_TAB) {
            g_case_sensitive = !g_case_sensitive;
            if (!is_rep) {
                modal_draw_row_centered(
                    top + 3, left, width,
                    g_case_sensitive ? find_sens_str : find_insens_str);
                modal_draw_row_centered(
                    top + 5, left, width, find_keys);
            }
        } else if (k == KEY_LEFT) {
            if (cursor_pos > 0) cursor_pos--;
        } else if (k == KEY_RIGHT) {
            if (cursor_pos < buf.size()) cursor_pos++;
        } else if (k == KEY_HOME || k == KEY_CTRL_A) {
            cursor_pos = 0;
        } else if (k == KEY_END || k == KEY_CTRL_E) {
            cursor_pos = buf.size();
        } else if (k == KEY_BS || k == KEY_BS_ALT || k == 8 || k == 127) {
            if (cursor_pos > 0) {
                buf.erase(cursor_pos - 1, 1);
                cursor_pos--;
            }
        } else if (k == KEY_DEL) {
            if (cursor_pos < buf.size()) {
                buf.erase(cursor_pos, 1);
            }
        } else if (k >= 32 && k <= 126 && buf.size() < 63) {
            buf.insert(cursor_pos, 1, static_cast<char>(k));
            cursor_pos++;
        }

        init_off = (cursor_pos >= static_cast<size_t>(flen))
                       ? (cursor_pos - flen + 1) : 0;
        hal_console_locate(top + 4, col);
        for (int i = 0; i < flen; ++i) {
            size_t idx = init_off + i;
            if (idx < buf.size()) {
                hal_console_putc(buf[idx]);
            } else {
                hal_console_putc(' ');
            }
        }
        vis_pos = static_cast<int>(cursor_pos - init_off);
        hal_console_locate(top + 4, col + vis_pos);
        hal_console_set_cursor_vis(true);
        hal_console_flush();
    }
}

bool do_ctrl_f_find() {
    std::string prefill = get_selected_text().value_or("");
    if (prefill.size() > 28) prefill.resize(28);

    auto entered = prompt_search_box(false, prefill);
    if (!entered) return false;

    std::string query;
    if (entered->empty()) {
        query = g_search_query;
    } else {
        g_search_query = *entered;
        g_had_previous_match = false;
        query = *entered;
    }

    if (query.empty()) {
        render_all_lines();
        return false;
    }

    auto& b = get_buffer();
    size_t cr = b.cur_row;
    size_t cc = b.cur_col;
    size_t mr = 0, mc = 0;
    if (find_next_bounded(cr, cc, cr, cc, query, mr, mc)) {
        g_had_previous_match = true;
        jump_and_highlight_match(mr, mc, query.size());
        render_all_lines();
        return true;
    } else if (g_had_previous_match) {
        modal_alert("Search Completed", "Search completed.", "");
        return false;
    } else {
        cancel_block();
        render_all_lines();
        modal_alert("Pattern Not Found", "Pattern not found.", "");
        return false;
    }
}

void do_ctrl_n_next() {
    if (g_search_query.empty()) {
        do_ctrl_f_find();
        return;
    }

    auto& b = get_buffer();
    size_t start_col = b.cur_col + 1;
    size_t stop_row = b.cur_row;
    size_t stop_col = b.cur_col;

    size_t sr = 0, sc = 0, er = 0, ec = 0;
    if (get_block_mode() == BLOCK_SOLIDIFIED) {
        get_norm_bounds(sr, sc, er, ec);
        if (b.cur_row == sr) {
            stop_row = sr;
            stop_col = sc;
            start_col = sc + 1;
        }
    }

    size_t mr = 0, mc = 0;
    if (find_next_bounded(b.cur_row, start_col, stop_row, stop_col,
                          g_search_query, mr, mc)) {
        g_had_previous_match = true;
        jump_and_highlight_match(mr, mc, g_search_query.size());
        render_all_lines();
    } else if (g_had_previous_match) {
        modal_alert("Search Completed", "Search completed.", "");
    } else {
        cancel_block();
        render_all_lines();
        modal_alert("Pattern Not Found", "Pattern not found.", "");
    }
}

void do_ctrl_p_prev() {
    if (g_search_query.empty()) {
        do_ctrl_f_find();
        return;
    }

    auto& b = get_buffer();
    size_t start_row = b.cur_row;
    int start_col = static_cast<int>(b.cur_col) - 1;
    size_t stop_row = b.cur_row;
    size_t stop_col = b.cur_col;

    size_t sr = 0, sc = 0, er = 0, ec = 0;
    if (get_block_mode() == BLOCK_SOLIDIFIED) {
        get_norm_bounds(sr, sc, er, ec);
        if (b.cur_row == sr) {
            stop_row = sr;
            stop_col = sc;
            start_col = static_cast<int>(sc) - 1;
        }
    }

    size_t tot = get_total_lines();
    if (start_col < 0) {
        if (start_row > 0) {
            start_row--;
        } else {
            start_row = (tot > 0) ? tot - 1 : 0;
        }
        start_col = 9999;
    }

    size_t mr = 0, mc = 0;
    if (find_prev_bounded(start_row, static_cast<size_t>(start_col),
                          stop_row, stop_col, g_search_query, mr, mc)) {
        g_had_previous_match = true;
        jump_and_highlight_match(mr, mc, g_search_query.size());
        render_all_lines();
    } else if (g_had_previous_match) {
        modal_alert("Search Completed", "Search completed.", "");
    } else {
        cancel_block();
        render_all_lines();
        modal_alert("Pattern Not Found", "Pattern not found.", "");
    }
}

void do_ctrl_r_replace() {
    if (!do_ctrl_f_find()) return;

    auto r_buf = prompt_search_box(true, "");
    if (!r_buf) return;

    g_replace_str = *r_buf;
    std::string q_buf = g_search_query;
    size_t qlen = q_buf.size();
    size_t rlen = g_replace_str.size();
    bool replace_all = false;
    size_t replace_count = 0;
    bool forward = true;

    auto& b = get_buffer();
    size_t cur_r = b.cur_row;
    size_t cur_c = (b.cur_col >= qlen) ? b.cur_col - qlen : 0;
    if (get_block_mode() == BLOCK_SOLIDIFIED) {
        size_t sr, sc, er, ec;
        get_norm_bounds(sr, sc, er, ec);
        cur_r = sr;
        cur_c = sc;
    }

    size_t orig_start_r = cur_r;
    size_t orig_start_c = cur_c;

    while (true) {
        size_t mr = 0, mc = 0;
        bool have_match = false;
        if (forward) {
            have_match = find_next_bounded(cur_r, cur_c, orig_start_r,
                                           orig_start_c, q_buf, mr, mc);
        } else {
            have_match = find_prev_bounded(cur_r, cur_c, orig_start_r,
                                           orig_start_c, q_buf, mr, mc);
        }
        if (!have_match) break;

        jump_and_highlight_match(mr, mc, qlen);
        render_all_lines();

        bool do_rep = true;
        if (!replace_all) {
            int active_rows = 24, active_cols = 80;
            hal_console_get_size(active_rows, active_cols);
            int width = 50, height = 7;
            int top = (active_rows > height) ?
                ((active_rows - height) / 2) + 1 : 1;
            int left = (active_cols > width) ?
                ((active_cols - width) / 2) + 1 : 1;

            hal_console_set_cursor_vis(false);
            modal_draw_frame(top, left, width, height, "Replace Confirmation");
            modal_draw_row_centered(top + 3, left, width, "Pattern matched");
            modal_draw_row_centered(top + 4, left, width,
                                    "Replace this occurrence?");
            modal_draw_row_centered(
                top + 5, left, width,
                "[Y]es  [N]o  [A]ll  [R]everse   [ESC]=Cancel");
            hal_console_locate(top + 4, left + 36);
            hal_console_set_cursor_vis(true);
            hal_console_flush();

            while (true) {
                int k = hal_keyboard_wait_key();
                if (k == 'y' || k == 'Y' || k == KEY_ENTER) {
                    do_rep = true;
                    break;
                } else if (k == 'n' || k == 'N') {
                    do_rep = false;
                    break;
                } else if (k == 'a' || k == 'A') {
                    replace_all = true;
                    do_rep = true;
                    forward = true;
                    break;
                } else if (k == 'r' || k == 'R' || k == 'p' || k == 'P') {
                    forward = !forward;
                    cur_r = mr;
                    cur_c = forward ? mc + 1 : (mc > 0 ? mc - 1 : 0);
                    do_rep = false;
                    break;
                } else if (k == KEY_ESC || k == 'q' || k == 'Q') {
                    cancel_block();
                    render_all_lines();
                    std::string msg = "Replace done: " +
                        std::to_string(replace_count) + " replacement(s).";
                    modal_alert("Replace Done", msg, "");
                    return;
                }
            }
        }

        if (do_rep) {
            std::string line = get_line_text(mr);
            if (mc + qlen <= line.size()) {
                std::string new_line = line.substr(0, mc) + g_replace_str +
                                       line.substr(mc + qlen);
                set_line_text(mr, new_line);
                b.file_modified = 1;
                replace_count++;
                pack_line(mr);
                cur_r = mr;
                cur_c = forward ? mc + rlen : (mc > 0 ? mc - 1 : 0);
            } else {
                cur_r = mr;
                cur_c = forward ? mc + 1 : (mc > 0 ? mc - 1 : 0);
            }
        } else {
            cur_r = mr;
            cur_c = forward ? mc + 1 : (mc > 0 ? mc - 1 : 0);
        }

        if (replace_count > 10000) break;
    }

    cancel_block();
    render_all_lines();
    std::string msg = "Replace done: " + std::to_string(replace_count) +
                      " replacement(s).";
    modal_alert("Replace Done", msg, "");
}

} // namespace se
