/*==============================================================================
 * UI_RENDER.C: Core Subsystem - Screen Drawing, Status Bar & Tilde Discipline
 *
 * Purpose:
 *   Implements full document window repaints, line rendering with tab
 *   expansion and horizontal panning, column 0 tilde margin discipline,
 *   and inverse video status bar rendering matching docs/UI_UX_DESIGN.md.
 *   C semantic equivalent to src/core/ui_render.asm.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include "../include/config.h"
#include "../include/buffer.h"
#include "../include/editor.h"
#include "../include/block.h"
#include "../include/memory.h"
#include "../include/file_io.h"
#include "../include/ui.h"
#include "../include/ui_modal.h"
#include "../include/ui_browser.h"
#include "../include/plugin.h"
#include "../include/hal.h"
#ifdef __CPM__
#include <cpm.h>
#endif

/* Global Display State Variables */
uint8_t g_active_cols = SCREEN_COLS_80;
uint8_t g_active_rows = SCREEN_ROWS_24;
uint8_t g_is_splash_screen = 0;
uint8_t g_need_screen_render = 1;
uint8_t g_need_line_render = 0;
uint8_t g_need_status_render = 1;
#ifndef __CPM__
char    g_status_msg[80];
#endif

void ui_init(void)
{
    if (g_config.screen_mode == MODE_120X40) {
        g_active_cols = SCREEN_COLS_120;
        g_active_rows = SCREEN_ROWS_40;
#ifndef __CPM__
    } else if (g_config.screen_mode == MODE_NATIVE) {
        uint8_t ncols = 0, nrows = 0;
        if (hal_console_get_native_size(&ncols, &nrows) == 0 &&
            ncols >= SCREEN_COLS_80 && nrows >= SCREEN_ROWS_24) {
            g_active_cols = ncols;
            g_active_rows = nrows;
        } else {
            g_active_cols = SCREEN_COLS_80;
            g_active_rows = SCREEN_ROWS_24;
        }
#endif
    } else {
        g_active_cols = SCREEN_COLS_80;
        g_active_rows = SCREEN_ROWS_24;
    }
    hal_console_init();
    clear_screen();
}

void clear_screen(void)
{
    hal_console_clear();
}

#ifndef __CPM__
void set_status_msg(const char *msg)
{
    g_status_msg[0] = '\0';
    if (msg && *msg) {
        modal_show_notification("Notice", msg);
    }
}
#endif

static void set_inv(uint8_t *in_inv, uint8_t w)
{
    if (w != *in_inv) {
        if (w) hal_console_inverse_on();
        else hal_console_inverse_off();
        *in_inv = w;
    }
}

static void render_row_content(uint8_t screen_row, uint16_t doc_row)
{
    char *line_buf = g_scratch_line_buf;
    uint16_t len;
    uint16_t vis_col = 0;
    uint16_t i;
    uint8_t tab_w = g_config.tab_width ? g_config.tab_width : 8;
    uint8_t max_content_cols = g_active_cols;

    hal_console_locate(screen_row, 1);

    if (doc_row >= g_doc_total_lines) {
        /* Beyond EOF: Column 0 Tilde Margin Discipline */
        hal_console_putc('~');
        hal_console_clear_eol();
        return;
    }

    len = fetch_line_to_buffer(doc_row, line_buf, MAX_ACTIVE_PAYLOAD);

    {
        uint8_t in_inv = 0;
        uint16_t r_edge = (uint16_t)(g_horiz_pan_offset + max_content_cols);
        uint16_t r_edge_1 = (uint16_t)(r_edge - 1);
        for (i = 0; i < len && vis_col < r_edge; i++) {
            char c = line_buf[i];
            int in_blk = (g_block_mode != BLOCK_MODE_OFF) ?
                         check_cursor_in_block(doc_row, i) : 0;
            if (c == '\t') {
                uint16_t next_tab = (uint16_t)((vis_col / tab_w + 1) * tab_w);
                while (vis_col < next_tab && vis_col < r_edge) {
                    if (vis_col >= g_horiz_pan_offset) {
                        int cont_hl = (g_block_mode == BLOCK_MODE_OFF &&
                                       vis_col == r_edge_1 &&
                                       (vis_col + 1 < next_tab || i + 1 < len));
                        set_inv(&in_inv, (uint8_t)(in_blk || cont_hl));
                        hal_console_putc(' ');
                    }
                    vis_col++;
                }
            } else {
                if (vis_col >= g_horiz_pan_offset) {
                    int cont_hl = (g_block_mode == BLOCK_MODE_OFF &&
                                   vis_col == r_edge_1 && i + 1 < len);
                    set_inv(&in_inv, (uint8_t)(in_blk || cont_hl));
                    hal_console_putc(c);
                }
                vis_col++;
            }
        }
        if (in_inv) {
            hal_console_inverse_off();
        }
    }
    hal_console_clear_eol();
}

void render_screen(void)
{
    uint8_t r;
    uint8_t text_rows = g_active_rows - 1;

    hal_console_hide_cursor();
    for (r = 1; r <= text_rows; r++) {
        uint16_t doc_row = g_top_doc_row + (r - 1);
        render_row_content(r, doc_row);
    }
    render_status_bar();
    hal_console_show_cursor();
}

void render_current_line(void)
{
    if (g_cur_doc_row >= g_top_doc_row &&
        g_cur_doc_row < g_top_doc_row + (g_active_rows - 1)) {
        uint8_t screen_row = (uint8_t)((g_cur_doc_row - g_top_doc_row) + 1);
        hal_console_hide_cursor();
        render_row_content(screen_row, g_cur_doc_row);
        hal_console_show_cursor();
    }
}

#ifndef __CPM__
void render_buffer_line(uint16_t row)
{
    if (row >= g_top_doc_row &&
        row < g_top_doc_row + (g_active_rows - 1)) {
        uint8_t screen_row = (uint8_t)((row - g_top_doc_row) + 1);
        hal_console_hide_cursor();
        render_row_content(screen_row, row);
        hal_console_show_cursor();
    }
}
#endif

char *se_append_u16(char *p, uint16_t val)
{
    char tmp[6];
    uint8_t n = 0;
    if (val == 0) {
        *p++ = '0';
        *p = '\0';
        return p;
    }
    while (val > 0) {
        tmp[n++] = (char)('0' + (val % 10));
        val /= 10;
    }
    while (n > 0) {
        *p++ = tmp[--n];
    }
    *p = '\0';
    return p;
}

#ifdef __CPM__
#define append_u16 se_append_u16

static char *copy_padded(char *dst, const char *src, uint8_t width)
{
    uint8_t n = 0;
    while (*src && n < width) {
        *dst++ = *src++;
        n++;
    }
    while (n < width) {
        *dst++ = ' ';
        n++;
    }
    return dst;
}

static uint16_t s_rsb_vis_col;
static uint16_t s_rsb_cnt;
static uint8_t s_rsb_pad;
static const char *s_rsb_f4;

void render_status_bar(void)
{
#define nbuf     (g_scratch_line_buf + 0)
#define raw_name (g_scratch_line_buf + 32)
#define sbuf     (g_scratch_line_buf + 50)
#define core     (g_scratch_line_buf + 68)
    char *p;
    char *endp;

    s_rsb_vis_col = 0;
    s_rsb_f4 = "^K: Editor keys";

    if (g_doc_total_lines > 0 && g_cur_doc_row < g_doc_total_lines) {
        checkout_active_line(g_cur_doc_row);
        s_rsb_vis_col = calc_visual_col(g_active_line_buf, g_cur_col);
    }

    if (!g_current_filename[0]) {
        strcpy(raw_name, "(Untitled)");
    } else if (!strchr(g_current_filename, ':')) {
        raw_name[0] = (char)('A' + bdos(25, 0));
        raw_name[1] = ':';
        strncpy(raw_name + 2, g_current_filename, 14);
        raw_name[16] = '\0';
    } else {
        strncpy(raw_name, g_current_filename, 16);
        raw_name[16] = '\0';
    }
    s_rsb_pad = (uint8_t)strlen(raw_name);
    if (g_doc_modified) {
        if (s_rsb_pad > 13) {
            s_rsb_pad = 13;
        }
        raw_name[s_rsb_pad] = '*';
        raw_name[s_rsb_pad + 1] = '\0';
    } else if (s_rsb_pad > 14) {
        raw_name[14] = '\0';
    }

    if (g_is_splash_screen) {
        s_rsb_cnt = 320;
        if (g_doc_total_lines > 1) {
            uint16_t slots = (10 * 256 > g_doc_total_lines) ?
                             (10 * 256 - g_doc_total_lines) : 0;
            s_rsb_cnt = slots >> 3;
        }
        strcpy(sbuf, "Free: ");
        p = append_u16(sbuf + 6, s_rsb_cnt);
        strcpy(p, " KB");
        s_rsb_f4 = sbuf;
    } else if (g_block_mode == BLOCK_MODE_SELECTING ||
               g_block_mode == BLOCK_MODE_SOLIDIFIED) {
        uint8_t is_sel = (g_block_mode == BLOCK_MODE_SELECTING);
        const char *unit;
        normalize_block_bounds();
        if (g_norm_start_row == g_norm_end_row) {
            s_rsb_cnt = (g_norm_end_col >= g_norm_start_col) ?
                (g_norm_end_col - g_norm_start_col) : 0;
            unit = (!is_sel && s_rsb_cnt >= 100) ? "c" :
                   ((s_rsb_cnt == 1) ? " char" : " chars");
        } else {
            s_rsb_cnt = (g_norm_end_row >= g_norm_start_row) ?
                (g_norm_end_row - g_norm_start_row +
                 ((g_norm_end_col > 0) ? 1 : 0)) : 1;
            unit = (!is_sel && s_rsb_cnt >= 100) ? "L" :
                   ((s_rsb_cnt == 1) ? " line" : " lines");
        }
        strcpy(sbuf, is_sel ? "Sel: " : "Block: ");
        p = append_u16(sbuf + (is_sel ? 5 : 7), s_rsb_cnt);
        strcpy(p, unit);
        s_rsb_f4 = sbuf;
    } else if (g_horiz_pan_offset > 0) {
        strcpy(sbuf, "[Pan +");
        p = append_u16(sbuf + 6, g_horiz_pan_offset);
        strcpy(p, "]");
        s_rsb_f4 = sbuf;
    } else if (!g_insert_mode) {
        s_rsb_f4 = "Overwrite mode";
    }

    p = core;
    *p++ = '|';
    *p++ = ' ';
    p = copy_padded(p, raw_name, 14);
    memcpy(p, (g_active_cols == SCREEN_COLS_120) ? " | 120x40 | "
                                                 : " |  80x24 | ", 12);
    p += 12;
    memcpy(p, g_is_loading_file ? "      | " :
              ((g_file_format == FMT_CPM) ? "CP/M  | " : "Linux | "), 8);
    p += 8;
    p = copy_padded(p, s_rsb_f4, 15);
    memcpy(p, " | Line ", 8);
    p += 8;
    if (g_is_loading_file) {
        strcpy(p, "   1/---- Col 0   |");
    } else {
        endp = append_u16(nbuf, (uint16_t)(g_cur_doc_row + 1));
        for (s_rsb_pad = (uint8_t)(endp - nbuf); s_rsb_pad < 4; s_rsb_pad++) {
            *p++ = ' ';
        }
        strcpy(p, nbuf);
        p += (uint8_t)(endp - nbuf);
        *p++ = '/';
        append_u16(nbuf, g_doc_total_lines);
        p = copy_padded(p, nbuf, 4);
        memcpy(p, " Col ", 5);
        p += 5;
        append_u16(nbuf, s_rsb_vis_col);
        p = copy_padded(p, nbuf, 3);
        strcpy(p, " |");
    }

    s_rsb_pad = (g_active_cols > 78) ? (uint8_t)((g_active_cols - 78) / 2) : 0;

    hal_console_locate(g_active_rows, 1);
    hal_console_inverse_on();
    while (s_rsb_pad--) {
        hal_console_putc(' ');
    }
    hal_console_puts(core);
    s_rsb_pad = (g_active_cols > 78) ?
                (uint8_t)(g_active_cols - 78 - ((g_active_cols - 78) / 2)) : 0;
    while (s_rsb_pad--) {
        hal_console_putc(' ');
    }
    hal_console_inverse_off();
#undef raw_name
#undef sbuf
#undef core
#undef nbuf
}
#else
void render_status_bar(void)
{
    char raw_name[260];
    char sbuf[20];
    char geom_buf[16];
    const char *fname;
    const char *fmt_str;
    const char *f4 = "^K: Editor keys";
    char core[256];
    char full_bar[256];
    size_t core_len;
    size_t i, idx;
    uint16_t vis_col = 0;

    fname = g_current_filename[0] ? g_current_filename : "(Untitled)";
    strncpy(raw_name, fname, sizeof(raw_name) - 2);
    raw_name[sizeof(raw_name) - 2] = '\0';
    i = strlen(raw_name);
    if (g_doc_modified) {
        if (i > 13) {
            i = 13;
        }
        raw_name[i] = '*';
        raw_name[i + 1] = '\0';
    } else if (i > 14) {
        raw_name[14] = '\0';
    }

    if (g_active_cols == SCREEN_COLS_80 && g_active_rows == SCREEN_ROWS_24) {
        strcpy(geom_buf, " 80x24");
    } else if (g_active_cols == SCREEN_COLS_120 &&
               g_active_rows == SCREEN_ROWS_40) {
        strcpy(geom_buf, "120x40");
    } else {
        snprintf(geom_buf, sizeof(geom_buf), "%ux%u",
                 (unsigned)g_active_cols, (unsigned)g_active_rows);
    }

    fmt_str = (g_file_format == FMT_CPM) ? "CP/M " : "Linux";

    if (g_is_splash_screen) {
        f4 = "";
    } else if (g_block_mode == BLOCK_MODE_SELECTING ||
               g_block_mode == BLOCK_MODE_SOLIDIFIED) {
        uint8_t is_sel = (g_block_mode == BLOCK_MODE_SELECTING);
        uint16_t cnt;
        const char *unit;
        normalize_block_bounds();
        if (g_norm_start_row == g_norm_end_row) {
            cnt = (g_norm_end_col >= g_norm_start_col) ?
                (g_norm_end_col - g_norm_start_col) : 0;
            unit = (!is_sel && cnt >= 100) ? "c" :
                   ((cnt == 1) ? " char" : " chars");
        } else {
            cnt = (g_norm_end_row >= g_norm_start_row) ?
                (g_norm_end_row - g_norm_start_row +
                 ((g_norm_end_col > 0) ? 1 : 0)) : 1;
            unit = (!is_sel && cnt >= 100) ? "L" :
                   ((cnt == 1) ? " line" : " lines");
        }
        snprintf(sbuf, sizeof(sbuf), "%s: %u%s",
                 is_sel ? "Sel" : "Block", (unsigned)cnt, unit);
        f4 = sbuf;
    } else if (g_horiz_pan_offset > 0) {
        snprintf(sbuf, sizeof(sbuf), "[Pan +%u]",
                 (unsigned)g_horiz_pan_offset);
        f4 = sbuf;
    } else if (!g_insert_mode) {
        f4 = "Overwrite mode";
    }

    if (g_doc_total_lines > 0 && g_cur_doc_row < g_doc_total_lines) {
        checkout_active_line(g_cur_doc_row);
        vis_col = calc_visual_col(g_active_line_buf, g_cur_col);
    }

    snprintf(core, sizeof(core),
             "| %-14.14s | %-6s | %s | %-15.15s | Line %4u/%-4u Col %-3u |",
             raw_name,
             geom_buf,
             fmt_str,
             f4,
             (unsigned)(g_cur_doc_row + 1),
             (unsigned)g_doc_total_lines,
             (unsigned)vis_col);
    core_len = strlen(core);

    if (core_len < g_active_cols) {
        size_t pad = g_active_cols - core_len;
        size_t left_pad = pad / 2;
        size_t right_pad = pad - left_pad;
        idx = 0;
        for (i = 0; i < left_pad && idx + 1 < sizeof(full_bar); i++) {
            full_bar[idx++] = ' ';
        }
        for (i = 0; i < core_len && idx + 1 < sizeof(full_bar); i++) {
            full_bar[idx++] = core[i];
        }
        for (i = 0; i < right_pad && idx + 1 < sizeof(full_bar); i++) {
            full_bar[idx++] = ' ';
        }
        full_bar[idx] = '\0';
    } else {
        size_t copy_len = (size_t)g_active_cols;
        if (copy_len >= sizeof(full_bar)) {
            copy_len = sizeof(full_bar) - 1;
        }
        memcpy(full_bar, core, copy_len);
        full_bar[copy_len] = '\0';
    }

    hal_console_locate(g_active_rows, 1);
    hal_console_inverse_on();
    hal_console_puts(full_bar);
    hal_console_inverse_off();
}
#endif

#ifdef __CPM__
static uint8_t s_t1_top, s_t1_left, s_t1_r, s_t1_c;
static char s_t1_ch;

static const char *s_t1_tok[6] = {
    "  type   [",
    "Ctrl+",
    "Application Memory",
    "Active: Line Slots (",
    "Press any key to continue",
    "]  or  [^"
};

static void t1_puts(const char *s)
{
    uint8_t b;
    while ((b = (uint8_t)*s++) != 0) {
        if (b >= 0x80) {
            b &= 0x7F;
            while (b--) {
                hal_console_putc(' ');
            }
        } else if (b <= 6) {
            hal_console_puts(s_t1_tok[b - 1]);
        } else {
            hal_console_putc((char)b);
        }
    }
}

void render_tier1_workspace_screen(const char **lines,
                                   size_t count,
                                   size_t content_width)
{
    clear_screen();
    s_t1_top = (g_active_rows > 1) ? (uint8_t)(g_active_rows - 1) : 23;
    if (s_t1_top > count) {
        s_t1_top = (uint8_t)(((s_t1_top - count) / 2) + 1);
    } else {
        s_t1_top = 1;
    }
    s_t1_left = (g_active_cols > content_width)
                ? (uint8_t)(((g_active_cols - content_width) / 2) + 1)
                : 2;
    if (s_t1_left < 2) {
        s_t1_left = 2;
    }

    /* Column 0 Tilde Margin Discipline for all rows 1..avail_rows */
    for (s_t1_r = 1; s_t1_r < g_active_rows; s_t1_r++) {
        hal_console_putc('~');
        if (s_t1_r >= s_t1_top && s_t1_r < (uint8_t)(s_t1_top + count)) {
            const char *lp = lines[s_t1_r - s_t1_top];
            s_t1_ch = lp[0];
            if ((s_t1_ch == '=' || s_t1_ch == '-') && lp[1] == '\0') {
                for (s_t1_c = 1; s_t1_c < g_active_cols; s_t1_c++) {
                    hal_console_putc(s_t1_ch);
                }
            } else if (s_t1_ch != '\0') {
                hal_console_locate(s_t1_r, s_t1_left);
                t1_puts(lp);
            }
        }
        hal_console_clear_eol();
        if (s_t1_r < (uint8_t)(g_active_rows - 1)) {
            hal_console_puts("\r\n");
        }
    }

    /* Universal Status Bar presence on Row HOST_ROWS */
    render_status_bar();
}
#else
void render_tier1_workspace_screen(const char **lines,
                                   size_t count,
                                   size_t content_width)
{
    uint8_t avail_rows;
    uint8_t top_row;
    uint8_t left_col;
    uint8_t r;
    size_t line_idx;

    clear_screen();
    avail_rows = (g_active_rows > 1) ? (g_active_rows - 1) : 23;
    top_row = (avail_rows > count)
              ? (uint8_t)(((avail_rows - count) / 2) + 1)
              : 1;
    left_col = (g_active_cols > content_width)
               ? (uint8_t)(((g_active_cols - content_width) / 2) + 1)
               : 2;
    if (left_col < 2) {
        left_col = 2;
    }

    /* Column 0 Tilde Margin Discipline for all rows 1..avail_rows */
    for (r = 1; r <= avail_rows; r++) {
        hal_console_locate(r, 1);
        hal_console_putc('~');
        if (r >= top_row && r < top_row + count) {
            line_idx = r - top_row;
            char ch = lines[line_idx][0];
            if ((ch == '=' || ch == '-') && lines[line_idx][1] == '\0') {
                uint8_t c;
                for (c = 1; c < g_active_cols; c++) {
                    hal_console_putc(ch);
                }
            } else if (ch != '\0') {
                hal_console_locate(r, left_col);
                hal_console_puts(lines[line_idx]);
            }
        }
        hal_console_clear_eol();
    }

    /* Universal Status Bar presence on Row HOST_ROWS */
    render_status_bar();
}
#endif

#ifdef __CPM__
extern char g_ramdrive_char;
#endif

static uint8_t s_cfg_saved_flag = 0;

#ifdef __CPM__
static const char *s_splash_lines[] = {
    "           SE - Screen Editor",
    "",
    "\x01" "E]  or  [Enter] to edit",
    "\x01" "N]" "\x8e" "to new file",
    "  type   [O]  or  [^O]    to open file",
    "  type   [S]  or  [^S]    to save file",
    "\x01" "W\x06" "W]" "\x84" "to close file",
    "\x01" "L\x06" "L]" "\x84" "to goto line",
    "\x01" "A]" "\x8e" "for about",
    "\x01" "M]" "\x8e" "for memory info",
    "\x01" "P]" "\x8e" "for plugins",
    "\x01" "^P]" "\x8d" "for context plugin menu",
    "\x01" "C]" "\x8e" "to configure",
    "\x01" "1]" "\x8e" "set 80x24",
    "\x01" "2]" "\x8e" "set 120x40",
    "\x01" "Q\x06" "Q]" "\x84" "to exit",
    "",
    NULL,
    NULL,
    NULL,
    NULL
};
#else
static const char *s_splash_lines[] = {
    "           SE - Screen Editor",
    "",
    "  type   [E]  or  [Enter] to edit",
    "  type   [N]              to new file",
    "  type   [O]  or  [^O]    to open file",
    "  type   [S]  or  [^S]    to save file",
    "  type   [W]  or  [^W]    to close file",
    "  type   [L]  or  [^L]    to goto line",
    "  type   [A]              for about",
    "  type   [M]              for memory info",
    "  type   [P]              for plugins",
    "  type   [^P]             for context plugin menu",
    "  type   [C]              to configure",
    "  type   [1]              set 80x24",
    "  type   [2]              set 120x40",
    "  type   [3]              set native",
    "  type   [Q]  or  [^Q]    to exit",
    "",
    NULL,
    NULL,
    NULL,
    NULL
};
#endif

static void render_splash_content(void)
{
#ifdef __CPM__
    const size_t base = 17;
#else
    const size_t base = 18;
#endif
    if (g_config.screen_mode == MODE_120X40) {
        s_splash_lines[base] = "Active Screen : [120x40 (Modern Default)]";
#ifndef __CPM__
    } else if (g_config.screen_mode == MODE_NATIVE) {
        s_splash_lines[base] = "Active Screen : [Native (Dynamic Console)]";
#endif
    } else {
        s_splash_lines[base] = "Active Screen : [80x24 (Classic Terminal)]";
    }
#ifdef __CPM__
    if (!g_ramdrive_char || g_config.ramdrive_mode == RAMDRV_MODE_DISABLED) {
        s_splash_lines[base + 1] = "RAM Drive     : [None Detected]";
    } else if (g_config.ramdrive_mode == RAMDRV_MODE_ENABLED) {
        s_splash_lines[base + 1] = "RAM Drive (A:): [Overwritten (Max RAM)]";
    } else if (g_config.ramdrive_mode == RAMDRV_MODE_HIBERNATE) {
        s_splash_lines[base + 1] = "RAM Drive (A:): [Hibernated (Temp Image)]";
    } else {
        s_splash_lines[base + 1] = "RAM Drive (A:): [Preserved (Active)]";
    }
    if (g_ramdrive_char && g_config.ramdrive_mode != RAMDRV_MODE_DISABLED) {
        ((char *)s_splash_lines[base + 1])[11] = g_ramdrive_char;
    }
    if (g_config.plugin_mode == PLUGIN_MODE_DISABLED) {
        s_splash_lines[base + 2] = "Plugin System : [Disabled]";
    } else if (g_config.plugin_mode == PLUGIN_MODE_ONDEMAND) {
        s_splash_lines[base + 2] = "Plugin System : [On Demand]";
    } else {
        s_splash_lines[base + 2] = "Plugin System : [Operational]";
    }
#else
    s_splash_lines[base + 1] = "RAM Drive     : [None Detected]";
    s_splash_lines[base + 2] = "Plugin System : [Builtin]";
#endif
    s_splash_lines[base + 3] = (g_config.lines_mode == 1) ?
        "Max Lines     : [32,768 lines]" :
        "Max Lines     : [16,384 lines]";

    render_tier1_workspace_screen(s_splash_lines, base + 4, 40);
}

static int splash_confirm_exit_editor(void)
{
    if (g_doc_modified) {
        g_is_splash_screen = 0;
        clear_screen();
        render_screen();
        if (modal_confirm_save_changes() != MODAL_RES_OK) {
            return 0;
        }
    }
    return 1;
}

static void apply_screen_mode(uint8_t mode)
{
    clear_screen();
    g_config.screen_mode = mode;
    if (mode == MODE_120X40) {
        g_active_cols = SCREEN_COLS_120;
        g_active_rows = SCREEN_ROWS_40;
    } else {
        g_active_cols = SCREEN_COLS_80;
        g_active_rows = SCREEN_ROWS_24;
        if (g_cur_doc_row >= g_top_doc_row + 23) {
            g_cur_doc_row = (uint16_t)(g_top_doc_row + 22);
            checkout_active_line(g_cur_doc_row);
        }
    }
}

#ifdef __CPM__
static int s_sss_k;
static uint8_t s_prev_splash;
static uint8_t s_sss_need_render;
#endif

void show_splash_screen(void)
{
#ifdef __CPM__
#define k s_sss_k
#define dlg_fname (g_scratch_line_buf + 32)
#define need_render s_sss_need_render
#define prev_splash s_prev_splash
#else
    int k;
    char dlg_fname[256];
    uint8_t need_render = 1;
    uint8_t prev_splash;
#endif

    hal_console_hide_cursor();
    g_is_splash_screen = 1;
#ifdef __CPM__
    need_render = 1;
#endif

    while (1) {
        if (need_render) {
            render_splash_content();
            need_render = 0;
        }
        while ((k = hal_console_getkey()) <= 0) {
            /* Wait for user keystroke */
        }
        if (k >= 'a' && k <= 'z') k -= 32;

        if (k == 'Q' || k == KEY_CTRL_Q) {
            if (!splash_confirm_exit_editor()) {
                break;
            }
            g_editor_exit_flag = 1;
            break;
        } else if (k == 'E' || k == KEY_ENTER) {
            break;
        } else if (k == 'N') {
            if (!splash_confirm_exit_editor()) {
                break;
            }
            init_empty_document();
            g_current_filename[0] = '\0';
            break;
        } else if (k == 'O' || k == KEY_CTRL_O) {
            prev_splash = g_doc_modified;
            if (!splash_confirm_exit_editor()) {
                break;
            }
            dlg_fname[0] = '\0';
            if (ui_browser_open_dialog(dlg_fname, 24) ==
                MODAL_RES_OK && dlg_fname[0]) {
                if (file_load(dlg_fname) == 0) {
                    break;
                }
            }
            if (prev_splash) {
                break;
            }
            need_render = 1;
        } else if (k == 'S' || k == KEY_CTRL_S) {
            strcpy(dlg_fname, g_current_filename);
            if (ui_browser_save_dialog(dlg_fname, 24) ==
                MODAL_RES_OK && dlg_fname[0]) {
                file_save(dlg_fname, g_file_format);
            }
            need_render = 1;
        } else if (k == 'W' || k == KEY_CTRL_W) {
            if (!splash_confirm_exit_editor()) {
                break;
            }
            init_empty_document();
            g_current_filename[0] = '\0';
            g_is_splash_screen = 1;
            need_render = 1;
        } else if (k == 'L' || k == KEY_CTRL_L) {
            dlg_fname[0] = '\0';
            if (modal_goto_line(dlg_fname, 16) == MODAL_RES_OK &&
                dlg_fname[0]) {
                int line_num = atoi(dlg_fname);
                if (line_num > 0) {
                    goto_line((uint16_t)line_num);
                    break;
                }
            }
            need_render = 1;
        } else if (k == 'C') {
            show_config_screen();
            need_render = 1;
        } else if (k == 'A') {
            show_about_screen();
            need_render = 1;
        } else if (k == 'M') {
            show_mem_info_screen();
            need_render = 1;
        } else if (k == 'P') {
            plugin_manager_ui();
            if (!g_is_splash_screen) {
                break;
            }
            need_render = 1;
        } else if (k == KEY_CTRL_P) {
            show_plugin_palette_ctx(PLUG_CTX_SPLASH);
            if (!g_is_splash_screen) {
                break;
            }
            need_render = 1;
        } else if (k == '1' || k == '2') {
            apply_screen_mode((k == '2') ? MODE_120X40 : MODE_80X24);
            need_render = 1;
#ifndef __CPM__
        } else if (k == '3') {
            uint8_t ncols = 0, nrows = 0;
            clear_screen();
            g_config.screen_mode = MODE_NATIVE;
            if (hal_console_get_native_size(&ncols, &nrows) == 0 &&
                ncols >= SCREEN_COLS_80 && nrows >= SCREEN_ROWS_24) {
                g_active_cols = ncols;
                g_active_rows = nrows;
            } else {
                g_active_cols = SCREEN_COLS_80;
                g_active_rows = SCREEN_ROWS_24;
            }
            need_render = 1;
#endif
        }
    }
#ifdef __CPM__
#undef k
#undef dlg_fname
#undef need_render
#undef prev_splash
#endif
    if (!g_editor_exit_flag) {
        clear_screen();
        hal_console_show_cursor();
    }
    g_is_splash_screen = 0;
    g_need_screen_render = 1;
}

#ifndef __CPM__
static const char s_press_any_key[] =
    "                          Press any key to continue";
#endif
static const char s_eq[] = "=";
static const char s_dash[] = "-";

#ifdef __CPM__
static const char *s_help_lines[22] = {
    s_eq,
    "\x9f" "EDITOR MODE KEYS",
    s_eq,
    " FILE:",
    "\x84" "Ctrl+O: Open File " "\x02" "S: Save",
    "\x84\x02" "W: Close  " "\x02" "Q: Quit",
    "\x84\x02" "K: Help" "\x83\x02" "P: Plugins",
    "\x84" "Ctrl+Y Beautify text",
    " NAV & SEARCH:",
    "\x84" "Arrows " "\x02" "A / Home: Start",
    "\x84" "Ctrl+U / PgUp " "\x02" "E / End",
    "\x84" "Ctrl+V / PgDn " "\x02" "T: Top",
    "\x84\x02" "L: Line  " "\x02" "G: End",
    "\x84\x02" "F: Find  " "\x02" "N: Next",
    "\x84\x02" "R: Repl  " "\x02" "I: Case",
    " EDIT & BLOCK:",
    "\x84" "Ins: Insert" "\x83" "New line / Lock",
    "\x84" "Delete / Ctrl+D  " "\x02" "B: Blk",
    "\x84" "Ctrl+C / Ctrl+X Copy / Move block",
    "",
    s_dash,
    "\x9a\x05"
};
#else
static const char *s_help_lines[21] = {
    s_eq,
    "                               EDITOR MODE KEYS",
    s_eq,
    "  FILE & SYSTEM:",
    "    Ctrl+O           Open file screen        Ctrl+S          "
    "Save file screen",
    "    Ctrl+W           Close file to splash    Ctrl+Q          Quit to OS",
    "    Ctrl+K           Help / Solidify block   Ctrl+P          "
    "Plugins pop-up",
    "  NAVIGATION & SEARCH:",
    "    Arrow Keys       Move Up/Down/Left/Right Ctrl+A / Home   "
    "Start of line",
    "    Ctrl+U / PgUp    Page Up                 Ctrl+E / End    End of line",
    "    Ctrl+V / PgDn    Page Down               Ctrl+T / ^Home  Top of file",
    "    Ctrl+L           Goto line number        Ctrl+G / ^End   "
    "Bottom of file",
    "    Ctrl+F           Find text               Ctrl+N          Find next",
    "    Ctrl+R           Search and Replace      Ctrl+I / Tab    "
    "Toggle find case",
    "  EDITING & BLOCK:",
    "    Insert           Toggle Insert/Overwrite Enter           "
    "New line / Lock",
    "    ASCII 32..126    Insert/Overwrite text   Backspace       "
    "Delete left / join",
    "    Delete / Ctrl+D  Delete char or block    Ctrl+B          "
    "Start/Toggle block",
    "    Ctrl+C / Ctrl+X  Copy / Move block       ESC             Clear block",
    s_dash,
    s_press_any_key
};
#endif

#ifdef __CPM__
static const char *s_about_lines[9] = {
    "\x8f" "SE - Screen Editor",
    "\x89" "version 1.4.0 (2026-12-05) (C)",
    "\x91" "by Dean Jenkins",
    "",
    "  Google Antigravity 2.26.0 & Gemini 3.8 FLASH",
    "",
    "\x83" "Open source software under the MIT License",
    "",
    "\x8c\x05"
};
#else
static const char *s_about_lines[9] = {
    "               SE - Screen Editor",
    "         version 1.4.0 (2026-12-05) (C)",
    "                 by Dean Jenkins",
    "",
    "  Google Antigravity 2.26.0 & Gemini 3.8 FLASH",
    "",
    "   Open source software under the MIT License",
    "",
    s_press_any_key + 14
};
#endif

#ifdef __CPM__
static void show_tier1_screen(const char **lines, uint8_t count,
                              uint8_t width, uint8_t ctx)
{
#define k s_sss_k
#define prev_splash s_prev_splash
#else
static void show_tier1_screen(const char **lines, size_t count,
                              size_t width, uint8_t ctx)
{
    int k;
    uint8_t prev_splash;
#endif
    prev_splash = g_is_splash_screen;
    g_is_splash_screen = 1;
    hal_console_hide_cursor();
    while (1) {
        render_tier1_workspace_screen(lines, count, width);
        while ((k = hal_console_getkey()) <= 0);
        if (k == KEY_CTRL_P) {
            show_plugin_palette_ctx(ctx);
            if (!g_is_splash_screen) return;
            continue;
        }
        break;
    }
#ifdef __CPM__
#undef k
#endif
    clear_screen();
    g_is_splash_screen = prev_splash;
    if (!g_is_splash_screen) {
        hal_console_show_cursor();
    }
    g_need_screen_render = 1;
}

void show_help_screen(void)
{
#ifdef __CPM__
    show_tier1_screen(s_help_lines, 22, 78, PLUG_CTX_HELP);
#else
    show_tier1_screen(s_help_lines, 21, 78, PLUG_CTX_HELP);
#endif
}

void show_about_screen(void)
{
    show_tier1_screen(s_about_lines, 9, 48, PLUG_CTX_ABOUT);
}

#ifdef __CPM__
static const char *s_cfg_lines[11] = {
    "SE - Configuration Manager",
    "",
    "Config Status: ",
    "",
    "1. Screen Geometry  : ",
    "2. RAM Drive Mode   : ",
    "3. Max Doc Lines    : ",
    "4. Tab Width        : ",
    "5. Plugin Manager   : ",
    "",
    "[1-5]=Toggle Option  [S]=Save Config  [ESC]=Exit"
};

static void cfg_put_val(uint8_t row_off, uint8_t col_off, const char *val)
{
    hal_console_locate((uint8_t)(s_t1_top + row_off),
                       (uint8_t)(s_t1_left + col_off));
    hal_console_puts(val);
}

static void render_config_content(void)
{
    render_tier1_workspace_screen(s_cfg_lines, 11, 48);
    cfg_put_val(2, 15, s_cfg_saved_flag ? "Saved to local drive" :
        (g_config_loaded ? "Loaded from SE.CFG" : "Defaults"));
    cfg_put_val(4, 22, (g_config.screen_mode == MODE_120X40)
        ? "120x40" : "80x24");
    cfg_put_val(5, 22, (g_config.ramdrive_mode == RAMDRV_MODE_ENABLED) ?
        "[Overwrite (Sacrifice Drive, 384KB)]" :
        ((g_config.ramdrive_mode == RAMDRV_MODE_HIBERNATE) ?
         "[Hibernate (Backup/Restore, 384KB)]" :
         "[Preserve (RAM Drive Active, 128KB)]"));
    cfg_put_val(6, 22, (g_config.lines_mode == 1)
        ? "[32K (32,768 Lines)]" : "[16K (16,384 Lines)]");
    cfg_put_val(7, 22, (g_config.tab_width == 8) ? "8" : "4");
    cfg_put_val(8, 22, (g_config.plugin_mode == PLUGIN_MODE_ONDEMAND) ?
        "Demand" :
        ((g_config.plugin_mode == PLUGIN_MODE_DISABLED) ?
         "Disabled" : "Autoload"));
}
#else
static char s_cfg_line_bufs[11][80];
static const char *s_cfg_lines[11];

static void render_config_content(void)
{
    uint8_t title_pad, opt_pad, foot_pad;
    size_t i;
    const char *status_val;
    const char *geom_val;
    const char *ram_val;
    const char *lines_val;
    const char *tab_val;
    const char *plug_val;

    title_pad = (g_active_cols > 33)
        ? (uint8_t)((g_active_cols - 1 - 32) / 2) : 1;
    opt_pad = (g_active_cols > 60)
        ? (uint8_t)((g_active_cols - 59) / 2) : 1;
    foot_pad = (g_active_cols > 50)
        ? (uint8_t)(((g_active_cols - 1 - 49) / 2) - 1) : 1;

    status_val = s_cfg_saved_flag ?
        "[Saved to local drive (SE.CFG)]" :
        (g_config_loaded ?
         "[Loaded from local drive (SE.CFG)]" :
         "[Default (No SE.CFG found)]");

    geom_val = (g_config.screen_mode == MODE_120X40) ?
        "[120x40 (Modern Default)]" :
        "[80x24 (Classic Terminal)]";

    ram_val = (g_config.ramdrive_mode == RAMDRV_MODE_ENABLED) ?
        "[Overwrite]" :
        ((g_config.ramdrive_mode == RAMDRV_MODE_HIBERNATE) ?
         "[Hibernate]" :
         "[Protected]");

    lines_val = (g_config.lines_mode == 1) ?
        "[32K (32,768 Lines)]" :
        "[16K (16,384 Lines)]";

    tab_val = (g_config.tab_width == 8) ?
        "[8 Spaces (Default)]" :
        "[4 Spaces]";

#ifdef __CPM__
    plug_val = (g_config.plugin_mode == PLUGIN_MODE_ONDEMAND) ?
        "[On Demand (Load When Used)]" :
        ((g_config.plugin_mode == PLUGIN_MODE_DISABLED) ?
         "[Disabled (Do Not Load)]" :
         "[Autoload (Startup Load)]");
#else
    plug_val = "[Builtin]";
#endif

    snprintf(s_cfg_line_bufs[0], sizeof(s_cfg_line_bufs[0]),
             "%*s%s", (int)title_pad, "",
             "SE - Screen Editor Configuration");
    s_cfg_line_bufs[1][0] = '\0';
    snprintf(s_cfg_line_bufs[2], sizeof(s_cfg_line_bufs[2]),
             "%*sConfig Status      : %s", (int)opt_pad, "", status_val);
    s_cfg_line_bufs[3][0] = '\0';
    snprintf(s_cfg_line_bufs[4], sizeof(s_cfg_line_bufs[4]),
             "%*s1. Screen Geometry : %s", (int)opt_pad, "", geom_val);
    snprintf(s_cfg_line_bufs[5], sizeof(s_cfg_line_bufs[5]),
             "%*s2. RAM Drive Mode   : %s", (int)opt_pad, "", ram_val);
    snprintf(s_cfg_line_bufs[6], sizeof(s_cfg_line_bufs[6]),
             "%*s3. Max Doc Lines   : %s", (int)opt_pad, "", lines_val);
    snprintf(s_cfg_line_bufs[7], sizeof(s_cfg_line_bufs[7]),
             "%*s4. Tab Width       : %s", (int)opt_pad, "", tab_val);
    snprintf(s_cfg_line_bufs[8], sizeof(s_cfg_line_bufs[8]),
             "%*s5. Plugin Manager  : %s", (int)opt_pad, "", plug_val);
    s_cfg_line_bufs[9][0] = '\0';
    snprintf(s_cfg_line_bufs[10], sizeof(s_cfg_line_bufs[10]),
             "%*s%s", (int)foot_pad, "",
             "[1-5]=Toggle Option   [S]=Save Config   [ESC]=Exit");

    for (i = 0; i < 11; i++) {
        s_cfg_lines[i] = s_cfg_line_bufs[i];
    }
    render_tier1_workspace_screen(s_cfg_lines, 11,
        (g_active_cols > 2) ? (uint8_t)(g_active_cols - 2) : 78);
}

#endif

void show_config_screen(void)
{
#ifdef __CPM__
#define k s_sss_k
#define prev_splash s_prev_splash
#else
    int k;
    uint8_t prev_splash;
#endif

    s_cfg_saved_flag = 0;
    prev_splash = g_is_splash_screen;
    g_is_splash_screen = 1;
    hal_console_hide_cursor();

    while (1) {
        render_config_content();

        while ((k = hal_console_getkey()) <= 0) {
            /* Wait for user keystroke */
        }
        if (k >= 'a' && k <= 'z') k -= 32;

        if (k == KEY_ESC || k == KEY_ENTER || k == 'Q') {
            break;
        } else if (k == KEY_CTRL_P) {
            show_plugin_palette_ctx(PLUG_CTX_CONFIG);
            if (!g_is_splash_screen) {
                return;
            }
        } else if (k == '1') {
            apply_screen_mode((g_config.screen_mode == MODE_80X24) ?
                              MODE_120X40 : MODE_80X24);
        } else if (k == '2') {
            g_config.ramdrive_mode = (g_config.ramdrive_mode == 0) ? 2 :
                                     ((g_config.ramdrive_mode == 2) ? 1 : 0);
        } else if (k == '3') {
            g_config.lines_mode ^= 1;
        } else if (k == '4') {
            g_config.tab_width = (g_config.tab_width == 4) ? 8 : 4;
#ifdef __CPM__
        } else if (k == '5') {
            g_config.plugin_mode = (g_config.plugin_mode == 1) ? 2 :
                                   ((g_config.plugin_mode == 2) ? 0 : 1);
#endif
        } else if (k == 'S') {
            config_save();
            s_cfg_saved_flag = 1;
        }
    }
    clear_screen();
    g_is_splash_screen = prev_splash;
    if (!g_is_splash_screen) {
        hal_console_show_cursor();
    }
    g_need_screen_render = 1;
#ifdef __CPM__
#undef k
#undef prev_splash
#endif
}

#ifdef __CPM__
static const char s_mem_l13_16k[] =
    "13" "\x84" "8Dh" "\x84" "32K" "\x84\x03\x86"
    "Active: 16K Line Slot Table";
static const char s_mem_l14[] =
    "14" "\x84" "8Eh" "\x84" "32K" "\x84" "CP/M 2.2 TPA & Base" "\x85"
    "Active: SE Program & Cache";

static const char s_mem_pak[] = "\x94\x05";

static const char *s_mem_lines[10] = {
    "SE.COM - Extended Memory Map",
    "HBIOS: RomWBW v3.4 | OS: CP/M 2.2 | RAM: 512 KB (16x32K) | SE: 192 KB",
    "",
    "Bank  Phys" "\x83" "Size" "\x83" "System / OS Role" "\x88" "SE.COM Usage",
    "00" "\x84" "80h" "\x84" "32K" "\x84" "HBIOS System Firmware" "\x83"
    "Reserved: Protected HBIOS",
    "01" "\x84" "81h" "\x84" "32K" "\x84" "RAM Disk (MD0:)" "\x89"
    "Preserved: RAM Disk Active",
    s_mem_l13_16k,
    s_mem_l14,
    s_mem_pak,
    NULL
};

void show_mem_info_screen(void)
{
    if (g_config.lines_mode == 1) {
        s_mem_lines[6] =
            "12" "\x84" "8Ch" "\x84" "32K" "\x84\x03\x86\x04" "16K..32K)";
        s_mem_lines[7] =
            "13" "\x84" "8Dh" "\x84" "32K" "\x84\x03\x86\x04" "0..16K)";
        s_mem_lines[8] = s_mem_l14;
        s_mem_lines[9] = s_mem_pak;
    } else {
        s_mem_lines[6] = s_mem_l13_16k;
        s_mem_lines[7] = s_mem_l14;
        s_mem_lines[8] = s_mem_pak;
    }
    show_tier1_screen(s_mem_lines,
                      (g_config.lines_mode == 1) ? 10 : 9,
                      66, PLUG_CTX_MEM_INFO);
}
#else
void show_mem_info_screen(void)
{
    char line1[44];
    char line2[44];
    const char *mem_lines[6];
    snprintf(line1, sizeof(line1), "       Free Virtual Slots: %u",
             (unsigned)mem_get_free_slots());
    snprintf(line2, sizeof(line2), "       Free Document Buffer: %u KB",
             (unsigned)mem_get_free_kb());
    mem_lines[0] = "          SE - Extended Memory Map";
    mem_lines[1] = "";
    mem_lines[2] = line1;
    mem_lines[3] = line2;
    mem_lines[4] = "";
    mem_lines[5] = "          Press any key to continue";
    show_tier1_screen(mem_lines, 6, 46, PLUG_CTX_MEM_INFO);
}
#endif

void redraw_base_screen(uint8_t ctx)
{
    if (ctx == PLUG_CTX_EDITOR) {
        g_need_screen_render = 0;
        g_need_line_render = 0;
        g_need_status_render = 0;
        render_screen();
        locate_cursor();
    } else if (ctx == PLUG_CTX_SPLASH) {
        render_splash_content();
    } else if (ctx == PLUG_CTX_CONFIG) {
        render_config_content();
    } else if (ctx == PLUG_CTX_MEM_INFO) {
#ifdef __CPM__
        render_tier1_workspace_screen(s_mem_lines,
                                      (g_config.lines_mode == 1) ? 10 : 9, 66);
#endif
    } else if (ctx == PLUG_CTX_HELP) {
        render_tier1_workspace_screen(s_help_lines, 22, 78);
    } else if (ctx == PLUG_CTX_ABOUT) {
        render_tier1_workspace_screen(s_about_lines, 9, 48);
    }
}
