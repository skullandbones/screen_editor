/*==============================================================================
 * MARKDOWN.C: Native Linux Dynamic Shared Object Markdown Viewer Plugin
 *
 * Purpose:
 *   Main plugin entry point exporting se_plugin_get_descriptor. Implements
 *   the interactive read-only Markdown viewing loop with full navigation
 *   (Up/Down, PgUp/PgDn, Home/End), Help/About modal dialogs, and clean
 *   screen restoration.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include <unistd.h>
#include "markdown.h"
#include "../ver_gen/ver_linux_markdown.h"

static int plugin_execute(const se_host_api_t *host, void *arg);
static int plugin_about(const se_host_api_t *host, void *arg);

static const se_plugin_desc_t s_md_descriptor = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_MODAL_UI | SE_CAP_HAS_ABOUT,
    "MARKDOWN",
    "Markdown Document Viewer & Typography",
    plugin_execute,
    plugin_about,
    NULL,
    NULL
};

const se_plugin_desc_t *se_plugin_get_descriptor(void)
{
    return &s_md_descriptor;
}

SE_PLUGIN_DECLARE_VERSION_META(SE_LNX_PLUG_VER_MARKDOWN_STR,
                               SE_LNX_PLUG_VER_MARKDOWN_META)

static int plugin_about(const se_host_api_t *host, void *arg)
{
    (void)arg;
    if (!host) return SE_PLUGIN_ERR;
    host->modal_alert("About Markdown Viewer",
        "Plugin Name : MARKDOWN.SO  v" SE_LNX_PLUG_VER_MARKDOWN_STR
        " (Linux x86_64)",
        "Mode        : Read-Only Document Reader");
    return SE_PLUGIN_OK;
}

static int plugin_execute(const se_host_api_t *host, void *arg)
{
    md_viewer_state_t st;
    uint16_t cur_row = 0;
    uint16_t cur_col = 0;
    const char *doc_fn;

    (void)arg;
    if (!host) return SE_PLUGIN_ERR;

    memset(&st, 0, sizeof(st));
    st.host = host;
    host->get_geometry(&st.rows, &st.cols);
    st.viewport_rows = (st.rows > 2) ? (st.rows - 2) : 1;
    st.total_lines = host->get_total_lines();

    host->get_cursor(&cur_row, &cur_col);
    st.top_visible_row = cur_row;

    doc_fn = host->get_doc_filename();
    if (doc_fn && doc_fn[0]) {
        strncpy(st.filename, doc_fn, sizeof(st.filename) - 1);
        st.filename[sizeof(st.filename) - 1] = '\0';
    } else {
        strcpy(st.filename, "UNTITLED");
    }

    uint16_t max_top = (st.total_lines > st.viewport_rows) ?
                       (st.total_lines - st.viewport_rows) : 0;
    if (st.top_visible_row > max_top) {
        st.top_visible_row = max_top;
    }

    host->hide_cursor();
    host->print_str("\033[2J\033[H");

    while (1) {
        max_top = (st.total_lines > st.viewport_rows) ?
                  (st.total_lines - st.viewport_rows) : 0;
        if (st.top_visible_row > max_top) {
            st.top_visible_row = max_top;
        }

        md_render_viewport(&st);
        md_render_status_bar(&st);

        int k;
        while ((k = host->get_key()) <= 0) {
            usleep(5000);
        }

        if (k == 'q' || k == 'Q' || k == KEY_ESC || k == KEY_CTRL_P) {
            if (k == KEY_ESC) {
                while (host->get_key() > 0) {
                    /* Drain trailing escape bytes */
                }
            }
            break;
        }

        if (k == KEY_CTRL_Q) {
            host->show_cursor();
            host->print_str("\033[0m");
            return KEY_CTRL_Q;
        }

        if (k == KEY_UP) {
            if (st.top_visible_row > 0) {
                st.top_visible_row--;
            }
        } else if (k == KEY_DOWN || k == KEY_ENTER ||
                   k == '\r' || k == '\n') {
            if (st.top_visible_row < max_top) {
                st.top_visible_row++;
            }
        } else if (k == KEY_PGUP || k == KEY_CTRL_U) {
            if (st.top_visible_row > st.viewport_rows) {
                st.top_visible_row -= st.viewport_rows;
            } else {
                st.top_visible_row = 0;
            }
        } else if (k == KEY_PGDN || k == KEY_CTRL_V) {
            st.top_visible_row += st.viewport_rows;
            if (st.top_visible_row > max_top) {
                st.top_visible_row = max_top;
            }
        } else if (k == KEY_CTRL_T) {
            st.top_visible_row = 0;
        } else if (k == KEY_CTRL_G) {
            st.top_visible_row = max_top;
        } else if (k == KEY_HOME || k == KEY_CTRL_A || k == KEY_LEFT) {
            st.view_left_col = 0;
        } else if (k == KEY_END || k == KEY_CTRL_E || k == KEY_RIGHT) {
            st.view_left_col = 40;
        } else if (k == '?' || k == 'h' || k == 'H' || k == KEY_CTRL_K) {
            md_show_help(&st);
            host->print_str("\033[2J\033[H");
        } else if (k == 'a' || k == 'A') {
            md_show_about(&st);
            host->print_str("\033[2J\033[H");
        } else if (k == 's' || k == 'S' || k == KEY_CTRL_S) {
            md_export_rendered(&st);
            host->print_str("\033[2J\033[H");
        }
    }

    host->show_cursor();
    host->print_str("\033[0m");
    host->redraw_screen();
    return SE_PLUGIN_OK;
}
