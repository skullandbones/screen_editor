// se_config.hpp - Configuration settings and SE.CFG management
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_CONFIG_HPP
#define SE_CONFIG_HPP

#include "se_constants.hpp"
#include <string>

namespace se {

struct ConfigState {
    ScreenMode screen_mode{MODE_80X24};
    int tab_width{8};
    int lines_mode{0};
    RamdriveMode ramdrive_mode{RAMDRV_PROTECTED};
    PluginMode plugin_mode{PLUGIN_AUTOLOAD};
    int auto_indent{1};
    bool config_loaded{false};
};

ConfigState& get_config();
void config_init_defaults();
bool config_load_file(const std::string& path);
bool config_load();
bool config_save_file(const std::string& path);
bool config_save();

} // namespace se

#endif // SE_CONFIG_HPP
