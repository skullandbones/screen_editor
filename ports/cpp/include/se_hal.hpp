// se_hal.hpp - Hardware Abstraction Layer interface
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_HAL_HPP
#define SE_HAL_HPP

#include "se_constants.hpp"
#include <string_view>

namespace se {

bool hal_enable_raw_mode();
void hal_disable_raw_mode();
void hal_console_init();
void hal_console_shutdown();
void hal_console_cleanup();

void hal_console_flush();
void hal_console_putc(char c);
void hal_console_puts(std::string_view s);
void hal_console_clear();
void hal_console_clear_eol();
void hal_console_locate(int row, int col);
void hal_console_set_attr(int attr);
void hal_console_set_cursor_vis(bool visible);
void hal_console_get_size(int& out_rows, int& out_cols);
void hal_console_get_native_size(int& out_rows, int& out_cols);

int hal_keyboard_get_key();
int hal_keyboard_check_key();
int hal_keyboard_poll_key();
int hal_keyboard_wait_key();

bool hal_get_resize_pending();
void hal_clear_resize_pending();

} // namespace se

#endif // SE_HAL_HPP
