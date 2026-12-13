/*
 * czp1_stmt.c - Symbols, Aggregates, Bitfields, Initializers & Statements
 * Pass 1 front-end for SEZP1 emitting compact streaming binary IR.
 */

#define CZ_NO_FILE_IO
#define P1_NEED_DATA_IR
#define P1_NEED_PARSE
#define P1_NEED_STMT
#define P1_NEED_MAIN
#include "cz80_p1.h"

Sym          g_syms[MAX_SYMS];
unsigned int g_sym_count = 0;
LocalSym     g_locals[MAX_LOCALS];
unsigned int g_local_count = 0;
int          g_local_bytes = 0;
unsigned int g_cur_ret_type = TY_INT;
unsigned int g_cur_ret_lbl = 0;
unsigned char g_cur_fn_flags = 0;
const char   *g_cur_fn_name = 0;

StructDef    g_structs[MAX_STRUCTS];
unsigned int g_struct_count = 0;
FieldDef     g_fields[MAX_FIELDS];
unsigned int g_field_count = 0;
EnumVal      g_enums[MAX_ENUMS];
unsigned int g_enum_count = 0;
TypedefEnt   g_typedefs[MAX_TYPEDEFS];
unsigned int g_typedef_count = 0;

static GotoLbl       s_gotos[MAX_GOTOS];
static unsigned int  s_goto_count = 0;
static unsigned int  s_loop_brk[MAX_LOOP_DEPTH];
static unsigned int  s_loop_cnt[MAX_LOOP_DEPTH];
static unsigned char s_loop_is_sw[MAX_LOOP_DEPTH];
static int           s_loop_lbytes[MAX_LOOP_DEPTH];
static unsigned char s_loop_sp = 0;

/* Overlay switch case table and function-header parameter arrays */
static int           s_sw_buf[MAX_CASES * 2];
static const char   *s_pnames[MAX_PARAMS];
#define s_case_vals  s_sw_buf
#define s_case_lbls  ((unsigned int *)(s_sw_buf + MAX_CASES))
#define s_ptypes     ((unsigned int *)s_sw_buf)
#define s_pdim2      ((unsigned int *)(s_sw_buf + MAX_PARAMS))
#define s_psizes     ((unsigned int *)(s_sw_buf + MAX_PARAMS * 2))
#define s_pregs      ((unsigned char *)(s_sw_buf + MAX_PARAMS * 3))
static unsigned int  s_case_count = 0;
static unsigned int  s_def_lbl = 0;
static unsigned char s_in_switch = 0;
static unsigned char s_fn_has_ret = 0;
static unsigned int  s_static_seq = 0;

static char          s_npool[NAME_POOL_SZ];
static unsigned int  s_npool_used = 1;
static char          s_lnpool[LNAME_POOL_SZ];
static unsigned int  s_lnpool_used = 1;
static char          s_decl_name[MAX_IDENT];
static char          s_aux_name[MAX_IDENT];

static void parse_stmt(void);

void name_pool_reset(void)
{
    s_npool[0] = 0;
    s_npool_used = 1;
    s_lnpool[0] = 0;
    s_lnpool_used = 1;
}

static const char *pool_intern(char *pool, unsigned int *used,
                               unsigned int lim, const char *s) P1_CALLEE
{
    unsigned int pos = 1, len = 0;
    char *dst;

    if (!s || !s[0]) return &pool[0];
    while (pos < *used) {
        const char *e = &pool[pos];
        if (cz_b_strcmp(e, s) == 0) return e;
        while (pool[pos]) pos++;
        pos++;
    }
    while (s[len] && len + 1 < MAX_STR_LIT) len++;
    if (*used + len + 1 > lim) {
        p1_err_msg("npool full");
        return &pool[0];
    }
    dst = &pool[*used];
    for (pos = 0; pos < len; pos++) dst[pos] = s[pos];
    dst[len] = 0;
    *used += len + 1;
    return dst;
}

const char *name_intern(const char *s) P1_FAST
{
    return pool_intern(s_npool, &s_npool_used, NAME_POOL_SZ, s);
}

static const char *lname_intern(const char *s) P1_FAST
{
    return pool_intern(s_lnpool, &s_lnpool_used, LNAME_POOL_SZ, s);
}

/* Symbol & tag lookup tables */
Sym *sym_find(const char *name) P1_FAST
{
    Sym *s = g_syms;
    unsigned int i = g_sym_count;
    while (i--) {
        if (cz_b_strcmp(s->name, name) == 0) return s;
        s++;
    }
    return 0;
}

Sym *sym_add(const char *name, unsigned int type, unsigned char sc) P1_CALLEE
{
    Sym *s = sym_find(name);
    if (s) {
        s->type = type;
        if (sc != SC_NONE && !(s->sclass == SC_BUILTIN && sc == SC_FUNC)) {
            s->sclass = sc;
        }
        return s;
    }
    if (g_sym_count >= MAX_SYMS) {
        p1_err_msg("sym full");
        return &g_syms[0];
    }
    s = &g_syms[g_sym_count++];
    s->name = (sc == SC_BUILTIN) ? name : name_intern(name);
    s->type = type;
    s->sclass = sc;
    s->nparams = 0;
    s->fn_flags = 0;
    s->aux1 = 0;
    s->aux2 = 0;
    return s;
}

LocalSym *local_find(const char *name) P1_FAST
{
    unsigned int i = g_local_count;
    LocalSym *ls = g_locals + i;
    while (i--) {
        ls--;
        if (cz_b_strcmp(ls->name, name) == 0) return ls;
    }
    return 0;
}

LocalSym *local_add(const char *name, unsigned int type, unsigned char sc,
                    int off, unsigned int arr_len, unsigned int arr_dim2)
          P1_CALLEE
{
    LocalSym *ls;
    if (g_local_count >= MAX_LOCALS) {
        p1_err_msg("loc full");
        return &g_locals[0];
    }
    ls = &g_locals[g_local_count++];
    ls->name = lname_intern(name);
    ls->type = type;
    ls->sclass = sc;
    ls->lflags = (sc == SC_PARAM) ? (LF_INIT | LF_PARAM)
                 : ((sc == SC_STATIC_LOC || (type & TY_ARRAY) ||
                     ty_is_struct(type)) ? LF_INIT : 0);
    ls->offset = off;
    ls->arr_len = arr_len;
    ls->arr_dim2 = arr_dim2;
    return ls;
}

int enum_find(const char *name, int *out_val)
{
    unsigned int i = g_enum_count;
    EnumVal *e = g_enums;
    while (i--) {
        if (cz_b_strcmp(e->name, name) == 0) {
            if (out_val) *out_val = e->val;
            return 1;
        }
        e++;
    }
    return 0;
}

TypedefEnt *typedef_find(const char *name) P1_FAST
{
    unsigned int i = g_typedef_count;
    TypedefEnt *td = g_typedefs;
    while (i--) {
        if (cz_b_strcmp(td->name, name) == 0) return td;
        td++;
    }
    return 0;
}

static void typedef_add(const char *name, unsigned int type,
                        unsigned int d1, unsigned int d2)
{
    TypedefEnt *td = typedef_find(name);
    if (!td) {
        if (g_typedef_count >= MAX_TYPEDEFS) { p1_err_msg("td full"); return; }
        td = &g_typedefs[g_typedef_count++];
        td->name = name_intern(name);
    }
    td->type = type;
    td->arr_len = d1;
    td->arr_dim2 = d2;
    if (ty_is_struct(type)) g_structs[ty_struct_tag(type)].is_union |= 2;
}

static FieldDef *next_fld(FieldDef *f, unsigned int tag) P1_CALLEE
{
    FieldDef *end = g_fields + g_field_count;
    while (f < end) {
        if (f->owner == (unsigned char)tag) return f;
        f++;
    }
    return 0;
}

FieldDef *field_find(unsigned int tag, const char *name)
{
    FieldDef *f = g_fields;
    while ((f = next_fld(f, tag)) != 0) {
        if (cz_b_strcmp(f->name, name) == 0) return f;
        f++;
    }
    return 0;
}

/* Unified C89 declarator parser: pointers, (*fn)(...), (*p)[N], a[R][C] */
static void parse_declarator(unsigned int base_t, unsigned int td_d1,
                             unsigned int td_d2, char *out_name,
                             unsigned int *out_t, unsigned int *out_d1,
                             unsigned int *out_d2, int allow_anon) P1_CALLEE
{
    unsigned int t = base_t;
    unsigned int d1 = td_d1, d2 = td_d2;
    unsigned char has_arr = ((t & TY_ARRAY) != 0);
    unsigned char is_fnptr_arr = 0;

    out_name[0] = 0;
    t = parse_ptr_stars(t, &d1, &d2);
    has_arr = ((t & TY_ARRAY) != 0);

    if (g_tok == TOK_LPAREN) {
        lex_next();
        if (lex_match(TOK_STAR)) {
            if (g_tok == TOK_IDENT) {
                cz_b_strcpy(out_name, g_tok_str, MAX_IDENT);
                lex_next();
            }
            if (lex_match(TOK_LBRACK)) {
                d1 = (g_tok != TOK_RBRACK)
                     ? (unsigned int)parse_const_expr() : 0;
                lex_expect(TOK_RBRACK);
                is_fnptr_arr = 1;
            }
            lex_expect(TOK_RPAREN);
            if (lex_match(TOK_LPAREN)) {
                int depth = 1;
                while (g_tok != TOK_EOF && depth > 0) {
                    if (g_tok == TOK_LPAREN) depth++;
                    else if (g_tok == TOK_RPAREN) depth--;
                    lex_next();
                }
                if (is_fnptr_arr) {
                    t = ty_ptr_to(TY_FUNCPTR) | TY_ARRAY;
                    has_arr = 1;
                } else {
                    t = TY_FUNCPTR;
                    d1 = 0; d2 = 0; has_arr = 0;
                }
            } else if (lex_match(TOK_LBRACK)) {
                d2 = (g_tok != TOK_RBRACK)
                     ? (unsigned int)parse_const_expr() : 0;
                lex_expect(TOK_RBRACK);
                t = ty_ptr_to(t);
                d1 = 0; has_arr = 0;
            }
        } else {
            if (g_tok == TOK_IDENT) {
                cz_b_strcpy(out_name, g_tok_str, MAX_IDENT);
                lex_next();
            }
            lex_expect(TOK_RPAREN);
        }
    } else if (g_tok == TOK_IDENT) {
        cz_b_strcpy(out_name, g_tok_str, MAX_IDENT);
        lex_next();
    } else if (!allow_anon) {
        p1_err_msg("decl");
    }

    while (lex_match(TOK_LBRACK)) {
        unsigned int n = (g_tok != TOK_RBRACK)
                         ? (unsigned int)parse_const_expr() : 0;
        lex_expect(TOK_RBRACK);
        if (!has_arr) {
            t = ty_ptr_to(t) | TY_ARRAY;
            d1 = n;
            d2 = 0;
            has_arr = 1;
        } else if (td_d1 > 0 && d2 == 0) {
            d2 = d1;
            d1 = n;
            td_d1 = 0;
        } else if (d2 == 0) {
            d2 = n;
        } else {
            d2 *= n;
        }
    }

    *out_t = t;
    *out_d1 = d1;
    *out_d2 = d2;
}

static void parse_typedef_decl(void)
{
    unsigned int td_d1 = 0, td_d2 = 0;
    unsigned int bt = parse_base_type(0, 0, &td_d1, &td_d2);

    if (lex_match(TOK_SEMI)) return;
    for (;;) {
        unsigned int t, d1, d2;
        parse_declarator(bt, td_d1, td_d2, s_aux_name, &t, &d1, &d2, 0);
        if (s_aux_name[0]) typedef_add(s_aux_name, t, d1, d2);
        if (!lex_match(TOK_COMMA)) break;
    }
    lex_expect(TOK_SEMI);
}

static FieldDef *add_field(unsigned int tag, const char *fn,
                           unsigned int ft, unsigned int off) P1_CALLEE
{
    FieldDef *f;
    if (g_field_count >= MAX_FIELDS) { p1_err_msg("fld full"); return 0; }
    f = &g_fields[g_field_count++];
    f->name = fn;
    f->type = ft;
    f->offset = off;
    f->arr_len = 0; f->arr_dim2 = 0;
    f->bit_off = 0; f->bit_width = 0;
    f->owner = (unsigned char)tag;
    return f;
}

unsigned int parse_struct_or_union(int is_union) P1_FAST
{
    const char *tn = name_intern("");
    int tag = -1;
    StructDef *sd;
    unsigned int cur_off = 0, max_sz = 0;
    unsigned char bf_active = 0, bf_bit = 0, bf_unit_sz = 0;
    unsigned int bf_unit_off = 0;

    if (g_tok == TOK_IDENT) {
        unsigned int si;
        tn = name_intern(g_tok_str);
        lex_next();
        for (si = 0, sd = g_structs; si < g_struct_count; si++, sd++) {
            if (cz_b_strcmp(sd->name, tn) == 0) {
                tag = (int)si;
                break;
            }
        }
    }

    if (tag < 0) {
        if (g_struct_count >= MAX_STRUCTS) {
            p1_err_msg("st full");
            return ty_make_struct(0);
        }
        tag = (int)g_struct_count++;
        sd = &g_structs[tag];
        sd->name = tn;
        sd->is_union = (unsigned char)is_union;
        sd->size = 0;
    }
    if (g_tok != TOK_LBRACE) return ty_make_struct((unsigned int)tag);

    sd = &g_structs[tag];

    lex_next();
    while (g_tok != TOK_RBRACE && g_tok != TOK_EOF) {
        unsigned int bd1 = 0, bd2 = 0;
        unsigned int bt = parse_base_type(0, 0, &bd1, &bd2);
        for (;;) {
            unsigned int ft, alen, adim2, fsz;
            const char *fn;

            parse_declarator(bt, bd1, bd2, s_aux_name, &ft, &alen, &adim2, 1);
            fn = s_aux_name[0] ? name_intern(s_aux_name) : "";

            if (lex_match(TOK_COLON)) {
                unsigned int bw = (unsigned int)parse_const_expr();
                unsigned char usz = ty_is_char(ft) ? 1 : 2;
                unsigned char ubits = (unsigned char)(usz * 8);
                unsigned int boff_u = 0;
                unsigned char bbit_u = 0;
                if (bw == 0) {
                    bf_active = 0; bf_bit = 0;
                } else {
                    if (is_union) {
                        if (usz > max_sz) max_sz = usz;
                    } else {
                        if (!bf_active || bf_unit_sz != usz ||
                            (unsigned int)bf_bit + bw > ubits) {
                            bf_unit_off = cur_off;
                            bf_unit_sz = usz;
                            bf_bit = 0;
                            bf_active = 1;
                            cur_off += usz;
                        }
                        boff_u = bf_unit_off;
                        bbit_u = bf_bit;
                        bf_bit = (unsigned char)(bf_bit + bw);
                    }
                    if (fn[0]) {
                        FieldDef *f = add_field((unsigned int)tag, fn, ft,
                                                boff_u);
                        if (f) {
                            f->bit_off = bbit_u;
                            f->bit_width = (unsigned char)bw;
                        }
                    }
                }
                if (!lex_match(TOK_COMMA)) break;
                continue;
            }

            bf_active = 0; bf_bit = 0;
            fsz = 0;
            if (!fn[0]) {
                if (!ty_is_struct(ft) || (ft & TY_ARRAY)) {
                    p1_err_msg("field");
                    break;
                }
                {
                    unsigned int itag = ty_struct_tag(ft);
                    StructDef *in = &g_structs[itag];
                    if (!in->name[0] && !(in->is_union & 2)) {
                        unsigned int boff = is_union ? 0 : cur_off;
                        FieldDef *pf = g_fields;
                        while ((pf = next_fld(pf, itag)) != 0) {
                            pf->owner = (unsigned char)tag;
                            pf->offset += boff;
                            pf++;
                        }
                        fsz = in->size;
                        if (itag + 1 == g_struct_count) g_struct_count--;
                    }
                }
            } else {
                FieldDef *f = add_field((unsigned int)tag, fn, ft,
                                        is_union ? 0 : cur_off);
                fsz = (ft & TY_ARRAY) ? ty_arr_bytes(ft, alen, adim2)
                                      : ty_size(ft);
                if (f) {
                    f->arr_len = alen;
                    f->arr_dim2 = adim2;
                }
            }
            if (is_union) { if (fsz > max_sz) max_sz = fsz; }
            else cur_off += fsz;
            if (!fn[0] || !lex_match(TOK_COMMA)) break;
        }
        lex_expect(TOK_SEMI);
    }
    lex_expect(TOK_RBRACE);
    sd->size = is_union ? max_sz : cur_off;
    return ty_make_struct((unsigned int)tag);
}

void parse_enum_spec(void)
{
    int next_val = 0;
    if (g_tok == TOK_IDENT) lex_next();
    if (!lex_match(TOK_LBRACE)) return;
    while (g_tok != TOK_RBRACE && g_tok != TOK_EOF) {
        const char *en;
        if (g_tok != TOK_IDENT) { p1_err_msg("enum"); break; }
        en = name_intern(g_tok_str);
        lex_next();
        if (lex_match(TOK_ASSIGN)) next_val = (int)parse_const_expr();
        if (g_enum_count < MAX_ENUMS) {
            g_enums[g_enum_count].name = en;
            g_enums[g_enum_count++].val = next_val;
        } else {
            p1_err_msg("en full");
        }
        next_val++;
        if (!lex_match(TOK_COMMA)) break;
    }
    lex_expect(TOK_RBRACE);
}

static unsigned int goto_find_or_add(const char *name) P1_FAST
{
    unsigned int i;
    for (i = 0; i < s_goto_count; i++) {
        if (cz_b_strcmp(s_gotos[i].name, name) == 0) return s_gotos[i].lbl_id;
    }
    if (s_goto_count >= MAX_GOTOS) { p1_err_msg("gt full"); return 0; }
    s_gotos[s_goto_count].name = lname_intern(name);
    s_gotos[s_goto_count].lbl_id = new_label();
    return s_gotos[s_goto_count++].lbl_id;
}

void register_builtins(void)
{
    static const char bn[] =
        "putchar\0puts\0getchar\0bdos\0inp\0outp\0print_int\0"
        "print_uint\0print_hex\0print_long\0print_ulong\0";
    static const unsigned char bt[] = {
        TY_INT, TY_INT, TY_INT, TY_INT, TY_UINT, TY_VOID,
        TY_VOID, TY_VOID, TY_VOID, TY_VOID, TY_VOID
    };
    static const unsigned char np[] = {
        1, 1, 0, 2, 1, 2, 1, 1, 1, 1, 1
    };
    const char *p = bn;
    unsigned int i = 0;
    s_static_seq = 0;
    while (*p) {
        Sym *s = sym_add(p, bt[i], SC_BUILTIN);
        s->nparams = np[i];
        if (i >= 9) s->aux1 = 1;
        while (*p++) { }
        i++;
    }
}

/* Streaming .DATA initializer parsers (globals & local statics) */
static void emit_scalar_bytes(unsigned int t, long v) P1_CALLEE
{
    unsigned char b[4];
    if (ty_is_32(t)) {
        unsigned long uv = (unsigned long)v;
        b[0] = (unsigned char)(uv & 0xFFUL);
        b[1] = (unsigned char)((uv >> 8) & 0xFFUL);
        b[2] = (unsigned char)((uv >> 16) & 0xFFUL);
        b[3] = (unsigned char)((uv >> 24) & 0xFFUL);
        ir_data_bytes(b, 4);
    } else if (ty_is_char(t)) {
        unsigned char c = (unsigned char)(v & 0xFFL);
        if ((t & TY_BASE_MASK) == TY_BOOL) c = (v != 0) ? 1 : 0;
        b[0] = c;
        ir_data_bytes(b, 1);
    } else {
        unsigned int u = (unsigned int)(v & 0xFFFFL);
        b[0] = (unsigned char)(u & 0xFFU);
        b[1] = (unsigned char)((u >> 8) & 0xFFU);
        ir_data_bytes(b, 2);
    }
}

static int parse_addr_init(unsigned int *out_off, const char **out_name,
                           unsigned char *out_kind) P1_CALLEE
{
    LocalSym *ls;
    Sym *gs;
    unsigned int esz = 1, off = 0, t = TY_INT;

    if (g_tok != TOK_IDENT) return 0;
    ls = local_find(g_tok_str);
    if (ls && ls->sclass == SC_STATIC_LOC) {
        gs = &g_syms[ls->offset];
    } else {
        gs = sym_find(g_tok_str);
    }
    if (!gs) return 0;

    lex_next();
    if (gs->sclass == SC_FUNC || gs->sclass == SC_BUILTIN) {
        if (gs->sclass == SC_BUILTIN) ir_builtin_ref(gs->name);
        *out_kind = IR_DSYM_FUNC;
        *out_off = 0;
        *out_name = gs->name;
        return 1;
    }
    *out_kind = IR_DSYM_GLOB;
    *out_name = gs->name;
    t = gs->type;
    if (t & TY_ARRAY) {
        esz = gs->aux2 ? gs->aux2 * ty_elem_size(t)
                       : ty_elem_size(t);
    } else {
        esz = ty_size(t);
    }
    if (lex_match(TOK_LBRACK)) {
        unsigned int idx = (unsigned int)parse_const_expr();
        lex_expect(TOK_RBRACK);
        off += idx * esz;
        if (gs->aux2 > 0 && lex_match(TOK_LBRACK)) {
            unsigned int j = (unsigned int)parse_const_expr();
            lex_expect(TOK_RBRACK);
            off += j * ty_elem_size(t);
        }
    }
    if (lex_match(TOK_PLUS)) {
        off += (unsigned int)parse_const_expr() * ty_elem_size(t);
    }
    *out_off = off;
    return 1;
}

static void parse_init_scalar(unsigned int t) P1_FAST
{
    if (g_tok == TOK_STR) {
        int sid = parse_string_lit(0);
        ir_data_sym(IR_DSYM_STR, (unsigned int)sid, "");
        return;
    }
    if (lex_match(TOK_AMP)) {
        unsigned int off = 0;
        unsigned char kind = IR_DSYM_GLOB;
        const char *nm = "";
        if (parse_addr_init(&off, &nm, &kind)) {
            ir_data_sym(kind, off, nm);
            return;
        }
        p1_err_msg("init addr");
        emit_scalar_bytes(t, 0);
        return;
    }
    if (g_tok == TOK_IDENT) {
        LocalSym *ls = local_find(g_tok_str);
        Sym *gs = (ls && ls->sclass == SC_STATIC_LOC)
                  ? &g_syms[ls->offset] : sym_find(g_tok_str);
        if (gs && (gs->sclass == SC_FUNC || gs->sclass == SC_BUILTIN ||
                   (gs->type & TY_ARRAY))) {
            unsigned int off = 0;
            unsigned char kind = IR_DSYM_GLOB;
            const char *nm = "";
            if (parse_addr_init(&off, &nm, &kind)) {
                ir_data_sym(kind, off, nm);
                return;
            }
        }
    }
    if (ty_is_float(t)) {
        int neg = 0;
        if (lex_match(TOK_MINUS)) neg = 1;
        else lex_match(TOK_PLUS);
        if (g_tok == TOK_FNUM) {
            ir_raw_u8(IR_DATA_F32);
            ir_raw_u8(neg);
            ir_raw_str(g_tok_str);
            lex_next();
            return;
        }
        {
            long iv = parse_const_expr();
            if (neg) iv = -iv;
            ir_raw_u8(IR_DATA_I2F);
            ir_raw_u16((unsigned int)((unsigned long)iv & 0xFFFFUL));
            ir_raw_u16((unsigned int)(((unsigned long)iv >> 16) & 0xFFFFUL));
            return;
        }
    }
    emit_scalar_bytes(t, parse_const_expr());
}

static void store_local_scalar(int off, unsigned int t) P1_CALLEE
{
    unsigned int rt = parse_assign();
    ir_convert_val(t, rt);
    ir_emit_u8_u16(IR_STORE_LOC, ty_to_ir(t), (unsigned int)off);
}

static unsigned int parse_init_array(unsigned int elem_t, unsigned int dim1,
                                     unsigned int dim2, int allow_unbraced,
                                     int is_loc, int base_off) P1_CALLEE;

static void parse_init_struct(unsigned int tag, int braced, int is_loc,
                              int base_off) P1_CALLEE
{
    StructDef *sd;
    FieldDef *f = next_fld(g_fields, tag);
    unsigned int cur_off = 0;
    unsigned char is_u;

    if (tag >= g_struct_count) {
        if (braced) lex_expect(TOK_RBRACE);
        return;
    }
    sd = &g_structs[tag];
    is_u = (unsigned char)(sd->is_union & 1);

    while (f) {
        int foff;
        unsigned int ft;
        if (!is_u && f->offset < cur_off) {
            f = next_fld(f + 1, tag);
            continue;
        }
        if (braced && g_tok == TOK_RBRACE) break;
        foff = base_off + (int)f->offset;
        ft = f->type;
        if (!is_loc && f->offset > cur_off) {
            ir_data_zero(f->offset - cur_off);
            cur_off = f->offset;
        }

        if (f->bit_width > 0) {
            if (is_loc) {
                ir_emit_u16(IR_ADDR_LOC, (unsigned int)foff);
                ir_emit_op(IR_PUSH16);
                parse_assign();
                ir_emit_bf(IR_BF_STORE, ty_to_ir(ft), f->bit_off,
                           f->bit_width);
                goto next_field;
            }
            {
                unsigned int uoff = f->offset;
                unsigned char usz = ty_is_char(ft) ? 1 : 2;
                unsigned int accum = 0;
                unsigned char b[2];
                while (f && f->bit_width && f->offset == uoff) {
                    unsigned int mask;
                    long v;
                    if (braced && g_tok == TOK_RBRACE) {
                        f = next_fld(f + 1, tag);
                        continue;
                    }
                    v = parse_const_expr();
                    mask = (f->bit_width >= 16) ? 0xFFFFU
                                                : ((1U << f->bit_width) - 1U);
                    accum |= (((unsigned int)v & mask) << f->bit_off);
                    f = next_fld(f + 1, tag);
                    if (is_u) break;
                    if (f && !(braced && g_tok == TOK_RBRACE)) {
                        if (!lex_match(TOK_COMMA)) break;
                    }
                }
                b[0] = (unsigned char)(accum & 0xFFU);
                b[1] = (unsigned char)((accum >> 8) & 0xFFU);
                ir_data_bytes(b, usz);
                cur_off += usz;
                if (is_u) break;
                continue;
            }
        }

        if (ft & TY_ARRAY) {
            parse_init_array(ty_deref(ft), f->arr_len, f->arr_dim2, 1,
                             is_loc, foff);
            cur_off += ty_arr_bytes(ft, f->arr_len, f->arr_dim2);
        } else if (ty_is_struct(ft)) {
            parse_init_struct(ty_struct_tag(ft), lex_match(TOK_LBRACE),
                              is_loc, foff);
            cur_off += ty_size(ft);
        } else {
            if (is_loc) store_local_scalar(foff, ft);
            else parse_init_scalar(ft);
            cur_off += ty_size(ft);
        }
    next_field:
        f = next_fld(f + 1, tag);
        if (is_u) break;
        if (!f) {
            if (braced) lex_match(TOK_COMMA);
            break;
        }
        if (!lex_match(TOK_COMMA)) break;
    }

    if (!is_loc && cur_off < sd->size) ir_data_zero(sd->size - cur_off);
    if (braced) {
        lex_match(TOK_COMMA);
        lex_expect(TOK_RBRACE);
    }
}

static unsigned int parse_init_char_str(unsigned int dim1, int braced,
                                        int is_loc, int base_off) P1_CALLEE
{
    unsigned int emitted = 0, j;
    unsigned char nul = 0;

    while (g_tok == TOK_STR) {
        unsigned int n = g_tok_slen;
        if (dim1 > 0 && emitted + n > dim1) {
            n = (emitted < dim1) ? (dim1 - emitted) : 0;
        }
        if (is_loc) {
            for (j = 0; j < n; j++) {
                ir_c16((unsigned char)g_tok_str[j]);
                ir_emit_u8_u16(IR_STORE_LOC, IR_T_U8,
                               (unsigned int)(base_off + (int)(emitted + j)));
            }
        } else if (n > 0) {
            ir_data_bytes((const unsigned char *)g_tok_str, n);
        }
        emitted += n;
        lex_next();
    }
    if (braced) {
        lex_match(TOK_COMMA);
        lex_expect(TOK_RBRACE);
    }
    if (is_loc) return dim1 ? dim1 : emitted + 1;
    if (dim1 == 0) {
        ir_data_bytes(&nul, 1);
        return emitted + 1;
    }
    if (emitted < dim1) ir_data_zero(dim1 - emitted);
    return dim1;
}

static unsigned int parse_init_array(unsigned int elem_t, unsigned int dim1,
                                     unsigned int dim2, int allow_unbraced,
                                     int is_loc, int base_off) P1_CALLEE
{
    int braced = 0;
    unsigned int count = 0;
    unsigned int row_bytes;

    if (dim2 == 0 && ty_is_char(elem_t)) {
        if (g_tok == TOK_STR) {
            return parse_init_char_str(dim1, 0, is_loc, base_off);
        }
        if (g_tok == TOK_LBRACE) {
            lex_next();
            if (g_tok == TOK_STR) {
                return parse_init_char_str(dim1, 1, is_loc, base_off);
            }
            braced = 1;
        } else if (!allow_unbraced) {
            p1_err_msg("init");
            return dim1 ? dim1 : 1;
        }
    } else {
        if (lex_match(TOK_LBRACE)) braced = 1;
        else if (!allow_unbraced) {
            p1_err_msg("init");
            return dim1 ? dim1 : 1;
        }
    }

    row_bytes = (dim2 ? dim2 : 1) * ty_size(elem_t);
    for (;;) {
        int eoff = base_off + (int)(count * row_bytes);
        if (braced && g_tok == TOK_RBRACE) break;
        if (dim1 > 0 && count >= dim1) break;
        if (dim2 > 0) {
            parse_init_array(elem_t, dim2, 0, 1, is_loc, eoff);
        } else if (ty_is_struct(elem_t)) {
            parse_init_struct(ty_struct_tag(elem_t), lex_match(TOK_LBRACE),
                              is_loc, eoff);
        } else {
            if (is_loc) store_local_scalar(eoff, elem_t);
            else parse_init_scalar(elem_t);
        }
        count++;
        if (dim1 > 0 && count >= dim1) {
            if (braced) lex_match(TOK_COMMA);
            break;
        }
        if (!lex_match(TOK_COMMA)) break;
    }
    if (braced) lex_expect(TOK_RBRACE);

    if (dim1 == 0) dim1 = count ? count : 1;
    if (!is_loc && count < dim1) ir_data_zero((dim1 - count) * row_bytes);
    return dim1;
}

static void parse_static_init(Sym *s) P1_FAST
{
    if (!lex_match(TOK_ASSIGN)) return;

    s->fn_flags |= FN_DEFINED | FN_HAS_INIT | SYM_DATA_EMIT;
    ir_data_begin(s->name);
    if (s->type & TY_ARRAY) {
        s->aux1 = parse_init_array(ty_deref(s->type), s->aux1,
                                   s->aux2, 0, 0, 0);
    } else if (ty_is_struct(s->type)) {
        parse_init_struct(ty_struct_tag(s->type), lex_match(TOK_LBRACE), 0, 0);
    } else {
        parse_init_scalar(s->type);
    }
    ir_data_end();
}

static void make_static_local_name(char *dst, const char *name)
{
    static const char hx[] = "0123456789ABCDEF";
    unsigned int id = s_static_seq++;
    dst[0] = 'S';
    dst[1] = hx[(id >> 8) & 15];
    dst[2] = hx[(id >> 4) & 15];
    dst[3] = hx[id & 15];
    dst[4] = '_';
    cz_b_strcpy(dst + 5, name, MAX_IDENT - 5);
}

static unsigned int s_dbg_line = 0;

static void emit_dbg_line(void)
{
    if (!g_debug_info || g_no_emit) return;
    if (g_tok_line != s_dbg_line) {
        s_dbg_line = g_tok_line;
        ir_emit_u16(IR_DBG_LINE, g_tok_line);
    }
}

static void emit_dbg_var(const char *nm, unsigned int ty, int off) P1_CALLEE
{
    if (!g_debug_info || g_no_emit || !nm[0]) return;
    ir_u8(IR_DBG_VAR);
    ir_str(nm);
    ir_u8(ty_to_ir(ty));
    ir_u16((unsigned int)off);
}

static void parse_local_decl(void)
{
    unsigned int base_t, td_d1 = 0, td_d2 = 0, t, d1, d2, bytes;
    unsigned char sc, fnf;

    if (lex_match(TOK_TYPEDEF)) {
        parse_typedef_decl();
        return;
    }

    base_t = parse_base_type(&sc, &fnf, &td_d1, &td_d2);
    if (lex_match(TOK_SEMI)) return;

    for (;;) {
        parse_declarator(base_t, td_d1, td_d2, s_decl_name, &t, &d1, &d2, 0);
        if (!s_decl_name[0]) break;

        if (fnf & FN_STATIC) {
            Sym *gs;
            make_static_local_name(s_aux_name, s_decl_name);
            gs = sym_add(s_aux_name, t, SC_GLOBAL);
            gs->fn_flags |= FN_STATIC | FN_DEFINED;
            gs->aux1 = d1;
            gs->aux2 = d2;
            parse_static_init(gs);
            local_add(s_decl_name, gs->type, SC_STATIC_LOC, (int)(gs - g_syms),
                      gs->aux1, gs->aux2);
            if (!lex_match(TOK_COMMA)) break;
            continue;
        }

        if ((t & TY_ARRAY) || ty_is_struct(t)) {
            int is_arr = ((t & TY_ARRAY) != 0);
            int has_init = lex_match(TOK_ASSIGN);
            int loff;
            if (is_arr) {
                if (d1 == 0 && has_init && d2 == 0 &&
                    ty_is_char(ty_deref(t)) && g_tok == TOK_STR) {
                    d1 = g_tok_slen + 1;
                }
                bytes = ty_arr_bytes(t, d1, d2);
            } else {
                bytes = ty_size(t);
                d1 = 0; d2 = 0;
            }
            if (bytes == 0) bytes = 1;
            g_local_bytes += (int)bytes;
            loff = -g_local_bytes;
            local_add(s_decl_name, t, SC_LOCAL, loff, d1, d2);
            ir_adj_sp(-(int)bytes);
            if (has_init) {
                if (!is_arr && !lex_match(TOK_LBRACE)) {
                    ir_emit_u16(IR_ADDR_LOC, (unsigned int)loff);
                    parse_struct_copy(t);
                } else {
                    ir_e16(IR_ZERO_LOC, (unsigned int)loff);
                    ir_u16(bytes);
                    if (is_arr) {
                        parse_init_array(ty_deref(t), d1, d2, 0, 1, loff);
                    } else {
                        parse_init_struct(ty_struct_tag(t), 1, 1, loff);
                    }
                }
            }
        } else {
            LocalSym *ls;
            unsigned char is32 = (unsigned char)ty_is_32(t);
            unsigned char dlf = (sc == SC_REG) ? IR_DL_REG : 0;
            g_local_bytes += is32 ? 4 : 2;
            ls = local_add(s_decl_name, t, SC_LOCAL, -g_local_bytes, 0, d2);
            if (lex_match(TOK_ASSIGN)) {
                unsigned int rt;
                emit_dbg_line();
                rt = parse_assign();
                warn_implicit_conv(t, rt);
                ir_convert_val(t, rt);
                ls->lflags |= LF_INIT;
                dlf |= IR_DL_INIT;
            }
            if (!g_no_emit) {
                ir_u8(IR_DECL_LOC);
                ir_u8(dlf);
                ir_u8(ty_to_ir(t));
                ir_u16((unsigned int)(-g_local_bytes));
                emit_dbg_var(s_decl_name, t, -g_local_bytes);
            }
        }
        if (!lex_match(TOK_COMMA)) break;
    }
    lex_expect(TOK_SEMI);
}

static void warn_unused_locals(unsigned int from) P1_FAST
{
    LocalSym *ls = g_locals + from;
    unsigned int i;
    if (!g_warn_all) return;
    for (i = from; i < g_local_count; i++, ls++) {
        if (!(ls->lflags & LF_READ) && ls->name[0]) {
            p1_warn_sym((ls->lflags & LF_PARAM) ? "unused param"
                                                : "unused var", ls->name);
        }
    }
}

static void leave_scope(unsigned int saved_lc, int saved_lb) P1_CALLEE
{
    warn_unused_locals(saved_lc);
    if (g_local_bytes > saved_lb) {
        ir_adj_sp(g_local_bytes - saved_lb);
        g_local_bytes = saved_lb;
    }
    g_local_count = saved_lc;
}

static void parse_block(int is_func_body) P1_FAST
{
    unsigned int saved_lc = g_local_count;
    int saved_lb = g_local_bytes;

    lex_expect(TOK_LBRACE);
    while (g_tok != TOK_RBRACE && g_tok != TOK_EOF) {
        if (is_type_token(g_tok)) parse_local_decl();
        else parse_stmt();
    }

    if (is_func_body) {
        warn_unused_locals(0);
        if (g_warn_all && !s_fn_has_ret && !(g_cur_fn_flags & FN_NAKED) &&
            ty_to_ir(g_cur_ret_type) != IR_T_VOID &&
            cz_b_strcmp(g_cur_fn_name, "main") != 0) {
            p1_warn_sym("missing return", g_cur_fn_name);
        }
        g_local_count = saved_lc;
    } else {
        warn_unused_locals(saved_lc);
        g_local_count = saved_lc;
    }
    lex_expect(TOK_RBRACE);
    if (!is_func_body) leave_scope(saved_lc, saved_lb);
}

static void push_loop(unsigned int brk, unsigned int cnt, unsigned char sw)
            P1_CALLEE
{
    if (s_loop_sp < MAX_LOOP_DEPTH) {
        s_loop_brk[s_loop_sp] = brk;
        s_loop_cnt[s_loop_sp] = cnt;
        s_loop_is_sw[s_loop_sp] = sw;
        s_loop_lbytes[s_loop_sp] = g_local_bytes;
        s_loop_sp++;
    }
}

static void parse_switch_stmt(void)
{
    unsigned int l_disp = new_label();
    unsigned int l_end = new_label();
    unsigned int saved_cnt = s_case_count;
    unsigned int saved_def = s_def_lbl;
    unsigned char saved_in = s_in_switch;
    unsigned int i, ncases;

    lex_expect(TOK_LPAREN);
    parse_expr();
    lex_expect(TOK_RPAREN);
    ir_jmp(l_disp);

    s_def_lbl = 0; s_in_switch = 1;
    push_loop(l_end, 0, 1);
    parse_stmt();
    if (s_loop_sp > 0) s_loop_sp--;
    ir_jmp(l_end);

    ir_lbl(l_disp);
    ncases = s_case_count - saved_cnt;
    if (!g_no_emit) {
        ir_u8(IR_SWITCH);
        ir_u16(s_def_lbl);
        ir_u16(l_end);
        ir_u16(ncases);
        for (i = saved_cnt; i < s_case_count; i++) {
            ir_u16((unsigned int)s_case_vals[i]);
            ir_u16(s_case_lbls[i]);
        }
    }
    ir_lbl(l_end);

    s_case_count = saved_cnt; s_def_lbl = saved_def; s_in_switch = saved_in;
}

static void parse_for_stmt(void)
{
    unsigned int l_cond = new_label(), l_step = new_label();
    unsigned int l_body = new_label(), l_end = new_label();
    unsigned int saved_lc = g_local_count;
    int saved_lb = g_local_bytes;

    lex_expect(TOK_LPAREN);
    if (is_type_token(g_tok)) {
        parse_local_decl();
    } else {
        if (g_tok != TOK_SEMI) parse_expr();
        lex_expect(TOK_SEMI);
    }
    ir_lbl(l_cond);
    if (g_tok != TOK_SEMI) ir_test_jp(parse_expr(), IR_CC_Z, l_end);
    lex_expect(TOK_SEMI);
    ir_jmp(l_body);
    ir_lbl(l_step);
    if (g_tok != TOK_RPAREN) parse_expr();
    lex_expect(TOK_RPAREN);
    ir_jmp(l_cond);
    ir_lbl(l_body);
    push_loop(l_end, l_step, 0);
    parse_stmt();
    if (s_loop_sp > 0) s_loop_sp--;
    ir_jmp(l_step);
    ir_lbl(l_end);
    leave_scope(saved_lc, saved_lb);
}

static void parse_stmt(void)
{
    if (g_tok == TOK_LBRACE) { parse_block(0); return; }
    if (lex_match(TOK_SEMI)) return;
    if (g_tok != TOK_CASE && g_tok != TOK_DEFAULT) emit_dbg_line();

    if (lex_match(TOK_CASE)) {
        int cv = (int)parse_const_expr();
        lex_expect(TOK_COLON);
        if (!s_in_switch) p1_err_msg("case");
        else if (s_case_count < MAX_CASES) {
            unsigned int lbl = new_label();
            s_case_vals[s_case_count] = cv;
            s_case_lbls[s_case_count++] = lbl;
            ir_lbl(lbl);
        }
        return;
    }
    if (lex_match(TOK_DEFAULT)) {
        lex_expect(TOK_COLON);
        if (!s_in_switch) p1_err_msg("default");
        else { s_def_lbl = new_label(); ir_lbl(s_def_lbl); }
        return;
    }
    if (lex_match(TOK_SWITCH)) { parse_switch_stmt(); return; }
    if (lex_match(TOK_GOTO)) {
        if (g_tok == TOK_IDENT) {
            unsigned int lbl = goto_find_or_add(g_tok_str);
            lex_next();
            ir_jmp(lbl);
        } else {
            p1_err_msg("goto");
        }
        lex_expect(TOK_SEMI);
        return;
    }
    if (lex_match(TOK_IF)) {
        unsigned int l_end = 0, l_else, ct;
        for (;;) {
            l_else = new_label();
            lex_expect(TOK_LPAREN); ct = parse_expr(); lex_expect(TOK_RPAREN);
            ir_test_jp(ct, IR_CC_Z, l_else);
            parse_stmt();
            if (!lex_match(TOK_ELSE)) {
                ir_lbl(l_else);
                break;
            }
            if (!l_end) l_end = new_label();
            ir_jmp(l_end);
            ir_lbl(l_else);
            if (!lex_match(TOK_IF)) {
                parse_stmt();
                break;
            }
            emit_dbg_line();
        }
        if (l_end) ir_lbl(l_end);
        return;
    }
    if (lex_match(TOK_WHILE)) {
        unsigned int l_top = new_label(), l_end = new_label(), ct;
        lex_expect(TOK_LPAREN);
        ir_lbl(l_top);
        ct = parse_expr();
        lex_expect(TOK_RPAREN);
        ir_test_jp(ct, IR_CC_Z, l_end);
        push_loop(l_end, l_top, 0);
        parse_stmt();
        if (s_loop_sp > 0) s_loop_sp--;
        ir_jmp(l_top);
        ir_lbl(l_end);
        return;
    }
    if (lex_match(TOK_DO)) {
        unsigned int l_top = new_label(), l_cnt = new_label();
        unsigned int l_end = new_label(), ct;
        ir_lbl(l_top);
        push_loop(l_end, l_cnt, 0);
        parse_stmt();
        if (s_loop_sp > 0) s_loop_sp--;
        ir_lbl(l_cnt);
        lex_expect(TOK_WHILE); lex_expect(TOK_LPAREN);
        ct = parse_expr();
        lex_expect(TOK_RPAREN); lex_expect(TOK_SEMI);
        ir_test_jp(ct, IR_CC_NZ, l_top);
        ir_lbl(l_end);
        return;
    }
    if (lex_match(TOK_FOR)) { parse_for_stmt(); return; }
    if (g_tok == TOK_BREAK || g_tok == TOK_CONTINUE) {
        int is_brk = (g_tok == TOK_BREAK);
        int idx = (int)s_loop_sp - 1;
        lex_next();
        lex_expect(TOK_SEMI);
        if (!is_brk) while (idx >= 0 && s_loop_is_sw[idx]) idx--;
        if (idx < 0) p1_err_msg(is_brk ? "break" : "cont");
        else {
            int d = g_local_bytes - s_loop_lbytes[idx];
            if (d > 0) ir_emit_u16(IR_ADJ_SP, (unsigned int)d);
            ir_jmp(is_brk ? s_loop_brk[idx] : s_loop_cnt[idx]);
        }
        return;
    }
    if (lex_match(TOK_RETURN)) {
        s_fn_has_ret = 1;
        if (g_tok != TOK_SEMI) {
            if (ty_is_struct(g_cur_ret_type)) {
                ir_emit_u8_u16(IR_LOAD_LOC, IR_T_U16,
                               (unsigned int)g_locals[0].offset);
                parse_struct_copy(g_cur_ret_type | TY_ARRAY);
            } else {
                unsigned int rt = parse_expr();
                warn_implicit_conv(g_cur_ret_type, rt);
                ir_convert_val(g_cur_ret_type, rt);
            }
        }
        lex_expect(TOK_SEMI);
        ir_jmp(g_cur_ret_lbl);
        return;
    }
    if (g_tok == TOK_IDENT) {
        cz_b_strcpy(s_aux_name, g_tok_str, MAX_IDENT);
        lex_next();
        if (lex_match(TOK_COLON)) {
            ir_lbl(goto_find_or_add(s_aux_name));
            ir_emit_u16(IR_SYNC_SP, (unsigned int)(-g_local_bytes));
            return;
        }
        lex_unget(TOK_IDENT, s_aux_name, 0);
    }

    parse_expr();
    lex_expect(TOK_SEMI);
}

static void parse_one_param(unsigned int *np, unsigned int bt,
                            unsigned int td_d1, unsigned int td_d2)
{
    unsigned int pt, d1, d2;
    if (*np >= MAX_PARAMS) return;
    parse_declarator(bt, td_d1, td_d2, s_aux_name, &pt, &d1, &d2, 1);
    if (pt & TY_ARRAY) pt &= ~TY_ARRAY;
    s_ptypes[*np] = pt;
    s_pdim2[*np] = d2;
    s_pnames[*np] = lname_intern(s_aux_name);
    (*np)++;
}

static void parse_func_def(Sym *fn, unsigned char fn_flags)
{
    unsigned int np = 0, i, total_pbytes = 0, cum = 0;
    unsigned int lmask = 0, fmask = 0, bit = 1;
    unsigned char is_main, ir_fnf, ff, rir;
    unsigned char is_bnk = g_decl_banked;

    s_lnpool[0] = 0;
    s_lnpool_used = 1;
    lex_next();
    if (g_tok != TOK_RPAREN) {
        for (;;) {
            unsigned int bd1 = 0, bd2 = 0, bt;
            unsigned char psc = 0;
            if (lex_match(TOK_ELLIPSIS)) {
                fn_flags |= FN_VARARG;
                break;
            }
            if (np == 0 && g_tok == TOK_VOID) {
                lex_next();
                if (g_tok == TOK_RPAREN) break;
                bt = TY_VOID;
            } else {
                bt = parse_base_type(&psc, 0, &bd1, &bd2);
            }
            if (np < MAX_PARAMS) s_pregs[np] = (psc == SC_REG) ? 1 : 0;
            parse_one_param(&np, bt, bd1, bd2);
            if (!lex_match(TOK_COMMA)) break;
        }
    }
    lex_expect(TOK_RPAREN);
    while (g_tok == TOK_FASTCALL || g_tok == TOK_CALLEE ||
           g_tok == TOK_NAKED || g_tok == TOK_BANKED) {
        if (g_tok == TOK_FASTCALL) fn_flags |= FN_FASTCALL;
        else if (g_tok == TOK_CALLEE) fn_flags |= FN_CALLEE;
        else if (g_tok == TOK_BANKED) is_bnk = 1;
        else fn_flags |= FN_NAKED;
        lex_next();
    }

    {
        unsigned char has_sret = (unsigned char)ty_is_struct(fn->type);
        for (i = 0; i < np; i++, bit <<= 1) {
            unsigned int pt = s_ptypes[i], sz = 2;
            if (ty_is_struct(pt)) {
                sz = ty_size(pt);
                if (!sz) sz = 1;
                fn_flags &= (unsigned char)~FN_FASTCALL;
                s_pregs[i] = 0;
            } else if (ty_is_float(pt)) {
                fmask |= bit;
                sz = 4;
            } else if (ty_is_32(pt)) {
                lmask |= bit;
                sz = 4;
            }
            s_psizes[i] = sz;
            total_pbytes += sz;
        }
        if (has_sret) {
            total_pbytes += 2;
            fn_flags &= (unsigned char)~FN_FASTCALL;
        }

        if (fn->sclass != SC_BUILTIN) fn->sclass = SC_FUNC;
        if (fn->nparams & NP_BANKED) is_bnk = 1;
        fn->nparams = (unsigned char)((np & NP_MASK) | (is_bnk ? NP_BANKED : 0));
        ff = (unsigned char)(fn->fn_flags | fn_flags | FN_DECLARED);
        if (has_sret) ff &= (unsigned char)~FN_FASTCALL;
        fn->fn_flags = ff;
        fn->aux1 = lmask;
        fn->aux2 = fmask;

        if (lex_match(TOK_SEMI)) return;

        fn->sclass = SC_FUNC;
        ff |= FN_DEFINED;
        fn->fn_flags = ff;
        g_local_count = 0;
        g_local_bytes = 0;
        s_goto_count = 0;
        s_dbg_line = 0;
        g_cur_ret_type = fn->type;
        g_cur_ret_lbl = new_label();
        g_cur_fn_flags = ff;
        g_cur_fn_name = fn->name;
        is_main = (unsigned char)(cz_b_strcmp(fn->name, "main") == 0);
        rir = ty_to_ir(fn->type);

        ir_fnf = (unsigned char)((ff & (IR_FN_FASTCALL | IR_FN_NAKED |
                                        IR_FN_VARARG)) |
                                 ((ff & FN_CALLEE) ? IR_FN_CALLEE : 0) |
                                 (is_bnk ? IR_FN_BANKED : 0));
        ir_u8(IR_FUNC_BEGIN);
        ir_str(fn->name);
        ir_u8(ir_fnf);
        ir_u8((unsigned char)((ff & FN_VARARG) ? total_pbytes : np));
        ir_u8(is_main);
        ir_u8(rir);
        ir_u8((unsigned char)total_pbytes);
        if (g_debug_info && g_cur_file[0]) {
            ir_emit_str(IR_DBG_FILE, g_cur_file);
        }

        if (!(ff & FN_NAKED)) {
            unsigned char is_va = (unsigned char)(ff & FN_VARARG);
            unsigned char is_fc = (unsigned char)((ff & FN_FASTCALL) &&
                                                  np == 1 && !has_sret);
            int pbase = is_bnk ? 12 : 4;
            if (is_va) g_local_bytes = 2 + (int)total_pbytes;
            else if (is_fc) g_local_bytes = (int)total_pbytes;
            if (has_sret) {
                int soff = is_va ? (-4) : (pbase + (int)(total_pbytes - 2));
                LocalSym *sl = local_add("", TY_UINT, SC_PARAM, soff, 0, 0);
                sl->lflags |= LF_READ;
                cum = 2;
            }
            for (i = 0; i < np; i++) {
                unsigned int pt = s_ptypes[i], sz = s_psizes[i];
                int poff;
                cum += sz;
                if (is_va) poff = -2 - (int)cum;
                else if (is_fc) poff = -(int)cum;
                else poff = pbase + (int)(total_pbytes - cum);
                local_add(s_pnames[i], pt, SC_PARAM, poff, 0, s_pdim2[i]);
                if (!is_va) {
                    if (s_pregs[i] && sz == 2) {
                        ir_emit_u8_u16(IR_REG_PARAM, ty_to_ir(pt),
                                       (unsigned int)poff);
                    }
                    emit_dbg_var(s_pnames[i], pt, poff);
                }
            }
        }
    }

    s_fn_has_ret = 0;
    parse_block(1);

    ir_u8(IR_FUNC_END);
    ir_u16(g_cur_ret_lbl);
    ir_u8(ir_fnf);
    ir_u8(is_main);
    ir_u8(rir);
    ir_u8((unsigned char)total_pbytes);

    g_local_count = 0;
    g_local_bytes = 0;
    g_cur_fn_name = 0;
}

void parse_translation_unit(void)
{
    unsigned int base_t, td_d1, td_d2, t, d1, d2;
    unsigned char sc, fnf;
    Sym *s;

    while (g_tok != TOK_EOF) {
        if (lex_match(TOK_SEMI)) continue;

        if (lex_match(TOK_TYPEDEF)) {
            parse_typedef_decl();
            continue;
        }

        td_d1 = 0; td_d2 = 0;
        base_t = parse_base_type(&sc, &fnf, &td_d1, &td_d2);
        if (lex_match(TOK_SEMI)) continue;
        parse_declarator(base_t, td_d1, td_d2, s_decl_name, &t, &d1, &d2, 0);
        if (!s_decl_name[0]) { lex_next(); continue; }

        if (g_tok == TOK_LPAREN) {
            s = sym_add(s_decl_name, t, SC_FUNC);
            parse_func_def(s, fnf);
            continue;
        }

        for (;;) {
            s = sym_add(s_decl_name, t, SC_GLOBAL);
            s->fn_flags |= (unsigned char)(fnf & (FN_STATIC | FN_EXTERN));
            if (!(fnf & FN_EXTERN)) s->fn_flags |= FN_DEFINED;
            s->aux1 = d1;
            s->aux2 = d2;
            parse_static_init(s);
            if (!lex_match(TOK_COMMA)) break;
            parse_declarator(base_t, td_d1, td_d2, s_decl_name, &t, &d1, &d2,
                             0);
            if (!s_decl_name[0]) break;
        }
        lex_expect(TOK_SEMI);
    }
}

void emit_ir_footer(void)
{
    Sym *s = g_syms;
    unsigned int i;

    for (i = 0; i < g_sym_count; i++, s++) {
        if (s->sclass != SC_FUNC && s->sclass != SC_GLOBAL) continue;
        if ((s->fn_flags & FN_DEFINED) && (s->fn_flags & FN_STATIC)) continue;
        ir_sym_vis((unsigned char)((s->fn_flags & FN_DEFINED) ? 1 : 0),
                   (unsigned char)(s->sclass == SC_FUNC ? 1 : 0),
                   s->name);
    }

    s = g_syms;
    for (i = 0; i < g_sym_count; i++, s++) {
        unsigned int sz;
        if (s->sclass != SC_GLOBAL || !(s->fn_flags & FN_DEFINED)) continue;
        if (s->fn_flags & SYM_DATA_EMIT) continue;
        sz = (s->type & TY_ARRAY)
             ? ty_arr_bytes(s->type, s->aux1, s->aux2)
             : ty_size(s->type);
        ir_bss_def(s->name, sz ? sz : 1);
    }
}
