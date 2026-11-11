// se_plugin_mgr.cpp - Built-in plugins, Plugin Palette, and Manager
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "se_plugin_mgr.hpp"
#include "se_beautify.hpp"
#include "se_buffer.hpp"
#include "se_constants.hpp"
#include "se_hal.hpp"
#include "se_ui_modal.hpp"
#include "se_ui_render.hpp"
#include <cstdio>
#include <string>
#include <vector>

namespace se {

static void run_rot13_line() {
    auto& b = get_buffer();
    for (char& ch : b.active_line_buf) {
        if (ch >= 'a' && ch <= 'z') {
            ch = static_cast<char>('a' + ((ch - 'a' + 13) % 26));
        } else if (ch >= 'A' && ch <= 'Z') {
            ch = static_cast<char>('A' + ((ch - 'A' + 13) % 26));
        }
    }
    b.active_line_dirty = 1;
    b.file_modified = 1;
    pack_line(b.cur_row);
}

static void run_wordcount() {
    auto& b = get_buffer();
    pack_line(b.cur_row);
    size_t tot = get_total_lines();
    size_t words = 0;
    size_t chars = 0;

    for (size_t r = 0; r < tot; ++r) {
        std::string line = get_line_text(r);
        chars += line.size();
        bool in_word = false;
        for (char c : line) {
            if (c == ' ' || c == '\t') {
                in_word = false;
            } else if (!in_word) {
                in_word = true;
                words++;
            }
        }
    }

    char msg[128];
    std::snprintf(msg, sizeof(msg),
                  "Lines: %zu  Words: %zu  Chars: %zu",
                  tot, words, chars);
    modal_alert("Document Statistics", msg, "");
}

struct PaletteItem {
    const char* name;
    const char* desc;
};

static const PaletteItem PALETTE_ITEMS[3] = {
    {"WORDCNT", "Modal Dialog Summary"},
    {"ROT13", "Mutates Active Document"},
    {"BEAUTIFY", "Mutates Active Document"}
};

void show_plugin_palette_ctx(int ctx) {
    int active_rows = 24;
    int active_cols = 80;
    get_active_dims(active_rows, active_cols);

    int width = 50;
    int height = 9;
    int top = (active_rows > height) ? ((active_rows - height) / 2) + 1 : 1;
    int left = (active_cols > width) ? ((active_cols - width) / 2) + 1 : 1;

    const char* title = "          All Available Installed Plugins       ";
    switch (ctx) {
        case PLUG_CTX_EDITOR:
            title = "        Plugins for Editor (Run Plugin)         ";
            break;
        case PLUG_CTX_SPLASH:
            title = "          All Available Installed Plugins       ";
            break;
        case PLUG_CTX_CONFIG:
            title = "       Plugins with Configurable Settings       ";
            break;
        case PLUG_CTX_MEM_INFO:
            title = "        Plugins with Far RAM Memory Usage       ";
            break;
        case PLUG_CTX_PLUGIN_MGR:
            title = "            Installed Plugin Catalog            ";
            break;
        case PLUG_CTX_HELP:
            title = "       Plugins with Embedded Documentation      ";
            break;
        default:
            break;
    }

    int sel = 0;
    hal_console_set_cursor_vis(0);

    for (;;) {
        modal_draw_frame(top, left, width, height, title);

        for (int i = 0; i < 3; ++i) {
            char marker = (i == sel) ? '>' : ' ';
            char line_buf[64];
            std::snprintf(line_buf, sizeof(line_buf),
                          "%c[%d] %-13s%-30s",
                          marker, i,
                          PALETTE_ITEMS[i].name,
                          PALETTE_ITEMS[i].desc);
            modal_draw_row_left(top + 3 + i, left, width, line_buf);
        }

        modal_draw_horiz_border(top + 6, left, width);
        modal_draw_row_centered(
            top + 7, left, width,
            " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ");

        int k = hal_keyboard_get_key();
        if (k == 0) {
            continue;
        }
        if (k == KEY_ESC || k == KEY_CTRL_P || k == 'q' || k == 'Q') {
            if (get_is_splash_screen() == 0) {
                hal_console_set_cursor_vis(1);
                render_all_lines();
            }
            return;
        }
        if (k == KEY_UP) {
            sel = (sel > 0) ? sel - 1 : 2;
            continue;
        }
        if (k == KEY_DOWN || k == KEY_TAB) {
            sel = (sel + 1) % 3;
            continue;
        }
        if (k >= '0' && k <= '2') {
            sel = k - '0';
            break;
        }
        if (k == KEY_ENTER) {
            break;
        }
    }

    if (get_is_splash_screen() == 0) {
        hal_console_set_cursor_vis(1);
    }
    if (sel == 0) {
        if (get_is_splash_screen() == 0) {
            render_all_lines();
        }
        run_wordcount();
    } else if (sel == 1) {
        run_rot13_line();
        if (get_is_splash_screen() == 0) {
            render_all_lines();
        }
    } else if (sel == 2) {
        beautify_buffer();
    }
}

void show_plugin_palette() {
    int ctx = get_is_splash_screen() ? PLUG_CTX_SPLASH : PLUG_CTX_EDITOR;
    show_plugin_palette_ctx(ctx);
}

static const std::vector<std::string> PLUG_LINES = {
    "            SE.COM - Modular Plugin Manager           ",
    "            -------------------------------           ",
    "",
    "  Slot 1 (4KB)  : ROT13     [Built-in: Line ROT13]    ",
    "  Slot 2 (4KB)  : WORDCNT   [Built-in: Word Count]    ",
    "  Slot 3 (16KB) : BEAUTIFY  [Built-in: Code Format]   ",
    "  Slot 4 (32KB) : (Empty)                             ",
    "",
    "  [1] Run ROT13 on Active Line                        ",
    "  [2] Run Document Word Count                         ",
    "  [3] Run Code Beautifier (^Y)                        ",
    "  [ESC] Return to Editor                              "
};

void plugin_manager_ui() {
    int prev_splash = get_is_splash_screen();
    set_is_splash_screen(1);
    hal_console_set_cursor_vis(0);
    render_centered_text_block(PLUG_LINES, 54);

    for (;;) {
        int k = hal_keyboard_get_key();
        if (k == KEY_ESC || k == KEY_ENTER || k == 'q' || k == 'Q') {
            break;
        }
        if (k == '1') {
            run_rot13_line();
            break;
        }
        if (k == '2') {
            set_is_splash_screen(prev_splash);
            hal_console_set_cursor_vis(1);
            if (prev_splash == 0) {
                render_all_lines();
            }
            run_wordcount();
            return;
        }
        if (k == '3') {
            set_is_splash_screen(prev_splash);
            hal_console_set_cursor_vis(1);
            beautify_buffer();
            return;
        }
    }

    set_is_splash_screen(prev_splash);
    hal_console_set_cursor_vis(1);
    if (prev_splash == 0) {
        render_all_lines();
    }
}

} // namespace se
