// Constants.java - Global constants and enumerations for SE Java profile
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

public final class Constants {
    private Constants() {}

    public static final String VERSION_STR = "v1.2.2";
    public static final String PROFILE_STR = "Linux Java Profile";
    public static final String BUILD_DATE_STR = "2026-11-10";

    // Screen dimensions
    public static final int COLS_80 = 80;
    public static final int ROWS_24 = 24;
    public static final int TEXT_ROWS_24 = 23;
    public static final int COLS_120 = 120;
    public static final int ROWS_40 = 40;

    // Geometry modes
    public static final int MODE_80X24 = 0;
    public static final int MODE_120X40 = 1;
    public static final int MODE_NATIVE = 2;

    // Line limits
    public static final int MAX_LINE_CHARS = 1000;
    public static final int MAX_INPUT_CHARS = 1000;
    public static final int DEFAULT_MAX_LINES = 32768;
    public static final int MAX_FILENAME_LEN = 256;

    // Text attributes
    public static final int ATTR_NORMAL = 0;
    public static final int ATTR_INVERSE = 1;
    public static final int ATTR_DIM = 2;
    public static final int ATTR_BOLD = 3;

    // Control key definitions (WordStar / ASCII)
    public static final int KEY_CTRL_A = 1;
    public static final int KEY_CTRL_B = 2;
    public static final int KEY_CTRL_C = 3;
    public static final int KEY_CTRL_D = 4;
    public static final int KEY_CTRL_E = 5;
    public static final int KEY_CTRL_F = 6;
    public static final int KEY_CTRL_G = 7;
    public static final int KEY_BS_ALT = 8;
    public static final int KEY_TAB    = 9;
    public static final int KEY_CTRL_J = 10;
    public static final int KEY_CTRL_K = 11;
    public static final int KEY_CTRL_L = 12;
    public static final int KEY_ENTER  = 13;
    public static final int KEY_CTRL_N = 14;
    public static final int KEY_CTRL_O = 15;
    public static final int KEY_CTRL_P = 16;
    public static final int KEY_CTRL_Q = 17;
    public static final int KEY_CTRL_R = 18;
    public static final int KEY_CTRL_S = 19;
    public static final int KEY_CTRL_T = 20;
    public static final int KEY_CTRL_U = 21;
    public static final int KEY_CTRL_V = 22;
    public static final int KEY_CTRL_W = 23;
    public static final int KEY_CTRL_X = 24;
    public static final int KEY_CTRL_Y = 25;
    public static final int KEY_CTRL_Z = 26;
    public static final int KEY_ESC    = 27;
    public static final int KEY_BS     = 127;

    // Extended keys (VT100 / ANSI mappings)
    public static final int KEY_UP          = 128;
    public static final int KEY_DOWN        = 129;
    public static final int KEY_LEFT        = 130;
    public static final int KEY_RIGHT       = 131;
    public static final int KEY_HOME        = 132;
    public static final int KEY_END         = 133;
    public static final int KEY_PGUP        = 134;
    public static final int KEY_PGDN        = 135;
    public static final int KEY_DEL         = 136;
    public static final int KEY_INS         = 137;
    public static final int KEY_SHIFT_UP    = 138;
    public static final int KEY_SHIFT_DOWN  = 139;
    public static final int KEY_SHIFT_LEFT  = 140;
    public static final int KEY_SHIFT_RIGHT = 141;

    // File formats
    public static final int FMT_CPM   = 0;
    public static final int FMT_LINUX = 1;

    // RAM Drive modes
    public static final int RAMDRV_OVERWRITE = 0;
    public static final int RAMDRV_PROTECTED = 1;
    public static final int RAMDRV_HIBERNATE = 2;
    public static final int RAMDRV_DISABLED  = 3;

    // Plugin modes
    public static final int PLUGIN_AUTOLOAD = 0;
    public static final int PLUGIN_ONDEMAND = 1;
    public static final int PLUGIN_DISABLED = 2;

    // Block selection modes
    public static final int BLOCK_OFF        = 0;
    public static final int BLOCK_SELECTING  = 1;
    public static final int BLOCK_SOLIDIFIED = 2;

    // Modal results
    public static final int MODAL_RES_CANCEL = 0;
    public static final int MODAL_RES_OK     = 1;
    public static final int MODAL_RES_YES    = 1;
    public static final int MODAL_RES_NO     = 2;
    public static final int MODAL_RES_ALL    = 4;
    public static final int MODAL_RES_REV    = 5;

    public static final int MODAL_BOX_WIDTH = 50;
    public static final String CONFIG_FILENAME = "SE.CFG";
}
