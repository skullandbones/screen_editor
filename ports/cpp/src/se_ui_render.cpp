// se_ui_render.cpp - Viewport, Universal Status Bar, and Workspaces
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_ui_render.hpp"
#include "../include/se_hal.hpp"
#include "../include/se_buffer.hpp"
#include "../include/se_block.hpp"
#include "../include/se_config.hpp"
#include "../include/se_editor.hpp"
#include "../include/se_fileio.hpp"
#include "../include/se_ui_modal.hpp"
#include "../include/se_ui_browser.hpp"
#include "../include/se_plugin_mgr.hpp"
#include <iomanip>
#include <sstream>
#include <algorithm>

namespace se {

static int g_active_rows = ROWS_24;
static int g_active_cols = COLS_80;
static int g_active_text_rows = TEXT_ROWS_24;
static int g_is_splash_screen = 1;
static int g_exit_flag = 0;

void get_active_dims(int& rows, int& cols) {
    rows = g_active_rows;
    cols = g_active_cols;
}

void get_active_dims_with_text(int& rows, int& cols, int& text_rows) {
    rows = g_active_rows;
    cols = g_active_cols;
    text_rows = g_active_text_rows;
}

void set_active_dims(int rows, int cols) {
    g_active_rows = rows;
    g_active_cols = cols;
    g_active_text_rows = (rows > 1) ? rows - 1 : 1;
}

int get_is_splash_screen() {
    return g_is_splash_screen;
}

void set_is_splash_screen(int val) {
    g_is_splash_screen = val;
}

int get_exit_flag() {
    return g_exit_flag;
}

void set_exit_flag(int val) {
    g_exit_flag = val;
}

void clear_screen() {
    hal_console_set_attr(ATTR_NORMAL);
    hal_console_clear();
}

void locate_cursor() {
    if (g_is_splash_screen != 0) return;
    const auto& b = get_buffer();

    int screen_row = 1 + static_cast<int>(b.cur_row) -
                     static_cast<int>(b.view_top_row);
    if (screen_row < 1) screen_row = 1;
    if (screen_row > g_active_text_rows) screen_row = g_active_text_rows;

    size_t vis_col = calc_visual_col();
    int screen_col = 1 + static_cast<int>(vis_col) -
                     static_cast<int>(b.view_left_col);
    if (screen_col < 1) screen_col = 1;
    if (screen_col > g_active_cols) screen_col = g_active_cols;

    hal_console_locate(screen_row, screen_col);
}

void render_line(size_t doc_row) {
    const auto& b = get_buffer();
    if (doc_row < b.view_top_row) return;

    size_t rel = doc_row - b.view_top_row;
    if (rel >= static_cast<size_t>(g_active_text_rows)) return;

    int screen_row = static_cast<int>(rel) + 1;
    if (doc_row >= b.lines.size()) {
        hal_console_set_attr(ATTR_NORMAL);
        hal_console_locate(screen_row, 1);
        hal_console_putc('~');
        hal_console_clear_eol();
        return;
    }

    hal_console_locate(screen_row, 1);
    std::string text = get_line_text(doc_row);
    int tab_w = get_config().tab_width;
    if (tab_w <= 0) tab_w = 8;

    size_t max_vis = static_cast<size_t>(g_active_cols);
    size_t pan_left = b.view_left_col;
    size_t vis_col = 0;
    size_t printed = 0;
    bool in_inv = false;
    bool blk_off = (get_block_mode() == BLOCK_OFF);
    bool row_in_blk = (is_line_in_block(doc_row) != 0);

    for (size_t i = 0; i < text.size(); ++i) {
        if (printed >= max_vis) break;
        char ch = text[i];
        bool base_inv = row_in_blk && (is_char_in_block(doc_row, i) != 0);

        if (ch == '\t') {
            size_t spaces = tab_w - (vis_col % tab_w);
            for (size_t s = 0; s < spaces; ++s) {
                if (vis_col >= pan_left && printed < max_vis) {
                    bool more = (s + 1 < spaces) || (i + 1 < text.size());
                    bool edge_inv = blk_off &&
                        ((pan_left > 0 && printed == 0) ||
                         (printed + 1 == max_vis && more));
                    bool char_inv = base_inv || edge_inv;
                    if (char_inv && !in_inv) {
                        hal_console_set_attr(ATTR_INVERSE);
                        in_inv = true;
                    } else if (!char_inv && in_inv) {
                        hal_console_set_attr(ATTR_NORMAL);
                        in_inv = false;
                    }
                    hal_console_putc(' ');
                    printed++;
                }
                vis_col++;
            }
        } else {
            if (vis_col >= pan_left && printed < max_vis) {
                bool more = (i + 1 < text.size());
                bool edge_inv = blk_off &&
                    ((pan_left > 0 && printed == 0) ||
                     (printed + 1 == max_vis && more));
                bool char_inv = base_inv || edge_inv;
                if (char_inv && !in_inv) {
                    hal_console_set_attr(ATTR_INVERSE);
                    in_inv = true;
                } else if (!char_inv && in_inv) {
                    hal_console_set_attr(ATTR_NORMAL);
                    in_inv = false;
                }
                char out_ch = (ch >= 0x20 && ch <= 0x7E) ? ch : '.';
                hal_console_putc(out_ch);
                printed++;
            }
            vis_col++;
        }
    }

    if (in_inv) {
        hal_console_set_attr(ATTR_NORMAL);
    }
    if (printed < max_vis) {
        hal_console_clear_eol();
    }
}

void render_all_lines() {
    const auto& b = get_buffer();
    for (int r = 0; r < g_active_text_rows; ++r) {
        render_line(b.view_top_row + static_cast<size_t>(r));
    }
    render_status_bar();
    locate_cursor();
}

static std::string pad_str(const std::string& s, size_t w,
                           bool left_align = true) {
    if (s.size() >= w) return s.substr(0, w);
    if (left_align) {
        return s + std::string(w - s.size(), ' ');
    } else {
        return std::string(w - s.size(), ' ') + s;
    }
}

void render_status_bar() {
    const auto& b = get_buffer();
    std::string base_name;
    if (b.current_filename.empty()) {
        base_name = "(Untitled)";
    } else {
        size_t slash = b.current_filename.rfind('/');
        if (slash != std::string::npos &&
            slash + 1 < b.current_filename.size()) {
            base_name = b.current_filename.substr(slash + 1);
        } else {
            base_name = b.current_filename;
        }
    }

    std::string raw_name = base_name;
    if (b.file_modified != 0) {
        if (raw_name.size() > 13) raw_name.resize(13);
        raw_name.push_back('*');
    } else if (raw_name.size() > 14) {
        raw_name.resize(14);
    }

    std::string geom_str;
    if (g_active_cols == COLS_120 && g_active_rows == ROWS_40) {
        geom_str = "120x40";
    } else if (g_active_cols == COLS_80 && g_active_rows == ROWS_24) {
        geom_str = " 80x24";
    } else {
        std::ostringstream oss;
        oss << std::setw(3) << g_active_cols << "x"
            << std::setw(2) << std::left << g_active_rows;
        geom_str = oss.str();
    }

    std::string fmt_str;
    if (b.is_loading_file != 0) {
        fmt_str = "     ";
    } else if (b.file_format == FMT_CPM) {
        fmt_str = "CP/M ";
    } else {
        fmt_str = "Linux";
    }

    BlockMode blk_mode = get_block_mode();
    std::string field4;
    if (g_is_splash_screen != 0) {
        field4 = "";
    } else if (blk_mode == BLOCK_SELECTING) {
        size_t sr, sc, er, ec;
        get_norm_bounds(sr, sc, er, ec);
        if (sr == er) {
            size_t chars = (ec >= sc) ? ec - sc : 0;
            field4 = "Sel: " + std::to_string(chars) +
                     (chars == 1 ? " char" : " chars");
        } else {
            size_t lines = (er >= sr) ? (er - sr) : 0;
            if (ec > 0) {
                lines += 1;
            } else if (lines == 0) {
                lines = 1;
            }
            field4 = "Sel: " + std::to_string(lines) +
                     (lines == 1 ? " line" : " lines");
        }
    } else if (blk_mode == BLOCK_SOLIDIFIED) {
        size_t sr, sc, er, ec;
        get_norm_bounds(sr, sc, er, ec);
        if (sr == er) {
            size_t chars = (ec >= sc) ? ec - sc : 0;
            if (chars == 1) {
                field4 = "Block: 1 char";
            } else if (chars >= 100) {
                field4 = "Block: " + std::to_string(chars) + "c";
            } else {
                field4 = "Block: " + std::to_string(chars) + " chars";
            }
        } else {
            size_t lines = (er >= sr) ? (er - sr) : 0;
            if (ec > 0) {
                lines += 1;
            } else if (lines == 0) {
                lines = 1;
            }
            if (lines == 1) {
                field4 = "Block: 1 line";
            } else if (lines >= 100) {
                field4 = "Block: " + std::to_string(lines) + "L";
            } else {
                field4 = "Block: " + std::to_string(lines) + " lines";
            }
        }
    } else if (b.view_left_col > 0) {
        field4 = "[Pan +" + std::to_string(b.view_left_col) + "]";
    } else if (b.insert_mode == 0) {
        field4 = "Overwrite mode";
    } else {
        field4 = "^K: Editor keys";
    }

    size_t vis_col = std::min(calc_visual_col(), static_cast<size_t>(999));
    size_t cur_line = std::min(b.cur_row + 1, static_cast<size_t>(9999));
    size_t tot_disp = std::min(std::max(b.lines.size(), static_cast<size_t>(1)),
                               static_cast<size_t>(9999));

    std::string field5;
    if (b.is_loading_file != 0) {
        field5 = "Line    1/---- Col   0";
    } else {
        std::ostringstream oss;
        oss << "Line " << std::setw(4) << cur_line << "/"
            << std::setw(4) << std::left << tot_disp << " Col "
            << std::setw(3) << std::left << vis_col;
        field5 = oss.str();
    }

    std::string core = "| " + pad_str(raw_name, 14) + " | " +
                       pad_str(geom_str, 6) + " | " +
                       pad_str(fmt_str, 5) + " | " +
                       pad_str(field4, 15) + " | " +
                       pad_str(field5, 22) + " |";

    size_t cols = static_cast<size_t>(g_active_cols);
    size_t left_pad = (cols > core.size()) ? (cols - core.size()) / 2 : 0;
    size_t right_pad = (cols > core.size() + left_pad) ?
                       cols - core.size() - left_pad : 0;

    std::string full_bar;
    full_bar.append(left_pad, ' ');
    if (core.size() <= cols) {
        full_bar += core;
    } else {
        full_bar += core.substr(0, cols);
    }
    full_bar.append(right_pad, ' ');

    hal_console_locate(g_active_rows, 1);
    hal_console_set_attr(ATTR_INVERSE);
    hal_console_puts(full_bar);
    hal_console_set_attr(ATTR_NORMAL);
}

void render_centered_text_block(const std::vector<std::string>& lines,
                                int block_width) {
    int avail_rows = (g_active_rows > 1) ? g_active_rows - 1 : 23;
    int line_count = static_cast<int>(lines.size());
    int top_row = (avail_rows > line_count) ?
                  ((avail_rows - line_count) / 2) + 1 : 1;
    int left_col = (g_active_cols > block_width) ?
                   ((g_active_cols - block_width) / 2) + 1 : 2;
    if (left_col < 2) left_col = 2;

    clear_screen();
    for (int r = 1; r <= avail_rows; ++r) {
        hal_console_locate(r, 1);
        hal_console_putc('~');
        if (r >= top_row && r < top_row + line_count) {
            const std::string& line = lines[r - top_row];
            if (line == "=" || line == "-") {
                char ch = line[0];
                for (int c = 1; c < g_active_cols; ++c) {
                    hal_console_putc(ch);
                }
            } else if (!line.empty()) {
                hal_console_locate(r, left_col);
                hal_console_puts(line);
            }
        }
        hal_console_clear_eol();
    }
    render_status_bar();
}

void show_about_screen() {
    int prev_splash = g_is_splash_screen;
    g_is_splash_screen = 1;
    hal_console_set_cursor_vis(false);

    std::vector<std::string> about_lines = {
        "               SE - Screen Editor",
        "        version 1.2.1 (2026-11-04) (C++)",
        "                 by Dean Jenkins",
        "",
        "  Google Antigravity 2.26.0 & Gemini 3.8 FLASH",
        "",
        "   Open source software under the MIT License",
        "",
        "            Press any key to continue"
    };

    while (true) {
        render_centered_text_block(about_lines, 48);
        int k = hal_keyboard_wait_key();
        if (k == KEY_CTRL_P) {
            show_plugin_palette();
            continue;
        }
        break;
    }

    clear_screen();
    g_is_splash_screen = prev_splash;
    if (prev_splash == 0) {
        hal_console_set_cursor_vis(true);
        render_all_lines();
    }
}

void show_mem_info_screen() {
    int prev_splash = g_is_splash_screen;
    g_is_splash_screen = 1;
    hal_console_set_cursor_vis(false);

    std::vector<std::string> mem_lines = {
        "          SE - Extended Memory Map",
        "",
        "       Free Virtual Slots: 4096",
        "       Free Document Buffer: 512 KB",
        "",
        "          Press any key to continue"
    };

    while (true) {
        render_centered_text_block(mem_lines, 46);
        int k = hal_keyboard_wait_key();
        if (k == KEY_CTRL_P) {
            show_plugin_palette_ctx(3);
            continue;
        }
        break;
    }

    clear_screen();
    g_is_splash_screen = prev_splash;
    if (prev_splash == 0) {
        hal_console_set_cursor_vis(true);
        render_all_lines();
    }
}

static const std::vector<std::string> HELP_LINES = {
    "=",
    "                               EDITOR MODE KEYS",
    "=",
    "  FILE & SYSTEM:",
    "    Ctrl+O           Open file screen        "
    "Ctrl+S          Save file screen",
    "    Ctrl+W           Close file to splash    "
    "Ctrl+Q          Quit to OS",
    "    Ctrl+K           Help / Solidify block   "
    "Ctrl+P          Plugins pop-up",
    "    Ctrl+Z           Plugin Manager          "
    "Ctrl+Y          Beautify text",
    "  NAVIGATION & SEARCH:",
    "    Arrow Keys       Move Up/Down/Left/Right "
    "Ctrl+A / Home   Start of line",
    "    Ctrl+U / PgUp    Page Up                 "
    "Ctrl+E / End    End of line",
    "    Ctrl+V / PgDn    Page Down               "
    "Ctrl+T / ^Home  Top of file",
    "    Ctrl+L           Goto line number        "
    "Ctrl+G / ^End   Bottom of file",
    "    Ctrl+F           Find text               "
    "Ctrl+N          Find next",
    "    Ctrl+R           Search and Replace      "
    "Ctrl+I / Tab    Toggle find case",
    "  EDITING & BLOCK:",
    "    Insert           Toggle Insert/Overwrite "
    "Enter           New line / Lock",
    "    ASCII 32..126    Insert/Overwrite text   "
    "Backspace       Delete left / join",
    "    Delete / Ctrl+D  Delete char or block    "
    "Ctrl+B          Start/Toggle block",
    "    Ctrl+C / Ctrl+X  Copy / Move block       "
    "ESC             Clear block",
    "-",
    "                          Press any key to continue"
};

void show_help_screen() {
    int prev_splash = g_is_splash_screen;
    g_is_splash_screen = 1;
    hal_console_set_cursor_vis(false);

    while (true) {
        render_centered_text_block(HELP_LINES, 78);
        int k = hal_keyboard_wait_key();
        if (k == KEY_CTRL_P) {
            show_plugin_palette_ctx(1);
            continue;
        }
        break;
    }

    clear_screen();
    g_is_splash_screen = prev_splash;
    if (prev_splash == 0) {
        hal_console_set_cursor_vis(true);
        render_all_lines();
    }
}

void show_config_screen() {
    int prev_splash = g_is_splash_screen;
    g_is_splash_screen = 1;
    hal_console_set_cursor_vis(false);
    bool cfg_saved = false;

    while (true) {
        int cols = g_active_cols;
        size_t title_pad = (cols > 33) ? (cols - 1 - 32) / 2 : 1;
        size_t opt_pad = (cols > 60) ? (cols - 59) / 2 : 1;
        size_t foot_pad = (cols > 50) ? ((cols - 1 - 49) / 2) - 1 : 1;

        const auto& cfg = get_config();
        std::string status_val;
        if (cfg_saved) {
            status_val = "[Saved to local drive (SE.CFG)]";
        } else if (cfg.config_loaded) {
            status_val = "[Loaded from local drive (SE.CFG)]";
        } else {
            status_val = "[Default (No SE.CFG found)]";
        }

        std::string geom_val = (cfg.screen_mode == MODE_120X40)
            ? "[120x40 (Modern Default)]"
            : (cfg.screen_mode == MODE_NATIVE)
                ? "[Native (Dynamic Console)]"
                : "[80x24 (Classic Terminal)]";

        std::string ram_val = (cfg.ramdrive_mode == RAMDRV_OVERWRITE)
            ? "[Overwrite]"
            : (cfg.ramdrive_mode == RAMDRV_HIBERNATE)
                ? "[Hibernate]"
                : "[Protected]";

        std::string lines_val = (cfg.lines_mode != 0)
            ? "[32K (32,768 Lines)]"
            : "[16K (16,384 Lines)]";

        std::string tab_val = (cfg.tab_width == 8)
            ? "[8 Spaces (Default)]"
            : "[4 Spaces]";

        std::string plug_val = "[Builtin]";

        std::vector<std::string> cfg_lines = {
            std::string(title_pad, ' ') + "SE - Screen Editor Configuration",
            "",
            std::string(opt_pad, ' ') + "Config Status      : " + status_val,
            "",
            std::string(opt_pad, ' ') + "1. Screen Geometry : " + geom_val,
            std::string(opt_pad, ' ') + "2. RAM Drive Mode   : " + ram_val,
            std::string(opt_pad, ' ') + "3. Max Doc Lines   : " + lines_val,
            std::string(opt_pad, ' ') + "4. Tab Width       : " + tab_val,
            std::string(opt_pad, ' ') + "5. Plugin Manager  : " + plug_val,
            "",
            std::string(foot_pad, ' ') +
                "[1-5]=Toggle Option   [S]=Save Config   [ESC]=Exit"
        };

        int bw = (g_active_cols > 2) ? g_active_cols - 2 : 78;
        render_centered_text_block(cfg_lines, bw);

        int k = hal_keyboard_wait_key();
        if (k == KEY_ESC || k == KEY_ENTER || k == 'q' || k == 'Q') {
            break;
        }
        if (k == KEY_CTRL_P) {
            show_plugin_palette_ctx(2);
            continue;
        }
        if (k == '1') {
            clear_screen();
            auto& c = get_config();
            c.screen_mode = (c.screen_mode == MODE_80X24)
                ? MODE_120X40 : MODE_80X24;
            editor_sync_geometry();
        } else if (k == '2') {
            auto& c = get_config();
            if (c.ramdrive_mode == RAMDRV_PROTECTED) {
                c.ramdrive_mode = RAMDRV_HIBERNATE;
            } else if (c.ramdrive_mode == RAMDRV_HIBERNATE) {
                c.ramdrive_mode = RAMDRV_OVERWRITE;
            } else {
                c.ramdrive_mode = RAMDRV_PROTECTED;
            }
        } else if (k == '3') {
            auto& c = get_config();
            c.lines_mode = (c.lines_mode != 0) ? 0 : 1;
        } else if (k == '4') {
            auto& c = get_config();
            c.tab_width = (c.tab_width == 4) ? 8 : 4;
        } else if (k == 's' || k == 'S') {
            config_save();
            cfg_saved = true;
        }
    }

    clear_screen();
    g_is_splash_screen = prev_splash;
    if (prev_splash == 0) {
        hal_console_set_cursor_vis(true);
        render_all_lines();
    }
}

void show_splash_screen() {
    g_is_splash_screen = 1;
    hal_console_set_cursor_vis(false);

    bool need_render = true;
    while (g_exit_flag == 0) {
        if (hal_get_resize_pending()) {
            hal_clear_resize_pending();
            clear_screen();
            editor_apply_winch();
            need_render = true;
        }

        if (need_render) {
            const auto& cfg = get_config();
            std::string screen_line = (cfg.screen_mode == MODE_120X40)
                ? "Active Screen : [120x40 (Modern Default)]"
                : (cfg.screen_mode == MODE_NATIVE)
                    ? "Active Screen : [Native (Dynamic Console)]"
                    : "Active Screen : [80x24 (Classic Terminal)]";

            std::string ram_line = "RAM Drive     : [None Detected]";
            std::string plug_line = "Plugin System : [Builtin]";
            std::string lines_line = (cfg.lines_mode != 0)
                ? "Max Lines     : [32,768 lines]"
                : "Max Lines     : [16,384 lines]";

            std::vector<std::string> splash_lines = {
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
                lines_line
            };

            render_centered_text_block(splash_lines, 40);
            need_render = false;
        }

        int k = hal_keyboard_wait_key();
        if (k == 'e' || k == 'E' || k == KEY_ENTER) {
            constrain_cursor_viewport();
            clear_screen();
            hal_console_set_cursor_vis(true);
            g_is_splash_screen = 0;
            render_all_lines();
            return;
        } else if (k == 'n' || k == 'N') {
            buffer_reset_empty();
            clear_screen();
            hal_console_set_cursor_vis(true);
            g_is_splash_screen = 0;
            render_all_lines();
            return;
        } else if (k == 'w' || k == 'W' || k == KEY_CTRL_W) {
            if (modal_confirm_save_changes() != MODAL_RES_CANCEL) {
                buffer_reset_empty();
            }
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        } else if (k == 'l' || k == 'L' || k == KEY_CTRL_L) {
            if (modal_goto_line()) {
                clear_screen();
                hal_console_set_cursor_vis(true);
                g_is_splash_screen = 0;
                render_all_lines();
                return;
            }
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        } else if (k == '1') {
            clear_screen();
            get_config().screen_mode = MODE_80X24;
            set_active_dims(ROWS_24, COLS_80);
            constrain_cursor_viewport();
            need_render = true;
        } else if (k == '2') {
            clear_screen();
            get_config().screen_mode = MODE_120X40;
            set_active_dims(ROWS_40, COLS_120);
            constrain_cursor_viewport();
            need_render = true;
        } else if (k == '3') {
            clear_screen();
            get_config().screen_mode = MODE_NATIVE;
            editor_apply_winch();
            need_render = true;
        } else if (k == 'q' || k == 'Q' || k == KEY_CTRL_Q) {
            const auto& b = get_buffer();
            if (b.file_modified != 0) {
                constrain_cursor_viewport();
                clear_screen();
                g_is_splash_screen = 0;
                hal_console_set_cursor_vis(true);
                render_all_lines();
                if (modal_confirm_save_changes() != MODAL_RES_CANCEL) {
                    g_exit_flag = 1;
                    return;
                }
                render_all_lines();
                return;
            } else {
                g_exit_flag = 1;
                return;
            }
        } else if (k == 'm' || k == 'M') {
            show_mem_info_screen();
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        } else if (k == 'c' || k == 'C') {
            show_config_screen();
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        } else if (k == 'a' || k == 'A') {
            show_about_screen();
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        } else if (k == 'p' || k == 'P' || k == KEY_CTRL_Z) {
            plugin_manager_ui();
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        } else if (k == KEY_CTRL_P) {
            show_plugin_palette();
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        } else if (k == 'o' || k == 'O' || k == KEY_CTRL_O) {
            if (modal_confirm_save_changes() != MODAL_RES_CANCEL) {
                auto fname = ui_browser_open_dialog();
                if (fname) {
                    if (file_load(*fname) == 0) {
                        int tgt = get_browser_target_line();
                        if (tgt > 0) {
                            set_browser_target_line(0);
                            editor_jump_to_line(tgt);
                        }
                        clear_screen();
                        g_is_splash_screen = 0;
                        hal_console_set_cursor_vis(true);
                        render_all_lines();
                        return;
                    }
                }
            }
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        } else if (k == 's' || k == 'S' || k == KEY_CTRL_S) {
            auto fname = ui_browser_save_dialog();
            if (fname) {
                int fmt_now = get_buffer().file_format;
                if (file_save(*fname, fmt_now) == 0) {
                    modal_notify_status("Save Complete",
                                        "Document saved to disk.");
                }
            }
            g_is_splash_screen = 1;
            hal_console_set_cursor_vis(false);
            need_render = true;
        }
    }
}

} // namespace se
