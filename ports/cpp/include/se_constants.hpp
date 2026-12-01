// se_constants.hpp - Global constants and enumerations for SE C++ profile
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#ifndef SE_CONSTANTS_HPP
#define SE_CONSTANTS_HPP

#include <string_view>
#include <cstdint>

namespace se {

constexpr std::string_view VERSION_STR = "v1.3.0";
constexpr std::string_view PROFILE_STR = "Linux C++ Profile";
constexpr std::string_view BUILD_DATE_STR = "2026-12-01";

// Screen dimensions
constexpr int COLS_80 = 80;
constexpr int ROWS_24 = 24;
constexpr int TEXT_ROWS_24 = 23;
constexpr int COLS_120 = 120;
constexpr int ROWS_40 = 40;

// Geometry modes
enum ScreenMode : int {
    MODE_80X24 = 0,
    MODE_120X40 = 1,
    MODE_NATIVE = 2
};

// Line limits
constexpr int MAX_LINE_CHARS = 1000;
constexpr int MAX_INPUT_CHARS = 1000;
constexpr int DEFAULT_MAX_LINES = 32768;
constexpr int MAX_FILENAME_LEN = 256;

// Text attributes
enum TextAttr : int {
    ATTR_NORMAL = 0,
    ATTR_INVERSE = 1,
    ATTR_DIM = 2,
    ATTR_BOLD = 3
};

// Key definitions
constexpr int KEY_CTRL_A = 1;
constexpr int KEY_CTRL_B = 2;
constexpr int KEY_CTRL_C = 3;
constexpr int KEY_CTRL_D = 4;
constexpr int KEY_CTRL_E = 5;
constexpr int KEY_CTRL_F = 6;
constexpr int KEY_CTRL_G = 7;
constexpr int KEY_BS_ALT = 8;
constexpr int KEY_TAB    = 9;
constexpr int KEY_CTRL_J = 10;
constexpr int KEY_CTRL_K = 11;
constexpr int KEY_CTRL_L = 12;
constexpr int KEY_ENTER  = 13;
constexpr int KEY_CTRL_N = 14;
constexpr int KEY_CTRL_O = 15;
constexpr int KEY_CTRL_P = 16;
constexpr int KEY_CTRL_Q = 17;
constexpr int KEY_CTRL_R = 18;
constexpr int KEY_CTRL_S = 19;
constexpr int KEY_CTRL_T = 20;
constexpr int KEY_CTRL_U = 21;
constexpr int KEY_CTRL_V = 22;
constexpr int KEY_CTRL_W = 23;
constexpr int KEY_CTRL_X = 24;
constexpr int KEY_CTRL_Y = 25;
constexpr int KEY_CTRL_Z = 26;
constexpr int KEY_ESC    = 27;
constexpr int KEY_BS     = 127;

// Extended keys (VT100 / ANSI mappings)
constexpr int KEY_UP          = 128;
constexpr int KEY_DOWN        = 129;
constexpr int KEY_LEFT        = 130;
constexpr int KEY_RIGHT       = 131;
constexpr int KEY_HOME        = 132;
constexpr int KEY_END         = 133;
constexpr int KEY_PGUP        = 134;
constexpr int KEY_PGDN        = 135;
constexpr int KEY_DEL         = 136;
constexpr int KEY_INS         = 137;
constexpr int KEY_SHIFT_UP    = 138;
constexpr int KEY_SHIFT_DOWN  = 139;
constexpr int KEY_SHIFT_LEFT  = 140;
constexpr int KEY_SHIFT_RIGHT = 141;

// File formats
enum FileFormat : int {
    FMT_CPM = 0,
    FMT_LINUX = 1
};

// RAM Drive modes
enum RamdriveMode : int {
    RAMDRV_OVERWRITE = 0,
    RAMDRV_PROTECTED = 1,
    RAMDRV_HIBERNATE = 2,
    RAMDRV_DISABLED = 3
};

// Plugin modes
enum PluginMode : int {
    PLUGIN_AUTOLOAD = 0,
    PLUGIN_ONDEMAND = 1,
    PLUGIN_DISABLED = 2
};

// Block selection modes
enum BlockMode : int {
    BLOCK_OFF = 0,
    BLOCK_SELECTING = 1,
    BLOCK_SOLIDIFIED = 2
};

// Modal results
enum ModalResult : int {
    MODAL_RES_CANCEL = 0,
    MODAL_RES_OK = 1,
    MODAL_RES_YES = 1,
    MODAL_RES_NO = 2,
    MODAL_RES_ALL = 4,
    MODAL_RES_REV = 5
};

constexpr int MODAL_BOX_WIDTH = 50;
constexpr std::string_view CONFIG_FILENAME = "SE.CFG";

} // namespace se

#endif // SE_CONSTANTS_HPP
