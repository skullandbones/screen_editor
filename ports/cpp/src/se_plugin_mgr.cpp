// se_plugin_mgr.cpp - Dynamic .so plugin loader, Host API, and Manager
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "se_plugin_mgr.hpp"
#include "se_beautify.hpp"
#include "se_block.hpp"
#include "se_buffer.hpp"
#include "se_constants.hpp"
#include "se_hal.hpp"
#include "se_plugin_abi.h"
#include "se_ui_browser.hpp"
#include "se_ui_modal.hpp"
#include "se_ui_render.hpp"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <poll.h>
#include <string>
#include <unistd.h>
#include <vector>
#include <sys/stat.h>

namespace se {

struct PluginSlot {
    bool active{false};
    bool is_builtin{false};
    void* dl_handle{nullptr};
    const se_plugin_desc_t* desc{nullptr};
    std::string so_path{};
    std::string name{};
    std::string version{"--"};
    uint16_t capabilities{0};
    size_t file_size{0};
};

constexpr int PLUGIN_MAX_SLOTS = 16;
static PluginSlot s_slots[PLUGIN_MAX_SLOTS];
static std::string s_plugin_search_path = "plugins:./plugins:.";
static uint8_t s_plugin_auto_probe = 0;

static char s_host_active_line_buf[MAX_LINE_CHARS + 16];
static uint16_t s_host_active_line_len = 0;
static uint16_t s_host_cur_doc_row = 0;
static uint16_t s_host_cur_col = 0;
static uint8_t s_host_doc_modified = 0;

static int builtin_beautify_exec(const se_host_api_t* host, void* arg) {
    (void)host; (void)arg;
    beautify_buffer();
    return SE_PLUGIN_DOC_MOD;
}

static const se_plugin_desc_t s_desc_beautify = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_DOC_MUTATE,
    "BEAUTIFY",
    "Mutates Active Document",
    builtin_beautify_exec,
    nullptr,
    nullptr,
    nullptr
};

static uint16_t host_fetch_line(uint16_t row, char* dest, size_t max_len) {
    if (!dest || max_len == 0) return 0;
    auto& b = get_buffer();
    if (row >= b.lines.size()) return 0;
    if (row == b.cur_row) {
        size_t len = s_host_active_line_len;
        if (len >= max_len) len = max_len - 1;
        std::memcpy(dest, s_host_active_line_buf, len);
        dest[len] = '\0';
        return static_cast<uint16_t>(len);
    }
    const std::string& line = b.lines[row];
    size_t len = line.size();
    if (len >= max_len) len = max_len - 1;
    std::memcpy(dest, line.data(), len);
    dest[len] = '\0';
    return static_cast<uint16_t>(len);
}

static int host_store_line(uint16_t row, const char* src) {
    auto& b = get_buffer();
    if (row >= b.lines.size()) return -1;
    pack_line(b.cur_row);
    std::string s = src ? src : "";
    if (s.size() > MAX_LINE_CHARS) s.resize(MAX_LINE_CHARS);
    set_line_text(row, s);
    b.file_modified = 1;
    s_host_doc_modified = 1;
    if (row == b.cur_row) {
        size_t len = s.size();
        std::memcpy(s_host_active_line_buf, s.data(), len);
        s_host_active_line_buf[len] = '\0';
        s_host_active_line_len = static_cast<uint16_t>(len);
    }
    return 0;
}

static int host_insert_line(uint16_t row, const char* src) {
    auto& b = get_buffer();
    if (row > b.lines.size()) return -1;
    pack_line(b.cur_row);
    std::string s = src ? src : "";
    if (s.size() > MAX_LINE_CHARS) s.resize(MAX_LINE_CHARS);
    if (insert_line_at(row, s) != 0) return -1;
    b.file_modified = 1;
    s_host_doc_modified = 1;
    if (b.cur_row >= row) {
        b.cur_row++;
        s_host_cur_doc_row = static_cast<uint16_t>(b.cur_row);
    }
    return 0;
}

static int host_delete_line(uint16_t row) {
    auto& b = get_buffer();
    if (row >= b.lines.size()) return -1;
    pack_line(b.cur_row);
    if (delete_line_at(row) != 0) return -1;
    b.file_modified = 1;
    s_host_doc_modified = 1;
    if (b.cur_row >= b.lines.size()) {
        b.cur_row = b.lines.empty() ? 0 : b.lines.size() - 1;
    }
    s_host_cur_doc_row = static_cast<uint16_t>(b.cur_row);
    unpack_line(b.cur_row);
    return 0;
}

static void host_clear_document() {
    buffer_init();
    s_host_cur_doc_row = 0;
    s_host_cur_col = 0;
    s_host_active_line_buf[0] = '\0';
    s_host_active_line_len = 0;
    s_host_doc_modified = 0;
}

static uint16_t host_get_total_lines() {
    return static_cast<uint16_t>(get_total_lines());
}

static void host_get_cursor(uint16_t* row, uint16_t* col) {
    auto& b = get_buffer();
    if (row) *row = static_cast<uint16_t>(b.cur_row);
    if (col) *col = static_cast<uint16_t>(b.cur_col);
}

static void host_set_cursor(uint16_t row, uint16_t col) {
    auto& b = get_buffer();
    pack_line(b.cur_row);
    if (row >= b.lines.size()) {
        row = b.lines.empty() ? 0 : static_cast<uint16_t>(b.lines.size() - 1);
    }
    b.cur_row = row;
    unpack_line(b.cur_row);
    if (col > b.active_line_buf.size()) {
        col = static_cast<uint16_t>(b.active_line_buf.size());
    }
    b.cur_col = col;
    s_host_cur_doc_row = row;
    s_host_cur_col = col;
    size_t len = std::min(b.active_line_buf.size(), (size_t)MAX_LINE_CHARS);
    std::memcpy(s_host_active_line_buf, b.active_line_buf.data(), len);
    s_host_active_line_buf[len] = '\0';
    s_host_active_line_len = static_cast<uint16_t>(len);
}

static void host_get_geometry(uint8_t* rows, uint8_t* cols) {
    int r = 24, c = 80;
    get_active_dims(r, c);
    if (rows) *rows = static_cast<uint8_t>(r);
    if (cols) *cols = static_cast<uint8_t>(c);
}

static void host_putc(char c) {
    hal_console_putc(c);
}

static void host_print_str(const char* str) {
    if (str) hal_console_puts(str);
}

static int host_get_key() {
    int k = hal_keyboard_get_key();
    if (k == 0) return 0;
    switch (k) {
        case KEY_UP:          return 256;
        case KEY_DOWN:        return 257;
        case KEY_LEFT:        return 258;
        case KEY_RIGHT:       return 259;
        case KEY_HOME:        return 260;
        case KEY_END:         return 261;
        case KEY_PGUP:        return 262;
        case KEY_PGDN:        return 263;
        case KEY_INS:         return 264;
        case KEY_SHIFT_UP:    return 265;
        case KEY_SHIFT_DOWN:  return 266;
        case KEY_DEL:         return 127;
        default:              return k;
    }
}

static int host_check_key() {
    return hal_keyboard_check_key();
}

static void host_locate(uint8_t row, uint8_t col) {
    hal_console_locate(row, col);
}

static void host_hide_cursor() {
    hal_console_set_cursor_vis(false);
}

static void host_show_cursor() {
    hal_console_set_cursor_vis(true);
}

static void host_set_status_msg(const char* msg) {
    (void)msg;
}

static void host_redraw_screen() {
    clear_screen();
    render_all_lines();
}

static void host_render_status_bar() {
    render_status_bar();
}

static void host_modal_alert(const char* title, const char* msg1,
                             const char* msg2) {
    modal_alert(title ? title : "", msg1 ? msg1 : "", msg2 ? msg2 : "");
}

static int host_modal_confirm(const char* title, const char* msg,
                              const char* btn1, const char* btn2) {
    (void)btn1; (void)btn2;
    return modal_confirm(title ? title : "", msg ? msg : "", "");
}

static int host_get_block_bounds(uint16_t* r1, uint16_t* c1,
                                 uint16_t* r2, uint16_t* c2) {
    if (get_block_mode() == BLOCK_OFF) return 0;
    size_t sr = 0, sc = 0, er = 0, ec = 0;
    get_norm_bounds(sr, sc, er, ec);
    if (r1) *r1 = static_cast<uint16_t>(sr);
    if (c1) *c1 = static_cast<uint16_t>(sc);
    if (r2) *r2 = static_cast<uint16_t>(er);
    if (c2) *c2 = static_cast<uint16_t>(ec);
    return 1;
}

static const char* host_get_doc_filename() {
    auto& b = get_buffer();
    return b.current_filename.c_str();
}

static int host_save_file_dialog(char* dest, size_t max_len) {
    if (!dest || max_len == 0) return 0;
    std::string prefill = dest;
    auto opt = ui_browser_save_dialog(prefill);
    if (!opt.has_value() || opt->empty()) {
        dest[0] = '\0';
        return 0;
    }
    size_t len = opt->size();
    if (len >= max_len) len = max_len - 1;
    std::memcpy(dest, opt->data(), len);
    dest[len] = '\0';
    return 1;
}

static const se_host_api_t s_host_api = {
    sizeof(se_host_api_t),
    SE_PLUGIN_ABI_VERSION,
    0,
    host_fetch_line,
    host_store_line,
    host_insert_line,
    host_delete_line,
    host_clear_document,
    host_get_total_lines,
    s_host_active_line_buf,
    &s_host_active_line_len,
    &s_host_cur_doc_row,
    &s_host_cur_col,
    &s_host_doc_modified,
    host_get_cursor,
    host_set_cursor,
    host_get_geometry,
    host_putc,
    host_print_str,
    host_get_key,
    host_check_key,
    host_locate,
    host_hide_cursor,
    host_show_cursor,
    host_set_status_msg,
    host_redraw_screen,
    host_render_status_bar,
    host_modal_alert,
    host_modal_confirm,
    host_get_block_bounds,
    host_get_doc_filename,
    host_save_file_dialog
};

void plugin_init_registry() {
    for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
        s_slots[i] = PluginSlot{};
    }
}

int plugin_load_so_into_slot(int slot, const char* so_path) {
    if (slot < 0 || slot >= PLUGIN_MAX_SLOTS ||
        !so_path || so_path[0] == '\0') {
        return -1;
    }
    dlerror();
    void* handle = dlopen(so_path, RTLD_NOW | RTLD_LOCAL);
    if (!handle) {
        return -1;
    }
    dlerror();
    auto get_desc = reinterpret_cast<se_plugin_get_desc_fn>(
        dlsym(handle, SE_PLUGIN_ENTRY_SYM));
    const char* err = dlerror();
    if (err != nullptr || !get_desc) {
        dlclose(handle);
        return -1;
    }
    const se_plugin_desc_t* desc = get_desc();
    if (!desc || desc->magic != SE_PLUGIN_MAGIC ||
        desc->abi_version != SE_PLUGIN_ABI_VERSION || !desc->execute) {
        dlclose(handle);
        return -1;
    }

    if (s_slots[slot].dl_handle) {
        dlclose(s_slots[slot].dl_handle);
        s_slots[slot].dl_handle = nullptr;
    }
    s_slots[slot].dl_handle = handle;
    s_slots[slot].desc = desc;
    s_slots[slot].so_path = so_path;
    s_slots[slot].is_builtin = false;
    struct stat st;
    if (stat(so_path, &st) == 0) {
        s_slots[slot].file_size = static_cast<size_t>(st.st_size);
    } else {
        s_slots[slot].file_size = 0;
    }
    s_slots[slot].name = desc->name;
    dlerror();
    auto get_ver = reinterpret_cast<se_plugin_get_ver_fn>(
        dlsym(handle, SE_PLUGIN_VER_SYM));
    const char* ver_str =
        (dlerror() == nullptr && get_ver) ? get_ver() : nullptr;
    s_slots[slot].version = (ver_str && ver_str[0]) ? ver_str : "--";
    s_slots[slot].capabilities = desc->capabilities;
    s_slots[slot].active = true;
    return slot;
}

int plugin_load_so(const char* so_path) {
    if (!so_path || so_path[0] == '\0') return -1;
    for (int slot = 0; slot < PLUGIN_MAX_SLOTS; ++slot) {
        if (!s_slots[slot].active) {
            return plugin_load_so_into_slot(slot, so_path);
        }
    }
    return -1;
}

void plugin_unload_slot(int slot) {
    if (slot >= 0 && slot < PLUGIN_MAX_SLOTS && s_slots[slot].active) {
        if (s_slots[slot].dl_handle) {
            dlclose(s_slots[slot].dl_handle);
            s_slots[slot].dl_handle = nullptr;
        }
        s_slots[slot].desc = nullptr;
        s_slots[slot].active = false;
        s_slots[slot].is_builtin = false;
        s_slots[slot].file_size = 0;
        s_slots[slot].so_path.clear();
        s_slots[slot].name.clear();
        s_slots[slot].capabilities = 0;
    }
}

void plugin_cleanup() {
    for (int slot = 0; slot < PLUGIN_MAX_SLOTS; ++slot) {
        plugin_unload_slot(slot);
    }
}

int plugin_exec_slot(int slot, int action) {
    if (slot < 0 || slot >= PLUGIN_MAX_SLOTS ||
        !s_slots[slot].active || !s_slots[slot].desc) {
        return -1;
    }
    const auto* desc = s_slots[slot].desc;
    auto& b = get_buffer();
    pack_line(b.cur_row);
    unpack_line(b.cur_row);

    s_host_cur_doc_row = static_cast<uint16_t>(b.cur_row);
    s_host_cur_col = static_cast<uint16_t>(b.cur_col);
    s_host_doc_modified = static_cast<uint8_t>(b.file_modified);
    size_t len = std::min(b.active_line_buf.size(), (size_t)MAX_LINE_CHARS);
    std::memcpy(s_host_active_line_buf, b.active_line_buf.data(), len);
    s_host_active_line_buf[len] = '\0';
    s_host_active_line_len = static_cast<uint16_t>(len);

    int res = 0;
    if (action == 0) {
        if (desc->execute) {
            res = desc->execute(&s_host_api, nullptr);
        }
    } else if (action == 1) {
        if (desc->about) {
            res = desc->about(&s_host_api, nullptr);
        } else {
            std::string desc_title = "About " + std::string(desc->name);
            modal_alert(desc_title, desc->description,
                        "Native Linux Dynamic Shared Object");
        }
    } else if (action == 2) {
        if (desc->config) {
            res = desc->config(&s_host_api, nullptr);
        } else {
            modal_alert("Configuration",
                        "This plugin has no configurable settings.",
                        "Default parameters are active.");
        }
    }

    if (res == SE_PLUGIN_LINE_MOD) {
        b.active_line_buf.assign(s_host_active_line_buf,
                                 s_host_active_line_len);
        b.active_line_dirty = 1;
        b.file_modified = 1;
        pack_line(b.cur_row);
        render_line(b.cur_row);
        render_status_bar();
    } else if (res == SE_PLUGIN_DOC_MOD) {
        b.file_modified = 1;
        pack_line(b.cur_row);
        unpack_line(b.cur_row);
        clear_screen();
        render_all_lines();
    } else if (s_host_doc_modified && !b.file_modified) {
        b.file_modified = 1;
    }
    return res;
}

static int resolve_so_path(const std::string& name, std::string& out_path) {
    if (name.empty()) return -1;
    if (name.find('/') != std::string::npos) {
        if (access(name.c_str(), R_OK) == 0) {
            out_path = name;
            return 0;
        }
        return -1;
    }
    std::string base = name;
    size_t dot = base.rfind('.');
    if (dot != std::string::npos) {
        base = base.substr(0, dot);
    }
    for (char& c : base) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c + 32);
    }

    std::string sp = s_plugin_search_path;
    size_t start = 0;
    while (start < sp.size()) {
        size_t end = sp.find(':', start);
        if (end == std::string::npos) end = sp.size();
        std::string dir = sp.substr(start, end - start);
        start = end + 1;
        while (!dir.empty() && (dir.front() == ' ' || dir.front() == '\t')) {
            dir.erase(dir.begin());
        }
        while (!dir.empty() && (dir.back() == ' ' || dir.back() == '\t')) {
            dir.pop_back();
        }
        if (!dir.empty()) {
            if (name.find(".so") != std::string::npos) {
                std::string probe = dir + "/" + name;
                if (access(probe.c_str(), R_OK) == 0) {
                    out_path = probe;
                    return 0;
                }
            }
            std::string probe = dir + "/" + base + ".so";
            if (access(probe.c_str(), R_OK) == 0) {
                out_path = probe;
                return 0;
            }
        }
    }
    return -1;
}

int plugin_cfg_save() {
    const char* cfg_path = "plugins/PLUGIN.CFG";
    if (access("plugins", F_OK) != 0) {
        cfg_path = "PLUGIN.CFG";
    }
    std::FILE* fp = std::fopen(cfg_path, "w");
    if (!fp) {
        fp = std::fopen("PLUGIN.CFG", "w");
    }
    if (!fp) return -1;

    std::fprintf(fp, "# Linux Screen Editor (SE) Plugin Configuration\n");
    std::fprintf(fp, "SEARCH_PATH=%s\n", s_plugin_search_path.c_str());
    std::fprintf(fp, "AUTO_PROBE=%u\n\n", s_plugin_auto_probe ? 1 : 0);

    for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
        if (s_slots[i].active && !s_slots[i].so_path.empty()) {
            size_t slash = s_slots[i].so_path.rfind('/');
            std::string fname = (slash != std::string::npos) ?
                s_slots[i].so_path.substr(slash + 1) : s_slots[i].so_path;
            std::fprintf(fp, "SLOT%d=%s\n", i, fname.c_str());
        } else {
            std::fprintf(fp, "SLOT%d=\n", i);
        }
    }

    std::fclose(fp);
    return 0;
}

void plugin_autoload_mgr() {
    std::FILE* fp = std::fopen("plugins/PLUGIN.CFG", "r");
    if (!fp) {
        fp = std::fopen("PLUGIN.CFG", "r");
    }
    if (!fp) {
        return;
    }
    char line[128];
        while (std::fgets(line, sizeof(line), fp)) {
            char* p = line;
            while (*p == ' ' || *p == '\t') p++;
            if (*p == '#' || *p == ';' || *p == '\r' ||
                *p == '\n' || *p == '\0') {
                continue;
            }
            if (std::strncmp(p, "SEARCH_PATH=", 12) == 0) {
                char* val = p + 12;
                char* end = val + std::strlen(val);
                while (end > val && (*(end - 1) == '\r' ||
                                     *(end - 1) == '\n' ||
                                     *(end - 1) == ' ' ||
                                     *(end - 1) == '\t')) {
                    end--;
                    *end = '\0';
                }
                if (std::strcmp(val, "default") == 0 || *val == '\0') {
                    s_plugin_search_path = "plugins:./plugins:.";
                } else {
                    s_plugin_search_path = val;
                }
                continue;
            }
            if (std::strncmp(p, "AUTO_PROBE=", 11) == 0) {
                char* val = p + 11;
                while (*val == ' ' || *val == '\t') val++;
                s_plugin_auto_probe = (*val == '1' || *val == 'y' ||
                                       *val == 'Y') ? 1 : 0;
                continue;
            }
            if (std::strncmp(p, "SLOT", 4) == 0 &&
                p[4] >= '0' && p[4] <= '9') {
                int slot = p[4] - '0';
                char* eq = p + 5;
                if (*eq >= '0' && *eq <= '9') {
                    slot = slot * 10 + (*eq - '0');
                    eq++;
                }
                if (*eq == '=' && slot < PLUGIN_MAX_SLOTS) {
                    char* name = eq + 1;
                    char* end = name + std::strlen(name);
                    while (end > name && (*(end - 1) == '\r' ||
                                          *(end - 1) == '\n' ||
                                          *(end - 1) == ' ' ||
                                          *(end - 1) == '\t' ||
                                          *(end - 1) == 0x1A)) {
                        end--;
                        *end = '\0';
                    }
                    char* comma = std::strchr(name, ',');
                    if (comma) {
                        *comma = '\0';
                        end = comma;
                        while (end > name && (*(end - 1) == ' ' ||
                                              *(end - 1) == '\t')) {
                            end--;
                            *end = '\0';
                        }
                    }
                    if (*name != '\0') {
                        std::string resolved;
                        if (resolve_so_path(name, resolved) == 0) {
                            plugin_load_so_into_slot(slot, resolved.c_str());
                        }
                    }
                }
            }
        }
        std::fclose(fp);

    if (s_plugin_auto_probe) {
        std::string resolved;
        if (!s_slots[0].active) {
            if (resolve_so_path("wordcnt.so", resolved) == 0) {
                plugin_load_so_into_slot(0, resolved.c_str());
            }
        }
        if (!s_slots[1].active) {
            if (resolve_so_path("rot13.so", resolved) == 0) {
                plugin_load_so_into_slot(1, resolved.c_str());
            }
        }
        if (!s_slots[2].active) {
            if (resolve_so_path("beautify.so", resolved) == 0) {
                plugin_load_so_into_slot(2, resolved.c_str());
            }
        }
        if (!s_slots[3].active) {
            if (resolve_so_path("markdown.so", resolved) == 0) {
                plugin_load_so_into_slot(3, resolved.c_str());
            }
        }
    }
}

void show_plugin_palette_ctx(int ctx) {
    int active_indices[PLUGIN_MAX_SLOTS];
    int num_items = 0;
    for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
        if (s_slots[i].active && s_slots[i].desc) {
            active_indices[num_items++] = i;
        }
    }

    if (num_items == 0) {
        modal_alert("Plugin Palette", "No plugins are currently loaded.",
                    "Use Ctrl+Z to load dynamic plugins.");
        return;
    }

    int active_rows = 24, active_cols = 80;
    get_active_dims(active_rows, active_cols);
    int max_vis = (active_rows >= 32) ? PLUGIN_MAX_SLOTS : 8;
    int vis_rows = (num_items > max_vis) ? max_vis : num_items;
    int width = 50;
    int height = vis_rows + 6;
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
            title = "          All Available Installed Plugins       ";
            break;
    }

    int selected = 0;
    int scroll_top = 0;
    hal_console_set_cursor_vis(false);

    for (;;) {
        if (selected < scroll_top) {
            scroll_top = selected;
        } else if (selected >= scroll_top + vis_rows) {
            scroll_top = selected - vis_rows + 1;
        }

        modal_draw_frame(top, left, width, height, title);

        for (int i = 0; i < vis_rows; ++i) {
            char line_buf[64];
            int item_idx = scroll_top + i;
            int slot_idx = active_indices[item_idx];
            const auto* desc = s_slots[slot_idx].desc;
            std::snprintf(line_buf, sizeof(line_buf),
                          "%c[%02d] %-12.12s%-30.30s",
                          (item_idx == selected) ? '>' : ' ',
                          slot_idx,
                          desc->name,
                          desc->description);
            modal_draw_row_left(top + 3 + i, left, width, line_buf);
        }

        modal_draw_horiz_border(top + 3 + vis_rows, left, width);
        modal_draw_row_centered(
            top + 4 + vis_rows, left, width,
            " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ");
        hal_console_flush();

        int k;
        while ((k = hal_keyboard_get_key()) == 0) {
            usleep(5000);
        }

        if (k == KEY_ESC || k == KEY_CTRL_P || k == 'q' || k == 'Q') {
            if (get_is_splash_screen() == 0) {
                hal_console_set_cursor_vis(true);
                clear_screen();
                render_all_lines();
            }
            return;
        }

        if (k == KEY_UP) {
            selected = (selected > 0) ? selected - 1 : num_items - 1;
            continue;
        }
        if (k == KEY_DOWN || k == KEY_TAB) {
            selected = (selected + 1) % num_items;
            continue;
        }

        if (k >= '0' && k <= '9') {
            int target_slot = k - '0';
            for (int i = 0; i < num_items; ++i) {
                if (active_indices[i] == target_slot) {
                    selected = i;
                    k = KEY_ENTER;
                    break;
                }
            }
        }

        if (k == KEY_ENTER || k == 10 || k == 13) {
            int slot_to_exec = active_indices[selected];
            while (host_check_key()) {
                int ch = hal_keyboard_get_key();
                if (ch != '\r' && ch != '\n' && ch != KEY_ENTER && ch > 0) {
                    break;
                }
            }
            if (get_is_splash_screen() == 0) {
                hal_console_set_cursor_vis(true);
            }
            int res = plugin_exec_slot(slot_to_exec, 0);
            if (res == KEY_CTRL_Q || res == 17) {
                if (modal_confirm_save_changes() != MODAL_RES_CANCEL) {
                    set_exit_flag(1);
                    return;
                }
            }
            if (get_is_splash_screen() == 0) {
                hal_console_set_cursor_vis(true);
                clear_screen();
                render_all_lines();
            }
            return;
        }
    }
}

void show_plugin_palette() {
    int ctx = get_is_splash_screen() ? PLUG_CTX_SPLASH : PLUG_CTX_EDITOR;
    show_plugin_palette_ctx(ctx);
}

void plugin_manager_ui() {
    int selected = 0;
    int scroll_top = 0;

    hal_console_set_cursor_vis(false);

    for (;;) {
        int active_rows = 24, active_cols = 80;
        get_active_dims(active_rows, active_cols);
        int vis_rows = (active_rows >= 32) ? PLUGIN_MAX_SLOTS : 8;
        if (vis_rows >= PLUGIN_MAX_SLOTS) {
            scroll_top = 0;
        } else if (selected < scroll_top) {
            scroll_top = selected;
        } else if (selected >= scroll_top + vis_rows) {
            scroll_top = selected - vis_rows + 1;
        }

        size_t active_count = 0;
        for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
            if (s_slots[i].active) {
                active_count++;
            }
        }

        std::vector<std::string> lines(8 + vis_rows);
        char buf[128];
        lines[0] = "              SE - Plugin Manager "
                   "(64-Bit Dynamic Shared Objects)";
        lines[1] = "";

        std::snprintf(buf, sizeof(buf),
                      "   Search: [%-32.32s]               Loaded: [%u/16]",
                      s_plugin_search_path.c_str(),
                      static_cast<unsigned>(active_count));
        lines[2] = buf;
        lines[3] = "";

        lines[4] = "  Slot  Plugin Name  Ver    Type Size    Exec Mode  "
                   "Capabilities  Status  ";
        lines[5] = "  -----+------------+------+----+-------+----------+"
                   "-------------+--------";

        for (int row = 0; row < vis_rows; ++row) {
            int i = scroll_top + row;
            if (s_slots[i].active) {
                const char* name_str =
                    (s_slots[i].desc && s_slots[i].desc->name[0]) ?
                    s_slots[i].desc->name : s_slots[i].name.c_str();
                const char* ver_str = s_slots[i].version.empty() ?
                                      "--" : s_slots[i].version.c_str();
                const char* type_str = s_slots[i].is_builtin ?
                                       "BLTN" : "SO";
                const char* mode_str = s_slots[i].is_builtin ?
                                       "BUILTIN" : "SHARED LIB";
                char size_str[24] = "--";
                if (s_slots[i].file_size > 0) {
                    std::snprintf(size_str, sizeof(size_str), "%luB",
                        static_cast<unsigned long>(s_slots[i].file_size));
                }
                const char* cap_str = "Standard";
                if (s_slots[i].desc) {
                    uint16_t caps = s_slots[i].desc->capabilities;
                    if ((caps & 0x0004) && (caps & 0x0008)) {
                        cap_str = "Doc, Modal";
                    } else if (caps & 0x0004) {
                        cap_str = "Doc Mutate";
                    } else if (caps & 0x0008) {
                        cap_str = "Modal UI";
                    } else if (caps & 0x0001) {
                        cap_str = "Filter";
                    } else if (caps & 0x0002) {
                        cap_str = "Read Only";
                    }
                }
                std::snprintf(buf, sizeof(buf),
                              "  %c[%02d] %-12.12s %-6.6s %-4.4s %-7.7s "
                              "%-10.10s %-13.13s [Ready] ",
                              (i == selected) ? '>' : ' ',
                              i,
                              name_str,
                              ver_str,
                              type_str,
                              size_str,
                              mode_str,
                              cap_str);
            } else {
                std::snprintf(buf, sizeof(buf),
                              "  %c[%02d] %-12.12s %-6.6s %-4.4s %-7.7s "
                              "%-10.10s %-13.13s [Free]  ",
                              (i == selected) ? '>' : ' ',
                              i,
                              "(empty slot)",
                              "--",
                              "--",
                              "--",
                              "--",
                              "--");
            }
            lines[6 + row] = buf;
        }

        lines[6 + vis_rows] = "";
        lines[7 + vis_rows] =
            " [Up/Dn]=Sel   [L]=Load   [U]=Unload   [P]=Path   "
            "[S]=Save Config   [Q]=Exit";

        render_centered_text_block(lines, 75);
        hal_console_flush();

        int k;
        while ((k = hal_keyboard_get_key()) == 0) {
            usleep(5000);
        }

        if (k == KEY_ESC || k == 'q' || k == 'Q') {
            break;
        }

        if (k == KEY_UP) {
            selected = (selected > 0) ? selected - 1 : (PLUGIN_MAX_SLOTS - 1);
        } else if (k == KEY_DOWN || k == KEY_TAB) {
            selected = (selected + 1) % PLUGIN_MAX_SLOTS;
        } else if (k >= '0' && k <= '9') {
            selected = k - '0';
        } else if (k == 'u' || k == 'U') {
            plugin_unload_slot(selected);
        } else if (k == 'l' || k == 'L') {
            auto path_opt = ui_browser_load_plugin_dialog();
            if (path_opt && !path_opt->empty()) {
                std::string resolved;
                const char* to_load = path_opt->c_str();
                if (resolve_so_path(*path_opt, resolved) == 0) {
                    to_load = resolved.c_str();
                }
                if (plugin_load_so_into_slot(selected, to_load) < 0) {
                    const char* err = dlerror();
                    modal_alert("Load Failed", "Could not load shared object.",
                                err ? err : "Unknown error");
                }
            }
        } else if (k == 'p' || k == 'P') {
            char path_buf[256];
            std::strncpy(path_buf, s_plugin_search_path.c_str(),
                         sizeof(path_buf) - 1);
            path_buf[sizeof(path_buf) - 1] = '\0';
            if (modal_prompt_text("Edit Search Path", "Enter search path:",
                                  path_buf, sizeof(path_buf)) == MODAL_RES_OK) {
                if (path_buf[0] != '\0') {
                    s_plugin_search_path = path_buf;
                }
            }
        } else if (k == 's' || k == 'S') {
            int res = plugin_cfg_save();
            modal_alert("Save Plugin Configuration",
                        (res == 0) ? "[Saved to PLUGIN.CFG]" :
                                     "[Error saving PLUGIN.CFG]",
                        "");
        } else if (k == 'a' || k == 'A') {
            if (s_slots[selected].active) {
                plugin_exec_slot(selected, 1);
            }
        } else if (k == KEY_ENTER || k == 10 || k == 13) {
            if (s_slots[selected].active) {
                int res = plugin_exec_slot(selected, 0);
                if (res == KEY_CTRL_Q || res == 17) {
                    if (modal_confirm_save_changes() != MODAL_RES_CANCEL) {
                        set_exit_flag(1);
                    }
                }
                break;
            } else {
                auto path_opt = ui_browser_load_plugin_dialog();
                if (path_opt && !path_opt->empty()) {
                    std::string resolved;
                    const char* to_load = path_opt->c_str();
                    if (resolve_so_path(*path_opt, resolved) == 0) {
                        to_load = resolved.c_str();
                    }
                    if (plugin_load_so_into_slot(selected, to_load) < 0) {
                        const char* err = dlerror();
                        modal_alert("Load Failed",
                                    "Could not load shared object.",
                                    err ? err : "Unknown error");
                    }
                }
            }
        }
    }

    if (get_is_splash_screen() == 0) {
        hal_console_set_cursor_vis(true);
        clear_screen();
        render_all_lines();
    }
}

} // namespace se
