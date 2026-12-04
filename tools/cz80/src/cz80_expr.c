/*
 * cz80_expr.c - Expression Parser & Z80/Z180 Codegen for CZCC1
 * Full C89 operator precedence, pointer scaling, signed/unsigned ops.
 */

#include "cz80_defs.h"

static unsigned int parse_unary(LVal *lv);
static unsigned int parse_cond(void);
static unsigned int parse_postfix_tail(unsigned int t, LVal *lv);
static unsigned int parse_binary_tail(unsigned int lt);

int is_type_token(unsigned char tok)
{
    return tok == TOK_CHAR || tok == TOK_INT || tok == TOK_SHORT ||
           tok == TOK_UNSIGNED || tok == TOK_SIGNED || tok == TOK_VOID ||
           tok == TOK_CONST || tok == TOK_STATIC || tok == TOK_EXTERN;
}

unsigned int parse_base_type(unsigned char *out_sc)
{
    unsigned int base = TY_INT;
    unsigned int flags = 0;
    unsigned char seen_base = 0;
    unsigned char sc = SC_NONE;

    while (is_type_token(g_tok)) {
        if (g_tok == TOK_STATIC) {
            sc = SC_GLOBAL;
        } else if (g_tok == TOK_EXTERN) {
            sc = SC_GLOBAL;
        } else if (g_tok == TOK_CONST) {
            flags |= TY_CONST;
        } else if (g_tok == TOK_UNSIGNED) {
            flags |= TY_UNSIGNED;
        } else if (g_tok == TOK_SIGNED) {
            flags &= ~TY_UNSIGNED;
        } else if (g_tok == TOK_CHAR) {
            base = TY_CHAR;
            seen_base = 1;
        } else if (g_tok == TOK_INT || g_tok == TOK_SHORT) {
            base = TY_INT;
            seen_base = 1;
        } else if (g_tok == TOK_VOID) {
            base = TY_VOID;
            seen_base = 1;
        }
        lex_next();
    }
    if (!seen_base) {
        base = TY_INT;
    }
    if (out_sc) {
        *out_sc = sc;
    }
    return base | flags;
}

unsigned int parse_type_spec(unsigned char *out_sc)
{
    unsigned int t = parse_base_type(out_sc);
    while (lex_match(TOK_STAR)) {
        t = ty_ptr_to(t);
        while (lex_match(TOK_CONST)) {
            /* skip pointer const qualifier */
        }
    }
    return t;
}

static unsigned int common_type(unsigned int a, unsigned int b)
{
    if (ty_ptr_depth(a) > 0) {
        return a;
    }
    if (ty_ptr_depth(b) > 0) {
        return b;
    }
    if (ty_is_unsigned(a) || ty_is_unsigned(b)) {
        return TY_UINT;
    }
    return TY_INT;
}

static void emit_scale_hl(unsigned int sz)
{
    if (sz == 2) {
        emit_line("        ADD     HL, HL");
    }
}

static void emit_scale_de(unsigned int sz)
{
    if (sz == 2) {
        emit_line("        EX      DE, HL");
        emit_line("        ADD     HL, HL");
        emit_line("        EX      DE, HL");
    }
}

static void mark_builtin_rt(const char *name)
{
    if (cz_strcmp(name, "putchar") == 0)         g_rt_used |= RT_PUTCHAR;
    else if (cz_strcmp(name, "puts") == 0)       g_rt_used |= RT_PUTS;
    else if (cz_strcmp(name, "getchar") == 0)    g_rt_used |= RT_GETCHAR;
    else if (cz_strcmp(name, "bdos") == 0)       g_rt_used |= RT_BDOS;
    else if (cz_strcmp(name, "print_int") == 0)  g_rt_used |= RT_PRINT_INT;
    else if (cz_strcmp(name, "print_uint") == 0) g_rt_used |= RT_PRINT_UINT;
    else if (cz_strcmp(name, "print_hex") == 0)  g_rt_used |= RT_PRINT_HEX;
}

static unsigned int parse_call(const char *name, Sym *s)
{
    unsigned int nargs = 0;
    unsigned int i;

    lex_next(); /* consume '(' */
    if (g_tok != TOK_RPAREN) {
        for (;;) {
            parse_assign();
            emit_line("        PUSH    HL");
            nargs++;
            if (!lex_match(TOK_COMMA)) {
                break;
            }
        }
    }
    lex_expect(TOK_RPAREN, "expected ')' after call arguments");

    if (s && s->sclass == SC_BUILTIN) {
        mark_builtin_rt(name);
    }
    io_puts("        CALL    _");
    io_puts(name);
    io_putc('\n');

    if (nargs > 0) {
        if (nargs <= 3) {
            for (i = 0; i < nargs; i++) {
                emit_line("        POP     BC");
            }
        } else {
            emit_line("        EX      DE, HL");
            io_puts("        LD      HL, ");
            io_put_udec(nargs * 2);
            io_putc('\n');
            emit_line("        ADD     HL, SP");
            emit_line("        LD      SP, HL");
            emit_line("        EX      DE, HL");
        }
    }
    return s ? s->type : TY_INT;
}

static unsigned int parse_primary(LVal *lv)
{
    lv->kind = LV_NONE;
    lv->type = TY_INT;

    if (g_tok == TOK_NUM) {
        emit_ld_hl_num(g_tok_val);
        lex_next();
        return TY_INT;
    }

    if (g_tok == TOK_STR) {
        int sid = add_string_lit(g_tok_str, g_tok_slen);
        /* Retrieve label via helper? Let's emit directly using pool label */
        (void)sid;
        /* Re-fetch exact label id by emitting reference */
        {
            unsigned int lbl;
            /* add_string_lit allocates label_id sequentially or reuses;
             * let's store via a dedicated helper or emit from emitter. */
            /* Wait: add_string_lit returns pool index, emit _S<idx>! */
            lbl = (unsigned int)sid;
            io_puts("        LD      HL, _S");
            io_put_udec(lbl);
            io_putc('\n');
        }
        lex_next();
        return ty_ptr_to(TY_CHAR);
    }

    if (g_tok == TOK_IDENT) {
        char name[MAX_IDENT];
        LocalSym *ls;
        Sym *gs;

        cz_strcpy(name, g_tok_str, MAX_IDENT);
        lex_next();

        if (g_tok == TOK_LPAREN) {
            gs = sym_find(name);
            if (!gs) {
                io_err_sym("undeclared function", name);
            }
            return parse_call(name, gs);
        }

        ls = local_find(name);
        if (ls) {
            if (ls->type & TY_ARRAY) {
                lv->kind = LV_LOCAL;
                lv->offset = ls->offset;
                lv->type = ls->type & ~TY_ARRAY;
                emit_addr_lval(lv);
                lv->kind = LV_NONE;
                return ls->type & ~TY_ARRAY;
            }
            lv->kind = LV_LOCAL;
            lv->offset = ls->offset;
            lv->type = ls->type;
            return ls->type;
        }

        gs = sym_find(name);
        if (!gs) {
            io_err_sym("undeclared identifier", name);
            emit_ld_hl_num(0);
            return TY_INT;
        }
        if (gs->type & TY_ARRAY) {
            lv->kind = LV_GLOBAL;
            cz_strcpy(lv->name, gs->name, MAX_IDENT);
            lv->type = gs->type & ~TY_ARRAY;
            emit_addr_lval(lv);
            lv->kind = LV_NONE;
            return gs->type & ~TY_ARRAY;
        }
        lv->kind = LV_GLOBAL;
        cz_strcpy(lv->name, gs->name, MAX_IDENT);
        lv->type = gs->type;
        return gs->type;
    }

    if (lex_match(TOK_LPAREN)) {
        unsigned int t = parse_expr();
        lex_expect(TOK_RPAREN, "expected ')'");
        return t;
    }

    io_err_msg("unexpected token in expression");
    lex_next();
    return TY_INT;
}

static void emit_incdec(LVal *lv, int is_inc, int is_post)
{
    unsigned int step = (ty_ptr_depth(lv->type) > 0)
                        ? ty_elem_size(lv->type) : 1;

    if (lv->kind == LV_INDIRECT) {
        /* Address is currently in HL; save twice for load + store */
        emit_line("        PUSH    HL");
        emit_load_lval(lv);
        if (is_post) {
            emit_line("        EX      DE, HL");
            emit_line("        POP     BC");
            emit_line("        PUSH    DE");
            emit_line("        PUSH    BC");
            emit_line("        EX      DE, HL");
        }
        if (is_inc) {
            emit_line("        INC     HL");
            if (step == 2) emit_line("        INC     HL");
        } else {
            emit_line("        DEC     HL");
            if (step == 2) emit_line("        DEC     HL");
        }
        emit_store_lval(lv);
        if (is_post) {
            emit_line("        POP     HL");
        }
        return;
    }

    emit_load_lval(lv);
    if (is_post) {
        emit_line("        PUSH    HL");
    }
    if (is_inc) {
        emit_line("        INC     HL");
        if (step == 2) emit_line("        INC     HL");
    } else {
        emit_line("        DEC     HL");
        if (step == 2) emit_line("        DEC     HL");
    }
    if (ty_is_char(lv->type)) {
        if (ty_is_unsigned(lv->type)) emit_zero_ext_l();
        else emit_sign_ext_l();
    }
    emit_store_lval(lv);
    if (is_post) {
        emit_line("        POP     HL");
    }
}

static unsigned int parse_postfix_tail(unsigned int t, LVal *lv)
{
    for (;;) {
        if (lex_match(TOK_LBRACK)) {
            unsigned int idx_t;
            unsigned int esz;
            if (lv->kind != LV_NONE) {
                emit_load_lval(lv);
                lv->kind = LV_NONE;
            }
            emit_line("        PUSH    HL");
            idx_t = parse_expr();
            (void)idx_t;
            lex_expect(TOK_RBRACK, "expected ']'");
            esz = ty_elem_size(t);
            emit_scale_hl(esz);
            emit_line("        POP     DE");
            emit_line("        ADD     HL, DE");
            t = ty_deref(t);
            lv->kind = LV_INDIRECT;
            lv->type = t;
        } else if (g_tok == TOK_INC || g_tok == TOK_DEC) {
            int is_inc = (g_tok == TOK_INC);
            lex_next();
            if (lv->kind == LV_NONE) {
                io_err_msg("lvalue required for postfix ++/--");
            } else {
                emit_incdec(lv, is_inc, 1);
                lv->kind = LV_NONE;
            }
        } else {
            break;
        }
    }
    return t;
}

static unsigned int parse_postfix(LVal *lv)
{
    unsigned int t = parse_primary(lv);
    return parse_postfix_tail(t, lv);
}

static unsigned int parse_unary(LVal *lv)
{
    unsigned int t;

    lv->kind = LV_NONE;

    if (g_tok == TOK_LPAREN) {
        lex_next();
        if (is_type_token(g_tok)) {
            unsigned int dst_t = parse_type_spec(0);
            lex_expect(TOK_RPAREN, "expected ')' in cast");
            t = parse_unary(lv);
            if (lv->kind != LV_NONE) {
                emit_load_lval(lv);
                lv->kind = LV_NONE;
            }
            if (ty_is_char(dst_t)) {
                if (ty_is_unsigned(dst_t)) emit_zero_ext_l();
                else emit_sign_ext_l();
            }
            (void)t;
            return dst_t;
        }
        /* Parse unary first so parenthesized lvalues like (*p)++ work! */
        t = parse_unary(lv);
        if (g_tok == TOK_RPAREN) {
            lex_next();
            return parse_postfix_tail(t, lv);
        }
        if (lv->kind != LV_NONE) {
            emit_load_lval(lv);
            lv->kind = LV_NONE;
        }
        t = parse_binary_tail(t);
        while (lex_match(TOK_COMMA)) {
            t = parse_assign();
        }
        lex_expect(TOK_RPAREN, "expected ')'");
        return parse_postfix_tail(t, lv);
    }

    if (lex_match(TOK_PLUS)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) {
            emit_load_lval(lv);
            lv->kind = LV_NONE;
        }
        return t;
    }

    if (lex_match(TOK_MINUS)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) {
            emit_load_lval(lv);
            lv->kind = LV_NONE;
        }
        emit_line("        XOR     A");
        emit_line("        SUB     L");
        emit_line("        LD      L, A");
        emit_line("        SBC     A, A");
        emit_line("        SUB     H");
        emit_line("        LD      H, A");
        return TY_INT;
    }

    if (lex_match(TOK_TILDE)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) {
            emit_load_lval(lv);
            lv->kind = LV_NONE;
        }
        emit_line("        LD      A, L");
        emit_line("        CPL");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        CPL");
        emit_line("        LD      H, A");
        return t;
    }

    if (lex_match(TOK_BANG)) {
        unsigned int lbl_z = new_label();
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) {
            emit_load_lval(lv);
            lv->kind = LV_NONE;
        }
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_line("        LD      HL, 1");
        emit_jp("Z", lbl_z);
        emit_line("        DEC     HL");
        emit_label(lbl_z);
        return TY_INT;
    }

    if (lex_match(TOK_STAR)) {
        t = parse_unary(lv);
        if (lv->kind != LV_NONE) {
            emit_load_lval(lv);
        }
        t = ty_deref(t);
        lv->kind = LV_INDIRECT;
        lv->type = t;
        return t;
    }

    if (lex_match(TOK_AMP)) {
        t = parse_unary(lv);
        if (lv->kind == LV_NONE) {
            io_err_msg("lvalue required for unary '&'");
            return ty_ptr_to(t);
        }
        emit_addr_lval(lv);
        lv->kind = LV_NONE;
        return ty_ptr_to(t);
    }

    if (g_tok == TOK_INC || g_tok == TOK_DEC) {
        int is_inc = (g_tok == TOK_INC);
        lex_next();
        t = parse_unary(lv);
        if (lv->kind == LV_NONE) {
            io_err_msg("lvalue required for prefix ++/--");
        } else {
            emit_incdec(lv, is_inc, 0);
            lv->kind = LV_NONE;
        }
        return t;
    }

    if (lex_match(TOK_SIZEOF)) {
        unsigned int sz = 2;
        if (lex_match(TOK_LPAREN)) {
            if (is_type_token(g_tok)) {
                unsigned int dt = parse_type_spec(0);
                sz = ty_size(dt);
            } else if (g_tok == TOK_IDENT) {
                LocalSym *ls = local_find(g_tok_str);
                Sym *gs = ls ? 0 : sym_find(g_tok_str);
                if (ls) {
                    sz = (ls->arr_len > 0)
                         ? ls->arr_len * ty_elem_size(ls->type)
                         : ty_size(ls->type);
                } else if (gs) {
                    sz = (gs->arr_len > 0)
                         ? gs->arr_len * ty_elem_size(gs->type)
                         : ty_size(gs->type);
                }
                lex_next();
            }
            lex_expect(TOK_RPAREN, "expected ')' after sizeof");
        }
        emit_ld_hl_num((int)sz);
        return TY_UINT;
    }

    return parse_postfix(lv);
}

static unsigned int eval_unary(void)
{
    LVal lv;
    unsigned int t = parse_unary(&lv);
    if (lv.kind != LV_NONE) {
        emit_load_lval(&lv);
    }
    return t;
}

static unsigned int parse_mul(void)
{
    unsigned int lt = eval_unary();
    while (g_tok == TOK_STAR || g_tok == TOK_SLASH || g_tok == TOK_PERCENT) {
        unsigned char op = g_tok;
        unsigned int rt;
        unsigned int res_t;
        lex_next();
        emit_line("        PUSH    HL");
        rt = eval_unary();
        res_t = common_type(lt, rt);
        emit_line("        POP     DE");
        if (op == TOK_STAR) {
            g_rt_used |= RT_MUL16;
            emit_line("        CALL    __cz_mul16");
        } else {
            if (ty_is_unsigned(res_t)) {
                g_rt_used |= RT_UDIV16;
                emit_line("        CALL    __cz_udiv16");
            } else {
                g_rt_used |= RT_SDIV16;
                emit_line("        CALL    __cz_sdiv16");
            }
            if (op == TOK_PERCENT) {
                emit_line("        EX      DE, HL");
            }
        }
        lt = res_t;
    }
    return lt;
}

static unsigned int parse_add(void)
{
    unsigned int lt = parse_mul();
    while (g_tok == TOK_PLUS || g_tok == TOK_MINUS) {
        unsigned char op = g_tok;
        unsigned int rt;
        lex_next();
        emit_line("        PUSH    HL");
        rt = parse_mul();
        emit_line("        POP     DE");
        if (op == TOK_PLUS) {
            if (ty_ptr_depth(lt) > 0) {
                emit_scale_hl(ty_elem_size(lt));
                emit_line("        ADD     HL, DE");
            } else if (ty_ptr_depth(rt) > 0) {
                emit_scale_de(ty_elem_size(rt));
                emit_line("        ADD     HL, DE");
                lt = rt;
            } else {
                emit_line("        ADD     HL, DE");
                lt = common_type(lt, rt);
            }
        } else {
            /* DE - HL */
            if (ty_ptr_depth(lt) > 0 && ty_ptr_depth(rt) == 0) {
                emit_scale_hl(ty_elem_size(lt));
                emit_line("        EX      DE, HL");
                emit_line("        OR      A");
                emit_line("        SBC     HL, DE");
            } else if (ty_ptr_depth(lt) > 0 && ty_ptr_depth(rt) > 0) {
                unsigned int esz = ty_elem_size(lt);
                emit_line("        EX      DE, HL");
                emit_line("        OR      A");
                emit_line("        SBC     HL, DE");
                if (esz == 2) {
                    emit_line("        SRA     H");
                    emit_line("        RR      L");
                }
                lt = TY_INT;
            } else {
                emit_line("        EX      DE, HL");
                emit_line("        OR      A");
                emit_line("        SBC     HL, DE");
                lt = common_type(lt, rt);
            }
        }
    }
    return lt;
}

static unsigned int parse_shift(void)
{
    unsigned int lt = parse_add();
    while (g_tok == TOK_SHL || g_tok == TOK_SHR) {
        unsigned char op = g_tok;
        lex_next();
        emit_line("        PUSH    HL");
        parse_add();
        emit_line("        POP     DE");
        if (op == TOK_SHL) {
            g_rt_used |= RT_SHL16;
            emit_line("        CALL    __cz_shl16");
        } else if (ty_is_unsigned(lt)) {
            g_rt_used |= RT_LSR16;
            emit_line("        CALL    __cz_lsr16");
        } else {
            g_rt_used |= RT_ASR16;
            emit_line("        CALL    __cz_asr16");
        }
    }
    return lt;
}

static unsigned int parse_rel(void)
{
    unsigned int lt = parse_shift();
    while (g_tok == TOK_LT || g_tok == TOK_LE ||
           g_tok == TOK_GT || g_tok == TOK_GE) {
        unsigned char op = g_tok;
        unsigned int rt;
        unsigned int cmp_t;
        unsigned int l_true = new_label();
        unsigned int l_done = new_label();
        lex_next();
        emit_line("        PUSH    HL");
        rt = parse_shift();
        cmp_t = common_type(lt, rt);
        emit_line("        POP     DE");
        if (ty_is_unsigned(cmp_t)) {
            g_rt_used |= RT_UCMP;
            emit_line("        CALL    __cz_ucmp");
        } else {
            g_rt_used |= RT_SCMP;
            emit_line("        CALL    __cz_scmp");
        }
        /* Flags: C=1 iff DE < HL, Z=1 iff DE == HL */
        if (op == TOK_LT) {
            emit_jp("C", l_true);
        } else if (op == TOK_GE) {
            emit_jp("NC", l_true);
        } else if (op == TOK_LE) {
            emit_jp("C", l_true);
            emit_jp("Z", l_true);
        } else { /* TOK_GT */
            emit_jp("C", l_done);
            emit_jp("Z", l_done);
            emit_jp(0, l_true);
        }
        if (op != TOK_GT) {
            emit_line("        LD      HL, 0");
            emit_jp(0, l_done);
            emit_label(l_true);
            emit_line("        LD      HL, 1");
            emit_label(l_done);
        } else {
            emit_label(l_done);
            emit_line("        LD      HL, 0");
            {
                unsigned int l_end = new_label();
                emit_jp(0, l_end);
                emit_label(l_true);
                emit_line("        LD      HL, 1");
                emit_label(l_end);
            }
        }
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_eq(void)
{
    unsigned int lt = parse_rel();
    while (g_tok == TOK_EQ || g_tok == TOK_NE) {
        unsigned char op = g_tok;
        unsigned int l_done = new_label();
        lex_next();
        emit_line("        PUSH    HL");
        parse_rel();
        emit_line("        POP     DE");
        emit_line("        OR      A");
        emit_line("        SBC     HL, DE");
        emit_line("        LD      HL, 1");
        if (op == TOK_EQ) {
            emit_jp("Z", l_done);
        } else {
            emit_jp("NZ", l_done);
        }
        emit_line("        DEC     HL");
        emit_label(l_done);
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_bitand(void)
{
    unsigned int lt = parse_eq();
    while (lex_match(TOK_AMP)) {
        unsigned int rt;
        emit_line("        PUSH    HL");
        rt = parse_eq();
        emit_line("        POP     DE");
        emit_line("        LD      A, L");
        emit_line("        AND     E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        AND     D");
        emit_line("        LD      H, A");
        lt = common_type(lt, rt);
    }
    return lt;
}

static unsigned int parse_bitxor(void)
{
    unsigned int lt = parse_bitand();
    while (lex_match(TOK_CARET)) {
        unsigned int rt;
        emit_line("        PUSH    HL");
        rt = parse_bitand();
        emit_line("        POP     DE");
        emit_line("        LD      A, L");
        emit_line("        XOR     E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        XOR     D");
        emit_line("        LD      H, A");
        lt = common_type(lt, rt);
    }
    return lt;
}

static unsigned int parse_bitor(void)
{
    unsigned int lt = parse_bitxor();
    while (lex_match(TOK_PIPE)) {
        unsigned int rt;
        emit_line("        PUSH    HL");
        rt = parse_bitxor();
        emit_line("        POP     DE");
        emit_line("        LD      A, L");
        emit_line("        OR      E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        OR      D");
        emit_line("        LD      H, A");
        lt = common_type(lt, rt);
    }
    return lt;
}

static unsigned int parse_land(void)
{
    unsigned int lt = parse_bitor();
    if (g_tok == TOK_LAND) {
        unsigned int l_false = new_label();
        unsigned int l_done = new_label();
        while (lex_match(TOK_LAND)) {
            emit_line("        LD      A, H");
            emit_line("        OR      L");
            emit_jp("Z", l_false);
            parse_bitor();
        }
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_jp("Z", l_false);
        emit_line("        LD      HL, 1");
        emit_jp(0, l_done);
        emit_label(l_false);
        emit_line("        LD      HL, 0");
        emit_label(l_done);
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_lor(void)
{
    unsigned int lt = parse_land();
    if (g_tok == TOK_LOR) {
        unsigned int l_true = new_label();
        unsigned int l_done = new_label();
        while (lex_match(TOK_LOR)) {
            emit_line("        LD      A, H");
            emit_line("        OR      L");
            emit_jp("NZ", l_true);
            parse_land();
        }
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_jp("NZ", l_true);
        emit_line("        LD      HL, 0");
        emit_jp(0, l_done);
        emit_label(l_true);
        emit_line("        LD      HL, 1");
        emit_label(l_done);
        lt = TY_INT;
    }
    return lt;
}

static unsigned int parse_cond(void)
{
    unsigned int lt = parse_lor();
    if (lex_match(TOK_QUEST)) {
        unsigned int l_else = new_label();
        unsigned int l_done = new_label();
        unsigned int t1;
        unsigned int t2;
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_jp("Z", l_else);
        t1 = parse_expr();
        lex_expect(TOK_COLON, "expected ':' in ternary expression");
        emit_jp(0, l_done);
        emit_label(l_else);
        t2 = parse_cond();
        emit_label(l_done);
        return common_type(t1, t2);
    }
    return lt;
}

static int is_assign_op(unsigned char tok)
{
    return tok == TOK_ASSIGN ||
           (tok >= TOK_PLUSEQ && tok <= TOK_SHREQ);
}

static void emit_compound_op(unsigned char op, unsigned int lt)
{
    /* DE = old value, HL = rhs -> result in HL */
    if (op == TOK_PLUSEQ) {
        if (ty_ptr_depth(lt) > 0) {
            emit_scale_hl(ty_elem_size(lt));
        }
        emit_line("        ADD     HL, DE");
    } else if (op == TOK_MINUSEQ) {
        if (ty_ptr_depth(lt) > 0) {
            emit_scale_hl(ty_elem_size(lt));
        }
        emit_line("        EX      DE, HL");
        emit_line("        OR      A");
        emit_line("        SBC     HL, DE");
    } else if (op == TOK_STAREQ) {
        g_rt_used |= RT_MUL16;
        emit_line("        CALL    __cz_mul16");
    } else if (op == TOK_SLASHEQ || op == TOK_MODEQ) {
        if (ty_is_unsigned(lt)) {
            g_rt_used |= RT_UDIV16;
            emit_line("        CALL    __cz_udiv16");
        } else {
            g_rt_used |= RT_SDIV16;
            emit_line("        CALL    __cz_sdiv16");
        }
        if (op == TOK_MODEQ) {
            emit_line("        EX      DE, HL");
        }
    } else if (op == TOK_ANDEQ) {
        emit_line("        LD      A, L");
        emit_line("        AND     E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        AND     D");
        emit_line("        LD      H, A");
    } else if (op == TOK_OREQ) {
        emit_line("        LD      A, L");
        emit_line("        OR      E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        OR      D");
        emit_line("        LD      H, A");
    } else if (op == TOK_XOREQ) {
        emit_line("        LD      A, L");
        emit_line("        XOR     E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        XOR     D");
        emit_line("        LD      H, A");
    } else if (op == TOK_SHLEQ) {
        g_rt_used |= RT_SHL16;
        emit_line("        CALL    __cz_shl16");
    } else if (op == TOK_SHREQ) {
        if (ty_is_unsigned(lt)) {
            g_rt_used |= RT_LSR16;
            emit_line("        CALL    __cz_lsr16");
        } else {
            g_rt_used |= RT_ASR16;
            emit_line("        CALL    __cz_asr16");
        }
    }
}

unsigned int parse_assign(void)
{
    /* To handle both 'lhs = rhs' and arbitrary 'a + b', parse unary first
     * ONLY if it could be an assignment; otherwise continue binary tiers!
     * Wait: in recursive descent without backtracking, we parse unary,
     * check for assign op; if not assign op, load lval and continue from
     * mul/add/shift/rel/eq/bit/logic/cond! */
    LVal lv;
    unsigned int lt = parse_unary(&lv);

    if (is_assign_op(g_tok)) {
        unsigned char op = g_tok;
        lex_next();
        if (lv.kind == LV_NONE) {
            io_err_msg("lvalue required for assignment");
            parse_assign();
            return lt;
        }
        if (op == TOK_ASSIGN) {
            if (lv.kind == LV_INDIRECT) {
                emit_line("        PUSH    HL");
            }
            parse_assign();
            if (ty_is_char(lv.type)) {
                if (ty_is_unsigned(lv.type)) emit_zero_ext_l();
                else emit_sign_ext_l();
            }
            emit_store_lval(&lv);
            return lv.type;
        }
        /* Compound assignment */
        if (lv.kind == LV_INDIRECT) {
            emit_line("        PUSH    HL");
            emit_load_lval(&lv);
            emit_line("        PUSH    HL");
            parse_assign();
            emit_line("        POP     DE");
            emit_compound_op(op, lv.type);
            if (ty_is_char(lv.type)) {
                if (ty_is_unsigned(lv.type)) emit_zero_ext_l();
                else emit_sign_ext_l();
            }
            emit_store_lval(&lv);
            return lv.type;
        }
        emit_load_lval(&lv);
        emit_line("        PUSH    HL");
        parse_assign();
        emit_line("        POP     DE");
        emit_compound_op(op, lv.type);
        if (ty_is_char(lv.type)) {
            if (ty_is_unsigned(lv.type)) emit_zero_ext_l();
            else emit_sign_ext_l();
        }
        emit_store_lval(&lv);
        return lv.type;
    }

    /* Not an assignment: materialize lvalue and run binary continuations */
    if (lv.kind != LV_NONE) {
        emit_load_lval(&lv);
    }
    return parse_binary_tail(lt);
}

static unsigned int parse_binary_tail(unsigned int lt)
{
    /* Continue through binary precedence tiers */
    /* Multiplicative */
    while (g_tok == TOK_STAR || g_tok == TOK_SLASH || g_tok == TOK_PERCENT) {
        unsigned char op = g_tok;
        unsigned int rt;
        unsigned int res_t;
        lex_next();
        emit_line("        PUSH    HL");
        rt = eval_unary();
        res_t = common_type(lt, rt);
        emit_line("        POP     DE");
        if (op == TOK_STAR) {
            g_rt_used |= RT_MUL16;
            emit_line("        CALL    __cz_mul16");
        } else {
            if (ty_is_unsigned(res_t)) {
                g_rt_used |= RT_UDIV16;
                emit_line("        CALL    __cz_udiv16");
            } else {
                g_rt_used |= RT_SDIV16;
                emit_line("        CALL    __cz_sdiv16");
            }
            if (op == TOK_PERCENT) {
                emit_line("        EX      DE, HL");
            }
        }
        lt = res_t;
    }
    /* Additive */
    while (g_tok == TOK_PLUS || g_tok == TOK_MINUS) {
        unsigned char op = g_tok;
        unsigned int rt;
        lex_next();
        emit_line("        PUSH    HL");
        rt = parse_mul();
        emit_line("        POP     DE");
        if (op == TOK_PLUS) {
            if (ty_ptr_depth(lt) > 0) {
                emit_scale_hl(ty_elem_size(lt));
                emit_line("        ADD     HL, DE");
            } else if (ty_ptr_depth(rt) > 0) {
                emit_scale_de(ty_elem_size(rt));
                emit_line("        ADD     HL, DE");
                lt = rt;
            } else {
                emit_line("        ADD     HL, DE");
                lt = common_type(lt, rt);
            }
        } else {
            if (ty_ptr_depth(lt) > 0 && ty_ptr_depth(rt) == 0) {
                emit_scale_hl(ty_elem_size(lt));
                emit_line("        EX      DE, HL");
                emit_line("        OR      A");
                emit_line("        SBC     HL, DE");
            } else if (ty_ptr_depth(lt) > 0 && ty_ptr_depth(rt) > 0) {
                unsigned int esz = ty_elem_size(lt);
                emit_line("        EX      DE, HL");
                emit_line("        OR      A");
                emit_line("        SBC     HL, DE");
                if (esz == 2) {
                    emit_line("        SRA     H");
                    emit_line("        RR      L");
                }
                lt = TY_INT;
            } else {
                emit_line("        EX      DE, HL");
                emit_line("        OR      A");
                emit_line("        SBC     HL, DE");
                lt = common_type(lt, rt);
            }
        }
    }
    /* Shift */
    while (g_tok == TOK_SHL || g_tok == TOK_SHR) {
        unsigned char op = g_tok;
        lex_next();
        emit_line("        PUSH    HL");
        parse_add();
        emit_line("        POP     DE");
        if (op == TOK_SHL) {
            g_rt_used |= RT_SHL16;
            emit_line("        CALL    __cz_shl16");
        } else if (ty_is_unsigned(lt)) {
            g_rt_used |= RT_LSR16;
            emit_line("        CALL    __cz_lsr16");
        } else {
            g_rt_used |= RT_ASR16;
            emit_line("        CALL    __cz_asr16");
        }
    }
    /* Relational */
    while (g_tok == TOK_LT || g_tok == TOK_LE ||
           g_tok == TOK_GT || g_tok == TOK_GE) {
        unsigned char op = g_tok;
        unsigned int rt;
        unsigned int cmp_t;
        unsigned int l_true = new_label();
        unsigned int l_done = new_label();
        lex_next();
        emit_line("        PUSH    HL");
        rt = parse_shift();
        cmp_t = common_type(lt, rt);
        emit_line("        POP     DE");
        if (ty_is_unsigned(cmp_t)) {
            g_rt_used |= RT_UCMP;
            emit_line("        CALL    __cz_ucmp");
        } else {
            g_rt_used |= RT_SCMP;
            emit_line("        CALL    __cz_scmp");
        }
        if (op == TOK_LT) {
            emit_jp("C", l_true);
        } else if (op == TOK_GE) {
            emit_jp("NC", l_true);
        } else if (op == TOK_LE) {
            emit_jp("C", l_true);
            emit_jp("Z", l_true);
        } else {
            emit_jp("C", l_done);
            emit_jp("Z", l_done);
            emit_jp(0, l_true);
        }
        if (op != TOK_GT) {
            emit_line("        LD      HL, 0");
            emit_jp(0, l_done);
            emit_label(l_true);
            emit_line("        LD      HL, 1");
            emit_label(l_done);
        } else {
            emit_label(l_done);
            emit_line("        LD      HL, 0");
            {
                unsigned int l_end = new_label();
                emit_jp(0, l_end);
                emit_label(l_true);
                emit_line("        LD      HL, 1");
                emit_label(l_end);
            }
        }
        lt = TY_INT;
    }
    /* Equality */
    while (g_tok == TOK_EQ || g_tok == TOK_NE) {
        unsigned char op = g_tok;
        unsigned int l_done = new_label();
        lex_next();
        emit_line("        PUSH    HL");
        parse_rel();
        emit_line("        POP     DE");
        emit_line("        OR      A");
        emit_line("        SBC     HL, DE");
        emit_line("        LD      HL, 1");
        if (op == TOK_EQ) {
            emit_jp("Z", l_done);
        } else {
            emit_jp("NZ", l_done);
        }
        emit_line("        DEC     HL");
        emit_label(l_done);
        lt = TY_INT;
    }
    /* Bitwise AND */
    while (lex_match(TOK_AMP)) {
        unsigned int rt;
        emit_line("        PUSH    HL");
        rt = parse_eq();
        emit_line("        POP     DE");
        emit_line("        LD      A, L");
        emit_line("        AND     E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        AND     D");
        emit_line("        LD      H, A");
        lt = common_type(lt, rt);
    }
    /* Bitwise XOR */
    while (lex_match(TOK_CARET)) {
        unsigned int rt;
        emit_line("        PUSH    HL");
        rt = parse_bitand();
        emit_line("        POP     DE");
        emit_line("        LD      A, L");
        emit_line("        XOR     E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        XOR     D");
        emit_line("        LD      H, A");
        lt = common_type(lt, rt);
    }
    /* Bitwise OR */
    while (lex_match(TOK_PIPE)) {
        unsigned int rt;
        emit_line("        PUSH    HL");
        rt = parse_bitxor();
        emit_line("        POP     DE");
        emit_line("        LD      A, L");
        emit_line("        OR      E");
        emit_line("        LD      L, A");
        emit_line("        LD      A, H");
        emit_line("        OR      D");
        emit_line("        LD      H, A");
        lt = common_type(lt, rt);
    }
    /* Logical AND */
    if (g_tok == TOK_LAND) {
        unsigned int l_false = new_label();
        unsigned int l_done = new_label();
        while (lex_match(TOK_LAND)) {
            emit_line("        LD      A, H");
            emit_line("        OR      L");
            emit_jp("Z", l_false);
            parse_bitor();
        }
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_jp("Z", l_false);
        emit_line("        LD      HL, 1");
        emit_jp(0, l_done);
        emit_label(l_false);
        emit_line("        LD      HL, 0");
        emit_label(l_done);
        lt = TY_INT;
    }
    /* Logical OR */
    if (g_tok == TOK_LOR) {
        unsigned int l_true = new_label();
        unsigned int l_done = new_label();
        while (lex_match(TOK_LOR)) {
            emit_line("        LD      A, H");
            emit_line("        OR      L");
            emit_jp("NZ", l_true);
            parse_land();
        }
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_jp("NZ", l_true);
        emit_line("        LD      HL, 0");
        emit_jp(0, l_done);
        emit_label(l_true);
        emit_line("        LD      HL, 1");
        emit_label(l_done);
        lt = TY_INT;
    }
    /* Ternary */
    if (lex_match(TOK_QUEST)) {
        unsigned int l_else = new_label();
        unsigned int l_done = new_label();
        unsigned int t1;
        unsigned int t2;
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_jp("Z", l_else);
        t1 = parse_expr();
        lex_expect(TOK_COLON, "expected ':' in ternary");
        emit_jp(0, l_done);
        emit_label(l_else);
        t2 = parse_cond();
        emit_label(l_done);
        return common_type(t1, t2);
    }

    return lt;
}

unsigned int parse_expr(void)
{
    unsigned int t = parse_assign();
    while (lex_match(TOK_COMMA)) {
        t = parse_assign();
    }
    return t;
}

/* Constant integer expression parser (for array sizes & global inits) */
static int const_add(void);

static int const_unary(void)
{
    int v;
    if (lex_match(TOK_MINUS)) return -const_unary();
    if (lex_match(TOK_PLUS))  return const_unary();
    if (lex_match(TOK_TILDE)) return ~const_unary();
    if (lex_match(TOK_BANG))  return !const_unary();
    if (lex_match(TOK_LPAREN)) {
        v = const_add();
        lex_expect(TOK_RPAREN, "expected ')' in const expr");
        return v;
    }
    if (g_tok == TOK_NUM) {
        v = g_tok_val;
        lex_next();
        return v;
    }
    io_err_msg("expected constant integer expression");
    lex_next();
    return 0;
}

static int const_mul(void)
{
    int v = const_unary();
    while (g_tok == TOK_STAR || g_tok == TOK_SLASH || g_tok == TOK_PERCENT) {
        unsigned char op = g_tok;
        int r;
        lex_next();
        r = const_unary();
        if (op == TOK_STAR) v *= r;
        else if (op == TOK_SLASH && r != 0) v /= r;
        else if (op == TOK_PERCENT && r != 0) v %= r;
    }
    return v;
}

static int const_add(void)
{
    int v = const_mul();
    while (g_tok == TOK_PLUS || g_tok == TOK_MINUS ||
           g_tok == TOK_SHL || g_tok == TOK_SHR) {
        unsigned char op = g_tok;
        int r;
        lex_next();
        r = const_mul();
        if (op == TOK_PLUS) v += r;
        else if (op == TOK_MINUS) v -= r;
        else if (op == TOK_SHL) v <<= r;
        else if (op == TOK_SHR) v >>= r;
    }
    return v;
}

int parse_const_expr(void)
{
    return const_add();
}
