/*==============================================================================
 * ROT13.C: Native Linux Dynamic Shared Object ROT13 Plugin
 *
 * Purpose:
 *   Plugin entry point exporting se_plugin_get_descriptor. Transforms text
 *   via Caesar ROT13 cipher on active block or active line using se_host_api_t
 *   only.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include "rot13.h"
#include "../ver_gen/ver_linux_rot13.h"

#define ROT13_LINE_MAX 256

static int plugin_execute(const se_host_api_t *host, void *arg);
static int plugin_about(const se_host_api_t *host, void *arg);

static const se_plugin_desc_t s_rot13_descriptor = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_DOC_MUTATE | SE_CAP_HAS_ABOUT,
    "ROT13",
    "Rotate letters by 13",
    plugin_execute,
    plugin_about,
    NULL,
    NULL
};

const se_plugin_desc_t *se_plugin_get_descriptor(void)
{
    return &s_rot13_descriptor;
}

SE_PLUGIN_DECLARE_VERSION_META(SE_LNX_PLUG_VER_ROT13_STR,
                               SE_LNX_PLUG_VER_ROT13_META)

static int plugin_about(const se_host_api_t *host, void *arg)
{
    (void)arg;
    if (!host) return SE_PLUGIN_ERR;
    if (host->modal_alert) {
        host->modal_alert("ROT13 Text Cipher Plugin",
            "Plugin Name : ROT13.SO  v" SE_LNX_PLUG_VER_ROT13_STR
            " (Linux x86_64)",
            "Reversible Caesar cipher transform.");
    }
    return SE_PLUGIN_OK;
}

void rot13_transform_buffer(char *buf, uint16_t len)
{
    uint16_t i;
    if (!buf || len == 0) return;
    for (i = 0; i < len; i++) {
        char c = buf[i];
        if (c >= 'a' && c <= 'z') {
            buf[i] = (char)('a' + (c - 'a' + 13) % 26);
        } else if (c >= 'A' && c <= 'Z') {
            buf[i] = (char)('A' + (c - 'A' + 13) % 26);
        }
    }
}

static void rot13_transform_line(const se_host_api_t *host, uint16_t row)
{
    char buf[ROT13_LINE_MAX];
    uint16_t len;
    if (!host || !host->fetch_line || !host->store_line) return;
    len = host->fetch_line(row, buf, sizeof(buf));
    if (len == 0) return;
    rot13_transform_buffer(buf, len);
    host->store_line(row, buf);
}

static int plugin_execute(const se_host_api_t *host, void *arg)
{
    uint16_t r1 = 0, c1 = 0, r2 = 0, c2 = 0;
    uint16_t total, r;

    (void)arg;
    if (!host) return SE_PLUGIN_ERR;

    total = host->get_total_lines ? host->get_total_lines() : 0;
    if (total == 0) return SE_PLUGIN_OK;

    if (host->get_block_bounds && host->get_block_bounds(&r1, &c1, &r2, &c2)) {
        if (r2 >= total) r2 = (uint16_t)(total - 1);
        for (r = r1; r <= r2 && r < total; r++) {
            rot13_transform_line(host, r);
        }
    } else {
        uint16_t cur_row = host->cur_doc_row ? *host->cur_doc_row : 0;
        if (cur_row >= total) cur_row = (uint16_t)(total - 1);
        rot13_transform_line(host, cur_row);
    }

    if (host->set_status_msg) {
        host->set_status_msg("ROT13 Cipher Applied");
    }
    if (host->redraw_screen) {
        host->redraw_screen();
    }
    return SE_PLUGIN_DOC_MOD;
}
