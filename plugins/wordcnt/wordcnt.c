/*==============================================================================
 * WORDCNT.C: Native Linux Dynamic Shared Object Word Count Plugin
 *
 * Purpose:
 *   Plugin entry point exporting se_plugin_get_descriptor. Computes document
 *   statistics (lines, words, characters) using se_host_api_t and displays
 *   a summary modal dialog.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <stdio.h>
#include <string.h>
#include "wordcnt.h"
#include "../ver_gen/ver_linux_wordcnt.h"

#define WORDCNT_LINE_MAX 256

static int plugin_execute(const se_host_api_t *host, void *arg);
static int plugin_about(const se_host_api_t *host, void *arg);

static const se_plugin_desc_t s_wordcnt_descriptor = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_MODAL_UI | SE_CAP_HAS_ABOUT,
    "WORDCNT",
    "Modal Dialog Summary",
    plugin_execute,
    plugin_about,
    NULL,
    NULL
};

const se_plugin_desc_t *se_plugin_get_descriptor(void)
{
    return &s_wordcnt_descriptor;
}

SE_PLUGIN_DECLARE_VERSION_META(SE_LNX_PLUG_VER_WORDCNT_STR,
                               SE_LNX_PLUG_VER_WORDCNT_META)

static int plugin_about(const se_host_api_t *host, void *arg)
{
    (void)arg;
    if (!host) return SE_PLUGIN_ERR;
    if (host->modal_alert) {
        host->modal_alert("About WORDCNT",
            "Word, line and character counter",
            "Version " SE_LNX_PLUG_VER_WORDCNT_STR " (Shared Lib Plugin)");
    }
    return SE_PLUGIN_OK;
}

static int plugin_execute(const se_host_api_t *host, void *arg)
{
    uint16_t total = 0, r;
    uint32_t words = 0;
    uint32_t chars = 0;
    char buf[WORDCNT_LINE_MAX];
    char msg1[64];
    char msg2[64];

    (void)arg;
    if (!host) return SE_PLUGIN_ERR;

    if (host->get_total_lines) {
        total = host->get_total_lines();
    }

    for (r = 0; r < total; r++) {
        uint16_t len = 0;
        const char *p;
        int in_word = 0;

        if (host->fetch_line) {
            len = host->fetch_line(r, buf, sizeof(buf));
        }
        chars += len;
        p = buf;
        while (*p) {
            if ((unsigned char)*p > ' ') {
                if (!in_word) {
                    words++;
                    in_word = 1;
                }
            } else {
                in_word = 0;
            }
            p++;
        }
    }

    snprintf(msg1, sizeof(msg1), "Lines: %u    Words: %u",
             (unsigned)total, (unsigned)words);
    snprintf(msg2, sizeof(msg2), "Characters: %u", (unsigned)chars);

    if (host->modal_alert) {
        host->modal_alert("Word Count", msg1, msg2);
    }

    return SE_PLUGIN_OK;
}
