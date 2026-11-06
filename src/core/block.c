/*==============================================================================
 * BLOCK.C: Core Subsystem - Block Highlighting, Clipboard & Manipulation
 *
 * Purpose:
 *   Implements block selection state machine (Off -> Selecting -> Solidified),
 *   boundary normalization, copy/move/delete primitives, and menu popup.
 *   C semantic equivalent to src/core/block.asm.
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
#include "../include/ui.h"
#include "../include/ui_modal.h"
#include "../include/ui_browser.h"
#include "../include/file_io.h"
#include "../include/hal.h"

/* Global Block State Variables */
uint8_t  g_block_mode = BLOCK_MODE_OFF;
uint16_t g_block_anchor_row = 0;
uint16_t g_block_anchor_col = 0;
uint16_t g_block_active_row = 0;
uint16_t g_block_active_col = 0;
uint16_t g_norm_start_row = 0;
uint16_t g_norm_start_col = 0;
uint16_t g_norm_end_row = 0;
uint16_t g_norm_end_col = 0;

void start_new_block_at_cursor(void)
{
    g_block_mode = BLOCK_MODE_SELECTING;
    g_block_anchor_row = g_cur_doc_row;
    g_block_anchor_col = g_cur_col;
    g_block_active_row = g_cur_doc_row;
    g_block_active_col = g_cur_col;
    normalize_block_bounds();
    g_need_screen_render = 1;
}

void cancel_block(void)
{
    g_block_mode = BLOCK_MODE_OFF;
    g_need_screen_render = 1;
}

void solidify_block(void)
{
    if (g_block_mode == BLOCK_MODE_SELECTING) {
        normalize_block_bounds();
        g_block_anchor_row = g_norm_start_row;
        g_block_anchor_col = g_norm_start_col;
        g_block_active_row = g_norm_end_row;
        g_block_active_col = g_norm_end_col;
        g_block_mode = BLOCK_MODE_SOLIDIFIED;
        g_need_screen_render = 1;
    }
}

void toggle_block_mode(void)
{
    if (g_block_mode != BLOCK_MODE_OFF) {
        cancel_block();
    } else {
        start_new_block_at_cursor();
    }
    g_need_status_render = 1;
}

void normalize_block_bounds(void)
{
    if (g_block_mode == BLOCK_MODE_SELECTING) {
        g_block_active_row = g_cur_doc_row;
        g_block_active_col = g_cur_col;
    }
    if (g_block_anchor_row < g_block_active_row) {
        g_norm_start_row = g_block_anchor_row;
        g_norm_start_col = g_block_anchor_col;
        g_norm_end_row = g_block_active_row;
        g_norm_end_col = g_block_active_col;
    } else if (g_block_anchor_row > g_block_active_row) {
        g_norm_start_row = g_block_active_row;
        g_norm_start_col = g_block_active_col + 1;
        g_norm_end_row = g_block_anchor_row;
        g_norm_end_col = g_block_anchor_col + 1;
    } else {
        g_norm_start_row = g_block_anchor_row;
        g_norm_end_row = g_block_anchor_row;
        if (g_block_anchor_col <= g_block_active_col) {
            g_norm_start_col = g_block_anchor_col;
            g_norm_end_col = g_block_active_col;
        } else {
            g_norm_start_col = g_block_active_col + 1;
            g_norm_end_col = g_block_anchor_col + 1;
        }
    }
}

void update_block_selection(void)
{
    if (g_block_mode == BLOCK_MODE_SELECTING) {
        g_block_active_row = g_cur_doc_row;
        g_block_active_col = g_cur_col;
        normalize_block_bounds();
        g_need_screen_render = 1;
        g_need_status_render = 1;
    }
}

int check_cursor_in_block(uint16_t row, uint16_t col)
{
    if (g_block_mode == BLOCK_MODE_OFF) {
        return 0;
    }
    normalize_block_bounds();
    if (row < g_norm_start_row || row > g_norm_end_row) {
        return 0;
    }
    if (g_norm_start_row == g_norm_end_row) {
        return (col >= g_norm_start_col && col < g_norm_end_col);
    }
    if (row == g_norm_start_row) {
        return (col >= g_norm_start_col);
    }
    if (row == g_norm_end_row) {
        return (col < g_norm_end_col);
    }
    return 1;
}

#ifndef __CPM__
int get_line_block_range(uint16_t row, uint16_t *start_col, uint16_t *end_col)
{
    if (g_block_mode == BLOCK_MODE_OFF || !start_col || !end_col) {
        return 0;
    }
    normalize_block_bounds();
    if (row < g_norm_start_row || row > g_norm_end_row) {
        return 0;
    }
    if (g_norm_start_row == g_norm_end_row) {
        *start_col = g_norm_start_col;
        *end_col = g_norm_end_col;
        return 1;
    }
    if (row == g_norm_start_row) {
        *start_col = g_norm_start_col;
        *end_col = 0xFFFF;
        return 1;
    }
    if (row == g_norm_end_row) {
        *start_col = 0;
        *end_col = g_norm_end_col;
        return 1;
    }
    *start_col = 0;
    *end_col = 0xFFFF;
    return 1;
}
#endif

#ifdef __CPM__
static uint16_t s_blk_orow, s_blk_ocol, s_blk_lines_add, s_blk_i, s_blk_len;
static uint16_t s_blk_row, s_blk_cstart, s_blk_cend, s_blk_span;
static uint16_t s_blk_md_row, s_blk_md_col, s_blk_ss_row, s_blk_ss_col;
static uint16_t s_blk_se_row, s_blk_se_col;
static uint8_t  s_blk_dest_before;

int do_copy_block(void)
{
    if (g_block_mode == BLOCK_MODE_OFF) {
        return -1;
    }
    if (g_block_mode == BLOCK_MODE_SELECTING) {
        solidify_block();
    }
    normalize_block_bounds();

    /* If cursor is inside block: ignore copy! */
    if (check_cursor_in_block(g_cur_doc_row, g_cur_col)) {
        return 0;
    }

    s_blk_len = 0;
    s_blk_lines_add = 0;
    commit_active_line();

    for (s_blk_row = g_norm_start_row; s_blk_row <= g_norm_end_row;
         s_blk_row++) {
        s_blk_cend = fetch_line_to_buffer(s_blk_row, g_active_line_buf,
                                          MAX_ACTIVE_PAYLOAD);
        s_blk_cstart = 0;

        if (s_blk_row == g_norm_start_row) {
            s_blk_cstart = g_norm_start_col;
            if (s_blk_cstart > s_blk_cend) s_blk_cstart = s_blk_cend;
        }
        if (s_blk_row == g_norm_end_row) {
            if (g_norm_end_col < s_blk_cend) s_blk_cend = g_norm_end_col;
        }

        if (s_blk_cend > s_blk_cstart) {
            s_blk_span = s_blk_cend - s_blk_cstart;
            if (s_blk_len + s_blk_span + 2 < sizeof(g_scratch_line_buf)) {
                memcpy(g_scratch_line_buf + s_blk_len,
                       g_active_line_buf + s_blk_cstart, s_blk_span);
                s_blk_len += s_blk_span;
            }
        }
        if (s_blk_row < g_norm_end_row &&
            s_blk_len + 1 < sizeof(g_scratch_line_buf)) {
            g_scratch_line_buf[s_blk_len++] = '\n';
        }
    }
    g_scratch_line_buf[s_blk_len] = '\0';

    if (s_blk_len == 0) {
        return 0;
    }

    for (s_blk_i = 0; s_blk_i < s_blk_len; s_blk_i++) {
        if (g_scratch_line_buf[s_blk_i] == '\n') {
            s_blk_lines_add++;
        }
    }

    s_blk_orow = g_cur_doc_row;
    s_blk_ocol = g_cur_col;

    /* Insert the extracted block text directly at current cursor */
    for (s_blk_i = 0; s_blk_i < s_blk_len; s_blk_i++) {
        if (g_scratch_line_buf[s_blk_i] == '\n') {
            do_enter();
        } else {
            do_char_insert(g_scratch_line_buf[s_blk_i]);
        }
    }

    /* If copied before or on the block, adjust block coordinates */
    if (s_blk_lines_add > 0) {
        if (s_blk_orow < g_norm_start_row) {
            g_block_anchor_row += s_blk_lines_add;
            g_block_active_row += s_blk_lines_add;
            normalize_block_bounds();
        }
    } else {
        /* Single-line block */
        if (s_blk_orow == g_norm_start_row &&
            s_blk_ocol <= g_norm_start_col) {
            g_block_anchor_col += s_blk_len;
            g_block_active_col += s_blk_len;
            normalize_block_bounds();
        }
    }

    g_doc_modified = 1;
    g_need_screen_render = 1;
    g_need_status_render = 1;
    return 0;
}
#else
int do_copy_block(void)
{
    uint16_t orig_cur_row;
    uint16_t orig_cur_col;
    uint16_t lines_added = 0;
    uint16_t i;
    char *block_text;
    uint16_t block_len = 0;
    uint16_t row;
    char line_buf[MAX_ACTIVE_LINE_STRIDE];

    if (g_block_mode == BLOCK_MODE_OFF) {
        return -1;
    }
    if (g_block_mode == BLOCK_MODE_SELECTING) {
        solidify_block();
    }
    normalize_block_bounds();

    /* If cursor is inside block: ignore copy! */
    if (check_cursor_in_block(g_cur_doc_row, g_cur_col)) {
        return 0;
    }

    uint16_t max_buf_size;
#ifdef __CPM__
    block_text = g_scratch_line_buf;
    max_buf_size = sizeof(g_scratch_line_buf);
#else
    block_text = (char *)malloc(MAX_DOC_LINES_32K);
    if (!block_text) {
        return -1;
    }
    max_buf_size = MAX_DOC_LINES_32K;
#endif

    for (row = g_norm_start_row; row <= g_norm_end_row; row++) {
        uint16_t len = fetch_line_to_buffer(row, line_buf, MAX_ACTIVE_PAYLOAD);
        uint16_t c_start = 0;
        uint16_t c_end = len;

        if (row == g_norm_start_row) {
            c_start = g_norm_start_col;
            if (c_start > len) c_start = len;
        }
        if (row == g_norm_end_row) {
            c_end = g_norm_end_col;
            if (c_end > len) c_end = len;
        }

        if (c_end > c_start) {
            uint16_t span = c_end - c_start;
            if (block_len + span + 2 < max_buf_size) {
                memcpy(block_text + block_len, line_buf + c_start, span);
                block_len += span;
            }
        }
        if (row < g_norm_end_row && block_len + 1 < max_buf_size) {
            block_text[block_len++] = '\n';
        }
    }
    block_text[block_len] = '\0';

    if (block_len == 0) {
#ifndef __CPM__
        free(block_text);
#endif
        return 0;
    }

    for (i = 0; i < block_len; i++) {
        if (block_text[i] == '\n') {
            lines_added++;
        }
    }

    orig_cur_row = g_cur_doc_row;
    orig_cur_col = g_cur_col;

    /* Insert the extracted block text directly at current cursor */
    for (i = 0; i < block_len; i++) {
        if (block_text[i] == '\n') {
            do_enter();
        } else {
            do_char_insert(block_text[i]);
        }
    }

    /* If copied before or on the block, adjust block coordinates */
    if (lines_added > 0) {
        if (orig_cur_row < g_norm_start_row) {
            g_block_anchor_row += lines_added;
            g_block_active_row += lines_added;
            normalize_block_bounds();
        }
    } else {
        /* Single-line block */
        if (orig_cur_row == g_norm_start_row &&
            orig_cur_col <= g_norm_start_col) {
            g_block_anchor_col += block_len;
            g_block_active_col += block_len;
            normalize_block_bounds();
        }
    }

#ifndef __CPM__
    free(block_text);
#endif

    g_doc_modified = 1;
    g_need_screen_render = 1;
    g_need_status_render = 1;
    return 0;
}
#endif

int do_delete_block(void)
{
#ifndef __CPM__
    uint16_t row;
#else
#define row        s_blk_row
#define cut_end    s_blk_cend
#define shift_len  s_blk_span
#define tail_len   s_blk_len
#define tail_start s_blk_cstart
#define copy_cnt   s_blk_span
#endif

    if (g_block_mode == BLOCK_MODE_OFF) {
        return -1;
    }
    normalize_block_bounds();

    if (g_norm_start_row == g_norm_end_row) {
        checkout_active_line(g_norm_start_row);
        if (g_norm_start_col < g_active_line_len) {
#ifndef __CPM__
            uint16_t cut_end = g_norm_end_col;
#else
            cut_end = g_norm_end_col;
#endif
            if (cut_end > g_active_line_len) cut_end = g_active_line_len;
            if (cut_end > g_norm_start_col) {
#ifndef __CPM__
                uint16_t shift_len = g_active_line_len - cut_end;
#else
                shift_len = g_active_line_len - cut_end;
#endif
                memmove(g_active_line_buf + g_norm_start_col,
                        g_active_line_buf + cut_end, shift_len);
                g_active_line_len -= (cut_end - g_norm_start_col);
                g_active_line_buf[g_active_line_len] = '\0';
                g_active_line_dirty = 1;
                commit_active_line();
            }
        }
    } else {
        /* Multi-line deletion */
        char *tail_buf = g_scratch_line_buf;
#ifndef __CPM__
        uint16_t tail_len = fetch_line_to_buffer(g_norm_end_row, tail_buf,
                                                 MAX_ACTIVE_PAYLOAD);
        uint16_t tail_start = g_norm_end_col;
#else
        tail_len = fetch_line_to_buffer(g_norm_end_row, tail_buf,
                                        MAX_ACTIVE_PAYLOAD);
        tail_start = g_norm_end_col;
#endif
        if (tail_start > tail_len) tail_start = tail_len;

        for (row = g_norm_end_row; row > g_norm_start_row; row--) {
            delete_doc_row(row);
        }
        checkout_active_line(g_norm_start_row);
        if (g_norm_start_col < g_active_line_len) {
            g_active_line_len = g_norm_start_col;
        }
        if (tail_len > tail_start) {
#ifndef __CPM__
            uint16_t copy_cnt = tail_len - tail_start;
#else
            copy_cnt = tail_len - tail_start;
#endif
            if (g_active_line_len + copy_cnt <= MAX_INPUT_LINE_CHARS) {
                memcpy(g_active_line_buf + g_active_line_len,
                       tail_buf + tail_start, copy_cnt);
                g_active_line_len += copy_cnt;
            }
        }
        g_active_line_buf[g_active_line_len] = '\0';
        g_active_line_dirty = 1;
        commit_active_line();
    }

    cancel_block();
    g_cur_doc_row = g_norm_start_row;
    g_cur_col = g_norm_start_col;
    g_doc_modified = 1;
    g_need_screen_render = 1;
    g_need_status_render = 1;
    return 0;
#ifdef __CPM__
#undef row
#undef cut_end
#undef shift_len
#undef tail_len
#undef tail_start
#undef copy_cnt
#endif
}

#ifdef __CPM__
int do_move_block(void)
{
    if (g_block_mode != BLOCK_MODE_SOLIDIFIED) {
        return -1;
    }
    normalize_block_bounds();

    /* Cannot move block into itself */
    if (check_cursor_in_block(g_cur_doc_row, g_cur_col)) {
        return 0;
    }

    s_blk_md_row = g_cur_doc_row;
    s_blk_md_col = g_cur_col;

    s_blk_ss_row = g_norm_start_row;
    s_blk_ss_col = g_norm_start_col;
    s_blk_se_row = g_norm_end_row;
    s_blk_se_col = g_norm_end_col;

    s_blk_dest_before = (s_blk_md_row < s_blk_ss_row ||
        (s_blk_md_row == s_blk_ss_row && s_blk_md_col < s_blk_ss_col));

    /* 1. Copy block to destination */
    if (do_copy_block() != 0) {
        return -1;
    }

    /* 2. Delete original block */
    if (s_blk_dest_before) {
        do_delete_block();
        g_cur_doc_row = s_blk_md_row;
        g_cur_col = s_blk_md_col;
    } else {
        g_block_anchor_row = s_blk_ss_row;
        g_block_anchor_col = s_blk_ss_col;
        g_block_active_row = s_blk_se_row;
        g_block_active_col = s_blk_se_col;
        g_block_mode = BLOCK_MODE_SOLIDIFIED;
        normalize_block_bounds();
        do_delete_block();

        if (s_blk_ss_row == s_blk_se_row) {
            if (s_blk_md_row == s_blk_ss_row) {
                s_blk_span = s_blk_se_col - s_blk_ss_col;
                g_cur_doc_row = s_blk_md_row;
                g_cur_col = (s_blk_md_col >= s_blk_span) ?
                            (s_blk_md_col - s_blk_span) : 0;
            } else {
                g_cur_doc_row = s_blk_md_row;
                g_cur_col = s_blk_md_col;
            }
        } else {
            s_blk_span = s_blk_se_row - s_blk_ss_row;
            g_cur_doc_row = (s_blk_md_row >= s_blk_span) ?
                            (s_blk_md_row - s_blk_span) : 0;
            g_cur_col = s_blk_md_col;
        }
    }

    /* Restore solidified block around the moved text */
    g_block_mode = BLOCK_MODE_SOLIDIFIED;
    g_block_anchor_row = g_cur_doc_row;
    g_block_anchor_col = g_cur_col;
    if (s_blk_ss_row == s_blk_se_row) {
        g_block_active_row = g_cur_doc_row;
        g_block_active_col = g_cur_col + (s_blk_se_col - s_blk_ss_col);
    } else {
        g_block_active_row = g_cur_doc_row + (s_blk_se_row - s_blk_ss_row);
        g_block_active_col = s_blk_se_col;
    }
    normalize_block_bounds();

    g_target_col = g_cur_col;
    g_doc_modified = 1;
    g_need_screen_render = 1;
    g_need_status_render = 1;
    return 0;
}
#else
int do_move_block(void)
{
    uint16_t move_dest_row;
    uint16_t move_dest_col;
    uint16_t src_start_row;
    uint16_t src_start_col;
    uint16_t src_end_row;
    uint16_t src_end_col;
    uint8_t  dest_is_before = 0;

    if (g_block_mode != BLOCK_MODE_SOLIDIFIED) {
        return -1;
    }
    normalize_block_bounds();

    /* Cannot move block into itself */
    if (check_cursor_in_block(g_cur_doc_row, g_cur_col)) {
        return 0;
    }

    move_dest_row = g_cur_doc_row;
    move_dest_col = g_cur_col;

    src_start_row = g_norm_start_row;
    src_start_col = g_norm_start_col;
    src_end_row = g_norm_end_row;
    src_end_col = g_norm_end_col;

    if (move_dest_row < src_start_row ||
        (move_dest_row == src_start_row && move_dest_col < src_start_col)) {
        dest_is_before = 1;
    }

    /* 1. Copy block to destination */
    if (do_copy_block() != 0) {
        return -1;
    }

    /* 2. Delete original block */
    if (dest_is_before) {
        do_delete_block();
        g_cur_doc_row = move_dest_row;
        g_cur_col = move_dest_col;
    } else {
        g_block_anchor_row = src_start_row;
        g_block_anchor_col = src_start_col;
        g_block_active_row = src_end_row;
        g_block_active_col = src_end_col;
        g_block_mode = BLOCK_MODE_SOLIDIFIED;
        normalize_block_bounds();
        do_delete_block();

        if (src_start_row == src_end_row) {
            if (move_dest_row == src_start_row) {
                uint16_t blk_len = src_end_col - src_start_col;
                g_cur_doc_row = move_dest_row;
                g_cur_col = (move_dest_col >= blk_len) ?
                            (move_dest_col - blk_len) : 0;
            } else {
                g_cur_doc_row = move_dest_row;
                g_cur_col = move_dest_col;
            }
        } else {
            uint16_t k = src_end_row - src_start_row;
            g_cur_doc_row = (move_dest_row >= k) ?
                            (move_dest_row - k) : 0;
            g_cur_col = move_dest_col;
        }
    }

    /* Restore solidified block around the moved text */
    g_block_mode = BLOCK_MODE_SOLIDIFIED;
    g_block_anchor_row = g_cur_doc_row;
    g_block_anchor_col = g_cur_col;
    if (src_start_row == src_end_row) {
        g_block_active_row = g_cur_doc_row;
        g_block_active_col = g_cur_col + (src_end_col - src_start_col);
    } else {
        uint16_t k = src_end_row - src_start_row;
        g_block_active_row = g_cur_doc_row + k;
        g_block_active_col = src_end_col;
    }
    normalize_block_bounds();

    g_target_col = g_cur_col;
    g_doc_modified = 1;
    g_need_screen_render = 1;
    g_need_status_render = 1;
    return 0;
}
#endif

int do_block_save_dialog(void)
{
#ifdef __CPM__
#define fname g_scratch_line_buf
#else
    char fname[24];
#endif
    normalize_block_bounds();
    fname[0] = '\0';
    if (ui_browser_save_block_dialog(fname, 24) ==
        MODAL_RES_OK && fname[0]) {
        file_save_block(fname, g_norm_start_row,
                        g_norm_end_row, g_file_format);
        return 1;
    }
    return 0;
#ifdef __CPM__
#undef fname
#endif
}

int do_block_insert_dialog(void)
{
#ifdef __CPM__
#define fname g_scratch_line_buf
#else
    char fname[24];
#endif
    fname[0] = '\0';
    if (ui_browser_insert_dialog(fname, 24) ==
        MODAL_RES_OK && fname[0]) {
        file_insert(fname);
        return 1;
    }
    return 0;
#ifdef __CPM__
#undef fname
#endif
}

#ifdef __CPM__
static int s_bmp_key;
static uint16_t s_bmp_cnt;
static char *s_bmp_p;
#endif

int do_block_menu_popup(void)
{
#ifdef __CPM__
    char *metrics = g_scratch_line_buf + 64;
#define key s_bmp_key
#else
    char metrics[32];
    int key;
#endif

    normalize_block_bounds();
    modal_init_7row("Block Operations");
    strcpy(metrics, (g_block_mode == BLOCK_MODE_SOLIDIFIED) ?
           "Marked Block: " : "Selection: ");
    if (g_norm_start_row == g_norm_end_row) {
        s_bmp_cnt = (g_norm_end_col >= g_norm_start_col) ?
              (g_norm_end_col - g_norm_start_col) : 0;
    } else {
        s_bmp_cnt = g_norm_end_row - g_norm_start_row +
              ((g_norm_end_col > 0) ? 1 : 0);
    }
    s_bmp_p = se_append_u16(metrics + strlen(metrics), s_bmp_cnt);
    strcpy(s_bmp_p, (g_norm_start_row == g_norm_end_row) ?
           ((s_bmp_cnt == 1) ? " char" : " chars") :
           ((s_bmp_cnt == 1) ? " line" : " lines"));
    modal_draw_row_centered(g_modal_top + 3, g_modal_left, 50, metrics);

    modal_draw_row_centered(
        g_modal_top + 4, g_modal_left, 50,
        (g_block_mode == BLOCK_MODE_SOLIDIFIED) ?
        "[^C]=Copy Block      [^X]=Move Block" :
        "[Enter]=Lock/Set    [^C]=Copy    [^X]=Move"
    );

    modal_draw_row_centered(
        g_modal_top + 5, g_modal_left, 50,
        "[^D]=Del  [^S]=Save  [^B]=Clear  [ESC]=Close"
    );

    while (1) {
        key = hal_console_getkey();
        if (key >= 'a' && key <= 'z') {
            key -= 32;
        }
        if (key == KEY_ESC) {
            break;
        }
        if (key == KEY_CTRL_B || key == 'B') {
            cancel_block();
            break;
        }
        solidify_block();
        if (key == KEY_ENTER) {
            break;
        }
        if (key == KEY_CTRL_C || key == 'C') {
            do_copy_block();
            break;
        }
        if (key == KEY_CTRL_X || key == 'X' || key == 'M') {
            do_move_block();
            break;
        }
        if (key == KEY_CTRL_D || key == 'D' ||
            key == KEY_DEL) {
            do_delete_block();
            break;
        }
        if (key == KEY_CTRL_S || key == 'S') {
            do_block_save_dialog();
            break;
        }
        if (key == KEY_CTRL_O || key == 'R') {
            do_block_insert_dialog();
            break;
        }
    }
#ifdef __CPM__
#undef key
#endif

    g_need_screen_render = 1;
    g_need_status_render = 1;
    render_screen();
    render_status_bar();
    hal_console_show_cursor();
    locate_cursor();
    return 0;
}
