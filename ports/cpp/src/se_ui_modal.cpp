// se_ui_modal.cpp - Tier 2 centered modal pop-ups implementation
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_ui_modal.hpp"
#include "../include/se_editor.hpp"
#include "../include/se_hal.hpp"
#include "../include/se_buffer.hpp"
#include "../include/se_ui_render.hpp"
#include "../include/se_ui_browser.hpp"
#include "../include/se_fileio.hpp"
#include <algorithm>
#include <cstring>
#include <string>

namespace se {

void modal_draw_horiz_border(int row, int left, int width) {
    int inner_w = (width > 2) ? width - 2 : 0;
    hal_console_locate(row, left);
    hal_console_putc('+');
    for (int i = 0; i < inner_w; ++i) {
        hal_console_putc('-');
    }
    hal_console_putc('+');
}

void modal_draw_row_centered(int row, int left, int width,
                             std::string_view s) {
    int inner_w = (width > 2) ? width - 2 : 0;
    size_t len = std::min(s.size(), static_cast<size_t>(inner_w));
    int pad = (inner_w - static_cast<int>(len)) / 2;
    int rpad = inner_w - pad - static_cast<int>(len);

    hal_console_locate(row, left);
    hal_console_putc('|');
    for (int i = 0; i < pad; ++i) hal_console_putc(' ');
    hal_console_puts(s.substr(0, len));
    for (int i = 0; i < rpad; ++i) hal_console_putc(' ');
    hal_console_putc('|');
}

void modal_draw_row_left(int row, int left, int width,
                         std::string_view s) {
    int inner_w = (width > 2) ? width - 2 : 0;
    size_t len = std::min(s.size(), static_cast<size_t>(inner_w));
    int rpad = inner_w - static_cast<int>(len);

    hal_console_locate(row, left);
    hal_console_putc('|');
    hal_console_puts(s.substr(0, len));
    for (int i = 0; i < rpad; ++i) hal_console_putc(' ');
    hal_console_putc('|');
}

void modal_draw_frame(int top, int left, int width, int height,
                      std::string_view title) {
    modal_draw_horiz_border(top, left, width);
    modal_draw_row_centered(top + 1, left, width, title);
    modal_draw_horiz_border(top + 2, left, width);
    for (int r = 3; r < height - 1; ++r) {
        modal_draw_row_centered(top + r, left, width, "");
    }
    modal_draw_horiz_border(top + height - 1, left, width);
}

void modal_alert(std::string_view title, std::string_view line1,
                 std::string_view line2) {
    int active_rows = 24, active_cols = 80;
    hal_console_get_size(active_rows, active_cols);
    int top = (active_rows > 7) ? ((active_rows - 7) / 2) + 1 : 1;
    int left = (active_cols > MODAL_BOX_WIDTH) ?
               ((active_cols - MODAL_BOX_WIDTH) / 2) + 1 : 1;

    hal_console_set_cursor_vis(false);
    modal_draw_frame(top, left, MODAL_BOX_WIDTH, 7, title);
    if (!line1.empty()) {
        modal_draw_row_centered(top + 3, left, MODAL_BOX_WIDTH, line1);
    }
    if (!line2.empty()) {
        modal_draw_row_centered(top + 4, left, MODAL_BOX_WIDTH, line2);
    }
    modal_draw_row_centered(top + 5, left, MODAL_BOX_WIDTH,
                            "Press any key to continue");
    hal_console_flush();

    hal_keyboard_wait_key();
}

void modal_notify_status(std::string_view title, std::string_view msg) {
    modal_alert(title, msg, "");
}

void modal_file_not_found(std::string_view fname) {
    std::string l1 = "'" + std::string(fname) + "' was not found.";
    modal_alert("File Not Found", l1, "Specified file not found on disk.");
}

int modal_confirm(std::string_view title, std::string_view line1,
                  std::string_view line2) {
    int active_rows = 24, active_cols = 80;
    hal_console_get_size(active_rows, active_cols);
    int top = (active_rows > 7) ? ((active_rows - 7) / 2) + 1 : 1;
    int left = (active_cols > MODAL_BOX_WIDTH) ?
               ((active_cols - MODAL_BOX_WIDTH) / 2) + 1 : 1;

    hal_console_set_cursor_vis(false);
    modal_draw_frame(top, left, MODAL_BOX_WIDTH, 7, title);
    if (!line1.empty()) {
        modal_draw_row_centered(top + 3, left, MODAL_BOX_WIDTH, line1);
    }
    if (!line2.empty()) {
        modal_draw_row_centered(top + 4, left, MODAL_BOX_WIDTH, line2);
    }
    modal_draw_row_centered(top + 5, left, MODAL_BOX_WIDTH,
                            "[Y]es      [N]o      [ESC]=Cancel");
    hal_console_flush();

    while (true) {
        int k = hal_keyboard_wait_key();
        if (k == 'y' || k == 'Y' || k == KEY_ENTER) {
            hal_console_set_cursor_vis(true);
            return MODAL_RES_YES;
        }
        if (k == 'n' || k == 'N') {
            hal_console_set_cursor_vis(true);
            return MODAL_RES_NO;
        }
        if (k == KEY_ESC) {
            hal_console_set_cursor_vis(true);
            return MODAL_RES_CANCEL;
        }
    }
}

int modal_confirm_50x7(std::string_view title, std::string_view msg1,
                       std::string_view msg2) {
    return modal_confirm(title, msg1, msg2);
}

int modal_confirm_overwrite() {
    int active_rows = 24, active_cols = 80;
    hal_console_get_size(active_rows, active_cols);
    int top = (active_rows > 7) ? ((active_rows - 7) / 2) + 1 : 1;
    int left = (active_cols > MODAL_BOX_WIDTH) ?
               ((active_cols - MODAL_BOX_WIDTH) / 2) + 1 : 1;

    hal_console_set_cursor_vis(false);
    modal_draw_frame(top, left, MODAL_BOX_WIDTH, 7, "Overwrite File");
    modal_draw_row_centered(top + 3, left, MODAL_BOX_WIDTH,
                            "Existing file contents will be lost");
    modal_draw_row_centered(top + 4, left, MODAL_BOX_WIDTH,
                            "File already exists. Overwrite?");
    modal_draw_row_centered(top + 5, left, MODAL_BOX_WIDTH,
                            "[Y]es     [N]o     [ESC]=Cancel");
    hal_console_flush();

    while (true) {
        int k = hal_keyboard_wait_key();
        if (k == 'y' || k == 'Y' || k == KEY_ENTER) {
            hal_console_set_cursor_vis(true);
            return MODAL_RES_YES;
        }
        if (k == 'n' || k == 'N') {
            hal_console_set_cursor_vis(true);
            return MODAL_RES_NO;
        }
        if (k == KEY_ESC) {
            hal_console_set_cursor_vis(true);
            return MODAL_RES_CANCEL;
        }
    }
}

int modal_confirm_save_changes() {
    auto& b = get_buffer();
    if (b.file_modified == 0) {
        return MODAL_RES_NO;
    }

    int res = modal_confirm("Unsaved Modifications",
                            "Any unsaved edits will be lost if discarded.",
                            "Save changes?");
    if (res == MODAL_RES_YES) {
        pack_line(b.cur_row);
        if (b.current_filename.empty()) {
            auto fname = ui_browser_save_dialog();
            if (!fname || fname->empty()) {
                return MODAL_RES_CANCEL;
            }
            if (file_save(*fname, b.file_format) != 0) {
                return MODAL_RES_CANCEL;
            }
        } else {
            if (file_save(b.current_filename, b.file_format) != 0) {
                return MODAL_RES_CANCEL;
            }
        }
        return MODAL_RES_YES;
    }
    if (res == MODAL_RES_NO) {
        b.file_modified = 0;
        return MODAL_RES_NO;
    }
    return MODAL_RES_CANCEL;
}

int modal_prompt_input_50x7(std::string_view title, std::string_view desc,
                            std::string_view box_prompt,
                            std::string_view keys, std::string& in_out_str,
                            size_t max_len) {
    int active_rows = 24, active_cols = 80;
    hal_console_get_size(active_rows, active_cols);
    int top = (active_rows > 7) ? ((active_rows - 7) / 2) + 1 : 1;
    int left = (active_cols > MODAL_BOX_WIDTH) ?
               ((active_cols - MODAL_BOX_WIDTH) / 2) + 1 : 1;

    std::string buf = in_out_str;
    size_t eff_max = std::min(static_cast<size_t>(24), max_len);
    if (eff_max == 0) eff_max = 24;
    if (buf.size() > eff_max) buf.resize(eff_max);
    size_t cursor_pos = buf.size();

    std::string clean_keys(keys);
    while (!clean_keys.empty() && clean_keys.front() == '|') {
        clean_keys.erase(clean_keys.begin());
    }
    while (!clean_keys.empty() && clean_keys.back() == '|') {
        clean_keys.pop_back();
    }

    hal_console_set_cursor_vis(false);
    modal_draw_frame(top, left, MODAL_BOX_WIDTH, 7, title);
    modal_draw_row_left(top + 3, left, MODAL_BOX_WIDTH, desc);
    modal_draw_row_centered(top + 5, left, MODAL_BOX_WIDTH, clean_keys);

    while (true) {
        hal_console_locate(top + 4, left);
        hal_console_puts(box_prompt);
        for (size_t i = 0; i < 24; ++i) {
            if (i < buf.size()) {
                hal_console_putc(buf[i]);
            } else {
                hal_console_putc(' ');
            }
        }
        hal_console_putc(']');
        int suffix_pad = MODAL_BOX_WIDTH -
                         (static_cast<int>(box_prompt.size()) + 24 + 2);
        if (suffix_pad < 0) suffix_pad = 0;
        for (int i = 0; i < suffix_pad; ++i) hal_console_putc(' ');
        hal_console_putc('|');

        hal_console_locate(top + 4, left + static_cast<int>(box_prompt.size()) +
                                        static_cast<int>(cursor_pos));
        hal_console_set_cursor_vis(true);
        hal_console_flush();

        int k = hal_keyboard_wait_key();
        if (k == KEY_ENTER) {
            hal_console_set_cursor_vis(false);
            if (buf.empty()) continue;
            in_out_str = buf;
            return MODAL_RES_YES;
        }
        if (k == KEY_ESC) {
            hal_console_set_cursor_vis(false);
            return MODAL_RES_CANCEL;
        }
        if (k == KEY_LEFT) {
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
        } else if (k >= 32 && k <= 126 && buf.size() < 24) {
            buf.insert(cursor_pos, 1, static_cast<char>(k));
            cursor_pos++;
        }
    }
}

bool modal_prompt_goto_line(int& out_line) {
    int active_rows = 24, active_cols = 80;
    hal_console_get_size(active_rows, active_cols);
    int top = (active_rows > 7) ? ((active_rows - 7) / 2) + 1 : 1;
    int left = (active_cols > MODAL_BOX_WIDTH) ?
               ((active_cols - MODAL_BOX_WIDTH) / 2) + 1 : 1;

    hal_console_set_cursor_vis(false);
    modal_draw_frame(top, left, MODAL_BOX_WIDTH, 7, "Goto Line");
    modal_draw_row_centered(top + 3, left, MODAL_BOX_WIDTH,
                            "Enter line number to jump to");
    modal_draw_row_centered(top + 4, left, MODAL_BOX_WIDTH,
                            "Goto line: [     ]");
    modal_draw_row_centered(top + 5, left, MODAL_BOX_WIDTH,
                            "[Enter]=Goto Line     [ESC]=Cancel");

    int field_col = left + 28;
    hal_console_locate(top + 4, field_col);
    hal_console_set_cursor_vis(true);
    hal_console_flush();

    std::string buf;
    while (true) {
        int k = hal_keyboard_wait_key();
        if (k == KEY_ENTER) {
            hal_console_set_cursor_vis(false);
            if (buf.empty()) return false;
            try {
                int val = std::stoi(buf);
                if (val > 0) {
                    out_line = val;
                    return true;
                }
            } catch (...) {}
            return false;
        }
        if (k == KEY_ESC) {
            hal_console_set_cursor_vis(false);
            return false;
        }
        if (k == KEY_BS || k == KEY_BS_ALT || k == 8 || k == 127) {
            if (!buf.empty()) {
                buf.pop_back();
                hal_console_puts("\x08 \x08");
                hal_console_flush();
            }
        } else if (k >= '0' && k <= '9') {
            if (buf.size() < 5) {
                buf.push_back(static_cast<char>(k));
                hal_console_putc(static_cast<char>(k));
                hal_console_flush();
            }
        }
    }
}

int modal_prompt_text(std::string_view title, std::string_view prompt,
                      char* buffer, size_t max_len) {
    int active_rows = 24, active_cols = 80;
    hal_console_get_size(active_rows, active_cols);
    int width = MODAL_BOX_WIDTH;
    int height = 7;
    int top = (active_rows > height) ? ((active_rows - height) / 2) + 1 : 1;
    int left = (active_cols > width) ? ((active_cols - width) / 2) + 1 : 1;
    size_t field_len = 30;
    size_t cur_len = buffer ? std::strlen(buffer) : 0;
    size_t cursor_pos = cur_len;
    int input_left = left + static_cast<int>((width - (field_len + 4)) / 2);

    modal_draw_frame(top, left, width, height, title);
    if (!prompt.empty()) {
        modal_draw_row_centered(top + 3, left, width, prompt);
    }
    modal_draw_row_centered(top + 5, left, width,
                            "[Enter]=Confirm      [ESC]=Cancel");

    while (true) {
        hal_console_locate(top + 4, input_left);
        hal_console_puts("[ ");
        hal_console_set_attr(ATTR_INVERSE);
        for (size_t i = 0; i < field_len; ++i) {
            if (buffer && i < cur_len) {
                hal_console_putc(buffer[i]);
            } else {
                hal_console_putc(' ');
            }
        }
        hal_console_set_attr(ATTR_NORMAL);
        hal_console_puts(" ]");

        hal_console_locate(top + 4, input_left + 2 +
                                    static_cast<int>(cursor_pos));
        hal_console_set_cursor_vis(true);
        hal_console_flush();

        int k = hal_keyboard_wait_key();
        if (k == KEY_ENTER || k == 10 || k == 13) {
            hal_console_set_cursor_vis(false);
            return MODAL_RES_OK;
        }
        if (k == KEY_ESC) {
            hal_console_set_cursor_vis(false);
            return MODAL_RES_CANCEL;
        }
        if (k == KEY_LEFT) {
            if (cursor_pos > 0) cursor_pos--;
        } else if (k == KEY_RIGHT) {
            if (cursor_pos < cur_len) cursor_pos++;
        } else if (k == KEY_HOME || k == KEY_CTRL_A) {
            cursor_pos = 0;
        } else if (k == KEY_END || k == KEY_CTRL_E) {
            cursor_pos = cur_len;
        } else if (k == KEY_BS || k == KEY_BS_ALT || k == 8 || k == 127) {
            if (buffer && cursor_pos > 0) {
                std::memmove(buffer + cursor_pos - 1, buffer + cursor_pos,
                             cur_len - cursor_pos + 1);
                cur_len--;
                cursor_pos--;
                buffer[cur_len] = '\0';
            }
        } else if (k == KEY_DEL || k == KEY_CTRL_D) {
            if (buffer && cursor_pos < cur_len) {
                std::memmove(buffer + cursor_pos, buffer + cursor_pos + 1,
                             cur_len - cursor_pos);
                cur_len--;
                buffer[cur_len] = '\0';
            }
        } else if (k >= 32 && k <= 126) {
            if (buffer && cur_len + 1 < max_len && cur_len < field_len) {
                std::memmove(buffer + cursor_pos + 1, buffer + cursor_pos,
                             cur_len - cursor_pos + 1);
                buffer[cursor_pos] = static_cast<char>(k);
                cur_len++;
                cursor_pos++;
                buffer[cur_len] = '\0';
            }
        }
    }
}

bool modal_goto_line() {
    int target = 0;
    if (modal_prompt_goto_line(target)) {
        if (target > 0) {
            editor_jump_to_line(target);
            render_all_lines();
            return true;
        }
    }
    render_all_lines();
    return false;
}

} // namespace se
