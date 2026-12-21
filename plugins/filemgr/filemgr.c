/*==============================================================================
 * FILEMGR.C: Split-Pane Tree & File Manager Plugin for Linux SE (.so)
 *
 * Adheres strictly to src/include/se_plugin_abi.h (64-bit System V C ABI).
 * Features:
 *   - Responsive 80x24 two-pane (Tree | Files) and >=100-col three-pane
 *     (Tree | Files | Stats) layouts with 1-col divider lock
 *   - POSIX directory tree navigation, subdirectory descent & '..' ascent
 *   - Sort (Name / Ext / Size), fnmatch wildcard Filter, Multi-file Tagging
 *   - Built-in ASCII & 16-Byte Hex Quick Viewer
 *   - Copy, Move, Rename, Delete (single or tagged batch), Log Path
 *   - Direct [E]dit into host SE editor via host->clear_document/insert_line
 *============================================================================*/

#define _POSIX_C_SOURCE 200809L

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fnmatch.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

#include "se_plugin_abi.h"
#include "../ver_gen/ver_linux_filemgr.h"

#define FM_MAX_TREE     256
#define FM_MAX_FILES    1024
#define FM_VIEW_MAX     65536
#define FM_PATH_MAX     1024

typedef struct {
    char label[64];
    char path[FM_PATH_MAX];
    int  depth;
    int  is_current;
} fm_tree_node_t;

typedef struct {
    char     name[256];
    off_t    size_bytes;
    uint32_t size_kb;
    int      is_dir;
    int      is_ro;
    int      tagged;
} fm_file_entry_t;

typedef struct {
    const se_host_api_t *host;
    uint8_t rows;
    uint8_t cols;
    int     is_wide;
    int     tree_w;
    int     file_w;
    int     stat_w;
    int     data_rows;
    int     active_pane;    /* 0 = Tree, 1 = File */
    int     sort_mode;      /* 0 = Name, 1 = Ext, 2 = Size */
    char    cur_dir[FM_PATH_MAX];
    char    filter[64];

    fm_tree_node_t  tree[FM_MAX_TREE];
    int             tree_count;
    int             tree_cur;
    int             tree_top;

    fm_file_entry_t files[FM_MAX_FILES];
    int             file_count;
    int             file_cur;
    int             file_top;

    uint32_t total_kb;
    int      tag_count;
    uint32_t tag_kb;
    int      cur_inv;
    int      col_rem;
    int      ui_ready;
    int      spin_active;
    int      spin_idx;
} fm_state_t;

static int s_sort_mode_cmp = 0;

/*----------------------------------------------------------------------------
 * Terminal & 1-Column Sanitized Output Helpers
 *--------------------------------------------------------------------------*/
static void fm_inv_on(fm_state_t *st)
{
    if (!st->cur_inv) {
        st->host->print_str("\x1b[7m");
        st->cur_inv = 1;
    }
}

static void fm_inv_off(fm_state_t *st)
{
    if (st->cur_inv) {
        st->host->print_str("\x1b[0m");
        st->cur_inv = 0;
    }
}

static void fm_emit_char(fm_state_t *st, char ch)
{
    unsigned char uc = (unsigned char)ch;
    if (st->col_rem <= 0) {
        return;
    }
    if (uc < 0x20 || uc >= 0x7F) {
        ch = (uc == '\t') ? ' ' : '.';
    }
    st->host->putc(ch);
    st->col_rem--;
}

static void fm_emit_str(fm_state_t *st, const char *s)
{
    while (*s && st->col_rem > 0) {
        fm_emit_char(st, *s++);
    }
}

static void fm_pad_spaces(fm_state_t *st)
{
    while (st->col_rem > 0) {
        st->host->putc(' ');
        st->col_rem--;
    }
}

static void fm_emit_dashes(fm_state_t *st, int n)
{
    int i;
    for (i = 0; i < n; i++) {
        st->host->putc('-');
    }
}

/*----------------------------------------------------------------------------
 * XTreeGold-Style Busy Spinner (Row 1 Top-Right Header Bar)
 *--------------------------------------------------------------------------*/
static void fm_spin_start(fm_state_t *st, const char *label)
{
    if (!st->ui_ready || st->cols < 20) {
        return;
    }
    if (st->host->hide_cursor) {
        st->host->hide_cursor();
    }
    st->spin_idx = 0;
    st->spin_active = 1;
    st->host->locate(1, (uint8_t)(st->cols - 11));
    fm_inv_on(st);
    st->host->print_str(label);
    st->host->print_str(" [|]");
    fm_inv_off(st);
    fflush(stdout);
}

static void fm_spin_tick(fm_state_t *st)
{
    static const char frames[4] = { '|', '/', '-', '\\' };
    if (!st->spin_active || st->cols < 20) {
        return;
    }
    st->spin_idx = (st->spin_idx + 1) & 3;
    st->host->locate(1, (uint8_t)(st->cols - 2));
    fm_inv_on(st);
    st->host->putc(frames[st->spin_idx]);
    fm_inv_off(st);
    fflush(stdout);
}

static void fm_spin_stop(fm_state_t *st)
{
    int i;
    if (!st->spin_active || st->cols < 20) {
        return;
    }
    st->spin_active = 0;
    st->host->locate(1, (uint8_t)(st->cols - 11));
    fm_inv_on(st);
    for (i = 0; i < 11; i++) {
        st->host->putc(' ');
    }
    fm_inv_off(st);
    fflush(stdout);
}

static void fm_update_geometry(fm_state_t *st)
{
    uint8_t r = 24, c = 80;
    if (st->host->get_geometry) {
        st->host->get_geometry(&r, &c);
    }
    if (r < 12) r = 24;
    if (c < 60) c = 80;
    st->rows = r;
    st->cols = c;
    st->data_rows = (int)r - 4;
    if (c >= 100) {
        st->is_wide = 1;
        st->tree_w = 24;
        st->stat_w = 28;
        st->file_w = (int)c - st->tree_w - st->stat_w - 2;
    } else {
        st->is_wide = 0;
        st->tree_w = 18;
        st->stat_w = 0;
        st->file_w = (int)c - st->tree_w - 1;
    }
}

static void fm_copy_str(char *dst, size_t cap, const char *src)
{
    size_t n;
    if (!dst || cap == 0) return;
    if (!src) {
        dst[0] = '\0';
        return;
    }
    n = strlen(src);
    if (n >= cap) {
        n = cap - 1;
    }
    memcpy(dst, src, n);
    dst[n] = '\0';
}

static void fm_join_path(char *out, size_t cap, const char *dir,
                         const char *name)
{
    size_t len = strlen(dir);
    if (len > 0 && dir[len - 1] == '/') {
        snprintf(out, cap, "%s%s", dir, name);
    } else {
        snprintf(out, cap, "%s/%s", dir, name);
    }
}

static void fm_parent_dir(char *out, size_t cap, const char *dir)
{
    char tmp[FM_PATH_MAX];
    char *slash;
    strncpy(tmp, dir, sizeof(tmp) - 1);
    tmp[sizeof(tmp) - 1] = '\0';
    size_t len = strlen(tmp);
    while (len > 1 && tmp[len - 1] == '/') {
        tmp[--len] = '\0';
    }
    slash = strrchr(tmp, '/');
    if (!slash || slash == tmp) {
        snprintf(out, cap, "/");
    } else {
        *slash = '\0';
        snprintf(out, cap, "%s", tmp);
    }
}

/*----------------------------------------------------------------------------
 * Sorting, Tree Building & Directory Enumeration
 *--------------------------------------------------------------------------*/
static const char *fm_ext_of(const char *name)
{
    const char *dot = strrchr(name, '.');
    return (dot && dot != name) ? (dot + 1) : "";
}

static int fm_cmp_files(const void *va, const void *vb)
{
    const fm_file_entry_t *a = (const fm_file_entry_t *)va;
    const fm_file_entry_t *b = (const fm_file_entry_t *)vb;
    if (strcmp(a->name, "..") == 0) return -1;
    if (strcmp(b->name, "..") == 0) return 1;
    if (a->is_dir != b->is_dir) {
        return a->is_dir ? -1 : 1;
    }
    if (s_sort_mode_cmp == 1) {
        int c = strcasecmp(fm_ext_of(a->name), fm_ext_of(b->name));
        if (c != 0) return c;
    } else if (s_sort_mode_cmp == 2) {
        if (a->size_bytes != b->size_bytes) {
            return (a->size_bytes > b->size_bytes) ? -1 : 1;
        }
    }
    return strcasecmp(a->name, b->name);
}

static int fm_cmp_tree_names(const void *va, const void *vb)
{
    const fm_tree_node_t *a = (const fm_tree_node_t *)va;
    const fm_tree_node_t *b = (const fm_tree_node_t *)vb;
    return strcasecmp(a->label, b->label);
}

static void fm_recalc_tags(fm_state_t *st)
{
    int i;
    st->tag_count = 0;
    st->tag_kb = 0;
    for (i = 0; i < st->file_count; i++) {
        if (st->files[i].tagged) {
            st->tag_count++;
            st->tag_kb += st->files[i].size_kb;
        }
    }
}

static void fm_build_tree(fm_state_t *st)
{
    DIR *dp;
    struct dirent *de;
    char parent[FM_PATH_MAX];
    const char *base;
    int sub_start;

    st->tree_count = 0;
    st->tree_cur = 0;
    st->tree_top = 0;

    /* Root or parent node if not at "/" */
    if (strcmp(st->cur_dir, "/") != 0) {
        fm_parent_dir(parent, sizeof(parent), st->cur_dir);
        fm_copy_str(st->tree[st->tree_count].label,
                    sizeof(st->tree[0].label), "..");
        fm_copy_str(st->tree[st->tree_count].path, FM_PATH_MAX, parent);
        st->tree[st->tree_count].depth = 0;
        st->tree[st->tree_count].is_current = 0;
        st->tree_count++;
    }

    /* Current directory node */
    base = strrchr(st->cur_dir, '/');
    base = (base && base[1] != '\0') ? (base + 1) : "/";
    fm_copy_str(st->tree[st->tree_count].label,
                sizeof(st->tree[0].label), base);
    fm_copy_str(st->tree[st->tree_count].path, FM_PATH_MAX, st->cur_dir);
    st->tree[st->tree_count].depth = 0;
    st->tree[st->tree_count].is_current = 1;
    st->tree_cur = st->tree_count;
    st->tree_count++;

    /* Immediate subdirectories */
    sub_start = st->tree_count;
    dp = opendir(st->cur_dir);
    if (dp) {
        while ((de = readdir(dp)) != NULL && st->tree_count < FM_MAX_TREE) {
            char full[FM_PATH_MAX];
            struct stat sb;
            if (de->d_name[0] == '.') {
                continue;
            }
            fm_join_path(full, sizeof(full), st->cur_dir, de->d_name);
            if (stat(full, &sb) == 0 && S_ISDIR(sb.st_mode)) {
                fm_copy_str(st->tree[st->tree_count].label,
                            sizeof(st->tree[0].label), de->d_name);
                fm_copy_str(st->tree[st->tree_count].path, FM_PATH_MAX, full);
                st->tree[st->tree_count].depth = 1;
                st->tree[st->tree_count].is_current = 0;
                st->tree_count++;
            }
        }
        closedir(dp);
    }
    if (st->tree_count - sub_start > 1) {
        qsort(&st->tree[sub_start], (size_t)(st->tree_count - sub_start),
              sizeof(fm_tree_node_t), fm_cmp_tree_names);
    }
}

static void fm_scan_dir(fm_state_t *st)
{
    DIR *dp;
    struct dirent *de;
    int scanned = 0;

    fm_spin_start(st, "Scan   ");
    st->file_count = 0;
    st->file_cur = 0;
    st->file_top = 0;
    st->total_kb = 0;
    st->tag_count = 0;
    st->tag_kb = 0;

    if (strcmp(st->cur_dir, "/") != 0) {
        fm_file_entry_t *e = &st->files[st->file_count++];
        memset(e, 0, sizeof(*e));
        strncpy(e->name, "..", sizeof(e->name) - 1);
        e->is_dir = 1;
    }

    dp = opendir(st->cur_dir);
    if (dp) {
        while ((de = readdir(dp)) != NULL && st->file_count < FM_MAX_FILES) {
            char full[FM_PATH_MAX];
            struct stat sb;
            fm_file_entry_t *e;
            int is_dir;
            if (((++scanned) & 7) == 0) {
                fm_spin_tick(st);
            }
            if (strcmp(de->d_name, ".") == 0 ||
                strcmp(de->d_name, "..") == 0) {
                continue;
            }
            fm_join_path(full, sizeof(full), st->cur_dir, de->d_name);
            if (stat(full, &sb) != 0) {
                continue;
            }
            is_dir = S_ISDIR(sb.st_mode) ? 1 : 0;
            if (!is_dir && fnmatch(st->filter, de->d_name, 0) != 0) {
                continue;
            }
            e = &st->files[st->file_count++];
            memset(e, 0, sizeof(*e));
            fm_copy_str(e->name, sizeof(e->name), de->d_name);
            e->is_dir = is_dir;
            e->size_bytes = is_dir ? 0 : sb.st_size;
            e->size_kb = is_dir ? 0
                : (uint32_t)((sb.st_size + 1023) / 1024);
            e->is_ro = (access(full, W_OK) != 0) ? 1 : 0;
            st->total_kb += e->size_kb;
        }
        closedir(dp);
    }

    s_sort_mode_cmp = st->sort_mode;
    if (st->file_count > 1) {
        qsort(st->files, (size_t)st->file_count,
              sizeof(fm_file_entry_t), fm_cmp_files);
    }
    fm_spin_stop(st);
}

static void fm_adjust_scroll(int cur, int *top, int vis)
{
    if (cur < *top) {
        *top = cur;
    } else if (cur >= *top + vis) {
        *top = cur - vis + 1;
    }
    if (*top < 0) *top = 0;
}

/*----------------------------------------------------------------------------
 * Split-Pane Renderer (80x24 Two-Pane & >=100-Col Three-Pane)
 *--------------------------------------------------------------------------*/
static void fm_render_tree_cell(fm_state_t *st, int row)
{
    int idx = st->tree_top + row;
    st->col_rem = st->tree_w;
    if (idx >= st->tree_count) {
        fm_inv_off(st);
        fm_pad_spaces(st);
        return;
    }
    if (idx == st->tree_cur && st->active_pane == 0) {
        fm_inv_on(st);
    }
    fm_emit_char(st, st->tree[idx].is_current ? '>' : ' ');
    if (st->tree[idx].depth > 0) {
        fm_emit_str(st, " +-");
    } else {
        fm_emit_char(st, ' ');
    }
    fm_emit_str(st, st->tree[idx].label);
    fm_pad_spaces(st);
    fm_inv_off(st);
}

static void fm_render_file_cell(fm_state_t *st, int row)
{
    int idx = st->file_top + row;
    char buf[128];
    st->col_rem = st->file_w;
    if (idx >= st->file_count) {
        fm_inv_off(st);
        if (row == 0 && st->file_count == 0) {
            fm_emit_str(st, "  (No matching files)");
        }
        fm_pad_spaces(st);
        return;
    }
    if (idx == st->file_cur && st->active_pane == 1) {
        fm_inv_on(st);
    }
    {
        const fm_file_entry_t *e = &st->files[idx];
        int name_w = st->file_w - 22;
        if (name_w < 14) name_w = 14;
        if (name_w > 40) name_w = 40;
        fm_emit_char(st, ' ');
        fm_emit_char(st, e->tagged ? '*' : ' ');
        fm_emit_char(st, ' ');
        if (e->is_dir) {
            snprintf(buf, sizeof(buf), "%-*.*s  <DIR>",
                     name_w, name_w, e->name);
        } else {
            snprintf(buf, sizeof(buf), "%-*.*s %6u KB  %s",
                     name_w, name_w, e->name,
                     (unsigned)e->size_kb,
                     e->is_ro ? "R/O" : "R/W");
        }
        fm_emit_str(st, buf);
    }
    fm_pad_spaces(st);
    fm_inv_off(st);
}

static void fm_render_stat_cell(fm_state_t *st, int row)
{
    char buf[64];
    st->col_rem = st->stat_w;
    switch (row) {
    case 0:
        snprintf(buf, sizeof(buf), " DIR   : %.18s", st->cur_dir);
        fm_emit_str(st, buf);
        break;
    case 1:
        snprintf(buf, sizeof(buf), " MASK  : %.18s", st->filter);
        fm_emit_str(st, buf);
        break;
    case 2:
    case 5:
    case 8:
        fm_emit_dashes(st, st->stat_w);
        return;
    case 3:
        snprintf(buf, sizeof(buf), " FILES : %d", st->file_count);
        fm_emit_str(st, buf);
        break;
    case 4:
        snprintf(buf, sizeof(buf), " TOTAL : %u KB", (unsigned)st->total_kb);
        fm_emit_str(st, buf);
        break;
    case 6:
        snprintf(buf, sizeof(buf), " TAGGED: %d", st->tag_count);
        fm_emit_str(st, buf);
        break;
    case 7:
        snprintf(buf, sizeof(buf), " TAG KB: %u KB", (unsigned)st->tag_kb);
        fm_emit_str(st, buf);
        break;
    case 9:
        fm_emit_str(st, " [E] Open in SE Editor");
        break;
    case 10:
        fm_emit_str(st, " [V] ASCII/Hex View");
        break;
    default:
        break;
    }
    fm_pad_spaces(st);
}

static void fm_render_all(fm_state_t *st)
{
    char buf[192];
    const char *sort_s = (st->sort_mode == 0) ? "Name" :
                         (st->sort_mode == 1) ? "Ext " : "Size";
    int r;

    fm_inv_off(st);

    /* Row 1: Header Bar */
    st->host->locate(1, 1);
    fm_inv_on(st);
    st->col_rem = st->cols;
    snprintf(buf, sizeof(buf),
             " [FILEMGR] %.32s  Mask:%s  Sort:%s  Pane:%s",
             st->cur_dir, st->filter, sort_s,
             st->active_pane == 0 ? "Tree" : "File");
    fm_emit_str(st, buf);
    fm_pad_spaces(st);
    fm_inv_off(st);

    /* Row 2: Horizontal Separator */
    st->host->locate(2, 1);
    fm_emit_dashes(st, st->tree_w);
    st->host->putc('+');
    fm_emit_dashes(st, st->file_w);
    if (st->is_wide) {
        st->host->putc('+');
        fm_emit_dashes(st, st->stat_w);
    }

    /* Data Rows */
    for (r = 0; r < st->data_rows; r++) {
        st->host->locate((uint8_t)(r + 3), 1);
        fm_render_tree_cell(st, r);
        fm_inv_off(st);
        st->host->putc('|');
        fm_render_file_cell(st, r);
        if (st->is_wide) {
            fm_inv_off(st);
            st->host->putc('|');
            fm_render_stat_cell(st, r);
        }
    }

    /* Command Bar */
    fm_inv_off(st);
    st->host->locate((uint8_t)(st->rows - 1), 1);
    st->col_rem = st->cols;
    if (st->is_wide) {
        fm_emit_str(st,
            " [E]dit [V]iew [T]ag [^T]All [^U]None [C]opy [M]ove "
            "[R]en [D]el [F]ilt [S]ort [L]og [TAB]=Pane [^K]=Help [Q]=Exit");
    } else {
        fm_emit_str(st,
            "[E]dit [V]iew [T]ag [C]py [M]ov [R]en [D]el "
            "[F]lt [S]rt [L]og [TAB] [^K] [Q]");
    }
    fm_pad_spaces(st);

    /* Status Bar */
    st->host->locate(st->rows, 1);
    fm_inv_on(st);
    st->col_rem = st->cols;
    if (st->is_wide) {
        int lpad = ((int)st->cols - 80) / 2;
        int i;
        for (i = 0; i < lpad; i++) {
            fm_emit_char(st, ' ');
        }
    }
    snprintf(buf, sizeof(buf),
             " | filemgr.so     | %3ux%-2u | POSIX | ^K: Keys        "
             "| Files:%d Tag:%d | ",
             (unsigned)st->cols, (unsigned)st->rows,
             st->file_count, st->tag_count);
    fm_emit_str(st, buf);
    fm_pad_spaces(st);
    fm_inv_off(st);
    st->ui_ready = 1;
    st->spin_active = 0;
}

/*----------------------------------------------------------------------------
 * Centered Tier 2 Line Input Modal
 *--------------------------------------------------------------------------*/
static int fm_prompt_line(fm_state_t *st, const char *prompt,
                          char *out, size_t max_len)
{
    int box_w = 50;
    int col = ((int)st->cols - box_w) / 2 + 1;
    int row = ((int)st->rows - 7) / 2 + 1;
    size_t len = 0;
    int i;
    char border[52];

    out[0] = '\0';
    border[0] = '+';
    for (i = 1; i < 49; i++) border[i] = '-';
    border[49] = '+';
    border[50] = '\0';

    st->host->show_cursor();
    while (1) {
        int k;
        fm_inv_off(st);
        st->host->locate((uint8_t)row, (uint8_t)col);
        st->host->print_str(border);

        st->host->locate((uint8_t)(row + 1), (uint8_t)col);
        st->host->putc('|');
        st->col_rem = 48;
        fm_emit_char(st, ' ');
        fm_emit_str(st, prompt);
        fm_pad_spaces(st);
        st->host->putc('|');

        st->host->locate((uint8_t)(row + 2), (uint8_t)col);
        st->host->putc('|');
        st->col_rem = 48;
        fm_pad_spaces(st);
        st->host->putc('|');

        st->host->locate((uint8_t)(row + 3), (uint8_t)col);
        st->host->putc('|');
        st->host->print_str("  [");
        st->col_rem = 42;
        fm_emit_str(st, out);
        fm_pad_spaces(st);
        st->host->print_str("]  |");

        st->host->locate((uint8_t)(row + 4), (uint8_t)col);
        st->host->putc('|');
        st->col_rem = 48;
        fm_pad_spaces(st);
        st->host->putc('|');

        st->host->locate((uint8_t)(row + 5), (uint8_t)col);
        st->host->putc('|');
        st->col_rem = 48;
        fm_emit_str(st, "  [Enter]=Confirm   [ESC]=Cancel");
        fm_pad_spaces(st);
        st->host->putc('|');

        st->host->locate((uint8_t)(row + 6), (uint8_t)col);
        st->host->print_str(border);

        st->host->locate((uint8_t)(row + 3),
                         (uint8_t)(col + 4 + (int)(len > 42 ? 42 : len)));

        k = st->host->get_key();
        if (k == 27) {
            st->host->hide_cursor();
            return 0;
        }
        if (k == '\r' || k == '\n') {
            st->host->hide_cursor();
            return 1;
        }
        if (k == 8 || k == 127) {
            if (len > 0) {
                out[--len] = '\0';
            }
        } else if (k >= 0x20 && k < 0x7F && len + 1 < max_len) {
            out[len++] = (char)k;
            out[len] = '\0';
        }
    }
}

/*----------------------------------------------------------------------------
 * ASCII & 16-Byte Hex Quick Viewer
 *--------------------------------------------------------------------------*/
static void fm_view_file(fm_state_t *st)
{
    char full[FM_PATH_MAX];
    unsigned char *buf;
    FILE *fp;
    size_t total;
    size_t off = 0;
    int hex_mode = 0;

    if (st->file_count <= 0 || st->files[st->file_cur].is_dir) {
        return;
    }
    fm_join_path(full, sizeof(full), st->cur_dir,
                 st->files[st->file_cur].name);
    fp = fopen(full, "rb");
    if (!fp) {
        return;
    }
    buf = (unsigned char *)malloc(FM_VIEW_MAX);
    if (!buf) {
        fclose(fp);
        return;
    }
    total = fread(buf, 1, FM_VIEW_MAX, fp);
    fclose(fp);

    while (1) {
        int r, k;
        size_t pos = off;
        char line[128];

        fm_inv_off(st);
        st->host->locate(1, 1);
        fm_inv_on(st);
        st->col_rem = st->cols;
        snprintf(line, sizeof(line),
                 " [FILEMGR VIEW] %s  Mode: %s",
                 st->files[st->file_cur].name,
                 hex_mode ? "HEX   ([H]=ASC [Space]=Next [Q]=Back)"
                          : "ASCII ([H]=Hex [Space]=Next [Q]=Back)");
        fm_emit_str(st, line);
        fm_pad_spaces(st);
        fm_inv_off(st);

        for (r = 0; r < (int)st->rows - 2; r++) {
            st->host->locate((uint8_t)(r + 2), 1);
            st->col_rem = st->cols;
            if (!hex_mode) {
                while (pos < total && buf[pos] != '\n') {
                    unsigned char ch = buf[pos++];
                    if (ch != '\r') {
                        fm_emit_char(st, (char)ch);
                    }
                }
                if (pos < total && buf[pos] == '\n') {
                    pos++;
                }
            } else if (pos < total) {
                int i;
                snprintf(line, sizeof(line), "%04X: ", (unsigned)pos);
                fm_emit_str(st, line);
                for (i = 0; i < 16; i++) {
                    if (pos + (size_t)i < total) {
                        snprintf(line, sizeof(line), "%02X ",
                                 (unsigned)buf[pos + (size_t)i]);
                        fm_emit_str(st, line);
                    } else {
                        fm_emit_str(st, "   ");
                    }
                }
                fm_emit_char(st, '|');
                for (i = 0; i < 16 && pos + (size_t)i < total; i++) {
                    fm_emit_char(st, (char)buf[pos + (size_t)i]);
                }
                fm_emit_char(st, '|');
                pos += 16;
            }
            fm_pad_spaces(st);
        }

        st->host->locate(st->rows, 1);
        fm_inv_on(st);
        st->col_rem = st->cols;
        fm_emit_str(st,
            " | FILEMGR VIEWER | [H]=Toggle Hex/ASCII "
            "[Up/Down/Space]=Scroll [Q/ESC]=Return | ");
        fm_pad_spaces(st);
        fm_inv_off(st);

        k = st->host->get_key();
        if (k == 27) {
            if (st->host->check_key && st->host->check_key()) {
                int k2 = st->host->get_key();
                if (k2 == '[') {
                    int k3 = st->host->get_key();
                    if (k3 == 'A' && off >= 16) off -= 16;
                    else if (k3 == 'B' && off + 16 < total) off += 16;
                    continue;
                }
            }
            break;
        }
        if (k == 'q' || k == 'Q') {
            break;
        } else if (k == 'h' || k == 'H') {
            hex_mode = !hex_mode;
            off = 0;
        } else if (k == ' ' && off + 256 < total) {
            off += 256;
        } else if ((k == 'j' || k == 'J') && off + 16 < total) {
            off += 16;
        } else if ((k == 'k' || k == 'K') && off >= 16) {
            off -= 16;
        }
    }

    free(buf);
}

/*----------------------------------------------------------------------------
 * File Operations (Copy, Move, Rename, Delete, Direct Edit)
 *--------------------------------------------------------------------------*/
static int fm_copy_one(fm_state_t *st, const char *src_path,
                       const char *dst_path)
{
    FILE *in, *out;
    unsigned char buf[4096];
    size_t n;
    int chunks = 0;

    if (strcmp(src_path, dst_path) == 0) {
        return -1;
    }
    in = fopen(src_path, "rb");
    if (!in) return -1;
    out = fopen(dst_path, "wb");
    if (!out) {
        fclose(in);
        return -1;
    }
    while ((n = fread(buf, 1, sizeof(buf), in)) > 0) {
        if (fwrite(buf, 1, n, out) != n) {
            fclose(in);
            fclose(out);
            return -1;
        }
        if (((++chunks) & 15) == 0) {
            fm_spin_tick(st);
        }
    }
    fm_spin_tick(st);
    fclose(in);
    fclose(out);
    return 0;
}

static void fm_do_copy_or_move(fm_state_t *st, int is_move)
{
    char target[256];
    char src[FM_PATH_MAX];
    char dst[FM_PATH_MAX];

    if (st->file_count <= 0 || st->files[st->file_cur].is_dir) {
        return;
    }
    if (!fm_prompt_line(st,
            is_move ? "Move To (filename or path):"
                    : "Copy To (filename or path):",
            target, sizeof(target)) || target[0] == '\0') {
        return;
    }
    fm_join_path(src, sizeof(src), st->cur_dir, st->files[st->file_cur].name);
    if (target[0] == '/') {
        snprintf(dst, sizeof(dst), "%s", target);
    } else {
        fm_join_path(dst, sizeof(dst), st->cur_dir, target);
    }
    fm_spin_start(st, is_move ? "Moving " : "Copying");
    if (is_move) {
        if (rename(src, dst) != 0) {
            if (fm_copy_one(st, src, dst) == 0) {
                unlink(src);
            }
        } else {
            fm_spin_tick(st);
        }
    } else {
        fm_copy_one(st, src, dst);
    }
    fm_spin_stop(st);
    fm_scan_dir(st);
}

static void fm_do_rename(fm_state_t *st)
{
    char target[256];
    char src[FM_PATH_MAX];
    char dst[FM_PATH_MAX];

    if (st->file_count <= 0 ||
        strcmp(st->files[st->file_cur].name, "..") == 0) {
        return;
    }
    if (!fm_prompt_line(st, "Rename To:", target, sizeof(target)) ||
        target[0] == '\0') {
        return;
    }
    fm_join_path(src, sizeof(src), st->cur_dir, st->files[st->file_cur].name);
    fm_join_path(dst, sizeof(dst), st->cur_dir, target);
    fm_spin_start(st, "Rename ");
    rename(src, dst);
    fm_spin_tick(st);
    fm_spin_stop(st);
    fm_build_tree(st);
    fm_scan_dir(st);
}

static void fm_do_delete(fm_state_t *st)
{
    int i;
    char full[FM_PATH_MAX];

    if (st->file_count <= 0) {
        return;
    }
    if (!st->host->modal_confirm("Confirm File Deletion",
            "Delete selected / tagged file(s)?", "[Y]es", "[N]o")) {
        return;
    }
    fm_spin_start(st, "Delete ");
    if (st->tag_count > 0) {
        for (i = 0; i < st->file_count; i++) {
            if (st->files[i].tagged && !st->files[i].is_dir) {
                fm_join_path(full, sizeof(full), st->cur_dir,
                             st->files[i].name);
                unlink(full);
                fm_spin_tick(st);
            }
        }
    } else if (!st->files[st->file_cur].is_dir) {
        fm_join_path(full, sizeof(full), st->cur_dir,
                     st->files[st->file_cur].name);
        unlink(full);
        fm_spin_tick(st);
    }
    fm_spin_stop(st);
    fm_scan_dir(st);
}

static int fm_do_edit(fm_state_t *st)
{
    char full[FM_PATH_MAX];
    char line[1024];
    char msg[128];
    FILE *fp;
    uint16_t row = 0;

    if (st->file_count <= 0 || st->files[st->file_cur].is_dir) {
        return 0;
    }
    if (st->host->doc_modified && *st->host->doc_modified) {
        if (!st->host->modal_confirm("Unsaved Changes",
                "Discard unsaved edits and open file?", "[Y]es", "[N]o")) {
            return 0;
        }
    }
    fm_join_path(full, sizeof(full), st->cur_dir,
                 st->files[st->file_cur].name);
    fp = fopen(full, "r");
    if (!fp) {
        return 0;
    }
    st->host->clear_document();
    while (fgets(line, sizeof(line), fp) != NULL && row < 16380) {
        size_t len = strlen(line);
        while (len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r')) {
            line[--len] = '\0';
        }
        st->host->insert_line(row++, line);
    }
    fclose(fp);
    if (st->host->doc_modified) {
        *st->host->doc_modified = 0;
    }
    if (st->host->set_cursor) {
        st->host->set_cursor(0, 0);
    }
    snprintf(msg, sizeof(msg), "Opened %.48s via FILEMGR",
             st->files[st->file_cur].name);
    st->host->set_status_msg(msg);
    return 1;
}

/*----------------------------------------------------------------------------
 * Plugin Entry Points
 *--------------------------------------------------------------------------*/
static void fm_show_help(fm_state_t *st)
{
    static const char *const lines_80[] = {
        " NAVIGATION & PANES",
        "  Up / Down or K / J     Move highlight up or down in active pane",
        "  TAB / Left / Right     Switch focus between Tree and File pane",
        "  Enter                  Tree: switch dir; File: open dir or view",
        " DIRECTORY & VOLUME LOGGING (Press L)",
        "  L  Change Directory    Prompt for directory path (e.g. /tmp, ..)",
        "                         Resolves realpath and refreshes tree/files",
        " FILE ACTIONS & VIEWING",
        "  E  Edit in SE          Open highlighted file directly in SE editor",
        "  V  View File           Full-screen viewer (H=Hex/ASCII Q/ESC=Exit)",
        "  C  Copy  /  M  Move    Copy or Move selected/tagged file(s) to dir",
        "  R  Rename  /  D  Del   Rename highlighted file; Delete w/ confirm",
        " BATCH TAGGING, FILTERING & SORTING",
        "  T or Space             Toggle tag (*) on file and move down",
        "  Ctrl+T  /  Ctrl+U      Tag all files  /  Untag all files in pane",
        "  F  Filter Mask         Filter files by glob (e.g. *.c, *.h, *)",
        "  S  Cycle Sort Order    Cycle sort: Name -> Extension -> Size",
        " HELP & EXIT",
        "  Ctrl+K                 Display this full-screen keyboard reference",
        "  Q, ESC, or Ctrl+C      Exit FILEMGR.SO and return cleanly to SE",
        NULL
    };
    static const char *const lines_120[] = {
        "",
        " NAVIGATION & PANE FOCUS",
        "  Up / Down  (or K / J)     Move selection bar up or down within "
        "the active pane",
        "  TAB                       Toggle focus between the Directory "
        "Tree pane and the File List pane",
        "  Left / Right Arrows       Move focus directly to Tree pane "
        "(Left) or File List pane (Right)",
        "  Enter                     In Tree: enter highlighted directory; "
        "in File Pane: enter dir or open viewer",
        "",
        " CHANGING DIRECTORIES  (Press L)",
        "  L  Change Directory       Opens a prompt to jump directly to "
        "any POSIX directory path:",
        "     Examples:              /etc   ..   ../docs   ./plugins   "
        "/home/user/projects",
        "                            Resolves symlinks/relative paths and "
        "rebuilds both Tree and File panes",
        "",
        " FILE VIEWING, EDITING & MANAGEMENT",
        "  E  Edit in SE             Load the highlighted file directly "
        "into the SE editor buffer (warns if dirty)",
        "  V  View File              Open built-in full-screen viewer "
        "(H toggles Hex/ASCII, Up/Down/Space, Q/ESC)",
        "  C  Copy File(s)           Prompt for destination directory and "
        "copy highlighted file or all tagged files",
        "  M  Move File(s)           Prompt for destination directory and "
        "move highlighted file or all tagged files",
        "  R  Rename File            Prompt for a new filename in the "
        "current directory for the highlighted file",
        "  D  Delete File(s)         Delete highlighted file or all tagged "
        "files (always prompts Y/N confirmation)",
        "",
        " BATCH TAGGING, FILTERING & SORTING",
        "  T  or  Space              Toggle tag marker (*) on highlighted "
        "file and advance cursor to next entry",
        "  Ctrl+T  /  Ctrl+U         Tag all non-directory files  /  Untag "
        "all files in the current directory",
        "  F  Filter Wildcard        Filter displayed files by glob mask "
        "(e.g. *.c, *.asm, *.md, or * for all)",
        "  S  Cycle Sort Order       Cycle file sort order: Name "
        "(ascending) -> Extension -> Size (largest first)",
        "",
        " HELP & EXIT",
        "  Ctrl+K                    Display this full-screen keyboard "
        "reference and usage guide",
        "  Q,  ESC,  or  Ctrl+C      Exit FILEMGR.SO and return cleanly "
        "to the SE editor",
        NULL
    };
    const char *const *lines;
    const char *hdr;
    int wide = (st->cols >= 100 && st->rows >= 40);
    int r, i, body_rows, n_lines = 0;
    int k;

    lines = wide ? lines_120 : lines_80;
    hdr = wide
        ? " FILEMGR.SO - Full Keyboard Reference & Usage Guide "
          "(120x40+ Wide Mode)"
        : " FILEMGR.SO - Keyboard Reference & Usage Guide (80x24)";
    while (lines[n_lines] != NULL) {
        n_lines++;
    }

    fm_inv_off(st);
    st->host->locate(1, 1);
    fm_inv_on(st);
    st->col_rem = st->cols;
    fm_emit_str(st, hdr);
    fm_pad_spaces(st);
    fm_inv_off(st);

    st->host->locate(2, 1);
    for (i = 0; i < st->cols; i++) {
        st->host->putc('=');
    }

    body_rows = (int)st->rows - 4;
    for (r = 0; r < body_rows; r++) {
        st->host->locate((uint8_t)(r + 3), 1);
        st->col_rem = st->cols;
        if (r < n_lines) {
            fm_emit_str(st, lines[r]);
        }
        fm_pad_spaces(st);
    }

    st->host->locate((uint8_t)(st->rows - 1), 1);
    for (i = 0; i < st->cols; i++) {
        st->host->putc('=');
    }

    st->host->locate(st->rows, 1);
    fm_inv_on(st);
    st->col_rem = st->cols;
    fm_emit_str(st, " Press any key (or ESC / Q) to return to File Manager");
    fm_pad_spaces(st);
    fm_inv_off(st);

    k = st->host->get_key();
    if (k == 27 && st->host->check_key) {
        for (i = 0; i < 16 && st->host->check_key(); i++) {
            int seq = st->host->get_key();
            if (seq >= 0x40 && seq < 0x7F && i > 0) {
                break;
            }
        }
    }
}

static int filemgr_about(const se_host_api_t *host, void *arg)
{
    (void)arg;
    if (!host || !host->modal_alert) {
        return SE_PLUGIN_ERR;
    }
    host->modal_alert(
        "FILEMGR.SO v" SE_LNX_PLUG_VER_FILEMGR_STR " - Split-Pane File Manager",
        "POSIX Tree/File Manager, Tagging & Hex Viewer.",
        "Supports 80x24 & 120x40+, Direct Edit in SE.");
    return SE_PLUGIN_OK;
}

static int filemgr_execute(const se_host_api_t *host, void *arg)
{
    fm_state_t *st;
    int ret = SE_PLUGIN_OK;
    char tmp[FM_PATH_MAX];

    (void)arg;
    if (!host || !host->putc || !host->get_key || !host->locate) {
        return SE_PLUGIN_ERR;
    }
    st = (fm_state_t *)calloc(1, sizeof(fm_state_t));
    if (!st) {
        return SE_PLUGIN_ERR;
    }
    st->host = host;
    st->active_pane = 1;
    strncpy(st->filter, "*", sizeof(st->filter) - 1);
    if (!getcwd(st->cur_dir, sizeof(st->cur_dir))) {
        strncpy(st->cur_dir, "/", sizeof(st->cur_dir) - 1);
    }

    fm_update_geometry(st);
    fm_build_tree(st);
    fm_scan_dir(st);
    host->hide_cursor();

    while (1) {
        int k;
        fm_update_geometry(st);
        fm_render_all(st);
        k = host->get_key();

        if (k == 27) {
            if (host->check_key && host->check_key()) {
                int k2 = host->get_key();
                if (k2 == '[') {
                    int k3 = host->get_key();
                    if (k3 == 'A') k = 'k';
                    else if (k3 == 'B') k = 'j';
                    else if (k3 == 'C') { st->active_pane = 1; continue; }
                    else if (k3 == 'D') { st->active_pane = 0; continue; }
                    else continue;
                } else {
                    break;
                }
            } else {
                break;
            }
        }

        if (k == 'q' || k == 'Q' || k == 3) {
            break;
        } else if (k == '\t') {
            st->active_pane = !st->active_pane;
        } else if (k == 11) {
            fm_show_help(st);
        } else if (k == 'j' || k == 'J') {
            if (st->active_pane == 0 && st->tree_cur + 1 < st->tree_count) {
                st->tree_cur++;
                fm_adjust_scroll(st->tree_cur, &st->tree_top, st->data_rows);
            } else if (st->active_pane == 1 &&
                       st->file_cur + 1 < st->file_count) {
                st->file_cur++;
                fm_adjust_scroll(st->file_cur, &st->file_top, st->data_rows);
            }
        } else if (k == 'k' || k == 'K') {
            if (st->active_pane == 0 && st->tree_cur > 0) {
                st->tree_cur--;
                fm_adjust_scroll(st->tree_cur, &st->tree_top, st->data_rows);
            } else if (st->active_pane == 1 && st->file_cur > 0) {
                st->file_cur--;
                fm_adjust_scroll(st->file_cur, &st->file_top, st->data_rows);
            }
        } else if (k == '\r' || k == '\n') {
            if (st->active_pane == 0 && st->tree_count > 0) {
                strncpy(st->cur_dir, st->tree[st->tree_cur].path,
                        sizeof(st->cur_dir) - 1);
                st->cur_dir[sizeof(st->cur_dir) - 1] = '\0';
                fm_build_tree(st);
                fm_scan_dir(st);
                st->active_pane = 1;
            } else if (st->active_pane == 1 && st->file_count > 0) {
                if (st->files[st->file_cur].is_dir) {
                    if (strcmp(st->files[st->file_cur].name, "..") == 0) {
                        fm_parent_dir(tmp, sizeof(tmp), st->cur_dir);
                    } else {
                        fm_join_path(tmp, sizeof(tmp), st->cur_dir,
                                     st->files[st->file_cur].name);
                    }
                    strncpy(st->cur_dir, tmp, sizeof(st->cur_dir) - 1);
                    st->cur_dir[sizeof(st->cur_dir) - 1] = '\0';
                    fm_build_tree(st);
                    fm_scan_dir(st);
                } else {
                    fm_view_file(st);
                }
            }
        } else if (k == 't' || k == 'T' || k == ' ') {
            if (st->file_count > 0 && !st->files[st->file_cur].is_dir) {
                st->files[st->file_cur].tagged =
                    !st->files[st->file_cur].tagged;
                fm_recalc_tags(st);
                if (st->file_cur + 1 < st->file_count) {
                    st->file_cur++;
                    fm_adjust_scroll(st->file_cur, &st->file_top,
                                     st->data_rows);
                }
            }
        } else if (k == 20) {
            int i;
            for (i = 0; i < st->file_count; i++) {
                if (!st->files[i].is_dir) st->files[i].tagged = 1;
            }
            fm_recalc_tags(st);
        } else if (k == 21) {
            int i;
            for (i = 0; i < st->file_count; i++) st->files[i].tagged = 0;
            fm_recalc_tags(st);
        } else if (k == 's' || k == 'S') {
            st->sort_mode = (st->sort_mode + 1) % 3;
            s_sort_mode_cmp = st->sort_mode;
            if (st->file_count > 1) {
                qsort(st->files, (size_t)st->file_count,
                      sizeof(fm_file_entry_t), fm_cmp_files);
            }
        } else if (k == 'f' || k == 'F') {
            if (fm_prompt_line(st, "Filter Mask (e.g. *.c, *):",
                               tmp, sizeof(st->filter))) {
                fm_copy_str(st->filter, sizeof(st->filter),
                            tmp[0] ? tmp : "*");
                fm_scan_dir(st);
            }
        } else if (k == 'l' || k == 'L') {
            if (fm_prompt_line(st, "Change Directory Path:",
                               tmp, sizeof(tmp)) && tmp[0]) {
                char resolved[PATH_MAX];
                if (realpath(tmp, resolved) != NULL) {
                    struct stat sb;
                    if (stat(resolved, &sb) == 0 && S_ISDIR(sb.st_mode)) {
                        fm_copy_str(st->cur_dir, sizeof(st->cur_dir),
                                    resolved);
                        fm_build_tree(st);
                        fm_scan_dir(st);
                    }
                }
            }
        } else if (k == 'v' || k == 'V') {
            fm_view_file(st);
        } else if (k == 'c' || k == 'C') {
            fm_do_copy_or_move(st, 0);
        } else if (k == 'm' || k == 'M') {
            fm_do_copy_or_move(st, 1);
        } else if (k == 'r' || k == 'R') {
            fm_do_rename(st);
        } else if (k == 'd' || k == 'D') {
            fm_do_delete(st);
        } else if (k == 'e' || k == 'E') {
            if (fm_do_edit(st)) {
                ret = SE_PLUGIN_DOC_MOD;
                break;
            }
        }
    }

    host->show_cursor();
    free(st);
    return ret;
}

static const se_plugin_desc_t s_filemgr_desc = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_DOC_MUTATE | SE_CAP_MODAL_UI | SE_CAP_HAS_ABOUT,
    "FILEMGR",
    "Split-Pane Tree & File Manager",
    filemgr_execute,
    filemgr_about,
    NULL,
    NULL
};

const se_plugin_desc_t *se_plugin_get_descriptor(void)
{
    return &s_filemgr_desc;
}

SE_PLUGIN_DECLARE_VERSION_META(SE_LNX_PLUG_VER_FILEMGR_STR,
                               SE_LNX_PLUG_VER_FILEMGR_META)
