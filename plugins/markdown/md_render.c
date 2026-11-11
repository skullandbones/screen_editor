/*==============================================================================
 * MD_RENDER.C: Markdown Terminal Renderer & Status Bar Engine
 *
 * Purpose:
 *   Handles VT100 / ANSI styled document rendering for the Markdown reader:
 *   H1 inverse headers, H2 bold cyan, H3 bold yellow, blockquotes, bullets,
 *   fenced code blocks, status bar metrics, and help/about modal dialogs.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "markdown.h"

static void render_inline(const se_host_api_t *host, const char *text,
                          size_t len, int base_style, uint8_t max_cols)
{
    size_t i = 0;
    uint8_t col = 0;
    int in_bold = 0;
    int in_italic = 0;
    int in_code = 0;

    (void)base_style;

    while (i < len && col < max_cols) {
        /* Inline code `code` */
        if (text[i] == '`') {
            in_code = !in_code;
            if (in_code) {
                host->print_str("\033[36;7m");
            } else {
                host->print_str("\033[0m");
                if (in_bold) host->print_str("\033[1m");
                if (in_italic) host->print_str("\033[3m");
            }
            i++;
            continue;
        }

        /* Bold **bold** */
        if (i + 1 < len && text[i] == '*' && text[i + 1] == '*' && !in_code) {
            in_bold = !in_bold;
            if (in_bold) {
                host->print_str("\033[1m");
            } else {
                host->print_str("\033[22m");
            }
            i += 2;
            continue;
        }

        /* Italic *italic* */
        if (text[i] == '*' && !in_code) {
            in_italic = !in_italic;
            if (in_italic) {
                host->print_str("\033[3m");
            } else {
                host->print_str("\033[23m");
            }
            i++;
            continue;
        }

        host->putc(text[i]);
        col++;
        i++;
    }
    host->print_str("\033[0m");
}

void md_render_viewport(md_viewer_state_t *st)
{
    const se_host_api_t *host = st->host;
    int in_fence = 0;
    uint16_t row;
    uint8_t r;
    char line_buf[1024];

    /* Determine code fence state at top_visible_row */
    for (row = 0; row < st->top_visible_row; row++) {
        uint16_t len = host->fetch_line(row, line_buf, sizeof(line_buf));
        if (md_is_code_fence(line_buf, len)) {
            in_fence = !in_fence;
        }
    }

    /* Render text rows 1 .. viewport_rows */
    for (r = 1; r <= st->viewport_rows; r++) {
        uint16_t doc_row = st->top_visible_row + (r - 1);
        host->locate(r, 1);

        if (doc_row >= st->total_lines) {
            host->print_str("\033[0m~");
            host->print_str("\033[K");
            continue;
        }

        uint16_t len = host->fetch_line(doc_row, line_buf, sizeof(line_buf));
        md_line_info_t info;
        md_parse_line(line_buf, len, in_fence, &info);

        if (info.type == MD_LINE_CODE_FENCE) {
            in_fence = !in_fence;
        }

        switch (info.type) {
        case MD_LINE_H1: {
            host->print_str("\033[7;1m ");
            size_t c;
            for (c = 0; c < info.content_len && c < (size_t)(st->cols - 3); c++)
            {
                host->putc(info.content[c]);
            }
            for (; c < (size_t)(st->cols - 1); c++) {
                host->putc(' ');
            }
            host->print_str("\033[0m");
            break;
        }
        case MD_LINE_H2:
            host->print_str("\033[1;36m## \033[0m");
            render_inline(host, info.content, info.content_len, 1,
                          st->cols - 4);
            host->print_str("\033[K");
            break;
        case MD_LINE_H3:
            host->print_str("\033[1;33m### \033[0m");
            render_inline(host, info.content, info.content_len, 1,
                          st->cols - 5);
            host->print_str("\033[K");
            break;
        case MD_LINE_H4:
            host->print_str("\033[1m#### \033[0m");
            render_inline(host, info.content, info.content_len, 1,
                          st->cols - 6);
            host->print_str("\033[K");
            break;
        case MD_LINE_HRULE: {
            uint8_t c;
            host->print_str("\033[2m");
            for (c = 0; c < st->cols; c++) {
                host->putc('-');
            }
            host->print_str("\033[0m");
            break;
        }
        case MD_LINE_BLOCKQUOTE:
            host->print_str("\033[36m│ \033[0m");
            render_inline(host, info.content, info.content_len, 0,
                          st->cols - 3);
            host->print_str("\033[K");
            break;
        case MD_LINE_BULLET:
            host->print_str("  \033[1m•\033[0m ");
            render_inline(host, info.content, info.content_len, 0,
                          st->cols - 5);
            host->print_str("\033[K");
            break;
        case MD_LINE_NUMBERED: {
            host->print_str("  ");
            size_t p;
            for (p = 0; p < info.prefix_len; p++) {
                host->putc(line_buf[p]);
            }
            render_inline(host, info.content, info.content_len, 0,
                          st->cols - (uint8_t)info.prefix_len - 2);
            host->print_str("\033[K");
            break;
        }
        case MD_LINE_CODE_FENCE:
            host->print_str("\033[2;37m");
            host->print_str(line_buf);
            host->print_str("\033[0m\033[K");
            break;
        case MD_LINE_CODE:
            host->print_str("    \033[32m");
            host->print_str(line_buf);
            host->print_str("\033[0m\033[K");
            break;
        case MD_LINE_NORMAL:
        default:
            render_inline(host, info.content, info.content_len, 0,
                          st->cols);
            host->print_str("\033[K");
            break;
        }
    }

    /* Blank separator row */
    if (st->rows > 2) {
        host->locate(st->rows - 1, 1);
        host->print_str("\033[0m\033[K");
    }
}

void md_render_status_bar(md_viewer_state_t *st)
{
    const se_host_api_t *host = st->host;
    char sb_buf[128];
    uint16_t cur_line = st->top_visible_row + 1;
    uint8_t lpad = (st->cols >= 78) ? ((st->cols - 78) / 2) : 0;
    uint8_t i;

    host->locate(st->rows, 1);
    host->print_str("\033[7m");

    for (i = 0; i < lpad; i++) {
        host->putc(' ');
    }

    snprintf(sb_buf, sizeof(sb_buf),
             "| %-14.14s |  %2ux%-2u | [READ-ONLY: MARKDOWN]   |"
             " Line %4u/%-4u Col 0   |",
             st->filename[0] ? st->filename : "UNTITLED",
             st->cols, st->rows,
             cur_line, st->total_lines);

    host->print_str(sb_buf);

    size_t printed = lpad + strlen(sb_buf);
    for (; printed < st->cols; printed++) {
        host->putc(' ');
    }

    host->print_str("\033[0m");
}

void md_show_help(md_viewer_state_t *st)
{
    st->host->modal_alert("MARKDOWN VIEWER KEYS",
        "Up/Down/PgUp/PgDn: Scroll   Left/Right: Pan",
        "q/ESC/^P: Return to Editor   s: Export Text");
}

void md_show_about(md_viewer_state_t *st)
{
    st->host->modal_alert("About Markdown Viewer",
        "Plugin Name : MARKDOWN.SO  v1.0.0 (Linux x86_64)",
        "Mode        : Read-Only Document Reader");
}

void md_export_rendered(md_viewer_state_t *st)
{
    char out_name[128];
    snprintf(out_name, sizeof(out_name), "%s.txt",
             st->filename[0] ? st->filename : "rendered");

    FILE *fp = fopen(out_name, "w");
    if (!fp) {
        st->host->modal_alert("Export Failed",
                              "Could not open output file for writing.",
                              out_name);
        return;
    }

    char line_buf[1024];
    uint16_t r;
    for (r = 0; r < st->total_lines; r++) {
        st->host->fetch_line(r, line_buf, sizeof(line_buf));
        fprintf(fp, "%s\n", line_buf);
    }
    fclose(fp);

    st->host->modal_alert("Export Successful",
                          "Rendered document exported to disk:",
                          out_name);
}
