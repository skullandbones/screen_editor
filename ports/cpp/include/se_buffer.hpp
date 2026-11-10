// se_buffer.hpp - Document line storage, active line buffer, and navigation
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_BUFFER_HPP
#define SE_BUFFER_HPP

#include "se_constants.hpp"
#include <string>
#include <vector>

namespace se {

struct BufferState {
    std::vector<std::string> lines{""};
    size_t max_doc_lines{DEFAULT_MAX_LINES};
    size_t view_top_row{0};
    size_t view_left_col{0};
    size_t cur_row{0};
    size_t cur_col{0};
    size_t target_vis_col{0};
    int insert_mode{1};
    int file_modified{0};
    std::string active_line_buf{};
    int active_line_dirty{0};
    std::string current_filename{};
    int file_format{FMT_LINUX};
    int is_loading_file{0};
};

BufferState& get_buffer();
void buffer_init();
void buffer_reset_empty();

void unpack_line(size_t row);
void pack_line(size_t row);

int insert_line_at(size_t row, const std::string& text);
int delete_line_at(size_t row);

size_t get_line_len(size_t row);
std::string get_line_text(size_t row);
void set_line_text(size_t row, const std::string& text);
size_t get_total_lines();

size_t calc_visual_col();
void adjust_col_to_target();
int update_horizontal_pan(int active_cols);

} // namespace se

#endif // SE_BUFFER_HPP
