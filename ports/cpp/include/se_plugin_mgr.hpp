// se_plugin_mgr.hpp - Built-in plugins, Plugin Palette, and Manager
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_PLUGIN_MGR_HPP
#define SE_PLUGIN_MGR_HPP

namespace se {

constexpr int PLUG_CTX_EDITOR = 0;
constexpr int PLUG_CTX_SPLASH = 1;
constexpr int PLUG_CTX_CONFIG = 2;
constexpr int PLUG_CTX_MEM_INFO = 3;
constexpr int PLUG_CTX_PLUGIN_MGR = 4;
constexpr int PLUG_CTX_HELP = 5;

void plugin_init_registry();
void plugin_autoload_mgr();
void plugin_cleanup();
int plugin_load_so(const char* so_path);
int plugin_load_so_into_slot(int slot, const char* so_path);
void plugin_unload_slot(int slot);
int plugin_exec_slot(int slot, int action);
int plugin_cfg_save();

void show_plugin_palette();
void show_plugin_palette_ctx(int ctx);
void plugin_manager_ui();

} // namespace se

#endif // SE_PLUGIN_MGR_HPP
