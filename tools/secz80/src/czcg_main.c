/*
 * czcg_main.c - Pass 2 Streaming Binary IR -> Z80/Z180 Code Generator (SEZCG)
 * Dual-target: Linux host (sezcg) and native CP/M-80 (SEZCG.COM).
 * Uses two linear streaming passes over .IR (Pass 1: CODE, Pass 2: DATA/BSS)
 * so SEZOPT optimizes every function and RAM footprint stays minimal.
 */

#include "cz80_obj.h"
#include "cz80_ir.h"

/* Runtime helper bitmask 1 (16-bit + core I/O) */
#define RT_MUL16        0x0001
#define RT_SDIV16       0x0002
#define RT_UDIV16       0x0004
#define RT_SHL16        0x0008
#define RT_ASR16        0x0010
#define RT_LSR16        0x0020
#define RT_SCMP         0x0040
#define RT_UCMP         0x0080
#define RT_PUTCHAR      0x0100
#define RT_PUTS         0x0200
#define RT_GETCHAR      0x0400
#define RT_BDOS         0x0800
#define RT_PRINT_INT    0x1000
#define RT_PRINT_UINT   0x2000
#define RT_PRINT_HEX    0x4000
#define RT_CALL_HL      0x8000

/* Runtime helper bitmask 2 (32-bit long + I/O ports) */
#define RT2_LADD        0x0001
#define RT2_LSUB        0x0002
#define RT2_LMUL        0x0004
#define RT2_LUDIV       0x0008
#define RT2_LSDIV       0x0010
#define RT2_LSHL        0x0020
#define RT2_LLSR        0x0040
#define RT2_LASR        0x0080
#define RT2_LBIT        0x0100
#define RT2_LCMP        0x0200
#define RT2_LPROM       0x0400
#define RT2_LNEG        0x0800
#define RT2_PRINT_LONG  0x1000
#define RT2_PRINT_ULONG 0x2000
#define RT2_INP         0x4000
#define RT2_OUTP        0x8000

/* Runtime helper bitmask 3 (IEEE-754 single-precision LIBFLOAT) */
#define RT3_FADD        0x0001
#define RT3_FSUB        0x0002
#define RT3_FMUL        0x0004
#define RT3_FDIV        0x0008
#define RT3_FCMP        0x0010
#define RT3_FNEG        0x0020
#define RT3_FI2F        0x0040
#define RT3_FU2F        0x0080
#define RT3_FL2F        0x0100
#define RT3_FUL2F       0x0200
#define RT3_FF2I        0x0400
#define RT3_FF2U        0x0800
#define RT3_FF2L        0x1000
#define RT3_FF2UL       0x2000
#define RT3_FFMT        0x4000

static CzFile        s_in;
static CzFile        s_out;
static unsigned int  s_flags = 0;
static unsigned int  s_rt1 = 0;
static unsigned int  s_rt2 = 0;
static unsigned int  s_rt3 = 0;
static unsigned char s_need_argv = 0;
static unsigned int  s_cg_lbl = 0;
static unsigned char s_ir_err = 0;
static char          s_strbuf[256];

/* Text output helpers (CRLF on __CPM__, LF on POSIX) */
static void out_c(char c)
{
#ifdef __CPM__
    if (c == '\n') czf_putc(&s_out, '\r');
#endif
    czf_putc(&s_out, (unsigned char)c);
}

static void out_s(const char *s)
{
    while (*s) out_c(*s++);
}

static void out_udec(unsigned int v)
{
    char buf[8];
    unsigned int n = 0;
    if (v == 0) { out_c('0'); return; }
    while (v > 0) { buf[n++] = (char)('0' + (v % 10)); v /= 10; }
    while (n > 0) out_c(buf[--n]);
}

static void out_dec(int v)
{
    unsigned int uv;
    if (v < 0) {
        out_c('-');
        uv = (unsigned int)(-(v + 1)) + 1;
    } else {
        uv = (unsigned int)v;
    }
    out_udec(uv);
}

static void out_hex4(unsigned int v)
{
    static const char hx[] = "0123456789ABCDEF";
    out_c('0');
    out_c(hx[(v >> 12) & 0x0F]);
    out_c(hx[(v >> 8) & 0x0F]);
    out_c(hx[(v >> 4) & 0x0F]);
    out_c(hx[v & 0x0F]);
    out_c('H');
}

static void out_hex2(unsigned int v)
{
    static const char hx[] = "0123456789ABCDEF";
    out_c('0');
    out_c(hx[(v >> 4) & 0x0F]);
    out_c(hx[v & 0x0F]);
    out_c('H');
}

static unsigned int next_cg_lbl(void)
{
    return ++s_cg_lbl;
}

static void out_cg_lbl(unsigned int id)
{
    out_s("_L");
    out_udec(50000U + id);
}

/* Binary IR reader helpers */
static int rd_u8(unsigned char *out)
{
    int c = czf_getc(&s_in);
    if (c < 0) { s_ir_err = 1; return 0; }
    *out = (unsigned char)c;
    return 1;
}

static int rd_u16(unsigned int *out)
{
    if (!czf_read_u16(&s_in, out)) { s_ir_err = 1; return 0; }
    return 1;
}

static int rd_u32(unsigned long *out)
{
    unsigned int lo, hi;
    if (!rd_u16(&lo) || !rd_u16(&hi)) return 0;
    *out = (unsigned long)lo | ((unsigned long)hi << 16);
    return 1;
}

static int rd_str(char *dst, unsigned int maxn)
{
    unsigned char len;
    unsigned int i;
    if (!rd_u8(&len)) return 0;
    for (i = 0; i < (unsigned int)len; i++) {
        int c = czf_getc(&s_in);
        if (c < 0) { s_ir_err = 1; return 0; }
        if (i + 1 < maxn) dst[i] = (char)c;
    }
    dst[(len < maxn) ? len : (maxn - 1)] = 0;
    return 1;
}

static int skip_bytes(unsigned int n)
{
    unsigned int i;
    for (i = 0; i < n; i++) {
        if (czf_getc(&s_in) < 0) { s_ir_err = 1; return 0; }
    }
    return 1;
}

static int skip_str(void)
{
    unsigned char len;
    if (!rd_u8(&len)) return 0;
    return skip_bytes((unsigned int)len);
}

/* Scalar type predicates on IR_T_* */
static int is_t_long(unsigned char t)
{
    return t == IR_T_S32 || t == IR_T_U32 || t == IR_T_F32;
}

static int is_t_char(unsigned char t)
{
    return t == IR_T_S8 || t == IR_T_U8 || t == IR_T_BOOL;
}

static int is_t_unsigned(unsigned char t)
{
    return t == IR_T_U8 || t == IR_T_BOOL || t == IR_T_U16 || t == IR_T_U32;
}

/* Core Z80 instruction helpers */
static void emit_call(const char *fn)
{
    out_s("\tCALL\t");
    out_s(fn);
    out_c('\n');
}

static void emit_jp(unsigned char cc, unsigned int lbl)
{
    static const char * const ccn[] = { 0, "Z", "NZ", "C", "NC" };
    out_s("\tJP\t");
    if (cc > 0 && cc <= 4) {
        out_s(ccn[cc]);
        out_s(", ");
    }
    out_s("_L");
    out_udec(lbl);
    out_c('\n');
}

static void emit_ix_disp(int off)
{
    out_s("(IX");
    if (off >= 0) out_c('+');
    out_dec(off);
    out_c(')');
}

static void emit_local_addr(int off)
{
    out_s("\tPUSH\tIX\n\tPOP\tHL\n");
    if (off != 0) {
        out_s("\tLD\tDE, ");
        out_hex4((unsigned int)off & 0xFFFF);
        out_s("\n\tADD\tHL, DE\n");
    }
}

static void emit_sign_ext_l(void)
{
    out_s("\tLD\tA, L\n\tRLCA\n\tSBC\tA, A\n\tLD\tH, A\n");
}

static void emit_add_hl_const(unsigned int delta)
{
    if (delta == 0) return;
    if (delta <= 3) {
        while (delta--) out_s("\tINC\tHL\n");
        return;
    }
    out_s("\tLD\tDE, ");
    out_hex4(delta);
    out_s("\n\tADD\tHL, DE\n");
}

static void emit_adj_sp(int delta)
{
    if (delta == 0) return;
    if (delta == 2) { out_s("\tPOP\tBC\n"); return; }
    if (delta == 4) { out_s("\tPOP\tBC\n\tPOP\tBC\n"); return; }
    out_s("\tLD\tHL, ");
    out_hex4((unsigned int)delta & 0xFFFF);
    out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n");
}

static void emit_scale_hl(unsigned int sz)
{
    if (sz <= 1) return;
    if (sz == 2) { out_s("\tADD\tHL, HL\n"); return; }
    if (sz == 4) { out_s("\tADD\tHL, HL\n\tADD\tHL, HL\n"); return; }
    out_s("\tPUSH\tDE\n\tLD\tDE, ");
    out_hex4(sz);
    out_c('\n');
    s_rt1 |= RT_MUL16;
    emit_call("__cz_mul16");
    out_s("\tPOP\tDE\n");
}

static void emit_ind_load(unsigned char ty)
{
    if (is_t_long(ty)) {
        out_s("\tLD\tC, (HL)\n\tINC\tHL\n\tLD\tB, (HL)\n\tINC\tHL\n"
              "\tLD\tE, (HL)\n\tINC\tHL\n\tLD\tD, (HL)\n"
              "\tLD\tH, B\n\tLD\tL, C\n");
    } else if (is_t_char(ty)) {
        out_s("\tLD\tL, (HL)\n");
        if (is_t_unsigned(ty)) out_s("\tLD\tH, 0\n");
        else emit_sign_ext_l();
    } else {
        out_s("\tLD\tE, (HL)\n\tINC\tHL\n\tLD\tD, (HL)\n\tEX\tDE, HL\n");
    }
}

static void emit_clean_stack(unsigned int bytes, unsigned char rty)
{
    unsigned int i;
    if (bytes == 0) return;
    if (bytes <= 6) {
        for (i = 0; i < bytes; i += 2) out_s("\tPOP\tBC\n");
        return;
    }
    if (is_t_long(rty)) {
        out_s("\tLD\tB, H\n\tLD\tC, L\n\tLD\tHL, ");
        out_udec(bytes);
        out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n\tLD\tH, B\n\tLD\tL, C\n");
    } else {
        out_s("\tEX\tDE, HL\n\tLD\tHL, ");
        out_udec(bytes);
        out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n\tEX\tDE, HL\n");
    }
}

static void emit_bit16(const char *op)
{
    out_s("\tPOP\tDE\n\tLD\tA, L\n\t");
    out_s(op);
    out_s("\tE\n\tLD\tL, A\n\tLD\tA, H\n\t");
    out_s(op);
    out_s("\tD\n\tLD\tH, A\n");
}

static void emit_bf_sign_ext(unsigned int ty, unsigned int bwid)
{
    unsigned int mask, smask, lbl, sb;

    if (is_t_unsigned((unsigned char)ty) || bwid >= 16 || bwid == 0) return;
    mask = (1U << bwid) - 1U;
    smask = (~mask) & 0xFFFFU;
    sb = bwid - 1;
    lbl = next_cg_lbl();

    out_s("\tBIT\t");
    if (sb < 8) {
        out_udec(sb);
        out_s(", L\n\tJR\tZ, ");
    } else {
        out_udec(sb - 8);
        out_s(", H\n\tJR\tZ, ");
    }
    out_cg_lbl(lbl);
    out_c('\n');
    if (smask & 0xFFU) {
        out_s("\tLD\tA, L\n\tOR\t");
        out_hex2(smask & 0xFFU);
        out_s("\n\tLD\tL, A\n");
    }
    if ((smask >> 8) == 0xFFU) {
        out_s("\tLD\tH, 0FFH\n");
    } else if (smask >> 8) {
        out_s("\tLD\tA, H\n\tOR\t");
        out_hex2((smask >> 8) & 0xFFU);
        out_s("\n\tLD\tH, A\n");
    }
    out_cg_lbl(lbl);
    out_s(":\n");
}

static void emit_bf_mask_hl(unsigned int bwid)
{
    unsigned int mask;
    if (bwid >= 16 || bwid == 0) return;
    mask = (1U << bwid) - 1U;
    if ((mask & 0xFFU) != 0xFFU) {
        out_s("\tLD\tA, L\n\tAND\t");
        out_hex2(mask & 0xFFU);
        out_s("\n\tLD\tL, A\n");
    }
    if (((mask >> 8) & 0xFFU) == 0) {
        out_s("\tLD\tH, 0\n");
    } else if (((mask >> 8) & 0xFFU) != 0xFFU) {
        out_s("\tLD\tA, H\n\tAND\t");
        out_hex2((mask >> 8) & 0xFFU);
        out_s("\n\tLD\tH, A\n");
    }
}

static void emit_bf_load(unsigned int ty, unsigned int boff,
                         unsigned int bwid)
{
    unsigned int i;
    if (is_t_char((unsigned char)ty)) {
        out_s("\tLD\tL, (HL)\n\tLD\tH, 0\n");
    } else {
        out_s("\tLD\tE, (HL)\n\tINC\tHL\n\tLD\tD, (HL)\n\tEX\tDE, HL\n");
    }
    if (boff >= 8) {
        out_s("\tLD\tL, H\n\tLD\tH, 0\n");
        boff -= 8;
        if (boff > 0 && boff <= 4) {
            for (i = 0; i < boff; i++) out_s("\tSRL\tL\n");
        } else if (boff > 4) {
            out_s("\tEX\tDE, HL\n\tLD\tHL, ");
            out_hex4(boff);
            out_c('\n');
            s_rt1 |= RT_LSR16;
            emit_call("__cz_lsr16");
        }
    } else if (boff > 0 && boff <= 3) {
        for (i = 0; i < boff; i++) out_s("\tSRL\tH\n\tRR\tL\n");
    } else if (boff > 3) {
        out_s("\tEX\tDE, HL\n\tLD\tHL, ");
        out_hex4(boff);
        out_c('\n');
        s_rt1 |= RT_LSR16;
        emit_call("__cz_lsr16");
    }
    emit_bf_mask_hl(bwid);
    emit_bf_sign_ext(ty, bwid);
}

static void emit_bf_store(unsigned int ty, unsigned int boff,
                          unsigned int bwid)
{
    unsigned int mask = (bwid >= 16 || bwid == 0)
                        ? 0xFFFFU : ((1U << bwid) - 1U);
    unsigned int sh_mask = (mask << boff) & 0xFFFFU;
    unsigned int clr = (~sh_mask) & 0xFFFFU;
    unsigned int i;

    emit_bf_mask_hl(bwid);
    out_s("\tPOP\tDE\n\tPUSH\tHL\n\tPUSH\tDE\n");
    if (boff >= 8) {
        unsigned int rem = boff - 8;
        out_s("\tLD\tH, L\n\tLD\tL, 0\n");
        for (i = 0; i < rem; i++) out_s("\tSLA\tH\n");
    } else if (boff > 0 && boff <= 3) {
        for (i = 0; i < boff; i++) out_s("\tADD\tHL, HL\n");
    } else if (boff > 3) {
        out_s("\tEX\tDE, HL\n\tLD\tHL, ");
        out_hex4(boff);
        out_c('\n');
        s_rt1 |= RT_SHL16;
        emit_call("__cz_shl16");
    }
    out_s("\tLD\tB, H\n\tLD\tC, L\n\tPOP\tHL\n");
    out_s("\tLD\tA, (HL)\n\tAND\t");
    out_hex2(clr & 0xFFU);
    out_s("\n\tOR\tC\n\tLD\t(HL), A\n");
    if (!is_t_char((unsigned char)ty)) {
        out_s("\tINC\tHL\n\tLD\tA, (HL)\n\tAND\t");
        out_hex2((clr >> 8) & 0xFFU);
        out_s("\n\tOR\tB\n\tLD\t(HL), A\n");
    }
    out_s("\tPOP\tHL\n");
    emit_bf_sign_ext(ty, bwid);
}

static void emit_rel_flags(unsigned char bop)
{
    unsigned int l_true = next_cg_lbl();
    unsigned int l_done = next_cg_lbl();

    if (bop == IR_BOP_LT) {
        out_s("\tJP\tC, "); out_cg_lbl(l_true); out_c('\n');
    } else if (bop == IR_BOP_GE) {
        out_s("\tJP\tNC, "); out_cg_lbl(l_true); out_c('\n');
    } else if (bop == IR_BOP_LE) {
        out_s("\tJP\tC, "); out_cg_lbl(l_true); out_c('\n');
        out_s("\tJP\tZ, "); out_cg_lbl(l_true); out_c('\n');
    } else {
        out_s("\tJP\tC, "); out_cg_lbl(l_done); out_c('\n');
        out_s("\tJP\tZ, "); out_cg_lbl(l_done); out_c('\n');
        out_s("\tJP\t"); out_cg_lbl(l_true); out_c('\n');
    }
    if (bop != IR_BOP_GT) {
        out_s("\tLD\tHL, 0\n\tJP\t"); out_cg_lbl(l_done); out_c('\n');
        out_cg_lbl(l_true); out_s(":\n\tLD\tHL, 1\n");
        out_cg_lbl(l_done); out_s(":\n");
    } else {
        unsigned int l_end = next_cg_lbl();
        out_cg_lbl(l_done); out_s(":\n\tLD\tHL, 0\n\tJP\t");
        out_cg_lbl(l_end); out_c('\n');
        out_cg_lbl(l_true); out_s(":\n\tLD\tHL, 1\n");
        out_cg_lbl(l_end); out_s(":\n");
    }
}

static void emit_f32_bin(const char *fn, unsigned char rty)
{
    out_s("\tPUSH\tDE\n\tPUSH\tHL\n");
    emit_call(fn);
    emit_clean_stack(8, rty);
}

static void emit_conv_flt(unsigned char kind)
{
    static const char * const fns[8] = {
        "_f32_from_int", "_f32_from_uint",
        "_f32_from_long", "_f32_from_ulong",
        "_f32_to_int", "_f32_to_uint",
        "_f32_to_long", "_f32_to_ulong"
    };
    static const unsigned int rts[8] = {
        RT3_FI2F, RT3_FU2F, RT3_FL2F, RT3_FUL2F,
        RT3_FF2I, RT3_FF2U, RT3_FF2L, RT3_FF2UL
    };
    if (kind < 4) {
        s_rt3 |= rts[kind];
        if (kind >= 2) {
            out_s("\tPUSH\tDE\n\tPUSH\tHL\n");
            emit_call(fns[kind]);
            emit_clean_stack(4, IR_T_F32);
        } else {
            out_s("\tPUSH\tHL\n");
            emit_call(fns[kind]);
            emit_clean_stack(2, IR_T_F32);
        }
    } else if (kind < 8) {
        s_rt3 |= rts[kind];
        out_s("\tPUSH\tDE\n\tPUSH\tHL\n");
        emit_call(fns[kind]);
        emit_clean_stack(4, (kind >= 6) ? IR_T_S32 : IR_T_S16);
    } else if (kind < 12) {
        unsigned char fk = (unsigned char)(kind - 8);
        s_rt3 |= rts[fk];
        if (fk < 2) {
            out_s("\tPOP\tBC\n\tPUSH\tDE\n\tPUSH\tHL\n\tPUSH\tBC\n");
            emit_call(fns[fk]);
            out_s("\tPOP\tBC\n");
        } else {
            out_s("\tEX\t(SP), HL\n\tPOP\tBC\n\tEX\tDE, HL\n"
                  "\tEX\t(SP), HL\n\tPUSH\tBC\n\tPUSH\tHL\n\tPUSH\tDE\n");
            emit_call(fns[fk]);
            out_s("\tPOP\tBC\n\tPOP\tBC\n");
        }
        out_s("\tEX\t(SP), HL\n\tEX\tDE, HL\n\tPOP\tBC\n"
              "\tEX\t(SP), HL\n\tPUSH\tBC\n\tEX\tDE, HL\n");
    }
}

static void emit_binop(unsigned char bop, unsigned char ty)
{
    if (ty == IR_T_F32) {
        if (bop == IR_BOP_ADD) {
            s_rt3 |= RT3_FADD; emit_f32_bin("_f32_add", IR_T_F32);
        } else if (bop == IR_BOP_SUB) {
            s_rt3 |= RT3_FSUB; emit_f32_bin("_f32_sub", IR_T_F32);
        } else if (bop == IR_BOP_MUL) {
            s_rt3 |= RT3_FMUL; emit_f32_bin("_f32_mul", IR_T_F32);
        } else if (bop == IR_BOP_DIV) {
            s_rt3 |= RT3_FDIV; emit_f32_bin("_f32_div", IR_T_F32);
        } else {
            unsigned int lbl = next_cg_lbl();
            s_rt3 |= RT3_FCMP;
            emit_f32_bin("_f32_cmp", IR_T_S16);
            if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
                out_s("\tLD\tA, H\n\tOR\tL\n\tLD\tHL, 1\n\tJP\t");
                out_s(bop == IR_BOP_EQ ? "Z, " : "NZ, ");
            } else {
                if (bop == IR_BOP_LE || bop == IR_BOP_GT) {
                    out_s("\tDEC\tHL\n");
                }
                out_s("\tBIT\t7, H\n\tLD\tHL, 1\n\tJP\t");
                out_s((bop == IR_BOP_LT || bop == IR_BOP_LE) ? "NZ, " : "Z, ");
            }
            out_cg_lbl(lbl);
            out_s("\n\tDEC\tHL\n");
            out_cg_lbl(lbl);
            out_s(":\n");
        }
        return;
    }
    if (is_t_long(ty)) {
        if (bop == IR_BOP_ADD) { s_rt2 |= RT2_LADD; emit_call("__cz_ladd"); }
        else if (bop == IR_BOP_SUB) {
            s_rt2 |= RT2_LSUB; emit_call("__cz_lsub");
        } else if (bop == IR_BOP_MUL) {
            s_rt2 |= RT2_LMUL; emit_call("__cz_lmul");
        } else if (bop == IR_BOP_DIV || bop == IR_BOP_MOD) {
            if (is_t_unsigned(ty)) {
                s_rt2 |= RT2_LUDIV; emit_call("__cz_ludiv");
            } else {
                s_rt2 |= RT2_LSDIV; emit_call("__cz_lsdiv");
            }
            if (bop == IR_BOP_MOD) {
                out_s("\tLD\tHL, (_CZ_LREM)\n\tLD\tDE, (_CZ_LREM+2)\n");
            }
        } else if (bop == IR_BOP_SHL) {
            s_rt2 |= RT2_LSHL; emit_call("__cz_lshl");
        } else if (bop == IR_BOP_SHR) {
            if (is_t_unsigned(ty)) {
                s_rt2 |= RT2_LLSR; emit_call("__cz_llsr");
            } else {
                s_rt2 |= RT2_LASR; emit_call("__cz_lasr");
            }
        } else if (bop == IR_BOP_AND) {
            s_rt2 |= RT2_LBIT; emit_call("__cz_land");
        } else if (bop == IR_BOP_OR) {
            s_rt2 |= RT2_LBIT; emit_call("__cz_lor");
        } else if (bop == IR_BOP_XOR) {
            s_rt2 |= RT2_LBIT; emit_call("__cz_lxor");
        } else if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
            unsigned int lbl = next_cg_lbl();
            s_rt2 |= RT2_LCMP;
            emit_call("__cz_lucmp");
            out_s("\tLD\tHL, 1\n\tJP\t");
            out_s(bop == IR_BOP_EQ ? "Z, " : "NZ, ");
            out_cg_lbl(lbl);
            out_s("\n\tDEC\tHL\n");
            out_cg_lbl(lbl);
            out_s(":\n");
        } else {
            s_rt2 |= RT2_LCMP;
            emit_call(is_t_unsigned(ty) ? "__cz_lucmp" : "__cz_lscmp");
            emit_rel_flags(bop);
        }
        return;
    }

    if (bop == IR_BOP_AND) { emit_bit16("AND"); return; }
    if (bop == IR_BOP_OR)  { emit_bit16("OR");  return; }
    if (bop == IR_BOP_XOR) { emit_bit16("XOR"); return; }

    if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
        unsigned int lbl = next_cg_lbl();
        out_s("\tPOP\tDE\n\tOR\tA\n\tSBC\tHL, DE\n\tLD\tHL, 1\n\tJP\t");
        out_s(bop == IR_BOP_EQ ? "Z, " : "NZ, ");
        out_cg_lbl(lbl);
        out_s("\n\tDEC\tHL\n");
        out_cg_lbl(lbl);
        out_s(":\n");
        return;
    }

    out_s("\tPOP\tDE\n");
    if (bop == IR_BOP_ADD) {
        out_s("\tADD\tHL, DE\n");
    } else if (bop == IR_BOP_SUB) {
        out_s("\tEX\tDE, HL\n\tOR\tA\n\tSBC\tHL, DE\n");
    } else if (bop == IR_BOP_MUL) {
        s_rt1 |= RT_MUL16; emit_call("__cz_mul16");
    } else if (bop == IR_BOP_DIV || bop == IR_BOP_MOD) {
        if (is_t_unsigned(ty)) {
            s_rt1 |= RT_UDIV16; emit_call("__cz_udiv16");
        } else {
            s_rt1 |= RT_SDIV16; emit_call("__cz_sdiv16");
        }
        if (bop == IR_BOP_MOD) out_s("\tEX\tDE, HL\n");
    } else if (bop == IR_BOP_SHL) {
        s_rt1 |= RT_SHL16; emit_call("__cz_shl16");
    } else if (bop == IR_BOP_SHR) {
        if (is_t_unsigned(ty)) {
            s_rt1 |= RT_LSR16; emit_call("__cz_lsr16");
        } else {
            s_rt1 |= RT_ASR16; emit_call("__cz_asr16");
        }
    } else {
        if (is_t_unsigned(ty)) {
            s_rt1 |= RT_UCMP; emit_call("__cz_ucmp");
        } else {
            s_rt1 |= RT_SCMP; emit_call("__cz_scmp");
        }
        emit_rel_flags(bop);
    }
}

static void mark_builtin_rt(const char *name)
{
    if (cz_b_strcmp(name, "putchar") == 0)          s_rt1 |= RT_PUTCHAR;
    else if (cz_b_strcmp(name, "puts") == 0)        s_rt1 |= RT_PUTS;
    else if (cz_b_strcmp(name, "getchar") == 0)     s_rt1 |= RT_GETCHAR;
    else if (cz_b_strcmp(name, "bdos") == 0)        s_rt1 |= RT_BDOS;
    else if (cz_b_strcmp(name, "print_int") == 0)   s_rt1 |= RT_PRINT_INT;
    else if (cz_b_strcmp(name, "print_uint") == 0)  s_rt1 |= RT_PRINT_UINT;
    else if (cz_b_strcmp(name, "print_hex") == 0)   s_rt1 |= RT_PRINT_HEX;
    else if (cz_b_strcmp(name, "print_long") == 0)  s_rt2 |= RT2_PRINT_LONG;
    else if (cz_b_strcmp(name, "print_ulong") == 0) s_rt2 |= RT2_PRINT_ULONG;
    else if (cz_b_strcmp(name, "inp") == 0)         s_rt2 |= RT2_INP;
    else if (cz_b_strcmp(name, "outp") == 0)        s_rt2 |= RT2_OUTP;
}

/* Pure-integer IEEE-754 single-precision literal conversion (host & CP/M) */
static unsigned long f32_bits_from_long(long v)
{
    unsigned long s = 0UL, m, rbit;
    int exp = 150;

    if (v == 0L) return 0UL;
    if (v < 0L) {
        s = 0x80000000UL;
        m = (unsigned long)(-v);
    } else {
        m = (unsigned long)v;
    }
    while (m >= 0x01000000UL) {
        rbit = m & 1UL;
        m = (m >> 1) + rbit;
        exp++;
        if (m >= 0x01000000UL) { m >>= 1; exp++; }
    }
    while (m < 0x00800000UL) { m <<= 1; exp--; }
    return s | ((unsigned long)exp << 23) | (m & 0x007FFFFFUL);
}

static unsigned long parse_f32_str(const char *s)
{
    unsigned long sig = 0UL, m, rbit;
    int nd = 0, exp10 = 0, in_frac = 0, bexp = 0, iexp;

    while (*s == '0') s++;
    while (*s) {
        if (*s == '.') { in_frac = 1; s++; continue; }
        if (*s >= '0' && *s <= '9') {
            unsigned long d = (unsigned long)(*s - '0');
            if (sig == 0UL && d == 0UL) {
                if (in_frac) exp10--;
            } else if (nd < 9) {
                sig = sig * 10UL + d;
                nd++;
                if (in_frac) exp10--;
            } else if (!in_frac) {
                exp10++;
            }
            s++;
            continue;
        }
        break;
    }
    if (*s == 'e' || *s == 'E') {
        int eneg = 0, ev = 0;
        s++;
        if (*s == '-') { eneg = 1; s++; }
        else if (*s == '+') s++;
        while (*s >= '0' && *s <= '9') {
            if (ev < 1000) ev = ev * 10 + (*s - '0');
            s++;
        }
        exp10 += eneg ? -ev : ev;
    }
    if (sig == 0UL || exp10 < -46) return 0UL;
    if (exp10 > 39) return 0x7F800000UL;

    m = sig;
    while (exp10 > 0) {
        while (m > 0x19999998UL) { m = (m + 1UL) >> 1; bexp++; }
        m = m * 10UL;
        exp10--;
    }
    while (exp10 < 0) {
        while (m < 0x40000000UL) { m <<= 1; bexp--; }
        m = (m + 5UL) / 10UL;
        exp10++;
    }
    while (m >= 0x01000000UL) {
        rbit = m & 1UL;
        m = (m >> 1) + rbit;
        bexp++;
        if (m >= 0x01000000UL) { m >>= 1; bexp++; }
    }
    while (m < 0x00800000UL) { m <<= 1; bexp--; }
    iexp = bexp + 150;
    if (iexp <= 0) return 0UL;
    if (iexp >= 255) return 0x7F800000UL;
    return ((unsigned long)iexp << 23) | (m & 0x007FFFFFUL);
}

static void emit_f32_db(unsigned long bits)
{
    out_s("\tDB\t");
    out_udec((unsigned int)(bits & 0xFFUL)); out_s(", ");
    out_udec((unsigned int)((bits >> 8) & 0xFFUL)); out_s(", ");
    out_udec((unsigned int)((bits >> 16) & 0xFFUL)); out_s(", ");
    out_udec((unsigned int)((bits >> 24) & 0xFFUL)); out_c('\n');
}

/* Skip any Pass 1 opcode payload during Pass 2 */
static int skip_ir_op(unsigned char op)
{
    unsigned int u1, u2;
    unsigned char b1;
    switch (op) {
    case IR_FUNC_BEGIN: return skip_str() && skip_bytes(4);
    case IR_FUNC_END:   return skip_bytes(5);
    case IR_LABEL:      return skip_bytes(2);
    case IR_JP:         return skip_bytes(3);
    case IR_ADJ_SP:     return skip_bytes(2);
    case IR_ASM_LINE:   return skip_str();
    case IR_SWITCH:
        if (!skip_bytes(4) || !rd_u16(&u1)) return 0;
        return skip_bytes(u1 * 4);
    case IR_CONST16:    return skip_bytes(2);
    case IR_CONST32:    return skip_bytes(4);
    case IR_STR_ADDR:   return skip_bytes(2);
    case IR_FN_ADDR:    return skip_str();
    case IR_ADDR_GLOB:  return skip_str();
    case IR_ADDR_LOC:   return skip_bytes(2);
    case IR_LOAD_GLOB:
    case IR_STORE_GLOB: return rd_u8(&b1) && skip_str();
    case IR_LOAD_LOC:
    case IR_STORE_LOC:  return skip_bytes(3);
    case IR_LOAD_IND:
    case IR_STORE_IND:  return skip_bytes(1);
    case IR_BF_LOAD:
    case IR_BF_STORE:   return skip_bytes(3);
    case IR_PUSH16:
    case IR_PUSH32:
    case IR_POP16_DE:
    case IR_POP32:
    case IR_EX_DE_HL:
    case IR_POST_IND16:
    case IR_POST_IND32: return 1;
    case IR_POP_BC:     return skip_bytes(1);
    case IR_ADD_CONST:
    case IR_SUB_CONST:
    case IR_PTR_DIFF:   return skip_bytes(2);
    case IR_SCALE16:    return skip_bytes(3);
    case IR_WIDEN32:
    case IR_PROM_STK32:
    case IR_TEST:       return skip_bytes(1);
    case IR_NARROW:
    case IR_UNARY:
    case IR_BINOP:      return skip_bytes(2);
    case IR_CALL:       return skip_str() && skip_bytes(4);
    case IR_CALL_IND:   return skip_bytes(3);
    case IR_ZERO_LOC:   return skip_bytes(4);
    case IR_CONV_FLT:   return skip_bytes(1);
    case IR_FLT_FMT:    return 1;
    case IR_CONST_F32:  return skip_str();
    case IR_SYM_VIS:    return skip_bytes(2) && skip_str();
    case IR_STR_DEF:
        if (!rd_u16(&u1) || !rd_u16(&u2)) return 0;
        return skip_bytes(u2);
    case IR_DATA_BEGIN: return skip_str();
    case IR_DATA_BYTES:
        if (!rd_u16(&u1)) return 0;
        return skip_bytes(u1);
    case IR_DATA_ZERO:  return skip_bytes(2);
    case IR_DATA_SYM:   return skip_bytes(3) && skip_str();
    case IR_DATA_END:   return 1;
    case IR_BSS_DEF:    return skip_str() && skip_bytes(2);
    case IR_BUILTIN_REF:return skip_str();
    case IR_DATA_F32:   return rd_u8(&b1) && skip_str();
    case IR_DATA_I2F:   return skip_bytes(4);
    default:            s_ir_err = 1; return 0;
    }
}

static int open_ir_stream(const char *path)
{
    unsigned char hdr[4];
    if (!czf_open_r(&s_in, path)) return 0;
    if (!czf_read(&s_in, hdr, 4) ||
        hdr[0] != IR_MAGIC0 || hdr[1] != IR_MAGIC1 ||
        hdr[2] != IR_MAGIC2 || hdr[3] != IR_MAGIC3 ||
        !rd_u16(&s_flags)) {
        czf_close(&s_in, 0);
        return 0;
    }
    return 1;
}

/* Pass 1: emit .SECTION CODE */
static int run_pass1(const char *in_path)
{
    unsigned char op;

    if (!open_ir_stream(in_path)) return 0;
    out_s("; SECZ80 Pass 2\n\t.SECTION\tCODE\n");

    while (rd_u8(&op) && op != IR_EOF) {
        unsigned char a, b, c, d;
        unsigned int u1, u2, u3, i;
        unsigned long ul;
        int s1;

        if (op >= 0x40 && op != IR_BUILTIN_REF) {
            if (!skip_ir_op(op)) break;
            continue;
        }
        switch (op) {
        case IR_BUILTIN_REF:
            if (!rd_str(s_strbuf, sizeof(s_strbuf))) break;
            mark_builtin_rt(s_strbuf);
            break;

        case IR_FUNC_BEGIN:
            if (!rd_str(s_strbuf, sizeof(s_strbuf)) ||
                !rd_u8(&a) || !rd_u8(&b) || !rd_u8(&c) || !rd_u8(&d)) break;
            out_c('_'); out_s(s_strbuf); out_s(":\n");
            if (a & IR_FN_NAKED) break;
            out_s("\tPUSH\tIX\n\tLD\tIX, 0\n\tADD\tIX, SP\n");
            if (a & IR_FN_VARARG) {
                unsigned int fb = (unsigned int)b;
                out_s("\tEX\tDE, HL\n\tPUSH\tIX\n\tPOP\tHL\n"
                      "\tADD\tHL, DE\n\tLD\tDE, ");
                out_hex4((unsigned int)(4 - (int)fb) & 0xFFFFU);
                out_s("\n\tADD\tHL, DE\n\tPUSH\tHL\n");
                if (fb > 0) {
                    out_s("\tEX\tDE, HL\n\tLD\tHL, ");
                    out_hex4((unsigned int)(-(int)fb) & 0xFFFFU);
                    out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n"
                          "\tEX\tDE, HL\n\tLD\tBC, ");
                    out_hex4(fb);
                    out_s("\n\tLDIR\n");
                }
            } else if ((a & IR_FN_FASTCALL) && b == 1) {
                out_s("\tPUSH\tHL\n");
            } else if ((s_flags & IR_FLG_RELOC) && c && b >= 1) {
                s_need_argv = 1;
                emit_call("__cz_argv");
                if (b == 1) {
                    out_s("\tLD\t(IX+4), L\n\tLD\t(IX+5), H\n");
                } else {
                    out_s("\tLD\t(IX+6), L\n\tLD\t(IX+7), H\n"
                          "\tLD\t(IX+4), E\n\tLD\t(IX+5), D\n");
                }
            }
            break;

        case IR_FUNC_END:
            if (!rd_u16(&u1) || !rd_u8(&a) || !rd_u8(&b) || !rd_u8(&c)) break;
            if (a & IR_FN_NAKED) {
                out_s("_L"); out_udec(u1); out_s(":\n");
                break;
            }
            if (b && c != IR_T_VOID) out_s("\tLD\tHL, 0\n");
            out_s("_L"); out_udec(u1); out_s(":\n");
            out_s("\tLD\tSP, IX\n\tPOP\tIX\n\tRET\n");
            break;

        case IR_LABEL:
            if (!rd_u16(&u1)) break;
            out_s("_L"); out_udec(u1); out_s(":\n");
            break;

        case IR_JP:
            if (!rd_u8(&a) || !rd_u16(&u1)) break;
            emit_jp(a, u1);
            break;

        case IR_ADJ_SP:
            if (!rd_u16(&u1)) break;
            emit_adj_sp((int)(short)u1);
            break;

        case IR_ASM_LINE:
            if (!rd_str(s_strbuf, sizeof(s_strbuf))) break;
            out_s(s_strbuf); out_c('\n');
            break;

        case IR_SWITCH:
            if (!rd_u16(&u1) || !rd_u16(&u2) || !rd_u16(&u3)) break;
            out_s("\tEX\tDE, HL\n");
            for (i = 0; i < u3; i++) {
                unsigned int cv, cl;
                if (!rd_u16(&cv) || !rd_u16(&cl)) break;
                out_s("\tLD\tHL, "); out_hex4(cv);
                out_s("\n\tOR\tA\n\tSBC\tHL, DE\n");
                emit_jp(IR_CC_Z, cl);
            }
            if (u1) emit_jp(IR_CC_NONE, u1);
            break;

        case IR_CONST16:
            if (!rd_u16(&u1)) break;
            out_s("\tLD\tHL, "); out_hex4(u1); out_c('\n');
            break;

        case IR_CONST32:
            if (!rd_u32(&ul)) break;
            out_s("\tLD\tHL, "); out_hex4((unsigned int)(ul & 0xFFFFUL));
            out_s("\n\tLD\tDE, ");
            out_hex4((unsigned int)((ul >> 16) & 0xFFFFUL));
            out_c('\n');
            break;

        case IR_STR_ADDR:
            if (!rd_u16(&u1)) break;
            out_s("\tLD\tHL, _S"); out_udec(u1); out_c('\n');
            break;

        case IR_FN_ADDR:
            if (!rd_str(s_strbuf, sizeof(s_strbuf))) break;
            out_s("\tLD\tHL, _"); out_s(s_strbuf); out_c('\n');
            break;

        case IR_ADDR_GLOB:
            if (!rd_str(s_strbuf, sizeof(s_strbuf))) break;
            out_s("\tLD\tHL, _G_"); out_s(s_strbuf); out_c('\n');
            break;

        case IR_ADDR_LOC:
            if (!rd_u16(&u1)) break;
            emit_local_addr((int)(short)u1);
            break;

        case IR_LOAD_GLOB:
            if (!rd_u8(&a) || !rd_str(s_strbuf, sizeof(s_strbuf))) break;
            if (is_t_long(a)) {
                out_s("\tLD\tHL, (_G_"); out_s(s_strbuf);
                out_s(")\n\tLD\tDE, (_G_"); out_s(s_strbuf);
                out_s("+2)\n");
            } else if (is_t_char(a)) {
                out_s("\tLD\tA, (_G_"); out_s(s_strbuf);
                out_s(")\n\tLD\tL, A\n");
                if (is_t_unsigned(a)) out_s("\tLD\tH, 0\n");
                else emit_sign_ext_l();
            } else {
                out_s("\tLD\tHL, (_G_"); out_s(s_strbuf); out_s(")\n");
            }
            break;

        case IR_STORE_GLOB:
            if (!rd_u8(&a) || !rd_str(s_strbuf, sizeof(s_strbuf))) break;
            if (is_t_long(a)) {
                out_s("\tLD\t(_G_"); out_s(s_strbuf);
                out_s("), HL\n\tLD\t(_G_"); out_s(s_strbuf);
                out_s("+2), DE\n");
            } else if (is_t_char(a)) {
                out_s("\tLD\tA, L\n\tLD\t(_G_");
                out_s(s_strbuf); out_s("), A\n");
            } else {
                out_s("\tLD\t(_G_"); out_s(s_strbuf); out_s("), HL\n");
            }
            break;

        case IR_LOAD_LOC:
            if (!rd_u8(&a) || !rd_u16(&u1)) break;
            s1 = (int)(short)u1;
            if (is_t_long(a)) {
                if (s1 >= -124 && s1 <= 123) {
                    out_s("\tLD\tL, "); emit_ix_disp(s1);
                    out_s("\n\tLD\tH, "); emit_ix_disp(s1 + 1);
                    out_s("\n\tLD\tE, "); emit_ix_disp(s1 + 2);
                    out_s("\n\tLD\tD, "); emit_ix_disp(s1 + 3);
                    out_c('\n');
                } else {
                    emit_local_addr(s1);
                    emit_ind_load(a);
                }
            } else if (s1 >= -126 && s1 <= 125) {
                out_s("\tLD\tL, "); emit_ix_disp(s1); out_c('\n');
                if (is_t_char(a)) {
                    if (is_t_unsigned(a)) out_s("\tLD\tH, 0\n");
                    else emit_sign_ext_l();
                } else {
                    out_s("\tLD\tH, "); emit_ix_disp(s1 + 1); out_c('\n');
                }
            } else {
                emit_local_addr(s1);
                emit_ind_load(a);
            }
            break;

        case IR_STORE_LOC:
            if (!rd_u8(&a) || !rd_u16(&u1)) break;
            s1 = (int)(short)u1;
            if (is_t_long(a)) {
                if (s1 >= -124 && s1 <= 123) {
                    out_s("\tLD\t"); emit_ix_disp(s1);
                    out_s(", L\n\tLD\t"); emit_ix_disp(s1 + 1);
                    out_s(", H\n\tLD\t"); emit_ix_disp(s1 + 2);
                    out_s(", E\n\tLD\t"); emit_ix_disp(s1 + 3);
                    out_s(", D\n");
                } else {
                    out_s("\tPUSH\tDE\n\tPUSH\tHL\n");
                    emit_local_addr(s1);
                    out_s("\tPOP\tBC\n\tLD\t(HL), C\n\tINC\tHL\n"
                          "\tLD\t(HL), B\n\tINC\tHL\n\tPOP\tDE\n"
                          "\tLD\t(HL), E\n\tINC\tHL\n\tLD\t(HL), D\n"
                          "\tLD\tH, B\n\tLD\tL, C\n");
                }
            } else if (s1 >= -126 && s1 <= 125) {
                out_s("\tLD\t"); emit_ix_disp(s1); out_s(", L\n");
                if (!is_t_char(a)) {
                    out_s("\tLD\t"); emit_ix_disp(s1 + 1); out_s(", H\n");
                }
            } else {
                out_s("\tPUSH\tHL\n");
                emit_local_addr(s1);
                out_s("\tEX\tDE, HL\n\tPOP\tHL\n\tLD\tA, L\n\tLD\t(DE), A\n");
                if (!is_t_char(a)) {
                    out_s("\tINC\tDE\n\tLD\tA, H\n\tLD\t(DE), A\n");
                }
            }
            break;

        case IR_LOAD_IND:
            if (!rd_u8(&a)) break;
            emit_ind_load(a);
            break;

        case IR_STORE_IND:
            if (!rd_u8(&a)) break;
            if (is_t_long(a)) {
                out_s("\tLD\tB, H\n\tLD\tC, L\n\tPOP\tHL\n\tLD\t(HL), C\n"
                      "\tINC\tHL\n\tLD\t(HL), B\n\tINC\tHL\n\tLD\t(HL), E\n"
                      "\tINC\tHL\n\tLD\t(HL), D\n\tLD\tH, B\n\tLD\tL, C\n");
            } else {
                out_s("\tPOP\tDE\n\tLD\tA, L\n\tLD\t(DE), A\n");
                if (!is_t_char(a)) {
                    out_s("\tINC\tDE\n\tLD\tA, H\n\tLD\t(DE), A\n");
                }
            }
            break;

        case IR_BF_LOAD:
            if (!rd_u8(&a) || !rd_u8(&b) || !rd_u8(&c)) break;
            emit_bf_load(a, b, c);
            break;

        case IR_BF_STORE:
            if (!rd_u8(&a) || !rd_u8(&b) || !rd_u8(&c)) break;
            emit_bf_store(a, b, c);
            break;

        case IR_PUSH16:
            out_s("\tPUSH\tHL\n");
            break;

        case IR_PUSH32:
            out_s("\tPUSH\tDE\n\tPUSH\tHL\n");
            break;

        case IR_POP16_DE:
            out_s("\tPOP\tDE\n");
            break;

        case IR_POP32:
            out_s("\tPOP\tHL\n\tPOP\tDE\n");
            break;

        case IR_POP_BC:
            if (!rd_u8(&a)) break;
            for (i = 0; i < a; i++) out_s("\tPOP\tBC\n");
            break;

        case IR_EX_DE_HL:
            out_s("\tEX\tDE, HL\n");
            break;

        case IR_POST_IND16:
            out_s("\tEX\tDE, HL\n\tPOP\tBC\n\tPUSH\tDE\n"
                  "\tPUSH\tBC\n\tEX\tDE, HL\n");
            break;

        case IR_POST_IND32:
            out_s("\tPUSH\tDE\n\tPUSH\tHL\n\tLD\tHL, 8\n\tADD\tHL, SP\n"
                  "\tLD\tC, (HL)\n\tINC\tHL\n\tLD\tB, (HL)\n"
                  "\tPOP\tHL\n\tPOP\tDE\n\tPUSH\tBC\n");
            break;

        case IR_ADD_CONST:
            if (!rd_u16(&u1)) break;
            emit_add_hl_const(u1);
            break;

        case IR_SUB_CONST:
            if (!rd_u16(&u1)) break;
            out_s("\tLD\tDE, "); out_hex4(u1);
            out_s("\n\tOR\tA\n\tSBC\tHL, DE\n");
            break;

        case IR_SCALE16:
            if (!rd_u8(&a) || !rd_u16(&u1)) break;
            if (u1 <= 1) break;
            if (a) out_s("\tEX\tDE, HL\n");
            emit_scale_hl(u1);
            if (a) out_s("\tEX\tDE, HL\n");
            break;

        case IR_PTR_DIFF:
            if (!rd_u16(&u1)) break;
            if (u1 == 2) out_s("\tSRA\tH\n\tRR\tL\n");
            else if (u1 == 4) {
                out_s("\tSRA\tH\n\tRR\tL\n\tSRA\tH\n\tRR\tL\n");
            } else if (u1 > 1) {
                out_s("\tEX\tDE, HL\n\tLD\tHL, "); out_hex4(u1); out_c('\n');
                s_rt1 |= RT_SDIV16;
                emit_call("__cz_sdiv16");
            }
            break;

        case IR_WIDEN32:
            if (!rd_u8(&a)) break;
            if (a) out_s("\tLD\tDE, 0\n");
            else out_s("\tLD\tA, H\n\tRLCA\n\tSBC\tA, A\n"
                       "\tLD\tD, A\n\tLD\tE, A\n");
            break;

        case IR_PROM_STK32:
            if (!rd_u8(&a)) break;
            s_rt2 |= RT2_LPROM;
            emit_call(a ? "__cz_prom_u" : "__cz_prom_s");
            break;

        case IR_NARROW:
            if (!rd_u8(&a) || !rd_u8(&b)) break;
            if (a == IR_T_BOOL) {
                unsigned int lbl = next_cg_lbl();
                if (b == IR_T_F32) {
                    out_s("\tLD\tA, D\n\tAND\t7FH\n\tOR\tE\n\tOR\tH\n\tOR\tL\n");
                } else {
                    out_s("\tLD\tA, H\n\tOR\tL\n");
                    if (is_t_long(b)) out_s("\tOR\tD\n\tOR\tE\n");
                }
                out_s("\tJP\tZ, "); out_cg_lbl(lbl);
                out_s("\n\tLD\tHL, 1\n");
                out_cg_lbl(lbl); out_s(":\n");
            } else if (a == IR_T_U8) {
                out_s("\tLD\tH, 0\n");
            } else if (a == IR_T_S8) {
                emit_sign_ext_l();
            }
            break;

        case IR_TEST:
            if (!rd_u8(&a)) break;
            if (a == 2) {
                out_s("\tLD\tA, D\n\tAND\t7FH\n\tOR\tE\n\tOR\tH\n\tOR\tL\n");
            } else {
                out_s("\tLD\tA, H\n\tOR\tL\n");
                if (a) out_s("\tOR\tD\n\tOR\tE\n");
            }
            break;

        case IR_UNARY:
            if (!rd_u8(&a) || !rd_u8(&b)) break;
            if (a == IR_UOP_NEG) {
                if (b == IR_T_F32) {
                    s_rt3 |= RT3_FNEG;
                    out_s("\tPUSH\tDE\n\tPUSH\tHL\n");
                    emit_call("_f32_neg");
                    emit_clean_stack(4, IR_T_F32);
                } else if (is_t_long(b)) {
                    s_rt2 |= RT2_LNEG;
                    emit_call("__cz_lneg");
                } else {
                    out_s("\tXOR\tA\n\tSUB\tL\n\tLD\tL, A\n"
                          "\tSBC\tA, A\n\tSUB\tH\n\tLD\tH, A\n");
                }
            } else if (a == IR_UOP_NOT) {
                out_s("\tLD\tA, L\n\tCPL\n\tLD\tL, A\n"
                      "\tLD\tA, H\n\tCPL\n\tLD\tH, A\n");
                if (is_t_long(b)) {
                    out_s("\tLD\tA, E\n\tCPL\n\tLD\tE, A\n"
                          "\tLD\tA, D\n\tCPL\n\tLD\tD, A\n");
                }
            } else {
                unsigned int lbl = next_cg_lbl();
                if (b == IR_T_F32) {
                    out_s("\tLD\tA, D\n\tAND\t7FH\n\tOR\tE\n\tOR\tH\n\tOR\tL\n");
                } else {
                    out_s("\tLD\tA, H\n\tOR\tL\n");
                    if (is_t_long(b)) out_s("\tOR\tD\n\tOR\tE\n");
                }
                out_s("\tLD\tHL, 1\n\tJP\tZ, "); out_cg_lbl(lbl);
                out_s("\n\tDEC\tHL\n");
                out_cg_lbl(lbl); out_s(":\n");
            }
            break;

        case IR_BINOP:
            if (!rd_u8(&a) || !rd_u8(&b)) break;
            emit_binop(a, b);
            break;

        case IR_CALL:
            if (!rd_str(s_strbuf, sizeof(s_strbuf)) ||
                !rd_u16(&u1) || !rd_u8(&a) || !rd_u8(&b)) break;
            if (b) { out_s("\tLD\tHL, "); out_hex4(u1); out_c('\n'); }
            out_s("\tCALL\t_"); out_s(s_strbuf); out_c('\n');
            emit_clean_stack(u1, a);
            break;

        case IR_CALL_IND:
            if (!rd_u16(&u1) || !rd_u8(&a)) break;
            out_s("\tLD\tHL, "); out_udec(u1);
            out_s("\n\tADD\tHL, SP\n\tLD\tE, (HL)\n\tINC\tHL\n"
                  "\tLD\tD, (HL)\n\tEX\tDE, HL\n");
            s_rt1 |= RT_CALL_HL;
            emit_call("__cz_call_hl");
            emit_clean_stack(u1 + 2, a);
            break;

        case IR_ZERO_LOC:
            if (!rd_u16(&u1) || !rd_u16(&u2)) break;
            if (u2 > 0) {
                unsigned int lbl = next_cg_lbl();
                emit_local_addr((int)(short)u1);
                out_s("\tLD\tBC, "); out_hex4(u2); out_c('\n');
                out_cg_lbl(lbl);
                out_s(":\n\tLD\t(HL), 0\n\tINC\tHL\n\tDEC\tBC\n"
                      "\tLD\tA, B\n\tOR\tC\n\tJR\tNZ, ");
                out_cg_lbl(lbl); out_c('\n');
            }
            break;

        case IR_CONV_FLT:
            if (!rd_u8(&a)) break;
            emit_conv_flt(a);
            break;

        case IR_FLT_FMT:
            s_rt3 |= RT3_FFMT;
            emit_call("_printf_float_on");
            break;

        case IR_CONST_F32:
            if (!rd_str(s_strbuf, sizeof(s_strbuf))) break;
            ul = parse_f32_str(s_strbuf);
            out_s("\tLD\tDE, ");
            out_hex4((unsigned int)((ul >> 16) & 0xFFFFUL));
            out_s("\n\tLD\tHL, ");
            out_hex4((unsigned int)(ul & 0xFFFFUL));
            out_c('\n');
            break;

        default:
            s_ir_err = 1;
            break;
        }
        if (s_ir_err || s_out.err) break;
    }

    czf_close(&s_in, 0);
    return !s_ir_err && !s_out.err;
}

static void emit_rt_ext_list(unsigned int bits, const char *p)
{
    unsigned int mask = 1;
    while (*p && mask) {
        if (bits & mask) {
            out_s("\t.EXTERN\t");
            while (*p && *p != ' ') {
                if (*p == ',') out_s("\n\t.EXTERN\t");
                else if (*p == '~') out_s("__cz_");
                else if (*p == '!') out_s("_print_");
                else out_c(*p);
                p++;
            }
            out_c('\n');
        } else {
            while (*p && *p != ' ') p++;
        }
        if (*p == ' ') p++;
        mask <<= 1;
    }
}

static void emit_db_stream(unsigned int n)
{
    unsigned int j;
    for (j = 0; j < n; j++) {
        unsigned char ch;
        if (!rd_u8(&ch)) return;
        if ((j & 7) == 0) {
            if (j > 0) out_c('\n');
            out_s("\tDB\t");
        } else {
            out_s(", ");
        }
        out_udec((unsigned int)ch);
    }
    if (n > 0) out_c('\n');
}

/* Pass 2: emit .EXTERN/.PUBLIC, .SECTION DATA (strings + inits), .SECTION BSS */
static int run_pass2(const char *in_path)
{
    unsigned char op;
    unsigned char in_bss = 0;

    if (!open_ir_stream(in_path)) return 0;

    emit_rt_ext_list(s_rt1,
        "~mul16 ~sdiv16 ~udiv16 ~shl16 ~asr16 ~lsr16 ~scmp ~ucmp "
        "_putchar _puts _getchar _bdos !int !uint !hex ~call_hl");
    emit_rt_ext_list(s_rt2,
        "~ladd ~lsub ~lmul ~ludiv,_CZ_LREM ~lsdiv,_CZ_LREM "
        "~lshl ~llsr ~lasr ~land,~lor,~lxor ~lucmp,~lscmp "
        "~prom_u,~prom_s ~lneg !long !ulong _inp _outp");
    emit_rt_ext_list(s_rt3,
        "_f32_add _f32_sub _f32_mul _f32_div _f32_cmp _f32_neg "
        "_f32_from_int _f32_from_uint _f32_from_long _f32_from_ulong "
        "_f32_to_int _f32_to_uint _f32_to_long _f32_to_ulong "
        "_printf_float_on");
    if (s_need_argv) out_s("\t.EXTERN\t__cz_argv\n");

    out_s("\t.SECTION\tDATA\n");

    while (rd_u8(&op) && op != IR_EOF) {
        unsigned char a, b;
        unsigned int u1, u2;
        unsigned long ul;

        if (op < 0x40 || op == IR_BUILTIN_REF) {
            if (!skip_ir_op(op)) break;
            continue;
        }
        switch (op) {
        case IR_SYM_VIS:
            if (!rd_u8(&a) || !rd_u8(&b) ||
                !rd_str(s_strbuf, sizeof(s_strbuf))) break;
            out_s(a ? "\t.PUBLIC\t" : "\t.EXTERN\t");
            out_s(b ? "_" : "_G_");
            out_s(s_strbuf);
            out_c('\n');
            break;

        case IR_STR_DEF:
            if (!rd_u16(&u1) || !rd_u16(&u2)) break;
            if (in_bss) { out_s("\t.SECTION\tDATA\n"); in_bss = 0; }
            out_s("_S"); out_udec(u1); out_s(":\n");
            if (u2 > 0) emit_db_stream(u2);
            out_s("\tDB\t0\n");
            break;

        case IR_DATA_BEGIN:
            if (!rd_str(s_strbuf, sizeof(s_strbuf))) break;
            if (in_bss) { out_s("\t.SECTION\tDATA\n"); in_bss = 0; }
            out_s("_G_"); out_s(s_strbuf); out_s(":\n");
            break;

        case IR_DATA_BYTES:
            if (!rd_u16(&u1)) break;
            emit_db_stream(u1);
            break;

        case IR_DATA_ZERO:
            if (!rd_u16(&u1)) break;
            out_s("\tDS\t"); out_udec(u1); out_c('\n');
            break;

        case IR_DATA_SYM:
            if (!rd_u8(&a) || !rd_u16(&u1) ||
                !rd_str(s_strbuf, sizeof(s_strbuf))) break;
            out_s("\tDW\t");
            if (a == IR_DSYM_STR) {
                out_s("_S"); out_udec(u1);
            } else if (a == IR_DSYM_FUNC) {
                out_c('_'); out_s(s_strbuf);
            } else {
                out_s("_G_"); out_s(s_strbuf);
                if (u1 > 0) { out_c('+'); out_udec(u1); }
            }
            out_c('\n');
            break;

        case IR_DATA_END:
            break;

        case IR_BSS_DEF:
            if (!rd_str(s_strbuf, sizeof(s_strbuf)) || !rd_u16(&u1)) break;
            if (!in_bss) { out_s("\t.SECTION\tBSS\n"); in_bss = 1; }
            out_s("_G_"); out_s(s_strbuf); out_s(":\n\tDS\t");
            out_udec(u1); out_c('\n');
            break;

        case IR_DATA_F32:
            if (!rd_u8(&a) || !rd_str(s_strbuf, sizeof(s_strbuf))) break;
            ul = parse_f32_str(s_strbuf);
            if (a && (ul & 0x7FFFFFFFUL)) ul ^= 0x80000000UL;
            emit_f32_db(ul);
            break;

        case IR_DATA_I2F:
            if (!rd_u32(&ul)) break;
            emit_f32_db(f32_bits_from_long((long)ul));
            break;

        default:
            s_ir_err = 1;
            break;
        }
        if (s_ir_err || s_out.err) break;
    }

    czf_close(&s_in, 0);
    return !s_ir_err && !s_out.err;
}

static void make_default_out(const char *in_p, char *out_p, unsigned int maxn)
{
    unsigned int i = 0, dot = 0;
    unsigned char has_dot = 0;
    while (in_p[i] && i + 5 < maxn) {
        out_p[i] = in_p[i];
        if (in_p[i] == '.') { dot = i; has_dot = 1; }
        else if (in_p[i] == '/' || in_p[i] == '\\' || in_p[i] == ':') {
            has_dot = 0;
        }
        i++;
    }
    if (has_dot) i = dot;
    cz_b_strcpy(out_p + i, ".ASM", maxn - i);
}

static int run_cg(const char *in_p, const char *out_p)
{
    s_rt1 = 0; s_rt2 = 0; s_rt3 = 0; s_need_argv = 0; s_cg_lbl = 0; s_ir_err = 0;
    if (!czf_open_w(&s_out, out_p)) {
        cz_con_puts("SEZCG: cannot create output file\n");
        return 1;
    }
    if (!run_pass1(in_p) || !run_pass2(in_p)) {
        czf_close(&s_out, 0x1A);
        if (s_out.err) cz_con_puts("SEZCG: write error (disk full?)\n");
        else cz_con_puts("SEZCG: invalid or unreadable IR file\n");
        return 1;
    }
    if (!czf_close(&s_out, 0x1A)) {
        cz_con_puts("SEZCG: write error (disk full?)\n");
        return 1;
    }
    cz_con_puts("SEZCG: OK -> ");
    cz_con_puts(out_p);
    cz_con_puts("\n");
    return 0;
}

#ifdef __CPM__

static char s_cmd_buf[130];
static char *s_av[12];

int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd_buf, s_av, 12);
    int i, rc;
    const char *in_p = 0, *out_p = 0;
    char auto_out[20];

    for (i = 0; i < ac; i++) {
        const char *a = s_av[i];
        if (a[0] == '-') continue;
        if (!in_p) in_p = a;
        else if (!out_p) out_p = a;
    }
    if (!in_p) {
        cz_con_puts("Usage: SEZCG [-Z180] [-C] FILE.IR [OUT.ASM]\n");
        czf_erase("A:$$$.SUB");
        return 1;
    }
    if (!out_p) {
        make_default_out(in_p, auto_out, sizeof(auto_out));
        out_p = auto_out;
    }
    rc = run_cg(in_p, out_p);
    if (rc != 0) czf_erase("A:$$$.SUB");
    return rc;
}

#else /* Host Linux / POSIX */

int main(int argc, char **argv)
{
    int i;
    const char *in_p = 0, *out_p = 0;
    char auto_out[160];

    for (i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (cz_b_strcmp(a, "-o") == 0 && i + 1 < argc) out_p = argv[++i];
            continue;
        }
        if (!in_p) in_p = a;
        else if (!out_p) out_p = a;
    }
    if (!in_p) {
        cz_con_puts("Usage: sezcg [-mz180] [-c] [-o out.asm] in.ir\n");
        return 1;
    }
    if (!out_p) {
        make_default_out(in_p, auto_out, sizeof(auto_out));
        out_p = auto_out;
    }
    return run_cg(in_p, out_p);
}

#endif /* __CPM__ */
