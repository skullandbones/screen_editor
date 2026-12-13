/*==============================================================================
 * SEC_CPM.C: Top-Level Coordinator - CP/M Screen Editor Executable (SEC.COM)
 *
 * Purpose:
 *   Entry point for the C semantic equivalent CP/M build (SEC.COM).
 *   Initializes configuration, CP/M HAL, virtual buffers, and the event loop.
 *   Provides complete black-box parity with SE.COM on CP/M systems.
 *
 * Part of SE.COM / CP/M C Semantic Equivalent Profile (v1.4.0)
 *============================================================================*/

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <cpm.h>
#pragma output CLIB_EXIT_STACK_SIZE = 0
#include "include/config.h"
#include "include/buffer.h"
#include "include/editor.h"
#include "include/ui.h"
#include "include/ui_browser.h"
#include "include/file_io.h"
#include "include/plugin.h"
#include "include/hal.h"

#define s_target_file g_browser_in_buf
static uint8_t s_has_target;
static uint8_t s_orig_cpm_user;
/* parse_target_filename(char *out_buf, size_t max_len, */
/*                       int argc, char **argv) */
/* char target_file[32]; */
/* parse_target_filename(target_file, sizeof(target_file), argc, argv); */

int main(int argc, char **argv)
{
    uint8_t cpm_cmd_len = *(const uint8_t *)CMD_LEN;
    char *tail = (char *)CMD_TAIL;
    (void)argc;
    (void)argv;

    s_orig_cpm_user = (uint8_t)bdos(32, 0xFF);
    s_has_target = 0;
    if (cpm_cmd_len > 0) {
        tail[cpm_cmd_len] = '\0';
        while (*tail == ' ') {
            tail++;
        }
        if (*tail > ' ') {
            s_has_target = 1;
            strncpy(s_target_file, tail, sizeof(s_target_file) - 1);
            s_target_file[sizeof(s_target_file) - 1] = '\0';
        }
    }

    config_init_defaults();
    config_load_file("SE.CFG");

    buffer_init();
    ui_init();
    editor_init();
    plugin_init_registry();
    plugin_autoload_mgr();

    if (s_has_target) {
        if (file_load(s_target_file) != 0) {
            uint8_t drv = 0, usr = 0xFF;
            if (cpm_parse_prefix(s_target_file, &drv,
                                 &usr) > s_target_file) {
                hal_console_puts("\r\n");
                hal_console_puts(s_target_file);
                hal_console_puts(" file not found\r\n");
                goto clean_exit_sp;
            }
            /* Create new document under this name */
            file_populate_fcb(s_target_file, &g_cpm_work_fcb);
            drv = g_cpm_work_fcb.drive;
            usr = g_target_user;
            init_empty_document();
            g_doc_drive = drv;
            g_doc_user = usr;
            cpm_format_doc_filename(&g_cpm_work_fcb, g_doc_user);
        }
    } else {
        show_splash_screen();
    }

    editor_main_loop();

    /* Clean exit: Clear screen and restore terminal */
    hal_console_clear();
    hal_console_locate(1, 1);
    hal_console_show_cursor();
    hal_console_puts("\r\nExiting SE.COM. Returned to CP/M.\r\n");
clean_exit_sp:
    bdos(32, s_orig_cpm_user);
#ifndef __SECZ80__
#asm
    extern __restore_sp_onexit
    ld sp, (__restore_sp_onexit + 1)
    ret
#endasm
#endif
    return 0;
}
