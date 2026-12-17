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

#define P1_SYM_HASH     16
#define P1_F_SYM_BASE   0U
#define P1_F_FLD_BASE   16384U
#define P1_F_TD_BASE    24576U
#define P1_F_EN_BASE    26624U
#define P1_F_ST_BASE    28672U

CzFarInfo     g_p1_far;
unsigned char g_p1_mem_policy = CZ_MEM_AUTO;
unsigned char g_p1_far_active = 0;
unsigned int  g_tbl_cnt[5];

static Sym        s_syms[MAX_SYMS];
LocalSym          g_locals[MAX_LOCALS];
unsigned int      g_local_count = 0;
int               g_local_bytes = 0;
unsigned int      g_cur_ret_type = TY_INT;
unsigned int      g_cur_ret_lbl = 0;
unsigned char     g_cur_fn_flags = 0;
char              g_cur_fn_name[MAX_IDENT];

static StructDef  s_structs[MAX_STRUCTS];
static FieldDef   s_fields[MAX_FIELDS];
static EnumVal    s_enums[MAX_ENUMS];
static TypedefEnt s_typedefs[MAX_TYPEDEFS];

static Sym        s_cur_sym;
static FieldDef   s_cur_fld;
static TypedefEnt s_cur_td;
static EnumVal    s_cur_en;
static StructDef  s_cur_st;

static unsigned short s_sym_head[P1_SYM_HASH];
static char           s_sn_buf[MAX_IDENT];

static const unsigned int  s_fbase[5] = {
    P1_F_SYM_BASE, P1_F_FLD_BASE, P1_F_TD_BASE, P1_F_EN_BASE, P1_F_ST_BASE
};
static const unsigned char s_esz[5] = {
    sizeof(Sym), sizeof(FieldDef), sizeof(TypedefEnt),
    sizeof(EnumVal), sizeof(StructDef)
};
static const unsigned int  s_tmax[5] = {
    MAX_SYMS, MAX_FIELDS, MAX_TYPEDEFS, MAX_ENUMS, MAX_STRUCTS
};
static const unsigned int  s_fmax[5] = {
    FAR_MAX_SYMS, FAR_MAX_FIELDS, FAR_MAX_TYPEDEFS,
    FAR_MAX_ENUMS, FAR_MAX_STRUCTS
};
static void * const s_tpa_p[5] = {
    s_syms, s_fields, s_typedefs, s_enums, s_structs
};
static void * const s_cur_p[5] = {
    &s_cur_sym, &s_cur_fld, &s_cur_td, &s_cur_en, &s_cur_st
};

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

char *p1_cmd_buf(void)
{
    return (char *)s_sw_buf;
}

void name_pool_reset(void)
{
    unsigned int i;
    s_npool[0] = 0;
    s_npool_used = 1;
    s_lnpool[0] = 0;
    s_lnpool_used = 1;
    g_cur_fn_name[0] = 0;
    g_p1_far_active = 0;
    for (i = 0; i < P1_SYM_HASH; i++) s_sym_head[i] = 0xFFFFU;
}

static unsigned int p1_sym_hash(const char *s) P1_FAST
{
    unsigned int h = 0;
    while (*s) h = ((h << 2) + h) ^ (unsigned char)*s++;
    return h & (P1_SYM_HASH - 1U);
}

int p1_far_activate(void)
{
    unsigned int t;
    if (g_p1_far_active) return 1;
    if (g_p1_mem_policy == CZ_MEM_TPA) return 0;
    if (!g_p1_far.safe_ok || g_p1_far.max_banks < 2) return 0;

    cz_far_print_activate("SEZP1", &g_p1_far, 1, 1);
    cz_far_write(&g_p1_far, 1, 0, s_npool, s_npool_used);
    for (t = 0; t < 5; t++) {
        if (g_tbl_cnt[t] > 0) {
            cz_far_write(&g_p1_far, 0, s_fbase[t], s_tpa_p[t],
                         g_tbl_cnt[t] * (unsigned int)s_esz[t]);
        }
    }
    g_p1_far_active = 1;
    return 1;
}

static void *p1_ent(unsigned char tbl, unsigned int idx, unsigned char op)
{
    unsigned int esz = (unsigned int)s_esz[tbl];
    unsigned int off = idx * esz;
    void *cp = s_cur_p[tbl];
    if (!g_p1_far_active) return (unsigned char *)s_tpa_p[tbl] + off;
    if (op < 2) cz_far_rw(&g_p1_far, 0, s_fbase[tbl] + off, cp, esz, op);
    return cp;
}

static int p1_grow(unsigned char tbl) P1_FAST
{
    if (!g_p1_far_active && g_tbl_cnt[tbl] >= s_tmax[tbl]) {
        if (!p1_far_activate()) { p1_err_msg("tbl full"); return 0; }
    }
    if (g_tbl_cnt[tbl] >= s_fmax[tbl]) { p1_err_msg("far full"); return 0; }
    return 1;
}

static unsigned short str_add(const char *s, unsigned char *out_len)
{
    unsigned int len = 0, off;
    if (!s || !s[0]) {
        if (out_len) *out_len = 0;
        return 0;
    }
    while (s[len] && len + 1 < MAX_IDENT) len++;
    if (out_len) *out_len = (unsigned char)len;
    if (!g_p1_far_active && s_npool_used + len + 1U > NAME_POOL_SZ) {
        if (!p1_far_activate()) {
            p1_err_msg("npool full");
            return 0;
        }
    }
    if (s_npool_used + len + 1U > CZ_FAR_BANK_SZ) {
        p1_err_msg("far npool full");
        return 0;
    }
    off = s_npool_used;
    {
        unsigned int i;
        char *dst = g_p1_far_active ? s_sn_buf : &s_npool[off];
        for (i = 0; i < len; i++) dst[i] = s[i];
        dst[len] = 0;
        if (g_p1_far_active) {
            cz_far_write(&g_p1_far, 1, off, s_sn_buf, len + 1U);
        }
    }
    s_npool_used += len + 1U;
    return (unsigned short)off;
}

static const char *str_get(unsigned short off, unsigned char nlen)
{
    unsigned int n, avail;
    if (off == 0) return "";
    if (!g_p1_far_active) return &s_npool[off];
    avail = CZ_FAR_BANK_SZ - (unsigned int)off;
    n = (nlen && nlen < MAX_IDENT) ? (unsigned int)nlen : (MAX_IDENT - 1);
    if (n > avail) n = avail;
    cz_far_read(&g_p1_far, 1, off, s_sn_buf, n);
    s_sn_buf[n] = 0;
    return s_sn_buf;
}

static int str_eq(unsigned short off, unsigned char nlen, const char *s)
{
    return cz_b_strcmp(str_get(off, nlen), s) == 0;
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

unsigned short p1_str_add(const char *s) P1_FAST
{
    return str_add(s, 0);
}

const char *p1_str_get(unsigned short off) P1_FAST
{
    return str_get(off, 0);
}

static const char *lname_intern(const char *s) P1_FAST
{
    return pool_intern(s_lnpool, &s_lnpool_used, LNAME_POOL_SZ, s);
}

/* Symbol & tag lookup tables */
Sym *sym_load(int idx) P1_FAST
{
    return (Sym *)p1_ent(0, (unsigned int)idx, 0);
}

void sym_save(int idx) P1_FAST
{
    if (g_p1_far_active) p1_ent(0, (unsigned int)idx, 1);
}

const char *sym_name(int idx) P1_FAST
{
    Sym *s;
    if (idx < 0) return "";
    s = sym_load(idx);
    return str_get(s->name_off, s->nlen);
}

int sym_find_idx(const char *name) P1_FAST
{
    unsigned int i = s_sym_head[p1_sym_hash(name)];
    unsigned int nlen = cz_b_strlen(name);
    if (nlen >= MAX_IDENT) nlen = MAX_IDENT - 1;
    while (i != 0xFFFFU) {
        Sym *s = sym_load((int)i);
        if (s->nlen == (unsigned char)nlen && str_eq(s->name_off, s->nlen, name)) {
            return (int)i;
        }
        i = s->next_h;
    }
    return -1;
}

int sym_add_idx(const char *name, unsigned int type, unsigned char sc) P1_CALLEE
{
    int idx = sym_find_idx(name);
    Sym *s;
    if (idx >= 0) {
        s = sym_load(idx);
        s->type = (unsigned short)type;
        if (sc != SC_NONE && !(s->sclass == SC_BUILTIN && sc == SC_FUNC)) {
            s->sclass = sc;
        }
        sym_save(idx);
        return idx;
    }
    if (!p1_grow(0)) return 0;
    {
        unsigned int h = p1_sym_hash(name);
        unsigned char nlen;
        unsigned short noff = str_add(name, &nlen);
        idx = (int)g_sym_count++;
        s = (Sym *)p1_ent(0, (unsigned int)idx, 2);
        s->name_off = noff;
        s->nlen = nlen;
        s->type = (unsigned short)type;
        s->sclass = sc;
        s->nparams = 0;
        s->fn_flags = 0;
        s->aux1 = 0;
        s->aux2 = 0;
        s->next_h = s_sym_head[h];
        sym_save(idx);
        s_sym_head[h] = (unsigned short)idx;
        return idx;
    }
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

static StructDef *st_load(unsigned int tag) P1_FAST
{
    return (StructDef *)p1_ent(4, tag, 0);
}

static void st_save(unsigned int tag) P1_FAST
{
    if (g_p1_far_active) p1_ent(4, tag, 1);
}

static int struct_find_tag(const char *name)
{
    unsigned int si, nlen = cz_b_strlen(name);
    if (nlen >= MAX_IDENT) nlen = MAX_IDENT - 1;
    for (si = 0; si < g_struct_count; si++) {
        StructDef *sd = st_load(si);
        if (sd->nlen == (unsigned char)nlen &&
            str_eq(sd->name_off, sd->nlen, name)) {
            return (int)si;
        }
    }
    return -1;
}

unsigned int struct_size(unsigned int tag) P1_FAST
{
    return (tag < g_struct_count) ? st_load(tag)->size : 0;
}

int enum_find(const char *name, int *out_val)
{
    unsigned int i;
    for (i = 0; i < g_enum_count; i++) {
        EnumVal *ev = (EnumVal *)p1_ent(3, i, 0);
        if (str_eq(ev->name_off, 0, name)) {
            if (out_val) *out_val = (int)ev->val;
            return 1;
        }
    }
    return 0;
}

static void enum_add(const char *name, int val)
{
    unsigned int idx;
    unsigned short noff;
    EnumVal *ev;
    if (!p1_grow(3)) return;
    noff = str_add(name, 0);
    idx = g_enum_count++;
    ev = (EnumVal *)p1_ent(3, idx, 2);
    ev->name_off = noff;
    ev->val = (short)val;
    if (g_p1_far_active) p1_ent(3, idx, 1);
}

static int typedef_find_idx(const char *name)
{
    unsigned int i;
    for (i = 0; i < g_typedef_count; i++) {
        TypedefEnt *td = (TypedefEnt *)p1_ent(2, i, 0);
        if (str_eq(td->name_off, 0, name)) return (int)i;
    }
    return -1;
}

TypedefEnt *typedef_find(const char *name) P1_FAST
{
    int idx = typedef_find_idx(name);
    if (idx < 0) return 0;
    return (TypedefEnt *)p1_ent(2, (unsigned int)idx, 2);
}

static void typedef_add(const char *name, unsigned int type,
                        unsigned int d1, unsigned int d2)
{
    int idx = typedef_find_idx(name);
    TypedefEnt *td;
    if (idx < 0) {
        unsigned short noff;
        if (!p1_grow(2)) return;
        noff = str_add(name, 0);
        idx = (int)g_typedef_count++;
        td = (TypedefEnt *)p1_ent(2, (unsigned int)idx, 2);
        td->name_off = noff;
    } else {
        td = (TypedefEnt *)p1_ent(2, (unsigned int)idx, 2);
    }
    td->type = (unsigned short)type;
    td->arr_len = (unsigned short)d1;
    td->arr_dim2 = (unsigned short)d2;
    if (g_p1_far_active) p1_ent(2, (unsigned int)idx, 1);
    if (ty_is_struct(type)) {
        unsigned int tag = ty_struct_tag(type);
        st_load(tag)->is_union |= 2;
        st_save(tag);
    }
}

static FieldDef *fld_load(int idx) P1_FAST
{
    return (FieldDef *)p1_ent(1, (unsigned int)idx, 0);
}

static void fld_save(int idx) P1_FAST
{
    if (g_p1_far_active) p1_ent(1, (unsigned int)idx, 1);
}

static void fld_link(unsigned int tag, unsigned short head_fi)
{
    StructDef *sd;
    unsigned int cur;
    if (head_fi == 0xFFFFU) return;
    sd = st_load(tag);
    if (sd->fhead == 0xFFFFU) {
        sd->fhead = head_fi;
        st_save(tag);
    } else {
        cur = sd->fhead;
        for (;;) {
            FieldDef *f = fld_load((int)cur);
            if (f->next_fld == 0xFFFFU) {
                f->next_fld = head_fi;
                fld_save((int)cur);
                break;
            }
            cur = f->next_fld;
        }
    }
}

static int fld_first(unsigned int tag) P1_FAST
{
    unsigned short h = st_load(tag)->fhead;
    return (h == 0xFFFFU) ? -1 : (int)h;
}

static int fld_next(int fi) P1_FAST
{
    unsigned short nf = fld_load(fi)->next_fld;
    return (nf == 0xFFFFU) ? -1 : (int)nf;
}

FieldDef *field_find(unsigned int tag, const char *name)
{
    int fi = fld_first(tag);
    unsigned int nlen = cz_b_strlen(name);
    if (nlen >= MAX_IDENT) nlen = MAX_IDENT - 1;
    while (fi >= 0) {
        FieldDef *f = fld_load(fi);
        if (f->nlen == (unsigned char)nlen &&
            str_eq(f->name_off, f->nlen, name)) {
            return f;
        }
        fi = (f->next_fld == 0xFFFFU) ? -1 : (int)f->next_fld;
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
                d1 = parse_brack_const();
                is_fnptr_arr = 1;
            }
            lex_expect(TOK_RPAREN);
            if (lex_match(TOK_LPAREN)) {
                skip_paren_params();
                if (is_fnptr_arr) {
                    t = ty_ptr_to(TY_FUNCPTR) | TY_ARRAY;
                    has_arr = 1;
                } else {
                    t = TY_FUNCPTR;
                    d1 = 0; d2 = 0; has_arr = 0;
                }
            } else if (lex_match(TOK_LBRACK)) {
                d2 = parse_brack_const();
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
        unsigned int n = parse_brack_const();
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

static int add_field_idx(unsigned int tag, const char *fn,
                         unsigned int ft, unsigned int off) P1_CALLEE
{
    FieldDef *f;
    unsigned char nlen;
    unsigned short noff;
    int fi;
    if (!p1_grow(1)) return -1;
    noff = str_add(fn, &nlen);
    fi = (int)g_field_count++;
    f = (FieldDef *)p1_ent(1, (unsigned int)fi, 2);
    f->name_off = noff;
    f->nlen = nlen;
    f->type = (unsigned short)ft;
    f->offset = (unsigned short)off;
    f->arr_len = 0; f->arr_dim2 = 0;
    f->next_fld = 0xFFFFU;
    f->bit_off = 0; f->bit_width = 0;
    fld_save(fi);
    fld_link(tag, (unsigned short)fi);
    return fi;
}

unsigned int parse_struct_or_union(int is_union) P1_FAST
{
    char tname[MAX_IDENT];
    int tag = -1;
    StructDef *sd;
    unsigned int cur_off = 0, max_sz = 0;
    unsigned char bf_active = 0, bf_bit = 0, bf_unit_sz = 0;
    unsigned int bf_unit_off = 0;

    tname[0] = 0;
    if (g_tok == TOK_IDENT) {
        cz_b_strcpy(tname, g_tok_str, MAX_IDENT);
        lex_next();
        tag = struct_find_tag(tname);
    }

    if (tag < 0) {
        unsigned char nlen;
        unsigned short noff;
        if (!p1_grow(4)) {
            return ty_make_struct(0);
        }
        noff = str_add(tname, &nlen);
        tag = (int)g_struct_count++;
        sd = (StructDef *)p1_ent(4, (unsigned int)tag, 2);
        sd->name_off = noff;
        sd->nlen = nlen;
        sd->is_union = (unsigned char)is_union;
        sd->size = 0;
        sd->fhead = 0xFFFFU;
        st_save((unsigned int)tag);
    }
    if (g_tok != TOK_LBRACE) return ty_make_struct((unsigned int)tag);

    lex_next();
    while (g_tok != TOK_RBRACE && g_tok != TOK_EOF) {
        unsigned int bd1 = 0, bd2 = 0;
        unsigned int bt = parse_base_type(0, 0, &bd1, &bd2);
        for (;;) {
            unsigned int ft, alen, adim2, fsz;
            char fname[MAX_IDENT];

            parse_declarator(bt, bd1, bd2, s_aux_name, &ft, &alen, &adim2, 1);
            cz_b_strcpy(fname, s_aux_name, MAX_IDENT);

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
                    if (fname[0]) {
                        int fi = add_field_idx((unsigned int)tag, fname, ft,
                                               boff_u);
                        if (fi >= 0) {
                            FieldDef *fv = fld_load(fi);
                            fv->bit_off = bbit_u;
                            fv->bit_width = (unsigned char)bw;
                            fld_save(fi);
                        }
                    }
                }
                if (!lex_match(TOK_COMMA)) break;
                continue;
            }

            bf_active = 0; bf_bit = 0;
            fsz = 0;
            if (!fname[0]) {
                if (!ty_is_struct(ft) || (ft & TY_ARRAY)) {
                    p1_err_msg("field");
                    break;
                }
                {
                    unsigned int itag = ty_struct_tag(ft);
                    StructDef *in_sd = st_load(itag);
                    if (in_sd->nlen == 0 && !(in_sd->is_union & 2)) {
                        unsigned int boff = is_union ? 0 : cur_off;
                        unsigned int isz = in_sd->size;
                        unsigned short ih = in_sd->fhead;
                        int pfi = (ih == 0xFFFFU) ? -1 : (int)ih;
                        while (pfi >= 0) {
                            FieldDef *fv = fld_load(pfi);
                            int nxt = (fv->next_fld == 0xFFFFU)
                                      ? -1 : (int)fv->next_fld;
                            fv->offset = (unsigned short)(fv->offset + boff);
                            fld_save(pfi);
                            pfi = nxt;
                        }
                        fld_link((unsigned int)tag, ih);
                        st_load(itag)->fhead = 0xFFFFU;
                        st_save(itag);
                        fsz = isz;
                        if (itag + 1 == g_struct_count) g_struct_count--;
                    }
                }
            } else {
                int fi = add_field_idx((unsigned int)tag, fname, ft,
                                       is_union ? 0 : cur_off);
                fsz = (ft & TY_ARRAY) ? ty_arr_bytes(ft, alen, adim2)
                                      : ty_size(ft);
                if (fi >= 0) {
                    FieldDef *fv = fld_load(fi);
                    fv->arr_len = (unsigned short)alen;
                    fv->arr_dim2 = (unsigned short)adim2;
                    fld_save(fi);
                }
            }
            if (is_union) { if (fsz > max_sz) max_sz = fsz; }
            else cur_off += fsz;
            if (!fname[0] || !lex_match(TOK_COMMA)) break;
        }
        lex_expect(TOK_SEMI);
    }
    lex_expect(TOK_RBRACE);
    sd = st_load((unsigned int)tag);
    sd->size = (unsigned short)(is_union ? max_sz : cur_off);
    st_save((unsigned int)tag);
    return ty_make_struct((unsigned int)tag);
}

void parse_enum_spec(void)
{
    int next_val = 0;
    if (g_tok == TOK_IDENT) lex_next();
    if (!lex_match(TOK_LBRACE)) return;
    while (g_tok != TOK_RBRACE && g_tok != TOK_EOF) {
        char ename[MAX_IDENT];
        if (g_tok != TOK_IDENT) { p1_err_msg("enum"); break; }
        cz_b_strcpy(ename, g_tok_str, MAX_IDENT);
        lex_next();
        if (lex_match(TOK_ASSIGN)) next_val = (int)parse_const_expr();
        enum_add(ename, next_val);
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
        int si = sym_add_idx(p, bt[i], SC_BUILTIN);
        Sym *sv = sym_load(si);
        sv->nparams = np[i];
        if (i >= 9) sv->aux1 = 1;
        sym_save(si);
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

static int parse_addr_init(int req_arr_fn) P1_FAST
{
    LocalSym *ls;
    int gsi;
    Sym *gs;
    unsigned int esz, off = 0, t, a2;

    if (g_tok != TOK_IDENT) return 0;
    ls = local_find(g_tok_str);
    gsi = (ls && ls->sclass == SC_STATIC_LOC)
          ? ls->offset : sym_find_idx(g_tok_str);
    if (gsi < 0) return 0;
    gs = sym_load(gsi);
    if (req_arr_fn && gs->sclass != SC_FUNC && gs->sclass != SC_BUILTIN &&
        !(gs->type & TY_ARRAY)) return 0;

    lex_next();
    if (gs->sclass == SC_FUNC || gs->sclass == SC_BUILTIN) {
        const char *gn = sym_name(gsi);
        if (gs->sclass == SC_BUILTIN) ir_builtin_ref(gn);
        ir_data_sym(IR_DSYM_FUNC, 0, gn);
        return 1;
    }
    t = gs->type;
    a2 = gs->aux2;
    if (t & TY_ARRAY) {
        esz = a2 ? a2 * ty_elem_size(t) : ty_elem_size(t);
    } else {
        esz = ty_size(t);
    }
    if (lex_match(TOK_LBRACK)) {
        off += parse_brack_const() * esz;
        if (a2 > 0 && lex_match(TOK_LBRACK)) {
            off += parse_brack_const() * ty_elem_size(t);
        }
    }
    if (lex_match(TOK_PLUS)) {
        off += (unsigned int)parse_const_expr() * ty_elem_size(t);
    }
    ir_data_sym(IR_DSYM_GLOB, off, sym_name(gsi));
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
        if (!parse_addr_init(0)) {
            p1_err_msg("init addr");
            emit_scalar_bytes(t, 0);
        }
        return;
    }
    if (parse_addr_init(1)) return;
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
    int fi = fld_first(tag);
    unsigned int cur_off = 0, ssz;
    unsigned char is_u;

    if (tag >= g_struct_count) {
        if (braced) lex_expect(TOK_RBRACE);
        return;
    }
    sd = st_load(tag);
    is_u = (unsigned char)(sd->is_union & 1);
    ssz = sd->size;

    while (fi >= 0) {
        FieldDef *f = fld_load(fi);
        int foff;
        unsigned int ft, al, ad2;
        unsigned char bo, bw;
        if (!is_u && f->offset < cur_off) {
            fi = fld_next(fi);
            continue;
        }
        if (braced && g_tok == TOK_RBRACE) break;
        foff = base_off + (int)f->offset;
        ft = f->type;
        al = f->arr_len;
        ad2 = f->arr_dim2;
        bo = f->bit_off;
        bw = f->bit_width;
        if (!is_loc && f->offset > cur_off) {
            ir_data_zero(f->offset - cur_off);
            cur_off = f->offset;
        }

        if (bw > 0) {
            if (is_loc) {
                ir_emit_u16(IR_ADDR_LOC, (unsigned int)foff);
                ir_emit_op(IR_PUSH16);
                parse_assign();
                ir_emit_bf(IR_BF_STORE, ty_to_ir(ft), bo, bw);
                goto next_field;
            }
            {
                unsigned int uoff = f->offset;
                unsigned char usz = ty_is_char(ft) ? 1 : 2;
                unsigned int accum = 0;
                unsigned char b[2];
                while (fi >= 0) {
                    unsigned int mask;
                    long v;
                    f = fld_load(fi);
                    if (!f->bit_width || f->offset != uoff) break;
                    if (braced && g_tok == TOK_RBRACE) {
                        fi = fld_next(fi);
                        continue;
                    }
                    bo = f->bit_off;
                    bw = f->bit_width;
                    v = parse_const_expr();
                    mask = (bw >= 16) ? 0xFFFFU : ((1U << bw) - 1U);
                    accum |= (((unsigned int)v & mask) << bo);
                    fi = fld_next(fi);
                    if (is_u) break;
                    if (fi >= 0 && !(braced && g_tok == TOK_RBRACE)) {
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
            parse_init_array(ty_deref(ft), al, ad2, 1, is_loc, foff);
            cur_off += ty_arr_bytes(ft, al, ad2);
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
        fi = fld_next(fi);
        if (is_u) break;
        if (fi < 0) {
            if (braced) lex_match(TOK_COMMA);
            break;
        }
        if (!lex_match(TOK_COMMA)) break;
    }

    if (!is_loc && cur_off < ssz) ir_data_zero(ssz - cur_off);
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

static void parse_static_init(int sym_idx) P1_FAST
{
    Sym *s;
    unsigned int st, a1, a2;
    if (!lex_match(TOK_ASSIGN)) return;

    s = sym_load(sym_idx);
    s->fn_flags |= FN_DEFINED | FN_HAS_INIT | SYM_DATA_EMIT;
    st = s->type; a1 = s->aux1; a2 = s->aux2;
    sym_save(sym_idx);
    ir_data_begin(sym_name(sym_idx));
    if (st & TY_ARRAY) {
        a1 = parse_init_array(ty_deref(st), a1, a2, 0, 0, 0);
        sym_load(sym_idx)->aux1 = (unsigned short)a1;
        sym_save(sym_idx);
    } else if (ty_is_struct(st)) {
        parse_init_struct(ty_struct_tag(st), lex_match(TOK_LBRACE), 0, 0);
    } else {
        parse_init_scalar(st);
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
            int gsi;
            Sym *gs;
            make_static_local_name(s_aux_name, s_decl_name);
            gsi = sym_add_idx(s_aux_name, t, SC_GLOBAL);
            gs = sym_load(gsi);
            gs->fn_flags |= FN_STATIC | FN_DEFINED;
            gs->aux1 = (unsigned short)d1;
            gs->aux2 = (unsigned short)d2;
            sym_save(gsi);
            parse_static_init(gsi);
            gs = sym_load(gsi);
            local_add(s_decl_name, gs->type, SC_STATIC_LOC, gsi,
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
    unsigned int saved_ln = s_lnpool_used;
    unsigned int saved_gc = s_goto_count;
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
        if (s_goto_count == saved_gc) s_lnpool_used = saved_ln;
        lex_expect(TOK_RBRACE);
    } else {
        lex_expect(TOK_RBRACE);
        leave_scope(saved_lc, saved_lb);
        if (s_goto_count == saved_gc) s_lnpool_used = saved_ln;
    }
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

static void parse_func_def(int fn_idx, unsigned char fn_flags)
{
    Sym *fn;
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

    fn = sym_load(fn_idx);
    {
        unsigned int fty = fn->type;
        unsigned char has_sret = (unsigned char)ty_is_struct(fty);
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

        fn = sym_load(fn_idx);
        if (fn->sclass != SC_BUILTIN) fn->sclass = SC_FUNC;
        if (fn->nparams & NP_BANKED) is_bnk = 1;
        fn->nparams = (unsigned char)((np & NP_MASK) | (is_bnk ? NP_BANKED : 0));
        ff = (unsigned char)(fn->fn_flags | fn_flags | FN_DECLARED);
        if (has_sret) ff &= (unsigned char)~FN_FASTCALL;
        fn->fn_flags = ff;
        fn->aux1 = (unsigned short)lmask;
        fn->aux2 = (unsigned short)fmask;
        sym_save(fn_idx);

        if (lex_match(TOK_SEMI)) return;

        fn->sclass = SC_FUNC;
        ff |= FN_DEFINED;
        fn->fn_flags = ff;
        sym_save(fn_idx);
        g_local_count = 0;
        g_local_bytes = 0;
        s_goto_count = 0;
        s_dbg_line = 0;
        g_cur_ret_type = fty;
        g_cur_ret_lbl = new_label();
        g_cur_fn_flags = ff;
        cz_b_strcpy(g_cur_fn_name, sym_name(fn_idx), MAX_IDENT);
        is_main = (unsigned char)(cz_b_strcmp(g_cur_fn_name, "main") == 0);
        rir = ty_to_ir(fty);

        ir_fnf = (unsigned char)((ff & (IR_FN_FASTCALL | IR_FN_NAKED |
                                        IR_FN_VARARG)) |
                                 ((ff & FN_CALLEE) ? IR_FN_CALLEE : 0) |
                                 (is_bnk ? IR_FN_BANKED : 0));
        ir_u8(IR_FUNC_BEGIN);
        ir_str(g_cur_fn_name);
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
    g_cur_fn_name[0] = 0;
}

void parse_translation_unit(void)
{
    unsigned int base_t, td_d1, td_d2, t, d1, d2;
    unsigned char sc, fnf;
    int si;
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
        for (;;) {
            parse_declarator(base_t, td_d1, td_d2, s_decl_name, &t, &d1, &d2,
                             0);
            if (!s_decl_name[0]) { lex_next(); break; }
            if (g_tok == TOK_LPAREN) {
                si = sym_add_idx(s_decl_name, t, SC_FUNC);
                parse_func_def(si, fnf);
                goto next_tu;
            }
            si = sym_add_idx(s_decl_name, t, SC_GLOBAL);
            s = sym_load(si);
            s->fn_flags |= (unsigned char)(fnf & (FN_STATIC | FN_EXTERN));
            if (!(fnf & FN_EXTERN)) s->fn_flags |= FN_DEFINED;
            s->aux1 = (unsigned short)d1;
            s->aux2 = (unsigned short)d2;
            sym_save(si);
            parse_static_init(si);
            if (!lex_match(TOK_COMMA)) break;
        }
        lex_expect(TOK_SEMI);
    next_tu: ;
    }
}

void emit_ir_footer(void)
{
    Sym *s;
    unsigned int i;

    for (i = 0; i < g_sym_count; i++) {
        s = sym_load((int)i);
        if (s->sclass != SC_FUNC && s->sclass != SC_GLOBAL) continue;
        if ((s->fn_flags & FN_DEFINED) && (s->fn_flags & FN_STATIC)) continue;
        ir_sym_vis((unsigned char)((s->fn_flags & FN_DEFINED) ? 1 : 0),
                   (unsigned char)(s->sclass == SC_FUNC ? 1 : 0),
                   str_get(s->name_off, s->nlen));
    }

    for (i = 0; i < g_sym_count; i++) {
        unsigned int sz;
        s = sym_load((int)i);
        if (s->sclass != SC_GLOBAL || !(s->fn_flags & FN_DEFINED)) continue;
        if (s->fn_flags & SYM_DATA_EMIT) continue;
        sz = (s->type & TY_ARRAY)
             ? ty_arr_bytes(s->type, s->aux1, s->aux2)
             : ty_size(s->type);
        ir_bss_def(str_get(s->name_off, s->nlen), sz ? sz : 1);
    }
}
