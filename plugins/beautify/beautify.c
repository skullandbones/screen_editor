/*==============================================================================
 * BEAUTIFY.C: Native Linux Dynamic Shared Object Assembly Beautifier Plugin
 *
 * Purpose:
 *   Plugin entry point exporting se_plugin_get_descriptor. Reformats Z80
 *   assembly lines of the active block (or the whole document when no block
 *   is selected) via se_host_api_t only; no private editor access.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include "beautify.h"
#include "../ver_gen/ver_linux_beautify.h"

#define BF_LINE_MAX 256

static int plugin_execute(const se_host_api_t *host, void *arg);
static int plugin_about(const se_host_api_t *host, void *arg);

static const se_plugin_desc_t s_bf_descriptor = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_DOC_MUTATE | SE_CAP_HAS_ABOUT,
    "BEAUTIFY",
    "Z80 Assembly Code Formatter & Column Align",
    plugin_execute,
    plugin_about,
    NULL,
    NULL
};

const se_plugin_desc_t *se_plugin_get_descriptor(void)
{
    return &s_bf_descriptor;
}

SE_PLUGIN_DECLARE_VERSION_META(SE_LNX_PLUG_VER_BEAUTIFY_STR,
                               SE_LNX_PLUG_VER_BEAUTIFY_META)

static int plugin_about(const se_host_api_t *host, void *arg)
{
    (void)arg;
    if (!host) return SE_PLUGIN_ERR;
    host->modal_alert("About Beautify",
        "Plugin Name : BEAUTIFY.SO  v" SE_LNX_PLUG_VER_BEAUTIFY_STR
        " (Linux x86_64)",
        "Columns     : label 0, opcode 8, operand 16, comment 32");
    return SE_PLUGIN_OK;
}

static void beautify_line(const se_host_api_t *host, uint16_t row)
{
    char src[BF_LINE_MAX];
    char dst[BF_LINE_MAX];
    char label[24], mnem[16], ops[48], comm[80];
    uint16_t len;

    len = host->fetch_line(row, src, sizeof(src));
    if (len == 0) return;

    bf_parse_asm_line(src, label, sizeof(label), mnem, sizeof(mnem),
                      ops, sizeof(ops), comm, sizeof(comm));
    bf_align_columns(dst, sizeof(dst), label, mnem, ops, comm);
    host->store_line(row, dst);
}

static int plugin_execute(const se_host_api_t *host, void *arg)
{
    uint16_t r1 = 0, c1 = 0, r2 = 0, c2 = 0;
    uint16_t total, r;

    (void)arg;
    if (!host) return SE_PLUGIN_ERR;

    total = host->get_total_lines();
    if (total == 0) return SE_PLUGIN_OK;

    if (host->get_block_bounds(&r1, &c1, &r2, &c2)) {
        if (r2 >= total) r2 = (uint16_t)(total - 1);
    } else {
        r1 = 0;
        r2 = (uint16_t)(total - 1);
    }

    for (r = r1; r <= r2 && r < total; r++) {
        beautify_line(host, r);
    }

    host->set_status_msg("Beautify complete");
    host->redraw_screen();
    return SE_PLUGIN_DOC_MOD;
}
