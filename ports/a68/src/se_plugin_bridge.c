/*==============================================================================
 * SE_PLUGIN_BRIDGE.C: C Bridge for Algol 68 Dynamic Shared Object Plugins
 *
 * Purpose:
 *   Bridges the Algol 68 SE runtime to native 64-bit dynamic shared library
 *   plugins (.so) conforming to src/include/se_plugin_abi.h. Implements host
 *   API vector dispatch, dynamic loading via dlopen/dlsym/dlclose, interactive
 *   modal UI callbacks, and document buffer synchronization.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <unistd.h>
#include <fcntl.h>
#include <dlfcn.h>
#include <poll.h>
#include <termios.h>
#include <sys/ioctl.h>
#include "se_plugin_abi.h"

#define MAX_SLOTS 8
#define MAX_DOC_LINES 32768
#define MAX_LINE_LEN 1024

/* Terminal Key Constants */
#define BR_KEY_BS        8
#define BR_KEY_ENTER     13
#define BR_KEY_ESC       27
#define BR_KEY_UP        256
#define BR_KEY_DOWN      257
#define BR_KEY_LEFT      258
#define BR_KEY_RIGHT     259
#define BR_KEY_HOME      260
#define BR_KEY_END       261
#define BR_KEY_PGUP      262
#define BR_KEY_PGDN      263
#define BR_KEY_INS       264
#define BR_KEY_DEL       265

typedef struct {
    int active;
    int is_builtin;
    void *dl_handle;
    const se_plugin_desc_t *desc;
    char so_path[256];
    char name[16];
    char desc_str[48];
    uint16_t capabilities;
} bridge_slot_t;

static bridge_slot_t s_slots[MAX_SLOTS];

/* Internal Document Line Storage */
static char *s_lines[MAX_DOC_LINES];
static int s_total_lines = 1;
static uint16_t s_cur_row = 0;
static uint16_t s_cur_col = 0;
static uint8_t s_doc_modified = 0;
static char s_doc_filename[512] = "";
static char s_active_line_buf[MAX_LINE_LEN] = "";
static uint16_t s_active_line_len = 0;

/* String Transfer Buffer for Algol 68 Interop */
static char s_str_buf[MAX_LINE_LEN];
static int s_str_len = 0;

/* Host API Callbacks */
static uint16_t host_fetch_line(uint16_t row, char *dest, size_t max_len)
{
    if (!dest || max_len == 0 || row >= s_total_lines) return 0;
    const char *src = (row == s_cur_row) ? s_active_line_buf : s_lines[row];
    if (!src) src = "";
    size_t len = strlen(src);
    if (len >= max_len) len = max_len - 1;
    memcpy(dest, src, len);
    dest[len] = '\0';
    return (uint16_t)len;
}

static int host_store_line(uint16_t row, const char *src)
{
    if (row >= s_total_lines) return -1;
    free(s_lines[row]);
    s_lines[row] = strdup(src ? src : "");
    if (row == s_cur_row) {
        strncpy(s_active_line_buf, s_lines[row], sizeof(s_active_line_buf) - 1);
        s_active_line_buf[sizeof(s_active_line_buf) - 1] = '\0';
        s_active_line_len = (uint16_t)strlen(s_active_line_buf);
    }
    s_doc_modified = 1;
    return 0;
}

static int host_insert_line(uint16_t row, const char *src)
{
    if (s_total_lines >= MAX_DOC_LINES || row > s_total_lines) return -1;
    for (int i = s_total_lines; i > (int)row; --i) {
        s_lines[i] = s_lines[i - 1];
    }
    s_lines[row] = strdup(src ? src : "");
    s_total_lines++;
    s_doc_modified = 1;
    return 0;
}

static int host_delete_line(uint16_t row)
{
    if (row >= s_total_lines || s_total_lines <= 1) return -1;
    free(s_lines[row]);
    for (int i = row; i < s_total_lines - 1; ++i) {
        s_lines[i] = s_lines[i + 1];
    }
    s_lines[s_total_lines - 1] = NULL;
    s_total_lines--;
    if (s_cur_row >= s_total_lines) {
        s_cur_row = s_total_lines - 1;
    }
    s_doc_modified = 1;
    return 0;
}

static void host_clear_document(void)
{
    for (int i = 0; i < s_total_lines; ++i) {
        free(s_lines[i]);
        s_lines[i] = NULL;
    }
    s_lines[0] = strdup("");
    s_total_lines = 1;
    s_cur_row = 0;
    s_cur_col = 0;
    s_active_line_buf[0] = '\0';
    s_active_line_len = 0;
    s_doc_modified = 1;
}

static uint16_t host_get_total_lines(void)
{
    return (uint16_t)s_total_lines;
}

static void host_get_cursor(uint16_t *row, uint16_t *col)
{
    if (row) *row = s_cur_row;
    if (col) *col = s_cur_col;
}

static void host_set_cursor(uint16_t row, uint16_t col)
{
    s_cur_row = row;
    s_cur_col = col;
}

static void host_get_geometry(uint8_t *rows, uint8_t *cols)
{
    struct winsize ws;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 &&
        ws.ws_row > 0 && ws.ws_col > 0) {
        if (rows) *rows = (uint8_t)ws.ws_row;
        if (cols) *cols = (uint8_t)ws.ws_col;
    } else {
        const char *el = getenv("LINES");
        const char *ec = getenv("COLUMNS");
        int r = el ? atoi(el) : 24;
        int c = ec ? atoi(ec) : 80;
        if (r < 10) r = 24;
        if (c < 40) c = 80;
        if (rows) *rows = (uint8_t)r;
        if (cols) *cols = (uint8_t)c;
    }
}

static void host_putc(char c)
{
    fputc(c, stdout);
    fflush(stdout);
}

static void host_print_str(const char *str)
{
    if (str) {
        fputs(str, stdout);
        fflush(stdout);
    }
}

static int raw_read_byte(int timeout_ms)
{
    struct pollfd pfd;
    pfd.fd = STDIN_FILENO;
    pfd.events = POLLIN;
    pfd.revents = 0;
    int rc = poll(&pfd, 1, timeout_ms);
    if (rc <= 0 || !(pfd.revents & POLLIN)) return -1;
    unsigned char ch = 0;
    if (read(STDIN_FILENO, &ch, 1) != 1) return -1;
    return (int)ch;
}

static int host_get_key(void)
{
    int b0 = raw_read_byte(20);
    if (b0 < 0) return 0;
    if (b0 == 127) return BR_KEY_BS;
    if (b0 == 10) return BR_KEY_ENTER;
    if (b0 != BR_KEY_ESC) return b0;

    int b1 = raw_read_byte(25);
    if (b1 < 0) return BR_KEY_ESC;
    if (b1 == '[') {
        int b2 = raw_read_byte(25);
        if (b2 < 0) return BR_KEY_ESC;
        switch (b2) {
            case 'A': return BR_KEY_UP;
            case 'B': return BR_KEY_DOWN;
            case 'C': return BR_KEY_RIGHT;
            case 'D': return BR_KEY_LEFT;
            case 'H': return BR_KEY_HOME;
            case 'F': return BR_KEY_END;
            default:
                if (b2 >= '0' && b2 <= '9') {
                    int num = b2 - '0';
                    int b3 = raw_read_byte(25);
                    if (b3 == '~') {
                        switch (num) {
                            case 1: return BR_KEY_HOME;
                            case 2: return BR_KEY_INS;
                            case 3: return BR_KEY_DEL;
                            case 4: return BR_KEY_END;
                            case 5: return BR_KEY_PGUP;
                            case 6: return BR_KEY_PGDN;
                            case 7: return BR_KEY_HOME;
                            case 8: return BR_KEY_END;
                            default: return 0;
                        }
                    }
                }
                return 0;
        }
    } else if (b1 == 'O') {
        int b2 = raw_read_byte(25);
        if (b2 == 'A') return BR_KEY_UP;
        if (b2 == 'B') return BR_KEY_DOWN;
        if (b2 == 'C') return BR_KEY_RIGHT;
        if (b2 == 'D') return BR_KEY_LEFT;
        if (b2 == 'H') return BR_KEY_HOME;
        if (b2 == 'F') return BR_KEY_END;
        return 0;
    }
    return BR_KEY_ESC;
}

static int host_check_key(void)
{
    struct pollfd pfd;
    pfd.fd = STDIN_FILENO;
    pfd.events = POLLIN;
    pfd.revents = 0;
    return poll(&pfd, 1, 0) > 0 ? 1 : 0;
}

static void host_locate(uint8_t row, uint8_t col)
{
    char buf[32];
    snprintf(buf, sizeof(buf), "\033[%d;%dH", (int)row, (int)col);
    host_print_str(buf);
}

static void host_hide_cursor(void)
{
    host_print_str("\033[?25l");
}

static void host_show_cursor(void)
{
    host_print_str("\033[?25h");
}

static void host_set_status_msg(const char *msg)
{
    (void)msg;
}

static void host_redraw_screen(void)
{
    host_print_str("\033[2J\033[H");
}

static void host_render_status_bar(void)
{
}

static void host_modal_alert(const char *title, const char *msg1,
                             const char *msg2)
{
    uint8_t rows = 24, cols = 80;
    host_get_geometry(&rows, &cols);
    int width = 50;
    int height = 7;
    int top = (rows > height) ? ((rows - height) / 2) + 1 : 1;
    int left = (cols > width) ? ((cols - width) / 2) + 1 : 1;

    /* Top frame */
    host_locate((uint8_t)top, (uint8_t)left);
    host_putc('+');
    for (int i = 0; i < width - 2; ++i) host_putc('-');
    host_putc('+');

    /* Title row */
    host_locate((uint8_t)(top + 1), (uint8_t)left);
    host_putc('|');
    int tlen = title ? (int)strlen(title) : 0;
    int tpad1 = (width - 2 - tlen) / 2;
    int tpad2 = (width - 2 - tlen) - tpad1;
    for (int i = 0; i < tpad1; ++i) host_putc(' ');
    if (title) host_print_str(title);
    for (int i = 0; i < tpad2; ++i) host_putc(' ');
    host_putc('|');

    /* Double horizontal rule */
    host_locate((uint8_t)(top + 2), (uint8_t)left);
    host_putc('+');
    for (int i = 0; i < width - 2; ++i) host_putc('=');
    host_putc('+');

    /* Message line 1 */
    host_locate((uint8_t)(top + 3), (uint8_t)left);
    host_print_str("| ");
    int m1len = msg1 ? (int)strlen(msg1) : 0;
    if (m1len > width - 4) m1len = width - 4;
    int m1pad = width - 4 - m1len;
    if (msg1) {
        for (int i = 0; i < m1len; ++i) host_putc(msg1[i]);
    }
    for (int i = 0; i < m1pad; ++i) host_putc(' ');
    host_print_str(" |");

    /* Message line 2 */
    host_locate((uint8_t)(top + 4), (uint8_t)left);
    host_print_str("| ");
    int m2len = msg2 ? (int)strlen(msg2) : 0;
    if (m2len > width - 4) m2len = width - 4;
    int m2pad = width - 4 - m2len;
    if (msg2) {
        for (int i = 0; i < m2len; ++i) host_putc(msg2[i]);
    }
    for (int i = 0; i < m2pad; ++i) host_putc(' ');
    host_print_str(" |");

    /* Footer button */
    host_locate((uint8_t)(top + 5), (uint8_t)left);
    const char *foot = "Press any key to continue";
    int flen = (int)strlen(foot);
    int fpad1 = (width - 2 - flen) / 2;
    int fpad2 = (width - 2 - flen) - fpad1;
    host_putc('|');
    for (int i = 0; i < fpad1; ++i) host_putc(' ');
    host_print_str("\033[7m");
    host_print_str(foot);
    host_print_str("\033[0m");
    for (int i = 0; i < fpad2; ++i) host_putc(' ');
    host_putc('|');

    /* Bottom frame */
    host_locate((uint8_t)(top + 6), (uint8_t)left);
    host_putc('+');
    for (int i = 0; i < width - 2; ++i) host_putc('-');
    host_putc('+');

    while (host_get_key() <= 0) {
        usleep(5000);
    }
}

static int host_modal_confirm(const char *title, const char *msg,
                             const char *btn1, const char *btn2)
{
    (void)title; (void)msg; (void)btn1; (void)btn2;
    return 1;
}

static int host_get_block_bounds(uint16_t *r1, uint16_t *c1,
                                uint16_t *r2, uint16_t *c2)
{
    (void)r1; (void)c1; (void)r2; (void)c2;
    return 0;
}

static const char *host_get_doc_filename(void)
{
    return s_doc_filename;
}

static int host_save_file_dialog(char *dest, size_t max_len)
{
    (void)dest; (void)max_len;
    return -1;
}

static const se_host_api_t s_host_api = {
    sizeof(se_host_api_t),
    SE_PLUGIN_ABI_VERSION,
    0,
    host_fetch_line,
    host_store_line,
    host_insert_line,
    host_delete_line,
    host_clear_document,
    host_get_total_lines,
    s_active_line_buf,
    &s_active_line_len,
    &s_cur_row,
    &s_cur_col,
    &s_doc_modified,
    host_get_cursor,
    host_set_cursor,
    host_get_geometry,
    host_putc,
    host_print_str,
    host_get_key,
    host_check_key,
    host_locate,
    host_hide_cursor,
    host_show_cursor,
    host_set_status_msg,
    host_redraw_screen,
    host_render_status_bar,
    host_modal_alert,
    host_modal_confirm,
    host_get_block_bounds,
    host_get_doc_filename,
    host_save_file_dialog
};

/* Built-in Plugin Descriptors */
static const se_plugin_desc_t s_builtin_wordcnt = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_MODAL_UI,
    "WORDCNT",
    "Modal Dialog Summary",
    NULL, NULL, NULL, NULL
};

static const se_plugin_desc_t s_builtin_rot13 = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_DOC_MUTATE,
    "ROT13",
    "Mutates Active Document",
    NULL, NULL, NULL, NULL
};

static const se_plugin_desc_t s_builtin_beautify = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_DOC_MUTATE,
    "BEAUTIFY",
    "Mutates Active Document",
    NULL, NULL, NULL, NULL
};

/* Bridge Exported API */
void se_bridge_init(void)
{
    for (int i = 0; i < MAX_SLOTS; ++i) {
        memset(&s_slots[i], 0, sizeof(bridge_slot_t));
    }

    s_slots[0].active = 1;
    s_slots[0].is_builtin = 1;
    s_slots[0].desc = &s_builtin_wordcnt;
    strncpy(s_slots[0].name, "WORDCNT", sizeof(s_slots[0].name) - 1);
    strncpy(s_slots[0].desc_str, "Modal Dialog Summary",
            sizeof(s_slots[0].desc_str) - 1);
    s_slots[0].capabilities = SE_CAP_MODAL_UI;

    s_slots[1].active = 1;
    s_slots[1].is_builtin = 1;
    s_slots[1].desc = &s_builtin_rot13;
    strncpy(s_slots[1].name, "ROT13", sizeof(s_slots[1].name) - 1);
    strncpy(s_slots[1].desc_str, "Mutates Active Document",
            sizeof(s_slots[1].desc_str) - 1);
    s_slots[1].capabilities = SE_CAP_DOC_MUTATE;

    s_slots[2].active = 1;
    s_slots[2].is_builtin = 1;
    s_slots[2].desc = &s_builtin_beautify;
    strncpy(s_slots[2].name, "BEAUTIFY", sizeof(s_slots[2].name) - 1);
    strncpy(s_slots[2].desc_str, "Mutates Active Document",
            sizeof(s_slots[2].desc_str) - 1);
    s_slots[2].capabilities = SE_CAP_DOC_MUTATE;
}

int se_bridge_load_so(int slot, const char *path)
{
    if (slot < 0 || slot >= MAX_SLOTS || !path || !path[0]) return -1;
    void *h = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!h) return -1;

    se_plugin_get_desc_fn get_desc =
        (se_plugin_get_desc_fn)dlsym(h, SE_PLUGIN_ENTRY_SYM);
    if (!get_desc) {
        dlclose(h);
        return -1;
    }

    const se_plugin_desc_t *desc = get_desc();
    if (!desc || desc->magic != SE_PLUGIN_MAGIC ||
        desc->abi_version != SE_PLUGIN_ABI_VERSION || !desc->execute) {
        dlclose(h);
        return -1;
    }

    if (s_slots[slot].dl_handle) {
        dlclose(s_slots[slot].dl_handle);
    }

    s_slots[slot].active = 1;
    s_slots[slot].is_builtin = 0;
    s_slots[slot].dl_handle = h;
    s_slots[slot].desc = desc;
    strncpy(s_slots[slot].so_path, path, sizeof(s_slots[slot].so_path) - 1);
    memset(s_slots[slot].name, 0, sizeof(s_slots[slot].name));
    memcpy(s_slots[slot].name, desc->name, sizeof(desc->name));
    s_slots[slot].name[sizeof(s_slots[slot].name) - 1] = '\0';

    memset(s_slots[slot].desc_str, 0, sizeof(s_slots[slot].desc_str));
    memcpy(s_slots[slot].desc_str, desc->description,
           sizeof(desc->description));
    s_slots[slot].desc_str[sizeof(s_slots[slot].desc_str) - 1] = '\0';
    s_slots[slot].capabilities = desc->capabilities;
    return slot;
}

int se_bridge_unload_slot(int slot)
{
    if (slot < 0 || slot >= MAX_SLOTS || !s_slots[slot].active) return -1;
    if (s_slots[slot].dl_handle) {
        dlclose(s_slots[slot].dl_handle);
        s_slots[slot].dl_handle = NULL;
    }
    memset(&s_slots[slot], 0, sizeof(bridge_slot_t));
    return 0;
}

void se_bridge_cleanup(void)
{
    for (int i = 0; i < MAX_SLOTS; ++i) {
        if (!s_slots[i].is_builtin && s_slots[i].dl_handle) {
            dlclose(s_slots[i].dl_handle);
            s_slots[i].dl_handle = NULL;
        }
        memset(&s_slots[i], 0, sizeof(bridge_slot_t));
    }
    for (int i = 0; i < s_total_lines; ++i) {
        free(s_lines[i]);
        s_lines[i] = NULL;
    }
    s_total_lines = 0;
}

int se_bridge_autoload(void)
{
    FILE *fp = fopen("plugins/PLUGIN.CFG", "r");
    if (!fp) fp = fopen("PLUGIN.CFG", "r");
    if (fp) {
        char line[128];
        while (fgets(line, sizeof(line), fp)) {
            char *p = line;
            while (*p == ' ' || *p == '\t') p++;
            if (strncmp(p, "SLOT", 4) == 0 &&
                p[4] >= '0' && p[4] <= '7' && p[5] == '=') {
                int slot = p[4] - '0';
                char *name = p + 6;
                char *end = name + strlen(name);
                while (end > name && (*(end - 1) == '\r' ||
                                      *(end - 1) == '\n' ||
                                      *(end - 1) == ' ' ||
                                      *(end - 1) == '\t')) {
                    end--;
                    *end = '\0';
                }
                if (*name != '\0') {
                    char probe[256];
                    char base[64];
                    strncpy(base, name, sizeof(base) - 1);
                    base[sizeof(base) - 1] = '\0';
                    char *dot = strrchr(base, '.');
                    if (dot) *dot = '\0';
                    for (int j = 0; base[j]; ++j) {
                        if (base[j] >= 'A' && base[j] <= 'Z') {
                            base[j] = (char)(base[j] + 32);
                        }
                    }
                    snprintf(probe, sizeof(probe), "plugins/%s.so", base);
                    if (access(probe, R_OK) == 0) {
                        se_bridge_load_so(slot, probe);
                        continue;
                    }
                    snprintf(probe, sizeof(probe), "./%s.so", base);
                    if (access(probe, R_OK) == 0) {
                        se_bridge_load_so(slot, probe);
                        continue;
                    }
                }
            }
        }
        fclose(fp);
    }

    if (!s_slots[3].active) {
        if (access("plugins/markdown.so", R_OK) == 0) {
            se_bridge_load_so(3, "plugins/markdown.so");
        } else if (access("./markdown.so", R_OK) == 0) {
            se_bridge_load_so(3, "./markdown.so");
        }
    }
    return s_slots[3].active ? 3 : -1;
}

int se_bridge_is_slot_active(int slot)
{
    if (slot >= 0 && slot < MAX_SLOTS) return s_slots[slot].active;
    return 0;
}

int se_bridge_is_slot_builtin(int slot)
{
    if (slot >= 0 && slot < MAX_SLOTS) return s_slots[slot].is_builtin;
    return 0;
}

const char *se_bridge_get_slot_name(int slot)
{
    if (slot >= 0 && slot < MAX_SLOTS && s_slots[slot].active) {
        return s_slots[slot].name;
    }
    return "--------";
}

const char *se_bridge_get_slot_desc(int slot)
{
    if (slot >= 0 && slot < MAX_SLOTS && s_slots[slot].active) {
        return s_slots[slot].desc_str;
    }
    return "";
}

int se_bridge_get_slot_caps(int slot)
{
    if (slot >= 0 && slot < MAX_SLOTS && s_slots[slot].active) {
        return (int)s_slots[slot].capabilities;
    }
    return 0;
}

void se_bridge_clear_lines(void)
{
    for (int i = 0; i < s_total_lines; ++i) {
        free(s_lines[i]);
        s_lines[i] = NULL;
    }
    s_total_lines = 0;
}

void se_bridge_append_line(const char *line)
{
    if (s_total_lines < MAX_DOC_LINES) {
        s_lines[s_total_lines++] = strdup(line ? line : "");
    }
}

void se_bridge_set_state(int cur_row, int cur_col, int modified, const char *fn)
{
    s_cur_row = (uint16_t)cur_row;
    s_cur_col = (uint16_t)cur_col;
    s_doc_modified = (uint8_t)modified;
    if (fn) {
        strncpy(s_doc_filename, fn, sizeof(s_doc_filename) - 1);
        s_doc_filename[sizeof(s_doc_filename) - 1] = '\0';
    } else {
        s_doc_filename[0] = '\0';
    }
    if (s_cur_row < s_total_lines && s_lines[s_cur_row]) {
        strncpy(s_active_line_buf, s_lines[s_cur_row],
                sizeof(s_active_line_buf) - 1);
        s_active_line_buf[sizeof(s_active_line_buf) - 1] = '\0';
        s_active_line_len = (uint16_t)strlen(s_active_line_buf);
    } else {
        s_active_line_buf[0] = '\0';
        s_active_line_len = 0;
    }
}

int se_bridge_exec_slot(int slot, int action)
{
    if (slot < 0 || slot >= MAX_SLOTS || !s_slots[slot].active) return -1;
    if (s_slots[slot].is_builtin) {
        return slot;
    }
    const se_plugin_desc_t *d = s_slots[slot].desc;
    if (!d) return -1;

    if (action == 1) {
        if (d->about) return d->about(&s_host_api, NULL);
        return 0;
    } else if (action == 2) {
        if (d->config) return d->config(&s_host_api, NULL);
        return 0;
    }

    if (!d->execute) return -1;
    return d->execute(&s_host_api, NULL);
}

int se_bridge_get_total_lines(void)
{
    return s_total_lines;
}

int se_bridge_get_cur_row(void)
{
    return (int)s_cur_row;
}

int se_bridge_get_cur_col(void)
{
    return (int)s_cur_col;
}

int se_bridge_get_modified(void)
{
    return (int)s_doc_modified;
}

const char *se_bridge_get_line(int row)
{
    if (row >= 0 && row < s_total_lines) {
        return s_lines[row] ? s_lines[row] : "";
    }
    return "";
}

/* String buffer helpers for Algol 68 interop */
void se_bridge_str_clear(void)
{
    s_str_len = 0;
    s_str_buf[0] = '\0';
}

void se_bridge_str_put(int c)
{
    if (s_str_len < (int)sizeof(s_str_buf) - 1) {
        s_str_buf[s_str_len++] = (char)c;
        s_str_buf[s_str_len] = '\0';
    }
}

int se_bridge_str_len(void)
{
    return s_str_len;
}

int se_bridge_str_get(int idx)
{
    if (idx >= 1 && idx <= s_str_len) {
        return (unsigned char)s_str_buf[idx - 1];
    }
    return 0;
}

void se_bridge_append_str_buf_line(void)
{
    se_bridge_append_line(s_str_buf);
}

int se_bridge_load_so_str(int slot)
{
    return se_bridge_load_so(slot, s_str_buf);
}

void se_bridge_set_state_str(int cur_row, int cur_col, int modified)
{
    se_bridge_set_state(cur_row, cur_col, modified, s_str_buf);
}

void se_bridge_set_line_to_str_buf(int row)
{
    const char *l = se_bridge_get_line(row);
    se_bridge_str_clear();
    if (l) {
        while (*l && s_str_len < (int)sizeof(s_str_buf) - 1) {
            s_str_buf[s_str_len++] = *l++;
        }
        s_str_buf[s_str_len] = '\0';
    }
}

void se_bridge_set_slot_name_to_str_buf(int slot)
{
    const char *n = se_bridge_get_slot_name(slot);
    se_bridge_str_clear();
    if (n) {
        while (*n && s_str_len < (int)sizeof(s_str_buf) - 1) {
            s_str_buf[s_str_len++] = *n++;
        }
        s_str_buf[s_str_len] = '\0';
    }
}

void se_bridge_set_slot_desc_to_str_buf(int slot)
{
    const char *d = se_bridge_get_slot_desc(slot);
    se_bridge_str_clear();
    if (d) {
        while (*d && s_str_len < (int)sizeof(s_str_buf) - 1) {
            s_str_buf[s_str_len++] = *d++;
        }
        s_str_buf[s_str_len] = '\0';
    }
}
