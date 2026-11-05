/*==============================================================================
 * SEC_CPM.C: Top-Level Coordinator - CP/M Screen Editor Executable (SEC.COM)
 *
 * Purpose:
 *   Entry point for the C semantic equivalent CP/M build (SEC.COM).
 *   Initializes configuration, CP/M HAL, virtual buffers, and the event loop.
 *   Provides complete black-box parity with SE.COM on CP/M systems.
 *
 * Part of SE.COM / CP/M C Semantic Equivalent Profile (v1.2.1)
 *============================================================================*/

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "include/config.h"
#include "include/buffer.h"
#include "include/editor.h"
#include "include/ui.h"
#include "include/file_io.h"
#include "include/plugin.h"
#include "include/hal.h"

int main(int argc, char **argv)
{
    uint8_t cpm_cmd_len = *(const uint8_t *)CMD_LEN;
    char *tail = (char *)CMD_TAIL;
    int has_target = 0;
    (void)argc;
    (void)argv;

    if (cpm_cmd_len > 0) {
        tail[cpm_cmd_len] = '\0';
        while (*tail == ' ') {
            tail++;
        }
        if (*tail > ' ') {
            has_target = 1;
            file_populate_fcb(tail, &g_cpm_work_fcb);
        }
    }

    config_init_defaults();
    config_load_file("SE.CFG");

    buffer_init();
    ui_init();
    editor_init();
    plugin_init_registry();
    plugin_autoload_mgr();

    if (has_target) {
        cpm_format_doc_filename(&g_cpm_work_fcb, g_target_user);
        if (file_load(g_current_filename) != 0) {
            uint8_t drv = 0, usr = 0xFF;
            if (cpm_parse_prefix(g_current_filename, &drv, &usr) >
                g_current_filename) {
                hal_console_puts("\r\n");
                hal_console_puts(g_current_filename);
                hal_console_puts(" file not found\r\n");
                goto clean_exit_sp;
            }
            /* Create new document under this name */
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
#asm
    extern __restore_sp_onexit
    ld sp, (__restore_sp_onexit + 1)
    ret
#endasm
    return 0;
}
