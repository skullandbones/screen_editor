/*
 * cz80_expr.c - Compact Phase 2 Expression Parser & Codegen for SEZCC1
 * Supports 8/16/32-bit ops, struct/union . and ->, enum, typedef, fnptrs.
 */

#include "cz80_defs.h"

static unsigned int parse_assign_tail(unsigned int lt, LVal *lv);

static unsigned int parse_unary(LVal *lv);
static unsigned int parse_postfix_tail(unsigned int t, LVal *lv);
static unsigned int parse_binary_tail(unsigned int lt);

static void emit_call(const char *fn)
{
    io_puts("\tCALL\t");
    io_puts(fn);
    io_putc('\n');
}

static void emit_bit16(const char *op)
{
    io_puts("\tPOP\tDE\n\tLD\tA, L\n\t");
    io_puts(op);
    io_puts("\tE\n\tLD\tL, A\n\tLD\tA, H\n\t");
    io_puts(op);
    io_puts("\tD\n\tLD\tH, A\n");
}

int is_type_token(unsigned char tok)
{
    unsigned int td;
    if ((tok >= TOK_BOOL && tok <= TOK_TYPEDEF) ||
        tok == TOK_FASTCALL || tok == TOK_NAKED) {
        return 1;
    }
    if (tok == TOK_IDENT && typedef_find(g_tok_str, &td)) {
        return 1;
    }
    return 0;
}

unsigned int parse_base_type(unsigned char *out_sc, unsigned char *out_fn)
{
    unsigned int base = TY_INT;
    unsigned int flags = 0;
    unsigned char seen_base = 0;
    unsigned char sc = SC_NONE;
    unsigned char fnf = 0;
    unsigned int td;

    for (;;) {
        if (g_tok == TOK_STATIC) { sc = SC_GLOBAL; fnf |= FN_STATIC; }
        else if (g_tok == TOK_EXTERN) { sc = SC_GLOBAL; fnf |= FN_EXTERN; }
        else if (g_tok == TOK_CONST) flags |= TY_CONST;
        else if (g_tok == TOK_VOLATILE) flags |= TY_VOLATILE;
        else if (g_tok == TOK_INLINE || g_tok == TOK_RESTRICT) { }
        else if (g_tok == TOK_FASTCALL) fnf |= FN_FASTCALL;
        else if (g_tok == TOK_NAKED) fnf |= FN_NAKED;
        else if (g_tok == TOK_UNSIGNED) flags |= TY_UNSIGNED;
        else if (g_tok == TOK_SIGNED) flags &= ~TY_UNSIGNED;
        else if (g_tok == TOK_BOOL) {
            base = TY_BOOL | TY_UNSIGNED;
            seen_base = 1;
        }
        else if (g_tok == TOK_CHAR) { base = TY_CHAR; seen_base = 1; }
        else if (g_tok == TOK_INT || g_tok == TOK_SHORT) {
            if (!seen_base) base = TY_INT;
            seen_base = 1;
        } else if (g_tok == TOK_LONG) { base = TY_LONG; seen_base = 1; }
        else if (g_tok == TOK_VOID) { base = TY_VOID; seen_base = 1; }
        else if (g_tok == TOK_STRUCT || g_tok == TOK_UNION) {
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
                   typedef_find(g_tok_str, &td)) {
            base = td;
            seen_base = 1;
        } else {
            break;
        }
        lex_next();
    }
    if (!seen_base) base = TY_INT;
    if (out_sc) *out_sc = sc;
    if (out_fn) *out_fn = fnf;
    return base | flags;
}

unsigned int parse_ptr_stars(unsigned int t)
{
    while (lex_match(TOK_STAR)) {
        t = ty_ptr_to(t);
        while (g_tok == TOK_CONST || g_tok == TOK_VOLATILE ||
               g_tok == TOK_RESTRICT) lex_next();
    }
    return t;
}

unsigned int parse_type_spec(unsigned char *out_sc)
{
    return parse_ptr_stars(parse_base_type(out_sc, 0));
}

static unsigned int common_type(unsigned int a, unsigned int b)
{
    if (ty_ptr_depth(a) > 0) return a;
    if (ty_ptr_depth(b) > 0) return b;
    if (ty_is_long(a) || ty_is_long(b)) {
        return (ty_is_unsigned(a) || ty_is_unsigned(b)) ? TY_ULONG : TY_LONG;
    }
    return (ty_is_unsigned(a) || ty_is_unsigned(b)) ? TY_UINT : TY_INT;
}

static void emit_scale_hl(unsigned int sz)
{
    if (sz <= 1) return;
    if (sz == 2) { io_puts("\tADD\tHL, HL\n"); return; }
    if (sz == 4) { io_puts("\tADD\tHL, HL\n\tADD\tHL, HL\n"); return; }
    io_puts("\tPUSH\tDE\n\tLD\tDE, ");
    io_put_hex4(sz);
    io_putc('\n');
    g_rt_used |= RT_MUL16;
    emit_call("__cz_mul16");
    io_puts("\tPOP\tDE\n");
}

static void emit_scale_de(unsigned int sz)
{
    if (sz <= 1) return;
    emit_ex_de_hl();
    emit_scale_hl(sz);
    emit_ex_de_hl();
}

static void push_val(unsigned int t)
{
    if (ty_is_long(t)) emit_push_dehl();
    else emit_push_hl();
}

static void promote_binary_long(unsigned int lt, unsigned int rt)
{
    if (!ty_is_long(lt)) {
        g_rt_used2 |= RT2_LPROM;
        emit_call(ty_is_unsigned(lt) ? "__cz_prom_u" : "__cz_prom_s");
    }
    if (!ty_is_long(rt)) emit_widen_to_long(rt);
}

static void mark_builtin_rt(const char *name)
{
    if (cz_strcmp(name, "putchar") == 0)          g_rt_used |= RT_PUTCHAR;
    else if (cz_strcmp(name, "puts") == 0)        g_rt_used |= RT_PUTS;
    else if (cz_strcmp(name, "getchar") == 0)     g_rt_used |= RT_GETCHAR;
    else if (cz_strcmp(name, "bdos") == 0)        g_rt_used |= RT_BDOS;
    else if (cz_strcmp(name, "print_int") == 0)   g_rt_used |= RT_PRINT_INT;
    else if (cz_strcmp(name, "print_uint") == 0)  g_rt_used |= RT_PRINT_UINT;
    else if (cz_strcmp(name, "print_hex") == 0)   g_rt_used |= RT_PRINT_HEX;
    else if (cz_strcmp(name, "print_long") == 0)  g_rt_used2 |= RT2_PRINT_LONG;
    else if (cz_strcmp(name, "print_ulong") == 0) g_rt_used2 |= RT2_PRINT_ULONG;
    else if (cz_strcmp(name, "inp") == 0)         g_rt_used2 |= RT2_INP;
    else if (cz_strcmp(name, "outp") == 0)        g_rt_used2 |= RT2_OUTP;
}

static void emit_clean_stack(unsigned int bytes, unsigned int ret_t)
{
    unsigned int i;
    if (bytes == 0) return;
    if (bytes <= 6) {
        for (i = 0; i < bytes; i += 2) io_puts("\tPOP\tBC\n");
        return;
    }
    if (ty_is_long(ret_t)) {
        io_puts("\tLD\tB, H\n\tLD\tC, L\n\tLD\tHL, ");
        io_put_udec(bytes);
        io_puts("\n\tADD\tHL, SP\n\tLD\tSP, HL\n\tLD\tH, B\n\tLD\tL, C\n");
    } else {
        io_puts("\tEX\tDE, HL\n\tLD\tHL, ");
        io_put_udec(bytes);
        io_puts("\n\tADD\tHL, SP\n\tLD\tSP, HL\n\tEX\tDE, HL\n");
    }
}

static unsigned int parse_call(const char *name, Sym *s)
{
    unsigned int pbytes = 0;
    unsigned int arg_idx = 0;
    unsigned int is_fc = (s && (s->fn_flags & FN_FASTCALL));
    unsigned int is_va = (s && (s->fn_flags & FN_VARARG));
    unsigned int ret_t = s ? s->type : TY_INT;

    lex_next();
    if (g_tok != TOK_RPAREN) {
        for (;;) {
            unsigned int at = parse_assign();
            if (is_fc && arg_idx == 0) {
                /* 1-arg __fastcall in HL */
            } else if ((s && arg_idx < 8 &&
                        (s->p_long_mask & (1U << arg_idx))) ||
                       ((!s || (is_va && arg_idx >= s->nparams)) &&
                        ty_is_long(at))) {
                emit_widen_to_long(at);
                io_puts("\tPUSH\tDE\n\tPUSH\tHL\n");
                pbytes += 4;
            } else {
                io_puts("\tPUSH\tHL\n");
                pbytes += 2;
            }
            arg_idx++;
            if (!lex_match(TOK_COMMA)) break;
        }
    }
    lex_expect(TOK_RPAREN);

    if (s && s->sclass == SC_BUILTIN) mark_builtin_rt(name);
    if (is_va) emit_ld_hl_num((int)pbytes);
    io_puts("\tCALL\t_");
    io_puts(name);
    io_putc('\n');
    emit_clean_stack(pbytes, ret_t);
    return ret_t;
}

static unsigned int parse_indirect_call(void)
{
    unsigned int pbytes = 0;

    lex_next();
    if (g_tok != TOK_RPAREN) {
        for (;;) {
            unsigned int at = parse_assign();
            if (ty_is_long(at)) {
                io_puts("\tPUSH\tDE\n\tPUSH\tHL\n");
                pbytes += 4;
            } else {
                io_puts("\tPUSH\tHL\n");
                pbytes += 2;
            }
            if (!lex_match(TOK_COMMA)) break;
        }
    }
    lex_expect(TOK_RPAREN);

    io_puts("\tLD\tHL, ");
    io_put_udec(pbytes);
    io_puts("\n\tADD\tHL, SP\n\tLD\tE, (HL)\n\tINC\tHL\n"
            "\tLD\tD, (HL)\n\tEX\tDE, HL\n");
    g_rt_used |= RT_CALL_HL;
    emit_call("__cz_call_hl");
    emit_clean_stack(pbytes + 2, TY_INT);
    return TY_INT;
}

static void lval_from_local(LVal *lv, LocalSym *ls)
{
    if (ls->sclass == SC_STATIC_LOC) {
        lv->kind = LV_GLOBAL;
        cz_strcpy(lv->name, g_syms[ls->offset].name, MAX_IDENT);
    } else {
        lv->kind = LV_LOCAL;
        lv->offset = ls->offset;
    }
    lv->type = ls->type;
}

static unsigned int emit_str_ref(int sid)
{
    io_puts("\tLD\tHL, _S");
    io_put_udec((unsigned int)sid);
    io_putc('\n');
    return ty_ptr_to(TY_CHAR);
}

static unsigned int parse_primary(LVal *lv)
{
    lv->kind = LV_NONE;
    lv->type = TY_INT;

    if (g_tok == TOK_NUM) {
        unsigned int nt;
        if (g_tok_is_long) {
            nt = g_tok_is_unsigned ? TY_ULONG : TY_LONG;
            emit_ld_dehl_long(g_tok_val);
        } else {
            nt = g_tok_is_unsigned ? TY_UINT : TY_INT;
            emit_ld_hl_num((int)g_tok_val);
        }
        lex_next();
        return nt;
    }

    if (g_tok == TOK_STR) {
        return emit_str_ref(parse_string_lit());
    }

    if (g_tok == TOK_IDENT) {
        char name[MAX_IDENT];
        LocalSym *ls;
        Sym *gs;
        int ev;

        cz_strcpy(name, g_tok_str, MAX_IDENT);
        lex_next();

        if (g_tok == TOK_LPAREN) {
            ls = local_find(name);
            if (ls && (ls->type & TY_BASE_MASK) == TY_FUNCPTR) {
                lval_from_local(lv, ls);
                emit_load_lval(lv); lv->kind = LV_NONE;
                emit_push_hl();
                return parse_indirect_call();
            }
            gs = sym_find(name);
            if (gs && gs->sclass == SC_GLOBAL &&
                (gs->type & TY_BASE_MASK) == TY_FUNCPTR) {
                lv->kind = LV_GLOBAL;
                cz_strcpy(lv->name, gs->name, MAX_IDENT);
                lv->type = gs->type;
                emit_load_lval(lv); lv->kind = LV_NONE;
                emit_push_hl();
                return parse_indirect_call();
            }
            if (!gs) {
                io_err_sym("undef fn", name);
            } else if (gs->sclass == SC_BUILTIN &&
                       !(gs->fn_flags & FN_DECLARED)) {
                if (g_c99_implicit == 2) {
                    io_err_sym("implicit decl", name);
                } else if (g_c99_implicit == 1) {
                    io_warn_sym("implicit decl", name);
                    gs->fn_flags |= FN_DECLARED;
                }
            }
            return parse_call(name, gs);
        }

        if (g_cur_fn_name && cz_strcmp(name, "__func__") == 0) {
            return emit_str_ref(add_string_lit(g_cur_fn_name)) | TY_CONST;
        }

        if (enum_find(name, &ev)) {
            emit_ld_hl_num(ev);
            return TY_INT;
        }

        ls = local_find(name);
        if (ls) {
            lval_from_local(lv, ls);
            if (ls->type & TY_ARRAY) {
                lv->type = ls->type & ~TY_ARRAY;
                emit_addr_lval(lv); lv->kind = LV_NONE;
                return lv->type;
            }
            return ls->type;
        }

        gs = sym_find(name);
        if (!gs) {
            io_err_sym("undef", name);
            emit_ld_hl_num(0);
            return TY_INT;
        }
        if (gs->sclass == SC_FUNC || gs->sclass == SC_BUILTIN) {
            if (gs->sclass == SC_BUILTIN) mark_builtin_rt(gs->name);
            io_puts("\tLD\tHL, _"); io_puts(gs->name); io_putc('\n');
            return TY_FUNCPTR;
        }
        lv->kind = LV_GLOBAL;
        cz_strcpy(lv->name, gs->name, MAX_IDENT);
        if (gs->type & TY_ARRAY) {
            lv->type = gs->type & ~TY_ARRAY;
            emit_addr_lval(lv); lv->kind = LV_NONE;
            return lv->type;
        }
        lv->type = gs->type;
        return gs->type;
    }

    if (lex_match(TOK_LPAREN)) {
        unsigned int t = parse_expr();
        lex_expect(TOK_RPAREN);
        return t;
    }

    io_err_msg("expr");
    lex_next();
    return TY_INT;
}

static void emit_incdec(LVal *lv, int is_inc, int is_post)
{
    unsigned int step = (ty_ptr_depth(lv->type) > 0)
                        ? ty_elem_size(lv->type) : 1;

    if (ty_is_long(lv->type)) {
        if (lv->kind == LV_INDIRECT) emit_push_hl();
        emit_load_lval(lv);
        if (is_post) emit_push_dehl();
        emit_push_dehl();
        emit_ld_dehl_long(1L);
        if (is_inc) { g_rt_used2 |= RT2_LADD; emit_call("__cz_ladd"); }
        else { g_rt_used2 |= RT2_LSUB; emit_call("__cz_lsub"); }
        if (lv->kind == LV_INDIRECT && is_post) {
            emit_push_dehl();
            io_puts("\tLD\tHL, 8\n\tADD\tHL, SP\n"
                    "\tLD\tC, (HL)\n\tINC\tHL\n\tLD\tB, (HL)\n"
                    "\tPOP\tHL\n\tPOP\tDE\n\tPUSH\tBC\n");
            emit_store_lval(lv);
            io_puts("\tPOP\tHL\n\tPOP\tDE\n\tPOP\tBC\n");
            return;
        }
        emit_store_lval(lv);
        if (is_post) io_puts("\tPOP\tHL\n\tPOP\tDE\n");
        return;
    }

    if (lv->kind == LV_INDIRECT) {
        emit_push_hl();
        emit_load_lval(lv);
        if (is_post) {
            io_puts("\tEX\tDE, HL\n\tPOP\tBC\n\tPUSH\tDE\n"
                    "\tPUSH\tBC\n\tEX\tDE, HL\n");
        }
    } else {
        emit_load_lval(lv);
        if (is_post) emit_push_hl();
    }
    if (is_inc) {
        emit_add_hl_const(step);
    } else {
        io_puts("\tLD\tDE, "); io_put_hex4(step);
        io_puts("\n\tOR\tA\n\tSBC\tHL, DE\n");
    }
    emit_narrow_type(lv->type, lv->type);
    emit_store_lval(lv);
    if (is_post) io_puts("\tPOP\tHL\n");
}

static unsigned int parse_member_access(unsigned int t, LVal *lv,
                                        int is_arrow)
{
    unsigned int tag;
    FieldDef *f;
    char fname[MAX_IDENT];

    if (g_tok != TOK_IDENT) { io_err_msg("member"); return TY_INT; }
    cz_strcpy(fname, g_tok_str, MAX_IDENT);
    lex_next();

    if (is_arrow) {
        if (lv->kind != LV_NONE) emit_load_lval(lv);
        t = ty_deref(t);
        lv->kind = LV_INDIRECT;
    } else if (lv->kind == LV_GLOBAL) {
        emit_addr_lval(lv);
        lv->kind = LV_INDIRECT;
    }

    if (!ty_is_struct(t)) { io_err_msg("struct"); return TY_INT; }
    tag = ty_struct_tag(t);
    f = field_find(tag, fname);
    if (!f) { io_err_sym("member", fname); return TY_INT; }

    if (lv->kind == LV_LOCAL) {
        lv->offset += (int)f->offset;
    } else {
        emit_add_hl_const(f->offset);
        lv->kind = LV_INDIRECT;
    }
    lv->type = f->type;
    if (f->arr_len > 0) {
        if (lv->kind != LV_INDIRECT) emit_addr_lval(lv);
        lv->kind = LV_NONE;
        return f->type & ~TY_ARRAY;
    }
    return f->type;
}

static unsigned int parse_postfix_tail(unsigned int t, LVal *lv)
{
    for (;;) {
        if (lex_match(TOK_LBRACK)) {
            if (lv->kind != LV_NONE) { emit_load_lval(lv); lv->kind = LV_NONE; }
            emit_push_hl();
            parse_expr();
            lex_expect(TOK_RBRACK);
            emit_scale_hl(ty_elem_size(t));
            io_puts("\tPOP\tDE\n\tADD\tHL, DE\n");
            t = ty_deref(t);
            lv->kind = LV_INDIRECT;
            lv->type = t;
        } else if (lex_match(TOK_DOT)) {
            t = parse_member_access(t, lv, 0);
        } else if (lex_match(TOK_ARROW)) {
            t = parse_member_access(t, lv, 1);
        } else if (g_tok == TOK_LPAREN && (t & TY_BASE_MASK) == TY_FUNCPTR) {
            if (lv->kind != LV_NONE) { emit_load_lval(lv); lv->kind = LV_NONE; }
            emit_push_hl();
            t = parse_indirect_call();
        } else if (g_tok == TOK_INC || g_tok == TOK_DEC) {
            int is_inc = (g_tok == TOK_INC);
            lex_next();
            if (lv->kind == LV_NONE) io_err_msg("lval");
            else { emit_incdec(lv, is_inc, 1); lv->kind = LV_NONE; }
        } else {
            break;
        }
    }
    return t;
}

static unsigned int parse_assign_tail(unsigned int lt, LVal *lv);

static unsigned int parse_unary(LVal *lv)
{
    unsigned int t;
    lv->kind = LV_NONE;

    if (g_tok == TOK_LPAREN) {
        lex_next();
        if (is_type_token(g_tok)) {
            unsigned int dst_t = parse_type_spec(0);
            lex_expect(TOK_RPAREN);
            t = parse_unary(lv);
            if (lv->kind != LV_NONE) { emit_load_lval(lv); lv->kind = LV_NONE; }
            if (ty_is_long(dst_t) && !ty_is_long(t)) emit_widen_to_long(t);
            else emit_narrow_type(dst_t, t);
            return dst_t;
        }
        t = parse_unary(lv);
        if (g_tok == TOK_RPAREN) {
            lex_next();
            return parse_postfix_tail(t, lv);
        }
        t = parse_assign_tail(t, lv);
        lv->kind = LV_NONE;
        while (lex_match(TOK_COMMA)) t = parse_assign();
        lex_expect(TOK_RPAREN);
        return parse_postfix_tail(t, lv);
    }

    if (lex_match(TOK_PLUS)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) { emit_load_lval(lv); lv->kind = LV_NONE; }
        return t;
    }
    if (lex_match(TOK_MINUS)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) { emit_load_lval(lv); lv->kind = LV_NONE; }
        if (ty_is_long(t)) {
            g_rt_used2 |= RT2_LNEG;
            emit_call("__cz_lneg");
            return t;
        }
        io_puts("\tXOR\tA\n\tSUB\tL\n\tLD\tL, A\n"
                "\tSBC\tA, A\n\tSUB\tH\n\tLD\tH, A\n");
        return TY_INT;
    }
    if (lex_match(TOK_TILDE)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) { emit_load_lval(lv); lv->kind = LV_NONE; }
        io_puts("\tLD\tA, L\n\tCPL\n\tLD\tL, A\n\tLD\tA, H\n\tCPL\n\tLD\tH, A\n");
        if (ty_is_long(t)) {
            io_puts("\tLD\tA, E\n\tCPL\n\tLD\tE, A\n\tLD\tA, D\n\tCPL\n\tLD\tD, A\n");
        }
        return t;
    }
    if (lex_match(TOK_BANG)) {
        unsigned int lbl_z = new_label();
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) { emit_load_lval(lv); lv->kind = LV_NONE; }
        emit_test_hl(t);
        emit_ld_hl_1();
        emit_jp("Z", lbl_z);
        io_puts("\tDEC\tHL\n");
        emit_label(lbl_z);
        return TY_INT;
    }
    if (lex_match(TOK_STAR)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) emit_load_lval(lv);
        if ((t & TY_BASE_MASK) == TY_FUNCPTR) {
            lv->kind = LV_NONE;
            return TY_FUNCPTR;
        }
        t = ty_deref(t);
        lv->kind = LV_INDIRECT;
        lv->type = t;
        return t;
    }
    if (lex_match(TOK_AMP)) {
        t = parse_unary(lv);
        if ((t & TY_BASE_MASK) == TY_FUNCPTR && lv->kind == LV_NONE) {
            return TY_FUNCPTR;
        }
        if (lv->kind == LV_NONE) { io_err_msg("lval"); return ty_ptr_to(t); }
        emit_addr_lval(lv);
        lv->kind = LV_NONE;
        return ty_ptr_to(t);
    }
    if (g_tok == TOK_INC || g_tok == TOK_DEC) {
        int is_inc = (g_tok == TOK_INC);
        lex_next();
        t = parse_unary(lv);
        if (lv->kind == LV_NONE) io_err_msg("lval");
        else { emit_incdec(lv, is_inc, 0); lv->kind = LV_NONE; }
        return t;
    }
    if (lex_match(TOK_SIZEOF)) {
        unsigned int sz = 2;
        if (lex_match(TOK_LPAREN)) {
            if (is_type_token(g_tok)) {
                sz = ty_size(parse_type_spec(0));
            } else if (g_tok == TOK_IDENT) {
                LocalSym *ls = local_find(g_tok_str);
                Sym *gs = ls ? 0 : sym_find(g_tok_str);
                if (ls) {
                    sz = ls->arr_len ? ls->arr_len * ty_elem_size(ls->type)
                                     : ty_size(ls->type);
                } else if (gs) {
                    sz = gs->arr_len ? gs->arr_len * ty_elem_size(gs->type)
                                     : ty_size(gs->type);
                } else if (g_cur_fn_name &&
                           cz_strcmp(g_tok_str, "__func__") == 0) {
                    sz = cz_strlen(g_cur_fn_name) + 1;
                }
                lex_next();
            }
            lex_expect(TOK_RPAREN);
        }
        emit_ld_hl_num((int)sz);
        return TY_UINT;
    }

    t = parse_primary(lv);
    return parse_postfix_tail(t, lv);
}

static unsigned int eval_unary(void)
{
    LVal lv;
    unsigned int t = parse_unary(&lv);
    if (lv.kind != LV_NONE) emit_load_lval(&lv);
    return t;
}

static unsigned int parse_mul_tail(unsigned int lt)
{
    while (g_tok == TOK_STAR || g_tok == TOK_SLASH || g_tok == TOK_PERCENT) {
        unsigned char op = g_tok;
        unsigned int rt, res_t;
        lex_next();
        push_val(lt);
        rt = eval_unary();
        res_t = common_type(lt, rt);
        if (ty_is_long(res_t)) {
            promote_binary_long(lt, rt);
            if (op == TOK_STAR) {
                g_rt_used2 |= RT2_LMUL; emit_call("__cz_lmul");
            } else {
                if (ty_is_unsigned(res_t)) {
                    g_rt_used2 |= RT2_LUDIV; emit_call("__cz_ludiv");
                } else {
                    g_rt_used2 |= RT2_LSDIV; emit_call("__cz_lsdiv");
                }
                if (op == TOK_PERCENT) {
                    io_puts("\tLD\tHL, (_CZ_LREM)\n\tLD\tDE, (_CZ_LREM+2)\n");
                }
            }
        } else {
            emit_pop_de();
            if (op == TOK_STAR) {
                g_rt_used |= RT_MUL16; emit_call("__cz_mul16");
            } else {
                if (ty_is_unsigned(res_t)) {
                    g_rt_used |= RT_UDIV16; emit_call("__cz_udiv16");
                } else {
                    g_rt_used |= RT_SDIV16; emit_call("__cz_sdiv16");
                }
                if (op == TOK_PERCENT) emit_ex_de_hl();
            }
        }
        lt = res_t;
    }
    return lt;
}

static unsigned int parse_mul(void)
{
    return parse_mul_tail(eval_unary());
}

static unsigned int parse_add_tail(unsigned int lt)
{
    while (g_tok == TOK_PLUS || g_tok == TOK_MINUS) {
        unsigned char op = g_tok;
        unsigned int rt, res_t;
        lex_next();
        push_val(lt);
        rt = parse_mul();
        res_t = common_type(lt, rt);
        if (ty_is_long(res_t) && ty_ptr_depth(lt) == 0 &&
            ty_ptr_depth(rt) == 0) {
            promote_binary_long(lt, rt);
            if (op == TOK_PLUS) {
                g_rt_used2 |= RT2_LADD; emit_call("__cz_ladd");
            } else {
                g_rt_used2 |= RT2_LSUB; emit_call("__cz_lsub");
            }
            lt = res_t;
            continue;
        }
        emit_pop_de();
        if (op == TOK_PLUS) {
            if (ty_ptr_depth(lt) > 0) emit_scale_hl(ty_elem_size(lt));
            else if (ty_ptr_depth(rt) > 0) {
                emit_scale_de(ty_elem_size(rt));
                lt = rt;
            } else {
                lt = res_t;
            }
            io_puts("\tADD\tHL, DE\n");
        } else {
            if (ty_ptr_depth(lt) > 0 && ty_ptr_depth(rt) == 0) {
                emit_scale_hl(ty_elem_size(lt));
            }
            io_puts("\tEX\tDE, HL\n\tOR\tA\n\tSBC\tHL, DE\n");
            if (ty_ptr_depth(lt) > 0 && ty_ptr_depth(rt) > 0) {
                unsigned int esz = ty_elem_size(lt);
                if (esz == 2) io_puts("\tSRA\tH\n\tRR\tL\n");
                else if (esz == 4) {
                    io_puts("\tSRA\tH\n\tRR\tL\n\tSRA\tH\n\tRR\tL\n");
                } else if (esz > 1) {
                    emit_ex_de_hl();
                    emit_ld_hl_num((int)esz);
                    g_rt_used |= RT_SDIV16;
                    emit_call("__cz_sdiv16");
                }
                lt = TY_INT;
            } else if (ty_ptr_depth(lt) == 0) {
                lt = res_t;
            }
        }
    }
    return lt;
}

static unsigned int parse_add(void)
{
    return parse_add_tail(parse_mul());
}

static unsigned int parse_shift_tail(unsigned int lt)
{
    while (g_tok == TOK_SHL || g_tok == TOK_SHR) {
        unsigned char op = g_tok;
        lex_next();
        push_val(lt);
        parse_add();
        if (ty_is_long(lt)) {
            if (op == TOK_SHL) {
                g_rt_used2 |= RT2_LSHL; emit_call("__cz_lshl");
            } else if (ty_is_unsigned(lt)) {
                g_rt_used2 |= RT2_LLSR; emit_call("__cz_llsr");
            } else {
                g_rt_used2 |= RT2_LASR; emit_call("__cz_lasr");
            }
        } else {
            emit_pop_de();
            if (op == TOK_SHL) {
                g_rt_used |= RT_SHL16; emit_call("__cz_shl16");
            } else if (ty_is_unsigned(lt)) {
                g_rt_used |= RT_LSR16; emit_call("__cz_lsr16");
            } else {
                g_rt_used |= RT_ASR16; emit_call("__cz_asr16");
            }
        }
    }
    return lt;
}

static unsigned int parse_shift(void)
{
    return parse_shift_tail(parse_add());
}

static void emit_rel_flags(unsigned char op)
{
    unsigned int l_true = new_label();
    unsigned int l_done = new_label();

    if (op == TOK_LT) emit_jp("C", l_true);
    else if (op == TOK_GE) emit_jp("NC", l_true);
    else if (op == TOK_LE) { emit_jp("C", l_true); emit_jp("Z", l_true); }
    else { emit_jp("C", l_done); emit_jp("Z", l_done); emit_jp(0, l_true); }

    if (op != TOK_GT) {
        emit_ld_hl_0();
        emit_jp(0, l_done);
        emit_label(l_true);
        emit_ld_hl_1();
        emit_label(l_done);
    } else {
        unsigned int l_end = new_label();
        emit_label(l_done);
        emit_ld_hl_0();
        emit_jp(0, l_end);
        emit_label(l_true);
        emit_ld_hl_1();
        emit_label(l_end);
    }
}

static unsigned int parse_rel_tail(unsigned int lt)
{
    while (g_tok == TOK_LT || g_tok == TOK_LE ||
           g_tok == TOK_GT || g_tok == TOK_GE) {
        unsigned char op = g_tok;
        unsigned int rt, cmp_t;
        lex_next();
        push_val(lt);
        rt = parse_shift();
        cmp_t = common_type(lt, rt);
        if (ty_is_long(cmp_t)) {
            promote_binary_long(lt, rt);
            g_rt_used2 |= RT2_LCMP;
            emit_call(ty_is_unsigned(cmp_t) ? "__cz_lucmp" : "__cz_lscmp");
        } else {
            emit_pop_de();
            if (ty_is_unsigned(cmp_t)) {
                g_rt_used |= RT_UCMP; emit_call("__cz_ucmp");
            } else {
                g_rt_used |= RT_SCMP; emit_call("__cz_scmp");
            }
        }
        emit_rel_flags(op);
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_rel(void)
{
    return parse_rel_tail(parse_shift());
}

static unsigned int parse_eq_tail(unsigned int lt)
{
    while (g_tok == TOK_EQ || g_tok == TOK_NE) {
        unsigned char op = g_tok;
        unsigned int rt, cmp_t;
        unsigned int l_done = new_label();
        lex_next();
        push_val(lt);
        rt = parse_rel();
        cmp_t = common_type(lt, rt);
        if (ty_is_long(cmp_t)) {
            promote_binary_long(lt, rt);
            g_rt_used2 |= RT2_LCMP;
            emit_call("__cz_lucmp");
        } else {
            io_puts("\tPOP\tDE\n\tOR\tA\n\tSBC\tHL, DE\n");
        }
        emit_ld_hl_1();
        emit_jp(op == TOK_EQ ? "Z" : "NZ", l_done);
        io_puts("\tDEC\tHL\n");
        emit_label(l_done);
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_eq(void)
{
    return parse_eq_tail(parse_rel());
}

static unsigned int parse_bitand_tail(unsigned int lt)
{
    while (lex_match(TOK_AMP)) {
        unsigned int rt, res_t;
        push_val(lt);
        rt = parse_eq();
        res_t = common_type(lt, rt);
        if (ty_is_long(res_t)) {
            promote_binary_long(lt, rt);
            g_rt_used2 |= RT2_LBIT; emit_call("__cz_land");
        } else {
            emit_bit16("AND");
        }
        lt = res_t;
    }
    return lt;
}

static unsigned int parse_bitand(void)
{
    return parse_bitand_tail(parse_eq());
}

static unsigned int parse_bitxor_tail(unsigned int lt)
{
    while (lex_match(TOK_CARET)) {
        unsigned int rt, res_t;
        push_val(lt);
        rt = parse_bitand();
        res_t = common_type(lt, rt);
        if (ty_is_long(res_t)) {
            promote_binary_long(lt, rt);
            g_rt_used2 |= RT2_LBIT; emit_call("__cz_lxor");
        } else {
            emit_bit16("XOR");
        }
        lt = res_t;
    }
    return lt;
}

static unsigned int parse_bitxor(void)
{
    return parse_bitxor_tail(parse_bitand());
}

static unsigned int parse_bitor_tail(unsigned int lt)
{
    while (lex_match(TOK_PIPE)) {
        unsigned int rt, res_t;
        push_val(lt);
        rt = parse_bitxor();
        res_t = common_type(lt, rt);
        if (ty_is_long(res_t)) {
            promote_binary_long(lt, rt);
            g_rt_used2 |= RT2_LBIT; emit_call("__cz_lor");
        } else {
            emit_bit16("OR");
        }
        lt = res_t;
    }
    return lt;
}

static unsigned int parse_bitor(void)
{
    return parse_bitor_tail(parse_bitxor());
}

static unsigned int parse_land_tail(unsigned int lt)
{
    if (g_tok == TOK_LAND) {
        unsigned int l_false = new_label();
        unsigned int l_done = new_label();
        while (lex_match(TOK_LAND)) {
            emit_test_hl(lt);
            emit_jp("Z", l_false);
            lt = parse_bitor();
        }
        emit_test_hl(lt);
        emit_jp("Z", l_false);
        emit_ld_hl_1();
        emit_jp(0, l_done);
        emit_label(l_false);
        emit_ld_hl_0();
        emit_label(l_done);
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_land(void)
{
    return parse_land_tail(parse_bitor());
}

static unsigned int parse_lor_tail(unsigned int lt)
{
    if (g_tok == TOK_LOR) {
        unsigned int l_true = new_label();
        unsigned int l_done = new_label();
        while (lex_match(TOK_LOR)) {
            emit_test_hl(lt);
            emit_jp("NZ", l_true);
            lt = parse_land();
        }
        emit_test_hl(lt);
        emit_jp("NZ", l_true);
        emit_ld_hl_0();
        emit_jp(0, l_done);
        emit_label(l_true);
        emit_ld_hl_1();
        emit_label(l_done);
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_cond_tail(unsigned int lt)
{
    if (lex_match(TOK_QUEST)) {
        unsigned int l_else = new_label();
        unsigned int l_t1 = new_label();
        unsigned int t1, t2;
        emit_test_hl(lt);
        emit_jp("Z", l_else);
        t1 = parse_expr();
        lex_expect(TOK_COLON);
        emit_jp(0, l_t1);
        emit_label(l_else);
        t2 = parse_binary_tail(eval_unary());
        if (ty_is_long(t1) && !ty_is_long(t2)) {
            emit_widen_to_long(t2);
            emit_label(l_t1);
        } else if (!ty_is_long(t1) && ty_is_long(t2)) {
            unsigned int l_done = new_label();
            emit_jp(0, l_done);
            emit_label(l_t1);
            emit_widen_to_long(t1);
            emit_label(l_done);
        } else {
            emit_label(l_t1);
        }
        return common_type(t1, t2);
    }
    return lt;
}

static unsigned int parse_binary_tail(unsigned int lt)
{
    lt = parse_mul_tail(lt);
    lt = parse_add_tail(lt);
    lt = parse_shift_tail(lt);
    lt = parse_rel_tail(lt);
    lt = parse_eq_tail(lt);
    lt = parse_bitand_tail(lt);
    lt = parse_bitxor_tail(lt);
    lt = parse_bitor_tail(lt);
    lt = parse_land_tail(lt);
    lt = parse_lor_tail(lt);
    return parse_cond_tail(lt);
}

static int is_assign_op(unsigned char tok)
{
    return tok == TOK_ASSIGN || (tok >= TOK_PLUSEQ && tok <= TOK_SHREQ);
}

static void emit_compound_op(unsigned char op, unsigned int lt,
                             unsigned int rt)
{
    if (ty_is_long(lt)) {
        if (op != TOK_SHLEQ && op != TOK_SHREQ && !ty_is_long(rt)) {
            emit_widen_to_long(rt);
        }
        if (op == TOK_PLUSEQ) { g_rt_used2 |= RT2_LADD; emit_call("__cz_ladd"); }
        else if (op == TOK_MINUSEQ) { g_rt_used2 |= RT2_LSUB; emit_call("__cz_lsub"); }
        else if (op == TOK_STAREQ) { g_rt_used2 |= RT2_LMUL; emit_call("__cz_lmul"); }
        else if (op == TOK_SLASHEQ || op == TOK_MODEQ) {
            if (ty_is_unsigned(lt)) { g_rt_used2 |= RT2_LUDIV; emit_call("__cz_ludiv"); }
            else { g_rt_used2 |= RT2_LSDIV; emit_call("__cz_lsdiv"); }
            if (op == TOK_MODEQ) {
                io_puts("\tLD\tHL, (_CZ_LREM)\n\tLD\tDE, (_CZ_LREM+2)\n");
            }
        } else if (op == TOK_ANDEQ) { g_rt_used2 |= RT2_LBIT; emit_call("__cz_land"); }
        else if (op == TOK_OREQ) { g_rt_used2 |= RT2_LBIT; emit_call("__cz_lor"); }
        else if (op == TOK_XOREQ) { g_rt_used2 |= RT2_LBIT; emit_call("__cz_lxor"); }
        else if (op == TOK_SHLEQ) { g_rt_used2 |= RT2_LSHL; emit_call("__cz_lshl"); }
        else if (op == TOK_SHREQ) {
            if (ty_is_unsigned(lt)) { g_rt_used2 |= RT2_LLSR; emit_call("__cz_llsr"); }
            else { g_rt_used2 |= RT2_LASR; emit_call("__cz_lasr"); }
        }
        return;
    }

    if (op == TOK_ANDEQ) { emit_bit16("AND"); return; }
    if (op == TOK_OREQ) { emit_bit16("OR"); return; }
    if (op == TOK_XOREQ) { emit_bit16("XOR"); return; }

    emit_pop_de();
    if (op == TOK_PLUSEQ) {
        if (ty_ptr_depth(lt) > 0) emit_scale_hl(ty_elem_size(lt));
        io_puts("\tADD\tHL, DE\n");
    } else if (op == TOK_MINUSEQ) {
        if (ty_ptr_depth(lt) > 0) emit_scale_hl(ty_elem_size(lt));
        io_puts("\tEX\tDE, HL\n\tOR\tA\n\tSBC\tHL, DE\n");
    } else if (op == TOK_STAREQ) {
        g_rt_used |= RT_MUL16; emit_call("__cz_mul16");
    } else if (op == TOK_SLASHEQ || op == TOK_MODEQ) {
        if (ty_is_unsigned(lt)) { g_rt_used |= RT_UDIV16; emit_call("__cz_udiv16"); }
        else { g_rt_used |= RT_SDIV16; emit_call("__cz_sdiv16"); }
        if (op == TOK_MODEQ) emit_ex_de_hl();
    } else if (op == TOK_SHLEQ) {
        g_rt_used |= RT_SHL16; emit_call("__cz_shl16");
    } else if (op == TOK_SHREQ) {
        if (ty_is_unsigned(lt)) { g_rt_used |= RT_LSR16; emit_call("__cz_lsr16"); }
        else { g_rt_used |= RT_ASR16; emit_call("__cz_asr16"); }
    }
}

static unsigned int parse_assign_tail(unsigned int lt, LVal *lv)
{
    if (is_assign_op(g_tok)) {
        unsigned char op = g_tok;
        unsigned int rt;
        lex_next();
        if (lv->kind == LV_NONE) {
            io_err_msg("lval");
            parse_assign();
            return lt;
        }
        if (lv->kind == LV_INDIRECT) emit_push_hl();
        if (op == TOK_ASSIGN) {
            rt = parse_assign();
            if (ty_is_long(lv->type) && !ty_is_long(rt)) {
                emit_widen_to_long(rt);
            }
        } else {
            emit_load_lval(lv);
            push_val(lv->type);
            rt = parse_assign();
            emit_compound_op(op, lv->type, rt);
        }
        emit_narrow_type(lv->type, rt);
        emit_store_lval(lv);
        lv->kind = LV_NONE;
        return lv->type;
    }

    if (lv->kind != LV_NONE) { emit_load_lval(lv); lv->kind = LV_NONE; }
    return parse_binary_tail(lt);
}

unsigned int parse_assign(void)
{
    LVal lv;
    unsigned int lt = parse_unary(&lv);
    return parse_assign_tail(lt, &lv);
}

unsigned int parse_expr(void)
{
    unsigned int t = parse_assign();
    while (lex_match(TOK_COMMA)) t = parse_assign();
    return t;
}

static long const_prec(unsigned char min_p);

static long const_unary(void)
{
    long v;
    int ev;
    if (lex_match(TOK_MINUS)) return -const_unary();
    if (lex_match(TOK_PLUS))  return const_unary();
    if (lex_match(TOK_TILDE)) return ~const_unary();
    if (lex_match(TOK_BANG))  return !const_unary();
    if (lex_match(TOK_LPAREN)) {
        v = const_prec(1);
        lex_expect(TOK_RPAREN);
        return v;
    }
    if (g_tok == TOK_NUM) { v = g_tok_val; lex_next(); return v; }
    if (g_tok == TOK_IDENT && enum_find(g_tok_str, &ev)) {
        lex_next();
        return (long)ev;
    }
    io_err_msg("const");
    lex_next();
    return 0;
}

static unsigned char const_op_prec(unsigned char t)
{
    if (t == TOK_PIPE) return 1;
    if (t == TOK_CARET) return 2;
    if (t == TOK_AMP) return 3;
    if (t == TOK_SHL || t == TOK_SHR) return 4;
    if (t == TOK_PLUS || t == TOK_MINUS) return 5;
    if (t == TOK_STAR || t == TOK_SLASH || t == TOK_PERCENT) return 6;
    return 0;
}

static long const_prec(unsigned char min_p)
{
    long v = const_unary();
    for (;;) {
        unsigned char op = g_tok;
        unsigned char p = const_op_prec(op);
        long r;
        if (p < min_p) break;
        lex_next();
        r = const_prec((unsigned char)(p + 1));
        if (op == TOK_STAR) v *= r;
        else if (op == TOK_SLASH && r != 0) v /= r;
        else if (op == TOK_PERCENT && r != 0) v %= r;
        else if (op == TOK_PLUS) v += r;
        else if (op == TOK_MINUS) v -= r;
        else if (op == TOK_SHL) v <<= (int)r;
        else if (op == TOK_SHR) v >>= (int)r;
        else if (op == TOK_AMP) v &= r;
        else if (op == TOK_CARET) v ^= r;
        else if (op == TOK_PIPE) v |= r;
    }
    return v;
}

long parse_const_expr(void)
{
    return const_prec(1);
}
