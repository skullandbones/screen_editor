/*
 * cz80_io.c - Portable File & Console I/O for SEZOPT (Linux Host + CP/M-80)
 * Under __CPM__, uses raw BDOS FCB I/O (zero z88dk stdio bloat).
 */

#define CZ_IO_ONLY
#include "cz80_defs.h"

#ifdef __CPM__

/* BDOS entry wrapper via z88dk / sccz80 */
#include <cpm.h>

typedef struct {
    unsigned char fcb[36];
    unsigned char sec[128];
    unsigned char pos;
    unsigned char eof;
    unsigned char open;
    unsigned int  line_no;
} CpmInFile;

static CpmInFile     s_in[MAX_INC_DEPTH + 1];
static unsigned char s_in_sp = 0;

static unsigned char s_out_fcb[36];
static unsigned char s_out_sec[128];
static unsigned char s_out_pos = 0;
static unsigned int  s_out_rec = 0;
static unsigned char s_out_open = 0;
static unsigned char s_out_err = 0;

static void cpm_conout(char c)
{
    bdos(2, (unsigned int)(unsigned char)c);
}

static void cpm_conputs(const char *s)
{
    while (*s) {
        if (*s == '\n') {
            cpm_conout('\r');
        }
        cpm_conout(*s++);
    }
}

static char to_upper_ch(char c)
{
    if (c >= 'a' && c <= 'z') {
        return (char)(c - 32);
    }
    return c;
}

static void build_cpm_fcb(unsigned char *fcb, const char *path)
{
    unsigned int i;
    const char *p;
    char c;

    for (i = 0; i < 36; i++) {
        fcb[i] = 0;
    }
    for (i = 1; i <= 11; i++) {
        fcb[i] = ' ';
    }

    p = path;
    /* Strip leading directory prefix if any (for #include paths) */
    {
        const char *slash = p;
        while (*slash) {
            if (*slash == '/' || *slash == '\\') {
                p = slash + 1;
            }
            slash++;
        }
    }

    /* Optional drive letter X: */
    if (p[0] && p[1] == ':') {
        c = to_upper_ch(p[0]);
        if (c >= 'A' && c <= 'P') {
            fcb[0] = (unsigned char)(c - 'A' + 1);
        }
        p += 2;
    }

    i = 1;
    while (*p && *p != '.' && i <= 8) {
        fcb[i++] = (unsigned char)to_upper_ch(*p++);
    }
    while (*p && *p != '.') {
        p++;
    }
    if (*p == '.') {
        p++;
        i = 9;
        while (*p && i <= 11) {
            fcb[i++] = (unsigned char)to_upper_ch(*p++);
        }
    }
}

static int cpm_open_slot(CpmInFile *f, const char *path)
{
    build_cpm_fcb(f->fcb, path);
    if ((bdos(15, (unsigned int)f->fcb) & 0xFF) == 0xFF) {
        return 0;
    }
    f->pos = 128;
    f->eof = 0;
    f->open = 1;
    f->line_no = 1;
    return 1;
}

int io_open_in(const char *path)
{
    s_in_sp = 0;
    g_cur_line = 1;
    return cpm_open_slot(&s_in[0], path);
}

int io_push_include(const char *name)
{
    char tmp[80];
    unsigned int n;

    if (s_in_sp >= MAX_INC_DEPTH) {
        io_err_msg("include nesting too deep");
        return 0;
    }
    s_in[s_in_sp].line_no = g_cur_line;
    s_in_sp++;

    if (cpm_open_slot(&s_in[s_in_sp], name)) {
        g_cur_line = 1;
        return 1;
    }
    if (g_inc_dir[0]) {
        n = cz_strlen(g_inc_dir);
        cz_strcpy(tmp, g_inc_dir, 40);
        if (n > 0 && tmp[n - 1] != ':' && tmp[n - 1] != '/') {
            tmp[n++] = ':';
            tmp[n] = 0;
        }
        cz_strcpy(tmp + n, name, 79 - n);
        if (cpm_open_slot(&s_in[s_in_sp], tmp)) {
            g_cur_line = 1;
            return 1;
        }
    }
    s_in_sp--;
    io_err_sym("cannot open include", name);
    return 0;
}

void io_close_in(void)
{
    unsigned int i;
    for (i = 0; i <= s_in_sp; i++) {
        if (s_in[i].open) {
            bdos(16, (unsigned int)s_in[i].fcb);
            s_in[i].open = 0;
        }
    }
    s_in_sp = 0;
}

int io_getc(void)
{
    CpmInFile *f;
    unsigned char ch;

    for (;;) {
        f = &s_in[s_in_sp];
        if (!f->open || f->eof) {
            if (s_in_sp == 0) {
                return -1;
            }
            if (f->open) {
                bdos(16, (unsigned int)f->fcb);
                f->open = 0;
            }
            s_in_sp--;
            g_cur_line = s_in[s_in_sp].line_no;
            return '\n';
        }
        if (f->pos >= 128) {
            bdos(26, (unsigned int)f->sec);
            if ((bdos(20, (unsigned int)f->fcb) & 0xFF) != 0) {
                f->eof = 1;
                continue;
            }
            f->pos = 0;
        }
        ch = f->sec[f->pos++];
        if (ch == 0x1A || ch == 0x00) {
            f->eof = 1;
            continue;
        }
        if (ch == '\r') {
            continue;
        }
        return (int)ch;
    }
}

static void cpm_flush_out_sec(void)
{
    if (!s_out_open || s_out_err) {
        s_out_pos = 0;
        return;
    }
    s_out_fcb[33] = (unsigned char)(s_out_rec & 0xFF);
    s_out_fcb[34] = (unsigned char)((s_out_rec >> 8) & 0xFF);
    s_out_fcb[35] = 0;
    bdos(26, (unsigned int)s_out_sec);
    if ((bdos(34, (unsigned int)s_out_fcb) & 0xFF) != 0) {
        s_out_err = 1;
        s_out_pos = 0;
        return;
    }
    s_out_rec++;
    s_out_pos = 0;
}

int io_open_out(const char *path)
{
    s_out_err = 0;
    build_cpm_fcb(s_out_fcb, path);
    bdos(19, (unsigned int)s_out_fcb);
    if ((bdos(22, (unsigned int)s_out_fcb) & 0xFF) == 0xFF) {
        return 0;
    }
    s_out_pos = 0;
    s_out_rec = 0;
    s_out_open = 1;
    return 1;
}

void io_putc(char c)
{
    if (!s_out_open || s_out_err) {
        return;
    }
    if (c == '\n') {
        s_out_sec[s_out_pos++] = '\r';
        if (s_out_pos >= 128) {
            cpm_flush_out_sec();
            if (s_out_err) return;
        }
    }
    s_out_sec[s_out_pos++] = (unsigned char)c;
    if (s_out_pos >= 128) {
        cpm_flush_out_sec();
    }
}

int io_close_out(void)
{
    if (!s_out_open) {
        return !s_out_err;
    }
    if (!s_out_err && s_out_pos > 0) {
        while (s_out_pos < 128) {
            s_out_sec[s_out_pos++] = 0x1A;
        }
        cpm_flush_out_sec();
    }
    if ((bdos(16, (unsigned int)s_out_fcb) & 0xFF) == 0xFF) {
        s_out_err = 1;
    }
    s_out_open = 0;
    return !s_out_err;
}

static void con_put_udec(unsigned int v)
{
    char buf[8];
    unsigned int n = 0;
    if (v == 0) {
        cpm_conout('0');
        return;
    }
    while (v > 0) {
        buf[n++] = (char)('0' + (v % 10));
        v /= 10;
    }
    while (n > 0) {
        cpm_conout(buf[--n]);
    }
}

static void con_diag(const char *kind, const char *msg, const char *sym)
{
    cpm_conputs("Line ");
    con_put_udec(g_cur_line);
    cpm_conputs(kind);
    cpm_conputs(msg);
    if (sym) {
        cpm_conputs(": ");
        cpm_conputs(sym);
    }
    cpm_conputs("\n");
}

void io_err_msg(const char *msg)
{
    g_err_count++;
    con_diag(": Error: ", msg, 0);
}

void io_err_sym(const char *msg, const char *sym)
{
    g_err_count++;
    con_diag(": Error: ", msg, sym);
}

void io_warn_sym(const char *msg, const char *sym)
{
    con_diag(": Warning: ", msg, sym);
}

void io_info(const char *msg)
{
    cpm_conputs(msg);
}

void io_abort_submit(void)
{
    unsigned char fcb[36];
    build_cpm_fcb(fcb, "A:$$$.SUB");
    bdos(19, (unsigned int)fcb);
}

void cz_con_putc(char c) CZ_IO_FAST
{
    if (c == '\n') bdos(2, '\r');
    bdos(2, (unsigned int)(unsigned char)c);
}

#else /* Host Linux / POSIX build */

#include <stdio.h>

typedef struct {
    FILE         *fp;
    unsigned int  line_no;
} HostInFile;

static HostInFile    s_in[MAX_INC_DEPTH + 1];
static unsigned char s_in_sp = 0;
static FILE         *s_out = NULL;
static unsigned char s_out_err = 0;
static char          s_src_dir[256];

int io_open_in(const char *path)
{
    const char *p = path, *slash = 0;
    s_in_sp = 0;
    g_cur_line = 1;
    s_src_dir[0] = 0;
    while (*p) {
        if (*p == '/') slash = p;
        p++;
    }
    if (slash) {
        unsigned int n = (unsigned int)(slash - path + 1);
        if (n >= sizeof(s_src_dir)) n = sizeof(s_src_dir) - 1;
        cz_strcpy(s_src_dir, path, n + 1);
    }
    s_in[0].fp = fopen(path, "rb");
    s_in[0].line_no = 1;
    return s_in[0].fp != NULL;
}

int io_push_include(const char *name)
{
    char tmp[320];
    unsigned int n;
    FILE *fp;

    if (s_in_sp >= MAX_INC_DEPTH) {
        io_err_msg("include nesting too deep");
        return 0;
    }
    fp = fopen(name, "rb");
    if (!fp && s_src_dir[0]) {
        n = cz_strlen(s_src_dir);
        cz_strcpy(tmp, s_src_dir, 250);
        cz_strcpy(tmp + n, name, 319 - n);
        fp = fopen(tmp, "rb");
    }
    if (!fp && g_inc_dir[0]) {
        n = cz_strlen(g_inc_dir);
        cz_strcpy(tmp, g_inc_dir, 250);
        if (n > 0 && tmp[n - 1] != '/') {
            tmp[n++] = '/';
            tmp[n] = 0;
        }
        cz_strcpy(tmp + n, name, 319 - n);
        fp = fopen(tmp, "rb");
    }
    if (!fp) {
        io_err_sym("cannot open include", name);
        return 0;
    }
    s_in[s_in_sp].line_no = g_cur_line;
    s_in_sp++;
    s_in[s_in_sp].fp = fp;
    s_in[s_in_sp].line_no = 1;
    g_cur_line = 1;
    return 1;
}

void io_close_in(void)
{
    unsigned int i;
    for (i = 0; i <= s_in_sp; i++) {
        if (s_in[i].fp) {
            fclose(s_in[i].fp);
            s_in[i].fp = NULL;
        }
    }
    s_in_sp = 0;
}

int io_getc(void)
{
    int c;
    for (;;) {
        if (!s_in[s_in_sp].fp) {
            return -1;
        }
        c = fgetc(s_in[s_in_sp].fp);
        if (c == '\r') {
            continue;
        }
        if (c == EOF) {
            if (s_in_sp == 0) {
                return -1;
            }
            fclose(s_in[s_in_sp].fp);
            s_in[s_in_sp].fp = NULL;
            s_in_sp--;
            g_cur_line = s_in[s_in_sp].line_no;
            return '\n';
        }
        return c;
    }
}

int io_open_out(const char *path)
{
    s_out_err = 0;
    s_out = fopen(path, "wb");
    return s_out != NULL;
}

void io_putc(char c)
{
    if (s_out && !s_out_err) {
        if (fputc((unsigned char)c, s_out) == EOF) {
            s_out_err = 1;
        }
    }
}

int io_close_out(void)
{
    if (s_out) {
        if (fflush(s_out) != 0) s_out_err = 1;
        if (fclose(s_out) != 0) s_out_err = 1;
        s_out = NULL;
    }
    return !s_out_err;
}

void io_err_msg(const char *msg)
{
    g_err_count++;
    fprintf(stderr, "Line %u: Error: %s\n", g_cur_line, msg);
}

void io_err_sym(const char *msg, const char *sym)
{
    g_err_count++;
    fprintf(stderr, "Line %u: Error: %s: %s\n", g_cur_line, msg, sym);
}

void io_warn_sym(const char *msg, const char *sym)
{
    fprintf(stderr, "Line %u: Warning: %s: %s\n", g_cur_line, msg, sym);
}

void io_info(const char *msg)
{
    fputs(msg, stdout);
}

void io_abort_submit(void)
{
}

void cz_con_putc(char c) CZ_IO_FAST
{
    putchar((unsigned char)c);
}

#endif /* __CPM__ */

/* Common formatted output and string utilities */
void cz_con_puts(const char *s) CZ_IO_FAST
{
    while (*s) cz_con_putc(*s++);
}

void cz_con_udec(unsigned int v) CZ_IO_FAST
{
    char buf[8];
    unsigned int n = 0;
    if (v == 0) {
        cz_con_putc('0');
        return;
    }
    while (v > 0) {
        buf[n++] = (char)('0' + (v % 10U));
        v /= 10U;
    }
    while (n > 0) cz_con_putc(buf[--n]);
}

void io_puts(const char *s)
{
    while (*s) {
        io_putc(*s++);
    }
}

void io_put_udec(unsigned int v)
{
    char buf[8];
    unsigned int n = 0;
    if (v == 0) {
        io_putc('0');
        return;
    }
    while (v > 0) {
        buf[n++] = (char)('0' + (v % 10));
        v /= 10;
    }
    while (n > 0) {
        io_putc(buf[--n]);
    }
}

void io_put_dec(int v)
{
    unsigned int uv;
    if (v < 0) {
        io_putc('-');
        uv = (unsigned int)(-(v + 1)) + 1;
    } else {
        uv = (unsigned int)v;
    }
    io_put_udec(uv);
}

void io_put_hex4(unsigned int v)
{
    static const char hx[] = "0123456789ABCDEF";
    io_putc('0');
    io_putc(hx[(v >> 12) & 0x0F]);
    io_putc(hx[(v >> 8) & 0x0F]);
    io_putc(hx[(v >> 4) & 0x0F]);
    io_putc(hx[v & 0x0F]);
    io_putc('H');
}

#ifdef __SECZ80__
int cz_strcmp(const char *a, const char *b) __naked
{
#asm
	LD	HL, 2
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	INC	HL
	LD	A, (HL)
	INC	HL
	LD	H, (HL)
	LD	L, A
_czsc_lp:
	LD	A, (DE)
	CP	(HL)
	JR	NZ, _czsc_df
	OR	A
	JR	Z, _czsc_eq
	INC	HL
	INC	DE
	JR	_czsc_lp
_czsc_eq:
	LD	HL, 0
	RET
_czsc_df:
	LD	A, (HL)
	EX	DE, HL
	SUB	(HL)
	LD	L, A
	SBC	A, A
	LD	H, A
	RET
#endasm
}
#else
int cz_strcmp(const char *a, const char *b)
{
    while (*a && (*a == *b)) {
        a++;
        b++;
    }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}
#endif

void cz_strcpy(char *dst, const char *src, unsigned int maxn)
{
    unsigned int i = 0;
    if (maxn == 0) {
        return;
    }
    while (i + 1 < maxn && src[i]) {
        dst[i] = src[i];
        i++;
    }
    dst[i] = 0;
}

unsigned int cz_strlen(const char *s)
{
    unsigned int n = 0;
    while (s[n]) {
        n++;
    }
    return n;
}
