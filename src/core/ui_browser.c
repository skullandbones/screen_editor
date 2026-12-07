/*==============================================================================
 * UI_BROWSER.C: Core Subsystem - File Browser, Selection & Pagination Modals
 *
 * Purpose:
 *   Implements interactive directory browser screens, file list pagination,
 *   drive/user area switching, and Open/Save file dialogs.
 *   C semantic equivalent to src/core/ui_browser.asm.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#ifndef __CPM__
#include <strings.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <sys/stat.h>
#include <fnmatch.h>
#ifndef FNM_CASEFOLD
#define FNM_CASEFOLD 0
#endif
#endif
#include "../include/config.h"
#include "../include/buffer.h"
#include "../include/ui.h"
#include "../include/ui_modal.h"
#include "../include/ui_browser.h"
#include "../include/file_io.h"
#include "../include/plugin.h"
#include "../include/hal.h"

#ifndef __CPM__
static browser_entry_t s_browser_files[MAX_BROWSER_FILES];
#endif
static int             s_browser_count = 0;
static int             s_ubw_mode = 0;

void ui_browser_clear_entries(void)
{
    s_browser_count = 0;
}

#ifndef __CPM__
int ui_browser_add_entry(const char *name, uint32_t size, uint8_t is_dir)
{
    if (s_browser_count >= MAX_BROWSER_FILES) {
        return -1;
    }
    strncpy(s_browser_files[s_browser_count].filename, name,
            BROWSER_FILENAME_LEN - 1);
    s_browser_files[s_browser_count].filename[
        BROWSER_FILENAME_LEN - 1] = '\0';
    s_browser_files[s_browser_count].size_bytes = size;
    s_browser_files[s_browser_count].drive = 0;
    s_browser_files[s_browser_count].user = 0;
    s_browser_files[s_browser_count].is_dir = is_dir;
    s_browser_count++;
    return 0;
}
#endif

#ifndef __CPM__
static char s_linux_current_dir[512] = ".";

static int compare_entries(const void *a, const void *b)
{
    const browser_entry_t *ea = (const browser_entry_t *)a;
    const browser_entry_t *eb = (const browser_entry_t *)b;
    if (ea->is_dir != eb->is_dir) {
        return eb->is_dir - ea->is_dir;
    }
    if (strcmp(ea->filename, "../") == 0) return -1;
    if (strcmp(eb->filename, "../") == 0) return 1;
    return strcasecmp(ea->filename, eb->filename);
}
#endif

#ifdef __CPM__
extern char g_ramdrive_char;
#define s_dir_dma g_cpm_dma_buf
#define s_dir_fcb ((uint8_t *)&g_cpm_fcb)
static char    s_browser_drive = 'C';
uint8_t        g_browser_user = 0;
#define s_browser_user g_browser_user
static char    s_browser_filter[14];
static uint8_t s_browser_is_fat = 0;
static uint8_t s_browser_fat_unit = 0xFF;
static char    s_browser_fat_path[32] = "/";
#ifdef __CPM__
static uint8_t s_sbf_fi;
static char s_sbf_ch;
#define s_bie_cur  (g_scratch_line_buf + 64)
static int s_bie_lo, s_bie_hi, s_bie_mid, s_bie_cmp;
static int s_scd_orig, s_scd_res;
static uint8_t *s_scd_entry;
#define s_dir_name (g_scratch_line_buf + 80)
static uint8_t s_scd_ni, s_scd_j;
static char s_scd_c;
#define s_sfd_filt (g_scratch_line_buf + 96)
static char *s_sfd_raw;
static int s_sfd_fetched;
static uint16_t s_sfd_idx;
static uint8_t s_sfd_has_filt, s_sfd_is_dir, s_sfd_match;
static char s_sfd_fc, s_sfd_rc;
#endif

static const char *set_browser_filter(const char *src)
{
#ifdef __CPM__
#define fi s_sbf_fi
#define ch s_sbf_ch
#else
    uint8_t fi;
    char ch;
#endif
    fi = 0;
    while (src[fi] && src[fi] != ' ' && fi + 1 < sizeof(s_browser_filter)) {
        ch = src[fi];
        if (ch >= 'a' && ch <= 'z') ch = (char)(ch - 32);
        s_browser_filter[fi++] = ch;
    }
    s_browser_filter[fi] = '\0';
    if (strcmp(s_browser_filter, "*.*") == 0) {
        s_browser_filter[0] = '\0';
        return NULL;
    }
    return s_browser_filter;
#ifdef __CPM__
#undef fi
#undef ch
#endif
}

#ifdef __CPM__
static void refresh_default_dir(void)
{
    if (s_ubw_mode == BROWSER_MODE_DEBUG_COM) {
        ui_browser_refresh_directory(set_browser_filter("*.COM"));
    } else {
        s_browser_filter[0] = '\0';
        ui_browser_refresh_directory(NULL);
    }
}
#endif

static void format_drv_usr_str(char *dst, char drv, uint8_t usr,
                               const char *str)
{
    *dst++ = drv;
    if (usr >= 10) {
        *dst++ = '1';
        *dst++ = (char)('0' + (usr - 10));
    } else {
        *dst++ = (char)('0' + usr);
    }
    *dst++ = ':';
    strcpy(dst, str);
}

static void browser_insert_entry_sorted(const char *name)
{
#ifdef __CPM__
#define cur s_bie_cur
#define lo  s_bie_lo
#define hi  s_bie_hi
#define mid s_bie_mid
#define cmp s_bie_cmp
#else
    char cur[16];
    int lo, hi, mid, cmp;
#endif
    lo = 0;
    hi = s_browser_count - 1;
    while (lo <= hi) {
        mid = (lo + hi) >> 1;
        hal_dir_entry_get((uint8_t)mid, cur);
        cmp = strcmp(name, cur);
        if (cmp == 0) {
            return;
        }
        if (cmp < 0) {
            hi = mid - 1;
        } else {
            lo = mid + 1;
        }
    }
    if (lo < MAX_BROWSER_FILES) {
        if (s_browser_count < MAX_BROWSER_FILES) {
            s_browser_count++;
        }
        if (s_browser_count - 1 > lo) {
            hal_dir_entry_shift((uint8_t)lo,
                                (uint8_t)(s_browser_count - 1 - lo));
        }
        hal_dir_entry_set((uint8_t)lo, name);
    }
#ifdef __CPM__
#undef cur
#undef lo
#undef hi
#undef mid
#undef cmp
#endif
}

static void scan_cpm_directory(char drive, uint8_t user, const char *mask)
{
#define orig_user s_scd_orig
#define res       s_scd_res
#define entry     s_scd_entry
#define name      s_dir_name
#define ni        s_scd_ni
#define j         s_scd_j
#define c         s_scd_c

    file_populate_fcb((mask && *mask) ? mask : "*.*",
                      (cpm_fcb_t *)s_dir_fcb);
    s_dir_fcb[0] = (uint8_t)(drive - 'A' + 1);

    bdos(26, (int)s_dir_dma);
    orig_user = bdos(32, 0xFF);
    bdos(32, user);

    res = bdos(17, (int)s_dir_fcb);
    while (res != 0xFF && res >= 0 && res <= 3) {
        entry = &s_dir_dma[res * 32];
        if (entry[0] == user) {
            ni = 0;
            for (j = 1; j <= 11; j++) {
                c = (char)(entry[j] & 0x7F);
                if (j == 9) name[ni++] = '.';
                if (c != ' ' && c != 0) name[ni++] = c;
            }
            if (ni > 0 && name[ni - 1] == '.') ni--;
            name[ni] = '\0';

            if (ni > 0 && !(name[0] == '$' && name[1] == '$' &&
                            name[2] == '$')) {
                browser_insert_entry_sorted(name);
            }
        }
        res = bdos(18, (int)s_dir_fcb);
    }
    bdos(26, DEFAULT_DMA);
    bdos(32, orig_user);
#undef orig_user
#undef res
#undef entry
#undef name
#undef ni
#undef j
#undef c
}

static void scan_fat_directory(uint8_t unit, const char *path,
                               const char *mask)
{
#define filt_fcb   s_sfd_filt
#define raw        s_sfd_raw
#define fetched    s_sfd_fetched
#define idx        s_sfd_idx
#define has_filter s_sfd_has_filt
#define is_dir     s_sfd_is_dir
#define disp_name  s_dir_name
#define ni         s_scd_ni
#define j          s_scd_j
#define match      s_sfd_match
#define fc         s_sfd_fc
#define rc         s_sfd_rc

    raw = g_active_line_buf;
    has_filter = 0;

    if (plugin_ensure_vfs() < 0) {
        return;
    }

    if (mask && mask[0] != '\0') {
        file_populate_fcb(mask, (cpm_fcb_t *)s_dir_fcb);
        memcpy(filt_fcb, ((cpm_fcb_t *)s_dir_fcb)->name, 11);
        has_filter = 1;
    }

    if (g_active_line_valid) {
        commit_active_line();
        g_active_line_valid = 0;
    }

    fetched = plugin_vfs_exec_cmd(VFS_CMD_LIST_DIR, unit,
                                  (path && path[0]) ? path : "/",
                                  g_active_line_buf,
                                  (uint16_t)(sizeof(g_active_line_buf) / 13),
                                  0, 0);
    if (fetched < 0) {
        return;
    }

    for (idx = 0; idx < (uint16_t)fetched; idx++, raw += 13) {
        is_dir = (uint8_t)(raw[8] == '/');
        ni = 0;

        if (is_dir) {
            if (raw[0] == '.' && raw[1] == '.') {
                browser_insert_entry_sorted("../");
                continue;
            }
        } else if (has_filter) {
            match = 1;
            for (j = 0; j < 11; j++) {
                fc = filt_fcb[j];
                rc = (j < 8) ? raw[j] : raw[j + 1];
                if (fc != '?' && fc != rc) {
                    match = 0;
                    break;
                }
            }
            if (!match) {
                continue;
            }
        }

        for (j = 0; j < 8 && raw[j] != ' '; j++) {
            disp_name[ni++] = raw[j];
        }
        if (is_dir) {
            disp_name[ni++] = '/';
        } else if (raw[9] != ' ') {
            disp_name[ni++] = '.';
            for (j = 9; j < 12 && raw[j] != ' '; j++) {
                disp_name[ni++] = raw[j];
            }
        }
        disp_name[ni] = '\0';
        if (ni > 0) {
            browser_insert_entry_sorted(disp_name);
        }
    }
#undef filt_fcb
#undef raw
#undef fetched
#undef idx
#undef has_filter
#undef is_dir
#undef disp_name
#undef ni
#undef j
#undef match
#undef fc
#undef rc
}
#endif

void ui_browser_refresh_directory(const char *mask)
{
    ui_browser_clear_entries();
#ifdef __linux__
    hal_linux_scan_directory(s_linux_current_dir);
    if (s_ubw_mode == BROWSER_MODE_LOAD_PLUGIN) {
        int i, write_idx = 0;
        for (i = 0; i < s_browser_count; i++) {
            if (s_browser_files[i].is_dir) {
                if (write_idx != i) {
                    s_browser_files[write_idx] = s_browser_files[i];
                }
                write_idx++;
            } else {
                size_t flen = strlen(s_browser_files[i].filename);
                if (flen >= 3 &&
                    strcmp(s_browser_files[i].filename + flen - 3,
                           ".so") == 0) {
                    if (write_idx != i) {
                        s_browser_files[write_idx] = s_browser_files[i];
                    }
                    write_idx++;
                }
            }
        }
        s_browser_count = write_idx;
    }
    if (mask && mask[0] != '\0' && (strchr(mask, '*') || strchr(mask, '?'))) {
        int i, write_idx = 0;
        for (i = 0; i < s_browser_count; i++) {
            if (fnmatch(mask, s_browser_files[i].filename,
                        FNM_CASEFOLD) == 0) {
                if (write_idx != i) {
                    s_browser_files[write_idx] = s_browser_files[i];
                }
                write_idx++;
            }
        }
        s_browser_count = write_idx;
    }
#elif defined(__CPM__)
    if (s_browser_is_fat) {
        scan_fat_directory(s_browser_fat_unit, s_browser_fat_path, mask);
    } else {
        scan_cpm_directory(s_browser_drive, s_browser_user, mask);
    }
#endif
#ifndef __CPM__
    qsort(s_browser_files, s_browser_count, sizeof(browser_entry_t),
          compare_entries);
#endif
}

#ifndef __CPM__
int ui_browser_get_file_count(void)
{
    return s_browser_count;
}

const browser_entry_t *ui_browser_get_entry(int index)
{
    if (index >= 0 && index < s_browser_count) {
        return &s_browser_files[index];
    }
    return NULL;
}
#endif

#ifdef __CPM__
static const char *get_entry_name(int idx)
{
    char *s_fn = g_scratch_line_buf + 112;
    hal_dir_entry_get((uint8_t)idx, s_fn);
    return s_fn;
}
#else
#define get_entry_name(idx) (s_browser_files[(idx)].filename)
#endif

#ifdef __CPM__
static char  *s_ubw_selected_fn;
static size_t s_ubw_maxlen;
#endif

/* Shared browser layout and interaction state */
#ifdef __CPM__
static uint8_t s_files_per_page;
#define s_num_cols       5
#define s_col_width      15
#define s_left_pad       2
#define s_rule_width     78
#define s_box_width      20
#else
static uint8_t s_left_pad;
static uint8_t s_num_cols;
static uint8_t s_col_width;
static uint8_t s_rule_width;
static uint8_t s_box_width;
static int     s_files_per_page;
#endif
static uint8_t s_top_pad;
static uint8_t s_prompt_row;
static uint8_t s_box_col;
static uint8_t s_hl_active;
static uint8_t s_hl_index;
static uint8_t s_hl_auto_mode;
static uint8_t s_cursor_pos;
static uint8_t s_is_save;
static int     s_page_start;
static int     s_page_files;
static int     s_cur_page;
static int     s_total_pages;

#ifdef __CPM__
char g_browser_in_buf[32];
#define s_in_buf g_browser_in_buf
#define s_title_buf (g_scratch_line_buf)
#define s_page_buf  (g_scratch_line_buf + 64)
#define IN_BUF_CAP  32
#else
static char s_in_buf[256];
static char s_title_buf[80];
static char s_page_buf[64];
#define IN_BUF_CAP  256
#endif

static void draw_tilde_row(uint8_t row)
{
    hal_console_locate(row, 1);
    hal_console_putc('~');
}

static void draw_tilde_eol(uint8_t row)
{
    draw_tilde_row(row);
    hal_console_clear_eol();
}

static void emit_left_pad(uint8_t row)
{
    uint8_t i;
    draw_tilde_row(row);
    for (i = 0; i < s_left_pad; i++) {
        hal_console_putc(' ');
    }
}

static void draw_rule_row(uint8_t row, char ch)
{
    uint8_t c;
    draw_tilde_row(row);
    for (c = 0; c < s_rule_width; c++) {
        hal_console_putc(ch);
    }
    hal_console_clear_eol();
}

static void puts_padded(const char *s, uint8_t width)
{
    uint8_t n = 0;
    while (*s && n < width) {
        hal_console_putc(*s++);
        n++;
    }
    while (n < width) {
        hal_console_putc(' ');
        n++;
    }
}

static void locate_input_cursor(void)
{
#ifdef __CPM__
    uint8_t vis_pos = (s_cursor_pos > 20) ? 20 : s_cursor_pos;
    hal_console_locate(s_prompt_row, (uint8_t)(s_box_col + vis_pos));
#else
    uint8_t offset = (s_cursor_pos >= s_box_width)
        ? (uint8_t)(s_cursor_pos - s_box_width + 1) : 0;
    uint8_t vis_pos = (uint8_t)(s_cursor_pos - offset);
    hal_console_locate(s_prompt_row, (uint8_t)(s_box_col + vis_pos));
#endif
    hal_console_show_cursor();
}

static void refresh_browser_box(void)
{
    hal_console_locate(s_prompt_row, s_box_col);
#ifdef __CPM__
    puts_padded(s_in_buf, 20);
#else
    uint8_t offset = (s_cursor_pos >= s_box_width)
        ? (uint8_t)(s_cursor_pos - s_box_width + 1) : 0;
    puts_padded(s_in_buf + offset, s_box_width);
#endif
    if (!s_hl_active) {
        locate_input_cursor();
    }
}

static void draw_tab_mode_hint(void)
{
    hal_console_locate(s_prompt_row, (uint8_t)(s_box_col + s_box_width));
    hal_console_puts(s_hl_active
                     ? "]  [TAB]=Edit Name  [Enter]=OK"
                     : "]  [TAB]=Select File");
    hal_console_clear_eol();
}

#ifdef __CPM__
static uint8_t s_daf_row;
static uint8_t s_dhc_r, s_dhc_col, s_dhc_srow, s_dhc_scol;
static const char *s_dhc_fn;
#endif

static void draw_action_footer(void)
{
    if (s_prompt_row <= 1) {
        return;
    }
#ifdef __CPM__
#define row s_daf_row
#else
    uint8_t row;
#endif
    row = (uint8_t)(s_prompt_row - 1);
    hal_console_locate(row, 1);
    draw_tilde_eol(row);
    emit_left_pad(row);
    if (s_hl_active) {
        hal_console_puts(
            "[ESC]=Cancel [D]=Del [R]=Ren [C]=Copy [N]=NewDir ");
        if (s_total_pages >= 2) {
            hal_console_puts("<PgUp>/<PgDn>");
        } else {
#ifdef __CPM__
            hal_console_puts("Enter [D:][U:]");
#else
            hal_console_puts("Enter [path/]");
#endif
        }
    } else {
#ifdef __CPM__
        hal_console_puts(
            "[ESC]=Cancel  Enter [D:][U:][pattern] to list "
            "(e.g. B:, C1:, 1C:, *.TXT)");
#else
        hal_console_puts(
            "[ESC]=Cancel  Enter [path/][pattern] to list "
            "(e.g. src/, *.c, *.txt)");
#endif
    }
    hal_console_clear_eol();
#ifdef __CPM__
#undef row
#endif
}

static void draw_save_fmt_row(uint8_t row)
{
    emit_left_pad(row);
    hal_console_puts("Format: [");
    hal_console_puts((g_file_format == FMT_CPM) ? "CP/M" : "Linux");
    hal_console_puts("]   [^F]=Toggle Format");
    hal_console_clear_eol();
}

static void render_browser_prompt(const char *prompt_txt)
{
    emit_left_pad(s_prompt_row);
    hal_console_inverse_on();
    hal_console_puts(prompt_txt);
    hal_console_inverse_off();
    hal_console_puts(" [");
#ifdef __CPM__
    puts_padded(s_in_buf, 20);
#else
    uint8_t offset = (s_cursor_pos >= s_box_width)
        ? (uint8_t)(s_cursor_pos - s_box_width + 1) : 0;
    puts_padded(s_in_buf + offset, s_box_width);
#endif
    draw_tab_mode_hint();
    if (!s_hl_active) {
        locate_input_cursor();
    }
}

static void draw_hl_cell(uint8_t inverse)
{
#ifdef __CPM__
#define r    s_dhc_r
#define col  s_dhc_col
#define srow s_dhc_srow
#define scol s_dhc_scol
#define fn   s_dhc_fn
    r = s_hl_index / s_num_cols;
    col = s_hl_index % s_num_cols;
    srow = (uint8_t)(s_top_pad + 4 + r);
    scol = (uint8_t)(s_left_pad + 2 + col * s_col_width);
    fn = get_entry_name(s_page_start + s_hl_index);
#else
    uint8_t r = s_hl_index / s_num_cols;
    uint8_t col = s_hl_index % s_num_cols;
    uint8_t srow = (uint8_t)(s_top_pad + 4 + r);
    uint8_t scol = (uint8_t)(s_left_pad + 2 + col * s_col_width);
    const char *fn = get_entry_name(s_page_start + s_hl_index);
#endif

    hal_console_locate(srow, scol);
    if (inverse) {
        hal_console_inverse_on();
    }
#ifdef __CPM__
    puts_padded(fn, 12);
#else
    {
        uint8_t max_text = (s_col_width > 2)
            ? (uint8_t)(s_col_width - 2) : 12;
        size_t len = strlen(fn);
        if (len > max_text) {
            char trunc_buf[48];
            if (fn[len - 1] == '/') {
                strncpy(trunc_buf, fn, max_text - 1);
                trunc_buf[max_text - 1] = '/';
                trunc_buf[max_text] = '\0';
            } else {
                strncpy(trunc_buf, fn, max_text);
                trunc_buf[max_text] = '\0';
            }
            puts_padded(trunc_buf, max_text);
        } else {
            puts_padded(fn, max_text);
        }
    }
#endif
    if (inverse) {
        hal_console_inverse_off();
    }
#ifdef __CPM__
#undef r
#undef col
#undef srow
#undef scol
#undef fn
#endif
}

static void apply_hl_to_box(void)
{
    const char *fn = get_entry_name(s_page_start + s_hl_index);
#ifdef __CPM__
    if (s_browser_is_fat) {
        strncpy(s_in_buf, fn, IN_BUF_CAP - 1);
        s_in_buf[IN_BUF_CAP - 1] = '\0';
    } else {
        format_drv_usr_str(s_in_buf, s_browser_drive, s_browser_user, fn);
    }
#else
    strncpy(s_in_buf, fn, IN_BUF_CAP - 1);
    s_in_buf[IN_BUF_CAP - 1] = '\0';
#endif
    s_cursor_pos = (uint8_t)strlen(s_in_buf);
    refresh_browser_box();
}

static void activate_hl_at(uint8_t idx)
{
    s_hl_active = 1;
    s_hl_index = idx;
    hal_console_hide_cursor();
    draw_hl_cell(1);
    apply_hl_to_box();
    draw_tab_mode_hint();
    draw_action_footer();
}

#ifdef __CPM__
static void format_fat_selection(char *dst, const char *src)
{
    char *p = dst;
    *p++ = 'U';
    if (s_browser_fat_unit != 0xFF) {
        *p++ = (char)('0' + s_browser_fat_unit);
    }
    *p++ = ':';
    if (src[0] != '/') {
        strcpy(p, s_browser_fat_path);
        p += strlen(p);
        if (*(p - 1) != '/') *p++ = '/';
    }
    strcpy(p, src);
}
#endif

static void reset_browser_input_prefix(void)
{
#ifdef __CPM__
    if (s_browser_is_fat) {
        s_in_buf[0] = 'U';
        s_in_buf[1] = (char)('0' + s_browser_fat_unit);
        s_in_buf[2] = ':';
        s_in_buf[3] = '\0';
    } else {
        format_drv_usr_str(s_in_buf, s_browser_drive, s_browser_user, "");
    }
    s_cursor_pos = (uint8_t)strlen(s_in_buf);
#else
    s_in_buf[0] = '\0';
    s_cursor_pos = 0;
#endif
}

#ifdef __CPM__
static const char *s_hfn_filt;
static size_t s_hfn_len, s_hfn_plen;
static char *s_hfn_ls;

static int handle_fat_nav(const char *fat_p)
{
#define filt s_hfn_filt
#define len  s_hfn_len
#define ls   s_hfn_ls
#define plen s_hfn_plen
    filt = NULL;
    if (!fat_p || *fat_p == '\0' || (fat_p[0] == '/' && fat_p[1] == '\0')) {
        strcpy(s_browser_fat_path, "/");
    } else if (fat_p[0] == '.' && fat_p[1] == '.' &&
               (fat_p[2] == '\0' || (fat_p[2] == '/' && fat_p[3] == '\0'))) {
        ls = strrchr(s_browser_fat_path, '/');
        if (ls && ls != s_browser_fat_path) {
            *ls = '\0';
        } else {
            strcpy(s_browser_fat_path, "/");
        }
    } else if (strchr(fat_p, '*') || strchr(fat_p, '?')) {
        filt = set_browser_filter(fat_p);
    } else if ((len = strlen(fat_p)) > 0 && fat_p[len - 1] == '/') {
        if (fat_p[0] == '/') {
            strncpy(s_browser_fat_path, fat_p, 31);
        } else {
            plen = strlen(s_browser_fat_path);
            if (plen == 0 || s_browser_fat_path[plen - 1] != '/') {
                strcat(s_browser_fat_path, "/");
            }
            strncat(s_browser_fat_path, fat_p,
                    31 - strlen(s_browser_fat_path));
        }
        s_browser_fat_path[31] = '\0';
        len = strlen(s_browser_fat_path);
        if (len > 1 && s_browser_fat_path[len - 1] == '/') {
            s_browser_fat_path[len - 1] = '\0';
        }
    } else {
        return 0;
    }

    if (!filt) {
        s_browser_filter[0] = '\0';
    }
    ui_browser_refresh_directory(filt);
    return 1;
#undef filt
#undef len
#undef ls
#undef plen
}
#endif

#ifdef __CPM__
static char *s_fbt_p;
#endif

static void format_browser_title(char *buf, const char *op_str)
{
#ifdef __CPM__
#define p s_fbt_p
    p = buf;
    while (*op_str) *p++ = *op_str++;
    strcpy(p, " (DIRECTORY - DRIVE ");
    p += 20;
    if (s_browser_is_fat) {
        *p++ = 'U';
        if (s_browser_fat_unit != 0xFF) {
            *p++ = (char)('0' + s_browser_fat_unit);
        }
        *p++ = ':';
        strcpy(p, s_browser_fat_path);
        p += strlen(p);
        if (*(p - 1) != '/') {
            *p++ = '/';
        }
    } else {
        *p++ = s_browser_drive;
        if (s_browser_user >= 10) {
            *p++ = '1';
            *p++ = (char)('0' + (s_browser_user - 10));
        } else if (s_browser_user > 0) {
            *p++ = (char)('0' + s_browser_user);
        }
        *p++ = ':';
    }
    if (s_browser_filter[0]) {
        *p++ = ' ';
        *p++ = '[';
        strcpy(p, s_browser_filter);
        p += strlen(p);
        *p++ = ']';
    }
    *p++ = ')';
    *p = '\0';
#undef p
#else
    snprintf(buf, 80, "%s (DIRECTORY - %s)", op_str, s_linux_current_dir);
#endif
}

static uint8_t s_rbs_grid_rows, s_rbs_file_rows, s_rbs_prompt_rows;
static uint8_t s_rbs_body_rows, s_rbs_r, s_rbs_col, s_rbs_srow, s_rbs_tlen;
static uint8_t s_rbs_tspaces, s_rbs_idx, s_rbs_target;
static int s_rbs_avail;
#ifdef __CPM__
static char *s_rbs_p;
#endif

#ifdef __CPM__
static void render_browser_screen(void)
{
#define op_str       s_ubw_op_str
#define prompt_txt   s_ubw_prompt_txt
#else
static void render_browser_screen(const char *op_str, const char *prompt_txt)
{
#endif
#define grid_rows    s_rbs_grid_rows
#define file_rows    s_rbs_file_rows
#define prompt_rows  s_rbs_prompt_rows
#define body_rows    s_rbs_body_rows
#define r            s_rbs_r
#define col          s_rbs_col
#define screen_row   s_rbs_srow
#define tlen         s_rbs_tlen
#define title_spaces s_rbs_tspaces
#define avail        s_rbs_avail

    hal_console_hide_cursor();
    format_browser_title(s_title_buf, op_str);

    if (s_cur_page >= s_total_pages) s_cur_page = s_total_pages - 1;
    if (s_cur_page < 0) s_cur_page = 0;
    s_page_start = s_cur_page * s_files_per_page;
    s_page_files = s_browser_count - s_page_start;
    if (s_page_files < 0) s_page_files = 0;
    if (s_page_files > s_files_per_page) {
        s_page_files = s_files_per_page;
    }

    grid_rows = (s_page_files > 0)
        ? (uint8_t)((s_page_files + s_num_cols - 1) / s_num_cols) : 0;
    file_rows = (s_page_files == 0) ? 2 : (uint8_t)(grid_rows + 1);
    prompt_rows = (uint8_t)(3 + ((s_total_pages >= 2) ? 1 : 0) +
                            (s_is_save ? 1 : 0));
    body_rows = (uint8_t)(file_rows + prompt_rows);
    avail = (int)g_active_rows - 4 - (int)body_rows;
    s_top_pad = (avail > 0) ? (uint8_t)(avail / 2) : 0;

    for (r = 1; r <= s_top_pad; r++) {
        draw_tilde_eol(r);
    }

    screen_row = (uint8_t)(s_top_pad + 1);
    draw_rule_row(screen_row, '=');

    screen_row++;
    draw_tilde_row(screen_row);
    tlen = (uint8_t)strlen(s_title_buf);
    title_spaces = (g_active_cols > tlen + 2)
        ? (uint8_t)(((g_active_cols - tlen) / 2) - 1) : 1;
    for (r = 0; r < title_spaces; r++) hal_console_putc(' ');
    hal_console_puts(s_title_buf);
    hal_console_clear_eol();

    screen_row++;
    draw_rule_row(screen_row, '=');

    if (s_page_files == 0) {
        screen_row++;
        emit_left_pad(screen_row);
#ifdef __CPM__
        hal_console_puts("[No files found on current drive]");
#else
        hal_console_puts("[No files found in directory]");
#endif
        hal_console_clear_eol();
    } else {
        s_rbs_idx = 0;
        for (r = 0; r < grid_rows; r++) {
            screen_row++;
            emit_left_pad(screen_row);
            for (col = 0; col < s_num_cols; col++) {
                if (s_rbs_idx < (uint8_t)s_page_files) {
#ifdef __CPM__
                    puts_padded(get_entry_name(s_page_start + s_rbs_idx),
                                s_col_width);
#else
                    const char *fn = get_entry_name(s_page_start + s_rbs_idx);
                    uint8_t max_text = (s_col_width > 2)
                        ? (uint8_t)(s_col_width - 2) : 12;
                    size_t len = strlen(fn);
                    if (len > max_text) {
                        char trunc_buf[48];
                        if (fn[len - 1] == '/') {
                            strncpy(trunc_buf, fn, max_text - 1);
                            trunc_buf[max_text - 1] = '/';
                            trunc_buf[max_text] = '\0';
                        } else {
                            strncpy(trunc_buf, fn, max_text);
                            trunc_buf[max_text] = '\0';
                        }
                        puts_padded(trunc_buf, max_text);
                    } else {
                        puts_padded(fn, max_text);
                    }
                    hal_console_putc(' ');
                    hal_console_putc(' ');
#endif
                    s_rbs_idx++;
                }
            }
            hal_console_clear_eol();
        }
    }

    screen_row++;
    draw_tilde_eol(screen_row);

    screen_row++;
    draw_rule_row(screen_row, '-');

    if (s_total_pages >= 2) { /* } else if (total_pages > 1) { */
        screen_row++;
        emit_left_pad(screen_row);
#ifdef __CPM__
        {
            s_rbs_p = s_page_buf;
            strcpy(s_rbs_p, "[Page "); s_rbs_p += 6;
            s_rbs_p = se_append_u16(s_rbs_p, (uint16_t)(s_cur_page + 1));
            *s_rbs_p++ = '/';
            s_rbs_p = se_append_u16(s_rbs_p, (uint16_t)s_total_pages);
            strcpy(s_rbs_p, "]  <PgUp>/<PgDn>=Page");
        }
#else
        snprintf(s_page_buf, 40,
                 "[Page %d/%d]  <PgUp>/<PgDn>=Page",
                 (int)(uint8_t)(s_cur_page + 1),
                 (int)(uint8_t)s_total_pages);
#endif
        hal_console_puts(s_page_buf);
        hal_console_clear_eol();
    }

    if (s_is_save) {
        screen_row++;
        draw_save_fmt_row(screen_row);
    }

    screen_row++;
    s_prompt_row = (uint8_t)(screen_row + 1);
    draw_action_footer();

    screen_row++;
    s_prompt_row = screen_row;
    render_browser_prompt(prompt_txt);

    for (r = (uint8_t)(s_prompt_row + 1); r < g_active_rows; r++) {
        draw_tilde_eol(r);
    }

    render_status_bar();

    if (s_hl_auto_mode != 0 && s_page_files > 0) {
        s_rbs_target = (s_hl_auto_mode == 1)
            ? 0 : (uint8_t)(s_page_files - 1);
        s_hl_auto_mode = 0;
        activate_hl_at(s_rbs_target);
    } else if (s_hl_active && s_page_files > 0) {
        if (s_hl_index >= (uint8_t)s_page_files) {
            s_hl_index = (uint8_t)(s_page_files - 1);
        }
        hal_console_hide_cursor();
        draw_hl_cell(1);
    } else {
        s_hl_active = 0;
        s_hl_auto_mode = 0;
        locate_input_cursor();
    }
#undef grid_rows
#undef file_rows
#undef prompt_rows
#undef body_rows
#undef r
#undef col
#undef screen_row
#undef tlen
#undef title_spaces
#undef avail
#ifdef __CPM__
#undef op_str
#undef prompt_txt
#endif
}

#ifdef __CPM__
static uint8_t s_bhe_u_unit, s_bhe_cpm_drv, s_bhe_cpm_usr;
static uint8_t s_bhe_drv, s_bhe_usr, s_bhe_exists;
static char s_bhe_tgt_d;
static const char *s_bhe_fat_p;
static const char *s_bhe_cpm_rest;
static const char *s_bhe_rest;
static int s_bhe_slot;
#endif

#ifdef __CPM__
static int cpm_guard_drive(void)
{
    if (g_ramdrive_char != 0 &&
        g_config.ramdrive_mode != RAMDRV_MODE_PROTECTED &&
        s_bhe_tgt_d == g_ramdrive_char) {
        modal_alert("RAM Drive Unavailable",
                    "Drive is used for editor memory.", NULL);
        return 0;
    }
    if (!hal_cpm_drive_exists(s_bhe_tgt_d)) {
        modal_alert("Drive Not Available",
                    "Drive not mounted.", NULL);
        return 0;
    }
    return 1;
}

static int browser_handle_enter(void)
{
#define mode              s_ubw_mode
#define selected_filename s_ubw_selected_fn
#define max_len           s_ubw_maxlen
#define u_unit   s_bhe_u_unit
#define fat_p    s_bhe_fat_p
#define cpm_drv  s_bhe_cpm_drv
#define cpm_usr  s_bhe_cpm_usr
#define cpm_rest s_bhe_cpm_rest
#define drv      s_bhe_drv
#define usr      s_bhe_usr
#define rest     s_bhe_rest
#define exists   s_bhe_exists
#define slot     s_bhe_slot

    u_unit = 0xFF;
    fat_p = cpm_parse_fat_path(s_in_buf, &u_unit);
    if (fat_p != NULL) {
        if (plugin_find_vfs() < 0) {
            plugin_alert_fat_missing();
            return -1;
        }
        while (*fat_p == ' ') fat_p++;
        s_browser_is_fat = 1;
        if (u_unit != 0xFF) s_browser_fat_unit = u_unit;
    } else if (s_browser_is_fat) {
        cpm_drv = 0;
        cpm_usr = 0xFF;
        cpm_rest = cpm_parse_prefix(s_in_buf, &cpm_drv, &cpm_usr);
        if (cpm_rest > s_in_buf && cpm_drv != 0) {
            s_bhe_tgt_d = (char)('A' + cpm_drv - 1);
            if (!cpm_guard_drive()) {
                return -1;
            }
            s_browser_is_fat = 0;
            s_browser_drive = s_bhe_tgt_d;
            s_browser_user = (cpm_usr != 0xFF) ? cpm_usr : 0;
            refresh_default_dir();
            return -2;
        }
        fat_p = s_in_buf;
    }

    if (s_browser_is_fat && fat_p != NULL) {
        if (handle_fat_nav(fat_p)) {
            return -2;
        }
        format_fat_selection(selected_filename, fat_p);
        return 1;
    }

    {
        drv = 0;
        usr = 0xFF;
        rest = cpm_parse_prefix(s_in_buf, &drv, &usr);

        while (*rest == ' ') rest++;
        if (rest > s_in_buf && drv != 0) {
            s_bhe_tgt_d = (char)('A' + drv - 1);
            if (!cpm_guard_drive()) {
                return -1;
            }
            s_browser_drive = s_bhe_tgt_d;
        } else {
            s_bhe_tgt_d = s_browser_drive;
            if (!cpm_guard_drive()) {
                return -1;
            }
        }
        if (rest > s_in_buf && usr != 0xFF) {
            s_browser_user = usr;
        }

        if (*rest == '\0') {
            if (rest > s_in_buf) {
                refresh_default_dir();
                return -2;
            }
            return 0;
        }

        if (strchr(rest, '*') || strchr(rest, '?')) {
            ui_browser_refresh_directory(set_browser_filter(rest));
            return -2;
        }

        if (mode == BROWSER_MODE_LOAD_PLUGIN) {
            char *plug_fn = g_scratch_line_buf;
            format_drv_usr_str(plug_fn, s_browser_drive, s_browser_user, rest);
            slot = plugin_load_by_name(plug_fn);
            if (slot < 0) {
                modal_alert_file_not_found(rest);
                return -1;
            }
            return slot;
        }

        if (mode == BROWSER_MODE_DEBUG_COM && !strchr(rest, '.')) {
            strcpy(s_in_buf + strlen(s_in_buf), ".COM");
        }

        exists = (uint8_t)hal_cpm_file_exists(s_browser_drive, s_browser_user,
                                              rest);

        if (mode == BROWSER_MODE_OPEN || mode == BROWSER_MODE_INSERT ||
            mode == BROWSER_MODE_LOAD_PLUGIN ||
            mode == BROWSER_MODE_COMPARE ||
            mode == BROWSER_MODE_DEBUG_COM) {
            /* (uint8_t)bdos(15, (int)s_dir_fcb) == 0xFF */
            if (!exists) {
                modal_alert_file_not_found(rest);
                return -1;
            }
        } else if (exists) {
            if (modal_confirm_overwrite() != MODAL_RES_OK) {
                return 0;
            }
        }

        format_drv_usr_str(selected_filename, s_browser_drive, s_browser_user,
                           rest);
        (void)max_len;
#undef u_unit
#undef fat_p
#undef cpm_drv
#undef cpm_usr
#undef cpm_rest
#undef drv
#undef usr
#undef rest
#undef exists
#undef slot
#undef mode
#undef selected_filename
#undef max_len
        return 1;
    }
}
#else
static int browser_handle_enter(int mode, char *selected_filename,
                                size_t max_len)
{
    if (strchr(s_in_buf, '*') || strchr(s_in_buf, '?')) {
        ui_browser_refresh_directory(s_in_buf);
        return -2;
    }
#ifdef __linux__
    {
        char target_path[1024];
        struct stat st;
        int is_dir = 0;
        size_t in_len = strlen(s_in_buf);

        if (strcmp(s_in_buf, "../") == 0 || strcmp(s_in_buf, "..") == 0) {
            is_dir = 1;
            strcpy(target_path, "..");
        } else if (in_len > 0 && s_in_buf[in_len - 1] == '/') {
            char clean_sub[256];
            strncpy(clean_sub, s_in_buf, sizeof(clean_sub) - 1);
            clean_sub[sizeof(clean_sub) - 1] = '\0';
            clean_sub[in_len - 1] = '\0';
            if (clean_sub[0] == '/') {
                snprintf(target_path, sizeof(target_path), "%s", clean_sub);
            } else {
                snprintf(target_path, sizeof(target_path), "%s/%s",
                         s_linux_current_dir, clean_sub);
            }
            is_dir = 1;
        } else {
            if (s_in_buf[0] == '/') {
                snprintf(target_path, sizeof(target_path), "%s", s_in_buf);
            } else {
                snprintf(target_path, sizeof(target_path), "%s/%s",
                         s_linux_current_dir, s_in_buf);
            }
            if (stat(target_path, &st) == 0 && S_ISDIR(st.st_mode)) {
                is_dir = 1;
            }
        }

        if (is_dir) {
            if (chdir(target_path) == 0) {
                if (getcwd(s_linux_current_dir,
                           sizeof(s_linux_current_dir)) == NULL) {
                    snprintf(s_linux_current_dir,
                             sizeof(s_linux_current_dir), "%s", target_path);
                }
            }
            s_in_buf[0] = '\0';
            ui_browser_refresh_directory(NULL);
            return -2;
        }
    }
#endif
    {
        char check_path[256];
        resolve_linux_path(s_in_buf, check_path, sizeof(check_path), NULL);
        if (mode == BROWSER_MODE_OPEN || mode == BROWSER_MODE_INSERT ||
            mode == BROWSER_MODE_LOAD_PLUGIN ||
            mode == BROWSER_MODE_COMPARE) {
            FILE *fp_check = fopen(check_path, "rb");
            if (!fp_check) {
                modal_alert_file_not_found(check_path);
                return -1;
            }
            fclose(fp_check);
        } else {
            FILE *fp_check = fopen(check_path, "rb");
            if (fp_check) {
                fclose(fp_check);
                if (modal_confirm_overwrite() != MODAL_RES_OK) {
                    return -1;
                }
            }
        }
    }
    strncpy(selected_filename, s_in_buf, max_len - 1);
    selected_filename[max_len - 1] = '\0';
    return 1;
#endif
}

#ifdef __CPM__
static int s_rho_i;
#endif

static void reposition_hl_on(const char *target_name)
{
#ifdef __CPM__
#define i s_rho_i
#else
    int i;
#endif
    for (i = 0; i < s_browser_count; i++) {
        if (strcmp(get_entry_name(i), target_name) == 0) {
            s_cur_page = i / s_files_per_page;
            s_hl_index = (uint8_t)(i % s_files_per_page);
            s_hl_active = 1;
            return;
        }
    }
    if (s_browser_count > 0) {
        if (s_cur_page >= s_total_pages) {
            s_cur_page = (s_total_pages > 0) ? (s_total_pages - 1) : 0;
        }
        s_page_start = s_cur_page * s_files_per_page;
        s_page_files = s_browser_count - s_page_start;
        if (s_page_files > s_files_per_page) {
            s_page_files = s_files_per_page;
        }
        if (s_hl_index >= s_page_files) {
            s_hl_index = (s_page_files > 0)
                ? (uint8_t)(s_page_files - 1) : 0;
        }
        s_hl_active = 1;
    } else {
        s_hl_active = 0;
        s_hl_index = 0;
    }
#ifdef __CPM__
#undef i
#endif
}

#ifndef __CPM__

static void browser_linux_delete(void)
{
    int entry_idx = s_page_start + s_hl_index;
    if (entry_idx < 0 || entry_idx >= s_browser_count) return;
    browser_entry_t *entry = &s_browser_files[entry_idx];
    if (strcmp(entry->filename, "../") == 0) return;

    if (entry->is_dir) {
        char msg1[80];
        char clean_name[256];
        char full_path[1024];
        snprintf(msg1, sizeof(msg1), " Delete directory: %s?",
                 entry->filename);
        if (modal_confirm_50x7(
                "Delete Directory", msg1,
                "Directory must be empty. Cannot be undone.")
            != MODAL_RES_YES) {
            return;
        }
        strncpy(clean_name, entry->filename, sizeof(clean_name) - 1);
        clean_name[sizeof(clean_name) - 1] = '\0';
        size_t clen = strlen(clean_name);
        if (clen > 0 && clean_name[clen - 1] == '/') {
            clean_name[clen - 1] = '\0';
        }
        snprintf(full_path, sizeof(full_path), "%s/%s",
                 s_linux_current_dir, clean_name);
        if (rmdir(full_path) != 0) {
            if (errno == ENOTEMPTY || errno == EEXIST) {
                modal_alert("Directory Deletion Failed",
                            "Directory must be empty to delete.", NULL);
            } else {
                modal_alert("Directory Deletion Failed",
                            "Directory is not empty or access denied.",
                            NULL);
            }
            return;
        }
    } else {
        char msg1[80];
        char full_path[1024];
        snprintf(msg1, sizeof(msg1), " Delete file: %s?",
                 entry->filename);
        if (modal_confirm_50x7(
                "Delete File", msg1,
                "This action is permanent and cannot be undone.")
            != MODAL_RES_YES) {
            return;
        }
        snprintf(full_path, sizeof(full_path), "%s/%s",
                 s_linux_current_dir, entry->filename);
        if (unlink(full_path) != 0) {
            modal_alert("File Deletion Failed",
                        "File is read-only or access denied.", NULL);
            return;
        }
    }
    ui_browser_refresh_directory(NULL);
    reposition_hl_on("");
}

static void browser_linux_rename(void)
{
    int entry_idx = s_page_start + s_hl_index;
    if (entry_idx < 0 || entry_idx >= s_browser_count) return;
    browser_entry_t *entry = &s_browser_files[entry_idx];
    if (strcmp(entry->filename, "../") == 0) return;

    if (entry->is_dir) {
        char orig_name[256];
        char edit_buf[256];
        char desc[80];
        char old_path[1024];
        char new_path[1024];
        char final_entry[BROWSER_FILENAME_LEN + 16];

        strncpy(orig_name, entry->filename, sizeof(orig_name) - 1);
        orig_name[sizeof(orig_name) - 1] = '\0';
        size_t olen = strlen(orig_name);
        if (olen > 0 && orig_name[olen - 1] == '/') {
            orig_name[olen - 1] = '\0';
        }
        strncpy(edit_buf, orig_name, sizeof(edit_buf) - 1);
        edit_buf[sizeof(edit_buf) - 1] = '\0';

        snprintf(desc, sizeof(desc),
                 " Enter new name for directory '%s'", orig_name);
        if (modal_prompt_input_50x7(
                "Rename Directory", desc, "| New name: [",
                "| [Enter]=Rename                [ESC]=Cancel     |",
                edit_buf, sizeof(edit_buf)) != MODAL_RES_OK) {
            return;
        }
        if (edit_buf[0] == '\0' || strcmp(edit_buf, orig_name) == 0) {
            return;
        }
        snprintf(old_path, sizeof(old_path), "%s/%s",
                 s_linux_current_dir, orig_name);
        snprintf(new_path, sizeof(new_path), "%s/%s",
                 s_linux_current_dir, edit_buf);
        if (access(new_path, F_OK) == 0) {
            if (modal_confirm_50x7(
                    "Overwrite Directory",
                    " Directory already exists. Overwrite?",
                    "Existing contents will be replaced.") != MODAL_RES_YES) {
                return;
            }
        }
        if (rename(old_path, new_path) != 0) {
            modal_alert("Directory Rename Failed",
                        "Target exists, read-only, or access denied.",
                        NULL);
            return;
        }
        snprintf(final_entry, sizeof(final_entry), "%s/", edit_buf);
        ui_browser_refresh_directory(NULL);
        reposition_hl_on(final_entry);
    } else {
        char edit_buf[256];
        char desc[80];
        char old_path[1024];
        char new_path[1024];

        strncpy(edit_buf, entry->filename, sizeof(edit_buf) - 1);
        edit_buf[sizeof(edit_buf) - 1] = '\0';

        snprintf(desc, sizeof(desc),
                 " Enter new filename for '%s'", entry->filename);
        if (modal_prompt_input_50x7(
                "Rename File", desc, "| New name: [",
                "| [Enter]=Rename                [ESC]=Cancel     |",
                edit_buf, sizeof(edit_buf)) != MODAL_RES_OK) {
            return;
        }
        if (edit_buf[0] == '\0' || strcmp(edit_buf, entry->filename) == 0) {
            return;
        }
        snprintf(old_path, sizeof(old_path), "%s/%s",
                 s_linux_current_dir, entry->filename);
        snprintf(new_path, sizeof(new_path), "%s/%s",
                 s_linux_current_dir, edit_buf);
        if (access(new_path, F_OK) == 0) {
            if (modal_confirm_50x7(
                    "Overwrite File",
                    " File already exists. Overwrite?",
                    "Existing contents will be replaced.") != MODAL_RES_YES) {
                return;
            }
        }
        if (rename(old_path, new_path) != 0) {
            modal_alert("File Rename Failed",
                        "Target exists, read-only, or access denied.",
                        NULL);
            return;
        }
        ui_browser_refresh_directory(NULL);
        reposition_hl_on(edit_buf);
    }
}

static void browser_linux_copy(void)
{
    int entry_idx = s_page_start + s_hl_index;
    if (entry_idx < 0 || entry_idx >= s_browser_count) return;
    browser_entry_t *entry = &s_browser_files[entry_idx];
    if (strcmp(entry->filename, "../") == 0) return;
    if (entry->is_dir) return;

    char default_dest[256];
    char src_path[1024];
    char dst_path[1024];
    char *dot = strrchr(entry->filename, '.');
    if (dot && dot != entry->filename) {
        size_t stem_len = (size_t)(dot - entry->filename);
        if (stem_len >= sizeof(default_dest) - 5) {
            stem_len = sizeof(default_dest) - 5;
        }
        strncpy(default_dest, entry->filename, stem_len);
        default_dest[stem_len] = '\0';
        strcat(default_dest, ".BAK");
    } else {
        snprintf(default_dest, sizeof(default_dest), "%s.BAK",
                 entry->filename);
    }

    if (modal_prompt_input_50x7(
            "Copy File", " Enter destination copy filename",
            "| Copy to:  [",
            "| [Enter]=Copy                  [ESC]=Cancel     |",
            default_dest, sizeof(default_dest)) != MODAL_RES_OK) {
        return;
    }
    if (default_dest[0] == '\0') {
        return;
    }

    snprintf(src_path, sizeof(src_path), "%s/%s",
             s_linux_current_dir, entry->filename);
    snprintf(dst_path, sizeof(dst_path), "%s/%s",
             s_linux_current_dir, default_dest);

    if (strcmp(src_path, dst_path) == 0) {
        return;
    }

    if (access(dst_path, F_OK) == 0) {
        if (modal_confirm_50x7(
                "Overwrite File",
                " File already exists. Overwrite?",
                "Existing contents will be replaced.") != MODAL_RES_YES) {
            return;
        }
    }

    int fd_in = open(src_path, O_RDONLY);
    if (fd_in < 0) {
        modal_alert("File Copy Failed",
                    "Could not open source file.", NULL);
        return;
    }

    int fd_out = open(dst_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd_out < 0) {
        close(fd_in);
        modal_alert("File Copy Failed",
                    "Disk full, read-only, or access denied.", NULL);
        return;
    }

    char chunk[4096];
    ssize_t n_read;
    int copy_ok = 1;
    while ((n_read = read(fd_in, chunk, sizeof(chunk))) > 0) {
        ssize_t n_written = write(fd_out, chunk, (size_t)n_read);
        if (n_written != n_read) {
            copy_ok = 0;
            break;
        }
    }
    if (n_read < 0) {
        copy_ok = 0;
    }
    close(fd_in);
    close(fd_out);

    if (!copy_ok) {
        unlink(dst_path);
        modal_alert("File Copy Failed",
                    "Disk full, read-only, or access denied.", NULL);
        return;
    }

    ui_browser_refresh_directory(NULL);
    reposition_hl_on(default_dest);
}

static void browser_linux_newdir(void)
{
    char dir_buf[256];
    char full_path[1024];
    char final_entry[BROWSER_FILENAME_LEN + 16];
    dir_buf[0] = '\0';

    if (modal_prompt_input_50x7(
            "Create Directory", " Enter new directory name to create",
            "| Directory: [",
            "| [Enter]=Create                [ESC]=Cancel     |",
            dir_buf, sizeof(dir_buf)) != MODAL_RES_OK) {
        return;
    }
    if (dir_buf[0] == '\0') {
        return;
    }

    snprintf(full_path, sizeof(full_path), "%s/%s",
             s_linux_current_dir, dir_buf);
    if (mkdir(full_path, 0755) != 0) {
        modal_alert("Create Directory Failed",
                    "Directory exists, invalid name, or access denied.",
                    NULL);
        return;
    }

    snprintf(final_entry, sizeof(final_entry), "%s/", dir_buf);
    ui_browser_refresh_directory(NULL);
    reposition_hl_on(final_entry);
}
#endif

#ifdef __CPM__
#define s_cpm_desc (g_scratch_line_buf)
#define s_cpm_name (g_scratch_line_buf + 48)

static const char *s_cpm_op_fn;
static int s_cpm_op_idx;
static uint8_t s_cpm_op_i;
static char *s_cpm_op_dot;

static const char *browser_cpm_selected_file(void)
{
    s_cpm_op_idx = s_page_start + s_hl_index;
    if (s_cpm_op_idx < 0 || s_cpm_op_idx >= s_browser_count) return NULL;
    s_cpm_op_fn = get_entry_name(s_cpm_op_idx);
    if (!s_cpm_op_fn || s_cpm_op_fn[0] == '\0') return NULL;
    return s_cpm_op_fn;
}

static void cpm_uppercase_name(void)
{
    s_cpm_op_dot = s_cpm_name;
    while (*s_cpm_op_dot) {
        if (*s_cpm_op_dot >= 'a' && *s_cpm_op_dot <= 'z') *s_cpm_op_dot -= 32;
        s_cpm_op_dot++;
    }
}

static void cpm_file_op_finish(void)
{
    ui_browser_refresh_directory(NULL);
    reposition_hl_on(s_cpm_name);
    apply_hl_to_box();
}

static int cpm_check_overwrite_target(const char *target)
{
    if (hal_cpm_file_exists(s_browser_drive, s_browser_user, target)) {
        if (modal_confirm_50x7(
                "Overwrite File",
                " File already exists. Overwrite?",
                "Existing contents will be replaced.") != MODAL_RES_YES) {
            return -1;
        }
        hal_cpm_file_delete(s_browser_drive, s_browser_user, target);
    }
    return 0;
}

static void browser_cpm_delete(void)
{
    if (!browser_cpm_selected_file()) return;

    strcpy(s_cpm_desc, " Delete file: ");
    strcat(s_cpm_desc, s_cpm_op_fn);
    strcat(s_cpm_desc, "?");

    if (modal_confirm_50x7(
            "Delete File", s_cpm_desc,
            "This action is permanent and cannot be undone.")
        != MODAL_RES_YES) {
        return;
    }

    if (hal_cpm_file_delete(s_browser_drive, s_browser_user,
                            s_cpm_op_fn) != 0) {
        modal_alert("File Deletion Failed",
                    "File is read-only or access denied.", NULL);
        return;
    }

    ui_browser_refresh_directory(NULL);
    reposition_hl_on("");
    if (!s_hl_active) {
        reset_browser_input_prefix();
    } else {
        apply_hl_to_box();
    }
}

static void browser_cpm_rename(void)
{
    if (!browser_cpm_selected_file()) return;

    strncpy(s_cpm_name, s_cpm_op_fn, 15);
    s_cpm_name[15] = '\0';

    strcpy(s_cpm_desc, " Enter new filename for '");
    strcat(s_cpm_desc, s_cpm_name);
    strcat(s_cpm_desc, "'");

    if (modal_prompt_input_50x7(
            "Rename File", s_cpm_desc, "| New name: [",
            "| [Enter]=Rename                [ESC]=Cancel     |",
            s_cpm_name, 16) != MODAL_RES_OK) {
        return;
    }
    if (s_cpm_name[0] == '\0' || strcmp(s_cpm_name, s_cpm_op_fn) == 0) {
        return;
    }

    cpm_uppercase_name();

    if (cpm_check_overwrite_target(s_cpm_name) < 0) {
        return;
    }

    if (hal_cpm_file_rename(s_browser_drive, s_browser_user,
                            s_cpm_op_fn, s_cpm_name) != 0) {
        modal_alert("File Rename Failed",
                    "Target exists, read-only, or access denied.", NULL);
        return;
    }

    cpm_file_op_finish();
}

static void browser_cpm_copy(void)
{
    if (!browser_cpm_selected_file()) return;

    s_cpm_op_dot = strchr(s_cpm_op_fn, '.');
    s_cpm_op_i = (s_cpm_op_dot && s_cpm_op_dot != s_cpm_op_fn)
        ? (uint8_t)(s_cpm_op_dot - s_cpm_op_fn) : 8;
    if (s_cpm_op_i > 8) s_cpm_op_i = 8;
    strncpy(s_cpm_name, s_cpm_op_fn, s_cpm_op_i);
    s_cpm_name[s_cpm_op_i] = '\0';
    strcat(s_cpm_name, ".BAK");

    if (modal_prompt_input_50x7(
            "Copy File", " Enter destination copy filename",
            "| Copy to:  [",
            "| [Enter]=Copy                  [ESC]=Cancel     |",
            s_cpm_name, 16) != MODAL_RES_OK) {
        return;
    }
    if (s_cpm_name[0] == '\0') {
        return;
    }

    cpm_uppercase_name();

    if (strcmp(s_cpm_op_fn, s_cpm_name) == 0) {
        return;
    }

    if (cpm_check_overwrite_target(s_cpm_name) < 0) {
        return;
    }

    if (hal_cpm_file_copy(s_browser_drive, s_browser_user,
                          s_cpm_op_fn, s_cpm_name) != 0) {
        modal_alert("File Copy Failed",
                    "Disk full, read-only, or access denied.", NULL);
        return;
    }

    cpm_file_op_finish();
}
#endif

static uint8_t s_ubw_splash, s_ubw_need_render, s_ubw_new_idx, s_ubw_in_len;
static const char *s_ubw_op_str;
static const char *s_ubw_prompt_txt;
static int s_ubw_k, s_ubw_res;
#ifdef __CPM__
static char *s_ubw_slash;
static const char *s_ubw_src, *s_ubw_bare, *s_ubw_col;
#endif

#ifdef __CPM__
static int ui_browser_workspace_worker(void)
{
#define mode              s_ubw_mode
#define selected_filename s_ubw_selected_fn
#define max_len           s_ubw_maxlen
#else
static int ui_browser_workspace(int mode, char *selected_filename,
                                size_t max_len)
{
    s_ubw_mode = mode;
#endif
#define prev_splash      s_ubw_splash
#define op_str           s_ubw_op_str
#define prompt_txt       s_ubw_prompt_txt
#define need_full_render s_ubw_need_render
#define k                s_ubw_k
#define res              s_ubw_res
#define new_idx          s_ubw_new_idx
#define in_len           s_ubw_in_len

    /* uint8_t prev_splash = g_is_splash_screen; */
    prev_splash = g_is_splash_screen;
    need_full_render = 1;

    memset(s_in_buf, 0, IN_BUF_CAP);
    s_cursor_pos = 0;
    s_cur_page = 0;
    s_hl_active = 0;
    s_hl_index = 0;
    s_hl_auto_mode = 0;
    s_is_save = (uint8_t)(mode == BROWSER_MODE_SAVE ||
                          mode == BROWSER_MODE_SAVE_BLOCK);
    g_is_splash_screen = 1;

    {
        static const char * const s_mode_ops[] = {
            "OPEN FILE", "INSERT FILE", "SAVE FILE",
            "SAVE BLOCK", "LOAD PLUGIN", "COMPARE FILE",
            "Select .COM file to debug"
        };
        op_str = s_mode_ops[mode];
        prompt_txt = (mode == BROWSER_MODE_OPEN ||
                      mode == BROWSER_MODE_DEBUG_COM)
            ? "Enter filename to open:"
            : ((mode == BROWSER_MODE_INSERT)
               ? "Enter filename to insert:"
               : ((mode == BROWSER_MODE_COMPARE)
                  ? "Enter filename to compare:"
                  : ((mode == BROWSER_MODE_LOAD_PLUGIN)
#ifdef __CPM__
                     ? "Load Plugin (.PRL/.OVL):"
#else
                     ? "Load Plugin (.so):"
#endif
                     : "Enter filename to save:")));
    }

#ifdef __CPM__
    if (g_doc_is_fat) {
        s_browser_is_fat = 1;
        s_browser_fat_unit = g_doc_fat_unit;
        strcpy(s_browser_fat_path, g_doc_fat_path);
        s_ubw_slash = strrchr(s_browser_fat_path, '/');
        if (s_ubw_slash && s_ubw_slash != s_browser_fat_path) {
            *(s_ubw_slash + 1) = '\0';
        } else {
            strcpy(s_browser_fat_path, "/");
        }
    } else {
        s_browser_is_fat = 0;
        s_browser_fat_unit = 0xFF;
        strcpy(s_browser_fat_path, "/");
    }
    s_browser_drive = g_doc_drive ? (char)('A' + g_doc_drive - 1)
                                  : (char)('A' + bdos(25, 0));
    s_browser_user = g_doc_drive ? g_doc_user : (uint8_t)bdos(32, 0xFF);
    s_browser_filter[0] = '\0';
    if (s_browser_is_fat) {
        if (mode == BROWSER_MODE_SAVE && g_doc_is_fat &&
            g_doc_fat_path[0] != '\0') {
            s_in_buf[0] = 'U';
            s_in_buf[1] = (char)('0' + g_doc_fat_unit);
            s_in_buf[2] = ':';
            strncpy(s_in_buf + 3, g_doc_fat_path, IN_BUF_CAP - 4);
            s_in_buf[IN_BUF_CAP - 1] = '\0';
        } else {
            reset_browser_input_prefix();
        }
    } else {
        s_ubw_src = (selected_filename && selected_filename[0])
                    ? selected_filename : g_current_filename;
        s_ubw_bare = "";
        if (mode == BROWSER_MODE_SAVE && s_ubw_src[0] != '\0') {
            s_ubw_col = strchr(s_ubw_src, ':');
            s_ubw_bare = s_ubw_col ? (s_ubw_col + 1) : s_ubw_src;
        }
        format_drv_usr_str(s_in_buf, s_browser_drive, s_browser_user,
                           s_ubw_bare);
    }
    s_cursor_pos = (uint8_t)strlen(s_in_buf);
#else
    if (getcwd(s_linux_current_dir, sizeof(s_linux_current_dir)) == NULL) {
        strcpy(s_linux_current_dir, ".");
    }
    if (selected_filename && selected_filename[0] != '\0') {
        snprintf(s_in_buf, IN_BUF_CAP, "%s", selected_filename);
    } else if (mode == BROWSER_MODE_SAVE && g_current_filename[0] != '\0') {
        snprintf(s_in_buf, IN_BUF_CAP, "%s", g_current_filename);
    }
    s_cursor_pos = (uint8_t)strlen(s_in_buf);
#endif

#ifdef __CPM__
    refresh_default_dir();
#else
    ui_browser_refresh_directory(NULL);
#endif

#ifdef __CPM__
    s_files_per_page = (g_active_rows >= 40) ? 140 : 60;
    s_box_col = (uint8_t)(6 + strlen(prompt_txt));
#else
    s_rule_width = (uint8_t)(g_active_cols - 2);
    if (g_active_cols < 100) {
        s_num_cols = 5;
        s_col_width = 15;
    } else if (g_active_cols < 120) {
        s_num_cols = 5;
        s_col_width = (uint8_t)((s_rule_width - 2) / 5);
    } else if (g_active_cols < 160) {
        s_num_cols = 7;
        s_col_width = (uint8_t)((s_rule_width - 2) / 7);
        if (s_col_width < 16) s_col_width = 16;
    } else {
        s_num_cols = (uint8_t)((s_rule_width - 2) / 20);
        if (s_num_cols > 10) s_num_cols = 10;
        s_col_width = (uint8_t)((s_rule_width - 2) / s_num_cols);
    }
    {
        uint16_t grid_w = (uint16_t)s_num_cols * s_col_width;
        s_left_pad = (s_rule_width > grid_w)
            ? (uint8_t)((s_rule_width - grid_w) / 2) : 2;
        if (s_left_pad < 2) s_left_pad = 2;
    }
    {
        uint8_t max_rows = (g_active_rows > 26)
            ? (uint8_t)(g_active_rows - 12) : 12;
        if (g_active_rows >= 40 && max_rows < 28) max_rows = 28;
        s_files_per_page = (int)s_num_cols * max_rows;
    }
    s_box_col = (uint8_t)(s_left_pad + strlen(prompt_txt) + 4);
    {
        int avail_box = (int)g_active_cols - (int)s_box_col - 32;
        if (avail_box > 45) avail_box = 45;
        if (avail_box < 20) avail_box = 20;
        s_box_width = (uint8_t)avail_box;
    }
#endif

    while (1) {
        s_total_pages = (s_browser_count > 0)
            ? ((s_browser_count + s_files_per_page - 1) / s_files_per_page)
            : 1;

        if (need_full_render) {
#ifdef __CPM__
            render_browser_screen();
#else
            render_browser_screen(op_str, prompt_txt);
#endif
            need_full_render = 0;
        }

        while ((k = hal_console_getkey()) <= 0) {
#ifndef __CPM__
            usleep(5000);
#endif
        }

        if (k == KEY_ESC) {
            hal_console_show_cursor();
            g_need_screen_render = 1;
            g_is_splash_screen = prev_splash;
            return MODAL_RES_CANCEL;
        } else if (k == KEY_CTRL_F) {
            if (s_is_save) {
                g_file_format = (g_file_format == FMT_CPM)
                    ? FMT_LINUX : FMT_CPM;
                hal_console_hide_cursor();
                draw_save_fmt_row((uint8_t)(s_prompt_row - 2));
                render_status_bar();
                locate_input_cursor();
            }
        } else if (k == KEY_TAB || k == '\t') {
            if (!s_hl_active) {
                if (s_page_files > 0) {
                    activate_hl_at(0);
                }
            } else {
                draw_hl_cell(0);
                s_hl_active = 0;
                draw_tab_mode_hint();
                draw_action_footer();
                locate_input_cursor();
            }
        } else if (k == KEY_PGUP || k == KEY_CTRL_U) {
            if (s_total_pages >= 2) {
                if (s_hl_active) s_hl_auto_mode = 2;
                s_cur_page = (s_cur_page > 0) ? (s_cur_page - 1)
                                              : (s_total_pages - 1);
                need_full_render = 1;
            }
        } else if (k == KEY_PGDN || k == KEY_CTRL_V) {
            if (s_total_pages >= 2) {
                if (s_hl_active) s_hl_auto_mode = 1;
                s_cur_page = (s_cur_page + 1 < s_total_pages)
                    ? (s_cur_page + 1) : 0;
                need_full_render = 1;
            }
        } else if (k == KEY_ENTER || k == '\n' || k == '\r') {
#ifndef __CPM__
            uint8_t was_hl = s_hl_active;
#endif
            hal_console_show_cursor();
            g_need_screen_render = 1;
            if (s_in_buf[0] == '\0') {
                g_is_splash_screen = prev_splash;
                return MODAL_RES_CANCEL;
            }
#ifdef __CPM__
            res = browser_handle_enter();
#else
            res = browser_handle_enter(mode, selected_filename, max_len);
#endif
            if (res >= 0) {
                g_is_splash_screen = prev_splash;
                return (res == 1) ? MODAL_RES_OK :
                       ((res == 0) ? MODAL_RES_CANCEL : res);
            }
            if (res == -2) {
                reset_browser_input_prefix();
            }
            s_cur_page = 0;
            s_hl_index = 0;
#ifndef __CPM__
            if (was_hl) {
                s_hl_active = 1;
                s_hl_auto_mode = 1;
            } else {
                s_hl_active = 0;
                s_hl_auto_mode = 0;
            }
#else
            s_hl_active = 0;
            s_hl_auto_mode = 0;
#endif
            s_cursor_pos = (uint8_t)strlen(s_in_buf);
            need_full_render = 1;
            continue;
        } else if (s_hl_active) {
#ifdef __CPM__
            if (k == 'd' || k == 'D' || k == KEY_DEL) {
                browser_cpm_delete();
            } else if (k == 'r' || k == 'R') {
                browser_cpm_rename();
            } else if (k == 'c' || k == 'C') {
                browser_cpm_copy();
            } else {
                goto handle_hl_nav;
            }
            need_full_render = 1;
            continue;
handle_hl_nav:
#else
            if (k == 'd' || k == 'D' || k == KEY_DEL) {
                browser_linux_delete();
                need_full_render = 1;
                continue;
            } else if (k == 'r' || k == 'R') {
                browser_linux_rename();
                need_full_render = 1;
                continue;
            } else if (k == 'c' || k == 'C') {
                browser_linux_copy();
                need_full_render = 1;
                continue;
            } else if (k == 'n' || k == 'N') {
                browser_linux_newdir();
                need_full_render = 1;
                continue;
            }
#endif
            new_idx = s_hl_index;
            if (k == KEY_LEFT && s_hl_index > 0) {
                new_idx = (uint8_t)(s_hl_index - 1);
            } else if (k == KEY_RIGHT &&
                       (int)(s_hl_index + 1) < s_page_files) {
                new_idx = (uint8_t)(s_hl_index + 1);
            } else if (k == KEY_UP && s_hl_index >= s_num_cols) {
                new_idx = (uint8_t)(s_hl_index - s_num_cols);
            } else if (k == KEY_DOWN &&
                       (int)(s_hl_index + s_num_cols) < s_page_files) {
                new_idx = (uint8_t)(s_hl_index + s_num_cols);
            }
            if (new_idx != s_hl_index) {
                draw_hl_cell(0);
                s_hl_index = new_idx;
                draw_hl_cell(1);
                apply_hl_to_box();
            }
        } else if (k == KEY_BACKSPACE || k == '\b' || k == 8) {
            if (s_cursor_pos > 0) {
                s_cursor_pos--;
                goto do_del_box_char;
            }
        } else if (k == KEY_DEL || k == KEY_CTRL_D || k == KEY_CTRL_G) {
            if (s_in_buf[s_cursor_pos]) {
do_del_box_char:
                strcpy(&s_in_buf[s_cursor_pos], &s_in_buf[s_cursor_pos + 1]);
                refresh_browser_box();
            }
        } else if (k == KEY_LEFT || k == KEY_CTRL_S) {
            if (s_cursor_pos > 0) {
                s_cursor_pos--;
                locate_input_cursor();
            }
        } else if (k == KEY_RIGHT) {
            if (s_in_buf[s_cursor_pos]) {
                s_cursor_pos++;
                locate_input_cursor();
            }
        } else if (k == KEY_HOME || k == KEY_CTRL_A) {
            s_cursor_pos = 0;
            locate_input_cursor();
        } else if (k == KEY_END || k == KEY_CTRL_E) {
            s_cursor_pos = (uint8_t)strlen(s_in_buf);
            locate_input_cursor();
        } else if (k >= 32 && k <= 126) {
            in_len = (uint8_t)strlen(s_in_buf);
#ifdef __CPM__
            if (in_len < 20) {
#else
            if (in_len < (IN_BUF_CAP - 2)) {
#endif
                if (s_cursor_pos == in_len) {
                    s_in_buf[s_cursor_pos++] = (char)k;
                    s_in_buf[s_cursor_pos] = '\0';
                    hal_console_putc((char)k);
                } else {
                    for (new_idx = in_len; new_idx > s_cursor_pos; new_idx--) {
                        s_in_buf[new_idx] = s_in_buf[new_idx - 1];
                    }
                    s_in_buf[s_cursor_pos++] = (char)k;
                    s_in_buf[in_len + 1] = '\0';
                    refresh_browser_box();
                }
            }
        }
    }
#undef prev_splash
#undef op_str
#undef prompt_txt
#undef need_full_render
#undef k
#undef res
#undef new_idx
#undef in_len
#ifdef __CPM__
#undef mode
#undef selected_filename
#undef max_len
#endif
}

#ifdef __CPM__
int ui_browser_workspace(int mode, char *selected_filename, size_t max_len)
{
    s_ubw_mode = mode;
    s_ubw_selected_fn = selected_filename;
    s_ubw_maxlen = max_len;
    return ui_browser_workspace_worker();
}
#endif

int ui_browser_open_dialog(char *selected_filename, size_t max_len)
{
    return ui_browser_workspace(BROWSER_MODE_OPEN, selected_filename, max_len);
}

int ui_browser_save_dialog(char *selected_filename, size_t max_len)
{
    return ui_browser_workspace(BROWSER_MODE_SAVE, selected_filename, max_len);
}

int ui_browser_insert_dialog(char *selected_filename, size_t max_len)
{
    return ui_browser_workspace(BROWSER_MODE_INSERT, selected_filename,
                                max_len);
}

int ui_browser_save_block_dialog(char *selected_filename, size_t max_len)
{
    return ui_browser_workspace(BROWSER_MODE_SAVE_BLOCK, selected_filename,
                                max_len);
}

int ui_browser_load_plugin_dialog(char *selected_filename, size_t max_len)
{
    return ui_browser_workspace(BROWSER_MODE_LOAD_PLUGIN, selected_filename,
                                max_len);
}

int ui_browser_compare_dialog(char *selected_filename, size_t max_len)
{
    return ui_browser_workspace(BROWSER_MODE_COMPARE, selected_filename,
                                max_len);
}
