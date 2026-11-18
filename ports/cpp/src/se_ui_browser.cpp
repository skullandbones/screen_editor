// se_ui_browser.cpp - Tier 1 Full-Screen File Browser implementation
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_ui_browser.hpp"
#include "../include/se_buffer.hpp"
#include "../include/se_hal.hpp"
#include "../include/se_ui_modal.hpp"
#include "../include/se_ui_render.hpp"
#include "../include/se_fileio.hpp"
#include <filesystem>
#include <algorithm>
#include <cctype>
#include <cstring>

namespace fs = std::filesystem;

namespace se {

constexpr int BROWSER_MODE_OPEN = 0;
constexpr int BROWSER_MODE_SAVE = 1;
constexpr int BROWSER_MODE_INSERT = 2;
constexpr int BROWSER_MODE_SAVE_BLOCK = 3;
constexpr int BROWSER_MODE_LOAD_PLUGIN = 4;

constexpr size_t MAX_BROWSER_FILES = 256;

static int g_browser_target_line = 0;

int get_browser_target_line() {
    return g_browser_target_line;
}

void set_browser_target_line(int line) {
    g_browser_target_line = line;
}

static void split_filename_and_line(const std::string& input,
                                    std::string& out_path, int& out_line) {
    size_t colon = input.rfind(':');
    if (colon != std::string::npos && colon > 0 && colon + 1 < input.size()) {
        std::string suffix = input.substr(colon + 1);
        bool all_digits = !suffix.empty() &&
            std::all_of(suffix.begin(), suffix.end(), ::isdigit);
        if (all_digits) {
            try {
                int n = std::stoi(suffix);
                if (n > 0) {
                    out_path = input.substr(0, colon);
                    out_line = n;
                    return;
                }
            } catch (...) {}
        }
    }
    out_path = input;
    out_line = 0;
}

static bool match_wildcard(std::string_view pattern, std::string_view text) {
    size_t pi = 0, ti = 0;
    size_t star_p = std::string_view::npos;
    size_t star_t = 0;

    while (ti < text.size()) {
        if (pi < pattern.size() &&
            (pattern[pi] == '?' ||
             std::tolower(static_cast<unsigned char>(pattern[pi])) ==
             std::tolower(static_cast<unsigned char>(text[ti])))) {
            pi++;
            ti++;
        } else if (pi < pattern.size() && pattern[pi] == '*') {
            star_p = pi;
            pi++;
            star_t = ti;
        } else if (star_p != std::string_view::npos) {
            pi = star_p + 1;
            star_t++;
            ti = star_t;
        } else {
            return false;
        }
    }
    while (pi < pattern.size() && pattern[pi] == '*') {
        pi++;
    }
    return pi == pattern.size();
}

static bool is_filter_spec(const std::string& input) {
    if (input.empty()) return false;
    if (input.find('*') != std::string::npos ||
        input.find('?') != std::string::npos) {
        return true;
    }
    if (input.size() == 2 && input[1] == ':') return true;
    if (input.size() >= 2 && input.back() == ':') {
        bool all_digits = true;
        for (size_t i = 0; i < input.size() - 1; ++i) {
            if (!std::isdigit(static_cast<unsigned char>(input[i]))) {
                all_digits = false;
                break;
            }
        }
        if (all_digits) return true;
    }
    return false;
}

static std::vector<std::string> scan_filtered_files(
    const std::string& dir_path, const std::string& filter_spec) {
    auto raw_list = hal_storage_list_dir(dir_path, MAX_BROWSER_FILES);
    std::string pat = filter_spec;
    size_t colon = pat.rfind(':');
    if (colon != std::string::npos && colon + 1 < pat.size()) {
        pat = pat.substr(colon + 1);
    }
    if (pat.empty() || pat == "*.*" || pat == "*") {
        return raw_list;
    }
    std::vector<std::string> filtered;
    for (const auto& name : raw_list) {
        if (name == "../" || (!name.empty() && name.back() == '/') ||
            match_wildcard(pat, name)) {
            filtered.push_back(name);
        }
    }
    return filtered;
}

static void render_browser_prompt(int prompt_row, int left_pad, int box_width,
                                  int mode, const std::string& input_buf,
                                  size_t input_pos, bool focus_grid) {
    const char* prompt_txt = (mode == BROWSER_MODE_LOAD_PLUGIN)
        ? "Load Plugin (.so):"
        : ((mode == BROWSER_MODE_SAVE || mode == BROWSER_MODE_SAVE_BLOCK)
            ? "Enter filename to save:"
            : (mode == BROWSER_MODE_INSERT)
                ? "Enter filename to insert:"
                : "Enter filename to open:");

    size_t scroll_off = 0;
    if (input_pos >= static_cast<size_t>(box_width)) {
        scroll_off = input_pos - box_width + 1;
    }

    std::string box_str;
    box_str.reserve(box_width);
    for (int i = 0; i < box_width; ++i) {
        size_t idx = scroll_off + i;
        if (idx < input_buf.size()) {
            box_str.push_back(input_buf[idx]);
        } else {
            box_str.push_back(' ');
        }
    }

    const char* mode_hint = focus_grid
        ? "]  [TAB]=Edit Name  [Enter]=OK"
        : "]  [TAB]=Select File          ";

    hal_console_locate(prompt_row, 1);
    hal_console_putc('~');
    for (int i = 0; i < left_pad; ++i) hal_console_putc(' ');
    hal_console_set_attr(ATTR_INVERSE);
    hal_console_puts(prompt_txt);
    hal_console_set_attr(ATTR_NORMAL);
    hal_console_puts(" [");
    hal_console_puts(box_str);
    hal_console_puts(mode_hint);
    hal_console_clear_eol();

    if (focus_grid) {
        hal_console_set_cursor_vis(false);
    } else {
        int prompt_col = left_pad + static_cast<int>(std::strlen(prompt_txt)) +
                         4 + static_cast<int>(input_pos - scroll_off);
        hal_console_locate(prompt_row, prompt_col);
        hal_console_set_cursor_vis(true);
    }
}

static void reposition_hl_on(const std::string& target_name,
                             const std::vector<std::string>& files,
                             size_t& grid_sel, size_t& cur_page,
                             size_t page_items, bool& focus_grid,
                             std::string& input_buf, size_t& input_pos) {
    if (!target_name.empty()) {
        for (size_t i = 0; i < files.size(); ++i) {
            if (files[i] == target_name) {
                grid_sel = i;
                cur_page = (page_items > 0) ? i / page_items : 0;
                focus_grid = true;
                input_buf = files[grid_sel];
                input_pos = input_buf.size();
                return;
            }
        }
    }
    if (!files.empty()) {
        if (grid_sel >= files.size()) grid_sel = files.size() - 1;
        cur_page = (page_items > 0) ? grid_sel / page_items : 0;
        focus_grid = true;
        input_buf = files[grid_sel];
        input_pos = input_buf.size();
    } else {
        grid_sel = 0;
        cur_page = 0;
        focus_grid = false;
        input_buf.clear();
        input_pos = 0;
    }
}

static void browser_linux_delete(
    const std::string& current_dir, const std::string& filter_spec,
    std::vector<std::string>& files, size_t& grid_sel, size_t& cur_page,
    size_t page_items, bool& focus_grid, std::string& input_buf,
    size_t& input_pos) {
    if (grid_sel >= files.size()) return;
    std::string entry_name = files[grid_sel];
    if (entry_name == "../") return;

    if (!entry_name.empty() && entry_name.back() == '/') {
        std::string msg1 = " Delete directory: " + entry_name + "?";
        if (modal_confirm_50x7(
                "Delete Directory", msg1,
                "Directory must be empty. Cannot be undone.") !=
            MODAL_RES_YES) {
            return;
        }
        std::string clean = entry_name.substr(0, entry_name.size() - 1);
        std::string full = current_dir + "/" + clean;
        std::error_code ec;
        if (!fs::remove(full, ec)) {
            modal_alert("Directory Deletion Failed",
                        "Directory is not empty or access denied.", "");
            return;
        }
    } else {
        std::string msg1 = " Delete file: " + entry_name + "?";
        if (modal_confirm_50x7(
                "Delete File", msg1,
                "This action is permanent and cannot be undone.") !=
            MODAL_RES_YES) {
            return;
        }
        std::string full = current_dir + "/" + entry_name;
        std::error_code ec;
        if (!fs::remove(full, ec)) {
            modal_alert("File Deletion Failed",
                        "File is read-only or access denied.", "");
            return;
        }
    }

    files = scan_filtered_files(current_dir, filter_spec);
    reposition_hl_on("", files, grid_sel, cur_page, page_items,
                     focus_grid, input_buf, input_pos);
}

static void browser_linux_rename(
    const std::string& current_dir, const std::string& filter_spec,
    std::vector<std::string>& files, size_t& grid_sel, size_t& cur_page,
    size_t page_items, bool& focus_grid, std::string& input_buf,
    size_t& input_pos) {
    if (grid_sel >= files.size()) return;
    std::string entry_name = files[grid_sel];
    if (entry_name == "../") return;

    if (!entry_name.empty() && entry_name.back() == '/') {
        std::string orig = entry_name.substr(0, entry_name.size() - 1);
        std::string edit_buf = orig;
        std::string desc = " Enter new name for directory '" + orig + "'";
        if (modal_prompt_input_50x7(
                "Rename Directory", desc, "| New name: [",
                "| [Enter]=Rename                [ESC]=Cancel     |",
                edit_buf, 256) != MODAL_RES_YES) {
            return;
        }
        if (edit_buf.empty() || edit_buf == orig) return;
        std::string old_p = current_dir + "/" + orig;
        std::string new_p = current_dir + "/" + edit_buf;
        if (fs::exists(new_p)) {
            if (modal_confirm_50x7(
                    "Overwrite Directory",
                    " Directory already exists. Overwrite?",
                    "Existing contents will be replaced.") != MODAL_RES_YES) {
                return;
            }
        }
        std::error_code ec;
        fs::rename(old_p, new_p, ec);
        if (ec) {
            modal_alert("Directory Rename Failed",
                        "Target exists, read-only, or access denied.", "");
            return;
        }
        files = scan_filtered_files(current_dir, filter_spec);
        reposition_hl_on(edit_buf + "/", files, grid_sel, cur_page,
                         page_items, focus_grid, input_buf, input_pos);
    } else {
        std::string edit_buf = entry_name;
        std::string desc = " Enter new filename for '" + entry_name + "'";
        if (modal_prompt_input_50x7(
                "Rename File", desc, "| New name: [",
                "| [Enter]=Rename                [ESC]=Cancel     |",
                edit_buf, 256) != MODAL_RES_YES) {
            return;
        }
        if (edit_buf.empty() || edit_buf == entry_name) return;
        std::string old_p = current_dir + "/" + entry_name;
        std::string new_p = current_dir + "/" + edit_buf;
        if (fs::exists(new_p)) {
            if (modal_confirm_50x7(
                    "Overwrite File", " File already exists. Overwrite?",
                    "Existing contents will be replaced.") != MODAL_RES_YES) {
                return;
            }
        }
        std::error_code ec;
        fs::rename(old_p, new_p, ec);
        if (ec) {
            modal_alert("File Rename Failed",
                        "Target exists, read-only, or access denied.", "");
            return;
        }
        files = scan_filtered_files(current_dir, filter_spec);
        reposition_hl_on(edit_buf, files, grid_sel, cur_page, page_items,
                         focus_grid, input_buf, input_pos);
    }
}

static void browser_linux_copy(
    const std::string& current_dir, const std::string& filter_spec,
    std::vector<std::string>& files, size_t& grid_sel, size_t& cur_page,
    size_t page_items, bool& focus_grid, std::string& input_buf,
    size_t& input_pos) {
    if (grid_sel >= files.size()) return;
    std::string entry_name = files[grid_sel];
    if (entry_name == "../" ||
        (!entry_name.empty() && entry_name.back() == '/')) {
        return;
    }

    std::string default_dest;
    size_t dot = entry_name.rfind('.');
    if (dot != std::string::npos && dot > 0) {
        default_dest = entry_name.substr(0, dot) + ".BAK";
    } else {
        default_dest = entry_name + ".BAK";
    }

    if (modal_prompt_input_50x7(
            "Copy File", " Enter destination copy filename",
            "| Copy to:  [",
            "| [Enter]=Copy                  [ESC]=Cancel     |",
            default_dest, 256) != MODAL_RES_YES) {
        return;
    }
    if (default_dest.empty()) return;

    std::string src_p = current_dir + "/" + entry_name;
    std::string dst_p = current_dir + "/" + default_dest;
    if (src_p == dst_p) return;

    if (fs::exists(dst_p)) {
        if (modal_confirm_50x7(
                "Overwrite File", " File already exists. Overwrite?",
                "Existing contents will be replaced.") != MODAL_RES_YES) {
            return;
        }
    }

    std::error_code ec;
    fs::copy_file(src_p, dst_p, fs::copy_options::overwrite_existing, ec);
    if (ec) {
        modal_alert("File Copy Failed",
                    "Disk full, read-only, or access denied.", "");
        return;
    }
    files = scan_filtered_files(current_dir, filter_spec);
    reposition_hl_on(default_dest, files, grid_sel, cur_page, page_items,
                     focus_grid, input_buf, input_pos);
}

static void browser_linux_newdir(
    const std::string& current_dir, const std::string& filter_spec,
    std::vector<std::string>& files, size_t& grid_sel, size_t& cur_page,
    size_t page_items, bool& focus_grid, std::string& input_buf,
    size_t& input_pos) {
    std::string dir_buf;
    if (modal_prompt_input_50x7(
            "Create Directory", " Enter new directory name to create",
            "| Directory: [",
            "| [Enter]=Create                [ESC]=Cancel     |",
            dir_buf, 256) != MODAL_RES_YES) {
        return;
    }
    if (dir_buf.empty()) return;

    std::string full_p = current_dir + "/" + dir_buf;
    std::error_code ec;
    if (!fs::create_directory(full_p, ec)) {
        modal_alert("Create Directory Failed",
                    "Directory exists, invalid name, or access denied.", "");
        return;
    }
    std::string final_entry = dir_buf + "/";
    files = scan_filtered_files(current_dir, filter_spec);
    reposition_hl_on(final_entry, files, grid_sel, cur_page, page_items,
                     focus_grid, input_buf, input_pos);
}

static std::optional<std::string> ui_browser_workspace(
    int mode, const std::string& prefill = "") {
    int prev_splash = get_is_splash_screen();
    set_is_splash_screen(1);

    std::string current_dir = ".";
    std::error_code ec;
    fs::path cp = fs::current_path(ec);
    if (!ec) current_dir = cp.string();

    std::string filter_spec = (mode == BROWSER_MODE_LOAD_PLUGIN)
        ? "*.so" : "*.*";
    auto files = scan_filtered_files(current_dir, filter_spec);
    set_browser_target_line(0);

    std::string input_buf;
    size_t input_pos = 0;

    if (mode == BROWSER_MODE_SAVE) {
        if (!prefill.empty()) {
            input_buf = prefill;
            if (input_buf.size() > MAX_FILENAME_LEN - 1) {
                input_buf.resize(MAX_FILENAME_LEN - 1);
            }
            input_pos = input_buf.size();
        } else {
            const auto& cur_name = get_buffer().current_filename;
            if (!cur_name.empty()) {
                input_buf = cur_name;
                if (input_buf.size() > MAX_FILENAME_LEN - 1) {
                    input_buf.resize(MAX_FILENAME_LEN - 1);
                }
                input_pos = input_buf.size();
            }
        }
    }

    size_t cur_page = 0;
    size_t grid_sel = 0;
    bool focus_grid = false;
    bool need_full_render = true;

    int saved_prompt_row = 20;
    int saved_left_pad = 2;
    int saved_box_width = 20;

    const char* title_prefix = (mode == BROWSER_MODE_LOAD_PLUGIN)
        ? "LOAD PLUGIN"
        : ((mode == BROWSER_MODE_SAVE)
            ? "SAVE FILE"
            : (mode == BROWSER_MODE_SAVE_BLOCK)
                ? "SAVE BLOCK"
                : (mode == BROWSER_MODE_INSERT)
                    ? "INSERT FILE"
                    : "OPEN FILE");

    while (true) {
        int active_rows = 24, active_cols = 80;
        get_active_dims(active_rows, active_cols);
        size_t rule_width = (active_cols > 2) ? active_cols - 2 : 78;
        if (rule_width < 78) rule_width = 78;

        size_t num_cols = 5;
        size_t col_width = 15;
        if (active_cols >= 160) {
            num_cols = std::clamp((rule_width - 2) / 20, size_t(5), size_t(10));
            col_width = (rule_width - 2) / num_cols;
        } else if (active_cols >= 120) {
            num_cols = 7;
            col_width = std::max(size_t(16), (rule_width - 2) / 7);
        } else if (active_cols >= 100) {
            num_cols = 5;
            col_width = (rule_width - 2) / 5;
        }

        size_t grid_w = num_cols * col_width;
        int left_pad = (rule_width > grid_w)
            ? std::max(2, static_cast<int>((rule_width - grid_w) / 2))
            : 2;

        size_t max_rows = (active_rows > 26) ? (active_rows - 12) : 12;
        size_t grid_rows = (active_rows >= 40 && max_rows < 28) ? 28 : max_rows;
        size_t page_items = num_cols * grid_rows;

        size_t total_pages = files.empty() ? 1 :
                             (files.size() + page_items - 1) / page_items;
        if (cur_page >= total_pages) cur_page = total_pages - 1;

        const char* prompt_txt = (mode == BROWSER_MODE_LOAD_PLUGIN)
            ? "Load Plugin (.so):"
            : ((mode == BROWSER_MODE_SAVE || mode == BROWSER_MODE_SAVE_BLOCK)
                ? "Enter filename to save:"
                : (mode == BROWSER_MODE_INSERT)
                    ? "Enter filename to insert:"
                    : "Enter filename to open:");

        int box_col = left_pad + static_cast<int>(std::strlen(prompt_txt)) + 4;
        int avail_box = active_cols - (box_col + 32);
        int box_width = std::clamp(avail_box, 20, 45);

        std::string double_rule(rule_width, '=');
        std::string single_rule(rule_width, '-');

        if (need_full_render) {
            for (int r = 1; r < active_rows; ++r) {
                hal_console_locate(r, 1);
                hal_console_putc('~');
                hal_console_clear_eol();
            }

            size_t page_start = cur_page * page_items;
            size_t page_files_count = (files.size() > page_start) ?
                std::min(files.size() - page_start, page_items) : 0;
            size_t actual_grid_rows = (page_files_count > 0) ?
                (page_files_count + num_cols - 1) / num_cols : 0;
            size_t file_area_rows = (page_files_count == 0) ? 2 :
                actual_grid_rows + 1;
            bool is_save = (mode == BROWSER_MODE_SAVE ||
                            mode == BROWSER_MODE_SAVE_BLOCK);
            size_t prompt_rows = 3 + (total_pages >= 2 ? 1 : 0) +
                                 (is_save ? 1 : 0);
            size_t body_rows = file_area_rows + prompt_rows;
            size_t avail_rows =
                (static_cast<size_t>(active_rows) > 4 + body_rows)
                    ? static_cast<size_t>(active_rows) - (4 + body_rows)
                    : 0;
            size_t top_pad = avail_rows / 2;

            for (size_t r = 1; r <= top_pad; ++r) {
                hal_console_locate(static_cast<int>(r), 1);
                hal_console_putc('~');
                hal_console_clear_eol();
            }

            int cur_r = static_cast<int>(top_pad) + 1;

            hal_console_locate(cur_r++, 1);
            hal_console_putc('~');
            hal_console_puts(double_rule);
            hal_console_clear_eol();

            hal_console_locate(cur_r++, 1);
            hal_console_putc('~');
            std::string title_full = std::string(title_prefix) +
                                     " (DIRECTORY - " + current_dir + ")";
            std::string title = (title_full.size() > rule_width - 4)
                ? title_full.substr(0, rule_width - 8) + "...)"
                : title_full;
            int title_spaces =
                (static_cast<size_t>(active_cols) > title.size() + 2)
                    ? std::max(1, static_cast<int>(
                        (static_cast<size_t>(active_cols) -
                         title.size()) / 2) - 1)
                    : 1;
            for (int i = 0; i < title_spaces; ++i) hal_console_putc(' ');
            hal_console_puts(title);
            hal_console_clear_eol();

            hal_console_locate(cur_r++, 1);
            hal_console_putc('~');
            hal_console_puts(double_rule);
            hal_console_clear_eol();

            if (page_files_count == 0) {
                hal_console_locate(cur_r++, 1);
                hal_console_putc('~');
                for (int i = 0; i < left_pad; ++i) hal_console_putc(' ');
                hal_console_puts("[No files found in directory]");
                hal_console_clear_eol();
            } else {
                for (size_t gr = 0; gr < actual_grid_rows; ++gr) {
                    hal_console_locate(cur_r++, 1);
                    hal_console_putc('~');
                    for (int i = 0; i < left_pad; ++i) hal_console_putc(' ');
                    for (size_t gc = 0; gc < num_cols; ++gc) {
                        size_t idx = page_start + gr * num_cols + gc;
                        if (idx < page_start + page_files_count) {
                            const std::string& fname = files[idx];
                            size_t max_text = (col_width > 2)
                                                  ? col_width - 2
                                                  : 1;
                            std::string trunc_fn;
                            if (fname.size() > max_text) {
                                if (!fname.empty() && fname.back() == '/') {
                                    trunc_fn = fname.substr(
                                                   0, max_text - 1) + "/";
                                } else {
                                    trunc_fn = fname.substr(0, max_text);
                                }
                            } else {
                                trunc_fn = fname;
                            }
                            bool is_sel = focus_grid && (idx == grid_sel);
                            if (is_sel) hal_console_set_attr(ATTR_INVERSE);
                            hal_console_puts(trunc_fn);
                            if (trunc_fn.size() < max_text) {
                                size_t diff = max_text - trunc_fn.size();
                                for (size_t p = 0; p < diff; ++p) {
                                    hal_console_putc(' ');
                                }
                            }
                            if (is_sel) hal_console_set_attr(ATTR_NORMAL);
                            hal_console_puts("  ");
                        }
                    }
                    hal_console_clear_eol();
                }
            }

            hal_console_locate(cur_r++, 1);
            hal_console_putc('~');
            hal_console_clear_eol();

            hal_console_locate(cur_r++, 1);
            hal_console_putc('~');
            hal_console_puts(single_rule);
            hal_console_clear_eol();

            if (total_pages >= 2) {
                hal_console_locate(cur_r++, 1);
                hal_console_putc('~');
                for (int i = 0; i < left_pad; ++i) hal_console_putc(' ');
                std::string page_str = "[Page " + std::to_string(cur_page + 1) +
                                       "/" + std::to_string(total_pages) +
                                       "]  <PgUp>/<PgDn>=Page";
                hal_console_puts(page_str);
                hal_console_clear_eol();
            }

            if (is_save) {
                hal_console_locate(cur_r++, 1);
                hal_console_putc('~');
                for (int i = 0; i < left_pad; ++i) hal_console_putc(' ');
                int fmt = get_buffer().file_format;
                const char* fmt_lbl = (fmt == FMT_LINUX) ? "Linux" : "CP/M";
                std::string guide = "Format: [" + std::string(fmt_lbl) +
                                    "]   [^F]=Toggle Format";
                hal_console_puts(guide);
                hal_console_clear_eol();
            }

            hal_console_locate(cur_r++, 1);
            hal_console_putc('~');
            for (int i = 0; i < left_pad; ++i) hal_console_putc(' ');
            if (focus_grid) {
                hal_console_puts(
                    "[ESC]=Cancel [D]=Del [R]=Ren [C]=Copy [N]=NewDir ");
                if (total_pages >= 2) {
                    hal_console_puts("<PgUp>/<PgDn>");
                } else {
                    hal_console_puts("Enter [path/]");
                }
            } else {
                hal_console_puts(
                    "[ESC]=Cancel  Enter [path/][pattern] to list "
                    "(e.g. src/, *.c, *.txt)");
            }
            hal_console_clear_eol();

            saved_prompt_row = cur_r++;
            saved_left_pad = left_pad;
            saved_box_width = box_width;

            render_browser_prompt(saved_prompt_row, saved_left_pad,
                                  saved_box_width, mode, input_buf,
                                  input_pos, focus_grid);

            for (int r = saved_prompt_row + 1; r < active_rows; ++r) {
                hal_console_locate(r, 1);
                hal_console_putc('~');
                hal_console_clear_eol();
            }

            render_status_bar();
            need_full_render = false;
        }

        int k = hal_keyboard_wait_key();
        if (k == 0) continue;

        if (k == KEY_ESC) {
            set_is_splash_screen(prev_splash);
            hal_console_set_cursor_vis(true);
            return std::nullopt;
        }

        if ((mode == BROWSER_MODE_SAVE || mode == BROWSER_MODE_SAVE_BLOCK) &&
            k == KEY_CTRL_F) {
            auto& b = get_buffer();
            b.file_format = (b.file_format == FMT_CPM) ? FMT_LINUX : FMT_CPM;
            need_full_render = true;
            continue;
        }

        if (focus_grid) {
            if (k == KEY_TAB) {
                focus_grid = false;
                render_browser_prompt(saved_prompt_row, saved_left_pad,
                                      saved_box_width, mode, input_buf,
                                      input_pos, focus_grid);
                need_full_render = true;
                continue;
            }
            if (k == 'd' || k == 'D') {
                browser_linux_delete(current_dir, filter_spec, files,
                                     grid_sel, cur_page, page_items,
                                     focus_grid, input_buf, input_pos);
                need_full_render = true;
                continue;
            }
            if (k == 'r' || k == 'R') {
                browser_linux_rename(current_dir, filter_spec, files,
                                     grid_sel, cur_page, page_items,
                                     focus_grid, input_buf, input_pos);
                need_full_render = true;
                continue;
            }
            if (k == 'c' || k == 'C') {
                browser_linux_copy(current_dir, filter_spec, files,
                                   grid_sel, cur_page, page_items,
                                   focus_grid, input_buf, input_pos);
                need_full_render = true;
                continue;
            }
            if (k == 'n' || k == 'N') {
                browser_linux_newdir(current_dir, filter_spec, files,
                                     grid_sel, cur_page, page_items,
                                     focus_grid, input_buf, input_pos);
                need_full_render = true;
                continue;
            }
            if (k == KEY_LEFT) {
                if (grid_sel > 0) {
                    grid_sel--;
                    cur_page = grid_sel / page_items;
                    input_buf = files[grid_sel];
                    input_pos = input_buf.size();
                    need_full_render = true;
                }
                continue;
            }
            if (k == KEY_RIGHT) {
                if (!files.empty() && grid_sel + 1 < files.size()) {
                    grid_sel++;
                    cur_page = grid_sel / page_items;
                    input_buf = files[grid_sel];
                    input_pos = input_buf.size();
                    need_full_render = true;
                }
                continue;
            }
            if (k == KEY_UP) {
                if (grid_sel >= num_cols) {
                    grid_sel -= num_cols;
                    cur_page = grid_sel / page_items;
                    input_buf = files[grid_sel];
                    input_pos = input_buf.size();
                    need_full_render = true;
                }
                continue;
            }
            if (k == KEY_DOWN) {
                if (!files.empty() && grid_sel + num_cols < files.size()) {
                    grid_sel += num_cols;
                    cur_page = grid_sel / page_items;
                    input_buf = files[grid_sel];
                    input_pos = input_buf.size();
                    need_full_render = true;
                }
                continue;
            }
            if (k == KEY_PGUP) {
                if (cur_page > 0) {
                    cur_page--;
                    grid_sel = cur_page * page_items;
                    if (grid_sel < files.size()) {
                        input_buf = files[grid_sel];
                        input_pos = input_buf.size();
                    }
                    need_full_render = true;
                }
                continue;
            }
            if (k == KEY_PGDN) {
                if (cur_page + 1 < total_pages) {
                    cur_page++;
                    grid_sel = cur_page * page_items;
                    if (grid_sel < files.size()) {
                        input_buf = files[grid_sel];
                        input_pos = input_buf.size();
                    }
                    need_full_render = true;
                }
                continue;
            }
            if (k == KEY_HOME) {
                grid_sel = 0;
                cur_page = 0;
                if (!files.empty()) {
                    input_buf = files[0];
                    input_pos = input_buf.size();
                }
                need_full_render = true;
                continue;
            }
            if (k == KEY_END) {
                if (!files.empty()) {
                    grid_sel = files.size() - 1;
                    cur_page = grid_sel / page_items;
                    input_buf = files[grid_sel];
                    input_pos = input_buf.size();
                }
                need_full_render = true;
                continue;
            }
            if (k == KEY_ENTER) {
                if (grid_sel < files.size()) {
                    std::string sel = files[grid_sel];
                    if (sel == "../") {
                        fs::path parent = fs::path(current_dir).parent_path();
                        if (!parent.empty()) current_dir = parent.string();
                        files = scan_filtered_files(current_dir, filter_spec);
                        grid_sel = 0;
                        cur_page = 0;
                        input_buf.clear();
                        input_pos = 0;
                        need_full_render = true;
                        continue;
                    } else if (!sel.empty() && sel.back() == '/') {
                        std::string sub = sel.substr(0, sel.size() - 1);
                        current_dir = current_dir + "/" + sub;
                        files = scan_filtered_files(current_dir, filter_spec);
                        grid_sel = 0;
                        cur_page = 0;
                        input_buf.clear();
                        input_pos = 0;
                        need_full_render = true;
                        continue;
                    } else {
                        bool is_base_dir = (current_dir == "." ||
                            (!ec && current_dir == cp.string()));
                        std::string full_path = is_base_dir ? sel :
                            (current_dir + "/" + sel);
                        set_is_splash_screen(prev_splash);
                        hal_console_set_cursor_vis(true);
                        return full_path;
                    }
                }
            }
        } else {
            // Focus is in input line
            if (k == KEY_TAB) {
                if (!files.empty()) {
                    focus_grid = true;
                    grid_sel = 0;
                    cur_page = 0;
                    input_buf = files[0];
                    input_pos = input_buf.size();
                }
                need_full_render = true;
                continue;
            }
            if (k == KEY_LEFT) {
                if (input_pos > 0) {
                    input_pos--;
                    render_browser_prompt(saved_prompt_row, saved_left_pad,
                                          saved_box_width, mode, input_buf,
                                          input_pos, focus_grid);
                }
                continue;
            }
            if (k == KEY_RIGHT) {
                if (input_pos < input_buf.size()) {
                    input_pos++;
                    render_browser_prompt(saved_prompt_row, saved_left_pad,
                                          saved_box_width, mode, input_buf,
                                          input_pos, focus_grid);
                }
                continue;
            }
            if (k == KEY_HOME || k == KEY_CTRL_A) {
                input_pos = 0;
                render_browser_prompt(saved_prompt_row, saved_left_pad,
                                      saved_box_width, mode, input_buf,
                                      input_pos, focus_grid);
                continue;
            }
            if (k == KEY_END || k == KEY_CTRL_E) {
                input_pos = input_buf.size();
                render_browser_prompt(saved_prompt_row, saved_left_pad,
                                      saved_box_width, mode, input_buf,
                                      input_pos, focus_grid);
                continue;
            }
            if (k == KEY_BS || k == KEY_BS_ALT || k == 8 || k == 127) {
                if (input_pos > 0) {
                    input_buf.erase(input_pos - 1, 1);
                    input_pos--;
                    render_browser_prompt(saved_prompt_row, saved_left_pad,
                                          saved_box_width, mode, input_buf,
                                          input_pos, focus_grid);
                }
                continue;
            }
            if (k == KEY_DEL) {
                if (input_pos < input_buf.size()) {
                    input_buf.erase(input_pos, 1);
                    render_browser_prompt(saved_prompt_row, saved_left_pad,
                                          saved_box_width, mode, input_buf,
                                          input_pos, focus_grid);
                }
                continue;
            }
            if (k >= 32 && k <= 126) {
                if (input_buf.size() < MAX_FILENAME_LEN - 1) {
                    input_buf.insert(input_pos, 1, static_cast<char>(k));
                    input_pos++;
                    render_browser_prompt(saved_prompt_row, saved_left_pad,
                                          saved_box_width, mode, input_buf,
                                          input_pos, focus_grid);
                }
                continue;
            }
            if (k == KEY_ENTER) {
                if (input_buf.empty()) continue;

                std::string path_part;
                int line_num = 0;
                split_filename_and_line(input_buf, path_part, line_num);

                if (is_filter_spec(path_part)) {
                    filter_spec = path_part;
                    files = scan_filtered_files(current_dir, filter_spec);
                    grid_sel = 0;
                    cur_page = 0;
                    input_buf.clear();
                    input_pos = 0;
                    need_full_render = true;
                    continue;
                }

                if (!path_part.empty() && path_part.back() == '/') {
                    current_dir = current_dir + "/" +
                                  path_part.substr(0, path_part.size() - 1);
                    files = scan_filtered_files(current_dir, filter_spec);
                    grid_sel = 0;
                    cur_page = 0;
                    input_buf.clear();
                    input_pos = 0;
                    need_full_render = true;
                    continue;
                }

                std::string full_target = path_part;
                if (path_part.find('/') == std::string::npos) {
                    std::string in_dir = current_dir + "/" +
                                         strip_drive(path_part);
                    if (hal_storage_file_exists(path_part)) {
                        full_target = path_part;
                    } else if (hal_storage_file_exists(in_dir)) {
                        full_target = in_dir;
                    } else {
                        full_target = path_part;
                    }
                }

                if (mode == BROWSER_MODE_OPEN || mode == BROWSER_MODE_INSERT ||
                    mode == BROWSER_MODE_LOAD_PLUGIN) {
                    if (!hal_storage_file_exists(full_target) &&
                        !hal_storage_file_exists(path_part)) {
                        modal_file_not_found(path_part);
                        need_full_render = true;
                        continue;
                    }
                    if (line_num > 0) {
                        set_browser_target_line(line_num);
                    }
                    set_is_splash_screen(prev_splash);
                    hal_console_set_cursor_vis(true);
                    return full_target;
                } else {
                    // Save or Save Block mode
                    if (hal_storage_file_exists(full_target) ||
                        hal_storage_file_exists(path_part)) {
                        if (modal_confirm_overwrite() != MODAL_RES_YES) {
                            need_full_render = true;
                            continue;
                        }
                    }
                    set_is_splash_screen(prev_splash);
                    hal_console_set_cursor_vis(true);
                    return full_target;
                }
            }
        }
    }
}

std::optional<std::string> ui_browser_open_dialog() {
    return ui_browser_workspace(BROWSER_MODE_OPEN);
}

std::optional<std::string> ui_browser_save_dialog(
    const std::string& prefill) {
    return ui_browser_workspace(BROWSER_MODE_SAVE, prefill);
}

std::optional<std::string> ui_browser_insert_dialog() {
    return ui_browser_workspace(BROWSER_MODE_INSERT);
}

std::optional<std::string> ui_browser_save_block_dialog() {
    return ui_browser_workspace(BROWSER_MODE_SAVE_BLOCK);
}

std::optional<std::string> ui_browser_load_plugin_dialog() {
    return ui_browser_workspace(BROWSER_MODE_LOAD_PLUGIN);
}

} // namespace se
