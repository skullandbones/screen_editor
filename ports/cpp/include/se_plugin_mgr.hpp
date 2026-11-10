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

void show_plugin_palette();
void show_plugin_palette_ctx(int ctx);
void plugin_manager_ui();

} // namespace se

#endif // SE_PLUGIN_MGR_HPP
