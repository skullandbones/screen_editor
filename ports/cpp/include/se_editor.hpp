// se_editor.hpp - Editor engine, key dispatch, and movement interface
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_EDITOR_HPP
#define SE_EDITOR_HPP

#include "se_constants.hpp"

namespace se {

void editor_init();
void editor_sync_geometry();
void editor_apply_winch();
void constrain_cursor_viewport();
void editor_jump_to_line(int line);
void editor_handle_key(int k);

void insert_char(char c);
void move_up();
void move_down();
void move_left();
void move_right();
void page_up();
void page_down();
void do_ctrl_a_home();
void do_ctrl_e_end();
void do_ctrl_t_top();
void do_ctrl_g_bottom();
void do_enter_split();
void do_backspace();
void do_delete();

} // namespace se

#endif // SE_EDITOR_HPP
