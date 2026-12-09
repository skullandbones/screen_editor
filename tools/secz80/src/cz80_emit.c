/*
 * cz80_emit.c - Z80/Z180 Code Emitter, CRT0 & Compact 16/32-bit Runtime
 * Runtime blobs use '~' 1-char token compression (~50% smaller RODATA).
 */

#include "cz80_defs.h"

static char         s_str_pool[MAX_STR_POOL];
static unsigned int s_str_used = 0;
static StrEnt       s_str_ents[MAX_STR_ENTS];
static unsigned int s_str_count = 0;

unsigned int ty_ptr_depth(unsigned int t)
{
    return (t & TY_PTR_MASK) >> TY_PTR_SHIFT;
}

unsigned int ty_ptr_to(unsigned int t)
{
    unsigned int d = ty_ptr_depth(t);
    if (d < 7) d++;
    return (t & ~(TY_PTR_MASK | TY_ARRAY)) | (d << TY_PTR_SHIFT);
}

unsigned int ty_deref(unsigned int t)
{
    unsigned int d = ty_ptr_depth(t);
    if (d == 0) return t & ~TY_ARRAY;
    d--;
    return (t & ~(TY_PTR_MASK | TY_ARRAY)) | (d << TY_PTR_SHIFT);
}

unsigned int ty_is_unsigned(unsigned int t)
{
    if (ty_ptr_depth(t) > 0) return 1;
    return (t & TY_UNSIGNED) != 0;
}

unsigned int ty_is_char(unsigned int t)
{
    unsigned int b = t & TY_BASE_MASK;
    return ty_ptr_depth(t) == 0 && (b == TY_CHAR || b == TY_BOOL);
}

unsigned int ty_is_long(unsigned int t)
{
    return ty_ptr_depth(t) == 0 && (t & TY_BASE_MASK) == TY_LONG;
}

unsigned int ty_is_struct(unsigned int t)
{
    return ty_ptr_depth(t) == 0 && (t & TY_BASE_MASK) == TY_STRUCT;
}

unsigned int ty_struct_tag(unsigned int t)
{
    return (t & TY_TAG_MASK) >> TY_TAG_SHIFT;
}

unsigned int ty_make_struct(unsigned int tag)
{
    return TY_STRUCT | ((tag << TY_TAG_SHIFT) & TY_TAG_MASK);
}

unsigned int ty_size(unsigned int t)
{
    unsigned int base;
    if (ty_ptr_depth(t) > 0) return 2;
    base = t & TY_BASE_MASK;
    if (base == TY_CHAR || base == TY_BOOL) return 1;
    if (base == TY_VOID) return 0;
    if (base == TY_LONG) return 4;
    if (base == TY_STRUCT) {
        unsigned int tag = ty_struct_tag(t);
        return (tag < g_struct_count) ? g_structs[tag].size : 0;
    }
    return 2;
}

unsigned int ty_elem_size(unsigned int t)
{
    if (ty_ptr_depth(t) == 0) return 1;
    return ty_size(ty_deref(t));
}

unsigned int new_label(void)
{
    return ++g_next_label;
}

static int intern_str_lit(unsigned int start, unsigned int total)
{
    unsigned int i, j;
    StrEnt *e;

    for (i = 0; i < s_str_count; i++) {
        if (s_str_ents[i].len == total) {
            unsigned int off = s_str_ents[i].pool_off;
            unsigned char same = 1;
            for (j = 0; j < total; j++) {
                if (s_str_pool[off + j] != s_str_pool[start + j]) {
                    same = 0;
                    break;
                }
            }
            if (same) {
                s_str_used = start;
                return (int)i;
            }
        }
    }
    if (s_str_count >= MAX_STR_ENTS || s_str_used >= MAX_STR_POOL) {
        s_str_used = start;
        io_err_msg("string pool full");
        return 0;
    }
    e = &s_str_ents[s_str_count];
    e->pool_off = start;
    e->len = total;
    s_str_pool[s_str_used++] = 0;
    return (int)(s_str_count++);
}

int parse_string_lit(void)
{
    unsigned int start = s_str_used;
    unsigned int total = 0;
    unsigned int j;

    while (g_tok == TOK_STR) {
        for (j = 0; j < g_tok_slen; j++) {
            if (s_str_used + 1 < MAX_STR_POOL) {
                s_str_pool[s_str_used++] = g_tok_str[j];
                total++;
            } else {
                io_err_msg("string pool full");
                break;
            }
        }
        lex_next();
    }
    return intern_str_lit(start, total);
}

int add_string_lit(const char *s)
{
    unsigned int start = s_str_used;
    unsigned int n = 0;

    while (s[n] && s_str_used + 1 < MAX_STR_POOL) {
        s_str_pool[s_str_used++] = s[n++];
    }
    return intern_str_lit(start, n);
}

void emit_narrow_type(unsigned int dst_t, unsigned int src_t)
{
    if (!ty_is_char(dst_t)) return;
    if ((dst_t & TY_BASE_MASK) == TY_BOOL) {
        unsigned int lbl = new_label();
        emit_test_hl(src_t);
        emit_jp("Z", lbl);
        emit_ld_hl_1();
        emit_label(lbl);
    } else if (ty_is_unsigned(dst_t)) {
        emit_zero_ext_l();
    } else {
        emit_sign_ext_l();
    }
}

/* '~' token expander for compact Z80 runtime assembly strings */
static void emit_blob(const char *s)
{
    while (*s) {
        if (*s == '~' && s[1]) {
            s++;
            switch (*s++) {
            case 'L': io_puts("\n\tLD\t"); break;
            case 'P': io_puts("\n\tPUSH\t"); break;
            case 'O': io_puts("\n\tPOP\t"); break;
            case 'C': io_puts("\n\tCALL\t"); break;
            case 'J': io_puts("\n\tJR\t"); break;
            case 'A': io_puts("\n\tADD\t"); break;
            case 'S': io_puts("\n\tSBC\t"); break;
            case 'U': io_puts("\n\tSUB\t"); break;
            case 'I': io_puts("\n\tINC\t"); break;
            case 'D': io_puts("\n\tDEC\t"); break;
            case 'R': io_puts("\n\tRET\n"); break;
            case 'X': io_puts("\n\tEX\tDE, HL"); break;
            case 'T': io_puts("\n\t"); break;
            case 'Z': io_puts("__cz_"); break;
            case 'G': io_puts("(_CZ_L"); break;
            case 'H': io_puts("HL"); break;
            case 'E': io_puts("DE"); break;
            case 'B': io_puts("BC"); break;
            case 'Q': io_puts("AF"); break;
            case 'K': io_puts("\n\tOR\t"); break;
            case 'M': io_puts("\n\tCP\t"); break;
            case 'N': io_puts("\n\tAND\t"); break;
            case 'W': io_puts("\n\tXOR\t"); break;
            case 'F': io_puts("\n\tBIT\t7, "); break;
            case 'V': io_puts("\n\tDJNZ\t"); break;
            case 'Y': io_puts("\n\tADC\t"); break;
            default:  io_putc(s[-1]); break;
            }
        } else {
            io_putc(*s++);
        }
    }
}

void emit_line(const char *s)
{
    io_puts(s);
    io_putc('\n');
}

void emit_op(const char *s)
{
    io_putc('\t');
    io_puts(s);
    io_putc('\n');
}

void emit_label(unsigned int id)
{
    io_puts("_L");
    io_put_udec(id);
    io_puts(":\n");
}

void emit_fn_label(const char *name)
{
    io_putc('_');
    io_puts(name);
    io_puts(":\n");
}

void emit_global_label(const char *name)
{
    io_puts("_G_");
    io_puts(name);
    io_puts(":\n");
}

void emit_jp(const char *cc, unsigned int lbl)
{
    io_puts("\tJP\t");
    if (cc && cc[0]) {
        io_puts(cc);
        io_puts(", ");
    }
    io_puts("_L");
    io_put_udec(lbl);
    io_putc('\n');
}

void emit_ld_hl_num(int val)
{
    io_puts("\tLD\tHL, ");
    io_put_hex4((unsigned int)val & 0xFFFF);
    io_putc('\n');
}

void emit_ld_dehl_long(long val)
{
    unsigned long uv = (unsigned long)val;
    io_puts("\tLD\tHL, ");
    io_put_hex4((unsigned int)(uv & 0xFFFFUL));
    io_puts("\n\tLD\tDE, ");
    io_put_hex4((unsigned int)((uv >> 16) & 0xFFFFUL));
    io_putc('\n');
}

void emit_widen_to_long(unsigned int src_t)
{
    if (ty_is_long(src_t)) return;
    if (ty_is_unsigned(src_t)) {
        io_puts("\tLD\tDE, 0\n");
    } else {
        emit_blob("\tLD\tA, H~TRLCA~SA, A~LD, A~LE, A\n");
    }
}

void emit_sign_ext_l(void)
{
    emit_blob("\tLD\tA, L~TRLCA~SA, A~LH, A\n");
}

void emit_zero_ext_l(void)
{
    io_puts("\tLD\tH, 0\n");
}

void emit_push_hl(void)
{
    io_puts("\tPUSH\tHL\n");
}

void emit_push_dehl(void)
{
    io_puts("\tPUSH\tDE\n\tPUSH\tHL\n");
}

void emit_pop_de(void)
{
    io_puts("\tPOP\tDE\n");
}

void emit_ex_de_hl(void)
{
    io_puts("\tEX\tDE, HL\n");
}

void emit_ld_hl_0(void)
{
    io_puts("\tLD\tHL, 0\n");
}

void emit_ld_hl_1(void)
{
    io_puts("\tLD\tHL, 1\n");
}

void emit_test_hl(unsigned int t)
{
    io_puts("\tLD\tA, H\n\tOR\tL\n");
    if (ty_is_long(t)) io_puts("\tOR\tD\n\tOR\tE\n");
}

void emit_add_hl_const(unsigned int delta)
{
    if (delta == 0) return;
    if (delta <= 3) {
        while (delta--) io_puts("\tINC\tHL\n");
        return;
    }
    io_puts("\tLD\tDE, ");
    io_put_hex4(delta);
    io_puts("\n\tADD\tHL, DE\n");
}

static void emit_ix_disp(int off)
{
    io_puts("(IX");
    if (off >= 0) {
        io_putc('+');
        io_put_dec(off);
    } else {
        io_put_dec(off);
    }
    io_putc(')');
}

static void emit_local_addr_hl(int off)
{
    io_puts("\tPUSH\tIX\n\tPOP\tHL\n");
    if (off != 0) {
        io_puts("\tLD\tDE, ");
        io_put_hex4((unsigned int)off & 0xFFFF);
        io_puts("\n\tADD\tHL, DE\n");
    }
}

void emit_addr_lval(LVal *lv)
{
    if (lv->kind == LV_GLOBAL) {
        io_puts("\tLD\tHL, _G_");
        io_puts(lv->name);
        io_putc('\n');
    } else if (lv->kind == LV_LOCAL) {
        emit_local_addr_hl(lv->offset);
    }
}

static void emit_ind_load(unsigned int is_ch, unsigned int is_u,
                          unsigned int is_lg)
{
    if (is_lg) {
        emit_blob("\tLD\tC, (~H)~I~H~LB, (~H)~I~H~LE, (~H)~I~H"
                  "~LD, (~H)~LH, B~LL, C\n");
    } else if (is_ch) {
        io_puts("\tLD\tL, (HL)\n");
        if (is_u) emit_zero_ext_l();
        else emit_sign_ext_l();
    } else {
        emit_blob("\tLD\tE, (~H)~I~H~LD, (~H)~X\n");
    }
}

void emit_load_lval(LVal *lv)
{
    unsigned int is_ch = ty_is_char(lv->type);
    unsigned int is_u = ty_is_unsigned(lv->type);
    unsigned int is_lg = ty_is_long(lv->type);

    if (lv->kind == LV_GLOBAL) {
        if (is_lg) {
            io_puts("\tLD\tHL, (_G_"); io_puts(lv->name);
            io_puts(")\n\tLD\tDE, (_G_"); io_puts(lv->name);
            io_puts("+2)\n");
        } else if (is_ch) {
            io_puts("\tLD\tA, (_G_"); io_puts(lv->name);
            io_puts(")\n\tLD\tL, A\n");
            if (is_u) emit_zero_ext_l();
            else emit_sign_ext_l();
        } else {
            io_puts("\tLD\tHL, (_G_"); io_puts(lv->name); io_puts(")\n");
        }
        return;
    }

    if (lv->kind == LV_LOCAL) {
        if (is_lg) {
            if (lv->offset >= -124 && lv->offset <= 123) {
                io_puts("\tLD\tL, "); emit_ix_disp(lv->offset);
                io_puts("\n\tLD\tH, "); emit_ix_disp(lv->offset + 1);
                io_puts("\n\tLD\tE, "); emit_ix_disp(lv->offset + 2);
                io_puts("\n\tLD\tD, "); emit_ix_disp(lv->offset + 3);
                io_putc('\n');
            } else {
                emit_local_addr_hl(lv->offset);
                emit_ind_load(0, 0, 1);
            }
            return;
        }
        if (lv->offset >= -126 && lv->offset <= 125) {
            io_puts("\tLD\tL, "); emit_ix_disp(lv->offset); io_putc('\n');
            if (is_ch) {
                if (is_u) emit_zero_ext_l();
                else emit_sign_ext_l();
            } else {
                io_puts("\tLD\tH, "); emit_ix_disp(lv->offset + 1);
                io_putc('\n');
            }
        } else {
            emit_local_addr_hl(lv->offset);
            emit_ind_load(is_ch, is_u, 0);
        }
        return;
    }

    emit_ind_load(is_ch, is_u, is_lg);
}

void emit_store_lval(LVal *lv)
{
    unsigned int is_ch = ty_is_char(lv->type);
    unsigned int is_lg = ty_is_long(lv->type);

    if (lv->kind == LV_GLOBAL) {
        if (is_lg) {
            io_puts("\tLD\t(_G_"); io_puts(lv->name);
            io_puts("), HL\n\tLD\t(_G_"); io_puts(lv->name);
            io_puts("+2), DE\n");
        } else if (is_ch) {
            io_puts("\tLD\tA, L\n\tLD\t(_G_");
            io_puts(lv->name); io_puts("), A\n");
        } else {
            io_puts("\tLD\t(_G_"); io_puts(lv->name); io_puts("), HL\n");
        }
        return;
    }

    if (lv->kind == LV_LOCAL) {
        if (is_lg) {
            if (lv->offset >= -124 && lv->offset <= 123) {
                io_puts("\tLD\t"); emit_ix_disp(lv->offset);
                io_puts(", L\n\tLD\t"); emit_ix_disp(lv->offset + 1);
                io_puts(", H\n\tLD\t"); emit_ix_disp(lv->offset + 2);
                io_puts(", E\n\tLD\t"); emit_ix_disp(lv->offset + 3);
                io_puts(", D\n");
            } else {
                emit_blob("\tPUSH\t~E~P~H\n");
                emit_local_addr_hl(lv->offset);
                emit_blob("\tPOP\t~B~L(~H), C~I~H~L(~H), B~I~H~O~E"
                          "~L(~H), E~I~H~L(~H), D~LH, B~LL, C\n");
            }
            return;
        }
        if (lv->offset >= -126 && lv->offset <= 125) {
            io_puts("\tLD\t"); emit_ix_disp(lv->offset); io_puts(", L\n");
            if (!is_ch) {
                io_puts("\tLD\t"); emit_ix_disp(lv->offset + 1);
                io_puts(", H\n");
            }
        } else {
            io_puts("\tPUSH\tHL\n");
            emit_local_addr_hl(lv->offset);
            emit_blob("\tEX\t~E, ~H~O~H~LA, L~L(~E), A\n");
            if (!is_ch) {
                emit_blob("\tINC\t~E~LA, H~L(~E), A\n");
            }
        }
        return;
    }

    if (is_lg) {
        emit_blob("\tLD\tB, H~LC, L~O~H~L(~H), C~I~H~L(~H), B~I~H"
                  "~L(~H), E~I~H~L(~H), D~LH, B~LL, C\n");
        return;
    }
    emit_blob("\tPOP\t~E~LA, L~L(~E), A\n");
    if (!is_ch) {
        emit_blob("\tINC\t~E~LA, H~L(~E), A\n");
    }
}

void emit_header(void)
{
    s_str_used = 0;
    s_str_count = 0;
    if (g_reloc_mode) {
        io_puts("; SECZ80 Phase 3\n\t.SECTION\tCODE\n");
        return;
    }
    emit_blob("; SECZ80 Phase 2~TORG\t0100H\n_CZ_START:~L(_CZ_SAVED_SP), SP");
    if (g_preserve_ccp) {
        emit_blob("~LSP, 0D000H~C_main~LSP, (_CZ_SAVED_SP)~R");
    } else {
        emit_blob("~L~H, (0006H)~LSP, ~H~C_main~TJP\t0000H\n");
    }
}

static void emit_rt_16(void)
{
    if (g_rt_used & RT_SDIV16) g_rt_used |= RT_UDIV16;
    if (g_rt_used & RT_MUL16) {
        if (g_cpu_z180) {
            emit_blob("~Zmul16:~LB, E~LC, L~TDB\t0EDH, 04CH~P~B~LB, D~LC, L"
                      "~TDB\t0EDH, 04CH~LA, C~LB, E~LC, H~TDB\t0EDH, 04CH"
                      "~AA, C~O~H~AA, H~LH, A~R");
        } else {
            emit_blob("~Zmul16:~LB, H~LC, L~L~H, 0~LA, 16\n~Zmul_lp:"
                      "~A~H, ~H~TRL\tC~TRL\tB~JNC, ~Zmul_nc~A~H, ~E\n"
                      "~Zmul_nc:~DA~JNZ, ~Zmul_lp~R");
        }
    }
    if (g_rt_used & RT_UDIV16) {
        emit_blob("~Zudiv16:~LB, H~LC, L~LA, B~KC~JNZ, ~Zud_ok~L~H, 0"
                  "~L~E, 0~R~Zud_ok:~L~H, 0~LA, 16\n~Zud_lp:~TSLA\tE~TRL\tD"
                  "~Y~H, ~H~JC, ~Zud_sub~S~H, ~B~JNC, ~Zud_ge~A~H, ~B"
                  "~J~Zud_nx\n~Zud_sub:~KA~S~H, ~B\n~Zud_ge:~IE\n~Zud_nx:"
                  "~DA~JNZ, ~Zud_lp~X~R");
    }
    if (g_rt_used & RT_SDIV16) {
        emit_blob("~Zsdiv16:~LA, D~WH~P~Q~LA, D~P~Q~FD~JZ, ~Zsd_p1~WA~UE"
                  "~LE, A~SA, A~UD~LD, A\n~Zsd_p1:~FH~JZ, ~Zsd_p2~WA~UL~LL, A"
                  "~SA, A~UH~LH, A\n~Zsd_p2:~C~Zudiv16~O~Q~FA~JZ, ~Zsd_rp"
                  "~WA~UE~LE, A~SA, A~UD~LD, A\n~Zsd_rp:~O~Q~FA~TRET\tZ\n"
                  "~WA~UL~LL, A~SA, A~UH~LH, A~R");
    }
    if (g_rt_used & RT_SHL16) {
        emit_blob("~Zshl16:~X~LA, E~N0FH~TRET\tZ~LB, A\n~Zshl_lp:"
                  "~A~H, ~H~V~Zshl_lp~R");
    }
    if (g_rt_used & RT_LSR16) {
        emit_blob("~Zlsr16:~X~LA, E~N0FH~TRET\tZ~LB, A\n~Zlsr_lp:"
                  "~TSRL\tH~TRR\tL~V~Zlsr_lp~R");
    }
    if (g_rt_used & RT_ASR16) {
        emit_blob("~Zasr16:~X~LA, E~N0FH~TRET\tZ~LB, A\n~Zasr_lp:"
                  "~TSRA\tH~TRR\tL~V~Zasr_lp~R");
    }
    if (g_rt_used & RT_UCMP) {
        emit_blob("~Zucmp:~LA, D~MH~TRET\tNZ~LA, E~ML~R");
    }
    if (g_rt_used & RT_SCMP) {
        emit_blob("~Zscmp:~LA, D~W80H~LB, A~LA, H~W80H~LC, A~LA, B~MC"
                  "~TRET\tNZ~LA, E~ML~R");
    }
    if (g_rt_used & RT_CALL_HL) {
        emit_blob("~Zcall_hl:~TJP\t(~H)\n");
    }
}

static void emit_rt_32(void)
{
    if (g_rt_used2 & (RT2_PRINT_LONG | RT2_PRINT_ULONG)) {
        g_rt_used |= RT_PUTCHAR;
        g_rt_used2 |= RT2_LUDIV;
    }
    if (g_rt_used2 & RT2_PRINT_LONG) g_rt_used2 |= RT2_LNEG;
    if (g_rt_used2 & RT2_LSDIV) g_rt_used2 |= (RT2_LUDIV | RT2_LNEG);

    if (g_rt_used2 & RT2_LNEG) {
        emit_blob("~Zlneg:~WA~UL~LL, A~LA, 0~SA, H~LH, A~LA, 0~SA, E"
                  "~LE, A~LA, 0~SA, D~LD, A~R");
    }
    if (g_rt_used2 & RT2_LPROM) {
        emit_blob("~Zprom_u:~TEX\t(SP), ~H~L~GRET), ~H~O~H~O~B~P~H~L~H, 0"
                  "~TEX\t(SP), ~H~P~B~L~B, ~GRET)~P~B~R"
                  "~Zprom_s:~TEX\t(SP), ~H~L~GRET), ~H~O~H~O~B~P~H~LA, B"
                  "~TRLCA~SA, A~LH, A~LL, A~TEX\t(SP), ~H~P~B~L~B, ~GRET)"
                  "~P~B~R");
    }
    if (g_rt_used2 & RT2_LADD) {
        emit_blob("~Zladd:~TEX\t(SP), ~H~L~GRET), ~H~O~B~O~H~A~H, ~B~O~B"
                  "~X~Y~H, ~B~X~L~B, ~GRET)~P~B~R");
    }
    if (g_rt_used2 & RT2_LSUB) {
        emit_blob("~Zlsub:~TEX\t(SP), ~H~L~GRET), ~H~O~B~O~H~KA~S~H, ~B"
                  "~O~B~P~H~LH, B~LL, C~S~H, ~E~X~O~H~L~B, ~GRET)~P~B~R");
    }
    if (g_rt_used2 & RT2_LMUL) {
        emit_blob("~Zlmul:~TEX\t(SP), ~H~L~GRET), ~H~O~H~L~GR), ~H"
                  "~L~GR+2), ~E~O~H~L~GL), ~H~O~H~L~GL+2), ~H~L~H, 0~L~E, 0"
                  "~LA, 32\n~Zlm_lp:~P~Q~A~H, ~H~X~Y~H, ~H~X~L~B, ~GR)"
                  "~TSLA\tC~TRL\tB~L~GR), ~B~L~B, ~GR+2)~TRL\tC~TRL\tB"
                  "~L~GR+2), ~B~JNC, ~Zlm_nc~L~B, ~GL)~A~H, ~B~X"
                  "~L~B, ~GL+2)~Y~H, ~B~X\n~Zlm_nc:~O~Q~DA~JNZ, ~Zlm_lp"
                  "~L~B, ~GRET)~P~B~R");
    }
    if (g_rt_used2 & RT2_LUDIV) {
        emit_blob("~Zludiv:~TEX\t(SP), ~H~L~GRET), ~H~O~H~L~GR), ~H"
                  "~L~GR+2), ~E~O~H~L~GL), ~H~O~H~L~GL+2), ~H~L~H, 0"
                  "~L~GREM), ~H~L~GREM+2), ~H~LA, 32\n~Zlud_lp:~P~Q"
                  "~L~H, _CZ_LL~LB, 8~KA\n~Zlud_sh:~TRL\t(~H)~I~H"
                  "~V~Zlud_sh~LA, 0~TRLA~P~Q~L~H, ~GREM)~L~B, ~GR)"
                  "~LA, L~UC~LL, A~LA, H~SA, B~LH, A~P~H~L~H, ~GREM+2)"
                  "~L~B, ~GR+2)~LA, L~SA, C~LL, A~LA, H~SA, B~LH, A"
                  "~O~E~O~B~JNC, ~Zlud_st~DB~JNZ, ~Zlud_nx\n~Zlud_st:"
                  "~L~GREM), ~E~L~GREM+2), ~H~LA, ~GL)~IA~L~GL), A\n"
                  "~Zlud_nx:~O~Q~DA~JNZ, ~Zlud_lp~L~H, ~GL)~L~E, ~GL+2)"
                  "~L~B, ~GRET)~P~B~R");
    }
    if (g_rt_used2 & RT2_LSDIV) {
        emit_blob("~Zlsdiv:~TEX\t(SP), ~H~L~GRET2), ~H~O~H~O~B~L~GL), ~B"
                  "~O~B~L~GL+2), ~B~LA, B~WD~P~Q~LA, B~P~Q~FD~JZ, ~Zlsd_p1"
                  "~C~Zlneg\n~Zlsd_p1:~L~GR2), ~H~L~GR2+2), ~E~L~H, ~GL)"
                  "~L~E, ~GL+2)~FD~JZ, ~Zlsd_p2~C~Zlneg\n~Zlsd_p2:~P~E~P~H"
                  "~L~H, ~GR2)~L~E, ~GR2+2)~C~Zludiv~O~Q~FA~JZ, ~Zlsd_rp"
                  "~P~E~P~H~L~H, ~GREM)~L~E, ~GREM+2)~C~Zlneg~L~GREM), ~H"
                  "~L~GREM+2), ~E~O~H~O~E\n~Zlsd_rp:~O~Q~FA~JZ, ~Zlsd_dn"
                  "~C~Zlneg\n~Zlsd_dn:~L~B, ~GRET2)~P~B~R");
    }
    if (g_rt_used2 & RT2_LSHL) {
        emit_blob("~Zlshl:~LA, L~N1FH~TEX\t(SP), ~H~L~GRET), ~H~O~B~O~H"
                  "~O~E~KA~JZ, ~Zlsh_d~LB, A\n~Zlsh_lp:~A~H, ~H~X~Y~H, ~H~X"
                  "~V~Zlsh_lp\n~Zlsh_d:~L~B, ~GRET)~P~B~R");
    }
    if (g_rt_used2 & RT2_LLSR) {
        emit_blob("~Zllsr:~LA, L~N1FH~TEX\t(SP), ~H~L~GRET), ~H~O~B~O~H"
                  "~O~E~KA~JZ, ~Zlls_d~LB, A\n~Zlls_lp:~TSRL\tD~TRR\tE"
                  "~TRR\tH~TRR\tL~V~Zlls_lp\n~Zlls_d:~L~B, ~GRET)~P~B~R");
    }
    if (g_rt_used2 & RT2_LASR) {
        emit_blob("~Zlasr:~LA, L~N1FH~TEX\t(SP), ~H~L~GRET), ~H~O~B~O~H"
                  "~O~E~KA~JZ, ~Zlas_d~LB, A\n~Zlas_lp:~TSRA\tD~TRR\tE"
                  "~TRR\tH~TRR\tL~V~Zlas_lp\n~Zlas_d:~L~B, ~GRET)~P~B~R");
    }
    if (g_rt_used2 & RT2_LBIT) {
        emit_blob("~Zland:~TEX\t(SP), ~H~L~GRET), ~H~O~B~O~H~LA, L~NC~LL, A"
                  "~LA, H~NB~LH, A~O~B~LA, E~NC~LE, A~LA, D~NB~LD, A"
                  "~L~B, ~GRET)~P~B~R"
                  "~Zlor:~TEX\t(SP), ~H~L~GRET), ~H~O~B~O~H~LA, L~KC~LL, A"
                  "~LA, H~KB~LH, A~O~B~LA, E~KC~LE, A~LA, D~KB~LD, A"
                  "~L~B, ~GRET)~P~B~R"
                  "~Zlxor:~TEX\t(SP), ~H~L~GRET), ~H~O~B~O~H~LA, L~WC~LL, A"
                  "~LA, H~WB~LH, A~O~B~LA, E~WC~LE, A~LA, D~WB~LD, A"
                  "~L~B, ~GRET)~P~B~R");
    }
    if (g_rt_used2 & RT2_LCMP) {
        emit_blob("~Zlucmp:~TEX\t(SP), ~H~L~GRET), ~H~O~H~L~GR), ~H~O~B~O~H"
                  "~LA, H~MD~JNZ, ~Zlc_r~LA, L~ME~JNZ, ~Zlc_r~L~H, ~GR)"
                  "~LA, B~MH~JNZ, ~Zlc_r~LA, C~ML\n~Zlc_r:~L~H, ~GRET)"
                  "~TJP\t(~H)\n"
                  "~Zlscmp:~TEX\t(SP), ~H~L~GRET), ~H~O~H~L~GR), ~H~O~B~O~H"
                  "~LA, H~W80H~LH, A~LA, D~W80H~LD, A~LA, H~MD~JNZ, ~Zlc_r"
                  "~LA, L~ME~JNZ, ~Zlc_r~L~H, ~GR)~LA, B~MH~JNZ, ~Zlc_r"
                  "~LA, C~ML~J~Zlc_r\n");
    }
}

static void emit_rt_builtins(void)
{
    if (g_rt_used & (RT_PUTS | RT_PRINT_INT | RT_PRINT_UINT | RT_PRINT_HEX)) {
        g_rt_used |= RT_PUTCHAR;
    }
    if (g_rt_used & (RT_PRINT_INT | RT_PRINT_UINT)) {
        g_rt_used |= RT_UDIV16;
    }
    if (g_rt_used & RT_PUTCHAR) {
        emit_blob("_putchar:~O~E~O~H~P~H~P~E\n~Zputc_hl:~P~H~LA, L~M0AH"
                  "~JNZ, ~Zpc_raw~LC, 2~LE, 0DH~C0005H~O~H~P~H~LA, L\n"
                  "~Zpc_raw:~LE, A~LC, 2~C0005H~O~H~R");
    }
    if (g_rt_used & RT_PUTS) {
        emit_blob("_puts:~O~E~O~H~P~H~P~E\n~Zputs_lp:~LA, (~H)~KA"
                  "~JZ, ~Zputs_nl~P~H~LL, A~LH, 0~C~Zputc_hl~O~H~I~H"
                  "~J~Zputs_lp\n~Zputs_nl:~L~H, 000AH~C~Zputc_hl~L~H, 0~R");
    }
    if (g_rt_used & RT_GETCHAR) {
        emit_blob("_getchar:~LC, 1~C0005H~LL, A~LH, 0~R");
    }
    if (g_rt_used & RT_BDOS) {
        emit_blob("_bdos:~PIX~LIX, 0~AIX, SP~LC, (IX+6)~LE, (IX+4)"
                  "~LD, (IX+5)~C0005H~OIX~R");
    }
    if (g_rt_used2 & RT2_INP) {
        emit_blob("_inp:~O~E~O~B~P~B~P~E~TIN\tL, (C)~LH, 0~R");
    }
    if (g_rt_used2 & RT2_OUTP) {
        emit_blob("_outp:~PIX~LIX, 0~AIX, SP~LC, (IX+6)~LB, (IX+7)"
                  "~LA, (IX+4)~TOUT\t(C), A~OIX~R");
    }
    if (g_rt_used & RT_PRINT_INT) {
        emit_blob("_print_int:~O~E~O~H~P~H~P~E~FH~JZ, ~Zpu_hl~P~H"
                  "~L~H, 002DH~C~Zputc_hl~O~H~WA~UL~LL, A~SA, A~UH~LH, A"
                  "~J~Zpu_hl\n");
    }
    if (g_rt_used & (RT_PRINT_INT | RT_PRINT_UINT)) {
        emit_blob("_print_uint:~O~E~O~H~P~H~P~E\n~Zpu_hl:~LA, H~KL"
                  "~JNZ, ~Zpu_nz~L~H, 0030H~TJP\t~Zputc_hl\n~Zpu_nz:~LB, 0\n"
                  "~Zpu_lp:~LA, H~KL~JZ, ~Zpu_out~P~B~X~L~H, 10~C~Zudiv16"
                  "~O~B~LA, E~AA, 30H~P~Q~IB~J~Zpu_lp\n~Zpu_out:~O~Q~P~B"
                  "~LL, A~LH, 0~C~Zputc_hl~O~B~V~Zpu_out~R");
    }
    if (g_rt_used & RT_PRINT_HEX) {
        emit_blob("_print_hex:~O~E~O~H~P~H~P~E~LA, H~C~Zph_b~LA, L\n"
                  "~Zph_b:~P~Q~TRRCA~TRRCA~TRRCA~TRRCA~C~Zph_n~O~Q\n~Zph_n:"
                  "~N0FH~AA, 30H~M3AH~JC, ~Zph_ok~AA, 7\n~Zph_ok:~P~H"
                  "~LL, A~LH, 0~C~Zputc_hl~O~H~R");
    }
    if (g_rt_used2 & RT2_PRINT_LONG) {
        emit_blob("_print_long:~PIX~LIX, 0~AIX, SP~LL, (IX+4)~LH, (IX+5)"
                  "~LE, (IX+6)~LD, (IX+7)~OIX~FD~JZ, ~Zplu_go~P~E~P~H"
                  "~L~H, 002DH~C~Zputc_hl~O~H~O~E~C~Zlneg~J~Zplu_go\n");
    }
    if (g_rt_used2 & (RT2_PRINT_LONG | RT2_PRINT_ULONG)) {
        emit_blob("_print_ulong:~PIX~LIX, 0~AIX, SP~LL, (IX+4)~LH, (IX+5)"
                  "~LE, (IX+6)~LD, (IX+7)~OIX\n~Zplu_go:~LA, H~KL~KD~KE"
                  "~JNZ, ~Zpl_nz~L~H, 0030H~TJP\t~Zputc_hl\n~Zpl_nz:~LB, 0\n"
                  "~Zpl_lp:~LA, H~KL~KD~KE~JZ, ~Zpl_out~P~B~P~E~P~H~L~E, 0"
                  "~L~H, 10~C~Zludiv~O~B~LA, ~GREM)~AA, 30H~P~Q~IB"
                  "~J~Zpl_lp\n~Zpl_out:~O~Q~P~B~LL, A~LH, 0~C~Zputc_hl~O~B"
                  "~V~Zpl_out~R");
    }
}

static void emit_string_pool(void)
{
    unsigned int i, j;

    if (s_str_count == 0) return;
    io_puts("; --- Strings ---\n");
    for (i = 0; i < s_str_count; i++) {
        StrEnt *e = &s_str_ents[i];
        io_puts("_S"); io_put_udec(i); io_puts(":\n");
        for (j = 0; j < e->len; j++) {
            unsigned char ch = (unsigned char)s_str_pool[e->pool_off + j];
            if ((j & 7) == 0) {
                if (j > 0) io_putc('\n');
                io_puts("\tDB\t");
            } else {
                io_puts(", ");
            }
            io_put_udec((unsigned int)ch);
        }
        io_puts(e->len == 0 ? "\tDB\t0\n" : "\n\tDB\t0\n");
    }
}

static void emit_global_datum(Sym *s)
{
    emit_global_label(s->name);
    if (s->arr_len > 0) {
        io_puts("\tDS\t");
        io_put_udec(s->arr_len * ty_elem_size(s->type));
        io_puts(g_reloc_mode ? "\n" : ", 0\n");
    } else if (ty_is_struct(s->type)) {
        unsigned int bytes = ty_size(s->type);
        io_puts("\tDS\t");
        io_put_udec(bytes ? bytes : 1);
        io_puts(g_reloc_mode ? "\n" : ", 0\n");
    } else if (s->init_str >= 0) {
        io_puts("\tDW\t_S");
        io_put_udec((unsigned int)s->init_str);
        io_putc('\n');
    } else if (g_reloc_mode && !(s->fn_flags & FN_HAS_INIT)) {
        io_puts("\tDS\t");
        io_put_udec(ty_size(s->type));
        io_putc('\n');
    } else if (ty_is_long(s->type)) {
        unsigned long uv = (unsigned long)s->init_val;
        io_puts("\tDW\t");
        io_put_hex4((unsigned int)(uv & 0xFFFFUL));
        io_puts(", ");
        io_put_hex4((unsigned int)((uv >> 16) & 0xFFFFUL));
        io_putc('\n');
    } else if (ty_is_char(s->type)) {
        unsigned int v = (unsigned int)(s->init_val & 0xFFL);
        if ((s->type & TY_BASE_MASK) == TY_BOOL) v = (s->init_val != 0);
        io_puts("\tDB\t");
        io_put_udec(v);
        io_putc('\n');
    } else {
        io_puts("\tDW\t");
        io_put_hex4((unsigned int)(s->init_val & 0xFFFFL));
        io_putc('\n');
    }
}

static void emit_globals(void)
{
    unsigned int i;

    io_puts("; --- Globals & BSS ---\n_CZ_SAVED_SP:\n\tDW\t0\n");
    if (g_rt_used2 != 0) {
        io_puts("_CZ_LRET:\n\tDW\t0\n_CZ_LRET2:\n\tDW\t0\n"
                "_CZ_LL:\n\tDW\t0, 0\n_CZ_LREM:\n\tDW\t0, 0\n"
                "_CZ_LR:\n\tDW\t0, 0\n_CZ_LR2:\n\tDW\t0, 0\n");
    }
    for (i = 0; i < g_sym_count; i++) {
        Sym *s = &g_syms[i];
        if (s->sclass != SC_GLOBAL || !(s->fn_flags & FN_DEFINED)) continue;
        emit_global_datum(s);
    }
}

static void emit_rt_ext_list(unsigned int bits, const char *p)
{
    unsigned int mask = 1;
    while (*p && mask) {
        if (bits & mask) {
            io_puts("\t.EXTERN\t");
            while (*p && *p != ' ') {
                if (*p == ',') io_puts("\n\t.EXTERN\t");
                else if (*p == '~') io_puts("__cz_");
                else if (*p == '!') io_puts("_print_");
                else io_putc(*p);
                p++;
            }
            io_putc('\n');
        } else {
            while (*p && *p != ' ') p++;
        }
        if (*p == ' ') p++;
        mask <<= 1;
    }
}

static void emit_reloc_footer(void)
{
    unsigned int i;

    for (i = 0; i < g_sym_count; i++) {
        Sym *s = &g_syms[i];
        if (s->sclass != SC_FUNC && s->sclass != SC_GLOBAL) continue;
        if ((s->fn_flags & FN_DEFINED) && (s->fn_flags & FN_STATIC)) continue;
        io_puts((s->fn_flags & FN_DEFINED) ? "\t.PUBLIC\t" : "\t.EXTERN\t");
        io_puts(s->sclass == SC_FUNC ? "_" : "_G_");
        io_puts(s->name);
        io_putc('\n');
    }
    emit_rt_ext_list(g_rt_used,
        "~mul16 ~sdiv16 ~udiv16 ~shl16 ~asr16 ~lsr16 ~scmp ~ucmp "
        "_putchar _puts _getchar _bdos !int !uint !hex ~call_hl");
    emit_rt_ext_list(g_rt_used2,
        "~ladd ~lsub ~lmul ~ludiv,_CZ_LREM ~lsdiv,_CZ_LREM "
        "~lshl ~llsr ~lasr ~land,~lor,~lxor ~lucmp,~lscmp "
        "~prom_u,~prom_s ~lneg !long !ulong _inp _outp");
    if (g_need_argv) {
        io_puts("\t.EXTERN\t__cz_argv\n");
    }

    io_puts("\t.SECTION\tDATA\n");
    emit_string_pool();
    for (i = 0; i < g_sym_count; i++) {
        Sym *s = &g_syms[i];
        if (s->sclass == SC_GLOBAL && (s->fn_flags & FN_DEFINED) &&
            ((s->fn_flags & FN_HAS_INIT) || s->init_str >= 0)) {
            emit_global_datum(s);
        }
    }
    io_puts("\t.SECTION\tBSS\n");
    for (i = 0; i < g_sym_count; i++) {
        Sym *s = &g_syms[i];
        if (s->sclass == SC_GLOBAL && (s->fn_flags & FN_DEFINED) &&
            !(s->fn_flags & FN_HAS_INIT) && s->init_str < 0) {
            emit_global_datum(s);
        }
    }
}

void emit_footer(void)
{
    if (g_reloc_mode) {
        emit_reloc_footer();
        return;
    }
    emit_rt_32();
    emit_rt_builtins();
    emit_rt_16();
    emit_string_pool();
    emit_globals();
}
