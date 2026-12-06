/* ports/perl/c/se_plugin_bridge.c - Dynamic .so Plugin Bridge for Perl SE */
/* Adheres strictly to se_plugin_abi.h and line width <= 80. */

#include <EXTERN.h>
#include <perl.h>
#include <XSUB.h>
#include <dlfcn.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>
#include "se_plugin_abi.h"

#define PLUGIN_MAX_SLOTS 16

typedef struct {
    int active;
    void *handle;
    const se_plugin_desc_t *desc;
    char so_path[256];
} plugin_slot_t;

static PerlInterpreter *g_perl = NULL;
static plugin_slot_t s_slots[PLUGIN_MAX_SLOTS];

static char s_active_line_buf[256];
static uint16_t s_active_line_len = 0;
static uint16_t s_cur_doc_row = 0;
static uint16_t s_cur_col = 0;
static uint8_t s_doc_modified = 0;
static char s_doc_filename[512];

static uint16_t host_fetch_line(uint16_t row, char *dest, size_t max_len)
{
    if (!dest || max_len == 0) return 0;
    dest[0] = '\0';
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVuv(row)));
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_fetch_line", G_SCALAR);
    SPAGAIN;
    uint16_t ret_len = 0;
    if (count == 1) {
        SV *sv = POPs;
        if (SvOK(sv)) {
            STRLEN slen = 0;
            const char *src = SvPV(sv, slen);
            if (slen >= max_len) {
                slen = max_len - 1;
            }
            if (slen > 0) {
                memcpy(dest, src, slen);
            }
            dest[slen] = '\0';
            ret_len = (uint16_t)slen;
        }
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return ret_len;
}

static int host_store_line(uint16_t row, const char *src)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVuv(row)));
    XPUSHs(sv_2mortal(newSVpv(src ? src : "", 0)));
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_store_line", G_SCALAR);
    SPAGAIN;
    int res = -1;
    if (count == 1) {
        res = (int)POPi;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return res;
}

static int host_insert_line(uint16_t row, const char *src)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVuv(row)));
    XPUSHs(sv_2mortal(newSVpv(src ? src : "", 0)));
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_insert_line", G_SCALAR);
    SPAGAIN;
    int res = -1;
    if (count == 1) {
        res = (int)POPi;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return res;
}

static int host_delete_line(uint16_t row)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVuv(row)));
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_delete_line", G_SCALAR);
    SPAGAIN;
    int res = -1;
    if (count == 1) {
        res = (int)POPi;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return res;
}

static void host_clear_document(void)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    call_pv("SE::Plugin::cb_clear_doc", G_DISCARD | G_VOID);
    FREETMPS;
    LEAVE;
}

static uint16_t host_get_total_lines(void)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_get_total_lines", G_SCALAR);
    SPAGAIN;
    uint16_t res = 1;
    if (count == 1) {
        res = (uint16_t)POPi;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return res;
}

static void host_get_cursor(uint16_t *row, uint16_t *col)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_get_cursor", G_ARRAY);
    SPAGAIN;
    if (count >= 2) {
        int c = POPi;
        int r = POPi;
        if (row) *row = (uint16_t)r;
        if (col) *col = (uint16_t)c;
    } else if (count == 1) {
        int r = POPi;
        if (row) *row = (uint16_t)r;
        if (col) *col = 0;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
}

static void host_set_cursor(uint16_t row, uint16_t col)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVuv(row)));
    XPUSHs(sv_2mortal(newSVuv(col)));
    PUTBACK;
    call_pv("SE::Plugin::cb_set_cursor", G_DISCARD | G_VOID);
    FREETMPS;
    LEAVE;
}

static void host_get_geometry(uint8_t *rows, uint8_t *cols)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_get_geometry", G_ARRAY);
    SPAGAIN;
    if (count >= 2) {
        int c = POPi;
        int r = POPi;
        if (rows) *rows = (uint8_t)r;
        if (cols) *cols = (uint8_t)c;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
}

static void host_putc(char c)
{
    ssize_t ret = write(1, &c, 1);
    (void)ret;
}

static void host_print_str(const char *str)
{
    if (str) {
        ssize_t ret = write(1, str, strlen(str));
        (void)ret;
    }
}

static int host_get_key(void)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_get_key", G_SCALAR);
    SPAGAIN;
    int k = -1;
    if (count == 1) {
        k = (int)POPi;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return k;
}

static int host_check_key(void)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_check_key", G_SCALAR);
    SPAGAIN;
    int ready = 0;
    if (count == 1) {
        ready = (int)POPi;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return ready;
}

static void host_locate(uint8_t row, uint8_t col)
{
    char buf[32];
    int n = snprintf(buf, sizeof(buf), "\033[%d;%dH", (int)row, (int)col);
    if (n > 0) {
        ssize_t ret = write(1, buf, (size_t)n);
        (void)ret;
    }
}

static void host_hide_cursor(void)
{
    ssize_t ret = write(1, "\033[?25l", 6);
    (void)ret;
}

static void host_show_cursor(void)
{
    ssize_t ret = write(1, "\033[?25h", 6);
    (void)ret;
}

static void host_set_status_msg(const char *msg)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVpv(msg ? msg : "", 0)));
    PUTBACK;
    call_pv("SE::Plugin::cb_set_status_msg", G_DISCARD | G_VOID);
    FREETMPS;
    LEAVE;
}

static void host_redraw_screen(void)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    call_pv("SE::Plugin::cb_redraw_screen", G_DISCARD | G_VOID);
    FREETMPS;
    LEAVE;
}

static void host_render_status_bar(void)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    call_pv("SE::Plugin::cb_render_status_bar", G_DISCARD | G_VOID);
    FREETMPS;
    LEAVE;
}

static void host_modal_alert(const char *title, const char *msg1,
                             const char *msg2)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVpv(title ? title : "", 0)));
    XPUSHs(sv_2mortal(newSVpv(msg1 ? msg1 : "", 0)));
    XPUSHs(sv_2mortal(newSVpv(msg2 ? msg2 : "", 0)));
    PUTBACK;
    call_pv("SE::Plugin::cb_modal_alert", G_DISCARD | G_VOID);
    FREETMPS;
    LEAVE;
}

static int host_modal_confirm(const char *title, const char *msg,
                              const char *btn1, const char *btn2)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVpv(title ? title : "", 0)));
    XPUSHs(sv_2mortal(newSVpv(msg ? msg : "", 0)));
    XPUSHs(sv_2mortal(newSVpv(btn1 ? btn1 : "", 0)));
    XPUSHs(sv_2mortal(newSVpv(btn2 ? btn2 : "", 0)));
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_modal_confirm", G_SCALAR);
    SPAGAIN;
    int res = 0;
    if (count == 1) {
        res = (int)POPi;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return res;
}

static int host_get_block_bounds(uint16_t *r1, uint16_t *c1,
                                 uint16_t *r2, uint16_t *c2)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_get_block_bounds", G_ARRAY);
    SPAGAIN;
    int active = 0;
    if (count >= 4) {
        int end_c = POPi;
        int end_r = POPi;
        int start_c = POPi;
        int start_r = POPi;
        if (r1) *r1 = (uint16_t)start_r;
        if (c1) *c1 = (uint16_t)start_c;
        if (r2) *r2 = (uint16_t)end_r;
        if (c2) *c2 = (uint16_t)end_c;
        active = 1;
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return active;
}

static const char *host_get_doc_filename(void)
{
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_get_doc_filename", G_SCALAR);
    SPAGAIN;
    s_doc_filename[0] = '\0';
    if (count == 1) {
        SV *sv = POPs;
        if (SvOK(sv)) {
            STRLEN slen = 0;
            const char *fn = SvPV(sv, slen);
            if (slen >= sizeof(s_doc_filename)) {
                slen = sizeof(s_doc_filename) - 1;
            }
            if (slen > 0) {
                memcpy(s_doc_filename, fn, slen);
            }
            s_doc_filename[slen] = '\0';
        }
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return s_doc_filename;
}

static int host_save_file_dialog(char *dest, size_t max_len)
{
    if (!dest || max_len == 0) return 0;
    PERL_SET_CONTEXT(g_perl);
    dTHX;
    dSP;
    ENTER;
    SAVETMPS;
    PUSHMARK(SP);
    XPUSHs(sv_2mortal(newSVpv(dest, 0)));
    XPUSHs(sv_2mortal(newSVuv(max_len)));
    PUTBACK;
    int count = call_pv("SE::Plugin::cb_save_file_dialog", G_SCALAR);
    SPAGAIN;
    int res = 0;
    if (count == 1) {
        SV *sv = POPs;
        if (SvOK(sv)) {
            STRLEN slen = 0;
            const char *s = SvPV(sv, slen);
            if (slen > 0) {
                if (slen >= max_len) slen = max_len - 1;
                memcpy(dest, s, slen);
                dest[slen] = '\0';
                res = 1;
            }
        }
    }
    PUTBACK;
    FREETMPS;
    LEAVE;
    return res;
}

static se_host_api_t g_host_api;

static void init_host_api_table(void)
{
    memset(&g_host_api, 0, sizeof(g_host_api));
    g_host_api.struct_size = sizeof(se_host_api_t);
    g_host_api.abi_version = SE_PLUGIN_ABI_VERSION;
    g_host_api.reserved = 0;

    g_host_api.fetch_line = host_fetch_line;
    g_host_api.store_line = host_store_line;
    g_host_api.insert_line = host_insert_line;
    g_host_api.delete_line = host_delete_line;
    g_host_api.clear_document = host_clear_document;
    g_host_api.get_total_lines = host_get_total_lines;

    g_host_api.active_line_buf = s_active_line_buf;
    g_host_api.active_line_len = &s_active_line_len;
    g_host_api.cur_doc_row = &s_cur_doc_row;
    g_host_api.cur_col = &s_cur_col;
    g_host_api.doc_modified = &s_doc_modified;

    g_host_api.get_cursor = host_get_cursor;
    g_host_api.set_cursor = host_set_cursor;
    g_host_api.get_geometry = host_get_geometry;

    g_host_api.putc = host_putc;
    g_host_api.print_str = host_print_str;
    g_host_api.get_key = host_get_key;
    g_host_api.check_key = host_check_key;
    g_host_api.locate = host_locate;
    g_host_api.hide_cursor = host_hide_cursor;
    g_host_api.show_cursor = host_show_cursor;

    g_host_api.set_status_msg = host_set_status_msg;
    g_host_api.redraw_screen = host_redraw_screen;
    g_host_api.render_status_bar = host_render_status_bar;
    g_host_api.modal_alert = host_modal_alert;
    g_host_api.modal_confirm = host_modal_confirm;

    g_host_api.get_block_bounds = host_get_block_bounds;
    g_host_api.get_doc_filename = host_get_doc_filename;
    g_host_api.save_file_dialog = host_save_file_dialog;
}

XS(XS_bridge_init)
{
    dVAR;
    dXSARGS;
    (void)items;
    g_perl = aTHX;
    init_host_api_table();
    memset(s_slots, 0, sizeof(s_slots));
    XSRETURN_YES;
}

XS(XS_bridge_load_so)
{
    dVAR;
    dXSARGS;
    if (items < 2) {
        XSRETURN_EMPTY;
    }
    int slot_id = (int)SvIV(ST(0));
    if (slot_id < 0 || slot_id >= PLUGIN_MAX_SLOTS) {
        XSRETURN_EMPTY;
    }
    const char *so_path = SvPV_nolen(ST(1));
    if (!so_path || so_path[0] == '\0') {
        XSRETURN_EMPTY;
    }

    if (s_slots[slot_id].handle) {
        dlclose(s_slots[slot_id].handle);
        s_slots[slot_id].handle = NULL;
        s_slots[slot_id].desc = NULL;
        s_slots[slot_id].active = 0;
    }

    void *handle = dlopen(so_path, RTLD_NOW | RTLD_GLOBAL);
    if (!handle) {
        XSRETURN_EMPTY;
    }

    se_plugin_get_desc_fn get_desc =
        (se_plugin_get_desc_fn)dlsym(handle, SE_PLUGIN_ENTRY_SYM);
    if (!get_desc) {
        dlclose(handle);
        XSRETURN_EMPTY;
    }

    const se_plugin_desc_t *desc = get_desc();
    if (!desc || desc->magic != SE_PLUGIN_MAGIC ||
        desc->abi_version != SE_PLUGIN_ABI_VERSION || !desc->execute) {
        dlclose(handle);
        XSRETURN_EMPTY;
    }

    s_slots[slot_id].active = 1;
    s_slots[slot_id].handle = handle;
    s_slots[slot_id].desc = desc;
    strncpy(s_slots[slot_id].so_path, so_path,
            sizeof(s_slots[slot_id].so_path) - 1);
    s_slots[slot_id].so_path[sizeof(s_slots[slot_id].so_path) - 1] = '\0';

    const char *ver_str = "--";
    dlerror();
    se_plugin_get_ver_fn get_ver =
        (se_plugin_get_ver_fn)dlsym(handle, SE_PLUGIN_VER_SYM);
    if (dlerror() == NULL && get_ver) {
        const char *v = get_ver();
        if (v && v[0]) {
            ver_str = v;
        }
    }

    SP -= items;
    EXTEND(SP, 5);
    PUSHs(sv_2mortal(newSViv(1)));
    PUSHs(sv_2mortal(newSVpv(desc->name, 0)));
    PUSHs(sv_2mortal(newSVpv(desc->description, 0)));
    PUSHs(sv_2mortal(newSVuv((UV)desc->capabilities)));
    PUSHs(sv_2mortal(newSVpv(ver_str, 0)));
    PUTBACK;
    return;
}

XS(XS_bridge_unload_so)
{
    dVAR;
    dXSARGS;
    if (items < 1) {
        XSRETURN_IV(0);
    }
    int slot_id = (int)SvIV(ST(0));
    if (slot_id >= 0 && slot_id < PLUGIN_MAX_SLOTS) {
        if (s_slots[slot_id].handle) {
            dlclose(s_slots[slot_id].handle);
            s_slots[slot_id].handle = NULL;
            s_slots[slot_id].desc = NULL;
        }
        s_slots[slot_id].active = 0;
        s_slots[slot_id].so_path[0] = '\0';
    }
    XSRETURN_IV(1);
}

XS(XS_bridge_exec_so)
{
    dVAR;
    dXSARGS;
    if (items < 2) {
        XSRETURN_IV(SE_PLUGIN_ERR);
    }
    int slot_id = (int)SvIV(ST(0));
    int action = (int)SvIV(ST(1));
    if (slot_id < 0 || slot_id >= PLUGIN_MAX_SLOTS ||
        !s_slots[slot_id].active || !s_slots[slot_id].desc) {
        XSRETURN_IV(SE_PLUGIN_ERR);
    }

    const se_plugin_desc_t *desc = s_slots[slot_id].desc;
    int res = SE_PLUGIN_OK;
    if (action == 0) {
        if (desc->execute) {
            res = desc->execute(&g_host_api, NULL);
        }
    } else if (action == 1) {
        if (desc->about) {
            res = desc->about(&g_host_api, NULL);
        } else {
            res = SE_PLUGIN_OK;
        }
    } else if (action == 2) {
        if (desc->config) {
            res = desc->config(&g_host_api, NULL);
        } else {
            res = SE_PLUGIN_OK;
        }
    } else if (action == 3) {
        if (desc->vfs_dispatch) {
            res = desc->vfs_dispatch(&g_host_api, NULL);
        } else {
            res = SE_PLUGIN_OK;
        }
    }
    XSRETURN_IV(res);
}

XS(XS_bridge_sync_active_line)
{
    dVAR;
    dXSARGS;
    if (items >= 4) {
        STRLEN slen = 0;
        const char *s = SvPV(ST(0), slen);
        if (slen >= sizeof(s_active_line_buf)) {
            slen = sizeof(s_active_line_buf) - 1;
        }
        if (slen > 0) {
            memcpy(s_active_line_buf, s, slen);
        }
        s_active_line_buf[slen] = '\0';
        s_active_line_len = (uint16_t)slen;
        s_cur_doc_row = (uint16_t)SvUV(ST(1));
        s_cur_col = (uint16_t)SvUV(ST(2));
        s_doc_modified = (uint8_t)(SvIV(ST(3)) ? 1 : 0);
    }
    XSRETURN_YES;
}

XS(XS_bridge_get_active_line_modified)
{
    dVAR;
    dXSARGS;
    (void)items;
    XSRETURN_IV((int)s_doc_modified);
}

XS(XS_bridge_cleanup)
{
    dVAR;
    dXSARGS;
    (void)items;
    for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
        if (s_slots[i].handle) {
            dlclose(s_slots[i].handle);
            s_slots[i].handle = NULL;
            s_slots[i].desc = NULL;
        }
        s_slots[i].active = 0;
        s_slots[i].so_path[0] = '\0';
    }
    XSRETURN_YES;
}

XS(boot_SE__PluginBridge)
{
    dVAR;
    dXSARGS;
    (void)items;
    g_perl = aTHX;
    newXS("SE::PluginBridge::init",
          XS_bridge_init, "SE::PluginBridge");
    newXS("SE::PluginBridge::load_so",
          XS_bridge_load_so, "SE::PluginBridge");
    newXS("SE::PluginBridge::unload_so",
          XS_bridge_unload_so, "SE::PluginBridge");
    newXS("SE::PluginBridge::exec_so",
          XS_bridge_exec_so, "SE::PluginBridge");
    newXS("SE::PluginBridge::sync_active_line",
          XS_bridge_sync_active_line, "SE::PluginBridge");
    newXS("SE::PluginBridge::get_active_line_modified",
          XS_bridge_get_active_line_modified, "SE::PluginBridge");
    newXS("SE::PluginBridge::cleanup",
          XS_bridge_cleanup, "SE::PluginBridge");
    XSRETURN_YES;
}
