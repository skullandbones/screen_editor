/*==============================================================================
 * MD_PARSER.C: Markdown Block and Line Token Parser
 *
 * Purpose:
 *   Analyzes text lines to identify Markdown block structural elements:
 *   headings (#, ##, ###, ####), code fences (```), blockquotes (>),
 *   bullet/numbered lists, horizontal rules (---, ***, ___), and plain text.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include <ctype.h>
#include "markdown.h"

int md_is_code_fence(const char *raw, size_t len)
{
    size_t i = 0;
    if (!raw || len < 3) return 0;

    /* Up to 3 leading spaces allowed before code fence */
    while (i < len && i < 3 && raw[i] == ' ') {
        i++;
    }

    if (i + 3 <= len && raw[i] == '`' && raw[i + 1] == '`' &&
        raw[i + 2] == '`') {
        return 1;
    }
    return 0;
}

static int is_hrule(const char *p, size_t len)
{
    size_t count = 0;
    char ch = 0;
    size_t i;

    for (i = 0; i < len; i++) {
        if (p[i] == ' ' || p[i] == '\t' || p[i] == '\r') {
            continue;
        }
        if (p[i] == '-' || p[i] == '*' || p[i] == '_') {
            if (ch == 0) {
                ch = p[i];
            } else if (ch != p[i]) {
                return 0;
            }
            count++;
        } else {
            return 0;
        }
    }
    return (count >= 3) ? 1 : 0;
}

int md_parse_line(const char *raw, size_t len, int in_fence,
                   md_line_info_t *out)
{
    size_t i = 0;
    size_t hcount = 0;

    if (!out) return -1;
    out->type = MD_LINE_NORMAL;
    out->prefix_len = 0;
    out->content = raw;
    out->content_len = len;

    if (!raw || len == 0) {
        return 0;
    }

    /* Inside fenced code block */
    if (in_fence) {
        if (md_is_code_fence(raw, len)) {
            out->type = MD_LINE_CODE_FENCE;
        } else {
            out->type = MD_LINE_CODE;
        }
        return 0;
    }

    /* Starting code fence */
    if (md_is_code_fence(raw, len)) {
        out->type = MD_LINE_CODE_FENCE;
        return 0;
    }

    /* Horizontal rule */
    if (is_hrule(raw, len)) {
        out->type = MD_LINE_HRULE;
        return 0;
    }

    /* Skip leading whitespace (up to 3 spaces) */
    while (i < len && i < 3 && raw[i] == ' ') {
        i++;
    }

    /* Headings (#, ##, ###, ####) */
    while (i + hcount < len && raw[i + hcount] == '#') {
        hcount++;
    }
    if (hcount > 0 && hcount <= 4 && (i + hcount < len) &&
        raw[i + hcount] == ' ') {
        out->prefix_len = i + hcount + 1;
        out->content = raw + out->prefix_len;
        out->content_len = len - out->prefix_len;
        if (hcount == 1) out->type = MD_LINE_H1;
        else if (hcount == 2) out->type = MD_LINE_H2;
        else if (hcount == 3) out->type = MD_LINE_H3;
        else out->type = MD_LINE_H4;
        return 0;
    }

    /* Blockquote (> ...) */
    if (i < len && raw[i] == '>') {
        out->type = MD_LINE_BLOCKQUOTE;
        i++;
        if (i < len && raw[i] == ' ') i++;
        out->prefix_len = i;
        out->content = raw + i;
        out->content_len = len - i;
        return 0;
    }

    /* Bullet list (- , * , + ) */
    if (i + 1 < len && (raw[i] == '-' || raw[i] == '*' || raw[i] == '+') &&
        raw[i + 1] == ' ') {
        out->type = MD_LINE_BULLET;
        out->prefix_len = i + 2;
        out->content = raw + out->prefix_len;
        out->content_len = len - out->prefix_len;
        return 0;
    }

    /* Numbered list (1. , 2. etc.) */
    if (i < len && isdigit((unsigned char)raw[i])) {
        size_t d = i;
        while (d < len && isdigit((unsigned char)raw[d])) {
            d++;
        }
        if (d < len && raw[d] == '.' && d + 1 < len && raw[d + 1] == ' ') {
            out->type = MD_LINE_NUMBERED;
            out->prefix_len = d + 2;
            out->content = raw + out->prefix_len;
            out->content_len = len - out->prefix_len;
            return 0;
        }
    }

    /* Markdown Tables (| cell | cell |) */
    if (i < len && raw[i] == '|') {
        size_t p2 = i + 1;
        int has_second = 0;
        while (p2 < len) {
            if (raw[p2] == '|') {
                has_second = 1;
                break;
            }
            p2++;
        }
        if (has_second) {
            int is_delim = 1;
            int hyphen_count = 0;
            size_t c;
            for (c = i; c < len; c++) {
                char ch = raw[c];
                if (ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n') {
                    continue;
                }
                if (ch == '|' || ch == ':') continue;
                if (ch == '-') {
                    hyphen_count++;
                    continue;
                }
                is_delim = 0;
                break;
            }
            if (is_delim && hyphen_count > 0) {
                out->type = MD_LINE_TABLE_DELIM;
                return 0;
            }
            out->type = MD_LINE_TABLE_ROW;
            return 0;
        }
    }

    return 0;
}
