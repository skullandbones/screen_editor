// se_ui_render.hpp - Viewport, Universal Status Bar, and Workspaces render
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_UI_RENDER_HPP
#define SE_UI_RENDER_HPP

#include "se_constants.hpp"
#include <string>
#include <vector>
#include <cstddef>

namespace se {

void get_active_dims(int& rows, int& cols);
void get_active_dims_with_text(int& rows, int& cols, int& text_rows);
void set_active_dims(int rows, int cols);

int get_is_splash_screen();
void set_is_splash_screen(int val);

int get_exit_flag();
void set_exit_flag(int val);

void clear_screen();
void locate_cursor();
void render_line(size_t doc_row);
void render_all_lines();
void render_status_bar();

void render_centered_text_block(const std::vector<std::string>& lines,
                                int block_width);

void show_splash_screen();
void show_about_screen();
void show_help_screen();
void show_mem_info_screen();
void show_config_screen();

} // namespace se

#endif // SE_UI_RENDER_HPP
