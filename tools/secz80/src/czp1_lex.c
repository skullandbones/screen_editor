/*
 * czp1_lex.c - Lexer & Mini-Preprocessor for SEZP1 (Pass 1 Front-End)
 * Supports #define, #undef, #ifdef/#ifndef/#else/#endif, #include, #asm,
 * 32-bit integer literals, ANSI C89 + C99-Lite keywords, and 1-token unget.
 */

#define CZ_NO_FILE_IO
#define P1_NEED_IO
#define P1_NEED_LEX
#include "cz80_p1.h"

unsigned char g_tok = TOK_EOF;
long          g_tok_val = 0;
unsigned char g_tok_is_long = 0;
unsigned char g_tok_is_unsigned = 0;
char          g_tok_str[MAX_STR_LIT];
unsigned int  g_tok_slen = 0;

static unsigned char s_has_unget = 0;
static unsigned char s_ug_tok = 0;
static long          s_ug_val = 0;
static unsigned char s_ug_long = 0;
static unsigned char s_ug_unsig = 0;
static char          s_ug_str[MAX_IDENT];

static Macro         s_macros[MAX_MACROS];
static unsigned int  s_macro_count = 0;
static char          s_macro_pool[MAX_MACRO_POOL];
static unsigned int  s_macro_used = 0;

static const char   *s_exp_ptr = 0;
static int           s_saved_ch = -2;
static int           s_cur_ch = 0;
static unsigned char s_at_bol = 1;

static unsigned char s_if_skip[MAX_IF_DEPTH];
static unsigned char s_if_sp = 0;
static unsigned char s_skipping = 0;

static int is_alpha(int c) P1_FAST
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

static int is_digit(int c) P1_FAST
{
    return c >= '0' && c <= '9';
}

static int is_alnum(int c) P1_FAST
{
    return is_alpha(c) || is_digit(c);
}

static int is_hex(int c) P1_FAST
{
    return is_digit(c) || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
}

static int hex_val(int c) P1_FAST
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return c - 'A' + 10;
}

static void next_ch(void)
{
    if (s_exp_ptr) {
        if (*s_exp_ptr) {
            s_cur_ch = (unsigned char)*s_exp_ptr++;
            return;
        }
        s_exp_ptr = 0;
        if (s_saved_ch != -2) {
            s_cur_ch = s_saved_ch;
            s_saved_ch = -2;
            return;
        }
    }
    if (s_cur_ch == '\n') {
        g_cur_line++;
        g_cur_col = 1;
        s_at_bol = 1;
    } else if (s_cur_ch >= 0) {
        g_cur_col++;
        if (s_cur_ch != ' ' && s_cur_ch != '\t' && s_cur_ch != 0) {
            s_at_bol = 0;
        }
    }
    s_cur_ch = p1_getc();
}

static Macro *macro_find(const char *name) P1_FAST
{
    unsigned int i;
    for (i = 0; i < s_macro_count; i++) {
        if (s_macros[i].active && cz_b_strcmp(s_macros[i].name, name) == 0) {
            return &s_macros[i];
        }
    }
    return 0;
}

static void macro_define(const char *name, const char *val) P1_CALLEE
{
    Macro *m;
    unsigned int len, i;

    m = macro_find(name);
    if (!m) {
        if (s_macro_count >= MAX_MACROS) {
            p1_err_msg("macro table full");
            return;
        }
        m = &s_macros[s_macro_count++];
        m->name = name_intern(name);
    }
    len = cz_b_strlen(val);
    if (len == 0) {
        m->pool_off = 0;
        m->active = 1;
        return;
    }
    if (s_macro_used + len + 2 >= MAX_MACRO_POOL) {
        p1_err_msg("macro pool full");
        return;
    }
    m->pool_off = s_macro_used;
    for (i = 0; i < len; i++) s_macro_pool[s_macro_used++] = val[i];
    s_macro_pool[s_macro_used++] = ' ';
    s_macro_pool[s_macro_used++] = 0;
    m->active = 1;
}

static void skip_to_eol(void)
{
    while (s_cur_ch != -1 && s_cur_ch != '\n') next_ch();
}

static void skip_hws(void)
{
    while (s_cur_ch == ' ' || s_cur_ch == '\t') next_ch();
}

static void skip_block_cmt(void)
{
    next_ch();
    while (s_cur_ch != -1) {
        if (s_cur_ch == '*') {
            next_ch();
            if (s_cur_ch == '/') { next_ch(); return; }
        } else {
            next_ch();
        }
    }
}

static void read_pp_ident(char *buf, unsigned int maxn) P1_CALLEE
{
    unsigned int i = 0;
    skip_hws();
    while (is_alnum(s_cur_ch)) {
        if (i + 1 < maxn) buf[i++] = (char)s_cur_ch;
        next_ch();
    }
    buf[i] = 0;
}

static void recalc_skip(void)
{
    unsigned int i;
    s_skipping = 0;
    for (i = 0; i < s_if_sp; i++) {
        if (s_if_skip[i]) {
            s_skipping = 1;
            return;
        }
    }
}

static void handle_inline_asm(void)
{
    unsigned int n;

    skip_to_eol();
    if (s_cur_ch == '\n') next_ch();
    if (!s_skipping) ir_emit_asm_line(";#asm");
    while (s_cur_ch != -1) {
        n = 0;
        while (s_cur_ch != -1 && s_cur_ch != '\n') {
            if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = (char)s_cur_ch;
            next_ch();
        }
        g_tok_str[n] = 0;
        if (s_cur_ch == '\n') next_ch();
        {
            unsigned int p = 0;
            while (g_tok_str[p] == ' ' || g_tok_str[p] == '\t') p++;
            if (cz_b_strcmp(g_tok_str + p, "#endasm") == 0) {
                if (!s_skipping) ir_emit_asm_line(";#endasm");
                return;
            }
        }
        if (!s_skipping) ir_emit_asm_line(g_tok_str);
    }
    p1_err_msg("unterm #asm");
}

static void handle_directive(void)
{
    unsigned int n;
    int delim;

    next_ch();
    read_pp_ident(g_tok_str, 16);

    if (cz_b_strcmp(g_tok_str, "line") == 0) {
        unsigned int ln = 0;
        skip_hws();
        while (is_digit(s_cur_ch)) {
            ln = ln * 10 + (unsigned int)(s_cur_ch - '0');
            next_ch();
        }
        skip_hws();
        if (s_cur_ch == '"') {
            next_ch();
            n = 0;
            while (s_cur_ch != -1 && s_cur_ch != '"' && s_cur_ch != '\n') {
                if (n + 1 < CUR_FILE_MAX) g_cur_file[n++] = (char)s_cur_ch;
                next_ch();
            }
            g_cur_file[n] = 0;
        }
        skip_to_eol();
        if (ln > 0) g_cur_line = ln - 1;
        return;
    }

    if (cz_b_strcmp(g_tok_str, "ifdef") == 0 ||
        cz_b_strcmp(g_tok_str, "ifndef") == 0) {
        int is_ndef = (g_tok_str[2] == 'n');
        read_pp_ident(s_ug_str, MAX_IDENT);
        skip_to_eol();
        if (s_if_sp >= MAX_IF_DEPTH) {
            p1_err_msg("ifdef depth");
            return;
        }
        if (s_skipping) {
            s_if_skip[s_if_sp++] = 1;
        } else {
            int defd = (macro_find(s_ug_str) != 0);
            s_if_skip[s_if_sp++] = (unsigned char)(is_ndef ? defd : !defd);
        }
        recalc_skip();
        return;
    }
    if (cz_b_strcmp(g_tok_str, "else") == 0) {
        skip_to_eol();
        if (s_if_sp == 0) { p1_err_msg("stray #else"); return; }
        s_if_skip[s_if_sp - 1] = (unsigned char)(!s_if_skip[s_if_sp - 1]);
        recalc_skip();
        return;
    }
    if (cz_b_strcmp(g_tok_str, "endif") == 0) {
        skip_to_eol();
        if (s_if_sp == 0) { p1_err_msg("stray #endif"); return; }
        s_if_sp--;
        recalc_skip();
        return;
    }
    if (s_skipping) { skip_to_eol(); return; }

    if (cz_b_strcmp(g_tok_str, "define") == 0) {
        read_pp_ident(s_ug_str, MAX_IDENT);
        skip_hws();
        n = 0;
        while (s_cur_ch != -1 && s_cur_ch != '\n') {
            if (s_cur_ch == '/') {
                next_ch();
                if (s_cur_ch == '/') { skip_to_eol(); break; }
                if (s_cur_ch == '*') { skip_block_cmt(); break; }
                if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = '/';
                continue;
            }
            if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = (char)s_cur_ch;
            next_ch();
        }
        while (n > 0 && (g_tok_str[n - 1] == ' ' ||
                         g_tok_str[n - 1] == '\t')) n--;
        g_tok_str[n] = 0;
        if (s_ug_str[0]) macro_define(s_ug_str, g_tok_str);
        return;
    }

    if (cz_b_strcmp(g_tok_str, "undef") == 0) {
        Macro *m;
        read_pp_ident(s_ug_str, MAX_IDENT);
        skip_to_eol();
        m = macro_find(s_ug_str);
        if (m) m->active = 0;
        return;
    }

    if (cz_b_strcmp(g_tok_str, "include") == 0) {
        skip_hws();
        if (s_cur_ch == '"') delim = '"';
        else if (s_cur_ch == '<') delim = '>';
        else { p1_err_msg("bad #include"); skip_to_eol(); return; }
        next_ch();
        n = 0;
        while (s_cur_ch != -1 && s_cur_ch != '\n' && s_cur_ch != delim) {
            if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = (char)s_cur_ch;
            next_ch();
        }
        g_tok_str[n] = 0;
        skip_to_eol();
        if (p1_push_include(g_tok_str)) {
            s_cur_ch = p1_getc();
            s_at_bol = 1;
        }
        return;
    }

    if (cz_b_strcmp(g_tok_str, "asm") == 0) {
        handle_inline_asm();
        return;
    }
    skip_to_eol();
}

static int read_escape(void)
{
    int c;
    next_ch();
    c = s_cur_ch;
    if (c == -1) return 0;
    next_ch();
    if (c == 'n') return '\n';
    if (c == 'r') return '\r';
    if (c == 't') return '\t';
    if (c == '0') return 0;
    if (c == '\\') return '\\';
    if (c == '\'') return '\'';
    if (c == '"') return '"';
    if (c == 'x' || c == 'X') {
        int v = 0;
        while (is_hex(s_cur_ch)) {
            v = (v << 4) | hex_val(s_cur_ch);
            next_ch();
        }
        return v & 0xFF;
    }
    return c;
}

static unsigned char lookup_keyword(const char *s) P1_FAST
{
    static const char kwn[] =
        "char\0int\0short\0long\0unsigned\0signed\0void\0float\0double\0"
        "const\0volatile\0static\0extern\0struct\0union\0enum\0typedef\0"
        "if\0else\0while\0for\0do\0switch\0case\0default\0goto\0return\0"
        "break\0continue\0sizeof\0__fastcall\0__naked\0__callee\0"
        "register\0__banked\0__far\0_Bool\0inline\0restrict\0";
    static const unsigned char kwt[] = {
        TOK_CHAR, TOK_INT, TOK_SHORT, TOK_LONG, TOK_UNSIGNED, TOK_SIGNED,
        TOK_VOID, TOK_FLOAT, TOK_DOUBLE, TOK_CONST, TOK_VOLATILE, TOK_STATIC,
        TOK_EXTERN, TOK_STRUCT, TOK_UNION, TOK_ENUM, TOK_TYPEDEF, TOK_IF,
        TOK_ELSE, TOK_WHILE, TOK_FOR, TOK_DO, TOK_SWITCH, TOK_CASE,
        TOK_DEFAULT, TOK_GOTO, TOK_RETURN, TOK_BREAK, TOK_CONTINUE,
        TOK_SIZEOF, TOK_FASTCALL, TOK_NAKED, TOK_CALLEE, TOK_REGISTER,
        TOK_BANKED, TOK_FAR, TOK_BOOL, TOK_INLINE, TOK_RESTRICT
    };
    const char *p = kwn;
    unsigned int i = 0;
    while (*p) {
        if (cz_b_strcmp(s, p) == 0) return kwt[i];
        while (*p++) { }
        i++;
    }
    return TOK_IDENT;
}

static unsigned int scan_digits(unsigned int n) P1_FAST
{
    while (is_digit(s_cur_ch)) {
        if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = (char)s_cur_ch;
        next_ch();
    }
    return n;
}

static void finish_f32_lit(unsigned int n) P1_FAST
{
    if (s_cur_ch == '.') {
        if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = '.';
        next_ch();
    }
    n = scan_digits(n);
    if (s_cur_ch == 'e' || s_cur_ch == 'E') {
        if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = (char)s_cur_ch;
        next_ch();
        if (s_cur_ch == '+' || s_cur_ch == '-') {
            if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = (char)s_cur_ch;
            next_ch();
        }
        n = scan_digits(n);
    }
    g_tok_str[n] = 0;
    g_tok_slen = n;
    if (s_cur_ch == 'f' || s_cur_ch == 'F' ||
        s_cur_ch == 'l' || s_cur_ch == 'L') {
        next_ch();
    }
    g_tok = TOK_FNUM;
}

void lex_unget(unsigned char tok, const char *str, long val)
{
    s_has_unget = 1;
    s_ug_tok = g_tok;
    s_ug_val = g_tok_val;
    s_ug_long = g_tok_is_long;
    s_ug_unsig = g_tok_is_unsigned;
    cz_b_strcpy(s_ug_str, g_tok_str, MAX_IDENT);
    g_tok = tok;
    g_tok_val = val;
    g_tok_is_long = 0;
    g_tok_is_unsigned = 0;
    if (str) {
        cz_b_strcpy(g_tok_str, str, MAX_IDENT);
        g_tok_slen = cz_b_strlen(g_tok_str);
    }
}

void lex_init(void)
{
    s_has_unget = 0;
    s_macro_count = 0;
    s_macro_pool[0] = 0;
    s_macro_used = 1;
    s_exp_ptr = 0;
    s_saved_ch = -2;
    s_if_sp = 0;
    s_skipping = 0;
    s_at_bol = 1;
    s_cur_ch = p1_getc();
    macro_define("__SECZ80__", "1");
    if (g_cpu_z180) macro_define("__Z180__", "1");
    else macro_define("__Z80__", "1");
    lex_next();
}

static unsigned char lex_eq(unsigned char base, unsigned char eq_tok) P1_CALLEE
{
    if (s_cur_ch == '=') { next_ch(); return eq_tok; }
    return base;
}

static unsigned char lex_dbl_eq(int ch, unsigned char base,
                                unsigned char dbl_tok, unsigned char eq_tok)
                     P1_CALLEE
{
    if (s_cur_ch == ch) { next_ch(); return dbl_tok; }
    return lex_eq(base, eq_tok);
}

void lex_next(void)
{
    unsigned int n;
    int c;

    if (s_has_unget) {
        s_has_unget = 0;
        g_tok = s_ug_tok;
        g_tok_val = s_ug_val;
        g_tok_is_long = s_ug_long;
        g_tok_is_unsigned = s_ug_unsig;
        cz_b_strcpy(g_tok_str, s_ug_str, MAX_IDENT);
        g_tok_slen = cz_b_strlen(g_tok_str);
        return;
    }

    g_tok_is_long = 0;
    g_tok_is_unsigned = 0;

    for (;;) {
        while (s_cur_ch == ' ' || s_cur_ch == '\t' || s_cur_ch == '\n') {
            next_ch();
        }
        if (s_cur_ch == -1) { g_tok = TOK_EOF; return; }
        if (s_cur_ch == '#' && s_at_bol && !s_exp_ptr) {
            handle_directive();
            continue;
        }
        if (s_cur_ch == '/') {
            g_tok_line = g_cur_line;
            g_tok_col = g_cur_col;
            next_ch();
            if (s_cur_ch == '/') { skip_to_eol(); continue; }
            if (s_cur_ch == '*') { skip_block_cmt(); continue; }
            if (s_skipping) continue;
            if (s_cur_ch == '=') { next_ch(); g_tok = TOK_SLASHEQ; }
            else g_tok = TOK_SLASH;
            return;
        }
        if (s_skipping) { skip_to_eol(); continue; }
        g_tok_line = g_cur_line;
        g_tok_col = g_cur_col;

        if (is_alpha(s_cur_ch)) {
            Macro *m;
            n = 0;
            while (is_alnum(s_cur_ch)) {
                if (n + 1 < MAX_IDENT) g_tok_str[n++] = (char)s_cur_ch;
                next_ch();
            }
            g_tok_str[n] = 0;
            g_tok_slen = n;
            if (!s_exp_ptr) {
                m = macro_find(g_tok_str);
                if (m) {
                    if (s_macro_pool[m->pool_off]) {
                        s_saved_ch = s_cur_ch;
                        s_exp_ptr = &s_macro_pool[m->pool_off];
                        next_ch();
                    }
                    continue;
                }
            }
            g_tok = lookup_keyword(g_tok_str);
            return;
        }

        if (is_digit(s_cur_ch)) {
            static unsigned long s_lv;
            unsigned int ni = 0, is_oct = 0, k;

            s_lv = 0UL;
            if (s_cur_ch == '0') {
                g_tok_str[ni++] = '0';
                next_ch();
                if (s_cur_ch == 'x' || s_cur_ch == 'X') {
                    next_ch();
                    while (is_hex(s_cur_ch)) {
                        s_lv = (s_lv << 4) | (unsigned long)hex_val(s_cur_ch);
                        next_ch();
                    }
                    goto int_sfx;
                }
                is_oct = 1;
            }
            ni = scan_digits(ni);
            if (s_cur_ch == '.' || s_cur_ch == 'e' || s_cur_ch == 'E') {
                finish_f32_lit(ni);
                return;
            }
            for (k = 0; k < ni; k++) {
                unsigned long d = (unsigned long)(g_tok_str[k] - '0');
                s_lv = is_oct ? ((s_lv << 3) | d) : (s_lv * 10UL + d);
            }
        int_sfx:
            while (s_cur_ch == 'u' || s_cur_ch == 'U' ||
                   s_cur_ch == 'l' || s_cur_ch == 'L') {
                if (s_cur_ch == 'l' || s_cur_ch == 'L') g_tok_is_long = 1;
                else g_tok_is_unsigned = 1;
                next_ch();
            }
            if (s_lv > 65535UL) g_tok_is_long = 1;
            g_tok = TOK_NUM;
            g_tok_val = (long)s_lv;
            return;
        }

        if (s_cur_ch == '\'') {
            next_ch();
            if (s_cur_ch == '\\') g_tok_val = (long)read_escape();
            else { g_tok_val = (long)s_cur_ch; next_ch(); }
            if (s_cur_ch == '\'') next_ch();
            else p1_err_msg("unterm char");
            g_tok = TOK_NUM;
            return;
        }

        if (s_cur_ch == '"') {
            next_ch();
            n = 0;
            while (s_cur_ch != -1 && s_cur_ch != '"' && s_cur_ch != '\n') {
                if (s_cur_ch == '\\') c = read_escape();
                else { c = s_cur_ch; next_ch(); }
                if (n + 1 < MAX_STR_LIT) g_tok_str[n++] = (char)c;
            }
            g_tok_str[n] = 0;
            g_tok_slen = n;
            if (s_cur_ch == '"') next_ch();
            else p1_err_msg("unterm str");
            g_tok = TOK_STR;
            return;
        }

        c = s_cur_ch;
        next_ch();
        {
            static const char sch[] = "(){}[];,~?:";
            static const unsigned char stk[] = {
                TOK_LPAREN, TOK_RPAREN, TOK_LBRACE, TOK_RBRACE,
                TOK_LBRACK, TOK_RBRACK, TOK_SEMI, TOK_COMMA,
                TOK_TILDE, TOK_QUEST, TOK_COLON
            };
            for (n = 0; sch[n]; n++) {
                if (c == sch[n]) { g_tok = stk[n]; return; }
            }
        }
        {
            static const char dch[] = "+&|";
            static const unsigned char dt1[] = { TOK_PLUS, TOK_AMP, TOK_PIPE };
            static const unsigned char dt2[] = { TOK_INC, TOK_LAND, TOK_LOR };
            static const unsigned char dt3[] = {
                TOK_PLUSEQ, TOK_ANDEQ, TOK_OREQ
            };
            for (n = 0; dch[n]; n++) {
                if (c == dch[n]) {
                    g_tok = lex_dbl_eq(c, dt1[n], dt2[n], dt3[n]);
                    return;
                }
            }
        }
        if (c == '-') {
            if (s_cur_ch == '>') { next_ch(); g_tok = TOK_ARROW; return; }
            g_tok = lex_dbl_eq('-', TOK_MINUS, TOK_DEC, TOK_MINUSEQ);
            return;
        }
        {
            static const char ech[] = "*%^!=";
            static const unsigned char et1[] = {
                TOK_STAR, TOK_PERCENT, TOK_CARET, TOK_BANG, TOK_ASSIGN
            };
            static const unsigned char et2[] = {
                TOK_STAREQ, TOK_MODEQ, TOK_XOREQ, TOK_NE, TOK_EQ
            };
            for (n = 0; ech[n]; n++) {
                if (c == ech[n]) { g_tok = lex_eq(et1[n], et2[n]); return; }
            }
        }
        if (c == '<') {
            if (s_cur_ch == '<') {
                next_ch(); g_tok = lex_eq(TOK_SHL, TOK_SHLEQ);
            } else g_tok = lex_eq(TOK_LT, TOK_LE);
            return;
        }
        if (c == '>') {
            if (s_cur_ch == '>') {
                next_ch(); g_tok = lex_eq(TOK_SHR, TOK_SHREQ);
            } else g_tok = lex_eq(TOK_GT, TOK_GE);
            return;
        }
        if (c == '.') {
            if (is_digit(s_cur_ch)) {
                g_tok_str[0] = '.';
                finish_f32_lit(1);
                return;
            }
            if (s_cur_ch == '.') {
                next_ch();
                if (s_cur_ch == '.') { next_ch(); g_tok = TOK_ELLIPSIS; }
                else { p1_err_msg("expected '...'"); g_tok = TOK_DOT; }
            } else g_tok = TOK_DOT;
            return;
        }
        p1_err_msg("bad char");
    }
}

int lex_match(unsigned int tok) P1_FAST
{
    if (g_tok == tok) {
        lex_next();
        return 1;
    }
    return 0;
}

int lex_expect(unsigned int tok) P1_FAST
{
    if (g_tok == tok) {
        lex_next();
        return 1;
    }
    p1_err_msg("syntax");
    return 0;
}
