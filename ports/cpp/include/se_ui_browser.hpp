// se_ui_browser.hpp - Tier 1 Full-Screen File Browser and Management
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_UI_BROWSER_HPP
#define SE_UI_BROWSER_HPP

#include <string>
#include <optional>

namespace se {

int get_browser_target_line();
void set_browser_target_line(int line);

std::optional<std::string> ui_browser_open_dialog();
std::optional<std::string> ui_browser_save_dialog(
    const std::string& prefill = "");
std::optional<std::string> ui_browser_insert_dialog();
std::optional<std::string> ui_browser_save_block_dialog();
std::optional<std::string> ui_browser_load_plugin_dialog();

} // namespace se

#endif // SE_UI_BROWSER_HPP
