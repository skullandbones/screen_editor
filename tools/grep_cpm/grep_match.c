/*---------------------------------------------------------------------------/
/  grep_match.c - Lightweight regex/fixed-string matcher & chunked line scan
/---------------------------------------------------------------------------*/

#include "grep_cpm.h"

/* Known binary file extensions skipped unless -a is specified */
static const char *s_bin_exts[] = {
    "COM", "PRL", "OVL", "BIN", "OBJ", "LIB", "REL",
    "SYS", "SPR", "NEX", "DAT", "IMG", "ZIP", "ARC",
    "LBR", "PNG", "BMP", "GIF", "JPG", "VGM", "PT3",
    "MYM", "ROM", "EXE", "O", 0
};

u8 grep_is_bin_ext(const char *name)
{
    const char *dot = 0;
    const char *p = name;
    u8 i;

    while (*p) {
        if (*p == '.') {
            dot = p + 1;
        } else if (*p == '/' || *p == '\\' || *p == ':') {
            dot = 0;
        }
        p++;
    }
    if (!dot || !*dot) {
        return 0;
    }
    for (i = 0; s_bin_exts[i]; i++) {
        if (str_ieq(dot, s_bin_exts[i])) {
            return 1;
        }
    }
    return 0;
}

static u8 char_eq(char a, char b, u8 icase)
{
    if (icase) {
        return (ch_upper(a) == ch_upper(b));
    }
    return (a == b);
}

/* Fixed-string substring search */
static u8 match_fixed(const char *pat, const char *line, u16 len, u8 icase)
{
    u16 plen = str_len(pat);
    u16 i, j;

    if (plen == 0) {
        return 1;
    }
    if (plen > len) {
        return 0;
    }
    for (i = 0; i + plen <= len; i++) {
        for (j = 0; j < plen; j++) {
            if (!char_eq(pat[j], line[i + j], icase)) {
                break;
            }
        }
        if (j == plen) {
            return 1;
        }
    }
    return 0;
}

/* Match single regex atom at *pp against character c.
 * Advances *pp past the atom and sets *matched. */
static const char *skip_atom(const char *p)
{
    if (*p == '\\' && p[1]) {
        return p + 2;
    }
    if (*p == '[') {
        p++;
        if (*p == '^') {
            p++;
        }
        if (*p == ']') {
            p++;
        }
        while (*p && *p != ']') {
            if (*p == '\\' && p[1]) {
                p += 2;
            } else {
                p++;
            }
        }
        if (*p == ']') {
            p++;
        }
        return p;
    }
    return p + 1;
}

static u8 match_atom_char(const char *p, char c, u8 icase)
{
    u8 neg = 0;
    u8 hit = 0;
    char lo, hi, cc;

    if (*p == '.') {
        return 1;
    }
    if (*p == '\\' && p[1]) {
        return char_eq(p[1], c, icase);
    }
    if (*p == '[') {
        p++;
        if (*p == '^') {
            neg = 1;
            p++;
        }
        cc = icase ? ch_upper(c) : c;
        if (*p == ']') {
            if (cc == ']') {
                hit = 1;
            }
            p++;
        }
        while (*p && *p != ']') {
            if (*p == '\\' && p[1]) {
                lo = p[1];
                p += 2;
            } else {
                lo = *p++;
            }
            if (*p == '-' && p[1] && p[1] != ']') {
                p++;
                if (*p == '\\' && p[1]) {
                    hi = p[1];
                    p += 2;
                } else {
                    hi = *p++;
                }
                if (icase) {
                    lo = ch_upper(lo);
                    hi = ch_upper(hi);
                }
                if (cc >= lo && cc <= hi) {
                    hit = 1;
                }
            } else {
                if (icase) {
                    lo = ch_upper(lo);
                }
                if (cc == lo) {
                    hit = 1;
                }
            }
        }
        return neg ? (u8)!hit : hit;
    }
    return char_eq(*p, c, icase);
}

/* Recursive anchored regex matcher with depth cap for Z80 stack safety */
static u8 match_here(const char *p, const char *s, const char *end,
                     u8 icase, u8 depth)
{
    const char *next;
    const char *t;
    char quant;

    if (depth > 48) {
        return 0;
    }
    while (*p) {
        if (*p == '$' && p[1] == 0) {
            return (s == end);
        }
        next = skip_atom(p);
        quant = *next;
        if (quant == '*' || quant == '+' || quant == '?') {
            const char *rest = next + 1;
            if (quant == '?') {
                if (s < end && match_atom_char(p, *s, icase)) {
                    if (match_here(rest, s + 1, end, icase, depth + 1)) {
                        return 1;
                    }
                }
                return match_here(rest, s, end, icase, depth + 1);
            }
            if (quant == '+') {
                if (s >= end || !match_atom_char(p, *s, icase)) {
                    return 0;
                }
                s++;
            }
            t = s;
            while (t < end && match_atom_char(p, *t, icase)) {
                t++;
            }
            while (t >= s) {
                if (match_here(rest, t, end, icase, depth + 1)) {
                    return 1;
                }
                if (t == s) {
                    break;
                }
                t--;
            }
            return 0;
        }
        if (s >= end || !match_atom_char(p, *s, icase)) {
            return 0;
        }
        p = next;
        s++;
    }
    return 1;
}

u8 grep_match_line(const GrepOpts *o, const char *line, u16 len)
{
    const char *p = o->pat;
    const char *end = line + len;
    const char *s;
    u8 hit = 0;

    if (o->fixed) {
        hit = match_fixed(p, line, len, o->icase);
    } else if (*p == '^') {
        hit = match_here(p + 1, line, end, o->icase, 0);
    } else {
        for (s = line; s <= end; s++) {
            if (match_here(p, s, end, o->icase, 0)) {
                hit = 1;
                break;
            }
        }
    }
    return o->invert ? (u8)!hit : hit;
}

/* Streaming per-file scanner state (zero heap usage) */
static char s_label[GREP_PATH_MAX];
static char s_lbuf[GREP_LINE_MAX];
static u16  s_llen;
static u32  s_lnum;
static u16  s_fmatch;
static u16  s_probed;
static u8   s_skip_file;
static u8   s_is_bin;
static u8   s_eof_seen;

u8 grep_stream_done(void)
{
    return (s_skip_file || s_eof_seen);
}

void grep_stream_begin(GrepOpts *o, const char *label)
{
    con_spin_tick();
    str_copy(s_label, label, GREP_PATH_MAX);
    s_llen = 0;
    s_lnum = 0;
    s_fmatch = 0;
    s_probed = 0;
    s_skip_file = 0;
    s_is_bin = 0;
    s_eof_seen = 0;
    if (!o->text_all && grep_is_bin_ext(label)) {
        s_skip_file = 1;
        s_is_bin = 1;
    } else {
        o->files_scanned++;
    }
}

static void emit_line_match(GrepOpts *o)
{
    u16 col = 0;
    u16 target;

    s_fmatch++;
    o->total_matches++;
    if (o->quiet || o->count_only) {
        return;
    }
    if (o->files_only) {
        if (s_fmatch == 1) {
            con_putln(s_label);
        }
        s_skip_file = 1;
        return;
    }
    if (o->show_hdr) {
        con_puts(s_label);
        con_putc(':');
        col = (u16)(col + str_len(s_label) + 1U);
    }
    if (o->linenum) {
        col = (u16)(col + (u16)con_put_u32(s_lnum) + 1U);
        con_putc(':');
    }
    if (o->align && col > 0) {
        target = (col < 24U) ? 24U : (u16)((col + 8U) & ~7U);
        while (col < target) {
            con_putc(' ');
            col++;
        }
    }
    s_lbuf[s_llen] = 0;
    con_putln(s_lbuf);
    if (g_aborted) {
        o->aborted = 1;
        s_skip_file = 1;
    }
}

static void flush_line(GrepOpts *o)
{
    s_lnum++;
    s_lbuf[s_llen] = 0;
    if (grep_match_line(o, s_lbuf, s_llen)) {
        emit_line_match(o);
    }
    s_llen = 0;
}

void grep_stream_feed(GrepOpts *o, const u8 *buf, u16 len)
{
    u16 i;
    u8 ch;

    if (s_skip_file || s_eof_seen || o->aborted) {
        return;
    }
    if (con_check_abort()) {
        o->aborted = 1;
        s_skip_file = 1;
        return;
    }
    con_spin_tick_div();
    for (i = 0; i < len; i++) {
        ch = buf[i];
        if (!o->text_all && s_probed < 256) {
            s_probed++;
            if (ch == 0x00) {
                s_skip_file = 1;
                s_is_bin = 1;
                return;
            }
        }
        if (ch == 0x1A) {
            s_eof_seen = 1;
            if (s_llen > 0) {
                flush_line(o);
            }
            return;
        }
        if (ch == '\r') {
            continue;
        }
        if (ch == '\n') {
            flush_line(o);
            if (s_skip_file || o->aborted) {
                return;
            }
            continue;
        }
        if (s_llen + 1 < GREP_LINE_MAX) {
            if (o->text_all && (ch < 0x20 && ch != '\t' || ch >= 0x7F)) {
                ch = '.';
            }
            s_lbuf[s_llen++] = (char)ch;
        }
    }
}

void grep_stream_end(GrepOpts *o)
{
    if (!s_skip_file && !s_eof_seen && !o->aborted && s_llen > 0) {
        flush_line(o);
    }
    if (s_fmatch > 0) {
        o->files_matched++;
    }
    if (o->count_only && !o->quiet && !o->aborted && !s_is_bin) {
        if (o->show_hdr) {
            con_puts(s_label);
            con_putc(':');
        }
        con_put_u16(s_fmatch);
        con_putc('\n');
        if (g_aborted) {
            o->aborted = 1;
        }
    }
}
