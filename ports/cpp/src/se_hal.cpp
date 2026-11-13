// se_hal.cpp - Hardware Abstraction Layer implementation for Linux POSIX
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "../include/se_hal.hpp"
#include "../include/se_config.hpp"
#include <termios.h>
#include <unistd.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <csignal>
#include <cstring>
#include <string>

namespace se {

static struct termios g_orig_termios;
static bool g_raw_mode_active = false;
static volatile sig_atomic_t g_resize_pending = 0;

static constexpr size_t OUT_BUF_CAP = 8192;
static char g_out_buf[OUT_BUF_CAP];
static size_t g_out_buf_len = 0;

static constexpr size_t KEY_BUF_CAP = 512;
static char g_key_buf[KEY_BUF_CAP];
static size_t g_key_head = 0;
static size_t g_key_tail = 0;

static void handle_sigwinch(int) {
    g_resize_pending = 1;
}

bool hal_get_resize_pending() {
    return g_resize_pending != 0;
}

void hal_clear_resize_pending() {
    g_resize_pending = 0;
}

bool hal_enable_raw_mode() {
    if (g_raw_mode_active) return true;

    if (tcgetattr(STDIN_FILENO, &g_orig_termios) != 0) {
        return false;
    }

    struct termios raw = g_orig_termios;
    raw.c_iflag &= ~(BRKINT | ICRNL | INPCK | ISTRIP | IXON);
    raw.c_oflag &= ~(OPOST);
    raw.c_cflag |= (CS8);
    raw.c_lflag &= ~(ECHO | ICANON | IEXTEN | ISIG);
    raw.c_cc[VMIN] = 0;
    raw.c_cc[VTIME] = 1;

    if (tcsetattr(STDIN_FILENO, TCSANOW, &raw) != 0) {
        return false;
    }

    struct sigaction sa;
    std::memset(&sa, 0, sizeof(sa));
    sa.sa_handler = handle_sigwinch;
    sigaction(SIGWINCH, &sa, nullptr);

    g_raw_mode_active = true;
    return true;
}

void hal_disable_raw_mode() {
    if (!g_raw_mode_active) return;
    tcsetattr(STDIN_FILENO, TCSANOW, &g_orig_termios);
    g_raw_mode_active = false;
}

void hal_console_flush() {
    if (g_out_buf_len == 0) return;
    ssize_t written = write(STDOUT_FILENO, g_out_buf, g_out_buf_len);
    (void)written;
    g_out_buf_len = 0;
}

void hal_console_putc(char c) {
    if (g_out_buf_len >= OUT_BUF_CAP) {
        hal_console_flush();
    }
    g_out_buf[g_out_buf_len++] = c;
}

void hal_console_puts(std::string_view s) {
    for (char c : s) {
        hal_console_putc(c);
    }
}

void hal_console_clear() {
    hal_console_puts("\x1b[2J\x1b[H");
}

void hal_console_clear_eol() {
    hal_console_puts("\x1b[K");
}

void hal_console_locate(int row, int col) {
    std::string s = "\x1b[" + std::to_string(row) + ";" +
                    std::to_string(col) + "H";
    hal_console_puts(s);
}

void hal_console_set_attr(int attr) {
    switch (attr) {
        case ATTR_INVERSE:
            hal_console_puts("\x1b[7m");
            break;
        case ATTR_DIM:
            hal_console_puts("\x1b[2m");
            break;
        case ATTR_BOLD:
            hal_console_puts("\x1b[1m");
            break;
        case ATTR_NORMAL:
        default:
            hal_console_puts("\x1b[0m");
            break;
    }
}

void hal_console_set_cursor_vis(bool visible) {
    if (visible) {
        hal_console_puts("\x1b[?25h");
    } else {
        hal_console_puts("\x1b[?25l");
    }
}

void hal_console_get_native_size(int& out_rows, int& out_cols) {
    struct winsize ws;
    if (ioctl(STDIN_FILENO, TIOCGWINSZ, &ws) == 0 &&
        ws.ws_col > 0 && ws.ws_row > 0) {
        out_rows = ws.ws_row;
        out_cols = ws.ws_col;
    } else {
        out_rows = ROWS_24;
        out_cols = COLS_80;
    }
}

void hal_console_get_size(int& out_rows, int& out_cols) {
    const auto& cfg = get_config();
    if (cfg.screen_mode == MODE_80X24) {
        out_rows = ROWS_24;
        out_cols = COLS_80;
    } else if (cfg.screen_mode == MODE_120X40) {
        out_rows = ROWS_40;
        out_cols = COLS_120;
    } else {
        hal_console_get_native_size(out_rows, out_cols);
    }
}

void hal_console_init() {
    hal_enable_raw_mode();
    hal_console_flush();
    hal_console_set_attr(ATTR_NORMAL);
    hal_console_set_cursor_vis(true);
    hal_console_clear();
}

void hal_console_shutdown() {
    hal_console_set_attr(ATTR_NORMAL);
    hal_console_set_cursor_vis(true);
    hal_console_clear();
    hal_console_flush();
    const char* exit_msg = "\r\nExiting SE. Returned to OS prompt.\r\n";
    ssize_t w = write(STDOUT_FILENO, exit_msg, std::strlen(exit_msg));
    (void)w;
    hal_disable_raw_mode();
}

void hal_console_cleanup() {
    hal_console_shutdown();
}

static int fill_raw_buf(int timeout_ms) {
    if (g_key_head < g_key_tail) {
        return static_cast<int>(g_key_tail - g_key_head);
    }

    struct pollfd pfd;
    pfd.fd = STDIN_FILENO;
    pfd.events = POLLIN;
    pfd.revents = 0;

    int rc = poll(&pfd, 1, timeout_ms);
    if (rc <= 0 || !(pfd.revents & POLLIN)) {
        return 0;
    }

    char tmp[256];
    ssize_t n = read(STDIN_FILENO, tmp, sizeof(tmp));
    if (n <= 0) {
        return 0;
    }

    std::memcpy(g_key_buf, tmp, static_cast<size_t>(n));
    g_key_head = 0;
    g_key_tail = static_cast<size_t>(n);
    return static_cast<int>(n);
}

static int get_raw_byte(int timeout_ms) {
    if (g_key_head < g_key_tail) {
        return static_cast<unsigned char>(g_key_buf[g_key_head++]);
    }
    if (fill_raw_buf(timeout_ms) > 0) {
        return static_cast<unsigned char>(g_key_buf[g_key_head++]);
    }
    return -1;
}

static void unget_raw_byte(int b) {
    if (b < 0) return;
    if (g_key_head > 0) {
        g_key_buf[--g_key_head] = static_cast<char>(b);
    } else if (g_key_tail < KEY_BUF_CAP) {
        std::memmove(g_key_buf + 1, g_key_buf, g_key_tail);
        g_key_buf[0] = static_cast<char>(b);
        g_key_tail++;
    }
}

static void drain_csi_sequence() {
    for (int i = 0; i < 32; ++i) {
        int b = get_raw_byte(25);
        if (b < 0) break;
        if (b == 27) {
            unget_raw_byte(b);
            break;
        }
        if (b >= 64 && b <= 126) break;
    }
}

int hal_keyboard_get_key() {
    hal_console_flush();
    int b0 = get_raw_byte(50);
    if (b0 < 0) {
        return 0;
    }

    if (b0 == KEY_BS_ALT) return KEY_BS;
    if (b0 == 10) return KEY_ENTER;
    if (b0 != KEY_ESC) return b0;

    // Standalone ESC disambiguation (25-50ms peeking window)
    int b1 = get_raw_byte(25);
    if (b1 < 0) {
        return KEY_ESC;
    }

    if (b1 == '<' || b1 == 't' || b1 == 'T') return KEY_CTRL_T;
    if (b1 == '>' || b1 == 'b' || b1 == 'B') return KEY_CTRL_G;

    if (b1 == '[') {
        int b2 = get_raw_byte(25);
        if (b2 < 0) return 0;

        switch (b2) {
            case 'A': return KEY_UP;
            case 'B': return KEY_DOWN;
            case 'C': return KEY_RIGHT;
            case 'D': return KEY_LEFT;
            case 'a': return KEY_SHIFT_UP;
            case 'b': return KEY_SHIFT_DOWN;
            case 'c': return KEY_SHIFT_RIGHT;
            case 'd': return KEY_SHIFT_LEFT;
            case 'H': return KEY_HOME;
            case 'F': return KEY_END;
            case 'L':
            case '@': return KEY_INS;
            case 'I': return KEY_PGUP;
            case 'G': return KEY_PGDN;
            default:
                if ((b2 >= '0' && b2 <= '9') || b2 == ';') {
                    int prefix = 0;
                    int modifier = 0;
                    bool in_mod = false;
                    while (b2 >= 0 && ((b2 >= '0' && b2 <= '9') || b2 == ';')) {
                        if (b2 == ';') {
                            in_mod = true;
                        } else if (!in_mod) {
                            prefix = prefix * 10 + (b2 - '0');
                        } else {
                            modifier = modifier * 10 + (b2 - '0');
                        }
                        b2 = get_raw_byte(25);
                    }
                    if (b2 < 0) return 0;
                    if (b2 == '~') {
                        switch (prefix) {
                            case 1:
                                return (modifier == 5) ? KEY_CTRL_T : KEY_HOME;
                            case 2: return KEY_INS;
                            case 3: return KEY_DEL;
                            case 4:
                                return (modifier == 5) ? KEY_CTRL_G : KEY_END;
                            case 5: return KEY_PGUP;
                            case 6: return KEY_PGDN;
                            case 7: return KEY_HOME;
                            case 8: return KEY_END;
                            default: return 0;
                        }
                    } else if (b2 == '^') {
                        if (prefix == 7) return KEY_CTRL_T;
                        if (prefix == 8) return KEY_CTRL_G;
                        return 0;
                    } else if (b2 == 'A' || b2 == 'a') {
                        return (modifier == 2 || prefix == 2) ?
                               KEY_SHIFT_UP : KEY_UP;
                    } else if (b2 == 'B' || b2 == 'b') {
                        return (modifier == 2 || prefix == 2) ?
                               KEY_SHIFT_DOWN : KEY_DOWN;
                    } else if (b2 == 'C' || b2 == 'c') {
                        return (modifier == 2 || prefix == 2) ?
                               KEY_SHIFT_RIGHT : KEY_RIGHT;
                    } else if (b2 == 'D' || b2 == 'd') {
                        return (modifier == 2 || prefix == 2) ?
                               KEY_SHIFT_LEFT : KEY_LEFT;
                    } else if (b2 == 'H') {
                        return (modifier == 5) ? KEY_CTRL_T : KEY_HOME;
                    } else if (b2 == 'F') {
                        return (modifier == 5) ? KEY_CTRL_G : KEY_END;
                    } else {
                        if (b2 < 64 || b2 > 126) drain_csi_sequence();
                        return 0;
                    }
                } else {
                    if (b2 < 64 || b2 > 126) drain_csi_sequence();
                    return 0;
                }
        }
    } else if (b1 == 'O') {
        int b2 = get_raw_byte(25);
        if (b2 < 0) return 0;
        switch (b2) {
            case 'A': return KEY_UP;
            case 'B': return KEY_DOWN;
            case 'C': return KEY_RIGHT;
            case 'D': return KEY_LEFT;
            case 'a': return KEY_SHIFT_UP;
            case 'b': return KEY_SHIFT_DOWN;
            case 'c': return KEY_SHIFT_RIGHT;
            case 'd': return KEY_SHIFT_LEFT;
            case 'H': return KEY_HOME;
            case 'F': return KEY_END;
            default:
                drain_csi_sequence();
                return 0;
        }
    }

    unget_raw_byte(b1);
    return KEY_ESC;
}

int hal_keyboard_check_key() {
    if (g_key_head < g_key_tail) return 1;
    return fill_raw_buf(0) > 0 ? 1 : 0;
}

int hal_keyboard_poll_key() {
    return hal_keyboard_get_key();
}

int hal_keyboard_wait_key() {
    while (true) {
        int k = hal_keyboard_get_key();
        if (k != 0) return k;
        usleep(10000);
    }
}

} // namespace se
