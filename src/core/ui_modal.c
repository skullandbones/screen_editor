/*==============================================================================
 * UI_MODAL.C: Core Subsystem - Tier 1/2 Centered Modals & Dialog Engine
 *
 * Purpose:
 *   Implements centered modal dialogues, double-line frame borders,
 *   Tier 1 notifications, and Tier 2 confirmation query pop-ups.
 *   Strictly adheres to docs/UI_UX_DESIGN.md design standards.
 *   C semantic equivalent to src/core/ui_modal.asm.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include <stdio.h>
#include "../include/config.h"
#include "../include/buffer.h"
#include "../include/editor.h"
#include "../include/ui.h"
#include "../include/ui_modal.h"
#include "../include/ui_browser.h"
#include "../include/file_io.h"
#include "../include/hal.h"
#ifndef __CPM__
#include <unistd.h>
#endif

#define MODAL_BOX_WIDTH   50

#ifndef __CPM__
void modal_puts_centered(uint8_t row, uint8_t left,
                        uint8_t width, const char *str)
{
    size_t len = str ? strlen(str) : 0;
    uint8_t interior_w = width - 2;
    uint8_t pad;
    size_t i;

    if (len > interior_w) {
        len = interior_w;
    }
    pad = (uint8_t)((interior_w - len) / 2);
    hal_console_locate(row, left + 1 + pad);
    for (i = 0; i < len; i++) {
        hal_console_putc(str[i]);
    }
}
#endif

#ifdef __CPM__
static uint8_t s_mdr_len, s_mdr_iw, s_mdr_i, s_mdr_pad, s_mdr_r;
#endif

static void put_spaces(uint8_t count)
{
    while (count--) {
        hal_console_putc(' ');
    }
}

static void modal_draw_row_pad(uint8_t row, uint8_t left,
                               uint8_t width, const char *str, uint8_t pad)
{
#ifdef __CPM__
    s_mdr_len = str ? (uint8_t)strlen(str) : 0;
    s_mdr_iw = (width > 2) ? (uint8_t)(width - 2) : 0;
    if (s_mdr_len > s_mdr_iw) {
        s_mdr_len = s_mdr_iw;
    }
    hal_console_locate(row, left);
    hal_console_putc('|');
    put_spaces(pad);
    for (s_mdr_i = 0; s_mdr_i < s_mdr_len; s_mdr_i++) {
        hal_console_putc(str[s_mdr_i]);
    }
    put_spaces((uint8_t)(s_mdr_iw - pad - s_mdr_len));
    hal_console_putc('|');
#else
    size_t len = str ? strlen(str) : 0;
    uint8_t interior_w = (width > 2) ? (width - 2) : 0;
    size_t i;

    if (len > interior_w) {
        len = interior_w;
    }
    hal_console_locate(row, left);
    hal_console_putc('|');
    put_spaces(pad);
    for (i = 0; i < len; i++) {
        hal_console_putc(str[i]);
    }
    put_spaces((uint8_t)(interior_w - pad - (uint8_t)len));
    hal_console_putc('|');
#endif
}

void modal_draw_row_centered(uint8_t row, uint8_t left,
                             uint8_t width, const char *str)
{
#ifdef __CPM__
    s_mdr_len = str ? (uint8_t)strlen(str) : 0;
    s_mdr_iw = (width > 2) ? (uint8_t)(width - 2) : 0;
    s_mdr_pad = (s_mdr_len < s_mdr_iw)
                ? (uint8_t)((s_mdr_iw - s_mdr_len) >> 1) : 0;
    modal_draw_row_pad(row, left, width, str, s_mdr_pad);
#else
    size_t len = str ? strlen(str) : 0;
    uint8_t interior_w = (width > 2) ? (width - 2) : 0;
    uint8_t pad = (len < interior_w) ? (uint8_t)((interior_w - len) / 2) : 0;
    modal_draw_row_pad(row, left, width, str, pad);
#endif
}

void modal_draw_row_left(uint8_t row, uint8_t left,
                         uint8_t width, const char *str)
{
    modal_draw_row_pad(row, left, width, str, 0);
}

void modal_draw_horiz_border(uint8_t row, uint8_t left, uint8_t width)
{
    uint8_t c = (uint8_t)(width - 2);
    hal_console_locate(row, left);
    hal_console_putc('+');
    while (c--) {
        hal_console_putc('-');
    }
    hal_console_putc('+');
}

void modal_draw_frame(uint8_t top, uint8_t left,
                      uint8_t width, uint8_t height,
                      const char *title)
{
#ifdef __CPM__
    modal_draw_horiz_border(top, left, width);
    modal_draw_row_centered(top + 1, left, width, title ? title : "");
    modal_draw_horiz_border(top + 2, left, width);
    for (s_mdr_r = 3; s_mdr_r < (uint8_t)(height - 1); s_mdr_r++) {
        modal_draw_row_centered((uint8_t)(top + s_mdr_r), left, width, "");
    }
    modal_draw_horiz_border((uint8_t)(top + height - 1), left, width);
#else
    uint8_t r;

    modal_draw_horiz_border(top, left, width);
    modal_draw_row_centered(top + 1, left, width, title ? title : "");
    modal_draw_horiz_border(top + 2, left, width);
    for (r = 3; r < height - 1; r++) {
        modal_draw_row_centered(top + r, left, width, "");
    }
    modal_draw_horiz_border(top + height - 1, left, width);
#endif
}

uint8_t g_modal_top, g_modal_left;

void modal_init_7row(const char *title)
{
    g_modal_top = (uint8_t)(((g_active_rows - 7) / 2) + 1);
    g_modal_left = (uint8_t)(((g_active_cols - MODAL_BOX_WIDTH) / 2) + 1);
    hal_console_hide_cursor();
    modal_draw_frame(g_modal_top, g_modal_left, MODAL_BOX_WIDTH, 7, title);
}

static void modal_row_c(uint8_t row_off, const char *str)
{
    modal_draw_row_centered((uint8_t)(g_modal_top + row_off), g_modal_left,
                            MODAL_BOX_WIDTH, str);
}

int modal_alert(const char *title, const char *msg1, const char *msg2)
{
    modal_init_7row(title);

    if (msg1 && *msg1) {
        modal_row_c(3, msg1);
    }
    if (msg2 && *msg2) {
        modal_row_c(4, msg2);
    }
    modal_row_c(5, "Press any key to continue");

    while (hal_console_getkey() <= 0) {
#ifndef __CPM__
        usleep(5000);
#endif
    }
    g_need_screen_render = 1;
    return MODAL_RES_OK;
}

static int modal_confirm_core(const char *title, const char *msg1,
                              const char *msg2, uint8_t is_left,
                              uint8_t show_curs)
{
    int k;

    modal_init_7row(title);

    if (msg1 && *msg1) {
        if (is_left) {
            modal_draw_row_left(g_modal_top + 3, g_modal_left,
                                MODAL_BOX_WIDTH, msg1);
        } else {
            modal_row_c(3, msg1);
        }
    }
    modal_row_c(4, msg2 ? msg2 : "Save changes?");
    modal_row_c(5, "[Y]es      [N]o      [ESC]=Cancel");

    if (show_curs) {
        hal_console_locate(g_modal_top + 4, (uint8_t)(g_modal_left + 40));
        hal_console_show_cursor();
    }

    while (1) {
        while ((k = hal_console_getkey()) <= 0);
        if (k >= 'a' && k <= 'z') {
            k -= 32;
        }
        if (k == KEY_ESC || k == 'Y' || k == KEY_ENTER || k == 'N') {
#ifndef __CPM__
            while (hal_console_getkey() > 0) {}
#endif
            hal_console_hide_cursor();
            g_need_screen_render = 1;
            if (k == KEY_ESC) {
                return MODAL_RES_CANCEL;
            }
            return (k == 'N') ? MODAL_RES_NO : MODAL_RES_YES;
        }
    }
}

int modal_confirm(const char *title, const char *msg,
                  const char *btn1, const char *btn2)
{
    return modal_confirm_core(title, msg, btn1, 0, btn2 != NULL);
}

int modal_confirm_50x7(const char *title, const char *msg1,
                       const char *msg2)
{
    return modal_confirm_core(title, msg1, msg2, 1, 0);
}

#ifndef __CPM__
int modal_confirm_3btn(const char *title, const char *msg,
                       const char *btn1, const char *btn2, const char *btn3)
{
    uint8_t width = 56;
    uint8_t height = 8;
    uint8_t top = (uint8_t)(((g_active_rows - height) / 2) + 1);
    uint8_t left = (uint8_t)(((g_active_cols - width) / 2) + 1);
    uint8_t selected = 0;

    hal_console_hide_cursor();
    modal_draw_frame(top, left, width, height, title);

    if (msg && *msg) {
        modal_puts_centered(top + 3, left, width, msg);
    }
    modal_puts_centered(top + 6, left, width,
                        "[Tab]=Select   [Enter]=Run   [ESC]=Cancel");

    while (1) {
        hal_console_locate(top + 4, left + 5);
        if (selected == 0) hal_console_inverse_on();
        hal_console_puts("[ ");
        hal_console_puts(btn1 ? btn1 : "1");
        hal_console_puts(" ]");
        if (selected == 0) hal_console_inverse_off();

        hal_console_locate(top + 4, left + 20);
        if (selected == 1) hal_console_inverse_on();
        hal_console_puts("[ ");
        hal_console_puts(btn2 ? btn2 : "2");
        hal_console_puts(" ]");
        if (selected == 1) hal_console_inverse_off();

        hal_console_locate(top + 4, left + 36);
        if (selected == 2) hal_console_inverse_on();
        hal_console_puts("[ ");
        hal_console_puts(btn3 ? btn3 : "3");
        hal_console_puts(" ]");
        if (selected == 2) hal_console_inverse_off();

        int k = hal_console_getkey();
        if (k == KEY_ENTER || k == ' ') {
            g_need_screen_render = 1;
            if (selected == 0) return MODAL_RES_OK;
            if (selected == 1) return MODAL_RES_NO;
            return MODAL_RES_DISCARD;
        } else if (k == KEY_ESC) {
            g_need_screen_render = 1;
            return MODAL_RES_CANCEL;
        } else if (k == KEY_TAB || k == KEY_RIGHT) {
            selected = (selected + 1) % 3;
        } else if (k == KEY_LEFT) {
            selected = (selected + 2) % 3;
        }
    }
}
#endif

#ifndef __CPM__
int modal_prompt_text(const char *title, const char *prompt,
                      char *buffer, size_t max_len)
{
    uint8_t width = MODAL_BOX_WIDTH;
    uint8_t height = 7;
    uint8_t top = (uint8_t)(((g_active_rows - height) / 2) + 1);
    uint8_t left = (uint8_t)(((g_active_cols - width) / 2) + 1);
    uint8_t field_len = 30;
    size_t cur_len = buffer ? strlen(buffer) : 0;
    size_t cursor_pos = cur_len;
    uint8_t input_left;
    size_t i;

    modal_draw_frame(top, left, width, height, title);
    if (prompt && *prompt) {
        modal_puts_centered(top + 3, left, width, prompt);
    }
    modal_puts_centered(top + 5, left, width,
                        "[Enter]=Confirm      [ESC]=Cancel");

    /* Centered Bracket Framing: [ text ] */
    input_left = left + (uint8_t)((width - (field_len + 4)) / 2);

    while (1) {
        hal_console_locate(top + 4, input_left);
        hal_console_puts("[ ");
        hal_console_inverse_on();
        for (i = 0; i < field_len; i++) {
            if (i < cur_len) {
                hal_console_putc(buffer[i]);
            } else {
                hal_console_putc(' ');
            }
        }
        hal_console_inverse_off();
        hal_console_puts(" ]");

        /* Terminal cursor placed directly inside bracket field */
        hal_console_locate(top + 4, (uint8_t)(input_left + 2 + cursor_pos));
        hal_console_show_cursor();

        int k;
        while ((k = hal_console_getkey()) <= 0) {
#ifndef __CPM__
            usleep(5000);
#endif
        }
        if (k == KEY_ENTER) {
            hal_console_hide_cursor();
            g_need_screen_render = 1;
            return MODAL_RES_OK;
        } else if (k == KEY_ESC) {
            hal_console_hide_cursor();
            g_need_screen_render = 1;
            return MODAL_RES_CANCEL;
        } else if (k == KEY_LEFT) {
            if (cursor_pos > 0) {
                cursor_pos--;
            }
        } else if (k == KEY_RIGHT) {
            if (cursor_pos < cur_len) {
                cursor_pos++;
            }
        } else if (k == KEY_HOME || k == KEY_CTRL_A) {
            cursor_pos = 0;
        } else if (k == KEY_END || k == KEY_CTRL_E) {
            cursor_pos = cur_len;
        } else if (k == KEY_BACKSPACE || k == 8) {
            if (cursor_pos > 0) {
                memmove(buffer + cursor_pos - 1, buffer + cursor_pos,
                        cur_len - cursor_pos + 1);
                cur_len--;
                cursor_pos--;
                buffer[cur_len] = '\0';
            }
        } else if (k == KEY_DEL || k == KEY_CTRL_D) {
            if (cursor_pos < cur_len) {
                memmove(buffer + cursor_pos, buffer + cursor_pos + 1,
                        cur_len - cursor_pos);
                cur_len--;
                buffer[cur_len] = '\0';
            }
        } else if (k >= 32 && k <= 126 && cur_len + 1 < max_len &&
                   cur_len < field_len) {
            memmove(buffer + cursor_pos + 1, buffer + cursor_pos,
                    cur_len - cursor_pos + 1);
            buffer[cursor_pos] = (char)k;
            cur_len++;
            cursor_pos++;
            buffer[cur_len] = '\0';
        }
    }
}
#endif


#ifdef __CPM__
static uint8_t s_mpi_cur_len, s_mpi_cursor_pos, s_mpi_i;
static int s_mpi_k;
#define mpi_cur_len    s_mpi_cur_len
#define mpi_cursor_pos s_mpi_cursor_pos
#define mpi_i          s_mpi_i
#define mpi_k          s_mpi_k
#endif
#define mpi_top        g_modal_top
#define mpi_left       g_modal_left

int modal_prompt_input_50x7(const char *title, const char *desc,
                            const char *box_prompt, const char *keys,
                            char *buffer, size_t max_len)
{
#ifndef __CPM__
    uint8_t mpi_cur_len, mpi_cursor_pos, mpi_i;
    int mpi_k;
#endif

    mpi_cur_len = buffer ? (uint8_t)strlen(buffer) : 0;
    if (mpi_cur_len > 24) {
        mpi_cur_len = 24;
        buffer[24] = '\0';
    }
    mpi_cursor_pos = mpi_cur_len;

    modal_init_7row(title);
    modal_draw_row_left(mpi_top + 3, mpi_left, MODAL_BOX_WIDTH, desc);
    hal_console_locate(mpi_top + 5, mpi_left);
    hal_console_puts(keys ? keys : "");

    while (1) {
        hal_console_locate(mpi_top + 4, mpi_left);
        hal_console_puts(box_prompt);
        for (mpi_i = 0; mpi_i < 24; mpi_i++) {
            if (mpi_i < mpi_cur_len) {
                hal_console_putc(buffer[mpi_i]);
            } else {
                hal_console_putc(' ');
            }
        }
        hal_console_puts("]       |");

        hal_console_locate(mpi_top + 4,
                           (uint8_t)(mpi_left + 13 + mpi_cursor_pos));
        hal_console_show_cursor();

        while ((mpi_k = hal_console_getkey()) <= 0) {
#ifndef __CPM__
            usleep(5000);
#endif
        }

        if (mpi_k == KEY_ENTER) {
            hal_console_hide_cursor();
            g_need_screen_render = 1;
            if (mpi_cur_len == 0) {
                continue;
            }
            return MODAL_RES_OK;
        } else if (mpi_k == KEY_ESC) {
#ifndef __CPM__
            while (hal_console_getkey() > 0) {}
#endif
            hal_console_hide_cursor();
            g_need_screen_render = 1;
            return MODAL_RES_CANCEL;
        } else if (mpi_k == KEY_LEFT) {
            if (mpi_cursor_pos > 0) {
                mpi_cursor_pos--;
            }
        } else if (mpi_k == KEY_RIGHT) {
            if (mpi_cursor_pos < mpi_cur_len) {
                mpi_cursor_pos++;
            }
        } else if (mpi_k == KEY_HOME || mpi_k == KEY_CTRL_A) {
            mpi_cursor_pos = 0;
        } else if (mpi_k == KEY_END || mpi_k == KEY_CTRL_E) {
            mpi_cursor_pos = mpi_cur_len;
        } else if (mpi_k == KEY_BACKSPACE || mpi_k == 8) {
            if (mpi_cursor_pos > 0) {
                mpi_cursor_pos--;
                goto do_del_char;
            }
        } else if (mpi_k == KEY_DEL || mpi_k == KEY_CTRL_D) {
            if (mpi_cursor_pos < mpi_cur_len) {
do_del_char:
                for (mpi_i = mpi_cursor_pos; mpi_i < mpi_cur_len; mpi_i++) {
                    buffer[mpi_i] = buffer[mpi_i + 1];
                }
                mpi_cur_len--;
            }
        } else if (mpi_k >= 32 && mpi_k <= 126 &&
                   (size_t)(mpi_cur_len + 1) < max_len &&
                   mpi_cur_len < 24) {
            for (mpi_i = mpi_cur_len; mpi_i > mpi_cursor_pos; mpi_i--) {
                buffer[mpi_i] = buffer[mpi_i - 1];
            }
            buffer[mpi_cursor_pos++] = (char)mpi_k;
            mpi_cur_len++;
            buffer[mpi_cur_len] = '\0';
        }
    }
}
#ifdef __CPM__
#undef mpi_top
#undef mpi_left
#undef mpi_cur_len
#undef mpi_cursor_pos
#undef mpi_i
#undef mpi_k
#endif

int modal_goto_line(char *buffer, size_t max_len)
{
    /* height = 7; width = 50; (Canonical Archetype C 50x7 framing) */
#define top g_modal_top
#define left g_modal_left
#ifdef __CPM__
#define len s_mpi_cur_len
#define k s_mpi_k
#else
    size_t len = 0;
    int k;
#endif

    if (!buffer || max_len < 2) {
        return MODAL_RES_CANCEL;
    }
    buffer[0] = '\0';
    len = 0;

    modal_init_7row("Goto Line");
    modal_draw_row_centered(top + 3, left, MODAL_BOX_WIDTH,
                            "Enter line number to jump to");
    modal_draw_row_centered(top + 4, left, MODAL_BOX_WIDTH,
                            "Goto line: [     ]");
    modal_draw_row_centered(top + 5, left, MODAL_BOX_WIDTH,
                            "[Enter]=Goto Line     [ESC]=Cancel");

    /* Position cursor at first digit inside brackets: left + 28 */
    hal_console_locate(top + 4, (uint8_t)(left + 28));
    hal_console_show_cursor();

    while (1) {
        while ((k = hal_console_getkey()) <= 0);

        if (k == KEY_ENTER) {
            hal_console_hide_cursor();
            g_need_screen_render = 1;
            return (len > 0) ? MODAL_RES_OK : MODAL_RES_CANCEL;
        } else if (k == KEY_ESC) {
#ifndef __CPM__
            while (hal_console_getkey() > 0) {}
#endif
            hal_console_hide_cursor();
            g_need_screen_render = 1;
            return MODAL_RES_CANCEL;
        } else if (k == KEY_BACKSPACE || k == 8) {
            if (len > 0) {
                len--;
                buffer[len] = '\0';
                hal_console_puts("\x08 \x08");
            }
        } else if (k >= '0' && k <= '9') {
            if (len < 5 && len + 1 < max_len) {
                buffer[len] = (char)k;
                len++;
                buffer[len] = '\0';
                hal_console_putc((char)k);
            }
        }
    }
#ifdef __CPM__
#undef top
#undef left
#undef len
#undef k
#endif
}

int modal_confirm_save_changes(void)
{
    int res;

    if (!g_doc_modified) {
        return MODAL_RES_OK;
    }

    res = modal_confirm("Unsaved Modifications",
                        "Any unsaved edits will be lost if discarded.",
                        "Save changes?", NULL);
    if (res == MODAL_RES_YES) {
        if (!g_current_filename[0]) {
#ifdef __CPM__
#define dlg_fname (g_scratch_line_buf + 32)
#else
            char dlg_fname[32];
#endif
            dlg_fname[0] = '\0';
            if (ui_browser_save_dialog(dlg_fname, 24) !=
                MODAL_RES_OK || !dlg_fname[0]) {
                return MODAL_RES_CANCEL;
            }
            if (file_save(dlg_fname, g_file_format) != 0) {
                return MODAL_RES_CANCEL;
            }
        } else {
            if (file_save(NULL, g_file_format) != 0) {
                return MODAL_RES_CANCEL;
            }
        }
        return MODAL_RES_OK;
    } else if (res == MODAL_RES_NO) {
        g_doc_modified = 0;
        return MODAL_RES_OK;
    }
    return MODAL_RES_CANCEL;
}

int modal_confirm_overwrite(void)
{
    int res = modal_confirm("Overwrite File",
                            "Existing file contents will be lost",
                            "File already exists. Overwrite?",
                            (const char *)1);
    return (res == MODAL_RES_YES) ? MODAL_RES_OK : res;
}

#ifndef __CPM__
void modal_show_notification(const char *title, const char *message)
{
    modal_alert(title, message, NULL);
}
#endif

void modal_alert_file_not_found(const char *fname)
{
    modal_alert("File Not Found", fname ? fname : "File",
                "not found on disk.");
}
