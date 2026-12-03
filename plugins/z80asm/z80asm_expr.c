/*==============================================================================
 * Z80ASM_EXPR.C: Symbol Table, Lexer Helpers & Expression Evaluator
 *
 * Implements hashed symbol storage and a recursive-descent 16-bit expression
 * parser supporting Zilog Z80 numeric literals, '$' current PC, unary/binary
 * operators, LOW/HIGH, and parentheses.
 *============================================================================*/

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "z80asm.h"

void z80_ctx_init(z80asm_ctx_t *ctx, const z80_cfg_t *cfg)
{
    int i;
    memset(ctx, 0, sizeof(*ctx));
    if (cfg) {
        ctx->cfg = *cfg;
    }
    for (i = 0; i < Z80_HASH_BUCKETS; i++) {
        ctx->buckets[i] = -1;
    }
    ctx->origin = Z80_COM_ORIGIN;
    ctx->pc = Z80_COM_ORIGIN;
    ctx->min_addr = 0x10000u;
    ctx->max_addr = Z80_COM_ORIGIN;
}

void z80_add_error(z80asm_ctx_t *ctx, uint16_t line_no, const char *fmt, ...)
{
    va_list ap;
    if (ctx->err_count >= Z80_MAX_ERRORS) {
        return;
    }
    ctx->errors[ctx->err_count].line_no = line_no;
    va_start(ap, fmt);
    vsnprintf(ctx->errors[ctx->err_count].msg, Z80_ERR_MSG_MAX, fmt, ap);
    va_end(ap);
    ctx->err_count++;
}

const char *z80_skip_ws(const char *p)
{
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') {
        p++;
    }
    return p;
}

int z80_is_ident_start(char c)
{
    return isalpha((unsigned char)c) || c == '_' || c == '.' || c == '@';
}

int z80_is_ident_char(char c)
{
    return isalnum((unsigned char)c) || c == '_' || c == '.' || c == '@' ||
           c == '?';
}

void z80_str_upper(char *dst, const char *src, size_t max_len)
{
    size_t i = 0;
    if (max_len == 0) {
        return;
    }
    while (src[i] && i + 1 < max_len) {
        dst[i] = (char)toupper((unsigned char)src[i]);
        i++;
    }
    dst[i] = '\0';
}

int z80_strcasecmp_local(const char *a, const char *b)
{
    while (*a && *b) {
        int ca = toupper((unsigned char)*a);
        int cb = toupper((unsigned char)*b);
        if (ca != cb) {
            return ca - cb;
        }
        a++;
        b++;
    }
    return toupper((unsigned char)*a) - toupper((unsigned char)*b);
}

static unsigned int z80_hash_name(const char *s, int case_sensitive)
{
    unsigned int h = 2166136261u;
    while (*s) {
        unsigned char c = (unsigned char)*s++;
        if (!case_sensitive) {
            c = (unsigned char)toupper(c);
        }
        h ^= c;
        h *= 16777619u;
    }
    return h % Z80_HASH_BUCKETS;
}

static int z80_sym_eq(const char *a, const char *b, int case_sensitive)
{
    if (case_sensitive) {
        return strcmp(a, b) == 0;
    }
    return z80_strcasecmp_local(a, b) == 0;
}

int z80_sym_find(const z80asm_ctx_t *ctx, const char *name)
{
    unsigned int b = z80_hash_name(name, ctx->cfg.case_sensitive);
    int idx = ctx->buckets[b];
    while (idx >= 0) {
        if (z80_sym_eq(ctx->syms[idx].name, name, ctx->cfg.case_sensitive)) {
            return idx;
        }
        idx = ctx->syms[idx].next;
    }
    return -1;
}

int z80_sym_define(z80asm_ctx_t *ctx, const char *name, uint16_t val,
                   int is_equ, uint16_t line_no)
{
    int idx = z80_sym_find(ctx, name);
    unsigned int b;

    if (idx >= 0) {
        if (ctx->pass == 1 && ctx->syms[idx].defined) {
            z80_add_error(ctx, line_no, "Duplicate symbol '%s'", name);
            return -1;
        }
        ctx->syms[idx].value = val;
        ctx->syms[idx].defined = 1;
        ctx->syms[idx].is_equ = is_equ;
        return idx;
    }
    if (ctx->sym_count >= Z80_MAX_SYMBOLS) {
        z80_add_error(ctx, line_no, "Symbol table full (%d)", Z80_MAX_SYMBOLS);
        return -1;
    }
    idx = ctx->sym_count++;
    snprintf(ctx->syms[idx].name, Z80_SYM_NAME_MAX, "%s", name);
    ctx->syms[idx].value = val;
    ctx->syms[idx].defined = 1;
    ctx->syms[idx].is_equ = is_equ;
    ctx->syms[idx].def_line = line_no;
    b = z80_hash_name(name, ctx->cfg.case_sensitive);
    ctx->syms[idx].next = ctx->buckets[b];
    ctx->buckets[b] = idx;
    return idx;
}

/*----------------------------------------------------------------------------
 * Recursive-Descent 16-Bit Expression Parser
 * Precedence (lowest to highest):
 *   1. |  (bitwise OR)
 *   2. ^  (bitwise XOR)
 *   3. &  (bitwise AND)
 *   4. << >> (shifts)
 *   5. + - (add / sub)
 *   6. * / % (mul / div / mod)
 *   7. unary + - ~ LOW HIGH
 *   8. primary: number, char literal, '$', identifier, '(' expr ')'
 *--------------------------------------------------------------------------*/
typedef struct {
    z80asm_ctx_t *ctx;
    const char   *p;
    int           unresolved;
    int           had_error;
} expr_state_t;

static int32_t parse_bitor(expr_state_t *es);

static int hex_digit(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static int32_t parse_number(expr_state_t *es)
{
    const char *start = es->p;
    const char *q;
    uint32_t val = 0;
    int base = 10;
    char suffix = 0;

    if (start[0] == '0' && (start[1] == 'x' || start[1] == 'X')) {
        es->p += 2;
        if (hex_digit(*es->p) < 0) {
            es->had_error = 1;
            return 0;
        }
        while (hex_digit(*es->p) >= 0) {
            val = (val << 4) | (uint32_t)hex_digit(*es->p++);
        }
        return (int32_t)(val & 0xFFFFu);
    }
    if (start[0] == '0' && (start[1] == 'b' || start[1] == 'B')) {
        /* Distinguish 0b1010 (prefix binary) vs 0BH (suffix hex!) */
        q = start + 2;
        while (*q == '0' || *q == '1') {
            q++;
        }
        if (*q != 'h' && *q != 'H' && !isxdigit((unsigned char)*q) &&
            q > start + 2) {
            es->p += 2;
            while (*es->p == '0' || *es->p == '1') {
                val = (val << 1) | (uint32_t)(*es->p++ - '0');
            }
            return (int32_t)(val & 0xFFFFu);
        }
    }

    /* Scan alphanumeric token for suffix-based radix (H, B, O, Q, D) */
    q = start;
    while (isalnum((unsigned char)*q)) {
        q++;
    }
    if (q > start + 1) {
        char last = (char)toupper((unsigned char)q[-1]);
        if (last == 'H') {
            base = 16;
            suffix = last;
        } else if (last == 'B') {
            base = 2;
            suffix = last;
        } else if (last == 'O' || last == 'Q') {
            base = 8;
            suffix = last;
        } else if (last == 'D') {
            base = 10;
            suffix = last;
        }
    }

    {
        const char *end = suffix ? (q - 1) : q;
        const char *r = start;
        if (r >= end) {
            es->had_error = 1;
            return 0;
        }
        while (r < end) {
            int d = hex_digit(*r++);
            if (d < 0 || d >= base) {
                es->had_error = 1;
                return 0;
            }
            val = val * (uint32_t)base + (uint32_t)d;
        }
        es->p = q;
    }
    return (int32_t)(val & 0xFFFFu);
}

static int32_t parse_primary(expr_state_t *es)
{
    es->p = z80_skip_ws(es->p);

    if (*es->p == '(') {
        int32_t v;
        es->p++;
        v = parse_bitor(es);
        es->p = z80_skip_ws(es->p);
        if (*es->p != ')') {
            es->had_error = 1;
            return 0;
        }
        es->p++;
        return v;
    }

    if (*es->p == '$') {
        if (hex_digit(es->p[1]) >= 0) {
            uint32_t val = 0;
            es->p++;
            while (hex_digit(*es->p) >= 0) {
                val = (val << 4) | (uint32_t)hex_digit(*es->p++);
            }
            return (int32_t)(val & 0xFFFFu);
        }
        es->p++;
        return (int32_t)(es->ctx->pc & 0xFFFFu);
    }

    if (*es->p == '\'') {
        uint32_t val = 0;
        int cnt = 0;
        es->p++;
        while (*es->p && *es->p != '\'') {
            unsigned char ch = (unsigned char)*es->p++;
            if (ch == '\\' && *es->p) {
                char esc = *es->p++;
                if (esc == 'n') ch = '\n';
                else if (esc == 'r') ch = '\r';
                else if (esc == 't') ch = '\t';
                else if (esc == '0') ch = '\0';
                else ch = (unsigned char)esc;
            }
            val = (val << 8) | ch;
            cnt++;
        }
        if (*es->p != '\'' || cnt == 0 || cnt > 2) {
            es->had_error = 1;
            return 0;
        }
        es->p++;
        return (int32_t)(val & 0xFFFFu);
    }

    if (isdigit((unsigned char)*es->p)) {
        return parse_number(es);
    }

    if (z80_is_ident_start(*es->p)) {
        char ident[Z80_SYM_NAME_MAX];
        size_t len = 0;
        int idx;
        while (z80_is_ident_char(*es->p)) {
            if (len + 1 < sizeof(ident)) {
                ident[len++] = *es->p;
            }
            es->p++;
        }
        ident[len] = '\0';

        if (z80_strcasecmp_local(ident, "LOW") == 0) {
            int32_t v = parse_primary(es);
            return v & 0xFF;
        }
        if (z80_strcasecmp_local(ident, "HIGH") == 0) {
            int32_t v = parse_primary(es);
            return (v >> 8) & 0xFF;
        }

        idx = z80_sym_find(es->ctx, ident);
        if (idx >= 0 && es->ctx->syms[idx].defined) {
            return (int32_t)es->ctx->syms[idx].value;
        }
        es->unresolved = 1;
        if (es->ctx->pass == 2) {
            z80_add_error(es->ctx, es->ctx->cur_line,
                          "Undefined symbol '%s'", ident);
        }
        return 0;
    }

    es->had_error = 1;
    return 0;
}

static int32_t parse_unary(expr_state_t *es)
{
    es->p = z80_skip_ws(es->p);
    if (*es->p == '+') {
        es->p++;
        return parse_unary(es);
    }
    if (*es->p == '-') {
        es->p++;
        return -parse_unary(es);
    }
    if (*es->p == '~') {
        es->p++;
        return (~parse_unary(es)) & 0xFFFF;
    }
    return parse_primary(es);
}

static int32_t parse_mul(expr_state_t *es)
{
    int32_t left = parse_unary(es);
    for (;;) {
        es->p = z80_skip_ws(es->p);
        if (*es->p == '*') {
            int32_t right;
            es->p++;
            right = parse_unary(es);
            left = left * right;
        } else if (*es->p == '/') {
            int32_t right;
            es->p++;
            right = parse_unary(es);
            if (right == 0) {
                if (es->ctx->pass == 2 && !es->unresolved) {
                    z80_add_error(es->ctx, es->ctx->cur_line,
                                  "Division by zero");
                }
                left = 0;
            } else {
                left = left / right;
            }
        } else if (*es->p == '%') {
            int32_t right;
            es->p++;
            right = parse_unary(es);
            if (right == 0) {
                if (es->ctx->pass == 2 && !es->unresolved) {
                    z80_add_error(es->ctx, es->ctx->cur_line,
                                  "Modulo by zero");
                }
                left = 0;
            } else {
                left = left % right;
            }
        } else {
            break;
        }
    }
    return left;
}

static int32_t parse_add(expr_state_t *es)
{
    int32_t left = parse_mul(es);
    for (;;) {
        es->p = z80_skip_ws(es->p);
        if (*es->p == '+') {
            es->p++;
            left = left + parse_mul(es);
        } else if (*es->p == '-') {
            es->p++;
            left = left - parse_mul(es);
        } else {
            break;
        }
    }
    return left;
}

static int32_t parse_shift(expr_state_t *es)
{
    int32_t left = parse_add(es);
    for (;;) {
        es->p = z80_skip_ws(es->p);
        if (es->p[0] == '<' && es->p[1] == '<') {
            int32_t r;
            es->p += 2;
            r = parse_add(es);
            left = (int32_t)(((uint32_t)left << (r & 31)) & 0xFFFFu);
        } else if (es->p[0] == '>' && es->p[1] == '>') {
            int32_t r;
            es->p += 2;
            r = parse_add(es);
            left = (int32_t)(((uint32_t)(left & 0xFFFF) >> (r & 31)));
        } else {
            break;
        }
    }
    return left;
}

static int32_t parse_bitand(expr_state_t *es)
{
    int32_t left = parse_shift(es);
    for (;;) {
        es->p = z80_skip_ws(es->p);
        if (*es->p == '&' && es->p[1] != '&') {
            es->p++;
            left = (left & parse_shift(es)) & 0xFFFF;
        } else {
            break;
        }
    }
    return left;
}

static int32_t parse_bitxor(expr_state_t *es)
{
    int32_t left = parse_bitand(es);
    for (;;) {
        es->p = z80_skip_ws(es->p);
        if (*es->p == '^') {
            es->p++;
            left = (left ^ parse_bitand(es)) & 0xFFFF;
        } else {
            break;
        }
    }
    return left;
}

static int32_t parse_bitor(expr_state_t *es)
{
    int32_t left = parse_bitxor(es);
    for (;;) {
        es->p = z80_skip_ws(es->p);
        if (*es->p == '|' && es->p[1] != '|') {
            es->p++;
            left = (left | parse_bitxor(es)) & 0xFFFF;
        } else {
            break;
        }
    }
    return left;
}

int z80_eval_expr(z80asm_ctx_t *ctx, const char **pp, int32_t *out_val,
                  int *unresolved)
{
    expr_state_t es;
    int32_t val;

    es.ctx = ctx;
    es.p = *pp;
    es.unresolved = 0;
    es.had_error = 0;

    val = parse_bitor(&es);
    *pp = es.p;
    if (unresolved) {
        *unresolved = es.unresolved;
    }
    if (es.had_error) {
        return 0;
    }
    if (out_val) {
        *out_val = val;
    }
    return 1;
}

int z80_eval_str(z80asm_ctx_t *ctx, const char *s, int32_t *out_val,
                 int *unresolved)
{
    const char *p = s;
    int ok = z80_eval_expr(ctx, &p, out_val, unresolved);
    if (!ok) {
        return 0;
    }
    p = z80_skip_ws(p);
    if (*p != '\0') {
        return 0;
    }
    return 1;
}
