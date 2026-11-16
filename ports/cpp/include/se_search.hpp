// se_search.hpp - Text search, find-next, reverse search, and replace engine
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_SEARCH_HPP
#define SE_SEARCH_HPP

#include <string>
#include <cstddef>

namespace se {

bool do_ctrl_f_find();
void do_ctrl_n_next();
void do_ctrl_p_prev();
void do_ctrl_r_replace();

std::string get_search_query();
void set_search_query(const std::string& q);

bool find_next_bounded(size_t start_row, size_t start_col,
                       size_t stop_row, size_t stop_col,
                       const std::string& query,
                       size_t& out_row, size_t& out_col);
bool find_prev_bounded(size_t start_row, size_t start_col,
                       size_t stop_row, size_t stop_col,
                       const std::string& query,
                       size_t& out_row, size_t& out_col);

} // namespace se

#endif // SE_SEARCH_HPP
