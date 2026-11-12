// se_ui_modal.hpp - Tier 2 Centered Framed Modal Dialogs interface
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_UI_MODAL_HPP
#define SE_UI_MODAL_HPP

#include "se_constants.hpp"
#include <string_view>
#include <string>

namespace se {

void modal_draw_horiz_border(int row, int left, int width);
void modal_draw_row_centered(int row, int left, int width,
                             std::string_view s);
void modal_draw_row_left(int row, int left, int width,
                          std::string_view s);
void modal_draw_frame(int top, int left, int width, int height,
                      std::string_view title);

void modal_alert(std::string_view title, std::string_view line1,
                 std::string_view line2);
void modal_notify_status(std::string_view title, std::string_view msg);
void modal_file_not_found(std::string_view fname);

int modal_confirm(std::string_view title, std::string_view line1,
                  std::string_view line2);
int modal_confirm_50x7(std::string_view title, std::string_view msg1,
                       std::string_view msg2);
int modal_confirm_overwrite();
int modal_confirm_save_changes();

int modal_prompt_input_50x7(std::string_view title, std::string_view desc,
                            std::string_view box_prompt,
                            std::string_view keys, std::string& in_out_str,
                            size_t max_len);
int modal_prompt_text(std::string_view title, std::string_view prompt,
                      char* buffer, size_t max_len);
bool modal_goto_line();
bool modal_prompt_goto_line(int& out_line);

} // namespace se

#endif // SE_UI_MODAL_HPP
