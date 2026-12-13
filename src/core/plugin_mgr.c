/*==============================================================================
 * PLUGIN_MGR.C: Core Subsystem - Far RAM Plugin Manager & Host API Bridge
 *
 * Purpose:
 *   Implements the plugin registry table, dynamic PRL/OVL slot allocation,
 *   Host API vector registration, and Plugin Manager user interface.
 *   C semantic equivalent to src/core/plugin_mgr.asm.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include <stdio.h>
#include "../include/config.h"
#include "../include/buffer.h"
#include "../include/ui.h"
#include "../include/ui_modal.h"
#include "../include/plugin.h"
#include "../include/editor.h"
#include "../include/block.h"
#include "../include/file_io.h"
#include "../include/ui_browser.h"
#include "../include/hal.h"
#ifdef __CPM__
#include <cpm.h>
#else
#include <unistd.h>
#include <dlfcn.h>
#include <sys/stat.h>
#endif

#ifndef __CPM__
/* Global block normalized coordinates needed by host API */
extern uint16_t g_norm_start_row;
extern uint16_t g_norm_start_col;
extern uint16_t g_norm_end_row;
extern uint16_t g_norm_end_col;

/* Linux Plugin Slot Tracking */
typedef struct {
    plugin_entry_t           entry;
    void                    *dl_handle;
    const se_plugin_desc_t  *desc;
    char                     so_path[256];
    char                     version[16];
    uint8_t                  is_builtin;
    size_t                   file_size;
} linux_plugin_slot_t;

static linux_plugin_slot_t s_linux_slots[PLUGIN_MAX_SLOTS];
static uint8_t             s_plugin_count = 0;
static char                s_plugin_search_path[256] = "plugins:./plugins:.";
static uint8_t             s_plugin_auto_probe = 0;

/* Host API Implementation */
static uint16_t host_api_fetch_line(uint16_t row, char *dest, size_t max_len)
{
    if (row >= g_doc_total_lines || !dest || max_len == 0) return 0;
    if (g_active_line_valid && g_active_line_row == row) {
        size_t len = g_active_line_len;
        if (len >= max_len) len = max_len - 1;
        memcpy(dest, g_active_line_buf, len);
        dest[len] = '\0';
        return (uint16_t)len;
    }
    return fetch_line_to_buffer(row, dest, max_len);
}

static int host_api_store_line(uint16_t row, const char *src)
{
    if (row >= g_doc_total_lines) return -1;
    commit_active_line();
    checkout_active_line(row);
    if (src) {
        size_t len = strlen(src);
        if (len > MAX_ACTIVE_PAYLOAD) len = MAX_ACTIVE_PAYLOAD;
        memcpy(g_active_line_buf, src, len);
        g_active_line_buf[len] = '\0';
        g_active_line_len = (uint16_t)len;
    } else {
        g_active_line_buf[0] = '\0';
        g_active_line_len = 0;
    }
    g_active_line_dirty = 1;
    g_doc_modified = 1;
    commit_active_line();
    return 0;
}

static int host_api_insert_line(uint16_t row, const char *src)
{
    if (row > g_doc_total_lines) return -1;
    if (insert_blank_line(row) != 0) return -1;
    if (src && src[0] != '\0') {
        return host_api_store_line(row, src);
    }
    return 0;
}

static int host_api_delete_line(uint16_t row)
{
    if (row >= g_doc_total_lines) return -1;
    return delete_doc_row(row);
}

static void host_api_clear_document(void)
{
    commit_active_line();
    buffer_init();
}

static uint16_t host_api_get_total_lines(void)
{
    return g_doc_total_lines;
}

static void host_api_get_cursor(uint16_t *row, uint16_t *col)
{
    if (row) *row = g_cur_doc_row;
    if (col) *col = g_cur_col;
}

static void host_api_set_cursor(uint16_t row, uint16_t col)
{
    if (row >= g_doc_total_lines) {
        row = g_doc_total_lines ? (uint16_t)(g_doc_total_lines - 1) : 0;
    }
    g_cur_doc_row = row;
    g_cur_col = col;
    checkout_active_line(row);
    g_need_status_render = 1;
}

static void host_api_get_geometry(uint8_t *rows, uint8_t *cols)
{
    if (rows) *rows = g_active_rows;
    if (cols) *cols = g_active_cols;
}

static void host_api_putc(char c)
{
    hal_console_putc(c);
}

static void host_api_print_str(const char *str)
{
    if (str) hal_console_puts(str);
}

static int host_api_get_key(void)
{
    return hal_console_getkey();
}

static int host_api_check_key(void)
{
    return hal_console_check_key();
}

static void host_api_locate(uint8_t row, uint8_t col)
{
    hal_console_locate(row, col);
}

static void host_api_hide_cursor(void)
{
    hal_console_hide_cursor();
}

static void host_api_show_cursor(void)
{
    hal_console_show_cursor();
}

static void host_api_set_status_msg(const char *msg)
{
    if (msg) {
        strncpy(g_status_msg, msg, sizeof(g_status_msg) - 1);
        g_status_msg[sizeof(g_status_msg) - 1] = '\0';
    } else {
        g_status_msg[0] = '\0';
    }
    g_need_status_render = 1;
}

static void host_api_redraw_screen(void)
{
    g_need_screen_render = 1;
    g_need_status_render = 1;
    render_screen();
}

static void host_api_render_status_bar(void)
{
    g_need_status_render = 1;
    render_status_bar();
}

static void host_api_modal_alert(const char *title, const char *msg1,
                                 const char *msg2)
{
    modal_alert(title, msg1, msg2);
}

static int host_api_modal_confirm(const char *title, const char *msg,
                                  const char *btn1, const char *btn2)
{
    return modal_confirm(title, msg, btn1, btn2);
}

static int host_api_get_block_bounds(uint16_t *r1, uint16_t *c1,
                                     uint16_t *r2, uint16_t *c2)
{
    if (g_block_mode == BLOCK_MODE_OFF) return 0;
    normalize_block_bounds();
    if (r1) *r1 = g_norm_start_row;
    if (c1) *c1 = g_norm_start_col;
    if (r2) *r2 = g_norm_end_row;
    if (c2) *c2 = g_norm_end_col;
    return 1;
}

static const char *host_api_get_doc_filename(void)
{
    return g_current_filename;
}

static int host_api_save_file_dialog(char *dest, size_t max_len)
{
    return ui_browser_save_dialog(dest, max_len);
}

static const se_host_api_t s_host_api = {
    sizeof(se_host_api_t),
    SE_PLUGIN_ABI_VERSION,
    0,
    host_api_fetch_line,
    host_api_store_line,
    host_api_insert_line,
    host_api_delete_line,
    host_api_clear_document,
    host_api_get_total_lines,
    g_active_line_buf,
    &g_active_line_len,
    &g_cur_doc_row,
    &g_cur_col,
    &g_doc_modified,
    host_api_get_cursor,
    host_api_set_cursor,
    host_api_get_geometry,
    host_api_putc,
    host_api_print_str,
    host_api_get_key,
    host_api_check_key,
    host_api_locate,
    host_api_hide_cursor,
    host_api_show_cursor,
    host_api_set_status_msg,
    host_api_redraw_screen,
    host_api_render_status_bar,
    host_api_modal_alert,
    host_api_modal_confirm,
    host_api_get_block_bounds,
    host_api_get_doc_filename,
    host_api_save_file_dialog
};

static void safe_copy_name8(char *dest, const char *src)
{
    size_t i = 0;
    if (!dest || !src) return;
    while (i < 7 && src[i] != '\0') {
        dest[i] = src[i];
        i++;
    }
    dest[i] = '\0';
}

void plugin_init_registry(void)
{
    memset(s_linux_slots, 0, sizeof(s_linux_slots));
    s_plugin_count = 0;
}

const plugin_entry_t *plugin_get_entry(uint8_t slot)
{
    if (slot < PLUGIN_MAX_SLOTS && s_linux_slots[slot].entry.active) {
        return &s_linux_slots[slot].entry;
    }
    return NULL;
}

const se_plugin_desc_t *plugin_get_so_desc(uint8_t slot)
{
    if (slot < PLUGIN_MAX_SLOTS && s_linux_slots[slot].entry.active) {
        return s_linux_slots[slot].desc;
    }
    return NULL;
}

int plugin_load_so_into_slot(uint8_t slot, const char *so_path)
{
    void *handle;
    se_plugin_get_desc_fn get_desc;
    const se_plugin_desc_t *desc;
    const char *err;

    if (slot >= PLUGIN_MAX_SLOTS || !so_path || so_path[0] == '\0') {
        return -1;
    }

    dlerror();
    handle = dlopen(so_path, RTLD_NOW | RTLD_LOCAL);
    if (!handle) {
        return -1;
    }

    dlerror();
    get_desc = (se_plugin_get_desc_fn)dlsym(handle, SE_PLUGIN_ENTRY_SYM);
    err = dlerror();
    if (err != NULL || !get_desc) {
        dlclose(handle);
        return -1;
    }

    desc = get_desc();
    if (!desc || desc->magic != SE_PLUGIN_MAGIC ||
        desc->abi_version != SE_PLUGIN_ABI_VERSION || !desc->execute) {
        dlclose(handle);
        return -1;
    }

    if (s_linux_slots[slot].dl_handle) {
        dlclose(s_linux_slots[slot].dl_handle);
        s_linux_slots[slot].dl_handle = NULL;
    }

    s_linux_slots[slot].dl_handle = handle;
    s_linux_slots[slot].desc = desc;
    strncpy(s_linux_slots[slot].so_path, so_path,
            sizeof(s_linux_slots[slot].so_path) - 1);
    s_linux_slots[slot].so_path[sizeof(s_linux_slots[slot].so_path) - 1] = '\0';
    s_linux_slots[slot].is_builtin = 0;

    {
        se_plugin_get_ver_fn get_ver;
        const char *ver_str = NULL;
        dlerror();
        get_ver = (se_plugin_get_ver_fn)dlsym(handle, SE_PLUGIN_VER_SYM);
        if (dlerror() == NULL && get_ver) {
            ver_str = get_ver();
        }
        if (ver_str && ver_str[0]) {
            strncpy(s_linux_slots[slot].version, ver_str,
                    sizeof(s_linux_slots[slot].version) - 1);
            s_linux_slots[slot].version[
                sizeof(s_linux_slots[slot].version) - 1
            ] = '\0';
        } else {
            strcpy(s_linux_slots[slot].version, "--");
        }
    }

    struct stat st;
    if (stat(so_path, &st) == 0) {
        s_linux_slots[slot].file_size = (size_t)st.st_size;
    } else {
        s_linux_slots[slot].file_size = 0;
    }

    memset(&s_linux_slots[slot].entry, 0, sizeof(plugin_entry_t));
    safe_copy_name8(s_linux_slots[slot].entry.name, desc->name);
    s_linux_slots[slot].entry.slot_id = slot;
    s_linux_slots[slot].entry.capabilities = desc->capabilities;
    s_linux_slots[slot].entry.active = 1;

    return slot;
}

int plugin_load_so(const char *so_path)
{
    uint8_t slot;
    if (!so_path || so_path[0] == '\0') return -1;

    for (slot = 0; slot < PLUGIN_MAX_SLOTS; slot++) {
        if (!s_linux_slots[slot].entry.active) {
            return plugin_load_so_into_slot(slot, so_path);
        }
    }
    return -1;
}

static int plugin_resolve_so_path(const char *name, char *out_path,
                                  size_t out_size)
{
    char base[64];
    char search_copy[256];
    char *dir;
    char *dot;
    int j;

    if (!name || name[0] == '\0' || !out_path || out_size == 0) return -1;

    /* 1. If path contains slash, probe directly */
    if (strchr(name, '/')) {
        if (access(name, R_OK) == 0) {
            strncpy(out_path, name, out_size - 1);
            out_path[out_size - 1] = '\0';
            return 0;
        }
        return -1;
    }

    /* Extract base name (strip extension and convert to lowercase) */
    strncpy(base, name, sizeof(base) - 1);
    base[sizeof(base) - 1] = '\0';
    dot = strrchr(base, '.');
    if (dot) *dot = '\0';
    for (j = 0; base[j]; j++) {
        if (base[j] >= 'A' && base[j] <= 'Z') {
            base[j] = (char)(base[j] + 32);
        }
    }

    /* 2. Search directories in s_plugin_search_path */
    strncpy(search_copy, s_plugin_search_path, sizeof(search_copy) - 1);
    search_copy[sizeof(search_copy) - 1] = '\0';

    dir = strtok(search_copy, ":");
    while (dir) {
        char probe[256];
        while (*dir == ' ' || *dir == '\t') dir++;
        char *end = dir + strlen(dir);
        while (end > dir && (*(end - 1) == ' ' || *(end - 1) == '\t')) {
            end--;
            *end = '\0';
        }
        if (*dir != '\0') {
            if (strstr(name, ".so")) {
                snprintf(probe, sizeof(probe), "%s/%s", dir, name);
                if (access(probe, R_OK) == 0) {
                    strncpy(out_path, probe, out_size - 1);
                    out_path[out_size - 1] = '\0';
                    return 0;
                }
            }
            snprintf(probe, sizeof(probe), "%s/%s.so", dir, base);
            if (access(probe, R_OK) == 0) {
                strncpy(out_path, probe, out_size - 1);
                out_path[out_size - 1] = '\0';
                return 0;
            }
        }
        dir = strtok(NULL, ":");
    }

    return -1;
}

int plugin_cfg_save(void)
{
    const char *cfg_path = "plugins/PLUGIN.CFG";
    FILE *fp;
    uint8_t i;

    if (access("plugins", F_OK) != 0) {
        cfg_path = "PLUGIN.CFG";
    }

    fp = fopen(cfg_path, "w");
    if (!fp) {
        fp = fopen("PLUGIN.CFG", "w");
    }
    if (!fp) return -1;

    fprintf(fp, "# Linux Screen Editor (SE) Plugin Configuration\n");
    fprintf(fp, "SEARCH_PATH=%s\n", s_plugin_search_path);
    fprintf(fp, "AUTO_PROBE=%u\n\n", s_plugin_auto_probe ? 1 : 0);

    for (i = 0; i < PLUGIN_MAX_SLOTS; i++) {
        if (s_linux_slots[i].entry.active &&
            s_linux_slots[i].so_path[0] != '\0') {
            const char *p = strrchr(s_linux_slots[i].so_path, '/');
            const char *fname = p ? (p + 1) : s_linux_slots[i].so_path;
            fprintf(fp, "SLOT%u=%s\n", (unsigned)i, fname);
        } else {
            fprintf(fp, "SLOT%u=\n", (unsigned)i);
        }
    }

    fclose(fp);
    return 0;
}

int plugin_load_by_name(const char *filename)
{
    uint8_t slot;
    char probe_path[256];

    if (!filename || filename[0] == '\0') {
        return -1;
    }

    /* Check if already active in registry */
    for (slot = 0; slot < PLUGIN_MAX_SLOTS; slot++) {
        if (s_linux_slots[slot].entry.active &&
            strncmp(s_linux_slots[slot].entry.name, filename, 8) == 0) {
            return slot;
        }
    }

    if (plugin_resolve_so_path(filename, probe_path,
                               sizeof(probe_path)) == 0) {
        return plugin_load_so(probe_path);
    }

    /* Fallback: allocate inactive slot */
    for (slot = 0; slot < PLUGIN_MAX_SLOTS; slot++) {
        if (!s_linux_slots[slot].entry.active) {
            memset(s_linux_slots[slot].entry.name, 0,
                   sizeof(s_linux_slots[slot].entry.name));
            safe_copy_name8(s_linux_slots[slot].entry.name, filename);
            s_linux_slots[slot].entry.slot_id = slot;
            s_linux_slots[slot].entry.active = 1;
            s_linux_slots[slot].entry.capabilities = CAP_FAR_EXEC |
                                                   CAP_DOC_MUTATE;
            s_plugin_count++;
            return slot;
        }
    }
    return -1;
}

void plugin_autoload_mgr(void)
{
    FILE *fp = fopen("plugins/PLUGIN.CFG", "r");
    if (!fp) {
        fp = fopen("PLUGIN.CFG", "r");
    }
    if (!fp) {
        return;
    }
    char line[128];
    while (fgets(line, sizeof(line), fp)) {
            char *p = line;
            while (*p == ' ' || *p == '\t') p++;
            if (*p == '#' || *p == ';' || *p == '\r' ||
                *p == '\n' || *p == '\0') {
                continue;
            }
            if (strncmp(p, "SEARCH_PATH=", 12) == 0) {
                char *val = p + 12;
                char *end = val + strlen(val);
                while (end > val && (*(end - 1) == '\r' ||
                                     *(end - 1) == '\n' ||
                                     *(end - 1) == ' ' ||
                                     *(end - 1) == '\t')) {
                    end--;
                    *end = '\0';
                }
                if (strcmp(val, "default") == 0 || *val == '\0') {
                    strncpy(s_plugin_search_path, "plugins:./plugins:.",
                            sizeof(s_plugin_search_path) - 1);
                } else {
                    strncpy(s_plugin_search_path, val,
                            sizeof(s_plugin_search_path) - 1);
                }
                s_plugin_search_path[sizeof(s_plugin_search_path) - 1] = '\0';
                continue;
            }
            if (strncmp(p, "AUTO_PROBE=", 11) == 0) {
                char *val = p + 11;
                while (*val == ' ' || *val == '\t') val++;
                s_plugin_auto_probe = (*val == '1' || *val == 'y' ||
                                       *val == 'Y') ? 1 : 0;
                continue;
            }
            if (strncmp(p, "SLOT", 4) == 0 && p[4] >= '0' && p[4] <= '9') {
                uint8_t slot = (uint8_t)(p[4] - '0');
                char *eq = p + 5;
                if (*eq >= '0' && *eq <= '9') {
                    slot = (uint8_t)(slot * 10 + (uint8_t)(*eq - '0'));
                    eq++;
                }
                if (*eq == '=' && slot < PLUGIN_MAX_SLOTS) {
                    char *name = eq + 1;
                    char *end = name + strlen(name);
                    char *comma;
                    char resolved[256];
                    while (end > name && (*(end - 1) == '\r' ||
                                          *(end - 1) == '\n' ||
                                          *(end - 1) == ' ' ||
                                          *(end - 1) == '\t' ||
                                          *(end - 1) == 0x1A)) {
                        end--;
                        *end = '\0';
                    }
                    comma = strchr(name, ',');
                    if (comma) {
                        *comma = '\0';
                        end = comma;
                        while (end > name && (*(end - 1) == ' ' ||
                                              *(end - 1) == '\t')) {
                            end--;
                            *end = '\0';
                        }
                    }
                    if (*name != '\0') {
                        if (plugin_resolve_so_path(name, resolved,
                                                   sizeof(resolved)) == 0) {
                            plugin_load_so_into_slot(slot, resolved);
                        }
                    }
                }
            }
        }
        fclose(fp);

    if (s_plugin_auto_probe) {
        char resolved[256];
        /* Probe for wordcnt.so if slot 0 is empty */
        if (!s_linux_slots[0].entry.active) {
            if (plugin_resolve_so_path("wordcnt.so", resolved,
                                       sizeof(resolved)) == 0) {
                plugin_load_so_into_slot(0, resolved);
            }
        }
        /* Probe for rot13.so if slot 1 is empty */
        if (!s_linux_slots[1].entry.active) {
            if (plugin_resolve_so_path("rot13.so", resolved,
                                       sizeof(resolved)) == 0) {
                plugin_load_so_into_slot(1, resolved);
            }
        }
        /* Probe for beautify.so if slot 2 is empty */
        if (!s_linux_slots[2].entry.active) {
            if (plugin_resolve_so_path("beautify.so", resolved,
                                       sizeof(resolved)) == 0) {
                plugin_load_so_into_slot(2, resolved);
            }
        }
        /* Probe for markdown.so if slot 3 is empty */
        if (!s_linux_slots[3].entry.active) {
            if (plugin_resolve_so_path("markdown.so", resolved,
                                       sizeof(resolved)) == 0) {
                plugin_load_so_into_slot(3, resolved);
            }
        }
    }
}

void plugin_unload_slot(uint8_t slot)
{
    if (slot < PLUGIN_MAX_SLOTS && s_linux_slots[slot].entry.active) {
        if (s_linux_slots[slot].dl_handle) {
            dlclose(s_linux_slots[slot].dl_handle);
            s_linux_slots[slot].dl_handle = NULL;
        }
        s_linux_slots[slot].desc = NULL;
        s_linux_slots[slot].entry.active = 0;
        s_linux_slots[slot].is_builtin = 0;
        s_linux_slots[slot].file_size = 0;
        s_linux_slots[slot].so_path[0] = '\0';
        s_linux_slots[slot].entry.name[0] = '\0';
        if (s_plugin_count > 0) {
            s_plugin_count--;
        }
    }
}

void plugin_cleanup(void)
{
    uint8_t slot;
    for (slot = 0; slot < PLUGIN_MAX_SLOTS; slot++) {
        plugin_unload_slot(slot);
    }
}

int plugin_exec_slot(uint8_t slot, uint8_t action)
{
    int res = 0;
    if (slot >= PLUGIN_MAX_SLOTS || !s_linux_slots[slot].entry.active ||
        !s_linux_slots[slot].desc) {
        return -1;
    }

    if (action == 0) {
        if (s_linux_slots[slot].desc->execute) {
            res = s_linux_slots[slot].desc->execute(&s_host_api, NULL);
        }
    } else if (action == 1) {
        if (s_linux_slots[slot].desc->about) {
            res = s_linux_slots[slot].desc->about(&s_host_api, NULL);
        } else {
            char desc_buf[64];
            snprintf(desc_buf, sizeof(desc_buf), "About %s",
                     s_linux_slots[slot].desc->name);
            modal_alert(desc_buf, s_linux_slots[slot].desc->description,
                        "Native Linux Dynamic Shared Object");
        }
    } else if (action == 2) {
        if (s_linux_slots[slot].desc->config) {
            res = s_linux_slots[slot].desc->config(&s_host_api, NULL);
        } else {
            modal_alert("Configuration",
                        "This plugin has no configurable settings.",
                        "Default parameters are active.");
        }
    }

    if (res == SE_PLUGIN_DOC_MOD) {
        g_is_splash_screen = 0;
        g_need_screen_render = 1;
        g_need_status_render = 1;
    } else if (res == SE_PLUGIN_LINE_MOD) {
        g_need_line_render = 1;
        g_need_status_render = 1;
    }

    return res;
}

void plugin_manager_ui(void)
{
    uint8_t selected = 0;
    uint8_t scroll_top = 0;
    uint8_t i;
    char line_bufs[24][80];
    const char *lines[24];

    hal_console_hide_cursor();

    while (1) {
        size_t active_count = 0;
        uint8_t vis_rows = (g_active_rows >= 32) ? PLUGIN_MAX_SLOTS : 8;
        uint8_t total_lines = (uint8_t)(8 + vis_rows);

        if (vis_rows >= PLUGIN_MAX_SLOTS) {
            scroll_top = 0;
        } else if (selected < scroll_top) {
            scroll_top = selected;
        } else if (selected >= (uint8_t)(scroll_top + vis_rows)) {
            scroll_top = (uint8_t)(selected - vis_rows + 1);
        }

        for (i = 0; i < PLUGIN_MAX_SLOTS; i++) {
            if (s_linux_slots[i].entry.active) {
                active_count++;
            }
        }

        snprintf(line_bufs[0], sizeof(line_bufs[0]),
            "              SE - Plugin Manager "
            "(64-Bit Dynamic Shared Objects)");
        line_bufs[1][0] = '\0';
        snprintf(line_bufs[2], sizeof(line_bufs[2]),
                 "   Search: [%-32.32s]               Loaded: [%u/16]",
                 s_plugin_search_path, (unsigned)active_count);
        line_bufs[3][0] = '\0';
        snprintf(line_bufs[4], sizeof(line_bufs[4]),
            "  Slot  Plugin Name  Ver    Type Size    Exec Mode  "
            "Capabilities  Status  ");
        snprintf(line_bufs[5], sizeof(line_bufs[5]),
            "  -----+------------+------+----+-------+----------+"
            "-------------+--------");

        for (i = 0; i < vis_rows; i++) {
            uint8_t idx = (uint8_t)(scroll_top + i);
            if (s_linux_slots[idx].entry.active) {
                const char *name_str = (s_linux_slots[idx].desc &&
                                        s_linux_slots[idx].desc->name[0]) ?
                                       s_linux_slots[idx].desc->name :
                                       s_linux_slots[idx].entry.name;
                const char *ver_str = s_linux_slots[idx].version[0] ?
                                      s_linux_slots[idx].version : "--";
                const char *type_str = s_linux_slots[idx].is_builtin ?
                                       "BLTN" : "SO";
                const char *mode_str = s_linux_slots[idx].is_builtin ?
                                       "BUILTIN" : "SHARED LIB";
                char size_str[24] = "--";
                if (s_linux_slots[idx].file_size > 0) {
                    snprintf(size_str, sizeof(size_str), "%luB",
                             (unsigned long)s_linux_slots[idx].file_size);
                }
                const char *cap_str = "Standard";
                if (s_linux_slots[idx].desc) {
                    uint16_t caps = s_linux_slots[idx].desc->capabilities;
                    if ((caps & 0x0004) && (caps & 0x0008)) {
                        cap_str = "Doc, Modal";
                    } else if (caps & 0x0004) {
                        cap_str = "Doc Mutate";
                    } else if (caps & 0x0008) {
                        cap_str = "Modal UI";
                    } else if (caps & 0x0001) {
                        cap_str = "Filter";
                    } else if (caps & 0x0002) {
                        cap_str = "Read Only";
                    }
                }
                snprintf(line_bufs[6 + i], sizeof(line_bufs[6 + i]),
                         "  %c[%02u] %-12.12s %-6.6s %-4.4s %-7.7s "
                         "%-10.10s %-13.13s [Ready] ",
                         (idx == selected) ? '>' : ' ',
                         (unsigned)idx,
                         name_str,
                         ver_str,
                         type_str,
                         size_str,
                         mode_str,
                         cap_str);
            } else {
                snprintf(line_bufs[6 + i], sizeof(line_bufs[6 + i]),
                         "  %c[%02u] %-12.12s %-6.6s %-4.4s %-7.7s "
                         "%-10.10s %-13.13s [Free]  ",
                         (idx == selected) ? '>' : ' ',
                         (unsigned)idx,
                         "(empty slot)",
                         "--",
                         "--",
                         "--",
                         "--",
                         "--");
            }
        }

        line_bufs[6 + vis_rows][0] = '\0';
        snprintf(line_bufs[7 + vis_rows], sizeof(line_bufs[7 + vis_rows]),
            " [Up/Dn]=Sel   [L]=Load   [U]=Unload   [P]=Path   "
            "[S]=Save Config   [Q]=Exit");

        for (i = 0; i < total_lines; i++) {
            lines[i] = line_bufs[i];
        }
        render_tier1_workspace_screen(lines, total_lines, 75);

        int k;
        while ((k = hal_console_getkey()) <= 0) {
            usleep(5000);
        }

        if (k == KEY_ESC || k == 'q' || k == 'Q') {
            if (k == KEY_ESC) {
                while (hal_console_getkey() > 0) {
                    /* Drain trailing escape bytes */
                }
            }
            break;
        }

        if (k == KEY_UP) {
            selected = (selected == 0) ?
                       (PLUGIN_MAX_SLOTS - 1) : (selected - 1);
        } else if (k == KEY_DOWN) {
            selected = (selected + 1) % PLUGIN_MAX_SLOTS;
        } else if (k >= '0' && k <= '9') {
            selected = (uint8_t)(k - '0');
        } else if (k == 'u' || k == 'U') {
            plugin_unload_slot(selected);
        } else if (k == 'l' || k == 'L') {
            char path_buf[256] = "";
            if (ui_browser_load_plugin_dialog(path_buf,
                                              sizeof(path_buf)) == MODAL_RES_OK
                && path_buf[0] != '\0') {
                char resolved[256];
                const char *to_load = path_buf;
                if (plugin_resolve_so_path(path_buf, resolved,
                                           sizeof(resolved)) == 0) {
                    to_load = resolved;
                }
                if (plugin_load_so_into_slot(selected, to_load) < 0) {
                    modal_alert("Load Failed", "Could not load shared object.",
                                dlerror());
                }
            }
        } else if (k == 'p' || k == 'P') {
            char path_buf[256];
            strncpy(path_buf, s_plugin_search_path, sizeof(path_buf) - 1);
            path_buf[sizeof(path_buf) - 1] = '\0';
            if (modal_prompt_text("Edit Search Path", "Enter search path:",
                                  path_buf, sizeof(path_buf)) == MODAL_RES_OK) {
                if (path_buf[0] != '\0') {
                    strncpy(s_plugin_search_path, path_buf,
                            sizeof(s_plugin_search_path) - 1);
                    s_plugin_search_path[sizeof(s_plugin_search_path) - 1] =
                        '\0';
                }
            }
        } else if (k == 's' || k == 'S') {
            int res = plugin_cfg_save();
            modal_alert("Save Plugin Configuration",
                        (res == 0) ? "[Saved to PLUGIN.CFG]" :
                                     "[Error saving PLUGIN.CFG]",
                        NULL);
        } else if (k == 'a' || k == 'A') {
            if (s_linux_slots[selected].entry.active) {
                plugin_exec_slot(selected, 1);
            }
        } else if (k == KEY_ENTER || k == '\r' || k == '\n') {
            if (s_linux_slots[selected].entry.active) {
                g_need_screen_render = 1;
                g_need_status_render = 1;
                plugin_exec_slot(selected, 0);
                break;
            } else {
                char path_buf[256] = "";
                if (ui_browser_load_plugin_dialog(path_buf,
                                                  sizeof(path_buf)) ==
                    MODAL_RES_OK && path_buf[0] != '\0') {
                    char resolved[256];
                    const char *to_load = path_buf;
                    if (plugin_resolve_so_path(path_buf, resolved,
                                               sizeof(resolved)) == 0) {
                        to_load = resolved;
                    }
                    if (plugin_load_so_into_slot(selected, to_load) < 0) {
                        modal_alert("Load Failed",
                                    "Could not load shared object.",
                                    dlerror());
                    }
                }
            }
        }
    }

    g_need_screen_render = 1;
}

void show_plugin_palette_ctx(uint8_t ctx)
{
    uint8_t active_indices[PLUGIN_MAX_SLOTS];
    uint8_t num_items = 0;
    uint8_t selected = 0;
    uint8_t width = 50;
    uint8_t height;
    uint8_t top, left;
    uint8_t i;
    const char *title;

    for (i = 0; i < PLUGIN_MAX_SLOTS; i++) {
        if (s_linux_slots[i].entry.active && s_linux_slots[i].desc) {
            active_indices[num_items++] = i;
        }
    }

    if (num_items == 0) {
        modal_alert("Plugin Palette", "No plugins are currently loaded.",
                    "Use Ctrl+Z to load dynamic plugins.");
        return;
    }

    switch (ctx) {
    case PLUG_CTX_EDITOR:
        title = "        Plugins for Editor (Run Plugin)         ";
        break;
    case PLUG_CTX_SPLASH:
        title = "          All Available Installed Plugins       ";
        break;
    case PLUG_CTX_CONFIG:
        title = "       Plugins with Configurable Settings       ";
        break;
    case PLUG_CTX_MEM_INFO:
        title = "        Plugins with Far RAM Memory Usage       ";
        break;
    case PLUG_CTX_PLUGIN_MGR:
        title = "            Installed Plugin Catalog            ";
        break;
    case PLUG_CTX_HELP:
        title = "       Plugins with Embedded Documentation      ";
        break;
    default:
        title = "          All Available Installed Plugins       ";
        break;
    }

    uint8_t max_vis = (g_active_rows >= 32) ? PLUGIN_MAX_SLOTS : 8;
    uint8_t vis_rows = (num_items > max_vis) ? max_vis : num_items;
    uint8_t scroll_top = 0;

    height = (uint8_t)(vis_rows + 6);
    top = (uint8_t)(((g_active_rows - height) / 2) + 1);
    left = (uint8_t)(((g_active_cols - width) / 2) + 1);

    hal_console_hide_cursor();

    while (1) {
        if (selected < scroll_top) {
            scroll_top = selected;
        } else if (selected >= (uint8_t)(scroll_top + vis_rows)) {
            scroll_top = (uint8_t)(selected - vis_rows + 1);
        }

        modal_draw_frame(top, left, width, height, title);

        for (i = 0; i < vis_rows; i++) {
            char line_buf[128];
            uint8_t item_idx = (uint8_t)(scroll_top + i);
            uint8_t slot_idx = active_indices[item_idx];
            snprintf(line_buf, sizeof(line_buf), "%c[%02u] %-12.12s%-30.30s",
                     (item_idx == selected) ? '>' : ' ',
                     (unsigned)slot_idx,
                     s_linux_slots[slot_idx].desc->name,
                     s_linux_slots[slot_idx].desc->description);
            modal_draw_row_left(top + 3 + i, left, width, line_buf);
        }

        modal_draw_horiz_border(top + 3 + vis_rows, left, width);
        modal_draw_row_centered(top + 4 + vis_rows, left, width,
            " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ");

        int k;
        while ((k = hal_console_getkey()) <= 0) {
            usleep(5000);
        }

        if (k == KEY_ESC || k == KEY_CTRL_P || k == 'q' || k == 'Q') {
            if (k == KEY_ESC) {
                while (hal_console_getkey() > 0) {
                    /* Drain trailing escape sequence bytes */
                }
            }
            break;
        }
        if (k >= '0' && k <= '9') {
            uint8_t target_slot = (uint8_t)(k - '0');
            for (i = 0; i < num_items; i++) {
                if (active_indices[i] == target_slot) {
                    selected = i;
                    k = KEY_ENTER;
                    break;
                }
            }
        }
        if (k == KEY_ENTER || k == '\r' || k == '\n') {
            uint8_t slot_to_exec = active_indices[selected];
            g_need_screen_render = 1;
            g_need_status_render = 1;
            while (hal_console_check_key()) {
                int ch = hal_console_getkey();
                if (ch != '\r' && ch != '\n' && ch > 0) {
                    break;
                }
            }
            int res = plugin_exec_slot(slot_to_exec, 0);
            if (res == KEY_CTRL_Q || res == 17) {
                if (modal_confirm_save_changes() == MODAL_RES_OK) {
                    g_editor_exit_flag = 1;
                }
            }
            break;
        }
        if (k == KEY_UP) {
            selected = (selected == 0) ? (num_items - 1) : (selected - 1);
        } else if (k == KEY_DOWN) {
            selected = (selected + 1) % num_items;
        }
    }

    g_need_screen_render = 1;
    g_need_status_render = 1;
}

void show_plugin_palette(void)
{
    show_plugin_palette_ctx(g_is_splash_screen ? PLUG_CTX_SPLASH
                                               : PLUG_CTX_EDITOR);
}

int plugin_find_vfs(void) { return -1; }
int plugin_ensure_vfs(void) { return -1; }
int plugin_vfs_exec_cmd(uint8_t cmd, uint8_t unit, const char *path,
                        void *buf, uint16_t size, uint16_t start,
                        uint16_t end)
{
    (void)cmd; (void)unit; (void)path; (void)buf; (void)size;
    (void)start; (void)end;
    return -1;
}
uint8_t plugin_vfs_last_unit(void) { return 0xFF; }
void plugin_alert_fat_missing(void) {}
int host_c_save_plugin_ui(void) { return -1; }
int host_c_compare_plugin_ui(void) { return -1; }
int host_c_save_active_file(void) { return -1; }
int host_c_open_file_target(void) { return -1; }
#else
/*==============================================================================
 * CP/M Far RAM Plugin Manager & PRL/OVL Loader Implementation (SEC.COM)
 *============================================================================*/
extern uint8_t  g_cpm_hbios_present;
extern uint8_t  g_cpm_user_bank;
extern uint8_t  g_cpm_first_app_bank;
extern uint8_t  g_hbios_src_bank;
extern uint8_t  g_hbios_dst_bank;
extern uint16_t g_hbios_src_addr;
extern uint16_t g_hbios_dst_addr;
extern uint16_t g_hbios_len_tmp;
void hbios_do_copy_len(void);

extern uint8_t  g_plugin_registry[512];
extern uint8_t  g_plugin_far_bank;
extern uint8_t  g_plugin_is_far_exec;
extern uint8_t  g_plugin_mgr_bank;
extern uint8_t  g_plugin_mgr_loaded;
extern uint8_t  g_popup_context_id;
extern uint16_t g_far_entry_addr;
extern uint16_t g_far_de_arg;
extern uint8_t  g_far_ret_a;
extern uint8_t  g_far_ret_c;
extern uint8_t  g_far_ret_carry;
extern uint8_t  g_host_api_cols;
extern uint8_t  g_host_api_context;
extern uint8_t  g_host_api_rows;
extern uint8_t  g_host_api_mgr_slot;
extern uint8_t  tramp_far_bdos;
void hal_far_exec_call(void);

static uint8_t *reg_ent(uint8_t slot)
{
    return g_plugin_registry + ((uint16_t)slot << 5);
}

static uint8_t s_borrowed_banks[4];
static uint8_t s_borrowed_cnt = 0;
static uint8_t s_plugin_ret_code = 0;
#define s_plug_fcb g_cpm_fcb

static void copy_to_far_bank(uint8_t bank, uint16_t src, uint16_t dst,
                             uint16_t len)
{
    g_hbios_src_bank = g_cpm_user_bank;
    g_hbios_dst_bank = bank;
    g_hbios_src_addr = src;
    g_hbios_dst_addr = dst;
    g_hbios_len_tmp = len;
    hbios_do_copy_len();
}

static void init_far_bank_page0(uint8_t bank)
{
    copy_to_far_bank(bank, 0x0000, 0x0000, 256);
    g_scratch_line_buf[0] = (char)0xC3;
    *(uint16_t *)(g_scratch_line_buf + 1) = (uint16_t)&tramp_far_bdos;
    copy_to_far_bank(bank, (uint16_t)g_scratch_line_buf, 0x0005, 3);
}

static uint8_t borrow_far_bank(void)
{
    if (g_ext_bank_count < 2) {
        return 0;
    }
    g_ext_bank_count--;
    return g_ext_bank_table[g_ext_bank_count];
}

static uint8_t  s_irf_slot, s_irf_end, s_irf_sj, s_irf_ej;
static uint8_t *s_irf_ent;
static uint8_t  s_afp_i, s_afp_b, s_afp_c;

static void release_far_bank(uint8_t bank)
{
    if (bank == g_plugin_mgr_bank) {
        return;
    }
    for (s_afp_i = 0; s_afp_i < s_borrowed_cnt; s_afp_i++) {
        if (s_borrowed_banks[s_afp_i] == bank) {
            for (s_afp_c = s_afp_i; (uint8_t)(s_afp_c + 1) < s_borrowed_cnt;
                 s_afp_c++) {
                s_borrowed_banks[s_afp_c] = s_borrowed_banks[s_afp_c + 1];
            }
            s_borrowed_cnt--;
            break;
        }
    }
    if (g_ext_bank_count < 14) {
        g_ext_bank_table[g_ext_bank_count++] = bank;
    }
}

void plugin_init_registry(void)
{
    memset(g_plugin_registry, 0, 512);
    s_borrowed_cnt = 0;
    g_plugin_mgr_loaded = 0;
    g_plugin_mgr_bank = 0;
    if (!g_cpm_hbios_present) {
        return;
    }
    if (g_ext_bank_count >= 2) {
        g_plugin_mgr_bank = borrow_far_bank();
        if (g_plugin_mgr_bank != 0) {
            s_borrowed_banks[0] = g_plugin_mgr_bank;
            s_borrowed_cnt = 1;
        }
    }
}

static int is_bank_free(uint8_t bank)
{
    if (bank == g_plugin_mgr_bank) {
        return 0;
    }
    for (s_irf_slot = 0; s_irf_slot < PLUGIN_MAX_SLOTS; s_irf_slot++) {
        s_irf_ent = reg_ent(s_irf_slot);
        if (s_irf_ent[22] == SLOT_STATE_LOADED && s_irf_ent[24] == bank) {
            return 0;
        }
    }
    return 1;
}

static uint8_t alloc_far_plugin_bank(void)
{
    for (s_afp_i = 0; s_afp_i < s_borrowed_cnt; s_afp_i++) {
        s_afp_b = s_borrowed_banks[s_afp_i];
        if (is_bank_free(s_afp_b)) {
            return s_afp_b;
        }
    }
    s_afp_b = borrow_far_bank();
    if (s_afp_b != 0 && s_borrowed_cnt < 4) {
        s_borrowed_banks[s_borrowed_cnt++] = s_afp_b;
    }
    return s_afp_b;
}

static void sync_host_api_state(void)
{
    g_host_api_cols = g_active_cols;
    g_host_api_context = g_popup_context_id;
    g_host_api_rows = g_active_rows;
    g_host_api_mgr_slot = 0xFF;
#ifdef __CPM__
    if (g_current_filename[0]) {
        file_populate_fcb(g_current_filename, &g_cpm_work_fcb);
    }
#endif
}

static void exec_plugin_mgr_action(uint8_t action)
{
    sync_host_api_state();
    g_plugin_far_bank = g_plugin_mgr_bank;
    g_far_entry_addr = (uint16_t)(0x0100U + (uint16_t)action * 3U);
    hal_far_exec_call();
}

static int read_prl_header(uint8_t *hdr)
{
    bdos(26, (int)hdr);
    if (bdos(20, (int)&s_plug_fcb) != 0) return -1;
    bdos(26, (int)g_cpm_dma_buf);
    if (bdos(20, (int)&s_plug_fcb) != 0) return -1;
    return 0;
}

static int read_sectors_to_bank(uint8_t bank, uint16_t dest_addr,
                                uint16_t sectors)
{
    while (sectors > 0) {
        sectors--;
        bdos(26, (int)g_scratch_line_buf);
        if (bdos(20, (int)&s_plug_fcb) != 0) return -1;
        copy_to_far_bank(bank, (uint16_t)g_scratch_line_buf, dest_addr, 128);
        dest_addr += 128;
        if (dest_addr >= 0x8000U) break;
    }
    return 0;
}

static void close_plug_fcb(int orig_u)
{
    bdos(16, (int)&s_plug_fcb);
    bdos(32, orig_u);
    bdos(26, DEFAULT_DMA);
}

#ifdef __CPM__
static uint8_t s_pln_slot, s_pln_sclass, s_pln_suballoc, s_pln_pcnt;
static uint8_t s_pln_fbank, s_pln_bpage;
static uint16_t s_pln_psize, s_pln_bss, s_pln_laddr, s_pln_caps, s_pln_fp;
static uint16_t s_pln_pbytes, s_pln_sec, s_pln_baddr;
static uint8_t *s_pln_ent;
static int s_pln_origu;

static uint16_t s_ppc_srow, s_ppc_scol, s_ppc_stcol, s_ppc_stop, s_ppc_span;
static uint8_t  s_ppc_ismgr, s_ppc_ined, s_ppc_slot, s_ppc_act, s_ppc_modal;
#endif

static int ensure_plugin_mgr_loaded(void)
{
#ifndef __CPM__
    uint8_t *hdr = (uint8_t *)g_scratch_line_buf;
    uint16_t prog_size;
    int orig_u;
#else
#define orig_u s_pln_origu
#define prog_size s_pln_psize
#endif

    if (g_plugin_mgr_loaded) {
        return 0;
    }
    if (g_config.plugin_mode == PLUGIN_MODE_DISABLED ||
        !g_cpm_hbios_present || g_plugin_mgr_bank == 0) {
        return -1;
    }

    init_far_bank_page0(g_plugin_mgr_bank);
    file_populate_fcb("PLUGIN.PRL", &s_plug_fcb);
    orig_u = bdos(32, 0xFF);
    bdos(32, g_target_user);

    if ((uint8_t)bdos(15, (int)&s_plug_fcb) == 0xFF) {
        bdos(32, orig_u);
        return -1;
    }

    if (read_prl_header((uint8_t *)g_scratch_line_buf) < 0) goto mgr_err;
    prog_size = *(uint16_t *)(g_scratch_line_buf + 1);
    if (read_sectors_to_bank(g_plugin_mgr_bank, 0x0100,
                             (uint16_t)((prog_size + 127U) >> 7)) < 0) {
        goto mgr_err;
    }

    close_plug_fcb(orig_u);
    g_plugin_mgr_loaded = 1;
    exec_plugin_mgr_action(3);
    return 0;

mgr_err:
    close_plug_fcb(orig_u);
    return -1;
#ifdef __CPM__
#undef orig_u
#undef prog_size
#endif
}

void plugin_autoload_mgr(void)
{
    if (g_config.plugin_mode == PLUGIN_MODE_AUTOLOAD) {
        ensure_plugin_mgr_loaded();
    }
}

static uint8_t  s_pln_target_slot = 0xFF;
static uint8_t  s_pe_saved_ent[32];
static char     s_vfs_mat_name[16];
static uint8_t  s_pe_is_dyn;
static uint8_t *s_pe_ent;

static const uint8_t s_class_pages[4] = {16, 32, 64, 128};

int plugin_load_by_name(const char *filename)
{
#ifdef __CPM__
    if (!filename || filename[0] == '\0' || !g_cpm_hbios_present) {
        return -1;
    }

    if (s_pln_target_slot < PLUGIN_MAX_SLOTS) {
        s_pln_slot = s_pln_target_slot;
        s_pln_target_slot = 0xFF;
    } else {
        for (s_pln_slot = 0; s_pln_slot < PLUGIN_MAX_SLOTS; s_pln_slot++) {
            if (reg_ent(s_pln_slot)[22] == SLOT_STATE_EMPTY) {
                break;
            }
        }
        if (s_pln_slot >= PLUGIN_MAX_SLOTS) {
            return -1;
        }
    }

    file_populate_fcb(filename, &s_plug_fcb);
    s_pln_origu = bdos(32, 0xFF);
    bdos(32, g_target_user);

    if (s_plug_fcb.ext[0] == ' ') {
        memcpy(s_plug_fcb.ext, "PRL", 3);
        if ((uint8_t)bdos(15, (int)&s_plug_fcb) == 0xFF) {
            memcpy(s_plug_fcb.ext, "OVL", 3);
            memset(&s_plug_fcb.extent, 0, 24);
            if ((uint8_t)bdos(15, (int)&s_plug_fcb) == 0xFF) goto load_err;
        }
    } else if ((uint8_t)bdos(15, (int)&s_plug_fcb) == 0xFF) {
        goto load_err;
    }

    if (read_prl_header((uint8_t *)g_scratch_line_buf) < 0) goto load_err;

    s_pln_psize = *(uint16_t *)(g_scratch_line_buf + 1);
    s_pln_bss = *(uint16_t *)(g_scratch_line_buf + 4);
    s_pln_laddr = *(uint16_t *)(g_scratch_line_buf + 7);
    s_pln_caps = *(uint16_t *)(g_scratch_line_buf + 28);
    s_pln_fp = *(uint16_t *)(g_scratch_line_buf + 30);
    if (!s_pln_psize || (s_pln_fp && s_pln_fp > 0x0117U) ||
        g_scratch_line_buf[0] || g_cpm_dma_buf[127] ||
        (uint8_t)g_scratch_line_buf[12] < 0x21U ||
        ((uint8_t)g_scratch_line_buf[35] & 0xFEU)) {
        goto load_err;
    }
    s_pln_sclass = (uint8_t)((s_pln_caps >> 6) & 3);

    s_pln_pcnt = s_class_pages[s_pln_sclass];
    if (s_pln_psize > ((uint16_t)s_pln_pcnt << 8)) goto load_err;
    if (s_pln_sclass >= 2 && (s_pln_caps & CAP_TPA_EXEC)) goto load_err;
    if (s_pln_sclass == 1 && (s_pln_caps & CAP_TPA_EXEC)) {
        s_pln_fp = s_pln_psize + s_pln_bss + 256;
        if (s_pln_laddr == 0) s_pln_fp += (s_pln_psize + 7) >> 3;
        if (s_pln_fp > 5120) goto load_err;
    }

    s_pln_pbytes = s_pln_psize;
    if (s_pln_laddr == 0 && (s_pln_caps & CAP_TPA_EXEC)) {
        s_pln_pbytes += (uint16_t)((s_pln_psize + 7U) >> 3);
    }
    s_pln_sec = (uint16_t)((s_pln_pbytes + 127U) >> 7);

    /* SEC.COM executes all plugins directly in Far RAM at ORG 0100H
     * without a TPA overlay or PRL relocation pass (Bug 2.8.95). */
    s_pln_fbank = alloc_far_plugin_bank();
    if (s_pln_fbank == 0) {
        goto load_err;
    }

    s_pln_ent = reg_ent(s_pln_slot);
    memcpy(s_pln_ent, g_scratch_line_buf + 12, 12);
    memcpy(s_pln_ent + 12, g_scratch_line_buf + 32, 4);
    s_pln_ent += 16;
    *(uint16_t *)s_pln_ent = s_pln_psize;
    s_pln_ent += 2;
    *(uint16_t *)s_pln_ent = s_pln_laddr;
    s_pln_ent += 2;
    *(uint16_t *)s_pln_ent = s_pln_caps;
    s_pln_ent += 2;
    *s_pln_ent++ = 1;
    *s_pln_ent++ = 1;
    *s_pln_ent++ = s_pln_fbank;
    *s_pln_ent++ = 0;
    *s_pln_ent++ = s_pln_sclass;
    *s_pln_ent++ = 128;
    *s_pln_ent = (uint8_t)s_plug_fcb.ext[0];

    read_sectors_to_bank(s_pln_fbank, 0x0100U, s_pln_sec);
    close_plug_fcb(s_pln_origu);
    init_far_bank_page0(s_pln_fbank);

    return (int)s_pln_slot;

load_err:
    close_plug_fcb(s_pln_origu);
    return -1;
#else
    uint8_t slot;
    uint8_t *hdr = (uint8_t *)g_scratch_line_buf;
    uint16_t prog_size, bss_size, load_addr, caps, payload_bytes, sectors;
    uint8_t size_bits, size_class, can_suballoc, page_cnt;
    uint8_t far_bank = 0, base_page = 0;
    uint16_t base_addr;
    uint8_t *ent;
    int orig_u;

    if (!filename || filename[0] == '\0' || !g_cpm_hbios_present) {
        return -1;
    }

    for (slot = 0; slot < PLUGIN_MAX_SLOTS; slot++) {
        if (g_plugin_registry[slot * 32 + 22] == 0) {
            break;
        }
    }
    if (slot >= PLUGIN_MAX_SLOTS) {
        return -1;
    }

    file_populate_fcb(filename, &s_plug_fcb);
    orig_u = bdos(32, 0xFF);
    bdos(32, g_target_user);

    if (s_plug_fcb.ext[0] == ' ') {
        memcpy(s_plug_fcb.ext, "PRL", 3);
        if ((uint8_t)bdos(15, (int)&s_plug_fcb) == 0xFF) {
            memcpy(s_plug_fcb.ext, "OVL", 3);
            memset(&s_plug_fcb.extent, 0, 24);
            if ((uint8_t)bdos(15, (int)&s_plug_fcb) == 0xFF) {
                bdos(32, orig_u);
                return -1;
            }
        }
    } else if ((uint8_t)bdos(15, (int)&s_plug_fcb) == 0xFF) {
        bdos(32, orig_u);
        return -1;
    }

    if (read_prl_header(hdr) < 0) goto load_err;

    prog_size = (uint16_t)hdr[1] | ((uint16_t)hdr[2] << 8);
    bss_size = (uint16_t)hdr[4] | ((uint16_t)hdr[5] << 8);
    load_addr = (uint16_t)hdr[7] | ((uint16_t)hdr[8] << 8);
    caps = (uint16_t)hdr[28] | ((uint16_t)hdr[29] << 8);
    {
        uint16_t abi = (uint16_t)hdr[30] | ((uint16_t)hdr[31] << 8);
        if (prog_size == 0 || (abi != 0 && abi > 0x0117U)) goto load_err;
        if ((hdr[0] | hdr[3] | hdr[6] | hdr[9] | g_cpm_dma_buf[127] |
             (hdr[35] & 0xFEU)) != 0 ||
            hdr[12] < 0x21U || hdr[12] >= 0x7FU) {
            goto load_err;
        }
    }
    size_bits = (uint8_t)(caps & CAP_SIZE_MASK);

    if (size_bits == CAP_SIZE_4K) {
        size_class = 0;
        if (prog_size > 4096) goto load_err;
    } else if (size_bits == CAP_SIZE_8K) {
        size_class = 1;
        if (prog_size > 8192) goto load_err;
        if (caps & CAP_TPA_EXEC) {
            uint16_t fp = prog_size + bss_size + 256;
            if (load_addr == 0) fp += (prog_size + 7) >> 3;
            if (fp > 5120) goto load_err;
        }
    } else if (size_bits == CAP_SIZE_16K) {
        size_class = 2;
        if (prog_size > 16384 || (caps & CAP_TPA_EXEC)) goto load_err;
    } else {
        size_class = 3;
        if (prog_size > 32768U || (caps & CAP_TPA_EXEC)) goto load_err;
    }

    payload_bytes = prog_size;
    if (load_addr == 0 && (caps & CAP_TPA_EXEC)) {
        payload_bytes += (uint16_t)((prog_size + 7U) >> 3);
    }
    sectors = (uint16_t)((payload_bytes + 127U) >> 7);

    can_suballoc = 0;
    page_cnt = 128;

    far_bank = alloc_far_plugin_bank();
    if (far_bank == 0) {
        goto load_err;
    }
    base_page = 0;

    base_addr = (uint16_t)base_page << 8;

    ent = &g_plugin_registry[slot * 32];
    memcpy(ent, hdr + 12, 12);
    memcpy(ent + 12, hdr + 32, 4);
    ent[16] = hdr[1];
    ent[17] = hdr[2];
    ent[18] = hdr[7];
    ent[19] = hdr[8];
    ent[20] = hdr[28];
    ent[21] = hdr[29];
    ent[22] = 1;
    ent[23] = 1;
    ent[24] = far_bank;
    ent[25] = base_page;
    ent[26] = size_class;
    ent[27] = page_cnt;
    ent[28] = (uint8_t)s_plug_fcb.ext[0];

    read_sectors_to_bank(far_bank, (uint16_t)(base_addr + 256U), sectors);
    close_plug_fcb(orig_u);

    if (base_page == 0) {
        init_far_bank_page0(far_bank);
    }

    return (int)slot;

load_err:
    close_plug_fcb(orig_u);
    return -1;
#endif
}

void plugin_unload_slot(uint8_t slot)
{
    if (slot >= PLUGIN_MAX_SLOTS) {
        return;
    }
    s_irf_ent = reg_ent(slot);
    s_irf_sj = s_irf_ent[22];
    if (s_irf_sj == SLOT_STATE_EMPTY) {
        return;
    }
    s_irf_ej = s_irf_ent[24];
    memset(s_irf_ent, 0, 32);
    if (s_irf_sj == SLOT_STATE_DEFERRED || s_irf_ej == 0 || s_irf_ej == 0xFF) {
        return;
    }
    for (s_irf_slot = 0; s_irf_slot < PLUGIN_MAX_SLOTS; s_irf_slot++) {
        s_irf_ent = reg_ent(s_irf_slot);
        if (s_irf_ent[22] == SLOT_STATE_LOADED && s_irf_ent[24] == s_irf_ej) {
            return;
        }
    }
    release_far_bank(s_irf_ej);
}

static void restore_deferred_slot(void)
{
    memcpy(s_pe_ent, s_pe_saved_ent, 32);
    s_pe_ent[22] = SLOT_STATE_DEFERRED;
    s_pe_ent[24] = 0xFF;
    s_pe_ent[31] = LOAD_POLICY_DYNAMIC;
}

int plugin_exec_slot(uint8_t slot, uint8_t action)
{
    if (slot >= PLUGIN_MAX_SLOTS) {
        return -1;
    }
    s_pe_ent = reg_ent(slot);
    if (s_pe_ent[22] == SLOT_STATE_EMPTY) {
        return -1;
    }
    s_pe_is_dyn = (s_pe_ent[31] == LOAD_POLICY_DYNAMIC) ? 1 : 0;
    memcpy(s_pe_saved_ent, s_pe_ent, 32);

    if (s_pe_ent[22] == SLOT_STATE_DEFERRED) {
        for (s_irf_slot = 0; s_irf_slot < 8 && s_pe_saved_ent[s_irf_slot] &&
             s_pe_saved_ent[s_irf_slot] != ' '; s_irf_slot++) {
            g_scratch_line_buf[s_irf_slot] = (char)s_pe_saved_ent[s_irf_slot];
        }
        strcpy(&g_scratch_line_buf[s_irf_slot],
               (s_pe_saved_ent[28] == 'O') ? ".OVL" : ".PRL");
        s_pln_target_slot = slot;
        if (plugin_load_by_name(g_scratch_line_buf) < 0) {
            restore_deferred_slot();
            return -1;
        }
        s_pe_ent[31] = LOAD_POLICY_DYNAMIC;
        memcpy(s_pe_saved_ent, s_pe_ent, 32);
        s_pe_is_dyn = 1;
    }

    checkout_active_line(g_cur_doc_row);
    if (g_block_mode != BLOCK_MODE_OFF) {
        normalize_block_bounds();
    }
    sync_host_api_state();

    g_plugin_far_bank = s_pe_ent[24];
    g_far_entry_addr = (uint16_t)(((uint16_t)(s_pe_ent[25] + 1) << 8) +
                                  (uint16_t)action * 3U);
    hal_far_exec_call();
    s_plugin_ret_code = g_far_ret_a;

    if (s_plugin_ret_code == 1) {
        g_doc_modified = 1;
        g_active_line_len = (uint16_t)strlen(g_active_line_buf);
        g_active_line_dirty = 1;
        commit_active_line();
        if (!g_is_splash_screen) {
            render_screen();
        }
    } else if (s_plugin_ret_code == 2 || s_plugin_ret_code == 3) {
        g_doc_modified = (s_plugin_ret_code == 2) ? 1 : 0;
        g_is_splash_screen = 0;
        invalidate_active_line();
        if (g_cur_doc_row >= g_doc_total_lines) {
            g_cur_doc_row = g_doc_total_lines ? (g_doc_total_lines - 1) : 0;
        }
        checkout_active_line(g_cur_doc_row);
        if (g_cur_col > g_active_line_len) {
            g_cur_col = g_active_line_len;
        }
        render_screen();
    }

    if (s_pe_is_dyn) {
        plugin_unload_slot(slot);
        restore_deferred_slot();
    }
    return (int)s_plugin_ret_code;
}

static void show_need_plugin_mgr_popup(void)
{
    modal_alert("Plugin Manager Unavailable",
                "PLUGIN.PRL not loaded or disabled.", NULL);
}

void plugin_manager_ui(void)
{
    show_plugin_palette_ctx(0xFF);
}

void show_plugin_palette_ctx(uint8_t ctx)
{
#ifdef __CPM__
    s_ppc_srow = g_cur_doc_row;
    s_ppc_scol = g_cur_col;
    s_ppc_stcol = g_target_col;
    s_ppc_stop = g_top_doc_row;
    s_ppc_span = g_horiz_pan_offset;
    s_ppc_ismgr = (uint8_t)(ctx == 0xFF);
    s_ppc_ined = s_ppc_ismgr ? (uint8_t)(!g_is_splash_screen)
                             : (uint8_t)(ctx == PLUG_CTX_EDITOR);

    if (!s_ppc_ismgr) {
        g_popup_context_id = ctx;
    }
    s_plugin_ret_code = 0;

    if (s_ppc_ined) {
        checkout_active_line(g_cur_doc_row);
        commit_active_line();
    }

    if (ensure_plugin_mgr_loaded() < 0) {
        show_need_plugin_mgr_popup();
        if (s_ppc_ismgr) {
            g_need_screen_render = 1;
        } else {
            redraw_base_screen(ctx);
        }
        return;
    }

    while (1) {
        exec_plugin_mgr_action(s_ppc_ismgr ? 0 : 1);
        if (g_far_ret_carry) {
            break;
        }
        s_ppc_slot = g_far_ret_a;
        s_ppc_act = g_far_ret_c;
        if (s_ppc_ismgr) {
            plugin_exec_slot(s_ppc_slot, s_ppc_act);
            if (s_plugin_ret_code == 2 ||
                (s_plugin_ret_code == 1 && s_ppc_ined)) {
                break;
            }
            continue;
        }
        s_ppc_modal = (uint8_t)(s_ppc_act != 0 ||
            (reg_ent(s_ppc_slot)[20] & CAP_MODAL_UI));
        redraw_base_screen(ctx);
        plugin_exec_slot(s_ppc_slot, s_ppc_act);
        if (!s_ppc_modal) {
            break;
        }
        redraw_base_screen(ctx);
    }

    if (s_plugin_ret_code == KEY_CTRL_Q) {
        if (modal_confirm_save_changes() == MODAL_RES_OK) {
            g_editor_exit_flag = 1;
        }
        return;
    }

    if (s_plugin_ret_code == 2) {
        g_is_splash_screen = 0;
        g_need_screen_render = 1;
        g_need_status_render = 1;
        return;
    }
    if (s_ppc_ined && s_plugin_ret_code == 0) {
        g_cur_doc_row = s_ppc_srow;
        g_cur_col = s_ppc_scol;
        g_target_col = s_ppc_stcol;
        g_top_doc_row = s_ppc_stop;
        g_horiz_pan_offset = s_ppc_span;
        checkout_active_line(g_cur_doc_row);
    }
    if (s_ppc_ismgr) {
        g_need_screen_render = 1;
        g_need_status_render = 1;
    } else {
        redraw_base_screen(ctx);
    }
#else
    uint16_t saved_row = g_cur_doc_row;
    uint16_t saved_col = g_cur_col;
    uint16_t saved_tcol = g_target_col;
    uint16_t saved_top = g_top_doc_row;
    uint16_t saved_pan = g_horiz_pan_offset;
    uint8_t is_mgr = (uint8_t)(ctx == 0xFF);
    uint8_t in_editor = is_mgr ? (uint8_t)(!g_is_splash_screen)
                               : (uint8_t)(ctx == PLUG_CTX_EDITOR);

    if (!is_mgr) {
        g_popup_context_id = ctx;
    }
    s_plugin_ret_code = 0;

    if (in_editor) {
        checkout_active_line(g_cur_doc_row);
        commit_active_line();
    }

    if (ensure_plugin_mgr_loaded() < 0) {
        show_need_plugin_mgr_popup();
        if (is_mgr) {
            g_need_screen_render = 1;
        } else {
            redraw_base_screen(ctx);
        }
        return;
    }

    while (1) {
        uint8_t slot, act, is_modal;
        exec_plugin_mgr_action(is_mgr ? 0 : 1);
        if (g_far_ret_carry) {
            break;
        }
        slot = g_far_ret_a;
        act = g_far_ret_c;
        if (is_mgr) {
            plugin_exec_slot(slot, act);
            if (s_plugin_ret_code == 2 ||
                (s_plugin_ret_code == 1 && in_editor)) {
                break;
            }
            continue;
        }
        is_modal = (uint8_t)(act != 0 ||
            (g_plugin_registry[slot * 32 + 20] & CAP_MODAL_UI));
        redraw_base_screen(ctx);
        plugin_exec_slot(slot, act);
        if (s_plugin_ret_code == 4) {
            uint8_t ds;
            uint8_t found = 0xFF;
            for (ds = 0; ds < PLUGIN_MAX_SLOTS; ++ds) {
                if (memcmp(reg_ent(ds), "Z80DBG", 6) == 0) {
                    found = ds;
                    break;
                }
            }
            if (found != 0xFF) {
                plugin_exec_slot(found, 0);
            } else {
                g_far_bdos_dma[0] = 0;
                s_plugin_ret_code = 0;
            }
            break;
        }
        if (s_plugin_ret_code == 2 || s_plugin_ret_code == 3) {
            break;
        }
        if (!is_modal) {
            break;
        }
        redraw_base_screen(ctx);
    }

    if (s_plugin_ret_code == KEY_CTRL_Q) {
        if (modal_confirm_save_changes() == MODAL_RES_OK) {
            g_editor_exit_flag = 1;
        }
        return;
    }

    if (s_plugin_ret_code == 2) {
        g_is_splash_screen = 0;
        g_need_screen_render = 1;
        g_need_status_render = 1;
        return;
    }
    if (in_editor && s_plugin_ret_code == 0) {
        g_cur_doc_row = saved_row;
        g_cur_col = saved_col;
        g_target_col = saved_tcol;
        g_top_doc_row = saved_top;
        g_horiz_pan_offset = saved_pan;
        checkout_active_line(g_cur_doc_row);
    }
    if (is_mgr) {
        g_need_screen_render = 1;
        g_need_status_render = 1;
    } else {
        redraw_base_screen(ctx);
    }
#endif
}

int plugin_find_vfs(void)
{
    for (s_irf_slot = 0; s_irf_slot < PLUGIN_MAX_SLOTS; s_irf_slot++) {
        s_irf_ent = reg_ent(s_irf_slot);
        if (s_irf_ent[22] != SLOT_STATE_EMPTY && (s_irf_ent[21] & 0x01)) {
            return (int)s_irf_slot;
        }
    }
    return -1;
}

int plugin_ensure_vfs(void)
{
    int slot = plugin_find_vfs();
    if (slot >= 0) return slot;
    return plugin_load_by_name("FATFS.PRL");
}

static fat_vfs_request_t s_vfs_req;

int plugin_vfs_exec_cmd(uint8_t cmd, uint8_t unit, const char *path,
                        void *buf, uint16_t size, uint16_t start,
                        uint16_t end)
{
    int slot = plugin_find_vfs();
    if (slot < 0) return -1;
    s_irf_ent = reg_ent((uint8_t)slot);
    if (s_irf_ent[22] == SLOT_STATE_DEFERRED) {
        uint8_t i;
        uint8_t ftype = s_irf_ent[28];
        for (i = 0; i < 8 && s_irf_ent[i] && s_irf_ent[i] != ' '; i++) {
            s_vfs_mat_name[i] = (char)s_irf_ent[i];
        }
        strcpy(&s_vfs_mat_name[i], (ftype == 'O') ? ".OVL" : ".PRL");
        s_pln_target_slot = (uint8_t)slot;
        if (plugin_load_by_name(s_vfs_mat_name) < 0) {
            return -1;
        }
        s_irf_ent = reg_ent((uint8_t)slot);
    }
    s_vfs_req.cmd = cmd;
    s_vfs_req.unit = unit;
    s_vfs_req.status = 0;
    s_vfs_req.flags = 0;
    s_vfs_req.path = path;
    s_vfs_req.buffer = buf;
    s_vfs_req.buffer_size = size;
    s_vfs_req.count = 0;
    s_vfs_req.start_line = start;
    s_vfs_req.end_line = end;
    sync_host_api_state();
    g_plugin_far_bank = s_irf_ent[24];
    g_far_entry_addr = (uint16_t)(((uint16_t)(s_irf_ent[25] + 1) << 8) + 9U);
    g_far_de_arg = (uint16_t)&s_vfs_req;
    hal_far_exec_call();
    if (s_vfs_req.status != VFS_STAT_OK) {
        return -1;
    }
    return (int)s_vfs_req.count;
}

uint8_t plugin_vfs_last_unit(void)
{
    return s_vfs_req.unit;
}

void plugin_alert_fat_missing(void)
{
    modal_alert("FAT Subsystem Missing",
                "Feature requires FATFS.PRL.",
                "FAT filesystem plugin is not loaded.");
}

int host_c_save_plugin_ui(void)
{
    if (ui_browser_save_dialog(g_scratch_line_buf, 32) == 1) {
        file_populate_fcb(g_scratch_line_buf, &g_cpm_work_fcb);
        return 0;
    }
    return -1;
}

int host_c_compare_plugin_ui(void)
{
    int mode = ((uint8_t)g_scratch_line_buf[0] == 1)
        ? BROWSER_MODE_DEBUG_COM : BROWSER_MODE_COMPARE;
    g_scratch_line_buf[0] = '\0';
    if (ui_browser_workspace(mode, g_scratch_line_buf, 32) == 1) {
        file_populate_fcb(g_scratch_line_buf, &g_cpm_work_fcb);
        g_scratch_line_buf[0] = (char)g_browser_user;
        return 0;
    }
    return -1;
}

int host_c_save_active_file(void)
{
    if (!g_current_filename[0]) {
        return -1;
    }
    return file_save(NULL, g_file_format);
}

int host_c_open_file_target(void)
{
    if (!g_scratch_line_buf[0]) {
        return -1;
    }
    if (file_load(g_scratch_line_buf) != 0) {
        return -1;
    }
    g_is_splash_screen = 0;
    g_doc_modified = 0;
    g_cur_doc_row = 0;
    g_top_doc_row = 0;
    g_cur_col = 0;
    g_target_col = 0;
    g_horiz_pan_offset = 0;
    g_block_mode = BLOCK_MODE_OFF;
    return 0;
}
#endif
