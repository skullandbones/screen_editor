/*==============================================================================
 * ASMCONV.C: Native Linux Shared Object Z80 Assembler Dialect Converter Plugin
 *
 * Purpose:
 *   Main plugin entry point exporting se_plugin_get_descriptor.
 *   Provides dialect auto-detection, mixed-dialect inconsistency checking,
 *   whole-file batch harmonization ([H]), and interactive step-through
 *   anomaly review with live [Tab] toggle.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "asmconv.h"
#include "../ver_gen/ver_linux_asmconv.h"

#define BOX_WIDTH 50

static int plugin_execute(const se_host_api_t *host, void *arg);
static int plugin_about(const se_host_api_t *host, void *arg);

static const se_plugin_desc_t s_asmconv_descriptor = {
    SE_PLUGIN_MAGIC,
    SE_PLUGIN_ABI_VERSION,
    SE_CAP_DOC_MUTATE | SE_CAP_MODAL_UI | SE_CAP_HAS_ABOUT,
    "ASMCONV",
    "Z80 Assembler Dialect Converter",
    plugin_execute,
    plugin_about,
    NULL,
    NULL
};

const se_plugin_desc_t *se_plugin_get_descriptor(void)
{
    return &s_asmconv_descriptor;
}

SE_PLUGIN_DECLARE_VERSION_META(SE_LNX_PLUG_VER_ASMCONV_STR,
                               SE_LNX_PLUG_VER_ASMCONV_META)

static int plugin_about(const se_host_api_t *host, void *arg)
{
    (void)arg;
    if (!host) return SE_PLUGIN_ERR;
    host->modal_alert("About AsmConv",
        "Plugin Name : ASMCONV.SO  v" SE_LNX_PLUG_VER_ASMCONV_STR
        " (Linux x86_64)",
        "Dialects    : M80 / SLR, z88dk, sjasmplus, DRI MAC");
    return SE_PLUGIN_OK;
}

/* Draw a horizontal rule e.g. +--------------------------------+ */
static void draw_horiz_border(const se_host_api_t *host, uint8_t row,
                              uint8_t left, uint8_t width)
{
    uint8_t i;
    host->locate(row, left);
    host->putc('+');
    for (i = 0; i < width - 2; i++) {
        host->putc('-');
    }
    host->putc('+');
}

/* Draw a formatted row inside the box frame */
static void draw_box_row(const se_host_api_t *host, uint8_t row, uint8_t left,
                         uint8_t width, const char *str, int centered)
{
    uint8_t interior_w = (uint8_t)(width - 2);
    size_t len = str ? strlen(str) : 0;
    uint8_t pad_left = 1;
    uint8_t pad_right = 0;
    size_t i;

    if (len > interior_w) len = interior_w;

    if (centered) {
        pad_left = (uint8_t)((interior_w - len) / 2);
        pad_right = (uint8_t)(interior_w - len - pad_left);
    } else {
        pad_right = (uint8_t)(interior_w - len - pad_left);
    }

    host->locate(row, left);
    host->putc('|');
    for (i = 0; i < pad_left; i++) host->putc(' ');
    for (i = 0; i < len; i++) host->putc(str[i]);
    for (i = 0; i < pad_right; i++) host->putc(' ');
    host->putc('|');
}

/* Render the 50x7 'Please wait...' processing modal */
static void show_wait_modal(const se_host_api_t *host, const char *msg)
{
    uint8_t rows, cols, top, left;

    if (!host) return;
    host->get_geometry(&rows, &cols);
    top = (rows > 7) ? (uint8_t)((rows - 7) / 2) : 0;
    left = (cols > BOX_WIDTH) ? (uint8_t)((cols - BOX_WIDTH) / 2) : 0;

    host->hide_cursor();
    draw_horiz_border(host, top, left, BOX_WIDTH);
    draw_box_row(host, top + 1, left, BOX_WIDTH,
                 "CONVERT ASSEMBLER DIALECT", 1);
    draw_horiz_border(host, top + 2, left, BOX_WIDTH);
    draw_box_row(host, top + 3, left, BOX_WIDTH,
                 msg ? msg : "Processing Document...", 1);
    draw_box_row(host, top + 4, left, BOX_WIDTH, "", 0);
    draw_box_row(host, top + 5, left, BOX_WIDTH, "Please wait...", 1);
    draw_horiz_border(host, top + 6, left, BOX_WIDTH);
}

/* Render the 50x7 completion modal */
static void show_completion_modal(const se_host_api_t *host, const char *msg)
{
    uint8_t rows, cols, top, left;

    if (!host) return;
    host->get_geometry(&rows, &cols);
    top = (rows > 7) ? (uint8_t)((rows - 7) / 2) : 0;
    left = (cols > BOX_WIDTH) ? (uint8_t)((cols - BOX_WIDTH) / 2) : 0;

    host->hide_cursor();
    draw_horiz_border(host, top, left, BOX_WIDTH);
    draw_box_row(host, top + 1, left, BOX_WIDTH,
                 "CONVERT ASSEMBLER DIALECT", 1);
    draw_horiz_border(host, top + 2, left, BOX_WIDTH);
    draw_box_row(host, top + 3, left, BOX_WIDTH,
                 msg ? msg : "Conversion Complete", 1);
    draw_box_row(host, top + 4, left, BOX_WIDTH, "", 0);
    draw_box_row(host, top + 5, left, BOX_WIDTH,
                 "Press any key to continue", 1);
    draw_horiz_border(host, top + 6, left, BOX_WIDTH);
}

static void wait_for_any_key(const se_host_api_t *host)
{
    int k;
    while ((k = host->get_key()) <= 0) {
        usleep(5000);
    }
}

/* Render the 50x7 interactive step-through resolver modal */
static void render_resolver_dialog(const se_host_api_t *host,
                                   uint8_t top, uint8_t left,
                                   const asm_anomaly_t *anom,
                                   const char *orig_line,
                                   int view_mode)
{
    char title_buf[64];
    char line_buf[64];
    const char *content_line;

    draw_horiz_border(host, top, left, BOX_WIDTH);
    draw_box_row(host, top + 1, left, BOX_WIDTH,
                 "RESOLVE DIALECT ANOMALY", 1);
    draw_horiz_border(host, top + 2, left, BOX_WIDTH);

    if (view_mode == 0) {
        snprintf(title_buf, sizeof(title_buf),
                 "Line %u: [PROPOSED FIX] (Tab: Flip)",
                 anom->row + 1);
        content_line = anom->proposed_fix;
    } else {
        snprintf(title_buf, sizeof(title_buf),
                 "Line %u: [ORIGINAL LINE] (Tab: Flip)",
                 anom->row + 1);
        content_line = orig_line;
    }
    draw_box_row(host, top + 3, left, BOX_WIDTH, title_buf, 0);

    snprintf(line_buf, sizeof(line_buf), "> %-.44s",
             content_line ? content_line : "");
    draw_box_row(host, top + 4, left, BOX_WIDTH, line_buf, 0);

    draw_box_row(host, top + 5, left, BOX_WIDTH, "", 0);
    draw_box_row(host, top + 6, left, BOX_WIDTH,
                 "[Enter]=Accept  [Tab]=Flip  [S]=Skip  [ESC]=Exit", 1);
    draw_horiz_border(host, top + 7, left, BOX_WIDTH);
}

/* Step-Through Interactive Resolver Loop */
static int run_step_resolver(const se_host_api_t *host,
                             asm_detection_result_t *res)
{
    uint8_t rows, cols, top, left;
    uint16_t i;
    int modified = 0;

    host->get_geometry(&rows, &cols);
    top = (rows > 8) ? (uint8_t)((rows - 8) / 2) : 0;
    left = (cols > BOX_WIDTH) ? (uint8_t)((cols - BOX_WIDTH) / 2) : 0;

    for (i = 0; i < res->anomaly_count; i++) {
        asm_anomaly_t *anom = &res->anomalies[i];
        char orig_line[ASM_LINE_MAX];
        int view_mode = 0; /* 0 = proposed fix, 1 = original line */
        int k;

        host->fetch_line(anom->row, orig_line, sizeof(orig_line));
        host->set_cursor(anom->row, anom->col);
        host->redraw_screen();
        host->hide_cursor();

        render_resolver_dialog(host, top, left, anom, orig_line, view_mode);

        while (1) {
            while ((k = host->get_key()) <= 0) {
                usleep(5000);
            }

            if (k == '\t' || k == ' ') {
                view_mode = !view_mode;
                render_resolver_dialog(host, top, left, anom, orig_line,
                                       view_mode);
                continue;
            }

            if (k == KEY_ENTER || k == '\r' || k == '\n') {
                host->store_line(anom->row, anom->proposed_fix);
                modified = 1;
                break;
            }

            if (k == 's' || k == 'S' || k == 'n' || k == 'N') {
                /* Skip this anomaly */
                break;
            }

            if (k == 'a' || k == 'A') {
                /* Accept all remaining anomalies */
                uint16_t j;
                for (j = i; j < res->anomaly_count; j++) {
                    host->store_line(res->anomalies[j].row,
                                     res->anomalies[j].proposed_fix);
                }
                modified = 1;
                host->show_cursor();
                return modified;
            }

            if (k == KEY_ESC || k == 'q' || k == 'Q') {
                if (k == KEY_ESC && host->check_key && host->check_key()) {
                    /* Trailing escape sequence bytes: consume and ignore */
                    while (host->check_key()) {
                        host->get_key();
                    }
                    continue;
                }
                host->show_cursor();
                return modified;
            }
        }
    }

    host->show_cursor();
    return modified;
}

static int plugin_execute(const se_host_api_t *host, void *arg)
{
    asm_detection_result_t res;
    asm_line_parts_t parts;
    char line_buf[ASM_LINE_MAX];
    uint8_t rows, cols, top, left;
    uint16_t r1 = 0, c1 = 0, r2 = 0, c2 = 0;
    uint16_t total, r;
    int is_block = 0;
    int doc_modified = 0;
    int k;

    (void)arg;
    if (!host) return SE_PLUGIN_ERR;

    total = host->get_total_lines();
    if (total == 0) {
        host->set_status_msg("Document is empty");
        return SE_PLUGIN_OK;
    }

    if (host->get_block_bounds(&r1, &c1, &r2, &c2)) {
        if (r2 >= total) r2 = (uint16_t)(total - 1);
        is_block = 1;
    } else {
        r1 = 0;
        r2 = (uint16_t)(total - 1);
        is_block = 0;
    }

    while (1) {
        /* Show 'Please wait...' modal during initial scanning */
        show_wait_modal(host, "Scanning Dialect Structure...");

        /* 1. Pass 1: Fingerprint Token Heuristic Pre-scan */
        asm_detect_init(&res);
        for (r = r1; r <= r2 && r < total; r++) {
            uint16_t len = host->fetch_line(r, line_buf, sizeof(line_buf));
            if (len == 0 && line_buf[0] == '\0') continue;
            asm_parse_line(line_buf, &parts);
            asm_scan_line_scores(&parts, res.scores);
            res.total_scanned_lines++;
        }
        asm_detect_calc_dominant(&res);

        /* 2. Pass 2: Anomaly & Inconsistency Validation */
        for (r = r1; r <= r2 && r < total; r++) {
            host->fetch_line(r, line_buf, sizeof(line_buf));
            asm_parse_line(line_buf, &parts);
            asm_check_line_anomalies(r, &parts, res.dominant_dialect, &res);
        }

        host->get_geometry(&rows, &cols);
        top = (rows > 16) ? (uint8_t)((rows - 16) / 2) : 0;
        left = (cols > BOX_WIDTH) ? (uint8_t)((cols - BOX_WIDTH) / 2) : 0;

render_modal:
        host->hide_cursor();

        /* 3. Render Main Converter Modal */
        draw_horiz_border(host, top, left, BOX_WIDTH);
        draw_box_row(host, top + 1, left, BOX_WIDTH,
                     "CONVERT ASSEMBLER DIALECT", 1);
        draw_horiz_border(host, top + 2, left, BOX_WIDTH);

        {
            char row_txt[48];
            if (res.dominant_dialect == DIALECT_NEUTRAL) {
                snprintf(row_txt, sizeof(row_txt),
                         "Detected : Generic Zilog (Neutral)");
            } else {
                snprintf(row_txt, sizeof(row_txt),
                         "Detected : %-.22s (%u%% conf)",
                         asm_dialect_name(res.dominant_dialect),
                         res.confidence_pct);
            }
            draw_box_row(host, top + 3, left, BOX_WIDTH, row_txt, 0);

            if (res.anomaly_count > 0) {
                snprintf(row_txt, sizeof(row_txt),
                         "Status   : [! MIXED / %u ANOMALIES !]",
                         res.anomaly_count);
            } else {
                snprintf(row_txt, sizeof(row_txt),
                         "Status   : [CONSISTENT / 0 ANOMALIES]");
            }
            draw_box_row(host, top + 4, left, BOX_WIDTH, row_txt, 0);

            snprintf(row_txt, sizeof(row_txt), "Scope    : [%s / %u lines]",
                     is_block ? "Selected Block" : "Entire Document",
                     (uint16_t)(r2 - r1 + 1));
            draw_box_row(host, top + 5, left, BOX_WIDTH, row_txt, 0);
        }

        draw_box_row(host, top + 6, left, BOX_WIDTH, "", 0);

        if (res.anomaly_count > 0) {
            char harm_txt[48];
            snprintf(harm_txt, sizeof(harm_txt),
                     "[H] Harmonize Anomalies to %-.4s (Whole File)",
                     (res.dominant_dialect == DIALECT_Z88DK) ? "z88" : "M80");
            draw_box_row(host, top + 7, left, BOX_WIDTH, harm_txt, 0);
            draw_box_row(host, top + 8, left, BOX_WIDTH,
                         "[S] Step-Through & Review Anomalies Live", 0);
            draw_box_row(host, top + 9, left, BOX_WIDTH,
                         "[1] Convert Entire Source to z88dk-z80asm", 0);
            draw_box_row(host, top + 10, left, BOX_WIDTH,
                         "[2] Convert Entire Source to sjasmplus / ZX", 0);
            draw_box_row(host, top + 11, left, BOX_WIDTH,
                         "[3] Convert Entire Source to Microsoft M80", 0);
            draw_box_row(host, top + 12, left, BOX_WIDTH,
                         "", 0);
            draw_box_row(host, top + 13, left, BOX_WIDTH,
                         "[H/S/1..3]=Action            [ESC]=Cancel", 1);
            draw_horiz_border(host, top + 14, left, BOX_WIDTH);
        } else {
            draw_box_row(host, top + 7, left, BOX_WIDTH,
                         "[1] Convert to z88dk-z80asm", 0);
            draw_box_row(host, top + 8, left, BOX_WIDTH,
                         "[2] Convert to sjasmplus / ZX Next", 0);
            draw_box_row(host, top + 9, left, BOX_WIDTH,
                         "[3] Convert to Microsoft M80 / SLR", 0);
            draw_box_row(host, top + 10, left, BOX_WIDTH,
                         "", 0);
            draw_box_row(host, top + 11, left, BOX_WIDTH,
                         "[1..3]=Select Target Dialect     [ESC]=Cancel", 1);
            draw_horiz_border(host, top + 12, left, BOX_WIDTH);
        }

        /* 4. Event Processing Loop */
        while (1) {
            while ((k = host->get_key()) <= 0) {
                usleep(5000);
            }

            /* Ignore cursor / arrow navigation keys without exiting */
            if (k == KEY_UP || k == KEY_DOWN || k == KEY_LEFT ||
                k == KEY_RIGHT) {
                continue;
            }

            if (k == KEY_ESC || k == 'q' || k == 'Q') {
                if (k == KEY_ESC && host->check_key && host->check_key()) {
                    /* Trailing escape sequence bytes: consume and ignore */
                    while (host->check_key()) {
                        host->get_key();
                    }
                    continue;
                }
                host->show_cursor();
                host->redraw_screen();
                return doc_modified ? SE_PLUGIN_DOC_MOD : SE_PLUGIN_OK;
            }

            /* [H]: Harmonize all anomalies in batch across whole file */
            if (k == 'h' || k == 'H') {
                if (res.anomaly_count == 0) {
                    host->show_cursor();
                    host->redraw_screen();
                    return doc_modified ? SE_PLUGIN_DOC_MOD : SE_PLUGIN_OK;
                }
                host->redraw_screen();
                show_wait_modal(host, "Harmonizing Dialect Anomalies...");
                uint16_t i;
                for (i = 0; i < res.anomaly_count; i++) {
                    host->store_line(res.anomalies[i].row,
                                     res.anomalies[i].proposed_fix);
                    doc_modified = 1;
                }
                if (doc_modified && host->doc_modified) {
                    *(host->doc_modified) = 1;
                }
                host->redraw_screen();
                show_completion_modal(host, "Harmonization Complete");
                wait_for_any_key(host);
                host->redraw_screen();
                break;
            }

            /* [S]: Interactive step-through anomaly resolver */
            if ((k == 's' || k == 'S') && res.anomaly_count > 0) {
                int mod = run_step_resolver(host, &res);
                if (mod) {
                    doc_modified = 1;
                    break;
                }
                host->redraw_screen();
                goto render_modal;
            }

            /* [1..3]: Convert whole scope to target dialect */
            if (k == '1' || k == '2' || k == '3') {
                if (total == 0) {
                    host->show_cursor();
                    host->redraw_screen();
                    return doc_modified ? SE_PLUGIN_DOC_MOD : SE_PLUGIN_OK;
                }
                if (total == 1) {
                    host->fetch_line(0, line_buf, sizeof(line_buf));
                    if (line_buf[0] == '\0') {
                        host->show_cursor();
                        host->redraw_screen();
                        return doc_modified ? SE_PLUGIN_DOC_MOD : SE_PLUGIN_OK;
                    }
                }
                uint8_t target = DIALECT_M80;
                if (k == '1') target = DIALECT_Z88DK;
                else if (k == '2') target = DIALECT_SJASMPLUS;
                else if (k == '3') target = DIALECT_M80;

                char wait_buf[48];
                snprintf(wait_buf, sizeof(wait_buf), "Converting to %s...",
                         asm_dialect_name(target));
                host->redraw_screen();
                show_wait_modal(host, wait_buf);

                for (r = r1; r <= r2 && r < total; r++) {
                    char dst[ASM_LINE_MAX];
                    host->fetch_line(r, line_buf, sizeof(line_buf));
                    asm_convert_line(line_buf, dst, sizeof(dst),
                                     res.dominant_dialect, target);
                    if (strcmp(line_buf, dst) != 0) {
                        host->store_line(r, dst);
                        doc_modified = 1;
                    }
                }

                if (doc_modified && host->doc_modified) {
                    *(host->doc_modified) = 1;
                }
                host->redraw_screen();
                show_completion_modal(host, "Conversion Complete");
                wait_for_any_key(host);
                host->redraw_screen();
                break;
            }
        }
    }
}
