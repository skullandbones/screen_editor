// se_config.cpp - Implementation of SE.CFG configuration system
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_config.hpp"
#include <fstream>
#include <algorithm>
#include <cctype>

namespace se {

static ConfigState g_config;

ConfigState& get_config() {
    return g_config;
}

void config_init_defaults() {
    g_config.screen_mode = MODE_80X24;
    g_config.tab_width = 8;
    g_config.lines_mode = 0;
    g_config.ramdrive_mode = RAMDRV_PROTECTED;
    g_config.plugin_mode = PLUGIN_AUTOLOAD;
    g_config.auto_indent = 1;
    g_config.config_loaded = false;
}

static std::string trim_spaces(const std::string& str) {
    size_t first = str.find_first_not_of(" \t\r\n");
    if (first == std::string::npos) return "";
    size_t last = str.find_last_not_of(" \t\r\n");
    return str.substr(first, (last - first + 1));
}

static std::string to_upper(const std::string& str) {
    std::string res = str;
    for (char& c : res) {
        c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    }
    return res;
}

bool config_load_file(const std::string& path) {
    std::ifstream file(path);
    if (!file.is_open()) {
        return false;
    }

    std::string line;
    while (std::getline(file, line)) {
        std::string trimmed = trim_spaces(line);
        if (trimmed.empty() || trimmed[0] == '#' || trimmed[0] == ';') {
            continue;
        }

        size_t eq_pos = trimmed.find('=');
        if (eq_pos == std::string::npos || eq_pos == 0) {
            continue;
        }

        std::string key = to_upper(trim_spaces(trimmed.substr(0, eq_pos)));
        std::string val = to_upper(trim_spaces(trimmed.substr(eq_pos + 1)));

        if (key == "SCREEN" || key == "GEOMETRY") {
            if (val == "80X24" || val == "0") {
                g_config.screen_mode = MODE_80X24;
            } else if (val == "120X40" || val == "1") {
                g_config.screen_mode = MODE_120X40;
            } else if (val == "NATIVE" || val == "2") {
                g_config.screen_mode = MODE_NATIVE;
            }
        } else if (key == "TAB" || key == "TABS" || key == "TAB_WIDTH") {
            if (val == "4") {
                g_config.tab_width = 4;
            } else {
                g_config.tab_width = 8;
            }
        } else if (key == "LINES" || key == "LINES_MODE") {
            if (val == "32768" || val == "32K" || val == "1") {
                g_config.lines_mode = 1;
            } else {
                g_config.lines_mode = 0;
            }
        } else if (key == "RAMDRIVE") {
            if (val == "OVERWRITE" || val == "0") {
                g_config.ramdrive_mode = RAMDRV_OVERWRITE;
            } else if (val == "PROTECTED" || val == "1") {
                g_config.ramdrive_mode = RAMDRV_PROTECTED;
            } else if (val == "HIBERNATE" || val == "2") {
                g_config.ramdrive_mode = RAMDRV_HIBERNATE;
            } else if (val == "DISABLED" || val == "OFF" || val == "3") {
                g_config.ramdrive_mode = RAMDRV_DISABLED;
            }
        } else if (key == "PLUGIN") {
            if (val == "AUTOLOAD" || val == "AUTO" || val == "0") {
                g_config.plugin_mode = PLUGIN_AUTOLOAD;
            } else if (val == "DEMAND" || val == "ONDEMAND" || val == "1") {
                g_config.plugin_mode = PLUGIN_ONDEMAND;
            } else if (val == "DISABLED" || val == "OFF" || val == "2") {
                g_config.plugin_mode = PLUGIN_DISABLED;
            }
        } else if (key == "AUTOINDENT" || key == "INDENT") {
            if (val == "ON" || val == "YES" || val == "TRUE" || val == "1") {
                g_config.auto_indent = 1;
            } else if (val == "OFF" || val == "NO" || val == "FALSE" ||
                       val == "0") {
                g_config.auto_indent = 0;
            }
        }
    }

    g_config.config_loaded = true;
    return true;
}

bool config_load() {
    return config_load_file(std::string(CONFIG_FILENAME));
}

bool config_save_file(const std::string& path) {
    std::ofstream file(path, std::ios::out | std::ios::binary);
    if (!file.is_open()) {
        return false;
    }

    const char* screen_str = "80X24";
    if (g_config.screen_mode == MODE_120X40) screen_str = "120X40";
    else if (g_config.screen_mode == MODE_NATIVE) screen_str = "NATIVE";

    const char* ramdrv_str = "PROTECTED";
    if (g_config.ramdrive_mode == RAMDRV_OVERWRITE) ramdrv_str = "OVERWRITE";
    else if (g_config.ramdrive_mode == RAMDRV_HIBERNATE)
        ramdrv_str = "HIBERNATE";
    else if (g_config.ramdrive_mode == RAMDRV_DISABLED)
        ramdrv_str = "DISABLED";

    const char* plugin_str = "AUTOLOAD";
    if (g_config.plugin_mode == PLUGIN_ONDEMAND) plugin_str = "DEMAND";
    else if (g_config.plugin_mode == PLUGIN_DISABLED) plugin_str = "DISABLED";

    file << "SCREEN=" << screen_str << "\r\n";
    file << "TAB=" << g_config.tab_width << "\r\n";
    file << "LINES=" << (g_config.lines_mode ? "32K" : "16K") << "\r\n";
    file << "RAMDRIVE=" << ramdrv_str << "\r\n";
    file << "PLUGIN=" << plugin_str << "\r\n";
    file << "AUTOINDENT=" << (g_config.auto_indent ? "ON" : "OFF") << "\r\n";

    return true;
}

bool config_save() {
    return config_save_file(std::string(CONFIG_FILENAME));
}

} // namespace se
