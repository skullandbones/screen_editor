/*==============================================================================
 * Z80ASM.C: In-Editor Z80 Assembler Plugin for Linux SE (.so)
 *
 * Adheres strictly to src/include/se_plugin_abi.h (64-bit System V C ABI)
 * and docs/UI_UX_DESIGN.md (Tier 2 centered 7-bit ASCII modal dialogs).
 *============================================================================*/

#define _POSIX_C_SOURCE 200809L

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "z80asm.h"
#include "../ver_gen/ver_linux_z80asm.h"

#define NAV_KEY_UP      256
#define NAV_KEY_DOWN    257
#define NAV_KEY_PGUP    262
#define NAV_KEY_PGDN    263

static z80_cfg_t s_cfg = { 0, 0, 0, 0 };

/*----------------------------------------------------------------------------
 * Terminal & Modal Box Drawing Helpers (7-Bit ASCII, UI_UX_DESIGN.md)
 *--------------------------------------------------------------------------*/
static void get_geom(const se_host_api_t *host, uint8_t *rows, uint8_t *cols)
{
    uint8_t r = 24, c = 80;
    if (host->get_geometry) {
        host->get_geometry(&r, &c);
    }
    if (r < 14) r = 24;
    if (c < 64) c = 80;
    *rows = r;
    *cols = c;
}

static void emit_border(const se_host_api_t *host, int row, int col, int w,
                        char fill)
{
    int i;
    host->locate((uint8_t)row, (uint8_t)col);
    host->putc('+');
    for (i = 0; i < w - 2; i++) {
        host->putc(fill);
    }
    host->putc('+');
}

static void emit_row_text(const se_host_api_t *host, int row, int col, int w,
                          const char *text, int inv, int center)
{
    int inner = w - 2;
    int len = (int)strlen(text);
    int pad_l = 0;
    int i;

    if (len > inner) {
        len = inner;
    }
    if (center && len < inner) {
        pad_l = (inner - len) / 2;
    }

    host->locate((uint8_t)row, (uint8_t)col);
    host->putc('|');
    if (inv) {
        host->print_str("\x1b[7m");
    }
    for (i = 0; i < pad_l; i++) {
        host->putc(' ');
    }
    for (i = 0; i < len; i++) {
        unsigned char uc = (unsigned char)text[i];
        host->putc((uc < 0x20 || uc >= 0x7F) ? ' ' : (char)uc);
    }
    for (i = pad_l + len; i < inner; i++) {
        host->putc(' ');
    }
    if (inv) {
        host->print_str("\x1b[0m");
    }
    host->putc('|');
}

static int read_nav_key(const se_host_api_t *host)
{
    struct timespec ts = { 0, 5000000L };
    int k;
    for (;;) {
        k = host->get_key();
        if (k > 0) {
            break;
        }
        nanosleep(&ts, NULL);
    }
    if (k == 27 && host->check_key && host->check_key()) {
        int k2 = host->get_key();
        if (k2 == '[') {
            int k3 = host->get_key();
            if (k3 == 'A') return NAV_KEY_UP;
            if (k3 == 'B') return NAV_KEY_DOWN;
            if (k3 == '5') {
                if (host->check_key()) (void)host->get_key();
                return NAV_KEY_PGUP;
            }
            if (k3 == '6') {
                if (host->check_key()) (void)host->get_key();
                return NAV_KEY_PGDN;
            }
        }
        return 0;
    }
    return k;
}

/*----------------------------------------------------------------------------
 * Output Filename Derivation & .COM File Writer
 *--------------------------------------------------------------------------*/
static const char *base_name_of(const char *path)
{
    const char *slash = strrchr(path, '/');
    return slash ? (slash + 1) : path;
}

static void derive_ext_path(const char *src_path, const char *up_ext,
                            const char *lo_ext, char *out_path,
                            size_t max_len)
{
    const char *base;
    const char *dot;
    int all_upper = 1;
    size_t stem_len;
    size_t i;

    if (!src_path || !src_path[0] || strcmp(src_path, "(Untitled)") == 0) {
        snprintf(out_path, max_len, "OUT%s", up_ext);
        return;
    }
    base = base_name_of(src_path);
    for (i = 0; base[i]; i++) {
        if (islower((unsigned char)base[i])) {
            all_upper = 0;
            break;
        }
    }
    dot = strrchr(base, '.');
    if (dot) {
        stem_len = (size_t)(dot - src_path);
    } else {
        stem_len = strlen(src_path);
    }
    if (stem_len + 5 >= max_len) {
        stem_len = max_len - 5;
    }
    memcpy(out_path, src_path, stem_len);
    out_path[stem_len] = '\0';
    strcat(out_path, all_upper ? up_ext : lo_ext);
}

static void derive_com_path(const char *src_path, char *out_path,
                            size_t max_len)
{
    derive_ext_path(src_path, ".COM", ".com", out_path, max_len);
}

static int write_com_file(const char *path, const uint8_t *data, size_t len)
{
    FILE *fp = fopen(path, "wb");
    if (!fp) {
        return 0;
    }
    if (len > 0 && fwrite(data, 1, len, fp) != len) {
        fclose(fp);
        return 0;
    }
    if (fclose(fp) != 0) {
        return 0;
    }
    return 1;
}

/*----------------------------------------------------------------------------
 * Tier 2 Modals: Success Report, Error List (with Jump), About, Config
 *--------------------------------------------------------------------------*/
static void show_success_modal(const se_host_api_t *host,
                               z80asm_ctx_t *ctx,
                               const char *src_name,
                               const char *out_path,
                               int write_ok)
{
    uint8_t rows, cols;
    int w = 62;
    int h = 11;
    int top, left;
    char line[80];
    char aux_path[Z80_PATH_MAX];
    char note[64];
    uint32_t end_addr;
    uint32_t recs;

    get_geom(host, &rows, &cols);
    if (w > cols - 2) w = cols - 2;
    top = ((int)rows - h) / 2;
    if (top < 1) top = 1;
    left = ((int)cols - w) / 2 + 1;
    if (left < 1) left = 1;

    end_addr = (ctx->image_len > 0)
               ? (Z80_COM_ORIGIN + ctx->image_len - 1)
               : Z80_COM_ORIGIN;
    recs = (ctx->image_len + 127u) / 128u;
    snprintf(note, sizeof(note), "[L] .LST  [S] .SYM  [Enter/ESC] Close");

    host->hide_cursor();
    for (;;) {
        emit_border(host, top + 0, left, w, '=');
        emit_row_text(host, top + 1, left, w, "Z80 ASSEMBLER REPORT", 1, 1);
        emit_border(host, top + 2, left, w, '-');

        snprintf(line, sizeof(line), "  Source  : %.34s (%d lines)",
                 base_name_of(src_name), ctx->total_lines);
        emit_row_text(host, top + 3, left, w, line, 0, 0);

        snprintf(line, sizeof(line), "  Output  : %.36s (%s)",
                 base_name_of(out_path), write_ok ? "OK" : "WRITE ERR");
        emit_row_text(host, top + 4, left, w, line, 0, 0);

        snprintf(line, sizeof(line), "  Origin  : %04XH .. %04XH",
                 (unsigned)Z80_COM_ORIGIN, (unsigned)(end_addr & 0xFFFFu));
        emit_row_text(host, top + 5, left, w, line, 0, 0);

        snprintf(line, sizeof(line), "  Size    : %u bytes (%u CP/M records)",
                 (unsigned)ctx->image_len, (unsigned)recs);
        emit_row_text(host, top + 6, left, w, line, 0, 0);

        snprintf(line, sizeof(line), "  Symbols : %d defined   Errors : 0",
                 ctx->sym_count);
        emit_row_text(host, top + 7, left, w, line, 0, 0);

        emit_border(host, top + 8, left, w, '-');
        emit_row_text(host, top + 9, left, w, note, 0, 1);
        emit_border(host, top + 10, left, w, '=');

        {
            int k = read_nav_key(host);
            if (k == 'l' || k == 'L') {
                derive_ext_path(out_path, ".LST", ".lst",
                                aux_path, sizeof(aux_path));
                if (z80_write_lst_file(ctx, host, aux_path)) {
                    snprintf(note, sizeof(note), "Wrote %.36s  [Enter] Close",
                             base_name_of(aux_path));
                } else {
                    snprintf(note, sizeof(note),
                             "Failed writing .LST  [Enter] Close");
                }
                continue;
            }
            if (k == 's' || k == 'S') {
                derive_ext_path(out_path, ".SYM", ".sym",
                                aux_path, sizeof(aux_path));
                if (z80_write_sym_file(ctx, aux_path)) {
                    snprintf(note, sizeof(note), "Wrote %.36s  [Enter] Close",
                             base_name_of(aux_path));
                } else {
                    snprintf(note, sizeof(note),
                             "Failed writing .SYM  [Enter] Close");
                }
                continue;
            }
            if (k == 27 || k == '\r' || k == '\n' || k == ' ' ||
                k == 'q' || k == 'Q') {
                break;
            }
        }
    }
}

/* Returns selected 1-based line number to jump to, or 0 on ESC close */
static uint16_t show_error_modal(const se_host_api_t *host,
                                 const z80asm_ctx_t *ctx)
{
    uint8_t rows, cols;
    int w = 66;
    int vis = 8;
    int h;
    int top, left;
    int cur = 0;
    int scroll = 0;
    char hdr[80];
    char line[96];

    get_geom(host, &rows, &cols);
    if (w > cols - 2) w = cols - 2;
    if (rows < 18) vis = 5;
    h = vis + 6;
    top = ((int)rows - h) / 2;
    if (top < 1) top = 1;
    left = ((int)cols - w) / 2 + 1;
    if (left < 1) left = 1;

    snprintf(hdr, sizeof(hdr), "Z80 ASSEMBLER - %d ERROR%s",
             ctx->err_count, ctx->err_count == 1 ? "" : "S");

    host->hide_cursor();
    for (;;) {
        int i;
        if (cur < scroll) scroll = cur;
        if (cur >= scroll + vis) scroll = cur - vis + 1;

        emit_border(host, top + 0, left, w, '=');
        emit_row_text(host, top + 1, left, w, hdr, 1, 1);
        emit_border(host, top + 2, left, w, '-');

        for (i = 0; i < vis; i++) {
            int idx = scroll + i;
            if (idx < ctx->err_count) {
                snprintf(line, sizeof(line), "%cLine %04u: %.48s",
                         (idx == cur) ? '>' : ' ',
                         (unsigned)ctx->errors[idx].line_no,
                         ctx->errors[idx].msg);
                emit_row_text(host, top + 3 + i, left, w, line,
                              idx == cur, 0);
            } else {
                emit_row_text(host, top + 3 + i, left, w, "", 0, 0);
            }
        }

        emit_border(host, top + 3 + vis, left, w, '-');
        emit_row_text(host, top + 4 + vis, left, w,
                      "[Up/Dn] Select  [Enter] Jump to Line  [ESC] Close",
                      0, 1);
        emit_border(host, top + 5 + vis, left, w, '=');

        {
            int k = read_nav_key(host);
            if (k == 27 || k == 'q' || k == 'Q') {
                return 0;
            }
            if (k == '\r' || k == '\n') {
                return ctx->errors[cur].line_no;
            }
            if (k == NAV_KEY_UP && cur > 0) {
                cur--;
            } else if (k == NAV_KEY_DOWN && cur + 1 < ctx->err_count) {
                cur++;
            } else if (k == NAV_KEY_PGUP) {
                cur -= vis;
                if (cur < 0) cur = 0;
            } else if (k == NAV_KEY_PGDN) {
                cur += vis;
                if (cur >= ctx->err_count) cur = ctx->err_count - 1;
            }
        }
    }
}

/*----------------------------------------------------------------------------
 * Plugin ABI Entry Points: execute, about, config
 *--------------------------------------------------------------------------*/
static int z80asm_execute(const se_host_api_t *host, void *arg)
{
    z80asm_ctx_t *ctx;
    const char *src_name;
    char out_path[Z80_PATH_MAX];
    char status[96];
    int ok;

    (void)arg;
    if (!host || !host->fetch_line || !host->get_total_lines) {
        return SE_PLUGIN_ERR;
    }

    ctx = (z80asm_ctx_t *)calloc(1, sizeof(z80asm_ctx_t));
    if (!ctx) {
        if (host->set_status_msg) {
            host->set_status_msg("Z80ASM: Out of memory");
        }
        return SE_PLUGIN_ERR;
    }

    z80_ctx_init(ctx, &s_cfg);
    src_name = (host->get_doc_filename && host->get_doc_filename())
               ? host->get_doc_filename() : "(Untitled)";
    {
        const char *slash = strrchr(src_name, '/');
        if (slash && slash > src_name) {
            size_t dlen = (size_t)(slash - src_name);
            if (dlen >= sizeof(ctx->base_dir)) {
                dlen = sizeof(ctx->base_dir) - 1;
            }
            memcpy(ctx->base_dir, src_name, dlen);
            ctx->base_dir[dlen] = '\0';
        }
    }

    ok = z80_assemble_host(ctx, host);
    if (!ok) {
        uint16_t jump_line = show_error_modal(host, ctx);
        if (jump_line > 0 && host->set_cursor) {
            host->set_cursor((uint16_t)(jump_line - 1), 0);
        }
        if (host->set_status_msg) {
            snprintf(status, sizeof(status),
                     "Z80ASM: %d error(s) - Line %u: %.40s",
                     ctx->err_count,
                     (unsigned)ctx->errors[0].line_no,
                     ctx->errors[0].msg);
            host->set_status_msg(status);
        }
        host->show_cursor();
        if (host->redraw_screen) {
            host->redraw_screen();
        }
        free(ctx);
        return SE_PLUGIN_OK;
    }

    derive_com_path(src_name, out_path, sizeof(out_path));
    if (s_cfg.prompt_output || strcmp(src_name, "(Untitled)") == 0) {
        if (host->save_file_dialog) {
            char chosen[Z80_PATH_MAX];
            snprintf(chosen, sizeof(chosen), "%s", out_path);
            if (!host->save_file_dialog(chosen, sizeof(chosen)) ||
                chosen[0] == '\0') {
                host->show_cursor();
                if (host->redraw_screen) {
                    host->redraw_screen();
                }
                free(ctx);
                return SE_PLUGIN_OK;
            }
            snprintf(out_path, sizeof(out_path), "%s", chosen);
        }
    }

    {
        int w_ok = write_com_file(out_path, ctx->image, ctx->image_len);
        char aux_path[Z80_PATH_MAX];
        if (w_ok && s_cfg.emit_lst) {
            derive_ext_path(out_path, ".LST", ".lst",
                            aux_path, sizeof(aux_path));
            (void)z80_write_lst_file(ctx, host, aux_path);
        }
        if (w_ok && s_cfg.emit_sym) {
            derive_ext_path(out_path, ".SYM", ".sym",
                            aux_path, sizeof(aux_path));
            (void)z80_write_sym_file(ctx, aux_path);
        }
        show_success_modal(host, ctx, src_name, out_path, w_ok);
        if (host->set_status_msg) {
            if (w_ok) {
                snprintf(status, sizeof(status),
                         "Z80ASM: Built %.32s (%u B)",
                         base_name_of(out_path), (unsigned)ctx->image_len);
            } else {
                snprintf(status, sizeof(status),
                         "Z80ASM: Failed writing %.32s",
                         base_name_of(out_path));
            }
            host->set_status_msg(status);
        }
    }

    host->show_cursor();
    if (host->redraw_screen) {
        host->redraw_screen();
    }
    free(ctx);
    return SE_PLUGIN_OK;
}

static int z80asm_about(const se_host_api_t *host, void *arg)
{
    uint8_t rows, cols;
    int w = 58;
    int h = 10;
    int top, left;

    (void)arg;
    get_geom(host, &rows, &cols);
    if (w > cols - 2) w = cols - 2;
    top = ((int)rows - h) / 2;
    if (top < 1) top = 1;
    left = ((int)cols - w) / 2 + 1;
    if (left < 1) left = 1;

    host->hide_cursor();
    emit_border(host, top + 0, left, w, '=');
    emit_row_text(host, top + 1, left, w, "ABOUT Z80ASM PLUGIN", 1, 1);
    emit_border(host, top + 2, left, w, '-');
    emit_row_text(host, top + 3, left, w,
                  "  Z80ASM v" SE_LNX_PLUG_VER_Z80ASM_STR
                  " - In-Editor 2-Pass Z80 Assembler", 0, 0);
    emit_row_text(host, top + 4, left, w,
                  "  Dialect : Zilog Z80 (CB/DD/ED/FD + ORG/EQU/DB/DW/DS)",
                  0, 0);
    emit_row_text(host, top + 5, left, w,
                  "  Target  : CP/M .COM Binary (Origin 0100H)", 0, 0);
    emit_row_text(host, top + 6, left, w,
                  "  ABI     : SE Loadable Shared Object (.so)", 0, 0);
    emit_border(host, top + 7, left, w, '-');
    emit_row_text(host, top + 8, left, w,
                  "[Enter] / [ESC] Close", 0, 1);
    emit_border(host, top + 9, left, w, '=');

    for (;;) {
        int k = read_nav_key(host);
        if (k == 27 || k == '\r' || k == '\n' || k == ' ' ||
            k == 'q' || k == 'Q') {
            break;
        }
    }
    host->show_cursor();
    if (host->redraw_screen) {
        host->redraw_screen();
    }
    return SE_PLUGIN_OK;
}

static int z80asm_config(const se_host_api_t *host, void *arg)
{
    uint8_t rows, cols;
    int w = 56;
    int h = 10;
    int top, left;
    char l1[64], l2[64], l3[64], l4[64];

    (void)arg;
    get_geom(host, &rows, &cols);
    if (w > cols - 2) w = cols - 2;
    top = ((int)rows - h) / 2;
    if (top < 1) top = 1;
    left = ((int)cols - w) / 2 + 1;
    if (left < 1) left = 1;

    host->hide_cursor();
    for (;;) {
        snprintf(l1, sizeof(l1), "  [1] Case-Sensitive Symbols : %s",
                 s_cfg.case_sensitive ? "ON " : "OFF");
        snprintf(l2, sizeof(l2), "  [2] Prompt Output Filename : %s",
                 s_cfg.prompt_output ? "ON " : "OFF");
        snprintf(l3, sizeof(l3), "  [3] Auto-Emit .LST Listing : %s",
                 s_cfg.emit_lst ? "ON " : "OFF");
        snprintf(l4, sizeof(l4), "  [4] Auto-Emit .SYM Symbols : %s",
                 s_cfg.emit_sym ? "ON " : "OFF");

        emit_border(host, top + 0, left, w, '=');
        emit_row_text(host, top + 1, left, w, "Z80ASM CONFIGURATION", 1, 1);
        emit_border(host, top + 2, left, w, '-');
        emit_row_text(host, top + 3, left, w, l1, 0, 0);
        emit_row_text(host, top + 4, left, w, l2, 0, 0);
        emit_row_text(host, top + 5, left, w, l3, 0, 0);
        emit_row_text(host, top + 6, left, w, l4, 0, 0);
        emit_border(host, top + 7, left, w, '-');
        emit_row_text(host, top + 8, left, w,
                      "[1-4] Toggle   [Enter/ESC] Save & Close", 0, 1);
        emit_border(host, top + 9, left, w, '=');

        {
            int k = read_nav_key(host);
            if (k == '1') {
                s_cfg.case_sensitive = !s_cfg.case_sensitive;
            } else if (k == '2') {
                s_cfg.prompt_output = !s_cfg.prompt_output;
            } else if (k == '3') {
                s_cfg.emit_lst = !s_cfg.emit_lst;
            } else if (k == '4') {
                s_cfg.emit_sym = !s_cfg.emit_sym;
            } else if (k == 27 || k == '\r' || k == '\n' ||
                       k == 'q' || k == 'Q') {
                break;
            }
        }
    }
    host->show_cursor();
    if (host->redraw_screen) {
        host->redraw_screen();
    }
    return SE_PLUGIN_OK;
}

static const se_plugin_desc_t k_z80asm_desc = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_MODAL_UI | SE_CAP_HAS_ABOUT | SE_CAP_HAS_CONFIG,
    "Z80ASM",
    "Z80 Assembler (.ASM -> .COM)",
    z80asm_execute,
    z80asm_about,
    z80asm_config,
    NULL
};

const se_plugin_desc_t *se_plugin_get_descriptor(void)
{
    return &k_z80asm_desc;
}

SE_PLUGIN_DECLARE_VERSION_META(SE_LNX_PLUG_VER_Z80ASM_STR,
                               SE_LNX_PLUG_VER_Z80ASM_META)
