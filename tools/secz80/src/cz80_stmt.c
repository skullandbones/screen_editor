/*
 * cz80_stmt.c - Compact Phase 2 Symbols, Aggregates & Statements for SEZCC1
 */

#include "cz80_defs.h"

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

static int           s_case_vals[MAX_CASES];
static unsigned int  s_case_lbls[MAX_CASES];
static unsigned int  s_case_count = 0;
static unsigned int  s_def_lbl = 0;
static unsigned char s_in_switch = 0;

Sym *sym_find(const char *name)
{
    unsigned int i;
    for (i = 0; i < g_sym_count; i++) {
        if (cz_strcmp(g_syms[i].name, name) == 0) return &g_syms[i];
    }
    return 0;
}

Sym *sym_add(const char *name, unsigned int type, unsigned char sc)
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
        io_err_msg("sym full");
        return &g_syms[0];
    }
    s = &g_syms[g_sym_count++];
    cz_strcpy(s->name, name, MAX_IDENT);
    s->type = type;
    s->sclass = sc;
    s->nparams = 0;
    s->fn_flags = 0;
    s->p_long_mask = 0;
    s->arr_len = 0;
    s->init_val = 0;
    s->init_str = -1;
    return s;
}

LocalSym *local_find(const char *name)
{
    int i;
    for (i = (int)g_local_count - 1; i >= 0; i--) {
        if (cz_strcmp(g_locals[i].name, name) == 0) return &g_locals[i];
    }
    return 0;
}

LocalSym *local_add(const char *name, unsigned int type, unsigned char sc,
                    int off, unsigned int arr_len)
{
    LocalSym *ls;
    if (g_local_count >= MAX_LOCALS) {
        io_err_msg("loc full");
        return &g_locals[0];
    }
    ls = &g_locals[g_local_count++];
    cz_strcpy(ls->name, name, MAX_IDENT);
    ls->type = type;
    ls->sclass = sc;
    ls->offset = off;
    ls->arr_len = arr_len;
    return ls;
}

int enum_find(const char *name, int *out_val)
{
    unsigned int i;
    for (i = 0; i < g_enum_count; i++) {
        if (cz_strcmp(g_enums[i].name, name) == 0) {
            if (out_val) *out_val = g_enums[i].val;
            return 1;
        }
    }
    return 0;
}

int typedef_find(const char *name, unsigned int *out_type)
{
    unsigned int i;
    for (i = 0; i < g_typedef_count; i++) {
        if (cz_strcmp(g_typedefs[i].name, name) == 0) {
            if (out_type) *out_type = g_typedefs[i].type;
            return 1;
        }
    }
    return 0;
}

static void typedef_add(const char *name, unsigned int type)
{
    unsigned int i;
    for (i = 0; i < g_typedef_count; i++) {
        if (cz_strcmp(g_typedefs[i].name, name) == 0) {
            g_typedefs[i].type = type;
            return;
        }
    }
    if (g_typedef_count >= MAX_TYPEDEFS) { io_err_msg("td full"); return; }
    cz_strcpy(g_typedefs[g_typedef_count].name, name, MAX_IDENT);
    g_typedefs[g_typedef_count++].type = type;
}

FieldDef *field_find(unsigned int tag, const char *name)
{
    unsigned int i;
    StructDef *sd;
    if (tag >= g_struct_count) return 0;
    sd = &g_structs[tag];
    for (i = 0; i < sd->field_count; i++) {
        FieldDef *f = &g_fields[sd->field_start + i];
        if (cz_strcmp(f->name, name) == 0) return f;
    }
    return 0;
}

static int struct_find_tag(const char *name)
{
    unsigned int i;
    if (!name[0]) return -1;
    for (i = 0; i < g_struct_count; i++) {
        if (cz_strcmp(g_structs[i].name, name) == 0) return (int)i;
    }
    return -1;
}

static unsigned int parse_fnptr_decl(char *out_name)
{
    out_name[0] = 0;
    if (g_tok == TOK_IDENT) {
        cz_strcpy(out_name, g_tok_str, MAX_IDENT);
        lex_next();
    }
    lex_expect(TOK_RPAREN);
    if (lex_match(TOK_LPAREN)) {
        int depth = 1;
        while (g_tok != TOK_EOF && depth > 0) {
            if (g_tok == TOK_LPAREN) depth++;
            else if (g_tok == TOK_RPAREN) depth--;
            lex_next();
        }
    }
    return TY_FUNCPTR;
}

unsigned int parse_struct_or_union(int is_union)
{
    char tag_name[MAX_IDENT];
    int tag = -1;
    StructDef *sd;
    unsigned int cur_off = 0, max_sz = 0;

    tag_name[0] = 0;
    if (g_tok == TOK_IDENT) {
        cz_strcpy(tag_name, g_tok_str, MAX_IDENT);
        lex_next();
        tag = struct_find_tag(tag_name);
    }

    if (g_tok != TOK_LBRACE) {
        if (tag < 0) {
            if (g_struct_count >= MAX_STRUCTS) {
                io_err_msg("st full");
                return ty_make_struct(0);
            }
            tag = (int)g_struct_count++;
            cz_strcpy(g_structs[tag].name, tag_name, MAX_IDENT);
            g_structs[tag].is_union = (unsigned char)is_union;
            g_structs[tag].size = 0;
            g_structs[tag].field_start = 0;
            g_structs[tag].field_count = 0;
        }
        return ty_make_struct((unsigned int)tag);
    }

    if (tag < 0) {
        if (g_struct_count >= MAX_STRUCTS) {
            io_err_msg("st full");
            return ty_make_struct(0);
        }
        tag = (int)g_struct_count++;
    }
    sd = &g_structs[tag];
    cz_strcpy(sd->name, tag_name, MAX_IDENT);
    sd->is_union = (unsigned char)is_union;
    sd->field_start = (unsigned char)g_field_count;
    sd->field_count = 0;

    lex_next();
    while (g_tok != TOK_RBRACE && g_tok != TOK_EOF) {
        unsigned int bt = parse_base_type(0, 0);
        for (;;) {
            unsigned int ft = bt, alen = 0, fsz;
            char fname[MAX_IDENT];
            FieldDef *f;

            ft = parse_ptr_stars(ft);
            if (g_tok == TOK_LPAREN) {
                lex_next();
                lex_expect(TOK_STAR);
                ft = parse_fnptr_decl(fname);
            } else if (g_tok == TOK_IDENT) {
                cz_strcpy(fname, g_tok_str, MAX_IDENT);
                lex_next();
            } else {
                io_err_msg("field");
                break;
            }
            if (lex_match(TOK_LBRACK)) {
                alen = (unsigned int)parse_const_expr();
                lex_expect(TOK_RBRACK);
                ft = ty_ptr_to(ft) | TY_ARRAY;
                fsz = alen * ty_elem_size(ft);
            } else {
                fsz = ty_size(ft);
            }
            if (g_field_count >= MAX_FIELDS) { io_err_msg("fld full"); break; }
            f = &g_fields[g_field_count++];
            cz_strcpy(f->name, fname, MAX_IDENT);
            f->type = ft;
            f->offset = is_union ? 0 : cur_off;
            f->arr_len = alen;
            sd->field_count++;
            if (is_union) { if (fsz > max_sz) max_sz = fsz; }
            else cur_off += fsz;
            if (!lex_match(TOK_COMMA)) break;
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
        char ename[MAX_IDENT];
        if (g_tok != TOK_IDENT) { io_err_msg("enum"); break; }
        cz_strcpy(ename, g_tok_str, MAX_IDENT);
        lex_next();
        if (lex_match(TOK_ASSIGN)) next_val = (int)parse_const_expr();
        if (g_enum_count < MAX_ENUMS) {
            cz_strcpy(g_enums[g_enum_count].name, ename, MAX_IDENT);
            g_enums[g_enum_count++].val = next_val;
        } else {
            io_err_msg("en full");
        }
        next_val++;
        if (!lex_match(TOK_COMMA)) break;
    }
    lex_expect(TOK_RBRACE);
}

static unsigned int goto_find_or_add(const char *name)
{
    unsigned int i;
    for (i = 0; i < s_goto_count; i++) {
        if (cz_strcmp(s_gotos[i].name, name) == 0) return s_gotos[i].lbl_id;
    }
    if (s_goto_count >= MAX_GOTOS) { io_err_msg("gt full"); return 0; }
    cz_strcpy(s_gotos[s_goto_count].name, name, MAX_IDENT);
    s_gotos[s_goto_count].lbl_id = new_label();
    return s_gotos[s_goto_count++].lbl_id;
}

void register_builtins(void)
{
    static const char * const bn[] = {
        "putchar", "puts", "getchar", "bdos", "inp", "outp",
        "print_int", "print_uint", "print_hex", "print_long",
        "print_ulong", 0
    };
    static const unsigned char bt[] = {
        TY_INT, TY_INT, TY_INT, TY_INT, TY_UINT, TY_VOID,
        TY_VOID, TY_VOID, TY_VOID, TY_VOID, TY_VOID
    };
    static const unsigned char np[] = {
        1, 1, 0, 2, 1, 2, 1, 1, 1, 1, 1
    };
    unsigned int i;
    for (i = 0; bn[i]; i++) {
        Sym *s = sym_add(bn[i], bt[i], SC_BUILTIN);
        s->nparams = np[i];
        if (i >= 9) s->p_long_mask = 1;
    }
}

static void emit_adjust_sp(int delta)
{
    if (delta == 0) return;
    if (delta == 2) { io_puts("\tPOP\tBC\n"); return; }
    if (delta == 4) { io_puts("\tPOP\tBC\n\tPOP\tBC\n"); return; }
    io_puts("\tLD\tHL, ");
    io_put_hex4((unsigned int)delta & 0xFFFF);
    io_puts("\n\tADD\tHL, SP\n\tLD\tSP, HL\n");
}

static void parse_stmt(void);

static void parse_static_init(Sym *s, unsigned int t)
{
    if (lex_match(TOK_LBRACK)) {
        unsigned int alen = 0;
        if (g_tok != TOK_RBRACK) alen = (unsigned int)parse_const_expr();
        lex_expect(TOK_RBRACK);
        s->type = ty_ptr_to(t) | TY_ARRAY;
        s->arr_len = alen;
    } else if (lex_match(TOK_ASSIGN)) {
        s->fn_flags |= FN_DEFINED | FN_HAS_INIT;
        if (g_tok == TOK_STR) s->init_str = parse_string_lit();
        else s->init_val = parse_const_expr();
    }
}

static void make_static_local_name(char *dst, const char *name)
{
    unsigned int id = new_label();
    dst[0] = 'S';
    dst[1] = (char)('A' + (id & 15));
    dst[2] = (char)('A' + ((id >> 4) & 15));
    dst[3] = '_';
    cz_strcpy(dst + 4, name, MAX_IDENT - 4);
}

static void parse_local_decl(void)
{
    unsigned int base_t, t, arr_len, bytes;
    unsigned char sc, fnf;
    char name[MAX_IDENT];

    if (lex_match(TOK_TYPEDEF)) {
        t = parse_type_spec(0);
        if (g_tok == TOK_IDENT) { typedef_add(g_tok_str, t); lex_next(); }
        lex_expect(TOK_SEMI);
        return;
    }

    base_t = parse_base_type(&sc, &fnf);
    if (lex_match(TOK_SEMI)) return;

    for (;;) {
        t = parse_ptr_stars(base_t);
        if (g_tok == TOK_LPAREN) {
            lex_next(); lex_expect(TOK_STAR);
            t = parse_fnptr_decl(name);
        } else if (g_tok == TOK_IDENT) {
            cz_strcpy(name, g_tok_str, MAX_IDENT);
            lex_next();
        } else {
            io_err_msg("local");
            break;
        }

        if (fnf & FN_STATIC) {
            char sname[MAX_IDENT];
            Sym *gs;
            make_static_local_name(sname, name);
            gs = sym_add(sname, t, SC_GLOBAL);
            gs->fn_flags |= FN_STATIC | FN_DEFINED;
            parse_static_init(gs, t);
            local_add(name, gs->type, SC_STATIC_LOC, (int)(gs - g_syms),
                      gs->arr_len);
            if (!lex_match(TOK_COMMA)) break;
            continue;
        }

        arr_len = 0;
        if (lex_match(TOK_LBRACK)) {
            arr_len = (unsigned int)parse_const_expr();
            lex_expect(TOK_RBRACK);
            t = ty_ptr_to(t) | TY_ARRAY;
            bytes = arr_len * ty_elem_size(t);
            if (bytes == 0) bytes = 1;
            g_local_bytes += (int)bytes;
            local_add(name, t, SC_LOCAL, -g_local_bytes, arr_len);
            emit_adjust_sp(-(int)bytes);
        } else if (ty_is_struct(t)) {
            bytes = ty_size(t);
            if (bytes == 0) bytes = 1;
            g_local_bytes += (int)bytes;
            local_add(name, t, SC_LOCAL, -g_local_bytes, 0);
            emit_adjust_sp(-(int)bytes);
        } else if (ty_is_long(t)) {
            g_local_bytes += 4;
            local_add(name, t, SC_LOCAL, -g_local_bytes, 0);
            if (lex_match(TOK_ASSIGN)) {
                unsigned int rt = parse_assign();
                if (!ty_is_long(rt)) emit_widen_to_long(rt);
            }
            emit_push_dehl();
        } else {
            g_local_bytes += 2;
            local_add(name, t, SC_LOCAL, -g_local_bytes, 0);
            if (lex_match(TOK_ASSIGN)) {
                unsigned int rt = parse_assign();
                emit_narrow_type(t, rt);
            }
            emit_push_hl();
        }
        if (!lex_match(TOK_COMMA)) break;
    }
    lex_expect(TOK_SEMI);
}

static void leave_scope(unsigned int saved_lc, int saved_lb)
{
    if (g_local_bytes > saved_lb) {
        emit_adjust_sp(g_local_bytes - saved_lb);
        g_local_bytes = saved_lb;
    }
    g_local_count = saved_lc;
}

static void parse_block(int is_func_body)
{
    unsigned int saved_lc = g_local_count;
    int saved_lb = g_local_bytes;

    lex_expect(TOK_LBRACE);
    while (g_tok != TOK_RBRACE && g_tok != TOK_EOF) {
        if (is_type_token(g_tok)) parse_local_decl();
        else parse_stmt();
    }
    lex_expect(TOK_RBRACE);

    if (!is_func_body) leave_scope(saved_lc, saved_lb);
    else g_local_count = saved_lc;
}

static void emit_test_cond_jz(unsigned int t, unsigned int lbl)
{
    emit_test_hl(t);
    emit_jp("Z", lbl);
}

static void push_loop(unsigned int brk, unsigned int cnt, unsigned char sw)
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
    unsigned int i;

    lex_expect(TOK_LPAREN);
    parse_expr();
    lex_expect(TOK_RPAREN);
    emit_jp(0, l_disp);

    s_def_lbl = 0; s_in_switch = 1;
    push_loop(l_end, 0, 1);
    parse_stmt();
    if (s_loop_sp > 0) s_loop_sp--;
    emit_jp(0, l_end);

    emit_label(l_disp);
    emit_ex_de_hl();
    for (i = saved_cnt; i < s_case_count; i++) {
        emit_ld_hl_num(s_case_vals[i]);
        io_puts("\tOR\tA\n\tSBC\tHL, DE\n");
        emit_jp("Z", s_case_lbls[i]);
    }
    if (s_def_lbl) emit_jp(0, s_def_lbl);
    emit_label(l_end);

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
    emit_label(l_cond);
    if (g_tok != TOK_SEMI) emit_test_cond_jz(parse_expr(), l_end);
    lex_expect(TOK_SEMI);
    emit_jp(0, l_body);
    emit_label(l_step);
    if (g_tok != TOK_RPAREN) parse_expr();
    lex_expect(TOK_RPAREN);
    emit_jp(0, l_cond);
    emit_label(l_body);
    push_loop(l_end, l_step, 0);
    parse_stmt();
    if (s_loop_sp > 0) s_loop_sp--;
    emit_jp(0, l_step);
    emit_label(l_end);
    leave_scope(saved_lc, saved_lb);
}

static void parse_stmt(void)
{
    if (g_tok == TOK_LBRACE) { parse_block(0); return; }
    if (lex_match(TOK_SEMI)) return;

    if (lex_match(TOK_CASE)) {
        int cv = (int)parse_const_expr();
        lex_expect(TOK_COLON);
        if (!s_in_switch) io_err_msg("case");
        else if (s_case_count < MAX_CASES) {
            unsigned int lbl = new_label();
            s_case_vals[s_case_count] = cv;
            s_case_lbls[s_case_count++] = lbl;
            emit_label(lbl);
        }
        return;
    }
    if (lex_match(TOK_DEFAULT)) {
        lex_expect(TOK_COLON);
        if (!s_in_switch) io_err_msg("default");
        else { s_def_lbl = new_label(); emit_label(s_def_lbl); }
        return;
    }
    if (lex_match(TOK_SWITCH)) { parse_switch_stmt(); return; }
    if (lex_match(TOK_GOTO)) {
        if (g_tok == TOK_IDENT) {
            unsigned int lbl = goto_find_or_add(g_tok_str);
            lex_next();
            emit_jp(0, lbl);
        } else {
            io_err_msg("goto");
        }
        lex_expect(TOK_SEMI);
        return;
    }
    if (lex_match(TOK_IF)) {
        unsigned int l_else = new_label(), ct;
        lex_expect(TOK_LPAREN); ct = parse_expr(); lex_expect(TOK_RPAREN);
        emit_test_cond_jz(ct, l_else);
        parse_stmt();
        if (lex_match(TOK_ELSE)) {
            unsigned int l_end = new_label();
            emit_jp(0, l_end);
            emit_label(l_else);
            parse_stmt();
            emit_label(l_end);
        } else {
            emit_label(l_else);
        }
        return;
    }
    if (lex_match(TOK_WHILE)) {
        unsigned int l_top = new_label(), l_end = new_label(), ct;
        lex_expect(TOK_LPAREN);
        emit_label(l_top);
        ct = parse_expr();
        lex_expect(TOK_RPAREN);
        emit_test_cond_jz(ct, l_end);
        push_loop(l_end, l_top, 0);
        parse_stmt();
        if (s_loop_sp > 0) s_loop_sp--;
        emit_jp(0, l_top);
        emit_label(l_end);
        return;
    }
    if (lex_match(TOK_DO)) {
        unsigned int l_top = new_label(), l_cnt = new_label();
        unsigned int l_end = new_label(), ct;
        emit_label(l_top);
        push_loop(l_end, l_cnt, 0);
        parse_stmt();
        if (s_loop_sp > 0) s_loop_sp--;
        emit_label(l_cnt);
        lex_expect(TOK_WHILE); lex_expect(TOK_LPAREN);
        ct = parse_expr();
        lex_expect(TOK_RPAREN); lex_expect(TOK_SEMI);
        emit_test_hl(ct);
        emit_jp("NZ", l_top);
        emit_label(l_end);
        return;
    }
    if (lex_match(TOK_FOR)) { parse_for_stmt(); return; }
    if (lex_match(TOK_BREAK)) {
        lex_expect(TOK_SEMI);
        if (s_loop_sp == 0) io_err_msg("break");
        else {
            int d = g_local_bytes - s_loop_lbytes[s_loop_sp - 1];
            if (d > 0) emit_adjust_sp(d);
            emit_jp(0, s_loop_brk[s_loop_sp - 1]);
        }
        return;
    }
    if (lex_match(TOK_CONTINUE)) {
        int idx = (int)s_loop_sp - 1;
        lex_expect(TOK_SEMI);
        while (idx >= 0 && s_loop_is_sw[idx]) idx--;
        if (idx < 0) io_err_msg("cont");
        else {
            int d = g_local_bytes - s_loop_lbytes[idx];
            if (d > 0) emit_adjust_sp(d);
            emit_jp(0, s_loop_cnt[idx]);
        }
        return;
    }
    if (lex_match(TOK_RETURN)) {
        if (g_tok != TOK_SEMI) {
            unsigned int rt = parse_expr();
            if (ty_is_long(g_cur_ret_type) && !ty_is_long(rt)) {
                emit_widen_to_long(rt);
            } else {
                emit_narrow_type(g_cur_ret_type, rt);
            }
        }
        lex_expect(TOK_SEMI);
        emit_jp(0, g_cur_ret_lbl);
        return;
    }
    if (g_tok == TOK_IDENT) {
        static char s_lname[MAX_IDENT];
        cz_strcpy(s_lname, g_tok_str, MAX_IDENT);
        lex_next();
        if (lex_match(TOK_COLON)) {
            emit_label(goto_find_or_add(s_lname));
            return;
        }
        lex_unget(TOK_IDENT, s_lname, 0);
    }

    parse_expr();
    lex_expect(TOK_SEMI);
}

static void parse_one_param(unsigned int *ptypes, char pnames[][MAX_IDENT],
                            unsigned int *np, unsigned int pt)
{
    if (*np >= MAX_PARAMS) return;
    if (g_tok == TOK_LPAREN) {
        lex_next(); lex_expect(TOK_STAR);
        pt = parse_fnptr_decl(pnames[*np]);
    } else if (g_tok == TOK_IDENT) {
        cz_strcpy(pnames[*np], g_tok_str, MAX_IDENT);
        lex_next();
    } else {
        pnames[*np][0] = 0;
    }
    if (lex_match(TOK_LBRACK)) {
        lex_expect(TOK_RBRACK);
        pt = ty_ptr_to(pt);
    }
    ptypes[(*np)++] = pt;
}

static void parse_func_def(Sym *fn, unsigned char fn_flags)
{
    unsigned int ptypes[MAX_PARAMS];
    char pnames[MAX_PARAMS][MAX_IDENT];
    unsigned int np = 0, i, total_pbytes = 0, cum = 0;
    unsigned char lmask = 0;
    unsigned char is_main = 0;

    lex_next();
    if (g_tok != TOK_RPAREN) {
        if (g_tok == TOK_VOID) {
            lex_next();
            if (g_tok != TOK_RPAREN) {
                unsigned int pt = parse_ptr_stars(TY_VOID);
                parse_one_param(ptypes, pnames, &np, pt);
                while (lex_match(TOK_COMMA)) {
                    if (lex_match(TOK_ELLIPSIS)) {
                        fn_flags |= FN_VARARG;
                        break;
                    }
                    parse_one_param(ptypes, pnames, &np, parse_type_spec(0));
                }
            }
        } else {
            for (;;) {
                if (lex_match(TOK_ELLIPSIS)) {
                    fn_flags |= FN_VARARG;
                    break;
                }
                parse_one_param(ptypes, pnames, &np, parse_type_spec(0));
                if (!lex_match(TOK_COMMA)) break;
            }
        }
    }
    lex_expect(TOK_RPAREN);

    for (i = 0; i < np; i++) {
        if (ty_is_long(ptypes[i])) {
            lmask |= (unsigned char)(1U << i);
            total_pbytes += 4;
        } else {
            total_pbytes += 2;
        }
    }

    if (fn->sclass != SC_BUILTIN) fn->sclass = SC_FUNC;
    fn->nparams = (unsigned char)np;
    fn->fn_flags |= fn_flags | FN_DECLARED;
    fn->p_long_mask = lmask;

    if (lex_match(TOK_SEMI)) return;

    fn->sclass = SC_FUNC;
    fn->fn_flags |= FN_DEFINED;
    g_local_count = 0;
    g_local_bytes = 0;
    s_goto_count = 0;
    g_cur_ret_type = fn->type;
    g_cur_ret_lbl = new_label();
    g_cur_fn_flags = fn->fn_flags;
    g_cur_fn_name = fn->name;
    is_main = (cz_strcmp(fn->name, "main") == 0);

    emit_fn_label(fn->name);
    if (fn->fn_flags & FN_NAKED) {
        parse_block(1);
        emit_label(g_cur_ret_lbl);
        g_local_count = 0; g_local_bytes = 0;
        g_cur_fn_name = 0;
        return;
    }

    io_puts("\tPUSH\tIX\n\tLD\tIX, 0\n\tADD\tIX, SP\n");
    if ((fn->fn_flags & FN_FASTCALL) && np == 1) {
        g_local_bytes = 2;
        local_add(pnames[0], ptypes[0], SC_PARAM, -2, 0);
        emit_push_hl();
    } else {
        for (i = 0; i < np; i++) {
            unsigned int psz = ty_is_long(ptypes[i]) ? 4 : 2;
            cum += psz;
            local_add(pnames[i], ptypes[i], SC_PARAM,
                      4 + (int)(total_pbytes - cum), 0);
        }
        if (g_reloc_mode && is_main && np >= 1) {
            g_need_argv = 1;
            io_puts("\tCALL\t__cz_argv\n");
            if (np == 1) {
                io_puts("\tLD\t(IX+4), L\n\tLD\t(IX+5), H\n");
            } else {
                io_puts("\tLD\t(IX+6), L\n\tLD\t(IX+7), H\n"
                        "\tLD\t(IX+4), E\n\tLD\t(IX+5), D\n");
            }
        }
    }

    parse_block(1);

    if (is_main && fn->type != TY_VOID) {
        emit_ld_hl_0();
    }
    emit_label(g_cur_ret_lbl);
    io_puts("\tLD\tSP, IX\n\tPOP\tIX\n\tRET\n");
    g_local_count = 0;
    g_local_bytes = 0;
    g_cur_fn_name = 0;
}

void parse_translation_unit(void)
{
    unsigned int base_t, t;
    unsigned char sc, fnf;
    char name[MAX_IDENT];
    Sym *s;

    while (g_tok != TOK_EOF) {
        if (lex_match(TOK_SEMI)) continue;

        if (lex_match(TOK_TYPEDEF)) {
            t = parse_type_spec(0);
            if (g_tok == TOK_IDENT) { typedef_add(g_tok_str, t); lex_next(); }
            lex_expect(TOK_SEMI);
            continue;
        }

        base_t = parse_base_type(&sc, &fnf);
        if (lex_match(TOK_SEMI)) continue;
        t = parse_ptr_stars(base_t);
        if (g_tok == TOK_LPAREN) {
            lex_next(); lex_expect(TOK_STAR);
            t = parse_fnptr_decl(name);
        } else if (g_tok == TOK_IDENT) {
            cz_strcpy(name, g_tok_str, MAX_IDENT);
            lex_next();
        } else {
            io_err_msg("decl");
            lex_next();
            continue;
        }

        if (g_tok == TOK_LPAREN) {
            s = sym_add(name, t, SC_FUNC);
            parse_func_def(s, fnf);
            continue;
        }

        for (;;) {
            s = sym_add(name, t, SC_GLOBAL);
            s->fn_flags |= fnf;
            if (!(fnf & FN_EXTERN)) s->fn_flags |= FN_DEFINED;
            parse_static_init(s, t);
            if (!lex_match(TOK_COMMA)) break;
            t = parse_ptr_stars(base_t);
            if (g_tok == TOK_LPAREN) {
                lex_next(); lex_expect(TOK_STAR);
                t = parse_fnptr_decl(name);
            } else if (g_tok == TOK_IDENT) {
                cz_strcpy(name, g_tok_str, MAX_IDENT);
                lex_next();
            } else {
                io_err_msg("glob");
                break;
            }
        }
        lex_expect(TOK_SEMI);
    }
}
