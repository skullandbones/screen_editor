// se_fileio.hpp - File loading, insertion, saving, and storage abstraction
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_FILEIO_HPP
#define SE_FILEIO_HPP

#include <string>
#include <vector>
#include <cstddef>

namespace se {

std::string strip_drive(const std::string& path);
std::string case_insensitive_resolve(const std::string& path);
bool hal_storage_file_exists(const std::string& path);
std::vector<std::string> hal_storage_list_dir(const std::string& path,
                                              size_t max_entries);

int file_load(const std::string& filename);
int file_insert(const std::string& filename);
int file_save(const std::string& filename, int format);
int file_save_block(const std::string& filename, size_t start_row,
                    size_t end_row, int format);

} // namespace se

#endif // SE_FILEIO_HPP
