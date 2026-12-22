/*---------------------------------------------------------------------------/
/  grep_io.c - Direct BDOS 6 console I/O, ANSI line editor, history & pager
/---------------------------------------------------------------------------*/

#include "grep_cpm.h"

u8 g_pager_enabled = 0;
u8 g_pager_line = 0;
u8 g_aborted = 0;

/* Shared 16-entry circular command history for interactive grep> REPL */
char g_hist[GREP_HIST_MAX][GREP_CMD_MAX];
u8   g_hist_count = 0;
GrepWorkUnion g_work;
static char s_draft[GREP_CMD_MAX];

static u8  s_bdos_fn;
static u16 s_bdos_de;
static u8  s_bdos_ret;
static u8  s_spin_on;
static u8  s_spin_shown;
static u8  s_spin_idx;
static u8  s_spin_div;

u8 bdos_raw(u8 fn, u16 de)
{
    s_bdos_fn = fn;
    s_bdos_de = de;
#asm
    ld   a, (_s_bdos_fn)
    ld   c, a
    ld   de, (_s_bdos_de)
    call 0005h
    ld   (_s_bdos_ret), a
#endasm
    return s_bdos_ret;
}

static u8 con_poll_raw(void)
{
    return bdos_raw(6, 0x00FF);
}

static u8 con_wait_raw(void)
{
    u8 ch;
    do {
        ch = bdos_raw(6, 0x00FF);
    } while (ch == 0);
    return ch;
}

static void con_raw_putc(char c)
{
    bdos_raw(6, (u16)(u8)c);
}

static void con_raw_puts(const char *s)
{
    while (*s) {
        con_raw_putc(*s++);
    }
}

void con_spin_clear(void)
{
    if (!s_spin_shown) {
        return;
    }
    s_spin_shown = 0;
    con_raw_puts("\r \r\x1b[?25h");
}

void con_spin_begin(void)
{
    s_spin_on = 1;
    s_spin_shown = 0;
    s_spin_idx = 0;
    s_spin_div = 0;
}

void con_spin_tick(void)
{
    static const char frames[4] = { '|', '/', '-', '\\' };

    if (!s_spin_on || g_aborted) {
        return;
    }
    if (!s_spin_shown) {
        con_raw_puts("\x1b[?25l");
        s_spin_shown = 1;
    }
    con_raw_putc('\r');
    con_raw_putc(frames[s_spin_idx]);
    s_spin_idx = (u8)((s_spin_idx + 1U) & 3U);
}

void con_spin_tick_div(void)
{
    if (!s_spin_on || g_aborted) {
        return;
    }
    s_spin_div++;
    if ((s_spin_div & 3U) == 0) {
        con_spin_tick();
    }
}

void con_spin_end(void)
{
    s_spin_on = 0;
    con_spin_clear();
}

void con_pager_reset(void)
{
    g_pager_line = 0;
}

static void con_pager_pause(void)
{
    const char *msg = "--More-- (Space:page Enter:line q:quit)";
    const char *p;
    u8 ch;

    con_raw_puts(msg);
    for (;;) {
        ch = con_wait_raw();
        if (ch == ' ') {
            g_pager_line = 0;
            break;
        }
        if (ch == '\r' || ch == '\n') {
            if (g_pager_line > 0) {
                g_pager_line--;
            }
            break;
        }
        if (ch == 'q' || ch == 'Q' || ch == KEY_ESC || ch == KEY_CTRL_C) {
            g_aborted = 1;
            break;
        }
    }
    con_raw_putc('\r');
    for (p = msg; *p; p++) {
        con_raw_putc(' ');
    }
    con_raw_putc('\r');
}

void con_putc(char c)
{
    if (g_aborted) {
        return;
    }
    if (s_spin_shown) {
        con_spin_clear();
    }
    if (c == '\n') {
        con_raw_putc('\r');
        con_raw_putc('\n');
        if (g_pager_enabled) {
            g_pager_line++;
            if (g_pager_line >= GREP_PAGER_ROWS) {
                con_pager_pause();
            }
        }
        return;
    }
    con_raw_putc(c);
}

void con_puts(const char *s)
{
    while (*s && !g_aborted) {
        con_putc(*s++);
    }
}

void con_putln(const char *s)
{
    con_puts(s);
    con_putc('\n');
}

void con_put_u16(u16 v)
{
    char tmp[6];
    u8 n = 0;
    if (v == 0) {
        con_putc('0');
        return;
    }
    while (v > 0 && n < 5) {
        tmp[n++] = (char)('0' + (v % 10));
        v /= 10;
    }
    while (n > 0) {
        con_putc(tmp[--n]);
    }
}

u8 con_put_u32(u32 v)
{
    char tmp[11];
    u8 n = 0;
    u8 len;
    if (v == 0) {
        con_putc('0');
        return 1;
    }
    while (v > 0 && n < 10) {
        tmp[n++] = (char)('0' + (u8)(v % 10UL));
        v /= 10UL;
    }
    len = n;
    while (n > 0) {
        con_putc(tmp[--n]);
    }
    return len;
}

u8 con_check_abort(void)
{
    u8 ch;
    if (g_aborted) {
        return 1;
    }
    ch = con_poll_raw();
    if (ch == KEY_ESC || ch == KEY_CTRL_C) {
        g_aborted = 1;
        return 1;
    }
    return 0;
}

static u8 con_poll_timeout(u16 loops)
{
    u8 ch;
    while (loops--) {
        ch = con_poll_raw();
        if (ch != 0) {
            return ch;
        }
    }
    return 0;
}

/* Decode ANSI/VT100 escape sequences without blocking standalone ESC */
u8 con_getkey(void)
{
    u8 ch = con_wait_raw();
    u8 c1, c2, c3;

    if (ch == 0x7F) {
        return KEY_BS;
    }
    if (ch != KEY_ESC) {
        return ch;
    }
    c1 = con_poll_timeout(350);
    if (c1 == 0) {
        return KEY_ESC;
    }
    if (c1 == '[' || c1 == 'O') {
        c2 = con_poll_timeout(350);
        if (c2 == 'A') return KEY_UP;
        if (c2 == 'B') return KEY_DOWN;
        if (c2 == 'C') return KEY_RIGHT;
        if (c2 == 'D') return KEY_LEFT;
        if (c2 == 'H') return KEY_HOME;
        if (c2 == 'F') return KEY_END;
        if (c2 >= '1' && c2 <= '8') {
            c3 = con_poll_timeout(350);
            if (c3 == '~') {
                if (c2 == '1' || c2 == '7') return KEY_HOME;
                if (c2 == '3') return KEY_DEL;
                if (c2 == '4' || c2 == '8') return KEY_END;
            }
        }
        return KEY_NONE;
    }
    return KEY_NONE;
}

static u8 str_eq(const char *a, const char *b)
{
    while (*a && *b) {
        if (*a != *b) {
            return 0;
        }
        a++;
        b++;
    }
    return (*a == 0 && *b == 0);
}

void hist_add(const char *line)
{
    u8 i;
    if (!line[0]) {
        return;
    }
    if (g_hist_count > 0 && str_eq(g_hist[g_hist_count - 1], line)) {
        return;
    }
    if (g_hist_count < GREP_HIST_MAX) {
        str_copy(g_hist[g_hist_count], line, GREP_CMD_MAX);
        g_hist_count++;
    } else {
        for (i = 1; i < GREP_HIST_MAX; i++) {
            str_copy(g_hist[i - 1], g_hist[i], GREP_CMD_MAX);
        }
        str_copy(g_hist[GREP_HIST_MAX - 1], line, GREP_CMD_MAX);
    }
}

static void redraw_line(const char *prompt, const char *buf,
                        u8 len, u8 pos, u8 prev_len)
{
    u8 i;
    con_raw_putc('\r');
    for (i = 0; prompt[i]; i++) {
        con_raw_putc(prompt[i]);
    }
    for (i = 0; i < len; i++) {
        con_raw_putc(buf[i]);
    }
    for (i = len; i < prev_len; i++) {
        con_raw_putc(' ');
    }
    for (i = pos; i < (prev_len > len ? prev_len : len); i++) {
        con_raw_putc('\b');
    }
}

/* Interactive case-preserving line editor with 16-entry Up/Down history.
 * Returns 1 on Enter, 0 on standalone ESC / Ctrl+C. */
u8 con_readline(const char *prompt, char *buf, u8 maxlen)
{
    u8 len = 0;
    u8 pos = 0;
    u8 prev_len = 0;
    u8 hidx = g_hist_count;
    u8 k, i;

    con_spin_clear();
    buf[0] = 0;
    s_draft[0] = 0;
    redraw_line(prompt, buf, 0, 0, 0);

    for (;;) {
        k = con_getkey();
        if (k == KEY_NONE) {
            continue;
        }
        if (k == KEY_ENTER || k == '\n') {
            con_raw_putc('\r');
            con_raw_putc('\n');
            buf[len] = 0;
            return 1;
        }
        if (k == KEY_ESC || k == KEY_CTRL_C) {
            con_raw_putc('\r');
            con_raw_putc('\n');
            buf[0] = 0;
            return 0;
        }
        if (k == KEY_LEFT || k == KEY_CTRL_B) {
            if (pos > 0) {
                pos--;
                con_raw_putc('\b');
            }
            continue;
        }
        if (k == KEY_RIGHT || k == KEY_CTRL_F) {
            if (pos < len) {
                con_raw_putc(buf[pos]);
                pos++;
            }
            continue;
        }
        if (k == KEY_HOME || k == KEY_CTRL_A) {
            while (pos > 0) {
                con_raw_putc('\b');
                pos--;
            }
            continue;
        }
        if (k == KEY_END || k == KEY_CTRL_E) {
            while (pos < len) {
                con_raw_putc(buf[pos]);
                pos++;
            }
            continue;
        }
        if (k == KEY_BS) {
            if (pos > 0) {
                prev_len = len;
                for (i = pos - 1; i + 1 < len; i++) {
                    buf[i] = buf[i + 1];
                }
                len--;
                pos--;
                buf[len] = 0;
                redraw_line(prompt, buf, len, pos, prev_len);
            }
            continue;
        }
        if (k == KEY_DEL || k == KEY_CTRL_D) {
            if (pos < len) {
                prev_len = len;
                for (i = pos; i + 1 < len; i++) {
                    buf[i] = buf[i + 1];
                }
                len--;
                buf[len] = 0;
                redraw_line(prompt, buf, len, pos, prev_len);
            }
            continue;
        }
        if (k == KEY_CTRL_U) {
            prev_len = len;
            len = 0;
            pos = 0;
            buf[0] = 0;
            redraw_line(prompt, buf, 0, 0, prev_len);
            continue;
        }
        if (k == KEY_CTRL_K) {
            prev_len = len;
            len = pos;
            buf[len] = 0;
            redraw_line(prompt, buf, len, pos, prev_len);
            continue;
        }
        if (k == KEY_UP || k == KEY_CTRL_P) {
            if (g_hist_count > 0 && hidx > 0) {
                if (hidx == g_hist_count) {
                    buf[len] = 0;
                    str_copy(s_draft, buf, GREP_CMD_MAX);
                }
                prev_len = len;
                hidx--;
                str_copy(buf, g_hist[hidx], maxlen);
                len = (u8)str_len(buf);
                pos = len;
                redraw_line(prompt, buf, len, pos, prev_len);
            }
            continue;
        }
        if (k == KEY_DOWN || k == KEY_CTRL_N) {
            if (hidx < g_hist_count) {
                prev_len = len;
                hidx++;
                if (hidx == g_hist_count) {
                    str_copy(buf, s_draft, maxlen);
                } else {
                    str_copy(buf, g_hist[hidx], maxlen);
                }
                len = (u8)str_len(buf);
                pos = len;
                redraw_line(prompt, buf, len, pos, prev_len);
            }
            continue;
        }
        if (k >= 0x20 && k < 0x7F && len + 1 < maxlen) {
            prev_len = len;
            for (i = len; i > pos; i--) {
                buf[i] = buf[i - 1];
            }
            buf[pos] = (char)k;
            len++;
            pos++;
            buf[len] = 0;
            if (pos == len) {
                con_raw_putc((char)k);
            } else {
                redraw_line(prompt, buf, len, pos, prev_len);
            }
        }
    }
}

/* Compact string & wildcard helpers */
u16 str_len(const char *s)
{
    u16 n = 0;
    while (s[n]) {
        n++;
    }
    return n;
}

char ch_upper(char c)
{
    if (c >= 'a' && c <= 'z') {
        return (char)(c - 32);
    }
    return c;
}

char ch_lower(char c)
{
    if (c >= 'A' && c <= 'Z') {
        return (char)(c + 32);
    }
    return c;
}

u8 str_ieq(const char *a, const char *b)
{
    while (*a && *b) {
        if (ch_upper(*a) != ch_upper(*b)) {
            return 0;
        }
        a++;
        b++;
    }
    return (*a == 0 && *b == 0);
}

void str_copy(char *dst, const char *src, u16 maxsz)
{
    u16 i = 0;
    if (maxsz == 0) {
        return;
    }
    while (src[i] && i + 1 < maxsz) {
        dst[i] = src[i];
        i++;
    }
    dst[i] = 0;
}

/* Case-insensitive glob wildcard match ('*' and '?') */
u8 wild_match(const char *pat, const char *str)
{
    const char *star_p = 0;
    const char *star_s = 0;

    while (*str) {
        if (*pat == '*') {
            star_p = pat++;
            star_s = str;
        } else if (*pat == '?' || ch_upper(*pat) == ch_upper(*str)) {
            pat++;
            str++;
        } else if (star_p) {
            pat = star_p + 1;
            str = ++star_s;
        } else {
            return 0;
        }
    }
    while (*pat == '*') {
        pat++;
    }
    return (*pat == 0);
}
