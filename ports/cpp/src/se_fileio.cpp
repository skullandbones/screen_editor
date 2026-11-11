// se_fileio.cpp - File loading, saving, and storage implementation
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_fileio.hpp"
#include "../include/se_buffer.hpp"
#include "../include/se_constants.hpp"
#include <filesystem>
#include <fstream>
#include <algorithm>
#include <cctype>

namespace fs = std::filesystem;

namespace se {

std::string strip_drive(const std::string& path) {
    if (path.size() >= 2 && path[1] == ':') {
        return path.substr(2);
    }
    if (path.size() >= 3 && path[2] == ':') {
        return path.substr(3);
    }
    size_t last_slash = path.rfind('/');
    if (last_slash != std::string::npos) {
        std::string dir = path.substr(0, last_slash + 1);
        std::string fname = path.substr(last_slash + 1);
        if (fname.size() >= 2 && fname[1] == ':') {
            return dir + fname.substr(2);
        }
        if (fname.size() >= 3 && fname[2] == ':') {
            return dir + fname.substr(3);
        }
    }
    return path;
}

std::string case_insensitive_resolve(const std::string& path) {
    if (path.empty()) return "";
    std::string stripped = strip_drive(path);

    if (fs::exists(path)) return path;
    if (fs::exists(stripped)) return stripped;

    fs::path p(stripped);
    fs::path parent = p.parent_path();
    if (parent.empty()) parent = ".";
    std::string target_name = p.filename().string();

    std::string target_upper = target_name;
    for (char& c : target_upper) {
        c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    }

    std::error_code ec;
    if (fs::exists(parent, ec) && fs::is_directory(parent, ec)) {
        for (const auto& entry : fs::directory_iterator(parent, ec)) {
            std::string cur_name = entry.path().filename().string();
            std::string cur_upper = cur_name;
            for (char& c : cur_upper) {
                c = static_cast<char>(
                    std::toupper(static_cast<unsigned char>(c)));
            }
            if (cur_upper == target_upper) {
                return entry.path().string();
            }
        }
    }
    return stripped;
}

bool hal_storage_file_exists(const std::string& path) {
    if (path.empty()) return false;
    std::string resolved = case_insensitive_resolve(path);
    std::error_code ec;
    return fs::exists(resolved, ec);
}

std::vector<std::string> hal_storage_list_dir(const std::string& path,
                                              size_t max_entries) {
    std::string dir_path = path.empty() ? "." : path;
    std::vector<std::string> dirs;
    std::vector<std::string> files;

    std::error_code ec;
    fs::path p(dir_path);
    fs::path canon = fs::canonical(p, ec);
    bool is_root = (!ec && canon == "/");

    if (!is_root) {
        dirs.push_back("../");
    }

    if (fs::exists(p, ec) && fs::is_directory(p, ec)) {
        for (const auto& entry : fs::directory_iterator(p, ec)) {
            std::string name = entry.path().filename().string();
            if (name.empty() || name[0] == '.') {
                continue;
            }
            if (entry.is_directory(ec)) {
                dirs.push_back(name + "/");
            } else if (entry.is_regular_file(ec)) {
                files.push_back(name);
            }
        }
    }

    auto cmp_ci = [](const std::string& a, const std::string& b) {
        if (a == "../") return true;
        if (b == "../") return false;
        std::string la = a, lb = b;
        for (char& c : la) {
            c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
        }
        for (char& c : lb) {
            c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
        }
        return la < lb;
    };

    std::sort(dirs.begin(), dirs.end(), cmp_ci);
    std::sort(files.begin(), files.end(), cmp_ci);

    std::vector<std::string> out;
    for (const auto& d : dirs) {
        if (out.size() >= max_entries) break;
        out.push_back(d);
    }
    for (const auto& f : files) {
        if (out.size() >= max_entries) break;
        out.push_back(f);
    }
    return out;
}

int file_load(const std::string& filename) {
    if (filename.empty()) return -1;
    std::string resolved = case_insensitive_resolve(filename);

    std::ifstream file(resolved, std::ios::binary);
    if (!file.is_open()) {
        buffer_reset_empty();
        auto& b = get_buffer();
        b.current_filename = filename;
        b.file_format = FMT_LINUX;
        return 0;
    }

    std::string data((std::istreambuf_iterator<char>(file)),
                     std::istreambuf_iterator<char>());
    file.close();

    fs::path rp(resolved);
    std::string base_name = rp.filename().string();
    std::string disp_name;
    if (filename.size() >= 2 && filename[1] == ':') {
        disp_name = filename.substr(0, 2) + base_name;
    } else if (filename.size() >= 3 && filename[2] == ':') {
        disp_name = filename.substr(0, 3) + base_name;
    } else if (fs::path(filename).has_parent_path()) {
        disp_name = fs::path(filename).parent_path().string() + "/" + base_name;
    } else {
        disp_name = base_name;
    }

    buffer_reset_empty();
    auto& b = get_buffer();
    b.current_filename = disp_name;
    b.is_loading_file = 1;

    std::vector<std::string> parsed_lines;
    std::string cur;
    bool saw_crlf = false;
    bool saw_lf = false;

    size_t i = 0;
    while (i < data.size()) {
        unsigned char ch = static_cast<unsigned char>(data[i]);
        if (ch == 0x1A) break;

        if (ch == '\r') {
            if (i + 1 < data.size() && data[i + 1] == '\n') {
                saw_crlf = true;
                i++;
            }
            parsed_lines.push_back(cur);
            cur.clear();
        } else if (ch == '\n') {
            saw_lf = true;
            parsed_lines.push_back(cur);
            cur.clear();
        } else {
            if (cur.size() < MAX_INPUT_CHARS) {
                cur.push_back(static_cast<char>(ch));
            }
        }
        i++;
    }
    if (!cur.empty() || parsed_lines.empty()) {
        parsed_lines.push_back(cur);
    }

    if (parsed_lines.size() > b.max_doc_lines) {
        parsed_lines.resize(b.max_doc_lines);
    }
    b.lines = std::move(parsed_lines);
    b.file_format = (saw_crlf && !saw_lf) ? FMT_CPM : FMT_LINUX;
    b.is_loading_file = 0;
    b.file_modified = 0;
    b.cur_row = 0;
    b.cur_col = 0;
    b.target_vis_col = 0;
    b.view_top_row = 0;
    b.view_left_col = 0;
    unpack_line(0);
    return 0;
}

int file_insert(const std::string& filename) {
    if (filename.empty()) return -1;
    std::string resolved = case_insensitive_resolve(filename);

    std::ifstream file(resolved, std::ios::binary);
    if (!file.is_open()) return -1;

    std::string data((std::istreambuf_iterator<char>(file)),
                     std::istreambuf_iterator<char>());
    file.close();

    auto& b = get_buffer();
    pack_line(b.cur_row);
    size_t insert_idx = b.cur_row;
    std::string cur;

    size_t i = 0;
    while (i < data.size()) {
        unsigned char ch = static_cast<unsigned char>(data[i]);
        if (ch == 0x1A) break;

        if (ch == '\r') {
            if (i + 1 < data.size() && data[i + 1] == '\n') {
                i++;
            }
            if (insert_line_at(insert_idx, cur) == 0) {
                insert_idx++;
            }
            cur.clear();
        } else if (ch == '\n') {
            if (insert_line_at(insert_idx, cur) == 0) {
                insert_idx++;
            }
            cur.clear();
        } else {
            if (cur.size() < MAX_INPUT_CHARS) {
                cur.push_back(static_cast<char>(ch));
            }
        }
        i++;
    }
    if (!cur.empty()) {
        insert_line_at(insert_idx, cur);
    }

    b.file_modified = 1;
    unpack_line(b.cur_row);
    return 0;
}

int file_save(const std::string& filename, int format) {
    auto& b = get_buffer();
    pack_line(b.cur_row);

    std::string target = filename.empty() ? b.current_filename : filename;
    if (target.empty()) return -1;

    std::string disk_path = strip_drive(target);
    std::ofstream file(disk_path, std::ios::binary | std::ios::out);
    if (!file.is_open()) return -1;

    for (const auto& line : b.lines) {
        file.write(line.data(), line.size());
        if (format == FMT_CPM) {
            file.write("\r\n", 2);
        } else {
            file.write("\n", 1);
        }
    }
    file.close();

    if (!filename.empty()) {
        b.current_filename = filename;
    }
    b.file_modified = 0;
    return 0;
}

int file_save_block(const std::string& filename, size_t start_row,
                    size_t end_row, int format) {
    if (filename.empty()) return -1;
    auto& b = get_buffer();
    pack_line(b.cur_row);

    if (b.lines.empty()) return -1;
    size_t sr = std::min(start_row, b.lines.size() - 1);
    size_t er = std::min(end_row, b.lines.size() - 1);
    if (sr > er) return -1;

    std::string disk_path = strip_drive(filename);
    std::ofstream file(disk_path, std::ios::binary | std::ios::out);
    if (!file.is_open()) return -1;

    for (size_t r = sr; r <= er; ++r) {
        const auto& line = b.lines[r];
        file.write(line.data(), line.size());
        if (format == FMT_CPM) {
            file.write("\r\n", 2);
        } else {
            file.write("\n", 1);
        }
    }
    file.close();
    return 0;
}

} // namespace se
