/*
 * cz80_lex.c - Lexer & Mini-Preprocessor for CZCC1
 * Supports #define, #undef, #ifdef/#ifndef/#else/#endif, #include, #asm.
 */

#include "cz80_defs.h"

unsigned char g_tok = TOK_EOF;
int           g_tok_val = 0;
char          g_tok_str[MAX_STR_LIT];
unsigned int  g_tok_slen = 0;

static Macro         s_macros[MAX_MACROS];
static unsigned int  s_macro_count = 0;
static char          s_macro_pool[MAX_MACRO_POOL];
static unsigned int  s_macro_used = 0;

/* Macro expansion input stack (1-level expansion buffer) */
static const char   *s_exp_ptr = 0;
static int           s_saved_ch = -2;
static int           s_cur_ch = 0;
static unsigned char s_at_bol = 1;

/* Conditional compilation stack */
static unsigned char s_if_skip[MAX_IF_DEPTH];
static unsigned char s_if_sp = 0;
static unsigned char s_skipping = 0;

static int is_alpha(int c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

static int is_digit(int c)
{
    return c >= '0' && c <= '9';
}

static int is_alnum(int c)
{
    return is_alpha(c) || is_digit(c);
}

static int is_hex(int c)
{
    return is_digit(c) || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
}

static int hex_val(int c)
{
    if (c >= '0' && c <= '9') {
        return c - '0';
    }
    if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
    }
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
        s_at_bol = 1;
    } else if (s_cur_ch != ' ' && s_cur_ch != '\t' && s_cur_ch != 0) {
        s_at_bol = 0;
    }
    s_cur_ch = io_getc();
}

static Macro *macro_find(const char *name)
{
    unsigned int i;
    for (i = 0; i < s_macro_count; i++) {
        if (s_macros[i].active && cz_strcmp(s_macros[i].name, name) == 0) {
            return &s_macros[i];
        }
    }
    return 0;
}

static void macro_define(const char *name, const char *val)
{
    Macro *m;
    unsigned int len;
    unsigned int i;

    m = macro_find(name);
    if (!m) {
        if (s_macro_count >= MAX_MACROS) {
            io_err_msg("macro table full");
            return;
        }
        m = &s_macros[s_macro_count++];
        cz_strcpy(m->name, name, MAX_IDENT);
    }
    len = cz_strlen(val);
    if (s_macro_used + len + 2 >= MAX_MACRO_POOL) {
        io_err_msg("macro pool full");
        return;
    }
    m->pool_off = s_macro_used;
    for (i = 0; i < len; i++) {
        s_macro_pool[s_macro_used++] = val[i];
    }
    s_macro_pool[s_macro_used++] = ' ';
    s_macro_pool[s_macro_used++] = 0;
    m->active = 1;
}

static void skip_to_eol(void)
{
    while (s_cur_ch != -1 && s_cur_ch != '\n') {
        next_ch();
    }
}

static void read_pp_ident(char *buf, unsigned int maxn)
{
    unsigned int i = 0;
    while (s_cur_ch == ' ' || s_cur_ch == '\t') {
        next_ch();
    }
    while (is_alnum(s_cur_ch)) {
        if (i + 1 < maxn) {
            buf[i++] = (char)s_cur_ch;
        }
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
    char line[128];
    unsigned int n;

    skip_to_eol();
    if (s_cur_ch == '\n') {
        next_ch();
    }
    while (s_cur_ch != -1) {
        n = 0;
        while (s_cur_ch != -1 && s_cur_ch != '\n') {
            if (n + 1 < sizeof(line)) {
                line[n++] = (char)s_cur_ch;
            }
            next_ch();
        }
        line[n] = 0;
        if (s_cur_ch == '\n') {
            next_ch();
        }
        /* Check for #endasm */
        {
            unsigned int p = 0;
            while (line[p] == ' ' || line[p] == '\t') {
                p++;
            }
            if (cz_strcmp(line + p, "#endasm") == 0) {
                return;
            }
        }
        if (!s_skipping) {
            emit_line(line);
        }
    }
    io_err_msg("unterminated #asm block");
}

static void handle_directive(void)
{
    char dir[24];
    char name[MAX_IDENT];
    char val[96];
    unsigned int n;
    int delim;

    next_ch(); /* consume '#' */
    read_pp_ident(dir, sizeof(dir));

    if (cz_strcmp(dir, "ifdef") == 0 || cz_strcmp(dir, "ifndef") == 0) {
        int is_ndef = (dir[2] == 'n');
        read_pp_ident(name, sizeof(name));
        skip_to_eol();
        if (s_if_sp >= MAX_IF_DEPTH) {
            io_err_msg("#ifdef nesting too deep");
            return;
        }
        if (s_skipping) {
            s_if_skip[s_if_sp++] = 1;
        } else {
            int defd = (macro_find(name) != 0);
            s_if_skip[s_if_sp++] = (unsigned char)(is_ndef ? defd : !defd);
        }
        recalc_skip();
        return;
    }
    if (cz_strcmp(dir, "else") == 0) {
        skip_to_eol();
        if (s_if_sp == 0) {
            io_err_msg("#else without #ifdef");
            return;
        }
        s_if_skip[s_if_sp - 1] = (unsigned char)(!s_if_skip[s_if_sp - 1]);
        recalc_skip();
        return;
    }
    if (cz_strcmp(dir, "endif") == 0) {
        skip_to_eol();
        if (s_if_sp == 0) {
            io_err_msg("#endif without #ifdef");
            return;
        }
        s_if_sp--;
        recalc_skip();
        return;
    }

    if (s_skipping) {
        skip_to_eol();
        return;
    }

    if (cz_strcmp(dir, "define") == 0) {
        read_pp_ident(name, sizeof(name));
        while (s_cur_ch == ' ' || s_cur_ch == '\t') {
            next_ch();
        }
        n = 0;
        while (s_cur_ch != -1 && s_cur_ch != '\n') {
            if (s_cur_ch == '/') {
                next_ch();
                if (s_cur_ch == '/') {
                    skip_to_eol();
                    break;
                } else if (s_cur_ch == '*') {
                    next_ch();
                    while (s_cur_ch != -1) {
                        if (s_cur_ch == '*') {
                            next_ch();
                            if (s_cur_ch == '/') {
                                next_ch();
                                break;
                            }
                        } else {
                            next_ch();
                        }
                    }
                    break;
                }
                if (n + 1 < sizeof(val)) {
                    val[n++] = '/';
                }
                continue;
            }
            if (n + 1 < sizeof(val)) {
                val[n++] = (char)s_cur_ch;
            }
            next_ch();
        }
        while (n > 0 && (val[n - 1] == ' ' || val[n - 1] == '\t')) {
            n--;
        }
        val[n] = 0;
        if (name[0]) {
            macro_define(name, val);
        }
        return;
    }

    if (cz_strcmp(dir, "undef") == 0) {
        Macro *m;
        read_pp_ident(name, sizeof(name));
        skip_to_eol();
        m = macro_find(name);
        if (m) {
            m->active = 0;
        }
        return;
    }

    if (cz_strcmp(dir, "include") == 0) {
        while (s_cur_ch == ' ' || s_cur_ch == '\t') {
            next_ch();
        }
        if (s_cur_ch == '"') {
            delim = '"';
        } else if (s_cur_ch == '<') {
            delim = '>';
        } else {
            io_err_msg("expected include filename");
            skip_to_eol();
            return;
        }
        next_ch();
        n = 0;
        while (s_cur_ch != -1 && s_cur_ch != '\n' && s_cur_ch != delim) {
            if (n + 1 < sizeof(val)) {
                val[n++] = (char)s_cur_ch;
            }
            next_ch();
        }
        val[n] = 0;
        skip_to_eol();
        if (io_push_include(val)) {
            s_cur_ch = io_getc();
            s_at_bol = 1;
        }
        return;
    }

    if (cz_strcmp(dir, "asm") == 0) {
        handle_inline_asm();
        return;
    }

    /* Ignore unknown directives like #pragma */
    skip_to_eol();
}

static int read_escape(void)
{
    int c;
    next_ch();
    c = s_cur_ch;
    if (c == -1) {
        return 0;
    }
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

static unsigned char lookup_keyword(const char *s)
{
    if (cz_strcmp(s, "char") == 0)     return TOK_CHAR;
    if (cz_strcmp(s, "int") == 0)      return TOK_INT;
    if (cz_strcmp(s, "short") == 0)    return TOK_SHORT;
    if (cz_strcmp(s, "unsigned") == 0) return TOK_UNSIGNED;
    if (cz_strcmp(s, "signed") == 0)   return TOK_SIGNED;
    if (cz_strcmp(s, "void") == 0)     return TOK_VOID;
    if (cz_strcmp(s, "const") == 0)    return TOK_CONST;
    if (cz_strcmp(s, "static") == 0)   return TOK_STATIC;
    if (cz_strcmp(s, "extern") == 0)   return TOK_EXTERN;
    if (cz_strcmp(s, "if") == 0)       return TOK_IF;
    if (cz_strcmp(s, "else") == 0)     return TOK_ELSE;
    if (cz_strcmp(s, "while") == 0)    return TOK_WHILE;
    if (cz_strcmp(s, "for") == 0)      return TOK_FOR;
    if (cz_strcmp(s, "do") == 0)       return TOK_DO;
    if (cz_strcmp(s, "return") == 0)   return TOK_RETURN;
    if (cz_strcmp(s, "break") == 0)    return TOK_BREAK;
    if (cz_strcmp(s, "continue") == 0) return TOK_CONTINUE;
    if (cz_strcmp(s, "sizeof") == 0)   return TOK_SIZEOF;
    return TOK_IDENT;
}

void lex_init(void)
{
    s_macro_count = 0;
    s_macro_used = 0;
    s_exp_ptr = 0;
    s_saved_ch = -2;
    s_if_sp = 0;
    s_skipping = 0;
    s_at_bol = 1;
    s_cur_ch = io_getc();
    macro_define("__CZ80__", "1");
    if (g_cpu_z180) {
        macro_define("__Z180__", "1");
    } else {
        macro_define("__Z80__", "1");
    }
    lex_next();
}

void lex_next(void)
{
    unsigned int n;
    int c;

    for (;;) {
        /* Skip whitespace */
        while (s_cur_ch == ' ' || s_cur_ch == '\t' || s_cur_ch == '\n') {
            next_ch();
        }
        if (s_cur_ch == -1) {
            g_tok = TOK_EOF;
            return;
        }
        /* Preprocessor directives at start of line */
        if (s_cur_ch == '#' && s_at_bol && !s_exp_ptr) {
            handle_directive();
            continue;
        }
        /* Skip comments */
        if (s_cur_ch == '/') {
            next_ch();
            if (s_cur_ch == '/') {
                skip_to_eol();
                continue;
            }
            if (s_cur_ch == '*') {
                next_ch();
                while (s_cur_ch != -1) {
                    if (s_cur_ch == '*') {
                        next_ch();
                        if (s_cur_ch == '/') {
                            next_ch();
                            break;
                        }
                    } else {
                        next_ch();
                    }
                }
                continue;
            }
            /* Not a comment: '/' or '/=' */
            if (s_skipping) {
                continue;
            }
            if (s_cur_ch == '=') {
                next_ch();
                g_tok = TOK_SLASHEQ;
            } else {
                g_tok = TOK_SLASH;
            }
            return;
        }
        if (s_skipping) {
            skip_to_eol();
            continue;
        }

        /* Identifier or keyword or macro */
        if (is_alpha(s_cur_ch)) {
            Macro *m;
            n = 0;
            while (is_alnum(s_cur_ch)) {
                if (n + 1 < MAX_IDENT) {
                    g_tok_str[n++] = (char)s_cur_ch;
                }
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

        /* Integer literal */
        if (is_digit(s_cur_ch)) {
            unsigned int v = 0;
            if (s_cur_ch == '0') {
                next_ch();
                if (s_cur_ch == 'x' || s_cur_ch == 'X') {
                    next_ch();
                    while (is_hex(s_cur_ch)) {
                        v = (v << 4) | (unsigned int)hex_val(s_cur_ch);
                        next_ch();
                    }
                } else {
                    while (s_cur_ch >= '0' && s_cur_ch <= '7') {
                        v = (v << 3) | (unsigned int)(s_cur_ch - '0');
                        next_ch();
                    }
                }
            } else {
                while (is_digit(s_cur_ch)) {
                    v = v * 10 + (unsigned int)(s_cur_ch - '0');
                    next_ch();
                }
            }
            /* Skip optional U/u/L/l suffix */
            while (s_cur_ch == 'u' || s_cur_ch == 'U' ||
                   s_cur_ch == 'l' || s_cur_ch == 'L') {
                next_ch();
            }
            g_tok = TOK_NUM;
            g_tok_val = (int)v;
            return;
        }

        /* Character literal */
        if (s_cur_ch == '\'') {
            next_ch();
            if (s_cur_ch == '\\') {
                g_tok_val = read_escape();
            } else {
                g_tok_val = s_cur_ch;
                next_ch();
            }
            if (s_cur_ch == '\'') {
                next_ch();
            } else {
                io_err_msg("unterminated char literal");
            }
            g_tok = TOK_NUM;
            return;
        }

        /* String literal */
        if (s_cur_ch == '"') {
            next_ch();
            n = 0;
            while (s_cur_ch != -1 && s_cur_ch != '"' && s_cur_ch != '\n') {
                if (s_cur_ch == '\\') {
                    c = read_escape();
                } else {
                    c = s_cur_ch;
                    next_ch();
                }
                if (n + 1 < MAX_STR_LIT) {
                    g_tok_str[n++] = (char)c;
                }
            }
            g_tok_str[n] = 0;
            g_tok_slen = n;
            if (s_cur_ch == '"') {
                next_ch();
            } else {
                io_err_msg("unterminated string literal");
            }
            g_tok = TOK_STR;
            return;
        }

        /* Operators and punctuation */
        c = s_cur_ch;
        next_ch();
        switch (c) {
        case '(': g_tok = TOK_LPAREN; return;
        case ')': g_tok = TOK_RPAREN; return;
        case '{': g_tok = TOK_LBRACE; return;
        case '}': g_tok = TOK_RBRACE; return;
        case '[': g_tok = TOK_LBRACK; return;
        case ']': g_tok = TOK_RBRACK; return;
        case ';': g_tok = TOK_SEMI;   return;
        case ',': g_tok = TOK_COMMA;  return;
        case '~': g_tok = TOK_TILDE;  return;
        case '?': g_tok = TOK_QUEST;  return;
        case ':': g_tok = TOK_COLON;  return;
        case '+':
            if (s_cur_ch == '+') { next_ch(); g_tok = TOK_INC; }
            else if (s_cur_ch == '=') { next_ch(); g_tok = TOK_PLUSEQ; }
            else { g_tok = TOK_PLUS; }
            return;
        case '-':
            if (s_cur_ch == '-') { next_ch(); g_tok = TOK_DEC; }
            else if (s_cur_ch == '=') { next_ch(); g_tok = TOK_MINUSEQ; }
            else { g_tok = TOK_MINUS; }
            return;
        case '*':
            if (s_cur_ch == '=') { next_ch(); g_tok = TOK_STAREQ; }
            else { g_tok = TOK_STAR; }
            return;
        case '%':
            if (s_cur_ch == '=') { next_ch(); g_tok = TOK_MODEQ; }
            else { g_tok = TOK_PERCENT; }
            return;
        case '&':
            if (s_cur_ch == '&') { next_ch(); g_tok = TOK_LAND; }
            else if (s_cur_ch == '=') { next_ch(); g_tok = TOK_ANDEQ; }
            else { g_tok = TOK_AMP; }
            return;
        case '|':
            if (s_cur_ch == '|') { next_ch(); g_tok = TOK_LOR; }
            else if (s_cur_ch == '=') { next_ch(); g_tok = TOK_OREQ; }
            else { g_tok = TOK_PIPE; }
            return;
        case '^':
            if (s_cur_ch == '=') { next_ch(); g_tok = TOK_XOREQ; }
            else { g_tok = TOK_CARET; }
            return;
        case '!':
            if (s_cur_ch == '=') { next_ch(); g_tok = TOK_NE; }
            else { g_tok = TOK_BANG; }
            return;
        case '=':
            if (s_cur_ch == '=') { next_ch(); g_tok = TOK_EQ; }
            else { g_tok = TOK_ASSIGN; }
            return;
        case '<':
            if (s_cur_ch == '<') {
                next_ch();
                if (s_cur_ch == '=') { next_ch(); g_tok = TOK_SHLEQ; }
                else { g_tok = TOK_SHL; }
            } else if (s_cur_ch == '=') { next_ch(); g_tok = TOK_LE; }
            else { g_tok = TOK_LT; }
            return;
        case '>':
            if (s_cur_ch == '>') {
                next_ch();
                if (s_cur_ch == '=') { next_ch(); g_tok = TOK_SHREQ; }
                else { g_tok = TOK_SHR; }
            } else if (s_cur_ch == '=') { next_ch(); g_tok = TOK_GE; }
            else { g_tok = TOK_GT; }
            return;
        default:
            io_err_msg("unexpected character");
            break;
        }
    }
}

int lex_match(unsigned char tok)
{
    if (g_tok == tok) {
        lex_next();
        return 1;
    }
    return 0;
}

int lex_expect(unsigned char tok, const char *msg)
{
    if (g_tok == tok) {
        lex_next();
        return 1;
    }
    io_err_msg(msg);
    return 0;
}
