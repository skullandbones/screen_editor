/*==============================================================================
 * FILE_IO.C: Core Subsystem - Document File Load, Save & Export Engine
 *
 * Purpose:
 *   Implements document loading from storage, file saving with configurable
 *   line endings (CRLF for CP/M, LF for Linux), and block file exporting.
 *   C semantic equivalent to high-level routines in src/core/ui_browser.asm.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "../include/config.h"
#include "../include/buffer.h"
#include "../include/memory.h"
#include "../include/editor.h"
#include "../include/block.h"
#include "../include/file_io.h"
#include "../include/plugin.h"
#include "../include/ui.h"
#include "../include/ui_modal.h"
#include "../include/hal.h"

/* Global File Filename and Format State */
uint8_t g_is_loading_file = 0;
#ifdef __CPM__
char    g_current_filename[32] = {0};
uint8_t g_file_format = FMT_CPM;
#else
char    g_current_filename[256];
uint8_t g_file_format = FMT_LINUX;
#endif

#ifdef __CPM__
#include <cpm.h>
uint8_t   g_doc_drive = 0;
uint8_t   g_doc_user = 0;
uint8_t   g_doc_is_fat = 0;
uint8_t   g_doc_fat_unit = 0xFF;
char      g_doc_fat_path[32] = {0};
uint8_t   g_target_user = 0;
#define s_cpm_sec_buf g_cpm_dma_buf
#define s_cpm_io_fcb  g_cpm_fcb
static const char *s_cpp_p, *s_cpp_col;
static uint8_t s_cpp_drv, s_cpp_usr;
static char s_cpp_ch;
static uint8_t s_cpp_d;
static const char *s_cfp_p;
static uint8_t s_fff_i;
static char s_fff_c;
static uint8_t s_fpf_drv, s_fpf_usr;
static const char *s_fpf_p, *s_fpf_dot, *s_fpf_col;
static char *s_cfd_dst;
static const char *s_cfd_raw;
static uint8_t s_cfd_i;
static char s_cfd_c;
#endif

const char *cpm_parse_prefix(const char *path, uint8_t *out_drv,
                             uint8_t *out_usr)
{
#ifdef __CPM__
#define p   s_cpp_p
#define col s_cpp_col
#define drv s_cpp_drv
#define usr s_cpp_usr
#define ch  s_cpp_ch
#define d   s_cpp_d
#else
    const char *p = path;
    const char *col;
    uint8_t drv = 0;
    uint8_t usr = 0xFF;
    char ch;
    uint8_t d;
#endif
    p = path;
    drv = 0;
    usr = 0xFF;

    if (out_drv) *out_drv = 0;
    if (out_usr) *out_usr = 0xFF;
    if (!p) return path;

    while (*p == ' ') p++;
    col = strchr(p, ':');
    if (!col || col == p || (col - p) > 3) return p;

    while (p < col) {
        ch = *p++;
        if (ch >= 'a' && ch <= 'z') ch -= 32;
        if (ch >= 'A' && ch <= 'P') {
            if (drv) return path;
            drv = (uint8_t)(ch - 'A' + 1);
        } else if (ch >= '0' && ch <= '9') {
            d = (uint8_t)(ch - '0');
            usr = (usr == 0xFF) ? d : (uint8_t)(usr * 10 + d);
        } else {
            return path;
        }
    }
    if ((usr != 0xFF && usr > 15) || (drv == 0 && usr == 0xFF)) return path;
    if (out_drv) *out_drv = drv;
    if (out_usr) *out_usr = usr;
    return col + 1;
#ifdef __CPM__
#undef p
#undef col
#undef drv
#undef usr
#undef ch
#undef d
#endif
}

#ifdef __CPM__
const char *cpm_parse_fat_path(const char *path, uint8_t *out_unit)
{
#define p s_cfp_p
    p = path;
    if (out_unit) *out_unit = 0xFF;
    if (!p) return NULL;
    while (*p == ' ') p++;
    if (*p != 'U' && *p != 'u') return NULL;
    if (p[1] >= '0' && p[1] <= '7' && p[2] == ':') {
        if (out_unit) *out_unit = (uint8_t)(p[1] - '0');
        return p + 3;
    }
    if (p[1] == ':') {
        return p + 2;
    }
    return NULL;
#undef p
}

static void resolve_fat_path(char *dst, const char *src)
{
    while (*src == ' ') src++;
    if (*src == '/') {
        strncpy(dst, src, 31);
    } else {
        dst[0] = '/';
        strncpy(dst + 1, src, 30);
    }
    dst[31] = '\0';
}

static void set_fat_doc_path(const char *path)
{
    g_doc_is_fat = 1;
    g_doc_fat_unit = plugin_vfs_last_unit();
    strncpy(g_doc_fat_path, path, sizeof(g_doc_fat_path) - 1);
    g_doc_fat_path[sizeof(g_doc_fat_path) - 1] = '\0';
    cpm_format_fat_filename(g_doc_fat_unit, g_doc_fat_path);
    g_doc_modified = 0;
}
#endif

static void fill_fcb_field(char *dst, const char *src, uint8_t len)
{
#ifdef __CPM__
#define i s_fff_i
#define c s_fff_c
#else
    uint8_t i;
    char c;
#endif
    for (i = 0; i < len && src[i] && src[i] != '.' &&
                src[i] != ':' && src[i] != ' '; i++) {
        c = src[i];
        if (c == '*') {
            while (i < len) dst[i++] = '?';
            break;
        }
        if (c >= 'a' && c <= 'z') c = (char)(c - 32);
        dst[i] = c;
    }
#ifdef __CPM__
#undef i
#undef c
#endif
}

void file_populate_fcb(const char *path, cpm_fcb_t *fcb)
{
#ifdef __CPM__
#define drv s_fpf_drv
#define usr s_fpf_usr
#define p   s_fpf_p
#define dot s_fpf_dot
#define col s_fpf_col
#else
    uint8_t drv = 0, usr = 0xFF;
    const char *p;
    const char *dot;
    const char *col;
#endif
    if (!fcb) return;
    memset(fcb, 0, sizeof(cpm_fcb_t));
    memset(fcb->name, ' ', 11);
    if (!path) return;

    drv = 0;
    usr = 0xFF;
    p = cpm_parse_prefix(path, &drv, &usr);
#ifdef __CPM__
    if (drv == 0) {
        drv = g_doc_drive ? g_doc_drive : (uint8_t)(bdos(25, 0) + 1);
    }
    g_target_user = (usr != 0xFF) ? usr : g_doc_user;
#endif
    fcb->drive = drv;
    fill_fcb_field(fcb->name, p, 8);
    dot = strchr(p, '.');
    col = strchr(p, ':');
    if (dot && (!col || dot < col)) {
        fill_fcb_field(fcb->ext, dot + 1, 3);
    }
#ifdef __CPM__
#undef drv
#undef usr
#undef p
#undef dot
#undef col
#endif
}

#ifndef __CPM__
int file_check_hibernated(const char *path)
{
    (void)path;
    return 0;
}
#endif

#ifdef __CPM__
void cpm_format_doc_filename(const cpm_fcb_t *fcb, uint8_t user)
{
#define dst s_cfd_dst
#define raw s_cfd_raw
#define i   s_cfd_i
#define c   s_cfd_c

    dst = g_current_filename;
    raw = fcb->name;

    *dst++ = (char)('A' + (fcb->drive ? (fcb->drive - 1) : bdos(25, 0)));
    if (user >= 10) {
        *dst++ = '1';
        *dst++ = (char)('0' + (user - 10));
    } else if (user > 0) {
        *dst++ = (char)('0' + user);
    }
    *dst++ = ':';
    for (i = 0; i < 11; i++) {
        c = (char)(raw[i] & 0x7F);
        if (i == 8) *dst++ = '.';
        if (c != ' ' && c != 0) *dst++ = c;
    }
    if (dst[-1] == '.') dst--;
    *dst = '\0';
#undef dst
#undef raw
#undef i
#undef c
}

void cpm_format_fat_filename(uint8_t unit, const char *path)
{
    const char *base = path;
    const char *p;
    char *dst = g_current_filename;
    for (p = path; *p; p++) {
        if (*p == '/' || *p == ':') {
            base = p + 1;
        }
    }
    *dst++ = 'U';
    if (unit != 0xFF) {
        *dst++ = (char)('0' + unit);
    }
    *dst++ = ':';
    strncpy(dst, base, sizeof(g_current_filename) -
            (size_t)(dst - g_current_filename) - 1);
    g_current_filename[sizeof(g_current_filename) - 1] = '\0';
}

static void cpm_commit_loaded_line(uint16_t row, uint16_t col)
{
    uint16_t slot_id = SLOT_TERM;
    g_scratch_line_buf[col] = '\0';
    if (col > 0) {
        mem_write_line(&slot_id, g_scratch_line_buf, col);
    }
    set_line_slot(row, slot_id);
}

static void draw_progress_tick(uint16_t lines)
{
    char *p = g_scratch_line_buf + 70;
    strcpy(p, "     ");
    p = se_append_u16(p + 5, lines) - 10;
    memcpy(p, "Line ", 5);
    modal_draw_row_centered(g_modal_top + 4, g_modal_left, 50, p);
}

static void draw_progress_modal(const char *title, const char *fname,
                                uint8_t is_loading)
{
    char *fbuf = g_scratch_line_buf + 64;
    uint8_t r;

    if (is_loading) {
        hal_console_clear();
        for (r = 1; r < g_active_rows; r++) {
            hal_console_puts("~\r\n");
        }
        render_status_bar();
    }
    modal_init_7row(title);
    strcpy(fbuf, "File: ");
    strncpy(fbuf + 6,
            (fname && fname[0]) ? fname : "(Untitled)", 28);
    fbuf[34] = '\0';
    modal_draw_row_centered(g_modal_top + 3, g_modal_left, 50, fbuf);
    draw_progress_tick(is_loading ? 1 : 0);
    modal_draw_row_centered(g_modal_top + 5, g_modal_left, 50,
                            "Please wait...");
}

#ifdef __CPM__
static uint16_t s_fio_row, s_fio_col;
static uint16_t s_fio_tline;
static uint16_t s_fio_orow, s_fio_ocol;
static uint16_t s_fio_sslot, s_fio_slen, s_fio_len;
static uint16_t s_fio_plines;
static uint8_t  s_fio_pcnt, s_fio_smod;
static uint8_t  s_fio_i, s_fio_done;
static int      s_fio_orig_usr;
static uint8_t  s_fio_fat_u;
static const char *s_fio_fat_p;
static char    *s_fio_lbuf;
static const char *s_fro_lcol;
static uint8_t s_fro_count, s_fro_c;
static int s_fro_cnt;
static uint16_t s_fro_erow, s_fro_ecol;
static uint8_t s_fro_sdrv, s_fro_susr;
static const char *s_fs_target;
static uint16_t s_fs_last_row;
static int s_fs_res;
static const char *s_fro_filename;
static uint8_t     s_fro_is_insert;
#define s_fwo_cstart    s_fro_erow
#define s_fwo_cend      s_fro_ecol
#define s_fwo_filename  s_fro_filename
#define s_fwo_start_row s_fio_orow
#define s_fwo_end_row   s_fio_ocol
#define s_fwo_format    s_fro_sdrv
#define s_fwo_is_block  s_fro_is_insert
#endif

#ifdef __CPM__
static void cpm_del_io_fcb(void)
{
    memset(&s_cpm_io_fcb.extent, 0, 24);
    bdos(19, (int)&s_cpm_io_fcb);
}

static void cpm_close_and_restore(void)
{
    bdos(16, (int)&s_cpm_io_fcb);
    bdos(26, DEFAULT_DMA);
    bdos(32, s_fio_orig_usr);
}

static int file_read_op_worker(void)
{
#define filename  s_fro_filename
#define is_insert s_fro_is_insert
#define lcol      s_fro_lcol
#define saved_drv s_fro_sdrv
#define saved_usr s_fro_susr
#define count     s_fro_count
#define cnt       s_fro_cnt
#define c         s_fro_c
#define end_row   s_fro_erow
#define end_col   s_fro_ecol
#else
static int file_read_op(const char *filename, uint8_t is_insert)
{
    const char *lcol;
    uint8_t saved_drv, saved_usr, count, c;
    int cnt;
    uint16_t end_row, end_col;
#endif

    if (!filename || filename[0] == '\0') {
        return -1;
    }
    s_fio_col = 0;
    s_fio_tline = 0;
    s_fio_orow = 0;
    s_fio_ocol = 0;
    s_fio_sslot = SLOT_TERM;
    s_fio_slen = 0;
    s_fio_plines = 0;
    s_fio_pcnt = 100;
    s_fio_smod = g_doc_modified;
    s_fio_done = 0;

    s_fio_fat_u = 0xFF;
    s_fio_fat_p = cpm_parse_fat_path(filename, &s_fio_fat_u);
    if (!s_fio_fat_p && g_doc_is_fat && is_insert) {
        s_fio_fat_p = filename;
        s_fio_fat_u = g_doc_fat_unit;
    }

    if (s_fio_fat_p != NULL) {
        if (plugin_ensure_vfs() < 0) {
            return -1;
        }
        resolve_fat_path(g_scratch_line_buf, s_fio_fat_p);

        if (!is_insert) {
            if (plugin_vfs_exec_cmd(VFS_CMD_LOAD_FILE, s_fio_fat_u,
                                    g_scratch_line_buf, NULL, 0, 0, 0) < 0) {
                return -1;
            }
            set_fat_doc_path(g_scratch_line_buf);
            checkout_active_line(g_cur_doc_row);
            g_target_col = calc_visual_col(g_active_line_buf, g_cur_col);
            g_need_screen_render = 1;
            return 0;
        }

        if (plugin_vfs_exec_cmd(VFS_CMD_OPEN_FILE, s_fio_fat_u,
                                g_scratch_line_buf, NULL, 0, 0, 0) < 0) {
            return -1;
        }
    } else {
        lcol = strchr(cpm_parse_prefix(filename, NULL, NULL), ':');
        if (lcol && lcol[1] >= '0' && lcol[1] <= '9') {
            s_fio_tline = (uint16_t)atoi(lcol + 1);
        }

        file_populate_fcb(filename, &s_cpm_io_fcb);
        s_fio_orig_usr = bdos(32, 0xFF);
        bdos(32, g_target_user);

        if ((uint8_t)bdos(15, (int)&s_cpm_io_fcb) == 0xFF) {
            bdos(32, s_fio_orig_usr);
            return -1;
        }
    }

    if (!is_insert) {
        saved_drv = s_cpm_io_fcb.drive;
        saved_usr = g_target_user;
        buffer_init();
        s_cpm_io_fcb.drive = saved_drv;
        g_target_user = saved_usr;
        g_doc_drive = saved_drv;
        g_doc_user = saved_usr;
        cpm_format_doc_filename(&s_cpm_io_fcb, g_doc_user);
        g_file_format = FMT_LINUX;
        s_fio_row = 0;
        s_fio_lbuf = g_scratch_line_buf;
    } else {
        if (g_block_mode != BLOCK_MODE_OFF) {
            normalize_block_bounds();
            if (g_norm_start_row != g_norm_end_row ||
                g_norm_start_col != g_norm_end_col) {
                do_delete_block();
            } else {
                cancel_block();
                g_cur_doc_row = g_norm_start_row;
                g_cur_col = g_norm_start_col;
            }
        }
        checkout_active_line(g_cur_doc_row);
        if (g_cur_col > g_active_line_len) {
            g_cur_col = g_active_line_len;
        }
        s_fio_orow = g_cur_doc_row;
        s_fio_ocol = g_cur_col;
        s_fio_slen = g_active_line_len - s_fio_ocol;
        if (s_fio_slen > 0) {
            mem_write_line(&s_fio_sslot, g_active_line_buf + s_fio_ocol,
                           s_fio_slen);
        }
        g_active_line_len = s_fio_ocol;
        g_active_line_buf[s_fio_ocol] = '\0';
        s_fio_row = s_fio_orow;
        s_fio_col = s_fio_ocol;
        s_fio_lbuf = g_active_line_buf;
    }

    g_doc_modified = 0;
    g_is_loading_file = 1;
    draw_progress_modal(is_insert ? "Inserting File" : "Opening File",
                        is_insert ? filename : g_current_filename, 1);

    if (s_fio_fat_p == NULL) {
        bdos(26, (int)s_cpm_sec_buf);
    }

    while (!s_fio_done) {
        count = 128;
        if (s_fio_fat_p != NULL) {
            cnt = plugin_vfs_exec_cmd(VFS_CMD_READ_CHUNK, s_fio_fat_u,
                                      NULL, s_cpm_sec_buf, 128, 0, 0);
            if (cnt <= 0) {
                break;
            }
            count = (uint8_t)cnt;
        } else {
            if ((uint8_t)bdos(20, (int)&s_cpm_io_fcb) != 0) {
                break;
            }
        }
        for (s_fio_i = 0; s_fio_i < count; s_fio_i++) {
            c = s_cpm_sec_buf[s_fio_i];
            if (c == 0x1A || c == 0) {
                s_fio_done = 1;
                break;
            }
            if (c == '\r') {
                if (!is_insert) g_file_format = FMT_CPM;
                continue;
            }
            if (c == '\n') {
                if (!is_insert) {
                    cpm_commit_loaded_line(s_fio_row, s_fio_col);
                    s_fio_row++;
                    s_fio_col = 0;
                } else {
                    g_active_line_len = s_fio_col;
                    g_active_line_buf[s_fio_col] = '\0';
                    g_active_line_dirty = 1;
                    commit_active_line();
                    insert_blank_line(s_fio_row + 1);
                    s_fio_row++;
                    checkout_active_line(s_fio_row);
                    s_fio_col = 0;
                }
                s_fio_plines++;
                if (--s_fio_pcnt == 0) {
                    s_fio_pcnt = 100;
                    draw_progress_tick(s_fio_plines);
                }
                continue;
            }
            if (s_fio_col + 1 < MAX_INPUT_LINE_CHARS) {
                s_fio_lbuf[s_fio_col++] = (char)c;
            }
        }
    }

    if (!is_insert && (s_fio_col > 0 || s_fio_row == 0)) {
        cpm_commit_loaded_line(s_fio_row, s_fio_col);
        s_fio_row++;
        s_fio_plines++;
    } else if (is_insert) {
        end_row = s_fio_row;
        end_col = s_fio_col;
        s_fio_plines++;
        if (s_fio_sslot != SLOT_TERM) {
            s_fio_slen = mem_read_line(s_fio_sslot, g_scratch_line_buf,
                                       MAX_INPUT_LINE_CHARS);
            mem_free_line_chain(s_fio_sslot);
            if (s_fio_col + s_fio_slen >= MAX_INPUT_LINE_CHARS) {
                s_fio_slen = (MAX_INPUT_LINE_CHARS - 1) - s_fio_col;
            }
            memcpy(g_active_line_buf + s_fio_col, g_scratch_line_buf,
                   s_fio_slen);
            s_fio_col += s_fio_slen;
        }
        g_active_line_len = s_fio_col;
        g_active_line_buf[s_fio_col] = '\0';
        g_active_line_dirty = 1;
        commit_active_line();
        g_cur_doc_row = end_row;
        g_cur_col = end_col;
        if (s_fio_orow != end_row || s_fio_ocol != end_col) {
            g_block_anchor_row = g_norm_start_row = s_fio_orow;
            g_block_anchor_col = g_norm_start_col = s_fio_ocol;
            g_block_active_row = g_norm_end_row = end_row;
            g_block_active_col = g_norm_end_col = end_col;
            g_block_mode = BLOCK_MODE_SOLIDIFIED;
        }
    }
    draw_progress_tick(s_fio_plines ? s_fio_plines : 1);
    g_is_loading_file = 0;

    if (s_fio_fat_p != NULL) {
        plugin_vfs_exec_cmd(VFS_CMD_CLOSE_FILE, s_fio_fat_u,
                            NULL, NULL, 0, 0, 0);
    } else {
        cpm_close_and_restore();
    }

    if (!is_insert) {
        g_doc_total_lines = s_fio_row ? s_fio_row : 1;
        g_cur_doc_row = 0;
        g_cur_col = 0;
        g_top_doc_row = 0;
        g_doc_modified = 0;
        g_active_line_valid = 0;
    } else {
        g_doc_modified = 1;
    }

    checkout_active_line(g_cur_doc_row);
    g_target_col = calc_visual_col(g_active_line_buf, g_cur_col);
    if (!is_insert && s_fio_tline > 0) {
        goto_line(s_fio_tline);
    }
    g_need_screen_render = 1;
    return 0;
#ifdef __CPM__
#undef filename
#undef is_insert
#undef lcol
#undef saved_drv
#undef saved_usr
#undef count
#undef cnt
#undef c
#undef end_row
#undef end_col
}
#endif

static uint8_t  s_sec_pos;
static uint16_t s_rec_num;

static int cpm_write_byte(uint8_t b)
{
    s_cpm_sec_buf[s_sec_pos++] = b;
    if (s_sec_pos == 128) {
        bdos(26, (int)s_cpm_sec_buf);
        s_cpm_io_fcb.random_r0 = (uint8_t)(s_rec_num & 0xFF);
        s_cpm_io_fcb.random_r1 = (uint8_t)((s_rec_num >> 8) & 0xFF);
        s_cpm_io_fcb.random_r2 = 0;
        if ((uint8_t)bdos(34, (int)&s_cpm_io_fcb) != 0) {
            return -1;
        }
        s_rec_num++;
        s_sec_pos = 0;
    }
    return 0;
}

#ifdef __CPM__
static int file_write_op_worker(void)
{
#define filename  s_fwo_filename
#define start_row s_fwo_start_row
#define end_row   s_fwo_end_row
#define format    s_fwo_format
#define is_block  s_fwo_is_block
#else
static int file_write_op(const char *filename, uint16_t start_row,
                         uint16_t end_row, uint8_t format, uint8_t is_block)
{
#endif
    s_fio_lbuf = g_scratch_line_buf;
    s_fio_plines = 0;
    s_fio_pcnt = 100;
    s_fio_smod = g_doc_modified;

    if (!filename || filename[0] == '\0') {
        return -1;
    }
    s_fio_fat_u = 0xFF;
    s_fio_fat_p = cpm_parse_fat_path(filename, &s_fio_fat_u);
    if (!s_fio_fat_p && g_doc_is_fat) {
        s_fio_fat_p = filename;
        s_fio_fat_u = g_doc_fat_unit;
    }

    if (s_fio_fat_p != NULL) {
        if (plugin_ensure_vfs() < 0) {
            return -1;
        }
        commit_active_line();
        resolve_fat_path(g_scratch_line_buf, s_fio_fat_p);

        if (plugin_vfs_exec_cmd(
                is_block ? VFS_CMD_SAVE_RANGE : VFS_CMD_SAVE_FILE,
                s_fio_fat_u, g_scratch_line_buf, NULL, 0,
                start_row, end_row) < 0) {
            return -1;
        }
        if (!is_block) {
            set_fat_doc_path(g_scratch_line_buf);
        }
        goto save_ok;
    }

    commit_active_line();

    file_populate_fcb(filename, &s_cpm_io_fcb);

    s_fio_orig_usr = bdos(32, 0xFF);
    bdos(32, g_target_user);

    if (hal_cpm_fcb_is_ro()) {
        s_fro_lcol = "File Is Read-Only";
        s_fio_fat_p = "Target file has CP/M R/O attribute.";
        goto save_fail;
    }

    draw_progress_modal("Saving File", filename, 0);

    cpm_del_io_fcb();
    if ((uint8_t)bdos(22, (int)&s_cpm_io_fcb) == 0xFF) {
        s_fro_lcol = "Save Failed";
        s_fio_fat_p = "Disk full or write error.";
        goto save_fail;
    }

    bdos(26, (int)s_cpm_sec_buf);
    s_sec_pos = 0;
    s_rec_num = 0;

    for (s_fio_row = start_row;
         s_fio_row <= end_row && s_fio_row < g_doc_total_lines;
         s_fio_row++) {
        s_fwo_cstart = 0;
        if (is_block && start_row != end_row && s_fio_row == end_row &&
            g_norm_end_col == 0) {
            break;
        }
        s_fio_len = fetch_line_to_buffer(s_fio_row, s_fio_lbuf,
                                         MAX_ACTIVE_PAYLOAD);
        s_fwo_cend = s_fio_len;
        if (is_block) {
            if (s_fio_row == start_row && g_norm_start_col < s_fwo_cend) {
                s_fwo_cstart = g_norm_start_col;
            } else if (s_fio_row == start_row) {
                s_fwo_cstart = s_fwo_cend;
            }
            if (s_fio_row == end_row && g_norm_end_col < s_fwo_cend) {
                s_fwo_cend = g_norm_end_col;
            }
        }
        for (s_fio_i = s_fwo_cstart; s_fio_i < s_fwo_cend; s_fio_i++) {
            if (cpm_write_byte((uint8_t)s_fio_lbuf[s_fio_i]) != 0) {
                goto write_err;
            }
        }
        if (format == FMT_CPM) {
            if (cpm_write_byte('\r') != 0) {
                goto write_err;
            }
        }
        if (cpm_write_byte('\n') != 0) {
            goto write_err;
        }
        s_fio_plines++;
        if (--s_fio_pcnt == 0) {
            s_fio_pcnt = 100;
            draw_progress_tick(s_fio_plines);
        }
    }
    draw_progress_tick(s_fio_plines);

    while (s_sec_pos != 0) {
        if (cpm_write_byte(0x1A) != 0) {
            goto write_err;
        }
    }

    cpm_close_and_restore();

    if (is_block) {
        g_doc_modified = s_fio_smod;
    } else {
        g_doc_modified = 0;
        g_doc_drive = s_cpm_io_fcb.drive;
        g_doc_user = g_target_user;
        cpm_format_doc_filename(&s_cpm_io_fcb, g_target_user);
    }
save_ok:
    checkout_active_line(g_cur_doc_row);
    g_need_screen_render = 1;
    g_need_status_render = 1;
    return 0;

write_err:
    bdos(16, (int)&s_cpm_io_fcb);
    cpm_del_io_fcb();
    s_fro_lcol = "Save Failed";
    s_fio_fat_p = "Disk full or write error.";
save_fail:
    bdos(26, DEFAULT_DMA);
    bdos(32, s_fio_orig_usr);
    g_doc_modified = s_fio_smod;
    modal_alert(s_fro_lcol, s_fio_fat_p, NULL);
    g_need_screen_render = 1;
    return -1;
}

#ifdef __CPM__
#undef filename
#undef start_row
#undef end_row
#undef format
#undef is_block
static int file_write_op(const char *filename, uint16_t start_row,
                         uint16_t end_row, uint8_t format, uint8_t is_block)
{
    s_fwo_filename = filename;
    s_fwo_start_row = start_row;
    s_fwo_end_row = end_row;
    s_fwo_format = format;
    s_fwo_is_block = is_block;
    return file_write_op_worker();
}
#endif
#else
#include <dirent.h>
#include <strings.h>

void resolve_linux_path(const char *raw, char *out_path, size_t max_len,
                        uint16_t *out_line)
{
    const char *p;
    const char *lcol;
    size_t n;
    DIR *d;
    struct dirent *de;

    if (out_line) {
        *out_line = 0;
    }
    if (!raw || !out_path || max_len == 0) {
        if (out_path && max_len > 0) out_path[0] = '\0';
        return;
    }

    p = cpm_parse_prefix(raw, NULL, NULL);
    lcol = strchr(p, ':');
    if (lcol && lcol[1] >= '0' && lcol[1] <= '9') {
        if (out_line) {
            *out_line = (uint16_t)atoi(lcol + 1);
        }
        n = (size_t)(lcol - p);
    } else {
        n = strlen(p);
    }
    if (n >= max_len) {
        n = max_len - 1;
    }
    memcpy(out_path, p, n);
    out_path[n] = '\0';

    if (strchr(out_path, '/') == NULL) {
        FILE *tf = fopen(out_path, "rb");
        if (tf) {
            fclose(tf);
            return;
        }
        d = opendir(".");
        if (d) {
            while ((de = readdir(d)) != NULL) {
                if (strcasecmp(de->d_name, out_path) == 0) {
                    strncpy(out_path, de->d_name, max_len - 1);
                    out_path[max_len - 1] = '\0';
                    break;
                }
            }
            closedir(d);
        }
    }
}

static int file_read_op(const char *filename, uint8_t is_insert)
{
    FILE *fp;
    char *line_buf = g_scratch_line_buf;
    char clean_name[256];
    uint16_t target_line = 0;
    uint16_t row;
    int c;
    uint16_t col = 0;

    if (!filename || filename[0] == '\0') {
        return -1;
    }

    resolve_linux_path(filename, clean_name, sizeof(clean_name), &target_line);

    fp = fopen(clean_name, "rb");
    if (!fp) {
        modal_alert_file_not_found(clean_name);
        return -1;
    }

    if (!is_insert) {
        buffer_init();
        g_file_format = FMT_LINUX;
        row = 0;
    } else {
        commit_active_line();
        row = g_cur_doc_row;
    }

    while ((c = fgetc(fp)) != EOF) {
        if (c == 0x1A || c == 0) {
            break;
        }
        if (c == '\r') {
            if (!is_insert) g_file_format = FMT_CPM;
            continue;
        }
        if (c == '\n') {
            line_buf[col] = '\0';
            if (!is_insert && row == 0) {
                checkout_active_line(0);
            } else {
                insert_blank_line(row);
                checkout_active_line(row);
            }
            memcpy(g_active_line_buf, line_buf, col + 1);
            g_active_line_len = col;
            g_active_line_dirty = 1;
            commit_active_line();
            row++;
            col = 0;
            continue;
        }
        if (col < MAX_INPUT_LINE_CHARS) {
            line_buf[col++] = (char)c;
        }
    }

    if (col > 0 || (!is_insert && row == 0)) {
        line_buf[col] = '\0';
        if (!is_insert && row == 0) {
            checkout_active_line(0);
        } else {
            insert_blank_line(row);
            checkout_active_line(row);
        }
        memcpy(g_active_line_buf, line_buf, col + 1);
        g_active_line_len = col;
        g_active_line_dirty = 1;
        commit_active_line();
        row++;
    }

    fclose(fp);

    if (!is_insert) {
        strncpy(g_current_filename, clean_name,
                sizeof(g_current_filename) - 1);
        g_current_filename[sizeof(g_current_filename) - 1] = '\0';
        g_doc_total_lines = row ? row : 1;
        g_cur_doc_row = 0;
        g_cur_col = 0;
        g_top_doc_row = 0;
        g_doc_modified = 0;
        g_active_line_valid = 0;
    } else {
        g_doc_modified = 1;
    }

    checkout_active_line(g_cur_doc_row);
    if (!is_insert && target_line > 0) {
        goto_line(target_line);
    }
    g_need_screen_render = 1;
    return 0;
}

static int file_write_op(const char *filename, uint16_t start_row,
                         uint16_t end_row, uint8_t format, uint8_t is_block)
{
    FILE *fp;
    uint16_t row;
    char *line_buf = g_scratch_line_buf;
    char clean_name[256];
    (void)is_block;

    if (!filename || filename[0] == '\0') {
        return -1;
    }

    resolve_linux_path(filename, clean_name, sizeof(clean_name), NULL);

    commit_active_line();

    fp = fopen(clean_name, "wb");
    if (!fp) {
        return -1;
    }

    for (row = start_row; row <= end_row && row < g_doc_total_lines; row++) {
        uint16_t len = fetch_line_to_buffer(row, line_buf, MAX_ACTIVE_PAYLOAD);
        if (len > 0) {
            fwrite(line_buf, 1, len, fp);
        }
        if (format == FMT_CPM) {
            fputc('\r', fp);
            fputc('\n', fp);
        } else {
            fputc('\n', fp);
        }
    }

    fclose(fp);
    checkout_active_line(g_cur_doc_row);
    g_need_screen_render = 1;
    return 0;
}
#endif

int file_load(const char *filename)
{
#ifdef __CPM__
    s_fro_filename = filename;
    s_fro_is_insert = 0;
    return file_read_op_worker();
#else
    return file_read_op(filename, 0);
#endif
}

int file_insert(const char *filename)
{
#ifdef __CPM__
    s_fro_filename = filename;
    s_fro_is_insert = 1;
    return file_read_op_worker();
#else
    return file_read_op(filename, 1);
#endif
}

int file_save(const char *filename, uint8_t format)
{
#ifdef __CPM__
#define target   s_fs_target
#define last_row s_fs_last_row
#define res      s_fs_res
    target = filename ? filename : g_current_filename;
    last_row = g_doc_total_lines ? (g_doc_total_lines - 1) : 0;
#else
    const char *target = filename ? filename : g_current_filename;
    uint16_t last_row = g_doc_total_lines ? (g_doc_total_lines - 1) : 0;
    int res;
#endif
    res = file_write_op(target, 0, last_row, format, 0);
    if (res == 0) {
#ifdef __CPM__
        if (!g_doc_is_fat) {
            g_doc_drive = s_cpm_io_fcb.drive;
            g_doc_user = g_target_user;
            cpm_format_doc_filename(&s_cpm_io_fcb, g_doc_user);
        }
#else
        if (filename && filename != g_current_filename) {
            resolve_linux_path(filename, g_current_filename,
                               sizeof(g_current_filename), NULL);
        }
#endif
        g_doc_modified = 0;
#ifndef __CPM__
        modal_show_notification("Save Complete", g_current_filename);
#endif
    }
    return res;
#ifdef __CPM__
#undef target
#undef last_row
#undef res
#endif
}

int file_save_block(const char *filename, uint16_t start_row,
                    uint16_t end_row, uint8_t format)
{
#ifdef __CPM__
    return file_write_op(filename, start_row, end_row, format, 1);
#else
    int res = file_write_op(filename, start_row, end_row, format, 1);
    if (res == 0) {
        modal_show_notification("Save Complete", filename);
    }
    return res;
#endif
}
