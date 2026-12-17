/*
 * czp1_expr.c - Expression Parser, Type Checker & IR Emitter for SEZP1
 * Supports 8/16/32-bit ops, 2D arrays, struct/union bitfields, general
 * sizeof(expr)/sizeof expr, full C89 const expressions, and nested typedefs.
 */

#define CZ_NO_FILE_IO
#define P1_NEED_PARSE
#define P1_NEED_EXPR_H
#include "cz80_p1.h"

static char         s_last_str[MAX_STR_CAT];
static char         s_prim_name[MAX_IDENT];
static unsigned int s_str_count = 0;
static int          s_last_sid = -1;
static unsigned int s_sret_cur = 0;
static unsigned char s_expr_dep = 0;

static unsigned int push_struct_arg(unsigned int at) P1_FAST
{
    unsigned int sz = ty_size(at);
    if (sz == 0) sz = 1;
    ir_emit_u16(IR_PUSH_STRUCT, sz);
    return sz;
}

static unsigned int parse_unary(LVal *lv) P1_FAST;
static unsigned int parse_postfix_tail(unsigned int t, LVal *lv) P1_CALLEE;
static int is_assign_op(unsigned char tok) P1_FAST;
static unsigned int parse_assign_op(unsigned int lt, LVal *lv) P1_CALLEE;
static unsigned int parse_binary_tail(unsigned int lt) P1_FAST;

/* Type helper routines */
unsigned int ty_ptr_depth(unsigned int t) P1_FAST
{
    return (t & TY_PTR_MASK) >> TY_PTR_SHIFT;
}

unsigned int ty_ptr_to(unsigned int t) P1_FAST
{
    unsigned int d = ty_ptr_depth(t);
    if (d < 7) d++;
    return (t & ~(TY_PTR_MASK | TY_ARRAY)) | (d << TY_PTR_SHIFT);
}

unsigned int ty_deref(unsigned int t) P1_FAST
{
    unsigned int d = ty_ptr_depth(t);
    if (d == 0) return t & ~(TY_ARRAY | TY_FAR);
    d--;
    if (d == 0) t &= ~TY_FAR;
    return (t & ~(TY_PTR_MASK | TY_ARRAY)) | (d << TY_PTR_SHIFT);
}

unsigned int ty_is_unsigned(unsigned int t) P1_FAST
{
    if (ty_ptr_depth(t) > 0) return 1;
    return (t & TY_UNSIGNED) != 0;
}

unsigned int ty_is_char(unsigned int t) P1_FAST
{
    unsigned int b = t & TY_BASE_MASK;
    return ty_ptr_depth(t) == 0 && (b == TY_CHAR || b == TY_BOOL);
}

unsigned int ty_is_long(unsigned int t) P1_FAST
{
    return ty_ptr_depth(t) == 0 && (t & TY_BASE_MASK) == TY_LONG;
}

unsigned int ty_is_float(unsigned int t) P1_FAST
{
    return ty_ptr_depth(t) == 0 && (t & TY_BASE_MASK) == TY_FLOAT;
}

unsigned int ty_is_far_ptr(unsigned int t) P1_FAST
{
    return (t & TY_FAR) != 0 && ty_ptr_depth(t) > 0;
}

unsigned int ty_is_32(unsigned int t) P1_FAST
{
    unsigned int b;
    if (t & TY_PTR_MASK) return (t & TY_FAR) != 0;
    b = t & TY_BASE_MASK;
    return b == TY_LONG || b == TY_FLOAT;
}

unsigned int ty_is_struct(unsigned int t) P1_FAST
{
    return ty_ptr_depth(t) == 0 && (t & TY_BASE_MASK) == TY_STRUCT;
}

unsigned int ty_struct_tag(unsigned int t) P1_FAST
{
    return (t & TY_TAG_MASK) >> TY_TAG_SHIFT;
}

unsigned int ty_make_struct(unsigned int tag) P1_FAST
{
    return TY_STRUCT | ((tag << TY_TAG_SHIFT) & TY_TAG_MASK);
}

unsigned int ty_size(unsigned int t) P1_FAST
{
    unsigned int base;
    if (ty_ptr_depth(t) > 0) return (t & TY_FAR) ? 4 : 2;
    base = t & TY_BASE_MASK;
    if (base == TY_CHAR || base == TY_BOOL) return 1;
    if (base == TY_VOID) return 0;
    if (base == TY_LONG || base == TY_FLOAT) return 4;
    if (base == TY_STRUCT) {
        return struct_size(ty_struct_tag(t));
    }
    return 2;
}

unsigned int ty_elem_size(unsigned int t) P1_FAST
{
    if (ty_ptr_depth(t) == 0) return 1;
    return ty_size(ty_deref(t));
}

unsigned int ty_arr_bytes(unsigned int t, unsigned int d1, unsigned int d2)
             P1_CALLEE
{
    return d1 * (d2 ? d2 : 1) * ty_elem_size(t);
}

void ir_test_jp(unsigned int t, unsigned char cc, unsigned int lbl) P1_CALLEE
{
    unsigned char mode = ty_is_float(t) ? 2 : (unsigned char)ty_is_32(t);
    ir_emit_u8(IR_TEST, mode);
    ir_emit_u8_u16(IR_JP, cc, lbl);
}

unsigned char ty_to_ir(unsigned int t) P1_FAST
{
    unsigned int base;
    if (ty_ptr_depth(t) > 0) return (t & TY_FAR) ? IR_T_U32 : IR_T_U16;
    base = t & TY_BASE_MASK;
    if (base == TY_VOID) return IR_T_VOID;
    if (base == TY_BOOL) return IR_T_BOOL;
    if (base == TY_CHAR) return ty_is_unsigned(t) ? IR_T_U8 : IR_T_S8;
    if (base == TY_LONG) return ty_is_unsigned(t) ? IR_T_U32 : IR_T_S32;
    if (base == TY_FLOAT) return IR_T_F32;
    if (base == TY_FUNCPTR) return IR_T_U16;
    return ty_is_unsigned(t) ? IR_T_U16 : IR_T_S16;
}

unsigned int new_label(void)
{
    return ++g_next_label;
}

/* Streaming string literal emitter (deduplication performed in SEZAS) */
void str_pool_reset(void)
{
    s_str_count = 0;
    s_last_sid = -1;
}

static int emit_str_lit(const char *buf, unsigned int len) P1_CALLEE
{
    unsigned int id = s_str_count++;
    ir_raw_u8(IR_STR_DEF);
    ir_raw_u16(id);
    ir_raw_u16(len);
    if (len > 0) ir_raw_bytes((const unsigned char *)buf, len);
    return (int)id;
}

int parse_string_lit(unsigned int *out_len) P1_FAST
{
    unsigned int total = 0, j;

    if (g_no_emit) {
        while (g_tok == TOK_STR) {
            total += g_tok_slen;
            lex_next();
        }
        if (out_len) *out_len = total;
        return 0;
    }
    while (g_tok == TOK_STR) {
        for (j = 0; j < g_tok_slen; j++) {
            if (total + 1 < MAX_STR_CAT) {
                s_last_str[total++] = g_tok_str[j];
            } else {
                p1_err_msg("string literal too long");
                break;
            }
        }
        lex_next();
    }
    s_last_str[total] = 0;
    if (out_len) *out_len = total;
    s_last_sid = emit_str_lit(s_last_str, total);
    return s_last_sid;
}

int add_string_lit(const char *s) P1_FAST
{
    unsigned int n = 0;
    if (g_no_emit) return 0;
    while (s[n]) n++;
    return emit_str_lit(s, n);
}

/* LValue IR helpers */
void ir_narrow_type(unsigned int dst_t, unsigned int src_t) P1_CALLEE
{
    if (!ty_is_char(dst_t)) return;
    ir_emit_u8_u8(IR_NARROW, ty_to_ir(dst_t), ty_to_ir(src_t));
}

static unsigned char flt_conv_sub(unsigned int t, unsigned char base) P1_CALLEE
{
    if (ty_is_long(t)) base += 2;
    if (ty_is_unsigned(t)) base += 1;
    return base;
}

void ir_convert_val(unsigned int dst_t, unsigned int src_t) P1_CALLEE
{
    if (ty_is_float(dst_t)) {
        if (!ty_is_float(src_t)) {
            ir_emit_u8(IR_CONV_FLT, flt_conv_sub(src_t, 0));
        }
        return;
    }
    if (ty_is_float(src_t)) {
        if ((dst_t & TY_BASE_MASK) == TY_BOOL && ty_ptr_depth(dst_t) == 0) {
            ir_narrow_type(dst_t, src_t);
            return;
        }
        ir_emit_u8(IR_CONV_FLT, flt_conv_sub(dst_t, 4));
        if (!ty_is_long(dst_t)) ir_narrow_type(dst_t, TY_INT);
        return;
    }
    if ((ty_is_long(dst_t) || ty_is_far_ptr(dst_t)) && !ty_is_32(src_t)) {
        ir_emit_u8(IR_WIDEN32, (unsigned char)ty_is_unsigned(src_t));
    } else {
        ir_narrow_type(dst_t, src_t);
    }
}

void warn_implicit_conv(unsigned int dst_t, unsigned int src_t) P1_CALLEE
{
    unsigned int dp, sp;
    if (!g_warn_all || g_no_emit) return;
    dp = ty_ptr_depth(dst_t);
    sp = ty_ptr_depth(src_t);
    if (dp || sp) {
        if (dp && sp) {
            if ((dp == 1 && (dst_t & TY_BASE_MASK) == TY_VOID) ||
                (sp == 1 && (src_t & TY_BASE_MASK) == TY_VOID)) return;
            if ((dst_t & (TY_BASE_MASK | TY_PTR_MASK | TY_TAG_MASK)) !=
                (src_t & (TY_BASE_MASK | TY_PTR_MASK | TY_TAG_MASK))) {
                p1_warn_msg("incompatible pointer");
            }
        } else if (dp && !(g_expr_cflag & 1)) {
            p1_warn_msg("incompatible pointer");
        }
        return;
    }
    if ((dst_t & TY_BASE_MASK) == TY_BOOL) return;
    if ((ty_is_float(src_t) && !ty_is_float(dst_t)) ||
        (ty_is_long(src_t) && !ty_is_32(dst_t)) ||
        (ty_is_char(dst_t) && !ty_is_char(src_t) && !(g_expr_cflag & 2))) {
        p1_warn_msg("implicit narrowing");
    }
}

void ir_addr_lval(LVal *lv) P1_FAST
{
    if (!g_no_emit && lv->loc) lv->loc->lflags |= (LF_INIT | LF_READ);
    if (lv->kind == LV_GLOBAL) {
        ir_emit_str(IR_ADDR_GLOB, sym_name(lv->sym_idx));
    } else if (lv->kind == LV_LOCAL) {
        ir_emit_u16(IR_ADDR_LOC, (unsigned int)lv->offset);
    }
}

void ir_load_lval(LVal *lv) P1_FAST
{
    unsigned char ty = ty_to_ir(lv->type);
    if (!g_no_emit && lv->loc) {
        LocalSym *ls = lv->loc;
        ls->lflags |= LF_READ;
        if (g_warn_all && !(ls->lflags & LF_INIT)) {
            p1_warn_sym("uninit var", ls->name);
            ls->lflags |= LF_INIT;
        }
    }
    if (lv->bit_width > 0) {
        ir_emit_bf(IR_BF_LOAD, ty, lv->bit_off, lv->bit_width);
        return;
    }
    if (ty_is_struct(lv->type)) {
        ir_addr_lval(lv);
        return;
    }
    if (lv->kind == LV_GLOBAL) {
        ir_emit_u8_str(IR_LOAD_GLOB, ty, sym_name(lv->sym_idx));
    } else if (lv->kind == LV_LOCAL) {
        ir_emit_u8_u16(IR_LOAD_LOC, ty, (unsigned int)lv->offset);
    } else if (lv->kind == LV_INDIRECT) {
        ir_emit_u8(IR_LOAD_IND, ty);
    } else if (lv->kind == LV_FAR) {
        ir_emit_u8(IR_LOAD_FAR, ty);
    }
}

void ir_store_lval(LVal *lv) P1_FAST
{
    unsigned char ty = ty_to_ir(lv->type);
    if (!g_no_emit && lv->loc) lv->loc->lflags |= LF_INIT;
    if (lv->bit_width > 0) {
        ir_emit_bf(IR_BF_STORE, ty, lv->bit_off, lv->bit_width);
        return;
    }
    if (lv->kind == LV_GLOBAL) {
        ir_emit_u8_str(IR_STORE_GLOB, ty, sym_name(lv->sym_idx));
    } else if (lv->kind == LV_LOCAL) {
        ir_emit_u8_u16(IR_STORE_LOC, ty, (unsigned int)lv->offset);
    } else if (lv->kind == LV_INDIRECT) {
        ir_emit_u8(IR_STORE_IND, ty);
    } else if (lv->kind == LV_FAR) {
        ir_emit_u8(IR_STORE_FAR, ty);
    }
}

/* Type parsing */
int is_type_token(unsigned int tok) P1_FAST
{
    if ((tok >= TOK_FLOAT && tok <= TOK_TYPEDEF) ||
        (tok >= TOK_FASTCALL && tok <= TOK_FAR)) {
        return 1;
    }
    if (tok == TOK_IDENT && typedef_find(g_tok_str)) return 1;
    return 0;
}

unsigned int parse_base_type(unsigned char *out_sc, unsigned char *out_fn,
                             unsigned int *out_d1, unsigned int *out_d2)
             P1_CALLEE
{
    static const unsigned char btbl[] = {
        TOK_STATIC,   6, FN_STATIC,
        TOK_EXTERN,   6, FN_EXTERN,
        TOK_FASTCALL, 1, FN_FASTCALL,
        TOK_NAKED,    1, FN_NAKED,
        TOK_CALLEE,   1, FN_CALLEE,
        TOK_REGISTER, 5, SC_REG,
        TOK_INLINE,   0, 0,
        TOK_RESTRICT, 0, 0,
        TOK_UNSIGNED, 2, TY_UNSIGNED,
        TOK_CONST,    3, (unsigned char)(TY_CONST >> 8),
        TOK_VOLATILE, 3, (unsigned char)(TY_VOLATILE >> 8),
        TOK_FAR,      3, 0x80,
        TOK_BOOL,     4, TY_BOOL | TY_UNSIGNED,
        TOK_CHAR,     4, TY_CHAR,
        TOK_LONG,     4, TY_LONG,
        TOK_FLOAT,    4, TY_FLOAT,
        TOK_DOUBLE,   4, TY_FLOAT,
        TOK_VOID,     4, TY_VOID,
        0
    };
    unsigned int base = TY_INT, flags = 0, d1 = 0, d2 = 0;
    unsigned char seen_base = 0, sc = SC_NONE, fnf = 0;
    TypedefEnt *td;

    g_decl_banked = 0;
    for (;;) {
        const unsigned char *p = btbl;
        while (*p && *p != g_tok) p += 3;
        if (*p) {
            unsigned char k = p[1], v = p[2];
            if (k == 1) fnf |= v;
            else if (k == 2) flags |= v;
            else if (k == 3) flags |= ((unsigned int)v << 8);
            else if (k == 4) { base = v; seen_base = 1; }
            else if (k == 5) sc = v;
            else if (k == 6) { sc = SC_GLOBAL; fnf |= v; }
            lex_next();
            continue;
        }
        if (g_tok == TOK_BANKED) g_decl_banked = 1;
        else if (g_tok == TOK_SIGNED) flags &= ~TY_UNSIGNED;
        else if (g_tok == TOK_INT || g_tok == TOK_SHORT) {
            if (!seen_base) base = TY_INT;
            seen_base = 1;
        } else if (g_tok == TOK_STRUCT || g_tok == TOK_UNION) {
            int is_u = (g_tok == TOK_UNION);
            lex_next();
            base = parse_struct_or_union(is_u);
            seen_base = 1;
            continue;
        } else if (g_tok == TOK_ENUM) {
            lex_next();
            parse_enum_spec();
            base = TY_INT;
            seen_base = 1;
            continue;
        } else if (!seen_base && g_tok == TOK_IDENT &&
                   (td = typedef_find(g_tok_str)) != 0) {
            base = td->type;
            d1 = td->arr_len;
            d2 = td->arr_dim2;
            seen_base = 1;
        } else {
            break;
        }
        lex_next();
    }
    if (!seen_base) base = TY_INT;
    if (out_sc) *out_sc = sc;
    if (out_fn) *out_fn = fnf;
    if (out_d1) *out_d1 = d1;
    if (out_d2) *out_d2 = d2;
    return base | flags;
}

static unsigned int skip_ptr_quals(unsigned int t) P1_FAST
{
    while (g_tok == TOK_FAR || g_tok == TOK_CONST || g_tok == TOK_VOLATILE ||
           g_tok == TOK_RESTRICT) {
        if (g_tok == TOK_FAR) t |= TY_FAR;
        lex_next();
    }
    return t;
}

unsigned int parse_ptr_stars(unsigned int t, unsigned int *d1,
                             unsigned int *d2) P1_CALLEE
{
    t = skip_ptr_quals(t);
    while (lex_match(TOK_STAR)) {
        if ((t & TY_ARRAY) && d1 && *d1 > 0 && d2 && *d2 == 0) {
            t &= ~TY_ARRAY;
            *d2 = *d1;
            *d1 = 0;
        } else {
            t = ty_ptr_to(t);
            if (d1) *d1 = 0;
            if (d2) *d2 = 0;
        }
        t = skip_ptr_quals(t);
    }
    return t;
}

unsigned int parse_type_spec(unsigned char *out_sc, unsigned int *out_d1,
                             unsigned int *out_d2)
{
    unsigned int d1 = 0, d2 = 0;
    unsigned int bt = parse_base_type(out_sc, 0, &d1, &d2);
    bt = parse_ptr_stars(bt, &d1, &d2);
    if (out_d1) *out_d1 = d1;
    if (out_d2) *out_d2 = d2;
    return bt;
}

unsigned int parse_brack_const(void)
{
    unsigned int n = (g_tok != TOK_RBRACK)
                     ? (unsigned int)parse_const_expr() : 0;
    lex_expect(TOK_RBRACK);
    return n;
}

void skip_paren_params(void)
{
    int depth = 1;
    while (g_tok != TOK_EOF && depth > 0) {
        if (g_tok == TOK_LPAREN) depth++;
        else if (g_tok == TOK_RPAREN) depth--;
        lex_next();
    }
}

/* Parse abstract type-name for casts and sizeof(type-name) */
static unsigned int parse_abstract_type(unsigned int *out_sz) P1_FAST
{
    unsigned int d1 = 0, d2 = 0;
    unsigned int t = parse_type_spec(0, &d1, &d2);
    unsigned int sz;

    if (lex_match(TOK_LPAREN)) {
        if (lex_match(TOK_STAR)) {
            lex_expect(TOK_RPAREN);
            if (lex_match(TOK_LPAREN)) {
                skip_paren_params();
                t = TY_FUNCPTR;
                d1 = 0; d2 = 0;
            } else if (lex_match(TOK_LBRACK)) {
                d2 = parse_brack_const();
                t = ty_ptr_to(t);
                d1 = 0;
            }
        } else {
            lex_expect(TOK_RPAREN);
        }
    }
    while (lex_match(TOK_LBRACK)) {
        unsigned int n = parse_brack_const();
        if (d1 == 0) {
            t = ty_ptr_to(t) | TY_ARRAY;
            d1 = n;
        } else if (d2 == 0) {
            d2 = n;
        } else {
            d2 *= n;
        }
    }
    if ((t & TY_ARRAY) && d1 > 0) sz = ty_arr_bytes(t, d1, d2);
    else sz = ty_size(t);
    if (out_sz) *out_sz = sz;
    return t;
}

static unsigned int common_type(unsigned int a, unsigned int b) P1_CALLEE
{
    if (ty_is_struct(a)) return a;
    if (ty_ptr_depth(a) > 0) return a;
    if (ty_ptr_depth(b) > 0) return b;
    if (ty_is_float(a) || ty_is_float(b)) return TY_FLOAT;
    if (ty_is_long(a) || ty_is_long(b)) {
        return (ty_is_unsigned(a) || ty_is_unsigned(b)) ? TY_ULONG : TY_LONG;
    }
    return (ty_is_unsigned(a) || ty_is_unsigned(b)) ? TY_UINT : TY_INT;
}

static void push_val(unsigned int t) P1_FAST
{
    if (ty_is_32(t)) ir_push32();
    else ir_push16();
}

static void promote_binary_long(unsigned int lt, unsigned int rt)
{
    if (!ty_is_32(lt)) {
        ir_emit_u8(IR_PROM_STK32, (unsigned char)ty_is_unsigned(lt));
    }
    if (!ty_is_32(rt)) {
        ir_emit_u8(IR_WIDEN32, (unsigned char)ty_is_unsigned(rt));
    }
}

static void emit_far_scale(unsigned int it, unsigned int esz) P1_CALLEE
{
    if (!ty_is_32(it)) ir_widen32(ty_is_unsigned(it));
    if (esz > 1) {
        ir_push32();
        ir_c32_u16(esz);
        ir_binop(IR_BOP_MUL | (IR_T_U32 << 8));
    }
}

static void promote_binary_flt(unsigned int lt, unsigned int rt) P1_CALLEE
{
    if (!ty_is_float(rt)) ir_convert_val(TY_FLOAT, rt);
    if (!ty_is_float(lt)) ir_emit_u8(IR_CONV_FLT, flt_conv_sub(lt, 8));
}

static int printf_fmt_arg(const char *name) P1_FAST
{
    if (*name == 'v') name++;
    if (cz_b_strcmp(name, "printf") == 0) return 0;
    if (cz_b_strcmp(name, "fprintf") == 0 ||
        cz_b_strcmp(name, "sprintf") == 0) return 1;
    if (cz_b_strcmp(name, "snprintf") == 0) return 2;
    return -1;
}

#define PF_INT  1
#define PF_LONG 2
#define PF_FLT  3
#define PF_STR  4
#define PF_PTR  5

static unsigned char s_fexp[16];
static unsigned char s_need_ffmt = 0;

static const char *skip_fmt_num(const char *p, unsigned int *cnt) P1_CALLEE
{
    if (*p == '*') {
        if (*cnt < 16) s_fexp[*cnt] = PF_INT;
        (*cnt)++;
        return p + 1;
    }
    while (*p >= '0' && *p <= '9') p++;
    return p;
}

static unsigned int parse_printf_fmt(const char *p) P1_FAST
{
    static const char specs[] = "diuoxXcfFeEgGspn";
    unsigned int cnt = 0;
    char c;
    while ((c = *p++) != 0) {
        unsigned char is_l = 0, k = 0;
        const char *q;
        if (c != '%') continue;
        if (*p == '%') { p++; continue; }
        while (*p) {
            c = *p;
            if (c != '-' && c != '+' && c != ' ' && c != '0' && c != '#') {
                break;
            }
            p++;
        }
        p = skip_fmt_num(p, &cnt);
        if (*p == '.') p = skip_fmt_num(p + 1, &cnt);
        if (*p == 'l' || *p == 'L') { is_l = 1; p++; }
        else if (*p == 'h') p++;
        c = *p;
        if (!c) break;
        p++;
        for (q = specs; *q && *q != c; q++) {}
        if (*q) {
            unsigned int idx = (unsigned int)(q - specs);
            if (idx < 6) k = is_l ? PF_LONG : PF_INT;
            else if (idx == 6) k = PF_INT;
            else if (idx < 13) { s_need_ffmt = 1; k = PF_FLT; }
            else if (idx == 13) k = PF_STR;
            else k = PF_PTR;
            if (cnt < 16) s_fexp[cnt] = k;
            cnt++;
        }
    }
    return cnt;
}

static int pf_type_ok(unsigned char ek, unsigned int at)
{
    if (ek == PF_FLT) return ty_is_float(at) != 0;
    if (ek == PF_LONG) return ty_is_long(at) != 0;
    if (ek == PF_INT) return !ty_is_32(at) && ty_ptr_depth(at) == 0;
    if (ek == PF_STR) {
        return ty_ptr_depth(at) == 1 &&
               ((at & TY_BASE_MASK) == TY_CHAR ||
                (at & TY_BASE_MASK) == TY_VOID);
    }
    if (ek == PF_PTR) return ty_ptr_depth(at) > 0;
    return 1;
}

static void pf_check_arg(unsigned int vi, unsigned int fcnt, unsigned int at,
                         unsigned char *cf)
{
    if (!g_warn_all || g_no_emit) return;
    if (vi >= fcnt) {
        if (!(*cf & 0x20)) { p1_warn_msg("printf extra arg"); *cf |= 0x20; }
    } else if (vi < 16 && !pf_type_ok(s_fexp[vi], at)) {
        p1_warn_msg("printf format mismatch");
    }
}

static unsigned int parse_call(int sym_idx)
{
    unsigned int pbytes = 0, arg_idx = 0, fcnt = 0;
    unsigned int ret_t = TY_INT, a1 = 0, a2 = 0;
    unsigned char np = 0, cf = 0, is_bi = 0;
    int pf_idx = -1;

    if (sym_idx >= 0) {
        Sym *s = sym_load(sym_idx);
        const char *cn;
        ret_t = s->type;
        a1 = s->aux1;
        a2 = s->aux2;
        np = (unsigned char)(s->nparams & NP_MASK);
        is_bi = (unsigned char)(s->sclass == SC_BUILTIN);
        if (s->fn_flags & FN_FASTCALL) cf |= 0x01;
        if (s->fn_flags & FN_VARARG) cf |= 0x02;
        if ((s->fn_flags & FN_CALLEE) && !(cf & 0x02)) cf |= 0x04;
        cn = sym_name(sym_idx);
        pf_idx = printf_fmt_arg(cn);
        if (pf_idx >= 0 && cn[0] == 'v') cf |= 0x40;
    }

    if (ty_is_struct(ret_t)) {
        unsigned int rsz = ty_size(ret_t);
        if (rsz == 0) rsz = 1;
        if (!g_no_emit) {
            s_sret_cur += rsz;
            ir_emit_u16(IR_SRET_ADDR, s_sret_cur);
            ir_push16();
        }
        pbytes += 2;
    }

    lex_next();
    if (g_tok != TOK_RPAREN) {
        for (;;) {
            unsigned int at;
            int was_str = (pf_idx >= 0 && (int)arg_idx == pf_idx &&
                           g_tok == TOK_STR);
            if (was_str) s_last_sid = -1;
            at = parse_assign();
            if (was_str && s_last_sid >= 0) {
                s_need_ffmt = 0;
                fcnt = parse_printf_fmt(s_last_str);
                if (s_need_ffmt) cf |= 0x08;
                if (!(cf & 0x40)) cf |= 0x10;
            }
            if (pf_idx >= 0 && ty_is_float(at)) cf |= 0x08;
            if ((cf & 0x10) && (int)arg_idx > pf_idx) {
                pf_check_arg(arg_idx - (unsigned int)pf_idx - 1, fcnt, at,
                             &cf);
            }
            if (ty_is_struct(at)) {
                pbytes += push_struct_arg(at);
            } else if ((cf & 0x01) && arg_idx == 0) {
                /* 1-arg __fastcall passed in HL (16-bit) or DE:HL (32-bit) */
                if (a2 & 1U) ir_convert_val(TY_FLOAT, at);
                else if (a1 & 1U) ir_convert_val(TY_LONG, at);
                else if (ty_is_float(at)) ir_convert_val(TY_INT, at);
            } else {
                unsigned char is32 = 0;
                if (arg_idx < 16 && (a2 & (1U << arg_idx))) {
                    ir_convert_val(TY_FLOAT, at);
                    is32 = 1;
                } else if (arg_idx < 16 && (a1 & (1U << arg_idx))) {
                    ir_convert_val(TY_LONG, at);
                    is32 = 1;
                } else if (arg_idx < (unsigned int)np) {
                    if (ty_is_float(at)) ir_convert_val(TY_INT, at);
                } else if (ty_is_32(at)) {
                    is32 = 1;
                }
                if (is32) { ir_push32(); pbytes += 4; }
                else { ir_push16(); pbytes += 2; }
            }
            arg_idx++;
            if (!lex_match(TOK_COMMA)) break;
        }
    }
    lex_expect(TOK_RPAREN);

    if ((cf & 0x10) && g_warn_all && !g_no_emit &&
        arg_idx < (unsigned int)pf_idx + 1 + fcnt) {
        p1_warn_msg("printf too few args");
    }
    if (is_bi && sym_idx >= 0) ir_builtin_ref(sym_name(sym_idx));
    if (!g_no_emit && sym_idx >= 0) {
        unsigned char cfl = (unsigned char)(((cf & 0x02) ? IR_CF_VARARG : 0) |
                            (((cf & 0x04) && pbytes) ? IR_CF_CALLEE : 0) |
                            ((cf & 0x01) ? IR_CF_FASTCALL : 0));
        if (cf & 0x08) ir_emit_op(IR_FLT_FMT);
        ir_u8(IR_CALL);
        ir_str(sym_name(sym_idx));
        ir_u16((cf & 0x04) ? 0 : pbytes);
        ir_u8(ty_to_ir(ret_t));
        ir_u8(cfl);
    }
    g_expr_cflag = 0;
    return ret_t;
}

static unsigned int parse_indirect_call(void)
{
    unsigned int pbytes = 0;

    lex_next();
    if (g_tok != TOK_RPAREN) {
        for (;;) {
            unsigned int at = parse_assign();
            if (ty_is_struct(at)) {
                pbytes += push_struct_arg(at);
            } else {
                push_val(at);
                pbytes += ty_is_32(at) ? 4 : 2;
            }
            if (!lex_match(TOK_COMMA)) break;
        }
    }
    lex_expect(TOK_RPAREN);

    if (!g_no_emit) {
        ir_u8(IR_CALL_IND);
        ir_u16(pbytes);
        ir_u8(IR_T_S16);
    }
    g_expr_cflag = 0;
    return TY_INT;
}

static void lval_init(LVal *lv) P1_FAST
{
    unsigned char *p = (unsigned char *)lv;
    unsigned char n = (unsigned char)sizeof(LVal);
    while (n--) *p++ = 0;
    lv->type = TY_INT;
    lv->sym_idx = -1;
}

static void lval_from_local(LVal *lv, LocalSym *ls) P1_CALLEE
{
    if (ls->sclass == SC_STATIC_LOC) {
        lv->kind = LV_GLOBAL;
        lv->sym_idx = ls->offset;
    } else {
        lv->kind = LV_LOCAL;
        lv->offset = ls->offset;
    }
    lv->loc = ls;
    lv->type = ls->type;
    lv->arr_dim2 = ls->arr_dim2;
}

static unsigned int parse_primary(LVal *lv) P1_FAST
{
    lval_init(lv);
    g_expr_cflag = 0;

    if (g_tok == TOK_NUM) {
        unsigned int nt;
        if (g_tok_is_long) {
            nt = g_tok_is_unsigned ? TY_ULONG : TY_LONG;
            ir_emit_u32(IR_CONST32, (unsigned long)g_tok_val);
        } else {
            unsigned int u = (unsigned int)g_tok_val & 0xFFFF;
            if (u == 0) g_expr_cflag = 3;
            else if (u <= 255) g_expr_cflag = 2;
            nt = g_tok_is_unsigned ? TY_UINT : TY_INT;
            ir_c16(u);
        }
        lex_next();
        return nt;
    }

    if (g_tok == TOK_FNUM) {
        ir_emit_str(IR_CONST_F32, g_tok_str);
        lex_next();
        return TY_FLOAT;
    }

    if (g_tok == TOK_STR) {
        unsigned int slen = 0;
        int sid = parse_string_lit(&slen);
        ir_emit_u16(IR_STR_ADDR, (unsigned int)sid);
        lv->sizeof_ov = slen + 1;
        return ty_ptr_to(TY_CHAR);
    }

    if (g_tok == TOK_IDENT) {
        LocalSym *ls;
        int gsi, ev;
        Sym *gs;
        unsigned int al = 0, t0 = 0;

        cz_b_strcpy(s_prim_name, g_tok_str, MAX_IDENT);
        lex_next();

        if (g_tok == TOK_LPAREN) {
            ls = local_find(s_prim_name);
            if (ls && (ls->type & TY_BASE_MASK) == TY_FUNCPTR) {
                lval_from_local(lv, ls);
                goto do_ind_call;
            }
            gsi = sym_find_idx(s_prim_name);
            gs = (gsi >= 0) ? sym_load(gsi) : (Sym *)0;
            if (gs && gs->sclass == SC_GLOBAL &&
                (gs->type & TY_BASE_MASK) == TY_FUNCPTR) {
                lv->kind = LV_GLOBAL;
                lv->sym_idx = gsi;
                lv->type = gs->type;
            do_ind_call:
                ir_load_lval(lv);
                lv->kind = LV_NONE;
                ir_push16();
                return parse_indirect_call();
            }
            if (!gs && !g_no_emit) {
                p1_err_sym("undef fn", s_prim_name);
            } else if (!g_no_emit && gs && gs->sclass == SC_BUILTIN &&
                       !(gs->fn_flags & FN_DECLARED)) {
                if (g_c99_implicit == 2) {
                    p1_err_sym("implicit decl", s_prim_name);
                } else if (g_c99_implicit == 1) {
                    p1_warn_sym("implicit decl", s_prim_name);
                    gs->fn_flags |= FN_DECLARED;
                    sym_save(gsi);
                }
            }
            return parse_call(gsi);
        }

        if (g_cur_fn_name[0] && cz_b_strcmp(s_prim_name, "__func__") == 0) {
            int sid = add_string_lit(g_cur_fn_name);
            ir_emit_u16(IR_STR_ADDR, (unsigned int)sid);
            lv->sizeof_ov = cz_b_strlen(g_cur_fn_name) + 1;
            return ty_ptr_to(TY_CHAR) | TY_CONST;
        }

        if (enum_find(s_prim_name, &ev)) {
            ir_c16((unsigned int)ev & 0xFFFF);
            return TY_INT;
        }

        ls = local_find(s_prim_name);
        if (ls) {
            lval_from_local(lv, ls);
            if (ls->type & TY_ARRAY) {
                al = ls->arr_len;
                t0 = ls->type;
            do_arr_decay:
                lv->type = t0 & ~TY_ARRAY;
                ir_addr_lval(lv);
                lv->kind = LV_NONE;
                lv->sizeof_ov = ty_arr_bytes(t0, al, lv->arr_dim2);
                return lv->type;
            }
            return ls->type;
        }

        gsi = sym_find_idx(s_prim_name);
        if (gsi < 0) {
            if (!g_no_emit) p1_err_sym("undef", s_prim_name);
            ir_c16(0);
            return TY_INT;
        }
        gs = sym_load(gsi);
        if (gs->sclass == SC_FUNC || gs->sclass == SC_BUILTIN) {
            const char *gn = sym_name(gsi);
            if (gs->sclass == SC_BUILTIN) ir_builtin_ref(gn);
            ir_emit_str(IR_FN_ADDR, gn);
            return TY_FUNCPTR;
        }
        lv->kind = LV_GLOBAL;
        lv->sym_idx = gsi;
        lv->arr_dim2 = gs->aux2;
        if (gs->type & TY_ARRAY) {
            al = gs->aux1;
            t0 = gs->type;
            goto do_arr_decay;
        }
        lv->type = gs->type;
        return gs->type;
    }

    if (lex_match(TOK_LPAREN)) {
        unsigned int t = parse_expr();
        lex_expect(TOK_RPAREN);
        return t;
    }

    p1_err_msg("expr");
    lex_next();
    return TY_INT;
}

static void emit_incdec(LVal *lv, int is_inc, int is_post) P1_CALLEE
{
    unsigned int t = lv->type;
    unsigned char lk = lv->kind;
    unsigned int step = 1;
    lv->sizeof_ov = 0;
    if (lk == LV_NONE) { p1_err_msg("lval"); return; }
    if (ty_ptr_depth(t) > 0) {
        step = lv->arr_dim2 ? lv->arr_dim2 * ty_elem_size(t)
                            : ty_elem_size(t);
    }

    if (ty_is_32(t)) {
        if (lk == LV_INDIRECT) ir_push16();
        ir_load_lval(lv);
        if (is_post) ir_push32();
        ir_push32();
        ir_emit_u32(IR_CONST32, ty_is_float(t) ? 0x3F800000UL : 1UL);
        ir_emit_u8_u8(IR_BINOP, is_inc ? IR_BOP_ADD : IR_BOP_SUB,
                      ty_to_ir(t));
        if (lk == LV_INDIRECT && is_post) {
            ir_emit_op(IR_POST_IND32);
            ir_store_lval(lv);
            ir_emit_op(IR_POP32);
            ir_emit_u8(IR_POP_BC, 1);
            lv->kind = LV_NONE;
            return;
        }
        ir_store_lval(lv);
        if (is_post) ir_emit_op(IR_POP32);
        lv->kind = LV_NONE;
        return;
    }

    if (lk == LV_INDIRECT) {
        ir_push16();
        ir_load_lval(lv);
        if (is_post) ir_emit_op(IR_POST_IND16);
    } else {
        ir_load_lval(lv);
        if (is_post) ir_push16();
    }
    if (is_inc) ir_add_c(step);
    else ir_emit_u16(IR_SUB_CONST, step);
    if (lv->bit_width == 0) ir_narrow_type(t, t);
    ir_store_lval(lv);
    if (is_post) {
        ir_emit_op(IR_POP16_DE);
        ir_emit_op(IR_EX_DE_HL);
    }
    lv->kind = LV_NONE;
}

static unsigned int parse_member_access(unsigned int t, LVal *lv,
                                        int is_arrow) P1_CALLEE
{
    unsigned int tag;
    FieldDef *f;

    if (g_tok != TOK_IDENT) { p1_err_msg("member"); return TY_INT; }
    cz_b_strcpy(s_prim_name, g_tok_str, MAX_IDENT);
    lex_next();

    lv->sizeof_ov = 0;
    lv->arr_dim2 = 0;
    if (!g_no_emit && lv->loc) lv->loc->lflags |= LF_READ;
    if (is_arrow) {
        unsigned char was_far = (unsigned char)ty_is_far_ptr(t);
        if (lv->kind != LV_NONE) ir_load_lval(lv);
        t = ty_deref(t);
        lv->kind = was_far ? LV_FAR : LV_INDIRECT;
        lv->loc = 0;
    } else if (lv->kind == LV_GLOBAL) {
        ir_addr_lval(lv);
        lv->kind = LV_INDIRECT;
        lv->loc = 0;
    }

    if (!ty_is_struct(t)) { p1_err_msg("struct"); return TY_INT; }
    tag = ty_struct_tag(t);
    f = field_find(tag, s_prim_name);
    if (!f) { p1_err_sym("member", s_prim_name); return TY_INT; }

    if (lv->kind == LV_LOCAL) {
        lv->offset += (int)f->offset;
    } else if (lv->kind == LV_FAR) {
        if (f->offset > 0) {
            ir_push32();
            ir_c32_u16(f->offset);
            ir_binop(IR_BOP_ADD | (IR_T_U32 << 8));
        }
    } else {
        ir_add_c(f->offset);
        lv->kind = LV_INDIRECT;
    }
    {
        unsigned int ft = f->type;
        lv->type = ft;
        lv->bit_off = f->bit_off;
        lv->bit_width = f->bit_width;
        lv->arr_dim2 = f->arr_dim2;

        if (f->bit_width > 0) {
            if (lv->kind == LV_LOCAL) {
                ir_addr_lval(lv);
                lv->kind = LV_INDIRECT;
            }
            return ft;
        }
        if (f->arr_len > 0) {
            if (lv->kind != LV_INDIRECT) ir_addr_lval(lv);
            lv->kind = LV_NONE;
            lv->sizeof_ov = ty_arr_bytes(ft, f->arr_len, f->arr_dim2);
            return ft & ~TY_ARRAY;
        }
        return ft;
    }
}

static unsigned int parse_postfix_tail(unsigned int t, LVal *lv) P1_CALLEE
{
    for (;;) {
        if (lex_match(TOK_LBRACK)) {
            unsigned int row_d = lv->arr_dim2;
            if (lv->kind != LV_NONE) { ir_load_lval(lv); lv->kind = LV_NONE; }
            lv->bit_off = 0;
            lv->bit_width = 0;
            lv->arr_dim2 = 0;
            lv->sizeof_ov = 0;
            if (ty_is_far_ptr(t)) {
                unsigned int it;
                ir_push32();
                it = parse_expr();
                lex_expect(TOK_RBRACK);
                emit_far_scale(it, ty_elem_size(t));
                ir_binop(IR_BOP_ADD | (IR_T_U32 << 8));
                lv->kind = LV_FAR;
            do_idx_deref:
                t = ty_deref(t);
                lv->loc = 0;
                lv->type = t;
            } else {
                ir_push16();
                parse_expr();
                lex_expect(TOK_RBRACK);
                if (row_d > 0) {
                    unsigned int row_bytes = row_d * ty_elem_size(t);
                    ir_scale16(row_bytes);
                    ir_binop(IR_BOP_ADD | (IR_T_U16 << 8));
                    lv->kind = LV_NONE;
                    lv->sizeof_ov = row_bytes;
                } else {
                    ir_scale16(ty_elem_size(t));
                    ir_binop(IR_BOP_ADD | (IR_T_U16 << 8));
                    lv->kind = LV_INDIRECT;
                    goto do_idx_deref;
                }
            }
        } else if (lex_match(TOK_DOT)) {
            t = parse_member_access(t, lv, 0);
        } else if (lex_match(TOK_ARROW)) {
            t = parse_member_access(t, lv, 1);
        } else if (g_tok == TOK_LPAREN &&
                   (t & TY_BASE_MASK) == TY_FUNCPTR) {
            if (lv->kind != LV_NONE) { ir_load_lval(lv); lv->kind = LV_NONE; }
            lv->sizeof_ov = 0;
            ir_push16();
            t = parse_indirect_call();
        } else if (g_tok == TOK_INC || g_tok == TOK_DEC) {
            int is_inc = (g_tok == TOK_INC);
            lex_next();
            emit_incdec(lv, is_inc, 1);
        } else {
            break;
        }
    }
    return t;
}

static unsigned int parse_paren_expr(LVal *lv) P1_FAST
{
    unsigned int t = parse_unary(lv);
    if (g_tok == TOK_RPAREN) {
        lex_next();
        return parse_postfix_tail(t, lv);
    }
    lv->sizeof_ov = 0;
    if (is_assign_op(g_tok)) {
        t = parse_assign_op(t, lv);
    } else {
        if (lv->kind != LV_NONE) { ir_load_lval(lv); lv->kind = LV_NONE; }
        t = parse_binary_tail(t);
    }
    lv->kind = LV_NONE;
    while (lex_match(TOK_COMMA)) t = parse_assign();
    lex_expect(TOK_RPAREN);
    return parse_postfix_tail(t, lv);
}

unsigned int eval_sizeof(void)
{
    unsigned char saved_ne = g_no_emit;
    unsigned int sz = 2, t;
    LVal lv;

    g_no_emit = 1;
    lval_init(&lv);

    if (lex_match(TOK_LPAREN)) {
        if (is_type_token(g_tok)) {
            parse_abstract_type(&sz);
            lex_expect(TOK_RPAREN);
        } else {
            t = parse_paren_expr(&lv);
            sz = lv.sizeof_ov ? lv.sizeof_ov : ty_size(t);
        }
    } else {
        t = parse_unary(&lv);
        sz = lv.sizeof_ov ? lv.sizeof_ov : ty_size(t);
    }

    g_no_emit = saved_ne;
    return sz;
}

static unsigned int unary_rval(LVal *lv) P1_FAST
{
    unsigned int t = parse_unary(lv);
    if (lv->kind != LV_NONE) { ir_load_lval(lv); lv->kind = LV_NONE; }
    lv->sizeof_ov = 0;
    return t;
}

static unsigned int parse_unary(LVal *lv) P1_FAST
{
    unsigned int t;
    lval_init(lv);

    if (g_tok == TOK_LPAREN) {
        lex_next();
        if (is_type_token(g_tok)) {
            unsigned int dst_t = parse_abstract_type(0);
            lex_expect(TOK_RPAREN);
            t = unary_rval(lv);
            lv->arr_dim2 = 0;
            g_expr_cflag = 0;
            ir_convert_val(dst_t, t);
            return dst_t;
        }
        return parse_paren_expr(lv);
    }

    if (lex_match(TOK_PLUS)) return unary_rval(lv);
    if (g_tok == TOK_MINUS || g_tok == TOK_TILDE || g_tok == TOK_BANG) {
        unsigned char op = g_tok;
        unsigned char uop = (op == TOK_MINUS) ? IR_UOP_NEG
                            : ((op == TOK_TILDE) ? IR_UOP_NOT : IR_UOP_LNOT);
        lex_next();
        t = unary_rval(lv);
        g_expr_cflag = 0;
        ir_emit_u8_u8(IR_UNARY, uop, ty_to_ir(t));
        if (op == TOK_TILDE) return t;
        return (op == TOK_MINUS && ty_is_32(t)) ? t : TY_INT;
    }
    if (lex_match(TOK_STAR)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) ir_load_lval(lv);
        lv->sizeof_ov = 0;
        if ((t & TY_BASE_MASK) == TY_FUNCPTR) {
            lv->kind = LV_NONE;
            return TY_FUNCPTR;
        }
        if (lv->arr_dim2 > 0) {
            lv->sizeof_ov = lv->arr_dim2 * ty_elem_size(t);
            lv->arr_dim2 = 0;
            lv->kind = LV_NONE;
            return t;
        }
        {
            unsigned char was_far = (unsigned char)ty_is_far_ptr(t);
            t = ty_deref(t);
            lv->kind = was_far ? LV_FAR : LV_INDIRECT;
            lv->loc = 0;
            lv->type = t;
            return t;
        }
    }
    if (lex_match(TOK_AMP)) {
        t = parse_unary(lv);
        lv->sizeof_ov = 0;
        if (lv->bit_width > 0) {
            p1_err_msg("bitfield addr");
            return ty_ptr_to(t);
        }
        if ((t & TY_BASE_MASK) == TY_FUNCPTR && lv->kind == LV_NONE) {
            return TY_FUNCPTR;
        }
        if (lv->kind == LV_NONE) { p1_err_msg("lval"); return ty_ptr_to(t); }
        ir_addr_lval(lv);
        lv->kind = LV_NONE;
        return ty_ptr_to(t);
    }
    if (g_tok == TOK_INC || g_tok == TOK_DEC) {
        int is_inc = (g_tok == TOK_INC);
        lex_next();
        t = parse_unary(lv);
        emit_incdec(lv, is_inc, 0);
        return t;
    }
    if (lex_match(TOK_SIZEOF)) {
        ir_c16(eval_sizeof());
        return TY_UINT;
    }

    t = parse_primary(lv);
    return parse_postfix_tail(t, lv);
}

static unsigned int eval_unary(void)
{
    LVal lv;
    unsigned int t = parse_unary(&lv);
    if (lv.kind != LV_NONE) ir_load_lval(&lv);
    return t;
}

/* Unified precedence-climbing binary expression parser (prec 1..8) */
static unsigned char bin_op_info(unsigned char tok, unsigned char *out_bop)
                     P1_CALLEE
{
    static const unsigned char tbl[] = {
        TOK_PIPE, IR_BOP_OR, 1,
        TOK_CARET, IR_BOP_XOR, 2,
        TOK_AMP, IR_BOP_AND, 3,
        TOK_EQ, IR_BOP_EQ, 4,
        TOK_NE, IR_BOP_NE, 4,
        TOK_LT, IR_BOP_LT, 5,
        TOK_LE, IR_BOP_LE, 5,
        TOK_GT, IR_BOP_GT, 5,
        TOK_GE, IR_BOP_GE, 5,
        TOK_SHL, IR_BOP_SHL, 6,
        TOK_SHR, IR_BOP_SHR, 6,
        TOK_PLUS, IR_BOP_ADD, 7,
        TOK_MINUS, IR_BOP_SUB, 7,
        TOK_STAR, IR_BOP_MUL, 8,
        TOK_SLASH, IR_BOP_DIV, 8,
        TOK_PERCENT, IR_BOP_MOD, 8,
        0
    };
    const unsigned char *p = tbl;
    while (*p) {
        if (*p == tok) {
            if (out_bop) *out_bop = p[1];
            return p[2];
        }
        p += 3;
    }
    return 0;
}

static unsigned int parse_bin_prec(unsigned int lt, unsigned char min_p)
                    P1_CALLEE
{
    for (;;) {
        unsigned char bop = 0;
        unsigned char p = bin_op_info(g_tok, &bop);
        unsigned int rt, res_t;
        if (p < min_p) break;
        g_expr_cflag = 0;
        lex_next();
        push_val(lt);
        rt = parse_bin_prec(eval_unary(), (unsigned char)(p + 1));
        if (p == 6) {
            ir_emit_u8_u8(IR_BINOP, bop, ty_to_ir(lt));
            continue;
        }
        res_t = common_type(lt, rt);
        if (p == 7 && (ty_ptr_depth(lt) > 0 || ty_ptr_depth(rt) > 0)) {
            if (ty_is_far_ptr(lt)) {
                unsigned int esz = ty_elem_size(lt);
                if (ty_ptr_depth(rt) == 0) {
                    emit_far_scale(rt, esz);
                    ir_binop((unsigned int)bop | (IR_T_U32 << 8));
                } else {
                    ir_binop(IR_BOP_SUB | (IR_T_U32 << 8));
                    if (esz > 1) {
                        ir_push32();
                        ir_c32_u16(esz);
                        ir_binop(IR_BOP_DIV | (IR_T_S32 << 8));
                    }
                    lt = TY_LONG;
                }
                continue;
            }
            if (bop == IR_BOP_ADD) {
                if (ty_ptr_depth(lt) > 0) {
                    ir_scale16(ty_elem_size(lt));
                    ir_binop(IR_BOP_ADD | (IR_T_U16 << 8));
                } else {
                    ir_emit_op(IR_POP16_DE);
                    ir_emit_u8_u16(IR_SCALE16, 1, ty_elem_size(rt));
                    ir_emit_op(IR_EX_DE_HL);
                    ir_push16();
                    ir_emit_op(IR_EX_DE_HL);
                    ir_binop(IR_BOP_ADD | (IR_T_U16 << 8));
                    lt = rt;
                }
            } else {
                if (ty_ptr_depth(lt) > 0 && ty_ptr_depth(rt) == 0) {
                    ir_scale16(ty_elem_size(lt));
                }
                ir_binop(IR_BOP_SUB | (IR_T_U16 << 8));
                if (ty_ptr_depth(lt) > 0 && ty_ptr_depth(rt) > 0) {
                    ir_emit_u16(IR_PTR_DIFF, ty_elem_size(lt));
                    lt = TY_INT;
                }
            }
            continue;
        }
        if (ty_is_float(res_t)) promote_binary_flt(lt, rt);
        else if (ty_is_long(res_t) || ty_is_far_ptr(res_t)) {
            promote_binary_long(lt, rt);
        }
        if (p <= 5 && ty_is_char(lt) && ty_is_char(rt) &&
            ty_is_unsigned(lt) == ty_is_unsigned(rt)) {
            ir_emit_u8_u8(IR_BINOP, bop, ty_to_ir(lt));
        } else {
            ir_emit_u8_u8(IR_BINOP, bop, ty_to_ir(res_t));
        }
        lt = (p == 4 || p == 5) ? TY_INT : res_t;
    }
    return lt;
}

static unsigned int parse_logic_tail(unsigned int lt, unsigned char is_or)
                    P1_CALLEE
{
    unsigned char tk = is_or ? TOK_LOR : TOK_LAND;
    if (g_tok == tk) {
        unsigned int l_sc = new_label(), l_done = new_label();
        unsigned char cc = is_or ? IR_CC_NZ : IR_CC_Z;
        while (lex_match(tk)) {
            ir_test_jp(lt, cc, l_sc);
            lt = parse_bin_prec(eval_unary(), 1);
            if (is_or) lt = parse_logic_tail(lt, 0);
        }
        ir_test_jp(lt, cc, l_sc);
        ir_c16(is_or ? 0 : 1);
        ir_jmp(l_done);
        ir_lbl(l_sc);
        ir_c16(is_or ? 1 : 0);
        ir_lbl(l_done);
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_cond_tail(unsigned int lt) P1_FAST
{
    if (lex_match(TOK_QUEST)) {
        unsigned int l_else = new_label(), l_t1 = new_label();
        unsigned int t1, t2;
        ir_test_jp(lt, IR_CC_Z, l_else);
        t1 = parse_expr();
        lex_expect(TOK_COLON);
        ir_jmp(l_t1);
        ir_lbl(l_else);
        t2 = parse_binary_tail(eval_unary());
        {
            unsigned int res_t = common_type(t1, t2);
            if (ty_is_32(res_t)) {
                if (t2 != res_t) ir_convert_val(res_t, t2);
                if (t1 != res_t && (!ty_is_32(t1) || ty_is_float(res_t))) {
                    unsigned int l_done = new_label();
                    ir_jmp(l_done);
                    ir_lbl(l_t1);
                    ir_convert_val(res_t, t1);
                    ir_lbl(l_done);
                } else {
                    ir_lbl(l_t1);
                }
            } else {
                ir_lbl(l_t1);
            }
            return res_t;
        }
    }
    return lt;
}

static unsigned int parse_binary_tail(unsigned int lt) P1_FAST
{
    lt = parse_bin_prec(lt, 1);
    lt = parse_logic_tail(lt, 0);
    lt = parse_logic_tail(lt, 1);
    return parse_cond_tail(lt);
}

static int is_assign_op(unsigned char tok) P1_FAST
{
    return tok == TOK_ASSIGN || (tok >= TOK_PLUSEQ && tok <= TOK_SHREQ);
}

static unsigned char compound_to_bop(unsigned char op) P1_FAST
{
    static const unsigned char map[10] = {
        IR_BOP_ADD, IR_BOP_SUB, IR_BOP_MUL, IR_BOP_DIV, IR_BOP_MOD,
        IR_BOP_AND, IR_BOP_OR, IR_BOP_XOR, IR_BOP_SHL, IR_BOP_SHR
    };
    return map[op - TOK_PLUSEQ];
}

void parse_struct_copy(unsigned int dst_t) P1_FAST
{
    unsigned int sz = ty_size(dst_t & ~TY_ARRAY);
    unsigned int rt;
    ir_push16();
    rt = (dst_t & TY_ARRAY) ? parse_expr() : parse_assign();
    if (!ty_is_struct(rt) || ty_struct_tag(rt) != ty_struct_tag(dst_t)) {
        p1_err_msg("struct");
    }
    if (sz > 0) ir_emit_u16(IR_STRUCT_COPY, sz);
    else ir_emit_op(IR_POP16_DE);
}

static unsigned int parse_assign_op(unsigned int lt, LVal *lv) P1_CALLEE
{
    unsigned char op = g_tok;
    unsigned int rt, t;
    lex_next();
    if (lv->kind == LV_NONE) {
        p1_err_msg("lval");
        parse_assign();
        return lt;
    }
    t = lv->type;
    if (op == TOK_ASSIGN && ty_is_struct(t)) {
        if (lv->kind == LV_FAR) p1_err_msg("struct");
        else ir_addr_lval(lv);
        parse_struct_copy(t);
        lv->kind = LV_NONE;
        return t;
    }
    if (lv->kind == LV_INDIRECT) ir_push16();
    else if (lv->kind == LV_FAR) ir_push32();
    if (op == TOK_ASSIGN) {
        rt = parse_assign();
        if (lv->bit_width == 0) {
            warn_implicit_conv(t, rt);
            ir_convert_val(t, rt);
        }
    } else {
        unsigned char bop = compound_to_bop(op);
        ir_load_lval(lv);
        push_val(t);
        rt = parse_assign();
        if (ty_is_float(t) || ty_is_float(rt)) {
            promote_binary_flt(t, rt);
            ir_emit_u8_u8(IR_BINOP, bop, IR_T_F32);
            if (!ty_is_float(t) && lv->bit_width == 0) {
                ir_convert_val(t, TY_FLOAT);
            }
        } else {
            if (ty_is_far_ptr(t)) {
                emit_far_scale(rt, ty_elem_size(t));
            } else if (ty_is_long(t)) {
                if (op != TOK_SHLEQ && op != TOK_SHREQ && !ty_is_long(rt)) {
                    ir_widen32(ty_is_unsigned(rt));
                }
            } else if ((op == TOK_PLUSEQ || op == TOK_MINUSEQ) &&
                       ty_ptr_depth(t) > 0) {
                unsigned int step = lv->arr_dim2
                                    ? lv->arr_dim2 * ty_elem_size(t)
                                    : ty_elem_size(t);
                ir_scale16(step);
            }
            ir_emit_u8_u8(IR_BINOP, bop, ty_to_ir(t));
            if (lv->bit_width == 0) ir_narrow_type(t, rt);
        }
    }
    ir_store_lval(lv);
    lv->kind = LV_NONE;
    return t;
}

unsigned int parse_assign(void)
{
    unsigned int lt;
    s_expr_dep++;
    {
        LVal lv;
        lt = parse_unary(&lv);
        if (is_assign_op(g_tok)) {
            lt = parse_assign_op(lt, &lv);
        } else {
            if (lv.kind != LV_NONE) ir_load_lval(&lv);
            lt = parse_binary_tail(lt);
        }
    }
    if (--s_expr_dep == 0) s_sret_cur = 0;
    return lt;
}

unsigned int parse_expr(void)
{
    unsigned int t;
    s_expr_dep++;
    t = parse_assign();
    while (lex_match(TOK_COMMA)) t = parse_assign();
    if (--s_expr_dep == 0) s_sret_cur = 0;
    return t;
}

/* Full C89 constant expression evaluator (supports sizeof, casts, ?:, etc.) */
static long const_cond(void);

static long const_unary(void)
{
    long v;
    int ev;
    if (lex_match(TOK_MINUS)) return -const_unary();
    if (lex_match(TOK_PLUS))  return const_unary();
    if (lex_match(TOK_TILDE)) return ~const_unary();
    if (lex_match(TOK_BANG))  return !const_unary();
    if (lex_match(TOK_SIZEOF)) return (long)eval_sizeof();
    if (lex_match(TOK_LPAREN)) {
        if (is_type_token(g_tok)) {
            unsigned int dt = parse_abstract_type(0);
            lex_expect(TOK_RPAREN);
            v = const_unary();
            if (ty_is_char(dt)) {
                if ((dt & TY_BASE_MASK) == TY_BOOL) v = (v != 0);
                else if (ty_is_unsigned(dt)) v = (long)(v & 0xFFL);
                else v = (long)(signed char)(v & 0xFFL);
            } else if (!ty_is_long(dt)) {
                if (ty_is_unsigned(dt)) v = (long)(v & 0xFFFFL);
                else v = (long)(short)(v & 0xFFFFL);
            }
            return v;
        }
        v = const_cond();
        lex_expect(TOK_RPAREN);
        return v;
    }
    if (g_tok == TOK_NUM) { v = g_tok_val; lex_next(); return v; }
    if (g_tok == TOK_IDENT && enum_find(g_tok_str, &ev)) {
        lex_next();
        return (long)ev;
    }
    p1_err_msg("const");
    lex_next();
    return 0;
}

static unsigned char const_op_prec(unsigned char t) P1_FAST
{
    unsigned char p;
    if (t == TOK_LOR) return 1;
    if (t == TOK_LAND) return 2;
    p = bin_op_info(t, 0);
    return p ? (unsigned char)(p + 2) : 0;
}

static long const_prec(unsigned char min_p) P1_FAST
{
    long v = const_unary();
    for (;;) {
        unsigned char op = g_tok;
        unsigned char p = const_op_prec(op);
        long r;
        if (p < min_p) break;
        g_expr_cflag = 0;
        lex_next();
        r = const_prec((unsigned char)(p + 1));
        switch (op) {
        case TOK_STAR:    v *= r; break;
        case TOK_SLASH:   if (r != 0) v /= r; break;
        case TOK_PERCENT: if (r != 0) v %= r; break;
        case TOK_PLUS:    v += r; break;
        case TOK_MINUS:   v -= r; break;
        case TOK_SHL:     v <<= (int)r; break;
        case TOK_SHR:     v >>= (int)r; break;
        case TOK_LT:      v = (v < r); break;
        case TOK_LE:      v = (v <= r); break;
        case TOK_GT:      v = (v > r); break;
        case TOK_GE:      v = (v >= r); break;
        case TOK_EQ:      v = (v == r); break;
        case TOK_NE:      v = (v != r); break;
        case TOK_AMP:     v &= r; break;
        case TOK_CARET:   v ^= r; break;
        case TOK_PIPE:    v |= r; break;
        case TOK_LAND:    v = (v && r); break;
        case TOK_LOR:     v = (v || r); break;
        default:          break;
        }
    }
    return v;
}

static long const_cond(void)
{
    long c = const_prec(1);
    if (lex_match(TOK_QUEST)) {
        long t1 = const_cond();
        long t2;
        lex_expect(TOK_COLON);
        t2 = const_cond();
        return c ? t1 : t2;
    }
    return c;
}

long parse_const_expr(void)
{
    return const_cond();
}
