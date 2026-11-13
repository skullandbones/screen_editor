// main.cpp - Linux Native C++ Profile entry point for SE (se-cpp)
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "se_buffer.hpp"
#include "se_config.hpp"
#include "se_constants.hpp"
#include "se_editor.hpp"
#include "se_fileio.hpp"
#include "se_hal.hpp"
#include "se_plugin_mgr.hpp"
#include "se_ui_render.hpp"
#include <cstdio>
#include <cstdlib>
#include <string>

namespace se {

static void print_usage(const char* prog) {
    std::printf("SE.COM (%s) - Screen Editor (Linux Native Profile)\n",
                std::string(VERSION_STR).c_str());
    std::printf("Usage: %s [options] [filename]\n", prog);
    std::printf("Options:\n");
    std::printf("  --config <file>   Load configuration from specified file\n");
    std::printf("  --help, -h        Display this help message\n");
    std::printf("  --version, -v     Display version information\n");
    std::printf("  -l, --line <num>  Jump to specific line number\n");
}

} // namespace se

int main(int argc, char** argv) {
    const char* prog = (argc > 0 && argv[0]) ? argv[0] : "se-cpp";
    std::string cfg_path;
    std::string file_path;
    int target_line = 0;

    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--help" || arg == "-h") {
            se::print_usage(prog);
            return 0;
        } else if (arg == "--version" || arg == "-v") {
            std::printf("SE Screen Editor - Linux Native Profile (%s)\n",
                        std::string(se::VERSION_STR).c_str());
            return 0;
        } else if (arg == "--config" && i + 1 < argc) {
            cfg_path = argv[++i];
        } else if ((arg == "-l" || arg == "--line") && i + 1 < argc) {
            target_line = std::atoi(argv[++i]);
        } else if (!arg.empty() && arg[0] != '-') {
            size_t colon = arg.rfind(':');
            if (colon != std::string::npos && colon > 0 &&
                colon + 1 < arg.size()) {
                bool all_digits = true;
                for (size_t k = colon + 1; k < arg.size(); ++k) {
                    if (arg[k] < '0' || arg[k] > '9') {
                        all_digits = false;
                        break;
                    }
                }
                if (all_digits) {
                    file_path = arg.substr(0, colon);
                    target_line = std::atoi(arg.substr(colon + 1).c_str());
                    continue;
                }
            }
            file_path = arg;
        }
    }

    se::config_init_defaults();
    if (!cfg_path.empty()) {
        se::config_load_file(cfg_path);
    } else {
        se::config_load();
    }

    se::buffer_init();
    se::hal_console_init();
    se::editor_init();
    se::plugin_init_registry();
    se::plugin_autoload_mgr();

    if (!file_path.empty()) {
        se::file_load(file_path);
        if (target_line > 0) {
            se::editor_jump_to_line(target_line);
        }
        se::set_is_splash_screen(0);
        se::clear_screen();
        se::render_all_lines();
    } else {
        se::clear_screen();
        se::show_splash_screen();
    }

    while (se::get_exit_flag() == 0) {
        if (se::hal_get_resize_pending()) {
            se::hal_clear_resize_pending();
            se::clear_screen();
            se::editor_apply_winch();
            if (se::get_is_splash_screen() != 0) {
                se::show_splash_screen();
            } else {
                se::render_all_lines();
            }
        }

        int k = se::hal_keyboard_get_key();
        if (k != 0) {
            se::editor_handle_key(k);
        }
    }

    se::plugin_cleanup();
    se::hal_console_cleanup();
    return 0;
}
