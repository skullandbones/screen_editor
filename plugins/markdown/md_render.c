/*==============================================================================
 * MD_RENDER.C: Markdown Terminal Renderer & Status Bar Engine
 *
 * Purpose:
 *   Handles VT100 / ANSI styled document rendering for the Markdown reader:
 *   H1 inverse headers, H2 bold underline, H3/H4 bold, blockquotes, bullets,
 *   fenced code blocks, GFM tables, 78-char status bar, help modal, and
 *   streaming rendered text file export.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include "markdown.h"
#include "../ver_gen/ver_linux_markdown.h"

typedef struct {
    const se_host_api_t *host;
    FILE                *fp;
    uint8_t              col;
    uint8_t              max_cols;
    uint8_t              skip_cols;
} md_stream_t;

static void stream_putc(md_stream_t *s, char c)
{
    if (s->fp) {
        fputc(c, s->fp);
        return;
    }
    if (s->col >= s->skip_cols && (s->col - s->skip_cols) < s->max_cols) {
        s->host->putc(c);
    }
    s->col++;
}

static void stream_print(md_stream_t *s, const char *str)
{
    if (!str) return;
    if (s->fp) {
        fputs(str, s->fp);
        return;
    }
    s->host->print_str(str);
}

static void restore_style(md_stream_t *s, const char *base_style,
                          int in_bold, int in_italic)
{
    stream_print(s, "\033[0m");
    if (base_style && base_style[0]) {
        stream_print(s, base_style);
    }
    if (in_bold) {
        stream_print(s, "\033[1m");
    }
    if (in_italic) {
        stream_print(s, "\033[4m");
    }
}

static void render_inline_stream(md_stream_t *s, const char *text,
                                size_t len, const char *base_style)
{
    size_t i = 0;
    int in_bold = 0;
    int in_italic = 0;
    int in_code = 0;

    if (base_style && base_style[0]) {
        stream_print(s, base_style);
    }

    while (i < len) {
        /* Inline code `code` */
        if (text[i] == '`') {
            in_code = !in_code;
            if (in_code) {
                stream_print(s, "\033[7m");
            } else {
                restore_style(s, base_style, in_bold, in_italic);
            }
            i++;
            continue;
        }

        /* Check for markdown link [text](url) when not inside code */
        if (text[i] == '[' && !in_code) {
            size_t close_bracket = i + 1;
            while (close_bracket < len && text[close_bracket] != ']') {
                close_bracket++;
            }
            if (close_bracket + 1 < len && text[close_bracket] == ']' &&
                text[close_bracket + 1] == '(') {
                size_t close_paren = close_bracket + 2;
                while (close_paren < len && text[close_paren] != ')') {
                    close_paren++;
                }
                if (close_paren < len && text[close_paren] == ')') {
                    /* Valid [text](url) link */
                    stream_print(s, "\033[4m");
                    size_t t;
                    for (t = i + 1; t < close_bracket; t++) {
                        stream_putc(s, text[t]);
                    }
                    restore_style(s, base_style, in_bold, in_italic);
                    i = close_paren + 1;
                    continue;
                }
            }
        }

        /* Bold **bold** or __bold__ */
        if (i + 1 < len && !in_code &&
            ((text[i] == '*' && text[i + 1] == '*') ||
             (text[i] == '_' && text[i + 1] == '_'))) {
            in_bold = !in_bold;
            if (in_bold) {
                stream_print(s, "\033[1m");
            } else {
                restore_style(s, base_style, in_bold, in_italic);
            }
            i += 2;
            continue;
        }

        /* Italic *italic* or _italic_ */
        if (!in_code && (text[i] == '*' || text[i] == '_')) {
            in_italic = !in_italic;
            if (in_italic) {
                stream_print(s, "\033[4m");
            } else {
                restore_style(s, base_style, in_bold, in_italic);
            }
            i++;
            continue;
        }

        stream_putc(s, text[i]);
        i++;
    }
    stream_print(s, "\033[0m");
}

static void render_table_delim_stream(md_stream_t *s, uint8_t total_cols)
{
    uint8_t c1_w = (total_cols >= 100) ? 34 : 28;
    uint8_t c2_w = (total_cols > (uint8_t)(c1_w + 4))
                   ? (uint8_t)(total_cols - c1_w - 3) : 20;
    uint8_t i;

    stream_putc(s, '+');
    for (i = 0; i < c1_w; i++) stream_putc(s, '-');
    stream_putc(s, '+');
    for (i = 0; i < c2_w; i++) stream_putc(s, '-');
    stream_putc(s, '+');
}

static void render_table_row_stream(md_stream_t *s, const char *raw,
                                    size_t len, int is_header,
                                    uint8_t total_cols)
{
    uint8_t c1_w = (total_cols >= 100) ? 34 : 28;
    char cell1[128];
    char cell2[256];
    size_t i = 0;
    size_t c1_len = 0;
    size_t c2_len = 0;

    cell1[0] = '\0';
    cell2[0] = '\0';

    while (i < len && (raw[i] == ' ' || raw[i] == '\t')) i++;
    if (i < len && raw[i] == '|') i++;

    /* Extract cell 1 */
    while (i < len && (raw[i] == ' ' || raw[i] == '\t')) i++;
    while (i < len && raw[i] != '|') {
        if (c1_len + 1 < sizeof(cell1)) cell1[c1_len++] = raw[i];
        i++;
    }
    cell1[c1_len] = '\0';
    while (c1_len > 0 && (cell1[c1_len - 1] == ' ' ||
                          cell1[c1_len - 1] == '\t')) {
        cell1[--c1_len] = '\0';
    }

    if (i < len && raw[i] == '|') i++;

    /* Extract cell 2 */
    while (i < len && (raw[i] == ' ' || raw[i] == '\t')) i++;
    while (i < len && raw[i] != '|') {
        if (c2_len + 1 < sizeof(cell2)) cell2[c2_len++] = raw[i];
        i++;
    }
    cell2[c2_len] = '\0';
    while (c2_len > 0 && (cell2[c2_len - 1] == ' ' ||
                          cell2[c2_len - 1] == '\t' ||
                          cell2[c2_len - 1] == '\r')) {
        cell2[--c2_len] = '\0';
    }

    stream_putc(s, '|');
    stream_putc(s, ' ');

    if (is_header) stream_print(s, "\033[1m");
    for (i = 0; i < c1_len && i < (size_t)(c1_w - 2); i++) {
        stream_putc(s, cell1[i]);
    }
    if (is_header) stream_print(s, "\033[0m");

    for (; i < (size_t)(c1_w - 2); i++) {
        stream_putc(s, ' ');
    }
    stream_putc(s, ' ');
    stream_putc(s, '|');
    stream_putc(s, ' ');

    if (is_header) stream_print(s, "\033[1m");
    for (i = 0; i < c2_len && i < (size_t)(total_cols - c1_w - 5); i++) {
        stream_putc(s, cell2[i]);
    }
    if (is_header) stream_print(s, "\033[0m");

    for (; i < (size_t)(total_cols - c1_w - 5); i++) {
        stream_putc(s, ' ');
    }
    stream_putc(s, ' ');
    stream_putc(s, '|');
}

static void render_line_to_stream(md_stream_t *s, const md_line_info_t *info,
                                  const char *line_buf, size_t len,
                                  uint8_t total_cols, int is_table_header)
{
    (void)len;
    switch (info->type) {
    case MD_LINE_H1: {
        stream_print(s, "\033[7;1m ");
        size_t c;
        for (c = 0; c < info->content_len && c < (size_t)(total_cols - 2); c++)
        {
            stream_putc(s, info->content[c]);
        }
        for (; c < (size_t)(total_cols - 1); c++) {
            stream_putc(s, ' ');
        }
        stream_print(s, "\033[0m");
        break;
    }
    case MD_LINE_H2:
        render_inline_stream(s, info->content, info->content_len, "\033[1;4m");
        break;
    case MD_LINE_H3:
        render_inline_stream(s, info->content, info->content_len, "\033[1m");
        break;
    case MD_LINE_H4:
        render_inline_stream(s, info->content, info->content_len, "\033[1m");
        break;
    case MD_LINE_HRULE: {
        uint8_t c;
        stream_print(s, "\033[2m");
        for (c = 0; c < total_cols; c++) {
            stream_putc(s, '-');
        }
        stream_print(s, "\033[0m");
        break;
    }
    case MD_LINE_BLOCKQUOTE:
        stream_print(s, "\033[36m| \033[0m");
        render_inline_stream(s, info->content, info->content_len, "");
        break;
    case MD_LINE_BULLET:
        stream_print(s, "  * ");
        render_inline_stream(s, info->content, info->content_len, "");
        break;
    case MD_LINE_NUMBERED: {
        stream_print(s, "  ");
        size_t p;
        for (p = 0; p < info->prefix_len; p++) {
            stream_putc(s, line_buf[p]);
        }
        render_inline_stream(s, info->content, info->content_len, "");
        break;
    }
    case MD_LINE_CODE_FENCE: {
        stream_print(s, "--- [code block] ---");
        uint8_t c;
        for (c = 20; c < total_cols; c++) {
            stream_putc(s, '-');
        }
        break;
    }
    case MD_LINE_CODE:
        stream_print(s, "  ");
        size_t c;
        for (c = 0; c < len; c++) {
            stream_putc(s, line_buf[c]);
        }
        break;
    case MD_LINE_TABLE_DELIM:
        render_table_delim_stream(s, total_cols);
        break;
    case MD_LINE_TABLE_ROW:
        render_table_row_stream(s, line_buf, len, is_table_header, total_cols);
        break;
    case MD_LINE_NORMAL:
    default:
        render_inline_stream(s, info->content, info->content_len, "");
        break;
    }
}

void md_render_viewport(md_viewer_state_t *st)
{
    const se_host_api_t *host = st->host;
    int in_fence = 0;
    int last_was_table = 0;
    uint16_t row;
    uint8_t r;
    char line_buf[1024];

    /* Determine code fence state and table context at top_visible_row */
    for (row = 0; row < st->top_visible_row; row++) {
        uint16_t len = host->fetch_line(row, line_buf, sizeof(line_buf));
        if (md_is_code_fence(line_buf, len)) {
            in_fence = !in_fence;
        }
        md_line_info_t info;
        md_parse_line(line_buf, len, in_fence, &info);
        if (info.type == MD_LINE_TABLE_ROW || info.type == MD_LINE_TABLE_DELIM)
        {
            last_was_table = 1;
        } else {
            last_was_table = 0;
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

        int is_header = 0;
        if (info.type == MD_LINE_TABLE_ROW) {
            if (!last_was_table) is_header = 1;
            last_was_table = 1;
        } else if (info.type == MD_LINE_TABLE_DELIM) {
            last_was_table = 1;
        } else {
            last_was_table = 0;
        }

        md_stream_t stream;
        stream.host = host;
        stream.fp = NULL;
        stream.col = 0;
        stream.max_cols = st->cols;
        stream.skip_cols = st->view_left_col;

        render_line_to_stream(&stream, &info, line_buf, len,
                              st->cols, is_header);
        host->print_str("\033[0m\033[K");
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
    char fn_buf[96];
    uint16_t cur_line = st->top_visible_row + 1;
    uint8_t lpad = (st->cols >= 78) ? ((st->cols - 78) / 2) : 0;
    uint8_t i;

    /* Format filename with '#' marker (e.g. "README.MD#") */
    const char *src_fn = (st->filename[0]) ? st->filename : "UNTITLED";
    snprintf(fn_buf, sizeof(fn_buf), "%s#", src_fn);

    host->locate(st->rows, 1);
    host->print_str("\033[7m");

    for (i = 0; i < lpad; i++) {
        host->putc(' ');
    }

    snprintf(sb_buf, sizeof(sb_buf),
             "| %-14.14s |  %2ux%-2u | Linux | ^K: Help screen |"
             " Line %4u/%-4u Col %-3u |",
             fn_buf, st->cols, st->rows,
             cur_line, st->total_lines, st->view_left_col);

    host->print_str(sb_buf);

    size_t printed = lpad + strlen(sb_buf);
    for (; printed < st->cols; printed++) {
        host->putc(' ');
    }

    host->print_str("\033[0m");
}

void md_show_help(md_viewer_state_t *st)
{
    const se_host_api_t *host = st->host;
    host->print_str("\033[2J\033[H");
    host->print_str("\033[1m           MARKDOWN VIEWER KEYS\033[0m\r\n\r\n");
    host->print_str("  FILE & SYSTEM:\r\n");
    host->print_str("    Ctrl+S           Save rendered text file "
                    "Ctrl+Q          Quit to OS\r\n");
    host->print_str("    Ctrl+P / ESC     Return to editor        "
                    "q / Q           Return to editor\r\n");
    host->print_str("    Ctrl+K           Markdown viewer help\r\n\r\n");
    host->print_str("  NAVIGATION & SCROLLING:\r\n");
    host->print_str("    Up / Down Arrow  Scroll up / down 1 line "
                    "Enter           Scroll down 1 line\r\n");
    host->print_str("    Ctrl+U / PgUp    Page Up                 "
                    "Ctrl+V / PgDn   Page Down\r\n");
    host->print_str("    Ctrl+A / Home    Start of line           "
                    "Ctrl+E / End    End of line\r\n");
    host->print_str("    Ctrl+T / ^Home   Top of file             "
                    "Ctrl+G / ^End   Bottom of file\r\n");
    host->print_str("    Left / Right     Pan left / right\r\n\r\n");
    host->print_str("  MARKDOWN RENDERING:\r\n");
    host->print_str("    Headers (#, ##)  Bold / inverse headers  "
                    "Rules (---)     Horizontal rules\r\n");
    host->print_str("    Lists (*, -, 1.) Formatted bullet lists  "
                    "Tables (|)      GFM boxed grid\r\n");
    host->print_str("    Quotes (>)       Blockquote indent bar   "
                    "Code (```)      Code block fence\r\n\r\n");
    host->print_str("          Press any key to continue\r\n");

    while (host->get_key() <= 0) {
        usleep(5000);
    }
}

void md_show_about(md_viewer_state_t *st)
{
    st->host->modal_alert("About Markdown Viewer",
        "Plugin Name : MARKDOWN.SO  v" SE_LNX_PLUG_VER_MARKDOWN_STR
        " (Linux x86_64)",
        "Mode        : Read-Only Document Reader");
}

void md_export_rendered(md_viewer_state_t *st)
{
    char out_name[128];
    const char *dot;
    size_t base_len;

    dot = strrchr(st->filename, '.');
    if (dot && dot != st->filename) {
        base_len = (size_t)(dot - st->filename);
    } else {
        base_len = strlen(st->filename);
    }
    snprintf(out_name, sizeof(out_name), "%.*s.TXT",
             (int)base_len, st->filename[0] ? st->filename : "README");

    if (st->host->save_file_dialog) {
        int res = st->host->save_file_dialog(out_name, sizeof(out_name));
        if (res <= 0) {
            return;
        }
    }

    FILE *fp = fopen(out_name, "w");
    if (!fp) {
        st->host->modal_alert("Export Failed",
                              "Could not open output file for writing.",
                              out_name);
        return;
    }

    int in_fence = 0;
    int last_was_table = 0;
    char line_buf[1024];
    uint16_t r;

    for (r = 0; r < st->total_lines; r++) {
        uint16_t len = st->host->fetch_line(r, line_buf, sizeof(line_buf));
        md_line_info_t info;
        md_parse_line(line_buf, len, in_fence, &info);

        if (info.type == MD_LINE_CODE_FENCE) {
            in_fence = !in_fence;
        }

        int is_header = 0;
        if (info.type == MD_LINE_TABLE_ROW) {
            if (!last_was_table) is_header = 1;
            last_was_table = 1;
        } else if (info.type == MD_LINE_TABLE_DELIM) {
            last_was_table = 1;
        } else {
            last_was_table = 0;
        }

        md_stream_t stream;
        stream.host = st->host;
        stream.fp = fp;
        stream.col = 0;
        stream.max_cols = 80;
        stream.skip_cols = 0;

        render_line_to_stream(&stream, &info, line_buf, len, 80, is_header);
        fputc('\r', fp);
        fputc('\n', fp);
    }
    fclose(fp);
}
