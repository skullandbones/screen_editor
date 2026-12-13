/*
 * czp1_io.c - Input Stack, Diagnostics & Binary IR Stream Writer for SEZP1
 * Uses cz80_bio.c for portable binary output (Host POSIX + CP/M-80 BDOS).
 */

#define P1_NEED_IO
#define P1_NEED_DATA_IR
#define P1_NEED_EXPR_H
#include "cz80_p1.h"

static CzFile s_ir_out;
static CzFile s_diag_out;
static unsigned char s_to_diag = 0;

void p1_open_diag(const char *path)
{
    s_diag_out.open = 0;
    if (path && path[0]) czf_open_w(&s_diag_out, path);
}

void p1_close_diag(void)
{
    if (s_diag_out.open) czf_close(&s_diag_out, 0x1A);
}

static void d_putc(char c) P1_FAST
{
    if (s_to_diag) {
#ifdef __CPM__
        if (c == '\n') czf_putc(&s_diag_out, '\r');
#endif
        czf_putc(&s_diag_out, (unsigned char)c);
    } else {
#ifdef __CPM__
        cz_con_putc(c);
#else
        fputc((unsigned char)c, stderr);
#endif
    }
}

static void d_puts(const char *s) P1_FAST
{
    while (*s) d_putc(*s++);
}

static void d_udec(unsigned int v) P1_FAST
{
    char b[8];
    unsigned int k = 0;
    if (v == 0) { d_putc('0'); return; }
    while (v > 0) { b[k++] = (char)('0' + (v % 10)); v /= 10; }
    while (k > 0) d_putc(b[--k]);
}

static void emit_diag(unsigned char is_err, const char *msg, const char *sym)
            P1_CALLEE
{
    unsigned int ln = g_tok_line ? g_tok_line : g_cur_line;
    unsigned int col = g_tok_col ? g_tok_col : 1;
    unsigned char pass, lim = s_diag_out.open ? 2 : 1;

    if (!is_err && g_werror) is_err = 1;
    if (is_err) g_err_count++;
    for (pass = 0; pass < lim; pass++) {
        char sep = pass ? '|' : ':';
        s_to_diag = pass;
        if (pass) {
            d_putc(is_err ? 'E' : 'W');
            d_putc('|');
        }
        d_puts(g_cur_file);
        d_putc(sep);
        d_udec(ln);
        d_putc(sep);
        d_udec(col);
        d_puts(pass ? "|" : (is_err ? ": Error: " : ": Warning: "));
        d_puts(msg);
        if (sym) { d_puts(": "); d_puts(sym); }
        d_putc('\n');
    }
    s_to_diag = 0;
}

void p1_err_msg(const char *msg) P1_FAST
{
    emit_diag(1, msg, 0);
}

void p1_err_sym(const char *msg, const char *sym) P1_CALLEE
{
    emit_diag(1, msg, sym);
}

void p1_warn_msg(const char *msg) P1_FAST
{
    emit_diag(0, msg, 0);
}

void p1_warn_sym(const char *msg, const char *sym) P1_CALLEE
{
    emit_diag(0, msg, sym);
}

#ifdef __CPM__

#include <cpm.h>

typedef struct {
    CzFile       f;
    unsigned int line_no;
    char         fname[CUR_FILE_MAX];
} InSlot;

static InSlot        s_in[MAX_INC_DEPTH + 1];
static unsigned char s_in_sp = 0;

static void set_cur_file(const char *path) P1_FAST
{
    g_cur_line = 1;
    g_cur_col = 1;
    cz_b_basename(path, g_cur_file, CUR_FILE_MAX);
}

static int pop_in_slot(void)
{
    if (s_in_sp == 0) return -1;
    s_in_sp--;
    g_cur_line = s_in[s_in_sp].line_no;
    g_cur_col = 1;
    cz_b_strcpy(g_cur_file, s_in[s_in_sp].fname, CUR_FILE_MAX);
    return '\n';
}

int p1_open_in(const char *path)
{
    s_in_sp = 0;
    g_tok_line = 1;
    g_tok_col = 1;
    set_cur_file(path);
    if (!czf_open_r(&s_in[0].f, path)) return 0;
    s_in[0].line_no = 1;
    cz_b_strcpy(s_in[0].fname, g_cur_file, CUR_FILE_MAX);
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
    cz_b_strcpy(s_in[s_in_sp].fname, g_cur_file, CUR_FILE_MAX);
    s_in_sp++;

    if (czf_open_r(&s_in[s_in_sp].f, name)) {
        set_cur_file(name);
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
            set_cur_file(name);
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
        if (!s_in[s_in_sp].f.open) return pop_in_slot();
        ch = czf_getc(&s_in[s_in_sp].f);
        if (ch < 0 || ch == 0x1A || ch == 0x00) {
            czf_close(&s_in[s_in_sp].f, 0);
            return pop_in_slot();
        }
        if (ch == '\r') continue;
        return ch;
    }
}

void p1_info(const char *msg) P1_FAST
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
    char         fname[CUR_FILE_MAX];
} HostInSlot;

static HostInSlot    s_in[MAX_INC_DEPTH + 1];
static unsigned char s_in_sp = 0;
static char          s_src_dir[256];

int p1_open_in(const char *path)
{
    const char *p = path, *slash = 0;
    s_in_sp = 0;
    g_cur_line = 1;
    g_cur_col = 1;
    g_tok_line = 1;
    g_tok_col = 1;
    cz_b_basename(path, g_cur_file, CUR_FILE_MAX);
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
    cz_b_strcpy(s_in[0].fname, g_cur_file, CUR_FILE_MAX);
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
    cz_b_strcpy(s_in[s_in_sp].fname, g_cur_file, CUR_FILE_MAX);
    s_in_sp++;
    s_in[s_in_sp].fp = fp;
    s_in[s_in_sp].line_no = 1;
    g_cur_line = 1;
    g_cur_col = 1;
    cz_b_basename(name, g_cur_file, CUR_FILE_MAX);
    cz_b_strcpy(s_in[s_in_sp].fname, g_cur_file, CUR_FILE_MAX);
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
            g_cur_col = 1;
            cz_b_strcpy(g_cur_file, s_in[s_in_sp].fname, CUR_FILE_MAX);
            return '\n';
        }
        return c;
    }
}

void p1_info(const char *msg) P1_FAST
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
    if (g_syntax_only) {
        s_ir_out.open = 0;
        s_ir_out.err = 0;
        return 1;
    }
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
    if (g_syntax_only) return 1;
    czf_putc(&s_ir_out, IR_EOF);
    return czf_close(&s_ir_out, 0);
}

void ir_raw_u8(unsigned char v) P1_FAST
{
    czf_putc(&s_ir_out, v);
}

void ir_raw_u16(unsigned int v) P1_FAST
{
    czf_write_u16(&s_ir_out, v);
}

void ir_raw_str(const char *s) P1_FAST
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
void ir_u8(unsigned char v) P1_FAST
{
    if (!g_no_emit) czf_putc(&s_ir_out, v);
}

void ir_u16(unsigned int v) P1_FAST
{
    if (!g_no_emit) czf_write_u16(&s_ir_out, v);
}

void ir_u32(unsigned long v)
{
    if (g_no_emit) return;
    czf_write_u16(&s_ir_out, (unsigned int)(v & 0xFFFFUL));
    czf_write_u16(&s_ir_out, (unsigned int)((v >> 16) & 0xFFFFUL));
}

void ir_str(const char *s) P1_FAST
{
    if (!g_no_emit) ir_raw_str(s);
}

void ir_lbl(unsigned int lbl) P1_FAST
{
    ir_e16(IR_LABEL, lbl);
}

void ir_jmp(unsigned int lbl) P1_FAST
{
    ir_e816(IR_JP, IR_CC_NONE, lbl);
}

void ir_c16(unsigned int v) P1_FAST
{
    ir_e16(IR_CONST16, v);
}

void ir_c32_u16(unsigned int v) P1_FAST
{
    ir_e16(IR_CONST32, v);
    ir_u16(0);
}

void ir_binop(unsigned int bop_ty) P1_FAST
{
    ir_e16(IR_BINOP, bop_ty);
}

void ir_e8(unsigned char op, unsigned char a) P1_CALLEE
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_putc(&s_ir_out, a);
}

void ir_e16(unsigned char op, unsigned int a) P1_CALLEE
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_write_u16(&s_ir_out, a);
}

void ir_e88(unsigned char op, unsigned char a, unsigned char b) P1_CALLEE
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_putc(&s_ir_out, a);
    czf_putc(&s_ir_out, b);
}

void ir_e816(unsigned char op, unsigned char a, unsigned int b) P1_CALLEE
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    czf_putc(&s_ir_out, a);
    czf_write_u16(&s_ir_out, b);
}

void ir_estr(unsigned char op, const char *s) P1_CALLEE
{
    if (g_no_emit) return;
    czf_putc(&s_ir_out, op);
    ir_raw_str(s);
}

void ir_scale16(unsigned int sz) P1_FAST
{
    ir_e816(IR_SCALE16, 0, sz);
}

void ir_push16(void)
{
    ir_u8(IR_PUSH16);
}

void ir_push32(void)
{
    ir_u8(IR_PUSH32);
}

/* Unconditional Pass 2 emitters */
void ir_data_begin(const char *name) P1_FAST
{
    ir_raw_u8(IR_DATA_BEGIN);
    ir_raw_str(name);
}

void ir_data_bytes(const unsigned char *buf, unsigned int n) P1_CALLEE
{
    if (n == 0) return;
    ir_raw_u8(IR_DATA_BYTES);
    ir_raw_u16(n);
    ir_raw_bytes(buf, n);
}

void ir_data_zero(unsigned int count) P1_FAST
{
    if (count == 0) return;
    ir_raw_u8(IR_DATA_ZERO);
    ir_raw_u16(count);
}

void ir_data_sym(unsigned char kind, unsigned int id_or_off, const char *s)
     P1_CALLEE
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

void ir_builtin_ref(const char *name) P1_FAST
{
    if (g_no_emit) return;
    ir_raw_u8(IR_BUILTIN_REF);
    ir_raw_str(name);
}
