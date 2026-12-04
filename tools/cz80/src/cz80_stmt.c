/*
 * cz80_stmt.c - Symbol Tables, Declarations & Statements for CZCC1
 */

#include "cz80_defs.h"

Sym          g_syms[MAX_SYMS];
unsigned int g_sym_count = 0;
LocalSym     g_locals[MAX_LOCALS];
unsigned int g_local_count = 0;
int          g_local_bytes = 0;
unsigned int g_cur_ret_type = TY_INT;
unsigned int g_cur_ret_lbl = 0;
unsigned char g_cur_has_frame = 0;
unsigned char g_cur_nparams = 0;

unsigned int  g_loop_brk[MAX_LOOP_DEPTH];
unsigned int  g_loop_cnt[MAX_LOOP_DEPTH];
static int    s_loop_lbytes[MAX_LOOP_DEPTH];
unsigned char g_loop_sp = 0;

Sym *sym_find(const char *name)
{
    unsigned int i;
    for (i = 0; i < g_sym_count; i++) {
        if (cz_strcmp(g_syms[i].name, name) == 0) {
            return &g_syms[i];
        }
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
        io_err_msg("global symbol table full");
        return &g_syms[0];
    }
    s = &g_syms[g_sym_count++];
    cz_strcpy(s->name, name, MAX_IDENT);
    s->type = type;
    s->sclass = sc;
    s->nparams = 0;
    s->arr_len = 0;
    s->defined = 0;
    s->has_init = 0;
    s->init_val = 0;
    s->init_str = -1;
    return s;
}

LocalSym *local_find(const char *name)
{
    int i;
    for (i = (int)g_local_count - 1; i >= 0; i--) {
        if (cz_strcmp(g_locals[i].name, name) == 0) {
            return &g_locals[i];
        }
    }
    return 0;
}

LocalSym *local_add(const char *name, unsigned int type, unsigned char sc,
                    int off, unsigned int arr_len)
{
    LocalSym *ls;
    if (g_local_count >= MAX_LOCALS) {
        io_err_msg("local symbol table full");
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

void register_builtins(void)
{
    Sym *s;
    s = sym_add("putchar", TY_INT, SC_BUILTIN);
    s->nparams = 1;
    s = sym_add("puts", TY_INT, SC_BUILTIN);
    s->nparams = 1;
    s = sym_add("getchar", TY_INT, SC_BUILTIN);
    s->nparams = 0;
    s = sym_add("bdos", TY_INT, SC_BUILTIN);
    s->nparams = 2;
    s = sym_add("print_int", TY_VOID, SC_BUILTIN);
    s->nparams = 1;
    s = sym_add("print_uint", TY_VOID, SC_BUILTIN);
    s->nparams = 1;
    s = sym_add("print_hex", TY_VOID, SC_BUILTIN);
    s->nparams = 1;
}

static void emit_adjust_sp(int delta)
{
    if (delta == 0) {
        return;
    }
    if (delta == 2) {
        emit_line("        POP     BC");
        return;
    }
    if (delta == 4) {
        emit_line("        POP     BC");
        emit_line("        POP     BC");
        return;
    }
    io_puts("        LD      HL, ");
    io_put_hex4((unsigned int)delta & 0xFFFF);
    io_putc('\n');
    emit_line("        ADD     HL, SP");
    emit_line("        LD      SP, HL");
}

static void parse_stmt(void);

static void parse_local_decl(void)
{
    unsigned int base_t = parse_base_type(0);
    unsigned int t;
    char name[MAX_IDENT];
    unsigned int arr_len;
    unsigned int bytes;

    for (;;) {
        t = base_t;
        while (lex_match(TOK_STAR)) {
            t = ty_ptr_to(t);
        }
        if (g_tok != TOK_IDENT) {
            io_err_msg("expected local variable name");
            break;
        }
        cz_strcpy(name, g_tok_str, MAX_IDENT);
        lex_next();

        arr_len = 0;
        if (lex_match(TOK_LBRACK)) {
            arr_len = (unsigned int)parse_const_expr();
            lex_expect(TOK_RBRACK, "expected ']' in array decl");
            t = ty_ptr_to(t) | TY_ARRAY;
            bytes = arr_len * ty_elem_size(t);
            if (bytes == 0) {
                bytes = 1;
            }
            g_local_bytes += (int)bytes;
            local_add(name, t, SC_LOCAL, -g_local_bytes, arr_len);
            emit_adjust_sp(-(int)bytes);
        } else {
            g_local_bytes += 2;
            local_add(name, t, SC_LOCAL, -g_local_bytes, 0);
            if (lex_match(TOK_ASSIGN)) {
                parse_assign();
                if (ty_is_char(t)) {
                    if (ty_is_unsigned(t)) emit_zero_ext_l();
                    else emit_sign_ext_l();
                }
                emit_line("        PUSH    HL");
            } else {
                emit_line("        PUSH    HL");
            }
        }
        if (!lex_match(TOK_COMMA)) {
            break;
        }
    }
    lex_expect(TOK_SEMI, "expected ';' after local declaration");
}

static void parse_block(int is_func_body)
{
    unsigned int saved_lc = g_local_count;
    int saved_lb = g_local_bytes;

    lex_expect(TOK_LBRACE, "expected '{'");
    while (g_tok != TOK_RBRACE && g_tok != TOK_EOF) {
        if (is_type_token(g_tok)) {
            parse_local_decl();
        } else {
            parse_stmt();
        }
    }
    lex_expect(TOK_RBRACE, "expected '}'");

    if (!is_func_body && g_local_bytes > saved_lb) {
        emit_adjust_sp(g_local_bytes - saved_lb);
        g_local_bytes = saved_lb;
    }
    g_local_count = saved_lc;
}

static void emit_test_hl_jz(unsigned int lbl)
{
    emit_line("        LD      A, H");
    emit_line("        OR      L");
    emit_jp("Z", lbl);
}

static void parse_stmt(void)
{
    if (g_tok == TOK_LBRACE) {
        parse_block(0);
        return;
    }

    if (lex_match(TOK_SEMI)) {
        return;
    }

    if (lex_match(TOK_IF)) {
        unsigned int l_else = new_label();
        unsigned int l_end;
        lex_expect(TOK_LPAREN, "expected '(' after if");
        parse_expr();
        lex_expect(TOK_RPAREN, "expected ')' after if cond");
        emit_test_hl_jz(l_else);
        parse_stmt();
        if (lex_match(TOK_ELSE)) {
            l_end = new_label();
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
        unsigned int l_top = new_label();
        unsigned int l_end = new_label();
        lex_expect(TOK_LPAREN, "expected '(' after while");
        emit_label(l_top);
        parse_expr();
        lex_expect(TOK_RPAREN, "expected ')' after while cond");
        emit_test_hl_jz(l_end);
        if (g_loop_sp < MAX_LOOP_DEPTH) {
            g_loop_brk[g_loop_sp] = l_end;
            g_loop_cnt[g_loop_sp] = l_top;
            s_loop_lbytes[g_loop_sp] = g_local_bytes;
            g_loop_sp++;
        }
        parse_stmt();
        if (g_loop_sp > 0) {
            g_loop_sp--;
        }
        emit_jp(0, l_top);
        emit_label(l_end);
        return;
    }

    if (lex_match(TOK_DO)) {
        unsigned int l_top = new_label();
        unsigned int l_cnt = new_label();
        unsigned int l_end = new_label();
        emit_label(l_top);
        if (g_loop_sp < MAX_LOOP_DEPTH) {
            g_loop_brk[g_loop_sp] = l_end;
            g_loop_cnt[g_loop_sp] = l_cnt;
            s_loop_lbytes[g_loop_sp] = g_local_bytes;
            g_loop_sp++;
        }
        parse_stmt();
        if (g_loop_sp > 0) {
            g_loop_sp--;
        }
        emit_label(l_cnt);
        lex_expect(TOK_WHILE, "expected 'while' after do body");
        lex_expect(TOK_LPAREN, "expected '(' after while");
        parse_expr();
        lex_expect(TOK_RPAREN, "expected ')' after do-while cond");
        lex_expect(TOK_SEMI, "expected ';' after do-while");
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_jp("NZ", l_top);
        emit_label(l_end);
        return;
    }

    if (lex_match(TOK_FOR)) {
        unsigned int l_cond = new_label();
        unsigned int l_step = new_label();
        unsigned int l_body = new_label();
        unsigned int l_end = new_label();
        lex_expect(TOK_LPAREN, "expected '(' after for");
        if (g_tok != TOK_SEMI) {
            parse_expr();
        }
        lex_expect(TOK_SEMI, "expected ';' after for init");
        emit_label(l_cond);
        if (g_tok != TOK_SEMI) {
            parse_expr();
            emit_test_hl_jz(l_end);
        }
        lex_expect(TOK_SEMI, "expected ';' after for cond");
        emit_jp(0, l_body);
        emit_label(l_step);
        if (g_tok != TOK_RPAREN) {
            parse_expr();
        }
        lex_expect(TOK_RPAREN, "expected ')' after for step");
        emit_jp(0, l_cond);
        emit_label(l_body);
        if (g_loop_sp < MAX_LOOP_DEPTH) {
            g_loop_brk[g_loop_sp] = l_end;
            g_loop_cnt[g_loop_sp] = l_step;
            s_loop_lbytes[g_loop_sp] = g_local_bytes;
            g_loop_sp++;
        }
        parse_stmt();
        if (g_loop_sp > 0) {
            g_loop_sp--;
        }
        emit_jp(0, l_step);
        emit_label(l_end);
        return;
    }

    if (lex_match(TOK_BREAK)) {
        lex_expect(TOK_SEMI, "expected ';' after break");
        if (g_loop_sp == 0) {
            io_err_msg("break outside loop");
        } else {
            int diff = g_local_bytes - s_loop_lbytes[g_loop_sp - 1];
            if (diff > 0) {
                emit_adjust_sp(diff);
            }
            emit_jp(0, g_loop_brk[g_loop_sp - 1]);
        }
        return;
    }

    if (lex_match(TOK_CONTINUE)) {
        lex_expect(TOK_SEMI, "expected ';' after continue");
        if (g_loop_sp == 0) {
            io_err_msg("continue outside loop");
        } else {
            int diff = g_local_bytes - s_loop_lbytes[g_loop_sp - 1];
            if (diff > 0) {
                emit_adjust_sp(diff);
            }
            emit_jp(0, g_loop_cnt[g_loop_sp - 1]);
        }
        return;
    }

    if (lex_match(TOK_RETURN)) {
        if (g_tok != TOK_SEMI) {
            parse_expr();
            if (ty_is_char(g_cur_ret_type)) {
                if (ty_is_unsigned(g_cur_ret_type)) emit_zero_ext_l();
                else emit_sign_ext_l();
            }
        }
        lex_expect(TOK_SEMI, "expected ';' after return");
        emit_jp(0, g_cur_ret_lbl);
        return;
    }

    parse_expr();
    lex_expect(TOK_SEMI, "expected ';'");
}

static void parse_func_def(Sym *fn)
{
    unsigned int ptypes[MAX_PARAMS];
    char pnames[MAX_PARAMS][MAX_IDENT];
    unsigned int np = 0;
    unsigned int i;

    lex_next(); /* consume '(' */
    if (g_tok != TOK_RPAREN) {
        if (g_tok == TOK_VOID) {
            lex_next();
            if (g_tok != TOK_RPAREN) {
                /* void *p parameter */
                unsigned int pt = TY_VOID;
                while (lex_match(TOK_STAR)) {
                    pt = ty_ptr_to(pt);
                }
                ptypes[np] = pt;
                if (g_tok == TOK_IDENT) {
                    cz_strcpy(pnames[np], g_tok_str, MAX_IDENT);
                    lex_next();
                } else {
                    pnames[np][0] = 0;
                }
                np++;
                while (lex_match(TOK_COMMA)) {
                    pt = parse_type_spec(0);
                    if (np < MAX_PARAMS) {
                        ptypes[np] = pt;
                        if (g_tok == TOK_IDENT) {
                            cz_strcpy(pnames[np], g_tok_str, MAX_IDENT);
                            lex_next();
                        } else {
                            pnames[np][0] = 0;
                        }
                        if (lex_match(TOK_LBRACK)) {
                            lex_expect(TOK_RBRACK, "expected ']'");
                            ptypes[np] = ty_ptr_to(ptypes[np]);
                        }
                        np++;
                    }
                }
            }
        } else {
            for (;;) {
                unsigned int pt = parse_type_spec(0);
                if (np < MAX_PARAMS) {
                    ptypes[np] = pt;
                    if (g_tok == TOK_IDENT) {
                        cz_strcpy(pnames[np], g_tok_str, MAX_IDENT);
                        lex_next();
                    } else {
                        pnames[np][0] = 0;
                    }
                    if (lex_match(TOK_LBRACK)) {
                        lex_expect(TOK_RBRACK, "expected ']'");
                        ptypes[np] = ty_ptr_to(ptypes[np]);
                    }
                    np++;
                }
                if (!lex_match(TOK_COMMA)) {
                    break;
                }
            }
        }
    }
    lex_expect(TOK_RPAREN, "expected ')' after parameter list");

    if (fn->sclass != SC_BUILTIN) {
        fn->sclass = SC_FUNC;
    }
    fn->nparams = (unsigned char)np;

    /* Function prototype only? */
    if (lex_match(TOK_SEMI)) {
        return;
    }
    fn->sclass = SC_FUNC;

    fn->defined = 1;
    g_local_count = 0;
    g_local_bytes = 0;
    g_cur_ret_type = fn->type;
    g_cur_ret_lbl = new_label();
    g_cur_nparams = (unsigned char)np;

    /* Arguments pushed left-to-right: param k is at IX + 4 + 2*(np-1-k) */
    for (i = 0; i < np; i++) {
        int off = 4 + (int)((np - 1 - i) * 2);
        local_add(pnames[i], ptypes[i], SC_PARAM, off, 0);
    }

    emit_fn_label(fn->name);
    /* Always establish IX frame if params exist or function body has locals */
    g_cur_has_frame = 1;
    emit_line("        PUSH    IX");
    emit_line("        LD      IX, 0");
    emit_line("        ADD     IX, SP");

    parse_block(1);

    emit_label(g_cur_ret_lbl);
    emit_line("        LD      SP, IX");
    emit_line("        POP     IX");
    emit_line("        RET");
    g_local_count = 0;
    g_local_bytes = 0;
}

void parse_translation_unit(void)
{
    unsigned int base_t;
    unsigned int t;
    unsigned char sc;
    char name[MAX_IDENT];
    Sym *s;

    while (g_tok != TOK_EOF) {
        if (lex_match(TOK_SEMI)) {
            continue;
        }
        base_t = parse_base_type(&sc);
        t = base_t;
        while (lex_match(TOK_STAR)) {
            t = ty_ptr_to(t);
        }
        if (g_tok != TOK_IDENT) {
            io_err_msg("expected top-level identifier");
            lex_next();
            continue;
        }
        cz_strcpy(name, g_tok_str, MAX_IDENT);
        lex_next();

        if (g_tok == TOK_LPAREN) {
            s = sym_add(name, t, SC_FUNC);
            parse_func_def(s);
            continue;
        }

        /* Global variable declaration(s) */
        for (;;) {
            s = sym_add(name, t, SC_GLOBAL);
            s->defined = 1;
            if (lex_match(TOK_LBRACK)) {
                unsigned int alen = (unsigned int)parse_const_expr();
                lex_expect(TOK_RBRACK, "expected ']' in global array");
                s->type = ty_ptr_to(t) | TY_ARRAY;
                s->arr_len = alen;
            } else if (lex_match(TOK_ASSIGN)) {
                s->has_init = 1;
                if (g_tok == TOK_STR) {
                    s->init_str = add_string_lit(g_tok_str, g_tok_slen);
                    lex_next();
                } else {
                    s->init_val = parse_const_expr();
                }
            }
            if (!lex_match(TOK_COMMA)) {
                break;
            }
            t = base_t;
            while (lex_match(TOK_STAR)) {
                t = ty_ptr_to(t);
            }
            if (g_tok != TOK_IDENT) {
                io_err_msg("expected global variable name");
                break;
            }
            cz_strcpy(name, g_tok_str, MAX_IDENT);
            lex_next();
        }
        lex_expect(TOK_SEMI, "expected ';' after global declaration");
    }
}
