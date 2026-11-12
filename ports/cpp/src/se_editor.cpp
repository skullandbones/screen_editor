// se_editor.cpp - Core editor navigation, text mutation, and key dispatch
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "se_editor.hpp"
#include "se_beautify.hpp"
#include "se_block.hpp"
#include "se_buffer.hpp"
#include "se_config.hpp"
#include "se_fileio.hpp"
#include "se_hal.hpp"
#include "se_plugin_mgr.hpp"
#include "se_search.hpp"
#include "se_ui_browser.hpp"
#include "se_ui_modal.hpp"
#include "se_ui_render.hpp"
#include <algorithm>
#include <string>

namespace se {

void editor_sync_geometry() {
    int rows = 24;
    int cols = 80;
    hal_console_get_size(rows, cols);
    int r = (rows >= 10) ? rows : ROWS_24;
    int c = (cols >= 40) ? cols : COLS_80;
    set_active_dims(r, c);
}

void constrain_cursor_viewport() {
    int rows = 24;
    int cols = 80;
    int text_rows = 22;
    get_active_dims_with_text(rows, cols, text_rows);
    size_t t_rows = static_cast<size_t>(std::max(1, text_rows));

    auto& b = get_buffer();
    size_t tot = b.lines.size();
    if (tot == 0) {
        return;
    }

    bool changed = false;
    if (b.cur_row >= tot) {
        b.cur_row = tot - 1;
        changed = true;
    }
    if (b.cur_row < b.view_top_row) {
        b.cur_row = std::min(b.view_top_row, tot - 1);
        changed = true;
    } else if (b.cur_row >= b.view_top_row + t_rows) {
        b.cur_row = std::min(b.view_top_row + t_rows - 1, tot - 1);
        changed = true;
    }

    if (changed) {
        unpack_line(b.cur_row);
        adjust_col_to_target();
    }
    update_horizontal_pan(cols);
}

void editor_apply_winch() {
    const auto& cfg = get_config();
    int nr = 24;
    int nc = 80;
    hal_console_get_native_size(nr, nc);

    if (cfg.screen_mode == MODE_NATIVE) {
        int r = (nr >= ROWS_24) ? nr : ROWS_24;
        int c = (nc >= COLS_80) ? nc : COLS_80;
        set_active_dims(r, c);
    } else if (cfg.screen_mode == MODE_120X40) {
        set_active_dims(ROWS_40, COLS_120);
    } else {
        set_active_dims(ROWS_24, COLS_80);
    }
    constrain_cursor_viewport();
}

void editor_jump_to_line(int target) {
    if (target <= 0) {
        return;
    }
    auto& b = get_buffer();
    pack_line(b.cur_row);

    int rows = 24;
    int cols = 80;
    int text_rows = 22;
    get_active_dims_with_text(rows, cols, text_rows);
    size_t t_rows = static_cast<size_t>(std::max(1, text_rows));

    size_t tot = std::max<size_t>(1, b.lines.size());
    size_t clamped = std::min<size_t>(static_cast<size_t>(target), tot);
    size_t new_row = clamped - 1;
    b.cur_row = new_row;
    b.cur_col = 0;
    b.target_vis_col = 0;
    b.view_left_col = 0;

    if (b.cur_row < b.view_top_row || b.cur_row >= b.view_top_row + t_rows) {
        size_t half = t_rows / 2;
        b.view_top_row = (b.cur_row > half) ? b.cur_row - half : 0;
    }
    unpack_line(new_row);
    update_horizontal_pan(cols);
}

void editor_init() {
    editor_apply_winch();
    set_is_splash_screen(1);
    set_exit_flag(0);
    set_block_bounds(BLOCK_OFF, 0, 0, 0, 0);
}

void move_up() {
    auto& b = get_buffer();
    if (b.cur_row == 0) {
        render_status_bar();
        locate_cursor();
        return;
    }
    pack_line(b.cur_row);
    size_t new_row = b.cur_row - 1;
    bool scrolled = false;
    b.cur_row = new_row;
    if (new_row < b.view_top_row) {
        b.view_top_row = new_row;
        scrolled = true;
    }
    unpack_line(new_row);
    adjust_col_to_target();
    update_selecting_block_cursor();

    int rows = 24;
    int cols = 80;
    get_active_dims(rows, cols);
    bool panned = (update_horizontal_pan(cols) != 0);

    if (scrolled || panned || get_block_mode() == BLOCK_SELECTING) {
        render_all_lines();
    } else {
        render_status_bar();
        locate_cursor();
    }
}

void move_down() {
    auto& b = get_buffer();
    size_t tot = get_total_lines();
    if (b.cur_row + 1 >= tot) {
        render_status_bar();
        locate_cursor();
        return;
    }
    pack_line(b.cur_row);
    size_t new_row = b.cur_row + 1;

    int rows = 24;
    int cols = 80;
    int text_rows = 22;
    get_active_dims_with_text(rows, cols, text_rows);
    size_t t_rows = static_cast<size_t>(text_rows);
    bool scrolled = false;

    b.cur_row = new_row;
    if (new_row >= b.view_top_row + t_rows) {
        b.view_top_row = new_row + 1 - t_rows;
        scrolled = true;
    }
    unpack_line(new_row);
    adjust_col_to_target();
    update_selecting_block_cursor();

    bool panned = (update_horizontal_pan(cols) != 0);
    if (scrolled || panned || get_block_mode() == BLOCK_SELECTING) {
        render_all_lines();
    } else {
        render_status_bar();
        locate_cursor();
    }
}

void move_left() {
    auto& b = get_buffer();
    int rows = 24;
    int cols = 80;
    get_active_dims(rows, cols);

    if (b.cur_col > 0) {
        b.cur_col--;
        b.target_vis_col = calc_visual_col();
        update_selecting_block_cursor();
        if (update_horizontal_pan(cols) != 0 ||
            get_block_mode() == BLOCK_SELECTING) {
            render_all_lines();
        } else {
            render_status_bar();
            locate_cursor();
        }
    } else if (b.cur_row > 0) {
        pack_line(b.cur_row);
        size_t new_row = b.cur_row - 1;
        bool scrolled = false;
        b.cur_row = new_row;
        if (new_row < b.view_top_row) {
            b.view_top_row = new_row;
            scrolled = true;
        }
        unpack_line(new_row);
        b.cur_col = b.active_line_buf.size();
        b.target_vis_col = calc_visual_col();
        update_selecting_block_cursor();
        if (update_horizontal_pan(cols) != 0 || scrolled ||
            get_block_mode() == BLOCK_SELECTING) {
            render_all_lines();
        } else {
            render_status_bar();
            locate_cursor();
        }
    } else {
        render_status_bar();
        locate_cursor();
    }
}

void move_right() {
    auto& b = get_buffer();
    size_t line_len = get_line_len(b.cur_row);
    size_t tot = get_total_lines();
    int rows = 24;
    int cols = 80;
    get_active_dims(rows, cols);

    if (b.cur_col < line_len) {
        b.cur_col++;
        b.target_vis_col = calc_visual_col();
        update_selecting_block_cursor();
        if (update_horizontal_pan(cols) != 0 ||
            get_block_mode() == BLOCK_SELECTING) {
            render_all_lines();
        } else {
            render_status_bar();
            locate_cursor();
        }
    } else if (b.cur_row + 1 < tot) {
        pack_line(b.cur_row);
        size_t new_row = b.cur_row + 1;
        int r = 24;
        int c = 80;
        int text_rows = 22;
        get_active_dims_with_text(r, c, text_rows);
        size_t t_rows = static_cast<size_t>(text_rows);
        bool scrolled = false;

        b.cur_row = new_row;
        b.cur_col = 0;
        b.target_vis_col = 0;
        if (new_row >= b.view_top_row + t_rows) {
            b.view_top_row = new_row + 1 - t_rows;
            scrolled = true;
        }
        unpack_line(new_row);
        update_selecting_block_cursor();
        if (update_horizontal_pan(cols) != 0 || scrolled ||
            get_block_mode() == BLOCK_SELECTING) {
            render_all_lines();
        } else {
            render_status_bar();
            locate_cursor();
        }
    } else {
        render_status_bar();
        locate_cursor();
    }
}

void page_up() {
    auto& b = get_buffer();
    if (b.cur_row == 0) {
        render_all_lines();
        return;
    }
    pack_line(b.cur_row);
    int r = 24;
    int cols = 80;
    int text_rows = 22;
    get_active_dims_with_text(r, cols, text_rows);
    size_t step = (text_rows > 1) ? static_cast<size_t>(text_rows - 1) : 1;

    size_t new_row = (b.cur_row > step) ? b.cur_row - step : 0;
    b.cur_row = new_row;
    b.view_top_row = (b.view_top_row > step) ? b.view_top_row - step : 0;
    if (b.cur_row < b.view_top_row) {
        b.view_top_row = b.cur_row;
    }
    unpack_line(new_row);
    adjust_col_to_target();
    update_selecting_block_cursor();
    update_horizontal_pan(cols);
    render_all_lines();
}

void page_down() {
    auto& b = get_buffer();
    size_t tot = get_total_lines();
    if (b.cur_row + 1 >= tot) {
        render_all_lines();
        return;
    }
    pack_line(b.cur_row);
    int r = 24;
    int cols = 80;
    int text_rows = 22;
    get_active_dims_with_text(r, cols, text_rows);
    size_t t_rows = static_cast<size_t>(text_rows);
    size_t step = (t_rows > 1) ? t_rows - 1 : 1;

    size_t new_row = std::min(b.cur_row + step, tot - 1);
    b.cur_row = new_row;
    b.view_top_row += step;
    if (b.view_top_row + t_rows > tot) {
        b.view_top_row = (tot > t_rows) ? tot - t_rows : 0;
    }
    if (b.cur_row >= b.view_top_row + t_rows) {
        b.view_top_row = b.cur_row + 1 - t_rows;
    }
    unpack_line(new_row);
    adjust_col_to_target();
    update_selecting_block_cursor();
    update_horizontal_pan(cols);
    render_all_lines();
}

void do_ctrl_a_home() {
    auto& b = get_buffer();
    b.cur_col = 0;
    b.target_vis_col = 0;
    update_selecting_block_cursor();
    int rows = 24;
    int cols = 80;
    get_active_dims(rows, cols);
    if (update_horizontal_pan(cols) != 0 ||
        get_block_mode() == BLOCK_SELECTING) {
        render_all_lines();
    } else {
        render_status_bar();
        locate_cursor();
    }
}

void do_ctrl_e_end() {
    auto& b = get_buffer();
    b.cur_col = b.active_line_buf.size();
    b.target_vis_col = calc_visual_col();
    update_selecting_block_cursor();
    int rows = 24;
    int cols = 80;
    get_active_dims(rows, cols);
    if (update_horizontal_pan(cols) != 0 ||
        get_block_mode() == BLOCK_SELECTING) {
        render_all_lines();
    } else {
        render_status_bar();
        locate_cursor();
    }
}

void do_ctrl_t_top() {
    auto& b = get_buffer();
    pack_line(b.cur_row);
    b.cur_row = 0;
    b.cur_col = 0;
    b.target_vis_col = 0;
    b.view_top_row = 0;
    b.view_left_col = 0;
    unpack_line(0);
    update_selecting_block_cursor();
    render_all_lines();
}

void do_ctrl_g_bottom() {
    auto& b = get_buffer();
    pack_line(b.cur_row);
    int r = 24;
    int cols = 80;
    int text_rows = 22;
    get_active_dims_with_text(r, cols, text_rows);
    size_t t_rows = static_cast<size_t>(text_rows);
    size_t tot = b.lines.size();
    size_t new_row = (tot > 0) ? tot - 1 : 0;
    b.cur_row = new_row;
    b.cur_col = 0;
    b.target_vis_col = 0;
    b.view_left_col = 0;
    b.view_top_row = (tot > t_rows) ? tot - t_rows : 0;
    unpack_line(new_row);
    update_selecting_block_cursor();
    render_all_lines();
}

void insert_char(char c) {
    auto& b = get_buffer();
    size_t row = b.cur_row;
    if (b.insert_mode != 0) {
        if (b.active_line_buf.size() >= MAX_INPUT_CHARS) {
            return;
        }
        size_t col = std::min(b.cur_col, b.active_line_buf.size());
        b.active_line_buf.insert(col, 1, c);
        b.cur_col = col + 1;
    } else {
        size_t col = b.cur_col;
        if (col >= MAX_INPUT_CHARS) {
            return;
        }
        if (col == b.active_line_buf.size()) {
            b.active_line_buf.push_back(c);
        } else if (col < b.active_line_buf.size()) {
            b.active_line_buf[col] = c;
        }
        b.cur_col = col + 1;
    }
    b.active_line_dirty = 1;
    b.file_modified = 1;
    b.target_vis_col = calc_visual_col();

    int rows = 24;
    int cols = 80;
    get_active_dims(rows, cols);
    if (update_horizontal_pan(cols) != 0) {
        render_all_lines();
    } else {
        render_line(row);
        render_status_bar();
        locate_cursor();
    }
}

void do_enter_split() {
    const auto& cfg = get_config();
    auto& b = get_buffer();
    size_t cr = b.cur_row;
    size_t cc = b.cur_col;
    std::string line = b.active_line_buf;

    std::string indent;
    if (cfg.auto_indent != 0) {
        size_t limit = std::min(cc, line.size());
        for (size_t i = 0; i < limit; ++i) {
            char ch = line[i];
            if (ch == ' ' || ch == '\t') {
                indent.push_back(ch);
            } else {
                break;
            }
        }
    }

    std::string tail;
    if (cc < line.size()) {
        tail = line.substr(cc);
    }
    std::string next_line = indent;
    size_t avail = (MAX_LINE_CHARS > next_line.size()) ?
                   MAX_LINE_CHARS - next_line.size() : 0;
    next_line += tail.substr(0, std::min(avail, tail.size()));

    size_t col = std::min(cc, b.active_line_buf.size());
    b.active_line_buf.resize(col);
    b.active_line_dirty = 1;
    pack_line(cr);

    if (insert_line_at(cr + 1, next_line) == 0) {
        int r = 24;
        int cols = 80;
        int text_rows = 22;
        get_active_dims_with_text(r, cols, text_rows);
        size_t t_rows = static_cast<size_t>(text_rows);
        size_t new_row = cr + 1;
        b.cur_row = new_row;
        if (new_row >= b.view_top_row + t_rows) {
            b.view_top_row = new_row + 1 - t_rows;
        }
        b.cur_col = indent.size();
        b.file_modified = 1;
        unpack_line(new_row);
        b.target_vis_col = calc_visual_col();
        update_horizontal_pan(cols);
        render_all_lines();
    }
}

void do_backspace() {
    auto& b = get_buffer();
    size_t cr = b.cur_row;
    size_t cc = b.cur_col;
    int rows = 24;
    int cols = 80;
    get_active_dims(rows, cols);

    if (cc > 0) {
        size_t col = std::min(cc, b.active_line_buf.size());
        if (col > 0) {
            b.active_line_buf.erase(col - 1, 1);
            b.cur_col = col - 1;
            b.active_line_dirty = 1;
            b.file_modified = 1;
        }
        b.target_vis_col = calc_visual_col();
        if (update_horizontal_pan(cols) != 0) {
            render_all_lines();
        } else {
            render_line(cr);
            render_status_bar();
            locate_cursor();
        }
    } else if (cr > 0) {
        size_t prev_len = get_line_len(cr - 1);
        size_t cur_len = get_line_len(cr);
        if (prev_len + cur_len <= MAX_INPUT_CHARS) {
            std::string cur_bytes = get_line_text(cr);
            pack_line(cr);
            delete_line_at(cr);
            size_t new_row = cr - 1;
            b.cur_row = new_row;
            if (new_row < b.view_top_row) {
                b.view_top_row = new_row;
            }
            unpack_line(new_row);
            b.active_line_buf += cur_bytes;
            b.cur_col = prev_len;
            b.active_line_dirty = 1;
            b.file_modified = 1;
            pack_line(new_row);
            b.target_vis_col = calc_visual_col();
            update_horizontal_pan(cols);
            render_all_lines();
        }
    }
}

void do_delete() {
    auto& b = get_buffer();
    size_t cr = b.cur_row;
    size_t cc = b.cur_col;
    size_t cur_len = get_line_len(cr);
    size_t tot = get_total_lines();
    int rows = 24;
    int cols = 80;
    get_active_dims(rows, cols);

    if (cc < cur_len) {
        if (cc < b.active_line_buf.size()) {
            b.active_line_buf.erase(cc, 1);
            b.active_line_dirty = 1;
            b.file_modified = 1;
        }
        render_line(cr);
        render_status_bar();
        locate_cursor();
    } else if (cr + 1 < tot) {
        std::string next_bytes = get_line_text(cr + 1);
        if (cur_len + next_bytes.size() <= MAX_INPUT_CHARS) {
            b.cur_col = cur_len;
            b.active_line_buf += next_bytes;
            b.active_line_dirty = 1;
            b.file_modified = 1;
            pack_line(cr);
            delete_line_at(cr + 1);
            b.target_vis_col = calc_visual_col();
            render_all_lines();
        }
    }
}

void editor_handle_key(int k) {
    if (k == 0) {
        return;
    }

    auto& b = get_buffer();

    switch (k) {
        case KEY_UP:
            move_up();
            break;
        case KEY_DOWN:
            move_down();
            break;
        case KEY_LEFT:
            move_left();
            break;
        case KEY_RIGHT:
            move_right();
            break;

        case KEY_SHIFT_UP:
            if (get_block_mode() == BLOCK_OFF) {
                start_new_block_at_cursor();
            } else if (get_block_mode() == BLOCK_SOLIDIFIED) {
                cancel_block();
                start_new_block_at_cursor();
            }
            move_up();
            break;
        case KEY_SHIFT_DOWN:
            if (get_block_mode() == BLOCK_OFF) {
                start_new_block_at_cursor();
            } else if (get_block_mode() == BLOCK_SOLIDIFIED) {
                cancel_block();
                start_new_block_at_cursor();
            }
            move_down();
            break;
        case KEY_SHIFT_LEFT:
            if (get_block_mode() == BLOCK_OFF) {
                start_new_block_at_cursor();
            } else if (get_block_mode() == BLOCK_SOLIDIFIED) {
                cancel_block();
                start_new_block_at_cursor();
            }
            move_left();
            break;
        case KEY_SHIFT_RIGHT:
            if (get_block_mode() == BLOCK_OFF) {
                start_new_block_at_cursor();
            } else if (get_block_mode() == BLOCK_SOLIDIFIED) {
                cancel_block();
                start_new_block_at_cursor();
            }
            move_right();
            break;

        case KEY_PGUP:
        case KEY_CTRL_U:
            page_up();
            break;
        case KEY_PGDN:
        case KEY_CTRL_V:
            page_down();
            break;

        case KEY_HOME:
        case KEY_CTRL_A:
            do_ctrl_a_home();
            break;
        case KEY_END:
        case KEY_CTRL_E:
            do_ctrl_e_end();
            break;

        case KEY_CTRL_T:
            do_ctrl_t_top();
            break;
        case KEY_CTRL_G:
            do_ctrl_g_bottom();
            break;

        case KEY_ENTER:
            if (get_block_mode() == BLOCK_SELECTING) {
                solidify_block();
                render_status_bar();
                locate_cursor();
            } else {
                if (get_block_mode() == BLOCK_SOLIDIFIED) {
                    cancel_block();
                }
                do_enter_split();
            }
            break;

        case KEY_BS:
        case KEY_BS_ALT:
            if (get_block_mode() == BLOCK_SELECTING) {
                cancel_block();
            } else {
                if (get_block_mode() == BLOCK_SOLIDIFIED) {
                    cancel_block();
                }
                do_backspace();
            }
            break;

        case KEY_DEL:
        case KEY_CTRL_D:
            if (get_block_mode() != BLOCK_OFF) {
                do_delete_block();
            } else {
                do_delete();
            }
            break;

        case KEY_INS:
            b.insert_mode = (b.insert_mode != 0) ? 0 : 1;
            render_status_bar();
            locate_cursor();
            break;

        case KEY_CTRL_B:
            toggle_block_mode();
            render_all_lines();
            break;
        case KEY_CTRL_C:
            do_copy_block();
            break;
        case KEY_CTRL_X:
            do_move_block();
            break;
        case KEY_CTRL_Y:
            beautify_buffer();
            break;

        case KEY_CTRL_F:
            do_ctrl_f_find();
            break;
        case KEY_CTRL_N:
            do_ctrl_n_next();
            break;
        case KEY_CTRL_R:
            do_ctrl_r_replace();
            break;
        case KEY_CTRL_P:
            if (!get_search_query().empty()) {
                do_ctrl_p_prev();
            } else {
                show_plugin_palette();
            }
            break;

        case KEY_CTRL_Z:
            plugin_manager_ui();
            break;

        case KEY_CTRL_L:
            modal_goto_line();
            break;

        case KEY_CTRL_O:
            if (get_block_mode() != BLOCK_OFF) {
                if (get_block_mode() == BLOCK_SELECTING) {
                    solidify_block();
                }
                auto fname = ui_browser_insert_dialog();
                if (fname.has_value()) {
                    cancel_block();
                    pack_line(b.cur_row);
                    file_insert(*fname);
                }
                render_all_lines();
            } else {
                int res = modal_confirm_save_changes();
                if (res != MODAL_RES_CANCEL) {
                    auto fname = ui_browser_open_dialog();
                    if (fname.has_value()) {
                        cancel_block();
                        file_load(*fname);
                        int tgt = get_browser_target_line();
                        if (tgt > 0) {
                            set_browser_target_line(0);
                            editor_jump_to_line(tgt);
                        }
                    }
                    render_all_lines();
                } else {
                    render_all_lines();
                }
            }
            break;

        case KEY_CTRL_S:
            if (get_block_mode() != BLOCK_OFF) {
                if (get_block_mode() == BLOCK_SELECTING) {
                    solidify_block();
                }
                if (get_block_mode() != BLOCK_OFF) {
                    auto fname = ui_browser_save_block_dialog();
                    if (fname.has_value()) {
                        pack_line(b.cur_row);
                        size_t sr = 0, sc = 0, er = 0, ec = 0;
                        get_norm_bounds(sr, sc, er, ec);
                        int fmt = b.file_format;
                        if (file_save_block(*fname, sr, er, fmt) == 0) {
                            render_all_lines();
                            modal_notify_status("Save Complete",
                                                "Block saved to disk.");
                        }
                    }
                }
                render_all_lines();
            } else {
                pack_line(b.cur_row);
                auto fname = ui_browser_save_dialog();
                if (fname.has_value()) {
                    int fmt = b.file_format;
                    if (file_save(*fname, fmt) == 0) {
                        render_all_lines();
                        modal_notify_status("Save Complete",
                                            "Document saved to disk.");
                    } else {
                        render_all_lines();
                    }
                } else {
                    render_all_lines();
                }
            }
            break;

        case KEY_CTRL_W: {
            int res = modal_confirm_save_changes();
            if (res != MODAL_RES_CANCEL) {
                cancel_block();
                buffer_reset_empty();
                show_splash_screen();
            } else {
                render_all_lines();
            }
            break;
        }

        case KEY_CTRL_K:
            if (get_block_mode() != BLOCK_OFF) {
                do_block_menu_popup();
            } else {
                show_help_screen();
            }
            break;

        case KEY_ESC:
            if (get_block_mode() != BLOCK_OFF) {
                cancel_block();
                render_all_lines();
            } else {
                show_splash_screen();
            }
            break;

        case KEY_CTRL_Q: {
            int res = modal_confirm_save_changes();
            if (res != MODAL_RES_CANCEL) {
                set_exit_flag(1);
            } else {
                render_all_lines();
            }
            break;
        }

        case KEY_TAB:
            if (get_block_mode() == BLOCK_SELECTING) {
                cancel_block();
                render_status_bar();
                locate_cursor();
            } else {
                if (get_block_mode() == BLOCK_SOLIDIFIED) {
                    cancel_block();
                }
                insert_char('\t');
            }
            break;

        default:
            if (k >= 0x20 && k <= 0x7E) {
                if (get_block_mode() == BLOCK_SELECTING) {
                    cancel_block();
                    render_status_bar();
                    locate_cursor();
                } else {
                    if (get_block_mode() == BLOCK_SOLIDIFIED) {
                        cancel_block();
                    }
                    insert_char(static_cast<char>(k));
                }
            }
            break;
    }
}

} // namespace se
