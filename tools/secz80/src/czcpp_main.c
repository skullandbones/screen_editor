/*
 * czcpp_main.c - Full C89 Preprocessor (sezcpp host / SEZCPP.COM CP/M)
 * Supports #include (4 deep), object & function-like #define, # stringize,
 * ## token pasting, #undef, #if/#elif/#else/#endif with defined() & full
 * C89 integer expressions, -D/-I/-mz180, __LINE__/__FILE__/__SECZ80__.
 */

#include "cz80_obj.h"
#include "cz80_ver.h"

#ifdef __CPM__
#define CPP_MAX_MACS    384
#define CPP_POOL_SZ     6144
#define CPP_LINE_SZ     384
#define CPP_OUT_SZ      512
#define CPP_INC_DEPTH   4
#define CPP_IF_DEPTH    12
#define CPP_NAME_MAX    24
#define CPP_MAX_PARAMS  8
#define CPP_ARG_BUF     256
#define CPP_DIR_MAX     32
#else
#define CPP_MAX_MACS    512
#define CPP_POOL_SZ     32768
#define CPP_LINE_SZ     1024
#define CPP_OUT_SZ      2048
#define CPP_INC_DEPTH   6
#define CPP_IF_DEPTH    16
#define CPP_NAME_MAX    32
#define CPP_MAX_PARAMS  8
#define CPP_ARG_BUF     1024
#define CPP_DIR_MAX     256
#endif

typedef struct {
    char          name[CPP_NAME_MAX];
    unsigned int  body_off;
    unsigned int  param_off;  /* NUL-sep param names in s_pool */
    signed char   nparams;    /* -1 = object-like, >=0 = function-like */
    unsigned char active;
    unsigned char expanding;
} CppMac;

typedef struct {
    CzFile        f;
    unsigned int  line_no;
    char          fname[48];
    char          dir[CPP_DIR_MAX];
    int           unget_c;
} InFrame;

static CppMac        s_macs[CPP_MAX_MACS];
static unsigned int  s_mac_head[64];
static unsigned int  s_mac_next[CPP_MAX_MACS];
static unsigned int  s_mac_cnt = 0;
static char          s_pool[CPP_POOL_SZ];
static unsigned int  s_pool_used = 0;

static InFrame       s_in[CPP_INC_DEPTH + 1];
static int           s_in_sp = -1;
static CzFile        s_out;
static char          s_inc_dir[CPP_DIR_MAX];
static unsigned char s_in_block_cmt = 0;
static unsigned char s_sync_line = 0;
static unsigned int  s_err_cnt = 0;

/* Conditional compilation stack: bit0=parent_active, bit1=cur_active,
 * bit2=branch_taken */
static unsigned char s_if_stk[CPP_IF_DEPTH];
static unsigned int  s_if_sp = 0;

static int is_active(void)
{
    if (s_if_sp == 0) return 1;
    return (s_if_stk[s_if_sp - 1] & 2) != 0;
}

static void cpp_err(const char *msg)
{
    s_err_cnt++;
    cz_con_puts("SEZCPP L");
    if (s_in_sp >= 0) cz_con_udec(s_in[s_in_sp].line_no);
    else cz_con_udec(0);
    cz_con_puts(": ");
    cz_con_puts(msg);
    cz_con_putc('\n');
}

static int is_id_start(char c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
}

static int is_id_char(char c)
{
    return is_id_start(c) || (c >= '0' && c <= '9');
}

static const char *skip_ws(const char *p)
{
    while (*p == ' ' || *p == '\t') p++;
    return p;
}

static void out_putc(char c)
{
#ifdef __CPM__
    if (c == '\n') czf_putc(&s_out, '\r');
#endif
    czf_putc(&s_out, (unsigned char)c);
}

static void out_puts(const char *s)
{
    while (*s) out_putc(*s++);
}

static void out_udec(unsigned int v)
{
    char b[8];
    unsigned int k = 0;
    if (v == 0) { out_putc('0'); return; }
    while (v > 0) { b[k++] = (char)('0' + (v % 10)); v /= 10; }
    while (k > 0) out_putc(b[--k]);
}

static void emit_line_dir(unsigned int ln, const char *fname, int with_nl)
{
    out_puts("#line ");
    out_udec(ln);
    out_puts(" \"");
    out_puts(fname);
    out_putc('"');
    if (with_nl) out_putc('\n');
}

static unsigned int mac_hash(const char *s)
{
    unsigned int h = 0;
    while (*s) h = ((h << 2) + h) ^ (unsigned char)*s++;
    return h & 63U;
}

static int mac_find_slot(const char *name)
{
    unsigned int i = s_mac_head[mac_hash(name)];
    char c0 = name[0];
    while (i != 0xFFFFU) {
        CppMac *m = &s_macs[i];
        if (m->name[0] == c0 && cz_b_strcmp(m->name, name) == 0) {
            return (int)i;
        }
        i = s_mac_next[i];
    }
    return -1;
}

static int mac_find(const char *name)
{
    int idx = mac_find_slot(name);
    return (idx >= 0 && s_macs[idx].active) ? idx : -1;
}

static unsigned int pool_add(const char *s, unsigned int len)
{
    unsigned int off = s_pool_used, i;
    if (s_pool_used + len + 1 > CPP_POOL_SZ) {
        cpp_err("macro pool full");
        return 0;
    }
    for (i = 0; i < len; i++) s_pool[s_pool_used++] = s[i];
    s_pool[s_pool_used++] = 0;
    return off;
}

static void mac_define(const char *name, signed char nparams,
                       const char *pbuf, unsigned int plen, const char *body)
{
    int idx = mac_find_slot(name);
    if (idx < 0) {
        unsigned int h;
        if (s_mac_cnt >= CPP_MAX_MACS) {
            cpp_err("macro table full");
            return;
        }
        idx = (int)s_mac_cnt++;
        h = mac_hash(name);
        s_mac_next[idx] = s_mac_head[h];
        s_mac_head[h] = (unsigned int)idx;
    }
    cz_b_strcpy(s_macs[idx].name, name, CPP_NAME_MAX);
    s_macs[idx].nparams = nparams;
    s_macs[idx].param_off = (nparams > 0) ? pool_add(pbuf, plen) : 0;
    s_macs[idx].body_off = pool_add(body, cz_b_strlen(body));
    s_macs[idx].active = 1;
    s_macs[idx].expanding = 0;
}

static void mac_undef(const char *name)
{
    int idx = mac_find(name);
    if (idx >= 0) s_macs[idx].active = 0;
}

static void extract_dir(const char *path, char *dir, unsigned int maxn)
{
    const char *p = path, *last = 0;
    unsigned int n;
    dir[0] = 0;
    while (*p) {
        if (*p == '/' || *p == '\\' || *p == ':') last = p;
        p++;
    }
    if (!last) return;
    n = (unsigned int)(last - path + 1);
    if (n >= maxn) n = maxn - 1;
    for (p = path; n > 0; n--) *dir++ = *p++;
    *dir = 0;
}

static int push_file(const char *path)
{
    if (s_in_sp + 1 > CPP_INC_DEPTH) {
        cpp_err("include too deep");
        return 0;
    }
    if (!czf_open_r(&s_in[s_in_sp + 1].f, path)) return 0;
    s_in_sp++;
    s_in[s_in_sp].line_no = 0;
    s_in[s_in_sp].unget_c = -1;
    cz_b_basename(path, s_in[s_in_sp].fname, 48);
    extract_dir(path, s_in[s_in_sp].dir, CPP_DIR_MAX);
    return 1;
}

static int open_include(const char *name, int is_angle)
{
    char tmp[CPP_DIR_MAX + 64];
    unsigned int n;

    if (!is_angle && s_in_sp >= 0 && s_in[s_in_sp].dir[0]) {
        cz_b_strcpy(tmp, s_in[s_in_sp].dir, sizeof(tmp));
        n = cz_b_strlen(tmp);
        cz_b_strcpy(tmp + n, name, sizeof(tmp) - n);
        if (push_file(tmp)) return 1;
    }
    if (!is_angle && push_file(name)) return 1;
    if (s_inc_dir[0]) {
        cz_b_strcpy(tmp, s_inc_dir, sizeof(tmp));
        n = cz_b_strlen(tmp);
        if (n > 0 && tmp[n - 1] != '/' && tmp[n - 1] != ':' &&
            n + 1 < sizeof(tmp)) {
            tmp[n++] = '/';
            tmp[n] = 0;
        }
        cz_b_strcpy(tmp + n, name, sizeof(tmp) - n);
        if (push_file(tmp)) return 1;
    }
    if (is_angle && push_file(name)) return 1;
    cpp_err("cannot open include");
    return 0;
}

static int in_raw_getc(InFrame *fr)
{
    int c;
    if (fr->unget_c >= 0) {
        c = fr->unget_c;
        fr->unget_c = -1;
        return c;
    }
    for (;;) {
        c = czf_getc(&fr->f);
        if (c == '\r') continue;
        if (c == 0x1A || c == 0x00) return -1;
        return c;
    }
}

/* Read one logical line (strips comments & handles backslash-newline) */
static int read_logical_line(char *buf, unsigned int maxn)
{
    unsigned int n = 0;
    int in_str = 0;

    while (s_in_sp >= 0) {
        InFrame *fr = &s_in[s_in_sp];
        int c = in_raw_getc(fr);
        if (c < 0) {
            if (n > 0) { buf[n] = 0; return 1; }
            czf_close(&fr->f, 0);
            s_in_sp--;
            if (s_in_sp >= 0) {
                emit_line_dir(s_in[s_in_sp].line_no + 1,
                              s_in[s_in_sp].fname, 1);
            }
            continue;
        }
        if (n == 0) fr->line_no++;
        if (s_in_block_cmt) {
            if (c == '*') {
                int c2 = in_raw_getc(fr);
                if (c2 == '/') {
                    s_in_block_cmt = 0;
                    if (n + 1 < maxn) buf[n++] = ' ';
                } else if (c2 >= 0) {
                    fr->unget_c = c2;
                }
            } else if (c == '\n') {
                buf[n] = 0;
                return 1;
            }
            continue;
        }
        if (c == '\\') {
            int c2 = in_raw_getc(fr);
            if (c2 == '\n') { fr->line_no++; s_sync_line = 1; continue; }
            if (in_str && c2 >= 0) {
                if (n + 2 < maxn) { buf[n++] = '\\'; buf[n++] = (char)c2; }
                continue;
            }
            if (c2 >= 0) fr->unget_c = c2;
        }
        if (c == '\n') {
            buf[n] = 0;
            return 1;
        }
        if (!in_str && c == '/') {
            int c2 = in_raw_getc(fr);
            if (c2 == '*') { s_in_block_cmt = 1; continue; }
            if (c2 == '/') {
                while ((c2 = in_raw_getc(fr)) >= 0 && c2 != '\n') {}
                buf[n] = 0;
                return 1;
            }
            if (c2 >= 0) fr->unget_c = c2;
        }
        if (c == '"' || c == '\'') {
            if (!in_str) in_str = c;
            else if (in_str == c) in_str = 0;
        }
        if (n + 1 < maxn) buf[n++] = (char)c;
    }
    return 0;
}

static void append_ch(char *dst, unsigned int *pos, unsigned int maxn, char c)
{
    if (*pos + 1 < maxn) dst[(*pos)++] = c;
}

static void append_str(char *dst, unsigned int *pos, unsigned int maxn,
                       const char *s)
{
    while (*s) append_ch(dst, pos, maxn, *s++);
}

static void append_udec(char *dst, unsigned int *pos, unsigned int maxn,
                        unsigned int v)
{
    char b[8];
    unsigned int k = 0;
    if (v == 0) { append_ch(dst, pos, maxn, '0'); return; }
    while (v > 0) { b[k++] = (char)('0' + (v % 10)); v /= 10; }
    while (k > 0) append_ch(dst, pos, maxn, b[--k]);
}

static int find_param(const CppMac *m, const char *name)
{
    const char *p = s_pool + m->param_off;
    int i;
    for (i = 0; i < m->nparams; i++) {
        if (cz_b_strcmp(p, name) == 0) return i;
        while (*p) p++;
        p++;
    }
    return -1;
}

static void expand_text(const char *src, char *dst, unsigned int maxn,
                        int for_if);

static void subst_func_mac(CppMac *m, char **args, char *out,
                           unsigned int maxn, int for_if)
{
    const char *p = s_pool + m->body_off;
    unsigned int pos = 0;

    while (*p) {
        if (*p == '"' || *p == '\'') {
            char q = *p;
            append_ch(out, &pos, maxn, *p++);
            while (*p && *p != q) {
                if (*p == '\\' && p[1]) append_ch(out, &pos, maxn, *p++);
                append_ch(out, &pos, maxn, *p++);
            }
            if (*p == q) append_ch(out, &pos, maxn, *p++);
            continue;
        }
        /* Token pasting: ## */
        if (*p == '#' && p[1] == '#') {
            while (pos > 0 && (out[pos - 1] == ' ' || out[pos - 1] == '\t')) {
                pos--;
            }
            p += 2;
            p = skip_ws(p);
            continue;
        }
        /* Stringize: #param */
        if (*p == '#' && p[1] != '#') {
            const char *q = skip_ws(p + 1);
            char id[CPP_NAME_MAX];
            unsigned int ni = 0;
            int pi;
            while (is_id_char(*q)) {
                if (ni + 1 < CPP_NAME_MAX) id[ni++] = *q;
                q++;
            }
            id[ni] = 0;
            pi = find_param(m, id);
            if (pi >= 0) {
                const char *ap = args[pi];
                append_ch(out, &pos, maxn, '"');
                while (*ap) {
                    if (*ap == '"' || *ap == '\\') {
                        append_ch(out, &pos, maxn, '\\');
                    }
                    append_ch(out, &pos, maxn, *ap++);
                }
                append_ch(out, &pos, maxn, '"');
                p = q;
                continue;
            }
            append_ch(out, &pos, maxn, *p++);
            continue;
        }
        if (is_id_start(*p)) {
            char id[CPP_NAME_MAX];
            unsigned int ni = 0;
            int pi;
            while (is_id_char(*p)) {
                if (ni + 1 < CPP_NAME_MAX) id[ni++] = *p;
                p++;
            }
            id[ni] = 0;
            pi = find_param(m, id);
            if (pi >= 0) {
                const char *nx = skip_ws(p);
                if (nx[0] == '#' && nx[1] == '#') {
                    append_str(out, &pos, maxn, args[pi]);
                } else {
                    char exp_arg[CPP_ARG_BUF];
                    expand_text(args[pi], exp_arg, sizeof(exp_arg), for_if);
                    append_str(out, &pos, maxn, exp_arg);
                }
            } else {
                append_str(out, &pos, maxn, id);
            }
            continue;
        }
        append_ch(out, &pos, maxn, *p++);
    }
    out[pos] = 0;
}

static void expand_text(const char *src, char *dst, unsigned int maxn,
                        int for_if)
{
    const char *p = src;
    unsigned int pos = 0;

    while (*p) {
        if (*p == '"' || *p == '\'') {
            char q = *p;
            append_ch(dst, &pos, maxn, *p++);
            while (*p && *p != q) {
                if (*p == '\\' && p[1]) append_ch(dst, &pos, maxn, *p++);
                append_ch(dst, &pos, maxn, *p++);
            }
            if (*p == q) append_ch(dst, &pos, maxn, *p++);
            continue;
        }
        if (is_id_start(*p)) {
            char id[CPP_NAME_MAX];
            unsigned int ni = 0;
            int mi;
            while (is_id_char(*p)) {
                if (ni + 1 < CPP_NAME_MAX) id[ni++] = *p;
                p++;
            }
            id[ni] = 0;

            /* In #if expressions, handle defined(X) / defined X directly */
            if (for_if && cz_b_strcmp(id, "defined") == 0) {
                const char *q = skip_ws(p);
                int has_p = 0;
                char tid[CPP_NAME_MAX];
                unsigned int ti = 0;
                if (*q == '(') { has_p = 1; q = skip_ws(q + 1); }
                while (is_id_char(*q)) {
                    if (ti + 1 < CPP_NAME_MAX) tid[ti++] = *q;
                    q++;
                }
                tid[ti] = 0;
                if (has_p) { q = skip_ws(q); if (*q == ')') q++; }
                append_ch(dst, &pos, maxn, mac_find(tid) >= 0 ? '1' : '0');
                p = q;
                continue;
            }
            if (cz_b_strcmp(id, "__LINE__") == 0) {
                append_udec(dst, &pos, maxn,
                            s_in_sp >= 0 ? s_in[s_in_sp].line_no : 0);
                continue;
            }
            if (cz_b_strcmp(id, "__FILE__") == 0) {
                append_ch(dst, &pos, maxn, '"');
                if (s_in_sp >= 0) {
                    append_str(dst, &pos, maxn, s_in[s_in_sp].fname);
                }
                append_ch(dst, &pos, maxn, '"');
                continue;
            }
            mi = mac_find(id);
            if (mi < 0 || s_macs[mi].expanding) {
                append_str(dst, &pos, maxn, id);
                continue;
            }
            if (s_macs[mi].nparams < 0) {
                char sub[CPP_OUT_SZ];
                s_macs[mi].expanding = 1;
                expand_text(s_pool + s_macs[mi].body_off, sub, sizeof(sub),
                            for_if);
                s_macs[mi].expanding = 0;
                append_str(dst, &pos, maxn, sub);
            } else {
                const char *q = skip_ws(p);
                if (*q != '(') {
                    append_str(dst, &pos, maxn, id);
                    continue;
                }
                q++;
                {
                    char abuf[CPP_ARG_BUF];
                    char *args[CPP_MAX_PARAMS];
                    unsigned int apos = 0;
                    int na = 0, depth = 1, in_s = 0;
                    char tmp1[CPP_OUT_SZ], tmp2[CPP_OUT_SZ];

                    args[0] = abuf;
                    q = skip_ws(q);
                    if (*q == ')' && s_macs[mi].nparams == 0) {
                        q++;
                    } else {
                        while (*q && depth > 0) {
                            if (in_s) {
                                if (*q == '\\' && q[1]) {
                                    if (apos + 1 < CPP_ARG_BUF) {
                                        abuf[apos++] = *q++;
                                    }
                                } else if (*q == in_s) {
                                    in_s = 0;
                                }
                                if (apos + 1 < CPP_ARG_BUF) abuf[apos++] = *q;
                                q++;
                                continue;
                            }
                            if (*q == '"' || *q == '\'') {
                                in_s = *q;
                                if (apos + 1 < CPP_ARG_BUF) abuf[apos++] = *q;
                                q++;
                                continue;
                            }
                            if (*q == '(') depth++;
                            else if (*q == ')') {
                                depth--;
                                if (depth == 0) { q++; break; }
                            } else if (*q == ',' && depth == 1 &&
                                       na + 1 < CPP_MAX_PARAMS) {
                                while (apos > (unsigned int)(args[na] - abuf) &&
                                       (abuf[apos - 1] == ' ' ||
                                        abuf[apos - 1] == '\t')) apos--;
                                abuf[apos++] = 0;
                                na++;
                                q = skip_ws(q + 1);
                                args[na] = abuf + apos;
                                continue;
                            }
                            if (apos + 1 < CPP_ARG_BUF) abuf[apos++] = *q;
                            q++;
                        }
                        while (apos > (unsigned int)(args[na] - abuf) &&
                               (abuf[apos - 1] == ' ' ||
                                abuf[apos - 1] == '\t')) apos--;
                        abuf[apos] = 0;
                        na++;
                    }
                    while (na < s_macs[mi].nparams) args[na++] = "";
                    p = q;
                    s_macs[mi].expanding = 1;
                    subst_func_mac(&s_macs[mi], args, tmp1, sizeof(tmp1),
                                   for_if);
                    expand_text(tmp1, tmp2, sizeof(tmp2), for_if);
                    s_macs[mi].expanding = 0;
                    append_str(dst, &pos, maxn, tmp2);
                }
            }
            continue;
        }
        append_ch(dst, &pos, maxn, *p++);
    }
    dst[pos] = 0;
}

/* Full C89 #if constant expression evaluator */
static long if_cond(const char **pp);

static long if_primary(const char **pp)
{
    const char *p = skip_ws(*pp);
    long v = 0;

    if (*p == '(') {
        p++;
        v = if_cond(&p);
        p = skip_ws(p);
        if (*p == ')') p++;
        *pp = p;
        return v;
    }
    if (*p == '\'') {
        p++;
        if (*p == '\\' && p[1]) {
            p++;
            if (*p == 'n') v = 10;
            else if (*p == 'r') v = 13;
            else if (*p == 't') v = 9;
            else if (*p == '0') v = 0;
            else v = (unsigned char)*p;
            p++;
        } else if (*p) {
            v = (unsigned char)*p++;
        }
        if (*p == '\'') p++;
        *pp = p;
        return v;
    }
    if (*p >= '0' && *p <= '9') {
        unsigned long uv = 0;
        if (*p == '0' && (p[1] == 'x' || p[1] == 'X')) {
            p += 2;
            while ((*p >= '0' && *p <= '9') || (*p >= 'A' && *p <= 'F') ||
                   (*p >= 'a' && *p <= 'f')) {
                char c = cz_b_toupper(*p++);
                uv = (uv << 4) |
                     (unsigned long)(c <= '9' ? c - '0' : c - 'A' + 10);
            }
        } else if (*p == '0' && p[1] >= '0' && p[1] <= '7') {
            p++;
            while (*p >= '0' && *p <= '7') uv = (uv << 3) | (unsigned long)(*p++ - '0');
        } else {
            while (*p >= '0' && *p <= '9') {
                uv = uv * 10UL + (unsigned long)(*p++ - '0');
            }
        }
        while (*p == 'u' || *p == 'U' || *p == 'l' || *p == 'L') p++;
        *pp = p;
        return (long)uv;
    }
    if (is_id_start(*p)) {
        while (is_id_char(*p)) p++;
        *pp = p;
        return 0; /* Undefined identifiers evaluate to 0 in #if */
    }
    *pp = p;
    return 0;
}

static long if_unary(const char **pp)
{
    const char *p = skip_ws(*pp);
    if (*p == '!') { p++; *pp = p; return !if_unary(pp); }
    if (*p == '~') { p++; *pp = p; return ~if_unary(pp); }
    if (*p == '-') { p++; *pp = p; return -if_unary(pp); }
    if (*p == '+') { p++; *pp = p; return if_unary(pp); }
    return if_primary(pp);
}

static long if_mul(const char **pp)
{
    long v = if_unary(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        char op = *p;
        long r;
        if (op != '*' && op != '/' && op != '%') break;
        p++;
        r = if_unary(&p);
        *pp = p;
        if (op == '*') v *= r;
        else if (op == '/' && r != 0) v /= r;
        else if (op == '%' && r != 0) v %= r;
    }
    return v;
}

static long if_add(const char **pp)
{
    long v = if_mul(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        char op = *p;
        long r;
        if (op != '+' && op != '-') break;
        p++;
        r = if_mul(&p);
        *pp = p;
        v = (op == '+') ? (v + r) : (v - r);
    }
    return v;
}

static long if_shift(const char **pp)
{
    long v = if_add(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] == '<' && p[1] == '<') {
            p += 2; r = if_add(&p); *pp = p; v <<= (int)r;
        } else if (p[0] == '>' && p[1] == '>') {
            p += 2; r = if_add(&p); *pp = p; v >>= (int)r;
        } else break;
    }
    return v;
}

static long if_rel(const char **pp)
{
    long v = if_shift(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] == '<' && p[1] == '=') {
            p += 2; r = if_shift(&p); *pp = p; v = (v <= r);
        } else if (p[0] == '>' && p[1] == '=') {
            p += 2; r = if_shift(&p); *pp = p; v = (v >= r);
        } else if (p[0] == '<') {
            p++; r = if_shift(&p); *pp = p; v = (v < r);
        } else if (p[0] == '>') {
            p++; r = if_shift(&p); *pp = p; v = (v > r);
        } else break;
    }
    return v;
}

static long if_eq(const char **pp)
{
    long v = if_rel(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] == '=' && p[1] == '=') {
            p += 2; r = if_rel(&p); *pp = p; v = (v == r);
        } else if (p[0] == '!' && p[1] == '=') {
            p += 2; r = if_rel(&p); *pp = p; v = (v != r);
        } else break;
    }
    return v;
}

static long if_bit(const char **pp, char op)
{
    long v = (op == '&') ? if_eq(pp) :
             ((op == '^') ? if_bit(pp, '&') : if_bit(pp, '^'));
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (*p != op || p[1] == op) break;
        p++;
        r = (op == '&') ? if_eq(&p) :
            ((op == '^') ? if_bit(&p, '&') : if_bit(&p, '^'));
        *pp = p;
        if (op == '&') v &= r;
        else if (op == '^') v ^= r;
        else v |= r;
    }
    return v;
}

static long if_land(const char **pp)
{
    long v = if_bit(pp, '|');
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] != '&' || p[1] != '&') break;
        p += 2;
        r = if_bit(&p, '|');
        *pp = p;
        v = (v && r) ? 1 : 0;
    }
    return v;
}

static long if_lor(const char **pp)
{
    long v = if_land(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] != '|' || p[1] != '|') break;
        p += 2;
        r = if_land(&p);
        *pp = p;
        v = (v || r) ? 1 : 0;
    }
    return v;
}

static long if_cond(const char **pp)
{
    long v = if_lor(pp);
    const char *p = skip_ws(*pp);
    if (*p == '?') {
        long t, e;
        p++;
        t = if_cond(&p);
        p = skip_ws(p);
        if (*p == ':') p++;
        e = if_cond(&p);
        *pp = p;
        return v ? t : e;
    }
    return v;
}

static long eval_if_expr(const char *expr)
{
    char exp[CPP_OUT_SZ];
    const char *p = exp;
    expand_text(expr, exp, sizeof(exp), 1);
    return if_cond(&p);
}

static void handle_directive(const char *p)
{
    char dir[20];
    unsigned int n = 0;

    p = skip_ws(p);
    while (is_id_char(*p)) {
        if (n + 1 < sizeof(dir)) dir[n++] = *p;
        p++;
    }
    dir[n] = 0;
    p = skip_ws(p);

    if (cz_b_strcmp(dir, "ifdef") == 0 || cz_b_strcmp(dir, "ifndef") == 0) {
        char id[CPP_NAME_MAX];
        unsigned int ni = 0;
        int par = is_active(), cond;
        while (is_id_char(*p)) {
            if (ni + 1 < CPP_NAME_MAX) id[ni++] = *p;
            p++;
        }
        id[ni] = 0;
        cond = (mac_find(id) >= 0);
        if (dir[2] == 'n') cond = !cond;
        if (s_if_sp < CPP_IF_DEPTH) {
            unsigned char st = (unsigned char)(par ? 1 : 0);
            if (par && cond) st |= (2 | 4);
            s_if_stk[s_if_sp++] = st;
        }
        return;
    }
    if (cz_b_strcmp(dir, "if") == 0) {
        int par = is_active();
        int cond = par ? (eval_if_expr(p) != 0) : 0;
        if (s_if_sp < CPP_IF_DEPTH) {
            unsigned char st = (unsigned char)(par ? 1 : 0);
            if (par && cond) st |= (2 | 4);
            s_if_stk[s_if_sp++] = st;
        }
        return;
    }
    if (cz_b_strcmp(dir, "elif") == 0) {
        if (s_if_sp > 0) {
            unsigned char st = s_if_stk[s_if_sp - 1];
            if ((st & 1) && !(st & 4) && eval_if_expr(p) != 0) {
                s_if_stk[s_if_sp - 1] = (unsigned char)(st | 2 | 4);
            } else {
                s_if_stk[s_if_sp - 1] = (unsigned char)(st & ~2);
            }
        }
        return;
    }
    if (cz_b_strcmp(dir, "else") == 0) {
        if (s_if_sp > 0) {
            unsigned char st = s_if_stk[s_if_sp - 1];
            if ((st & 1) && !(st & 4)) {
                s_if_stk[s_if_sp - 1] = (unsigned char)(st | 2 | 4);
            } else {
                s_if_stk[s_if_sp - 1] = (unsigned char)(st & ~2);
            }
        }
        return;
    }
    if (cz_b_strcmp(dir, "endif") == 0) {
        if (s_if_sp > 0) s_if_sp--;
        return;
    }
    if (!is_active()) return;

    if (cz_b_strcmp(dir, "define") == 0) {
        char name[CPP_NAME_MAX], pbuf[128], body[CPP_LINE_SZ];
        unsigned int ni = 0, pb = 0, bl;
        signed char np = -1;
        while (is_id_char(*p)) {
            if (ni + 1 < CPP_NAME_MAX) name[ni++] = *p;
            p++;
        }
        name[ni] = 0;
        if (!name[0]) return;
        if (*p == '(') {
            np = 0;
            p = skip_ws(p + 1);
            if (*p != ')') {
                for (;;) {
                    char pn[CPP_NAME_MAX];
                    unsigned int k = 0;
                    while (is_id_char(*p)) {
                        if (k + 1 < CPP_NAME_MAX) pn[k++] = *p;
                        p++;
                    }
                    pn[k] = 0;
                    if (k > 0 && np < CPP_MAX_PARAMS &&
                        pb + k + 1 < sizeof(pbuf)) {
                        unsigned int j;
                        for (j = 0; j <= k; j++) pbuf[pb++] = pn[j];
                        np++;
                    }
                    p = skip_ws(p);
                    if (*p == ',') { p = skip_ws(p + 1); continue; }
                    break;
                }
            }
            if (*p == ')') p++;
        }
        p = skip_ws(p);
        cz_b_strcpy(body, p, sizeof(body));
        bl = cz_b_strlen(body);
        while (bl > 0 && (body[bl - 1] == ' ' || body[bl - 1] == '\t')) {
            body[--bl] = 0;
        }
        mac_define(name, np, pbuf, pb, body);
        return;
    }
    if (cz_b_strcmp(dir, "undef") == 0) {
        char name[CPP_NAME_MAX];
        unsigned int ni = 0;
        while (is_id_char(*p)) {
            if (ni + 1 < CPP_NAME_MAX) name[ni++] = *p;
            p++;
        }
        name[ni] = 0;
        mac_undef(name);
        return;
    }
    if (cz_b_strcmp(dir, "include") == 0) {
        char inc[64];
        unsigned int ni = 0;
        int is_ang = 0;
        char endc = '"';
        if (*p == '<') { is_ang = 1; endc = '>'; p++; }
        else if (*p == '"') { p++; }
        else { cpp_err("bad #include"); return; }
        while (*p && *p != endc) {
            if (ni + 1 < sizeof(inc)) inc[ni++] = *p;
            p++;
        }
        inc[ni] = 0;
        if (open_include(inc, is_ang)) {
            emit_line_dir(1, s_in[s_in_sp].fname, 0);
        }
        return;
    }
    if (cz_b_strcmp(dir, "line") == 0) {
        unsigned int ln = 0;
        const char *q = p;
        while (*q >= '0' && *q <= '9') {
            ln = ln * 10 + (unsigned int)(*q - '0');
            q++;
        }
        q = skip_ws(q);
        if (s_in_sp >= 0) {
            if (ln > 0) s_in[s_in_sp].line_no = ln - 1;
            if (*q == '"') {
                unsigned int fn = 0;
                q++;
                while (*q && *q != '"') {
                    if (fn + 1 < 48) s_in[s_in_sp].fname[fn++] = *q;
                    q++;
                }
                s_in[s_in_sp].fname[fn] = 0;
            }
        }
        out_puts("#line ");
        out_puts(p);
        return;
    }
    if (cz_b_strcmp(dir, "asm") == 0 || cz_b_strcmp(dir, "endasm") == 0) {
        out_putc('#'); out_puts(dir);
    }
}

static void add_cli_define(const char *spec)
{
    char name[CPP_NAME_MAX];
    unsigned int i = 0;
    const char *val = "1";
    while (spec[i] && spec[i] != '=') {
        if (i + 1 < CPP_NAME_MAX) name[i] = spec[i];
        i++;
    }
    name[i < CPP_NAME_MAX ? i : CPP_NAME_MAX - 1] = 0;
    if (spec[i] == '=') val = spec + i + 1;
    if (name[0]) mac_define(name, -1, 0, 0, val);
}

static int has_unclosed_fn_mac(const char *s)
{
    const char *p = s;
    while (*p) {
        if (*p == '"' || *p == '\'') {
            char q = *p++;
            while (*p && *p != q) {
                if (*p == '\\' && p[1]) p++;
                p++;
            }
            if (*p) p++;
            continue;
        }
        if (is_id_start(*p)) {
            char id[CPP_NAME_MAX];
            unsigned int ni = 0;
            int mi;
            while (is_id_char(*p)) {
                if (ni + 1 < CPP_NAME_MAX) id[ni++] = *p;
                p++;
            }
            id[ni] = 0;
            mi = mac_find(id);
            if (mi >= 0 && s_macs[mi].nparams >= 0) {
                const char *q = skip_ws(p);
                if (*q == '(') {
                    int depth = 1, ins = 0;
                    q++;
                    while (*q && depth > 0) {
                        if (ins) {
                            if (*q == '\\' && q[1]) q++;
                            else if (*q == ins) ins = 0;
                        } else if (*q == '"' || *q == '\'') {
                            ins = *q;
                        } else if (*q == '(') {
                            depth++;
                        } else if (*q == ')') {
                            depth--;
                        }
                        q++;
                    }
                    if (depth > 0) return 1;
                }
            }
            continue;
        }
        p++;
    }
    return 0;
}

static int run_sezcpp(int argc, char **argv)
{
    const char *in_p = 0, *out_p = 0;
    int z180 = 0, i;
    char line[CPP_LINE_SZ], out_line[CPP_OUT_SZ];

    s_mac_cnt = 0; s_pool_used = 0; s_in_sp = -1;
    s_if_sp = 0; s_in_block_cmt = 0; s_sync_line = 0; s_err_cnt = 0;
    s_inc_dir[0] = 0;
    for (i = 0; i < 64; i++) s_mac_head[i] = 0xFFFFU;

    mac_define("__SECZ80__", -1, 0, 0, "1");
    mac_define("__CPM__", -1, 0, 0, "1");

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-v") == 0 ||
                cz_b_stricmp(a, "--version") == 0) {
#ifdef __CPM__
                cz_con_puts("SEZCPP.COM ");
#else
                cz_con_puts("sezcpp ");
#endif
                cz_con_puts(SECZ80_VER_STR);
                cz_con_putc('\n');
                return 0;
            }
            if (cz_b_stricmp(a, "-mz180") == 0 ||
                cz_b_stricmp(a, "-z180") == 0) z180 = 1;
            else if (cz_b_stricmp(a, "-mz80") == 0 ||
                     cz_b_stricmp(a, "-z80") == 0) z180 = 0;
            else if (cz_b_stricmp(a, "-o") == 0 && i + 1 < argc) {
                out_p = argv[++i];
            } else if (cz_b_stricmp(a, "-I") == 0 && i + 1 < argc) {
                cz_b_strcpy(s_inc_dir, argv[++i], sizeof(s_inc_dir));
            } else if (cz_b_stricmp(a, "-D") == 0 && i + 1 < argc) {
                add_cli_define(argv[++i]);
            } else if ((a[1] == 'D' || a[1] == 'd') && a[2]) {
                add_cli_define(a + 2);
            } else if ((a[1] == 'I' || a[1] == 'i') && a[2]) {
                cz_b_strcpy(s_inc_dir, a + 2, sizeof(s_inc_dir));
            }
        } else if (!in_p) in_p = a;
        else if (!out_p) out_p = a;
    }
    mac_define(z180 ? "__Z180__" : "__Z80__", -1, 0, 0, "1");

    if (!in_p || !out_p) {
        cz_con_puts("Usage: SEZCPP [-I dir] [-D S[=V]] [-Z180] IN.C OUT.I\n");
        return 1;
    }
    if (!push_file(in_p)) {
        cz_con_puts("SEZCPP: cannot open input\n");
        return 1;
    }
    if (!czf_open_w(&s_out, out_p)) {
        czf_close(&s_in[0].f, 0);
        cz_con_puts("SEZCPP: cannot create output\n");
        return 1;
    }

    emit_line_dir(1, s_in[0].fname, 1);

    while (read_logical_line(line, sizeof(line))) {
        const char *p = skip_ws(line);
        if (*p == '#') {
            handle_directive(p + 1);
            out_putc('\n');
        } else if (is_active()) {
            unsigned int extra_nl = 0;
            while (has_unclosed_fn_mac(line)) {
                unsigned int clen = cz_b_strlen(line);
                if (clen + 4 >= sizeof(line)) break;
                line[clen] = ' ';
                if (!read_logical_line(line + clen + 1,
                                       sizeof(line) - clen - 1)) {
                    line[clen] = 0;
                    break;
                }
                extra_nl++;
            }
            expand_text(line, out_line, sizeof(out_line), 0);
            out_puts(out_line);
            out_putc('\n');
            while (extra_nl--) out_putc('\n');
        } else {
            out_putc('\n');
        }
        if (s_sync_line && s_in_sp >= 0) {
            s_sync_line = 0;
            emit_line_dir(s_in[s_in_sp].line_no + 1,
                          s_in[s_in_sp].fname, 1);
        }
    }

    while (s_in_sp >= 0) czf_close(&s_in[s_in_sp--].f, 0);
    if (!czf_close(&s_out, 0x1A)) {
        cz_con_puts("SEZCPP: write error (disk full?)\n");
        return 1;
    }

    if (s_err_cnt > 0) {
        cz_con_puts("SEZCPP: preprocessing failed.\n");
        return 1;
    }
    cz_con_puts("SEZCPP: OK -> ");
    cz_con_puts(out_p);
    cz_con_putc('\n');
    return 0;
}

#ifdef __CPM__
static char s_cmd[130];
static char *s_av[16];
int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd, s_av, 16);
    int rc = run_sezcpp(ac, s_av);
    if (rc != 0) czf_erase("A:$$$.SUB");
    return rc;
}
#else
int main(int argc, char **argv)
{
    return run_sezcpp(argc - 1, argv + 1);
}
#endif
