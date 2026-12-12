/*
 * czp1_io.c - Input Stack, Diagnostics & Binary IR Stream Writer for SEZP1
 * Uses cz80_bio.c for portable binary output (Host POSIX + CP/M-80 BDOS).
 */

#include "cz80_p1.h"

static CzFile s_ir_out;

#ifdef __CPM__

#include <cpm.h>

typedef struct {
    CzFile       f;
    unsigned int line_no;
} InSlot;

static InSlot        s_in[MAX_INC_DEPTH + 1];
static unsigned char s_in_sp = 0;

int p1_open_in(const char *path)
{
    s_in_sp = 0;
    g_cur_line = 1;
    if (!czf_open_r(&s_in[0].f, path)) return 0;
    s_in[0].line_no = 1;
    return 1;
}

int p1_push_include(const char *name)
{
    char tmp[80];
    unsigned int n;

    if (s_in_sp >= MAX_INC_DEPTH) {
        p1_err_msg("include nesting too deep");
        return 0;
    }
    s_in[s_in_sp].line_no = g_cur_line;
    s_in_sp++;

    if (czf_open_r(&s_in[s_in_sp].f, name)) {
        g_cur_line = 1;
        return 1;
    }
    if (g_inc_dir[0]) {
        n = cz_b_strlen(g_inc_dir);
        cz_b_strcpy(tmp, g_inc_dir, 40);
        if (n > 0 && tmp[n - 1] != ':' && tmp[n - 1] != '/') {
            tmp[n++] = ':';
            tmp[n] = 0;
        }
        cz_b_strcpy(tmp + n, name, 79 - n);
        if (czf_open_r(&s_in[s_in_sp].f, tmp)) {
            g_cur_line = 1;
            return 1;
        }
    }
    s_in_sp--;
    p1_err_sym("cannot open include", name);
    return 0;
}

void p1_close_in(void)
{
    unsigned int i;
    for (i = 0; i <= s_in_sp; i++) {
        if (s_in[i].f.open) czf_close(&s_in[i].f, 0);
    }
    s_in_sp = 0;
}

int p1_getc(void)
{
    int ch;
    for (;;) {
        if (!s_in[s_in_sp].f.open) {
            if (s_in_sp == 0) return -1;
            s_in_sp--;
            g_cur_line = s_in[s_in_sp].line_no;
            return '\n';
        }
        ch = czf_getc(&s_in[s_in_sp].f);
        if (ch < 0 || ch == 0x1A || ch == 0x00) {
            czf_close(&s_in[s_in_sp].f, 0);
            if (s_in_sp == 0) return -1;
            s_in_sp--;
            g_cur_line = s_in[s_in_sp].line_no;
            return '\n';
        }
        if (ch == '\r') continue;
        return ch;
    }
}

static void con_diag(const char *kind, const char *msg, const char *sym)
{
    cz_con_puts("Line ");
    cz_con_udec(g_cur_line);
    cz_con_puts(kind);
    cz_con_puts(msg);
    if (sym) {
        cz_con_puts(": ");
        cz_con_puts(sym);
    }
    cz_con_puts("\n");
}

void p1_err_msg(const char *msg)
{
    g_err_count++;
    con_diag(": Error: ", msg, 0);
}

void p1_err_sym(const char *msg, const char *sym)
{
    g_err_count++;
    con_diag(": Error: ", msg, sym);
}

void p1_warn_sym(const char *msg, const char *sym)
{
    con_diag(": Warning: ", msg, sym);
}

void p1_info(const char *msg)
{
    cz_con_puts(msg);
}

void p1_abort_submit(void)
{
    czf_erase("A:$$$.SUB");
}

#else /* Host Linux / POSIX */

#include <stdio.h>

typedef struct {
    FILE        *fp;
    unsigned int line_no;
} HostInSlot;

static HostInSlot    s_in[MAX_INC_DEPTH + 1];
static unsigned char s_in_sp = 0;
static char          s_src_dir[256];

int p1_open_in(const char *path)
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
        cz_b_strcpy(s_src_dir, path, n + 1);
    }
    s_in[0].fp = fopen(path, "rb");
    s_in[0].line_no = 1;
    return s_in[0].fp != NULL;
}

int p1_push_include(const char *name)
{
    char tmp[320];
    unsigned int n;
    FILE *fp;

    if (s_in_sp >= MAX_INC_DEPTH) {
        p1_err_msg("include nesting too deep");
        return 0;
    }
    fp = fopen(name, "rb");
    if (!fp && s_src_dir[0]) {
        n = cz_b_strlen(s_src_dir);
        cz_b_strcpy(tmp, s_src_dir, 250);
        cz_b_strcpy(tmp + n, name, 319 - n);
        fp = fopen(tmp, "rb");
    }
    if (!fp && g_inc_dir[0]) {
        n = cz_b_strlen(g_inc_dir);
        cz_b_strcpy(tmp, g_inc_dir, 250);
        if (n > 0 && tmp[n - 1] != '/') {
            tmp[n++] = '/';
            tmp[n] = 0;
        }
        cz_b_strcpy(tmp + n, name, 319 - n);
        fp = fopen(tmp, "rb");
    }
    if (!fp) {
        p1_err_sym("cannot open include", name);
        return 0;
    }
    s_in[s_in_sp].line_no = g_cur_line;
    s_in_sp++;
    s_in[s_in_sp].fp = fp;
    s_in[s_in_sp].line_no = 1;
    g_cur_line = 1;
    return 1;
}

void p1_close_in(void)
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

int p1_getc(void)
{
    int c;
    for (;;) {
        if (!s_in[s_in_sp].fp) return -1;
        c = fgetc(s_in[s_in_sp].fp);
        if (c == '\r') continue;
        if (c == EOF) {
            if (s_in_sp == 0) return -1;
            fclose(s_in[s_in_sp].fp);
            s_in[s_in_sp].fp = NULL;
            s_in_sp--;
            g_cur_line = s_in[s_in_sp].line_no;
            return '\n';
        }
        return c;
    }
}

void p1_err_msg(const char *msg)
{
    g_err_count++;
    fprintf(stderr, "Line %u: Error: %s\n", g_cur_line, msg);
}

void p1_err_sym(const char *msg, const char *sym)
{
    g_err_count++;
    fprintf(stderr, "Line %u: Error: %s: %s\n", g_cur_line, msg, sym);
}

void p1_warn_sym(const char *msg, const char *sym)
{
    fprintf(stderr, "Line %u: Warning: %s: %s\n", g_cur_line, msg, sym);
}

void p1_info(const char *msg)
{
    fputs(msg, stdout);
}

void p1_abort_submit(void)
{
}

#endif /* __CPM__ */

/* Binary IR output stream */
int p1_open_ir(const char *path, unsigned int flags)
{
    if (!czf_open_w(&s_ir_out, path)) return 0;
    czf_putc(&s_ir_out, IR_MAGIC0);
    czf_putc(&s_ir_out, IR_MAGIC1);
    czf_putc(&s_ir_out, IR_MAGIC2);
    czf_putc(&s_ir_out, IR_MAGIC3);
    czf_write_u16(&s_ir_out, flags);
    return !s_ir_out.err;
}

int p1_close_ir(void)
{
    czf_putc(&s_ir_out, IR_EOF);
    return czf_close(&s_ir_out, 0);
}

void ir_raw_u8(unsigned char v)
{
    czf_putc(&s_ir_out, v);
}

void ir_raw_u16(unsigned int v)
{
    czf_write_u16(&s_ir_out, v);
}

void ir_raw_str(const char *s)
{
    unsigned int n = cz_b_strlen(s);
    if (n > 250) n = 250;
    czf_putc(&s_ir_out, (unsigned char)n);
    czf_write(&s_ir_out, (const unsigned char *)s, n);
}

void ir_raw_bytes(const unsigned char *buf, unsigned int n)
{
    czf_write(&s_ir_out, buf, n);
}

/* Gated Pass 1 writers (suppressed when g_no_emit != 0 for sizeof(expr)) */
void ir_u8(unsigned char v)
{
    if (!g_no_emit) czf_putc(&s_ir_out, v);
}

void ir_u16(unsigned int v)
{
    if (!g_no_emit) czf_write_u16(&s_ir_out, v);
}

void ir_u32(unsigned long v)
{
    if (g_no_emit) return;
    czf_write_u16(&s_ir_out, (unsigned int)(v & 0xFFFFUL));
    czf_write_u16(&s_ir_out, (unsigned int)((v >> 16) & 0xFFFFUL));
}

void ir_str(const char *s)
{
    if (!g_no_emit) ir_raw_str(s);
}

void ir_bytes(const unsigned char *buf, unsigned int n)
{
    if (!g_no_emit) czf_write(&s_ir_out, buf, n);
}

void ir_emit_op(unsigned char op)
{
    ir_u8(op);
}

void ir_emit_u8(unsigned char op, unsigned char a)
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_putc(&s_ir_out, a);
}

void ir_emit_u16(unsigned char op, unsigned int a)
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_write_u16(&s_ir_out, a);
}

void ir_emit_u32(unsigned char op, unsigned long a)
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    ir_u32(a);
}

void ir_emit_u8_u16(unsigned char op, unsigned char a, unsigned int b)
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_putc(&s_ir_out, a);
    czf_write_u16(&s_ir_out, b);
}

void ir_emit_u8_u8(unsigned char op, unsigned char a, unsigned char b)
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_putc(&s_ir_out, a);
    czf_putc(&s_ir_out, b);
}

void ir_emit_str(unsigned char op, const char *s)
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    ir_raw_str(s);
}

void ir_emit_u8_str(unsigned char op, unsigned char a, const char *s)
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_putc(&s_ir_out, a);
    ir_raw_str(s);
}

void ir_emit_bf(unsigned char op, unsigned char ty, unsigned char boff,
                unsigned char bwid)
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_putc(&s_ir_out, ty);
    czf_putc(&s_ir_out, boff);
    czf_putc(&s_ir_out, bwid);
}

void ir_emit_asm_line(const char *line)
{
    ir_emit_str(IR_ASM_LINE, line);
}

/* Unconditional Pass 2 emitters */
void ir_data_begin(const char *name)
{
    ir_raw_u8(IR_DATA_BEGIN);
    ir_raw_str(name);
}

void ir_data_bytes(const unsigned char *buf, unsigned int n)
{
    if (n == 0) return;
    ir_raw_u8(IR_DATA_BYTES);
    ir_raw_u16(n);
    ir_raw_bytes(buf, n);
}

void ir_data_zero(unsigned int count)
{
    if (count == 0) return;
    ir_raw_u8(IR_DATA_ZERO);
    ir_raw_u16(count);
}

void ir_data_sym(unsigned char kind, unsigned int id_or_off, const char *s)
{
    ir_raw_u8(IR_DATA_SYM);
    ir_raw_u8(kind);
    ir_raw_u16(id_or_off);
    ir_raw_str(s ? s : "");
}

void ir_data_end(void)
{
    ir_raw_u8(IR_DATA_END);
}

void ir_bss_def(const char *name, unsigned int size)
{
    ir_raw_u8(IR_BSS_DEF);
    ir_raw_str(name);
    ir_raw_u16(size ? size : 1);
}

void ir_sym_vis(unsigned char is_pub, unsigned char is_fn, const char *s)
{
    ir_raw_u8(IR_SYM_VIS);
    ir_raw_u8(is_pub);
    ir_raw_u8(is_fn);
    ir_raw_str(s);
}

void ir_builtin_ref(const char *name)
{
    if (g_no_emit) return;
    ir_raw_u8(IR_BUILTIN_REF);
    ir_raw_str(name);
}
