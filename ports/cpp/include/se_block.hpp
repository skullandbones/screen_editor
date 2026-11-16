// se_block.hpp - Block selection, direct manipulation, and clipboard ops
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_BLOCK_HPP
#define SE_BLOCK_HPP

#include "se_constants.hpp"
#include <string>
#include <optional>
#include <cstddef>

namespace se {

struct BlockState {
    BlockMode block_mode{BLOCK_OFF};
    size_t block_start_row{0};
    size_t block_start_col{0};
    size_t block_end_row{0};
    size_t block_end_col{0};

    size_t norm_start_row{0};
    size_t norm_start_col{0};
    size_t norm_end_row{0};
    size_t norm_end_col{0};
};

BlockState& get_block();
BlockMode get_block_mode();
void get_norm_bounds(size_t& sr, size_t& sc, size_t& er, size_t& ec);

void normalize_block_bounds();
void set_block_bounds(BlockMode mode, size_t sr, size_t sc,
                      size_t er, size_t ec);
void cancel_block();
void solidify_block();
void start_new_block_at_cursor();
void toggle_block_mode();
void update_selecting_block_cursor();

int is_line_in_block(size_t row);
int is_char_in_block(size_t row, size_t col);

void do_copy_block();
void do_move_block();
void do_delete_block();
void do_block_menu_popup();

std::optional<std::string> get_selected_text();

} // namespace se

#endif // SE_BLOCK_HPP
