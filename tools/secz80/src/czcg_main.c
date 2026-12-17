/*
 * czcg_main.c - Pass 2 Register-Allocating Z80/Z180 Code Generator (SEZCG)
 * Dual-target: Linux host (sezcg) and native CP/M-80 (SEZCG.COM).
 *
 * Phase 4 codegen features:
 *  - Per-function IR buffering with graceful streaming fallback
 *  - Register allocation for up to 2 hot locals/params in BC (leaf) & IY
 *  - Leaf-function IX frame pointer elision
 *  - 16/32-bit __fastcall and __callee calling conventions
 *  - True 8-bit A/E/L paths, compare+branch fusion, and RHS operand folding
 *  - Strength reduction (*3,*5,*6,*7,*9,*10,*12,*128, pow2 * / % << >>)
 *  - Dense switch jump tables (>= 4 cases) and compact 8-bit CP switches
 *  - Z180 mode (-Z180): MLT, TST, and constant-port IN0/OUT0
 *  - Direct tail-call optimization (CALL + RET -> JP)
 */

#include "cz80_obj.h"
#include "cz80_far.h"
#include "cz80_ir.h"
#include "cz80_ver.h"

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
#define RT3_FMULZ       0x8000

/* Runtime extern bitmask 4 (Far-RAM + compact frame/compare helpers) */
#define RT4_FLD8        0x0001
#define RT4_FLD16       0x0002
#define RT4_FLD32       0x0004
#define RT4_FST8        0x0008
#define RT4_FST16       0x0010
#define RT4_FST32       0x0020
#define RT4_ENT_IX      0x0040
#define RT4_ENT_IXY     0x0080
#define RT4_RET_IX      0x0100
#define RT4_RET_IXY     0x0200
#define RT4_SCMP_K      0x0400
#define RT4_LDIX        0x0800
#define RT4_LDIXP       0x1000
#define RT4_LDIXA       0x2000
#define RT4_STIX        0x4000
#define RT4_LDIX8U      0x8000

/* Per-function IR buffer limits (TPA default + automatic Far-RAM spillover) */
#ifdef __CPM__
#define CG_TPA_FBUF     320U
#define CG_TPA_OPS      48U
#define CG_WIN_FBUF     320U
#define CG_WIN_OPS      48U
#else
#define CG_TPA_FBUF     32768U
#define CG_TPA_OPS      8192U
#define CG_WIN_FBUF     384U
#define CG_WIN_OPS      64U
#endif
#define CG_FAR_FBUF     32768U
#define CG_FAR_OPS      8192U
#define CG_MAX_SLOTS    20
#define CG_OP_GUARD     300U
#ifdef __CPM__
#define CG_MAX_SW       66
#else
#define CG_MAX_SW       128
#endif

typedef struct {
    int           off;
    unsigned char ty;
    unsigned char bad;
    unsigned char popped;
    unsigned char is_reg;
    unsigned char is_param;
    unsigned int  score;
} CgSlot;

static CzFile        s_in;
static CzFile        s_out;
static unsigned int  s_flags = 0;
static unsigned int  s_rt1 = 0;
static unsigned int  s_rt2 = 0;
static unsigned int  s_rt3 = 0;
static unsigned int  s_rt4 = 0;
static unsigned char s_need_ldix16 = 0;
static unsigned char s_need_argv = 0;
static unsigned char s_rt_z180 = 0;
static unsigned int  s_cg_lbl = 0;
static unsigned char s_ir_err = 0;
#ifdef __CPM__
static char          s_strbuf[96];
#else
static char          s_strbuf[128];
#endif

/* Per-function IR buffer & register allocator state */
static unsigned char  s_fbuf[CG_TPA_FBUF];
static unsigned short s_op_off[CG_TPA_OPS];
static unsigned int   s_fbuf_len = 0;
static unsigned int   s_op_cnt = 0;
static CzFarInfo      s_cg_far;
static unsigned char  s_cg_mem_policy = CZ_MEM_AUTO;
static unsigned char  s_cg_far_active = 0;
static unsigned char  s_cg_req_banks = 0;
static unsigned char  s_cg_mem_map = 0;
static unsigned int   s_fwin_base = 0;
static unsigned int   s_fwin_len = 0;
static unsigned int   s_owin_base = 0;
static unsigned int   s_owin_len = 0;
static unsigned char  s_cg_b1, s_cg_b2, s_cg_op;
static unsigned int   s_cg_w1, s_cg_w2, s_cg_pos;
static CgSlot         s_slots[CG_MAX_SLOTS];
static unsigned int   s_slot_cnt = 0;

static char          s_fn_name[32];
static unsigned char s_fn_flags = 0;
static unsigned char s_fn_np = 0;
static unsigned char s_fn_main = 0;
static unsigned char s_fn_rty = 0;
static unsigned char s_fn_pb = 0;
static unsigned int  s_fn_ret_lbl = 0;

static int           s_bc_slot = -1;
static int           s_iy_slot = -1;
static unsigned char s_use_ix = 1;
static unsigned char s_use_iy = 0;
static unsigned char s_use_bc = 0;
static unsigned char s_bc_spill = 0;
static unsigned char s_bc_live = 0;
static unsigned char s_emit_subsec = 1;
static unsigned int  s_sret_sz = 0;

/* Switch case workspace (shared across calls, never nested) */
static int           s_sw_val[CG_MAX_SW];
static unsigned int  s_sw_lbl[CG_MAX_SW];

/* Text output helpers (CRLF on __CPM__, LF on POSIX) */
static void out_c(char c) CZ_FAST
{
#ifdef __CPM__
    if (c == '\n') czf_putc(&s_out, '\r');
#endif
    czf_putc(&s_out, (unsigned char)c);
}

static void out_s(const char *s) CZ_FAST
{
    while (*s) out_c(*s++);
}

static void emit_ex_ldhl(void)   { out_s("\tEX\tDE, HL\n\tLD\tHL, "); }
static void emit_push_dehl(void) { out_s("\tPUSH\tDE\n\tPUSH\tHL\n"); }
static void emit_f32_nz(void)
{
    out_s("\tLD\tA, D\n\tAND\t7FH\n\tOR\tE\n\tOR\tH\n\tOR\tL\n");
}
static void emit_ld_h0(void)     { out_s("\tLD\tH, 0\n"); }
static void emit_ex_dehl(void)   { out_s("\tEX\tDE, HL\n"); }
static void emit_pop_de(void)    { out_s("\tPOP\tDE\n"); }
static void emit_tst_hl(void)    { out_s("\tLD\tA, H\n\tOR\tL\n"); }
static void emit_colon_nl(void)  { out_s(":\n"); }
static void emit_ldhl_p(void)    { out_s("\tLD\tHL, "); }
static void emit_comma(void)     { out_s(", "); }
static void emit_db_p(void)      { out_s("\tDB\t"); }
static void emit_ld_p(void)      { out_s("\tLD\t"); }
static void emit_ldde_p(void)    { out_s("\tLD\tDE, "); }
static void emit_sbc_de(void) { out_s("\n\tOR\tA\n\tSBC\tHL, DE\n"); }
static void emit_ld_ag(void) { out_s("\tLD\tA, (_G_"); }
static void emit_nl_la(void) { out_s("\n\tLD\tL, A\n"); }
static void emit_nl_ha(void) { out_s("\n\tLD\tH, A\n"); }
static void emit_ld_al_cp(void) { out_s("\tLD\tA, L\n\tCP\t"); }
static void emit_sbc_bc(void) { out_s("\tOR\tA\n\tSBC\tHL, BC\n"); }
static void emit_ld_hl0(void) { out_s("\tLD\tH, L\n\tLD\tL, 0\n"); }
static void emit_hl_bc(void) { out_s("\tLD\tH, B\n\tLD\tL, C\n"); }
static void emit_bc_hl(void) { out_s("\tLD\tB, H\n\tLD\tC, L\n"); }
static void emit_push_hl(void) { out_s("\tPUSH\tHL\n"); }
static void emit_nl_dechl(void) { out_s("\n\tDEC\tHL\n"); }
static void emit_add_hlhl(void) { out_s("\tADD\tHL, HL\n"); }
static void emit_hl_iy(void) { out_s("\tPUSH\tHL\n\tPOP\tIY\n"); }
static void emit_ld_g(void) { out_s("\tLD\t(_G_"); }
static void emit_hl_0(void) { out_s("\tLD\tHL, 00000H\n"); }
static void emit_sec_data(void) { out_s("\t.SECTION\tDATA\n"); }
static void emit_ld_lp(void) { out_s("\tLD\tL, "); }
static void emit_push_iy(void) { out_s("\tPUSH\tIY\n"); }
static void emit_or_de(void) { out_s("\tOR\tD\n\tOR\tE\n"); }
static void emit_ld_hlg(void) { out_s("\tLD\tHL, (_G_"); }
static void emit_ld_bcp(void) { out_s("\tLD\tBC, "); }
static void emit_inc_hl(void) { out_s("\tINC\tHL\n"); }
static void emit_ld_hlgn(void) { out_s("\tLD\tHL, _G_"); }

static void out_udec(unsigned int v) CZ_FAST
{
    char buf[8];
    unsigned int n = 0;
    if (v == 0) { out_c('0'); return; }
    while (v > 0) { buf[n++] = (char)('0' + (v % 10)); v /= 10; }
    while (n > 0) out_c(buf[--n]);
}

static void out_dec(int v) CZ_FAST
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

static void out_hex4(unsigned int v) CZ_FAST
{
    static const char hx[] = "0123456789ABCDEF";
    out_c('0');
    out_c(hx[(v >> 12) & 0x0F]);
    out_c(hx[(v >> 8) & 0x0F]);
    out_c(hx[(v >> 4) & 0x0F]);
    out_c(hx[v & 0x0F]);
    out_c('H');
}

static void out_hex2(unsigned int v) CZ_FAST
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

static void out_cg_lbl(unsigned int id) CZ_FAST
{
    out_s("_L");
    out_udec(50000U + id);
}

/* Binary IR stream reader helpers */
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

/* Far-RAM sliding-window buffer helpers (write-then-read per function) */
static void cg_buf_reset(void)
{
    s_fbuf_len = 0;
    s_op_cnt = 0;
    s_fwin_base = 0;
    s_fwin_len = 0;
    s_owin_base = 0;
    s_owin_len = 0;
}

static void cg_far_flush_one(unsigned char bnk, unsigned int *base,
                             unsigned int *len, void *buf, unsigned char esz)
{
    if (*len > 0) {
        cz_far_write(&s_cg_far, bnk, *base * (unsigned int)esz,
                     buf, *len * (unsigned int)esz);
        *base += *len;
        *len = 0;
    }
}

static void cg_far_flush_fb(void)
{
    cg_far_flush_one(0, &s_fwin_base, &s_fwin_len, s_fbuf, 1);
}

static void cg_far_flush_op(void)
{
    cg_far_flush_one(1, &s_owin_base, &s_owin_len, s_op_off, 2);
}

static void cg_far_begin_read(void)
{
    if (!s_cg_far_active) return;
    cg_far_flush_fb();
    cg_far_flush_op();
    s_fwin_base = 0xFFFFU;
    s_fwin_len = 0;
    s_owin_base = 0xFFFFU;
    s_owin_len = 0;
}

static int cg_far_activate(void)
{
    if (s_cg_far_active) return 1;
    if (s_cg_mem_policy == CZ_MEM_TPA) return 0;
    if (!s_cg_far.safe_ok || s_cg_far.max_banks < 2) return 0;
    cz_far_print_activate("SEZCG", &s_cg_far, 1, 1);
    if (s_fbuf_len > 0) {
        cz_far_write(&s_cg_far, 0, 0, s_fbuf, s_fbuf_len);
    }
    if (s_op_cnt > 0) {
        cz_far_write(&s_cg_far, 1, 0, s_op_off, s_op_cnt * 2U);
    }
    s_fwin_base = s_fbuf_len;
    s_fwin_len = 0;
    s_owin_base = s_op_cnt;
    s_owin_len = 0;
    s_cg_far_active = 1;
    return 1;
}

static unsigned char fb_u8(unsigned int pos) CZ_FAST
{
    if (!s_cg_far_active) return s_fbuf[pos];
    if (s_fwin_len == 0 || pos < s_fwin_base ||
        pos - s_fwin_base >= s_fwin_len) {
        unsigned int base = (pos >= 64U) ? (pos - 64U) : 0U;
        unsigned int n = s_fbuf_len - base;
        if (n > CG_WIN_FBUF) n = CG_WIN_FBUF;
        cz_far_read(&s_cg_far, 0, base, s_fbuf, n);
        s_fwin_base = base;
        s_fwin_len = n;
    }
    return s_fbuf[pos - s_fwin_base];
}

static unsigned int op_off(unsigned int k) CZ_FAST
{
    if (!s_cg_far_active) return (unsigned int)s_op_off[k];
    if (s_owin_len == 0 || k < s_owin_base ||
        k - s_owin_base >= s_owin_len) {
        unsigned int base = (k >= 16U) ? (k - 16U) : 0U;
        unsigned int n = s_op_cnt - base;
        if (n > CG_WIN_OPS) n = CG_WIN_OPS;
        cz_far_read(&s_cg_far, 1, base * 2U, s_op_off, n * 2U);
        s_owin_base = base;
        s_owin_len = n;
    }
    return (unsigned int)s_op_off[k - s_owin_base];
}

static void cg_decode_op(unsigned int pos) CZ_FAST
{
    s_cg_b1 = (pos + 1 < s_fbuf_len) ? fb_u8(pos + 1) : 0;
    s_cg_b2 = (pos + 2 < s_fbuf_len) ? fb_u8(pos + 2) : 0;
    s_cg_w1 = (unsigned int)s_cg_b1 | ((unsigned int)s_cg_b2 << 8);
    s_cg_w2 = (pos + 3 < s_fbuf_len)
        ? ((unsigned int)s_cg_b2 | ((unsigned int)fb_u8(pos + 3) << 8))
        : 0;
}

static unsigned char op_at(unsigned int k) CZ_FAST
{
    return fb_u8(op_off(k));
}

/* Buffer reader helpers (operate on TPA or Far-RAM sliding window) */
static unsigned int fb_u16(unsigned int pos) CZ_FAST
{
    return (unsigned int)fb_u8(pos) | ((unsigned int)fb_u8(pos + 1) << 8);
}

static unsigned long fb_u32(unsigned int pos) CZ_FAST
{
    return (unsigned long)fb_u16(pos) | ((unsigned long)fb_u16(pos + 2) << 16);
}

static void fb_str(unsigned int pos, char *dst, unsigned int maxn)
{
    unsigned int len = fb_u8(pos);
    unsigned int i;
    for (i = 0; i < len && i + 1 < maxn; i++) {
        dst[i] = (char)fb_u8(pos + 1 + i);
    }
    dst[(len < maxn) ? len : (maxn - 1)] = 0;
}

/* Scalar type predicates on IR_T_* */
static int is_t_long(unsigned char t) CZ_FAST
{
    return t == IR_T_S32 || t == IR_T_U32 || t == IR_T_F32;
}

static int is_t_char(unsigned char t) CZ_FAST
{
    return t == IR_T_S8 || t == IR_T_U8 || t == IR_T_BOOL;
}

static int is_t_unsigned(unsigned char t) CZ_FAST
{
    return t == IR_T_U8 || t == IR_T_BOOL || t == IR_T_U16 || t == IR_T_U32;
}

static int is_pow2(unsigned int v) CZ_FAST
{
    return v != 0 && (v & (v - 1)) == 0;
}

static unsigned int log2_u16(unsigned int v) CZ_FAST
{
    unsigned int n = 0;
    while (v > 1) { v >>= 1; n++; }
    return n;
}

/* Core Z80/Z180 instruction helpers */
static void emit_call(const char *fn) CZ_FAST
{
    out_s("\tCALL\t");
    out_s(fn);
    out_c('\n');
}

static void emit_cz(const char *suf) CZ_FAST
{
    out_s("\tCALL\t__cz_");
    out_s(suf);
    out_c('\n');
}

static void emit_jp(unsigned char cc, unsigned int lbl)
{
    static const char * const ccn[] = { 0, "Z", "NZ", "C", "NC" };
    out_s("\tJP\t");
    if (cc > 0 && cc <= 4) {
        out_s(ccn[cc]);
        emit_comma();
    }
    out_s("_L");
    out_udec(lbl);
    out_c('\n');
}

static void emit_ix_disp(int off) CZ_FAST
{
    out_s("(IX");
    if (off >= 0) out_c('+');
    out_dec(off);
    out_c(')');
}

static int adj_ix_off(int off) CZ_FAST
{
    if (off >= 4 && s_use_iy) return off + 2;
    if (off < 0) return off - (int)s_sret_sz;
    return off;
}

static void emit_ix_addr(int aoff) CZ_FAST
{
    if (s_use_ix && aoff != 0 && !(s_fn_flags & IR_FN_BANKED)) {
        if (aoff >= -128 && aoff <= 127) {
            s_rt4 |= RT4_LDIXA;
            emit_cz("ldixa");
            emit_db_p();
            out_hex2((unsigned int)aoff & 0xFFU);
            out_c('\n');
            return;
        }
        s_need_ldix16 = 1;
        emit_cz("ldix16");
        out_s("\tDW\t");
        out_hex4((unsigned int)aoff & 0xFFFFU);
        out_c('\n');
        return;
    }
    out_s("\tPUSH\tIX\n\tPOP\tHL\n");
    if (aoff != 0) {
        emit_ldde_p();
        out_hex4((unsigned int)aoff & 0xFFFF);
        out_s("\n\tADD\tHL, DE\n");
    }
}

static void emit_local_addr(int off) CZ_FAST
{
    emit_ix_addr(adj_ix_off(off));
}

static void emit_sign_ext_l(void)
{
    out_s("\tLD\tA, L\n\tRLCA\n\tSBC\tA, A\n\tLD\tH, A\n");
}

static void emit_add_hl_const(unsigned int delta)
{
    if (delta == 0) return;
    if (delta <= 3) {
        while (delta--) emit_inc_hl();
        return;
    }
    if (delta >= 0xFFFD) {
        unsigned int decs = (unsigned int)(0x10000UL - delta);
        while (decs--) out_s("\tDEC\tHL\n");
        return;
    }
    emit_ldde_p();
    out_hex4(delta);
    out_s("\n\tADD\tHL, DE\n");
}

static void emit_sub_hl_const(unsigned int delta)
{
    emit_add_hl_const((unsigned int)(-(int)delta) & 0xFFFFU);
}

static void emit_adj_sp(int delta)
{
    if (delta == 0 || !s_use_ix) return;
    if (delta == 2) {
        out_s(s_use_bc ? "\tPOP\tAF\n" : "\tPOP\tBC\n");
        return;
    }
    if (delta == 4) {
        out_s(s_use_bc ? "\tPOP\tAF\n\tPOP\tAF\n" : "\tPOP\tBC\n\tPOP\tBC\n");
        return;
    }
    emit_ldhl_p();
    out_hex4((unsigned int)delta & 0xFFFF);
    out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n");
}

/* Strength-reduced constant multiply HL * k (returns 1 if inlined, 0=helper) */
static int can_inline_mul_const(unsigned int k)
{
    unsigned int sh = 0;
    if (k == 0 || k == 128 || k == 256) return 1;
    if ((s_flags & IR_FLG_Z180) && k <= 255) return 1;
    while ((k & 1U) == 0) { sh++; k >>= 1; }
    if (k == 1 && sh <= 6) return 1;
    if (k <= 15 && sh <= 4) return 1;
    return 0;
}

static void emit_call_mul16(void)
{
    if (s_flags & IR_FLG_Z180) {
        s_rt_z180 |= 1; emit_cz("mul16_z180");
    } else {
        s_rt1 |= RT_MUL16; emit_cz("mul16");
    }
}

static void emit_mul_hl_const(unsigned int k)
{
    unsigned int i, sh = 0, odd = k;
    if (k == 0) { emit_hl_0(); return; }
    if (k == 1) return;
    if (k == 128) {
        out_s("\tSRL\tH\n\tRR\tL\n\tLD\tH, L\n"
              "\tLD\tA, 0\n\tRRA\n\tLD\tL, A\n");
        return;
    }
    if (k == 256) {
        emit_ld_hl0();
        return;
    }
    while ((odd & 1U) == 0) { sh++; odd >>= 1; }
    if (odd == 1 && sh <= 6) {
        for (i = 0; i < sh; i++) emit_add_hlhl();
        return;
    }
    if ((s_flags & IR_FLG_Z180) && k <= 255 &&
        !(sh == 0 && (odd == 3 || odd == 5))) {
        out_s("\tLD\tD, H\n\tLD\tE, "); out_hex2(k);
        out_s("\n\tMLT\tDE\n\tLD\tH, L\n\tLD\tL, "); out_hex2(k);
        out_s("\n\tMLT\tHL\n\tLD\tA, H\n\tADD\tA, E\n\tLD\tH, A\n");
        return;
    }
    if (odd <= 15 && sh <= 4) {
        out_s("\tLD\tD, H\n\tLD\tE, L\n");
        if (odd == 3) {
            out_s("\tADD\tHL, HL\n\tADD\tHL, DE\n");
        } else if (odd == 5) {
            out_s("\tADD\tHL, HL\n\tADD\tHL, HL\n\tADD\tHL, DE\n");
        } else if (odd == 7) {
            out_s("\tADD\tHL, HL\n\tADD\tHL, HL\n\tADD\tHL, HL\n"
                  "\tOR\tA\n\tSBC\tHL, DE\n");
        } else if (odd == 9) {
            out_s("\tADD\tHL, HL\n\tADD\tHL, HL\n\tADD\tHL, HL\n"
                  "\tADD\tHL, DE\n");
        } else if (odd == 11) {
            out_s("\tADD\tHL, HL\n\tADD\tHL, DE\n\tADD\tHL, HL\n"
                  "\tADD\tHL, HL\n\tOR\tA\n\tSBC\tHL, DE\n");
        } else if (odd == 13) {
            out_s("\tADD\tHL, HL\n\tADD\tHL, DE\n\tADD\tHL, HL\n"
                  "\tADD\tHL, HL\n\tADD\tHL, DE\n");
        } else {
            out_s("\tADD\tHL, HL\n\tADD\tHL, HL\n\tADD\tHL, HL\n"
                  "\tADD\tHL, HL\n\tOR\tA\n\tSBC\tHL, DE\n");
        }
        for (i = 0; i < sh; i++) emit_add_hlhl();
        return;
    }
    emit_ex_ldhl(); out_hex4(k); out_c('\n');
    emit_call_mul16();
}

static void emit_spill_bc(void)
{
    int aoff;
    if (!s_bc_spill || s_bc_slot < 0 || !s_bc_live) return;
    aoff = adj_ix_off(s_slots[s_bc_slot].off);
    emit_ld_p(); emit_ix_disp(aoff); out_s(", C\n\tLD\t");
    emit_ix_disp(aoff + 1); out_s(", B\n");
}

static void emit_reload_bc(void)
{
    int aoff;
    if (!s_bc_spill || s_bc_slot < 0 || !s_bc_live) return;
    aoff = adj_ix_off(s_slots[s_bc_slot].off);
    out_s("\tLD\tC, "); emit_ix_disp(aoff); out_s("\n\tLD\tB, ");
    emit_ix_disp(aoff + 1); out_c('\n');
}

static void emit_scale_hl(unsigned int sz)
{
    if (sz <= 1) return;
    if (can_inline_mul_const(sz)) {
        if (sz == 2 || sz == 4 || sz == 8 || sz == 16 || sz == 32 ||
            sz == 64 || sz == 128 || sz == 256) {
            emit_mul_hl_const(sz);
        } else {
            out_s("\tPUSH\tDE\n");
            emit_mul_hl_const(sz);
            emit_pop_de();
        }
        return;
    }
    emit_spill_bc();
    out_s("\tPUSH\tDE\n\tLD\tDE, ");
    out_hex4(sz);
    out_c('\n');
    emit_call_mul16();
    emit_pop_de();
    emit_reload_bc();
}

/* Inline constant bitmask/shift/div/mod checks (BC-safe!) */
static int can_inline_const_op(unsigned char bop, unsigned char ty,
                               unsigned int k)
{
    if (is_t_long(ty)) return 0;
    if (bop == IR_BOP_ADD || bop == IR_BOP_SUB ||
        bop == IR_BOP_AND || bop == IR_BOP_OR || bop == IR_BOP_XOR ||
        bop == IR_BOP_EQ || bop == IR_BOP_NE) return 1;
    if (bop == IR_BOP_LT || bop == IR_BOP_LE ||
        bop == IR_BOP_GT || bop == IR_BOP_GE) return 1;
    if (bop == IR_BOP_MUL) return can_inline_mul_const(k);
    if (bop == IR_BOP_SHL) return (k <= 15);
    if (bop == IR_BOP_SHR) {
        if (is_t_unsigned(ty)) return (k <= 4 || k == 7 || (k >= 8 && k <= 15));
        return (k <= 4 || k == 8);
    }
    if (bop == IR_BOP_DIV) {
        if (k == 1) return 1;
        if (is_t_unsigned(ty)) {
            return (k == 2 || k == 4 || k == 8 || k == 16 ||
                    k == 128 || k == 256);
        }
        return (k == 2 || k == 4);
    }
    if (bop == IR_BOP_MOD) {
        return is_t_unsigned(ty) && is_pow2(k);
    }
    return 0;
}

static void emit_const_shl(unsigned int k)
{
    unsigned int i;
    k &= 15U;
    if (k == 0) return;
    if (k <= 6) {
        for (i = 0; i < k; i++) emit_add_hlhl();
    } else if (k == 7) {
        emit_mul_hl_const(128);
    } else {
        emit_ld_hl0();
        for (i = 8; i < k; i++) out_s("\tSLA\tH\n");
    }
}

static void emit_const_shr(unsigned char ty, unsigned int k)
{
    unsigned int i;
    k &= 15U;
    if (k == 0) return;
    if (ty == IR_T_U8 || ty == IR_T_BOOL) {
        if (k >= 8) { emit_hl_0(); return; }
        for (i = 0; i < k; i++) out_s("\tSRL\tL\n");
        return;
    }
    if (is_t_unsigned(ty)) {
        if (k <= 4) {
            for (i = 0; i < k; i++) out_s("\tSRL\tH\n\tRR\tL\n");
        } else if (k == 7) {
            out_s("\tSLA\tL\n\tRL\tH\n\tLD\tL, H\n"
                  "\tLD\tA, 0\n\tRLA\n\tLD\tH, A\n");
        } else {
            out_s("\tLD\tL, H\n\tLD\tH, 0\n");
            for (i = 8; i < k; i++) out_s("\tSRL\tL\n");
        }
    } else {
        if (k <= 4) {
            for (i = 0; i < k; i++) out_s("\tSRA\tH\n\tRR\tL\n");
        } else {
            out_s("\tLD\tL, H\n");
            emit_sign_ext_l();
        }
    }
}

static void emit_const_bit(unsigned char bop, unsigned int k)
{
    unsigned int lo = k & 0xFFU;
    unsigned int hi = (k >> 8) & 0xFFU;
    if (bop == IR_BOP_AND) {
        if (lo == 0) out_s("\tLD\tL, 0\n");
        else if (lo != 0xFFU) {
            out_s("\tLD\tA, L\n\tAND\t"); out_hex2(lo); emit_nl_la();
        }
        if (hi == 0) emit_ld_h0();
        else if (hi != 0xFFU) {
            out_s("\tLD\tA, H\n\tAND\t"); out_hex2(hi); emit_nl_ha();
        }
    } else if (bop == IR_BOP_OR) {
        if (lo == 0xFFU) out_s("\tLD\tL, 0FFH\n");
        else if (lo != 0) {
            out_s("\tLD\tA, L\n\tOR\t"); out_hex2(lo); emit_nl_la();
        }
        if (hi == 0xFFU) out_s("\tLD\tH, 0FFH\n");
        else if (hi != 0) {
            out_s("\tLD\tA, H\n\tOR\t"); out_hex2(hi); emit_nl_ha();
        }
    } else {
        if (lo != 0) {
            out_s("\tLD\tA, L\n\tXOR\t"); out_hex2(lo); emit_nl_la();
        }
        if (hi != 0) {
            out_s("\tLD\tA, H\n\tXOR\t"); out_hex2(hi); emit_nl_ha();
        }
    }
}

static void emit_ind_load(unsigned char ty)
{
    if (is_t_long(ty)) {
        out_s("\tLD\tC, (HL)\n\tINC\tHL\n\tLD\tB, (HL)\n\tINC\tHL\n"
              "\tLD\tE, (HL)\n\tINC\tHL\n\tLD\tD, (HL)\n"
              "\tLD\tH, B\n\tLD\tL, C\n");
    } else if (is_t_char(ty)) {
        out_s("\tLD\tL, (HL)\n");
        if (is_t_unsigned(ty)) emit_ld_h0();
        else emit_sign_ext_l();
    } else {
        out_s("\tLD\tE, (HL)\n\tINC\tHL\n\tLD\tD, (HL)\n\tEX\tDE, HL\n");
    }
}

static void emit_clean_stack(unsigned int bytes, unsigned char rty)
{
    unsigned int i;
    if (bytes == 0) return;
    if (bytes <= 12) {
        for (i = 0; i + 1 < bytes; i += 2) out_s("\tPOP\tBC\n");
        if (bytes & 1) out_s("\tINC\tSP\n");
        return;
    }
    if (is_t_long(rty)) {
        out_s("\tLD\tB, H\n\tLD\tC, L\n\tLD\tHL, ");
        out_udec(bytes);
        out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n\tLD\tH, B\n\tLD\tL, C\n");
    } else {
        emit_ex_ldhl();
        out_udec(bytes);
        out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n\tEX\tDE, HL\n");
    }
}

static void emit_bit16(const char *op, int pop_de, unsigned char ty)
{
    if (pop_de) emit_pop_de();
    out_s("\tLD\tA, L\n\t"); out_s(op); out_s("\tE\n\tLD\tL, A\n");
    if (ty == IR_T_U8 || ty == IR_T_BOOL) {
        emit_ld_h0();
    } else if (ty == IR_T_S8) {
        emit_sign_ext_l();
    } else {
        out_s("\tLD\tA, H\n\t"); out_s(op); out_s("\tD\n\tLD\tH, A\n");
    }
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
        emit_nl_la();
    }
    if ((smask >> 8) == 0xFFU) {
        out_s("\tLD\tH, 0FFH\n");
    } else if (smask >> 8) {
        out_s("\tLD\tA, H\n\tOR\t");
        out_hex2((smask >> 8) & 0xFFU);
        emit_nl_ha();
    }
    out_cg_lbl(lbl);
    emit_colon_nl();
}

static void emit_bf_mask_hl(unsigned int bwid)
{
    unsigned int mask;
    if (bwid >= 16 || bwid == 0) return;
    mask = (1U << bwid) - 1U;
    if ((mask & 0xFFU) != 0xFFU) {
        out_s("\tLD\tA, L\n\tAND\t");
        out_hex2(mask & 0xFFU);
        emit_nl_la();
    }
    if (((mask >> 8) & 0xFFU) == 0) {
        emit_ld_h0();
    } else if (((mask >> 8) & 0xFFU) != 0xFFU) {
        out_s("\tLD\tA, H\n\tAND\t");
        out_hex2((mask >> 8) & 0xFFU);
        emit_nl_ha();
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
            emit_ex_ldhl();
            out_hex4(boff);
            out_c('\n');
            s_rt1 |= RT_LSR16;
            emit_cz("lsr16");
        }
    } else if (boff > 0 && boff <= 3) {
        for (i = 0; i < boff; i++) out_s("\tSRL\tH\n\tRR\tL\n");
    } else if (boff > 3) {
        emit_ex_ldhl();
        out_hex4(boff);
        out_c('\n');
        s_rt1 |= RT_LSR16;
        emit_cz("lsr16");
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
        emit_ld_hl0();
        for (i = 0; i < rem; i++) out_s("\tSLA\tH\n");
    } else if (boff > 0 && boff <= 3) {
        for (i = 0; i < boff; i++) emit_add_hlhl();
    } else if (boff > 3) {
        emit_ex_ldhl();
        out_hex4(boff);
        out_c('\n');
        s_rt1 |= RT_SHL16;
        emit_cz("shl16");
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

/* Emit boolean materialization (0/1 in HL) from CY (LHS<RHS) & Z (LHS==RHS) */
static void emit_rel_flags(unsigned char bop)
{
    unsigned int l_true = next_cg_lbl();
    unsigned int l_done = next_cg_lbl();

    if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
        out_s("\tLD\tHL, 1\n\tJP\t");
        out_s(bop == IR_BOP_EQ ? "Z, " : "NZ, ");
        out_cg_lbl(l_done);
        emit_nl_dechl();
        out_cg_lbl(l_done); emit_colon_nl();
        return;
    }
    if (bop == IR_BOP_LT || bop == IR_BOP_GE) {
        out_s("\tLD\tHL, 1\n\tJP\t");
        out_s(bop == IR_BOP_LT ? "C, " : "NC, ");
        out_cg_lbl(l_done);
        emit_nl_dechl();
        out_cg_lbl(l_done); emit_colon_nl();
        return;
    }
    if (bop == IR_BOP_LE) {
        out_s("\tLD\tHL, 1\n\tJP\tC, "); out_cg_lbl(l_done);
        out_s("\n\tJP\tZ, "); out_cg_lbl(l_done);
        emit_nl_dechl();
        out_cg_lbl(l_done); emit_colon_nl();
    } else {
        out_s("\tLD\tHL, 0\n\tJP\tC, "); out_cg_lbl(l_done);
        out_s("\n\tJP\tZ, "); out_cg_lbl(l_done);
        out_s("\n\tINC\tHL\n");
        out_cg_lbl(l_done); emit_colon_nl();
        (void)l_true;
    }
}

/* Direct branch from CY (LHS<RHS) & Z (LHS==RHS) for fused cmp + test + jp */
static void emit_rel_branch(unsigned char bop, unsigned char cc,
                            unsigned int lbl)
{
    int want_true = (cc == IR_CC_NZ);
    if (!want_true) {
        if (bop == IR_BOP_EQ) bop = IR_BOP_NE;
        else if (bop == IR_BOP_NE) bop = IR_BOP_EQ;
        else if (bop == IR_BOP_LT) bop = IR_BOP_GE;
        else if (bop == IR_BOP_GE) bop = IR_BOP_LT;
        else if (bop == IR_BOP_LE) bop = IR_BOP_GT;
        else if (bop == IR_BOP_GT) bop = IR_BOP_LE;
    }
    if (bop == IR_BOP_EQ)      emit_jp(IR_CC_Z, lbl);
    else if (bop == IR_BOP_NE) emit_jp(IR_CC_NZ, lbl);
    else if (bop == IR_BOP_LT) emit_jp(IR_CC_C, lbl);
    else if (bop == IR_BOP_GE) emit_jp(IR_CC_NC, lbl);
    else if (bop == IR_BOP_LE) {
        emit_jp(IR_CC_C, lbl);
        emit_jp(IR_CC_Z, lbl);
    } else {
        unsigned int sk = next_cg_lbl();
        out_s("\tJR\tC, "); out_cg_lbl(sk); out_c('\n');
        emit_jp(IR_CC_NZ, lbl);
        out_cg_lbl(sk); emit_colon_nl();
    }
}

static void emit_f32_bin(const char *fn, unsigned char rty)
{
    emit_push_dehl();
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
            emit_push_dehl();
            emit_call(fns[kind]);
            emit_clean_stack(4, IR_T_F32);
        } else {
            emit_push_hl();
            emit_call(fns[kind]);
            emit_clean_stack(2, IR_T_F32);
        }
    } else if (kind < 8) {
        s_rt3 |= rts[kind];
        emit_push_dehl();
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

/* Emit compare flags for DE (LHS) vs HL (RHS): CY=(LHS<RHS), Z=(LHS==RHS) */
static void emit_cmp_de_hl(unsigned char ty)
{
    if (ty == IR_T_U8 || ty == IR_T_BOOL) {
        out_s("\tLD\tA, E\n\tCP\tL\n");
    } else if (ty == IR_T_S8) {
        out_s("\tLD\tA, E\n\tXOR\t80H\n\tLD\tD, A\n"
              "\tLD\tA, L\n\tXOR\t80H\n\tLD\tE, A\n\tLD\tA, D\n\tCP\tE\n");
    } else if (is_t_unsigned(ty)) {
        out_s("\tEX\tDE, HL\n\tOR\tA\n\tSBC\tHL, DE\n");
    } else if (s_use_bc) {
        out_s("\tLD\tA, D\n\tXOR\t80H\n\tLD\tD, A\n"
              "\tLD\tA, H\n\tXOR\t80H\n\tLD\tH, A\n"
              "\tEX\tDE, HL\n\tOR\tA\n\tSBC\tHL, DE\n");
    } else {
        s_rt1 |= RT_SCMP;
        emit_cz("scmp");
    }
}

/* Core binary op emitter (pop_de=1 pops LHS into DE; 0 means LHS already DE) */
static void emit_binop_ex(unsigned char bop, unsigned char ty, int pop_de,
                          int fused_jp, unsigned char jp_cc,
                          unsigned int jp_lbl)
{
    if (ty == IR_T_F32) {
        if (bop == IR_BOP_ADD) {
            s_rt3 |= RT3_FADD; emit_f32_bin("_f32_add", IR_T_F32);
        } else if (bop == IR_BOP_SUB) {
            s_rt3 |= RT3_FSUB; emit_f32_bin("_f32_sub", IR_T_F32);
        } else if (bop == IR_BOP_MUL) {
            if (s_flags & IR_FLG_Z180) {
                s_rt3 |= RT3_FMULZ; emit_f32_bin("_f32_mul_z180", IR_T_F32);
            } else {
                s_rt3 |= RT3_FMUL; emit_f32_bin("_f32_mul", IR_T_F32);
            }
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
            emit_nl_dechl();
            out_cg_lbl(lbl);
            emit_colon_nl();
        }
        return;
    }
    if (is_t_long(ty)) {
        emit_spill_bc();
        if (bop == IR_BOP_ADD) { s_rt2 |= RT2_LADD; emit_cz("ladd"); }
        else if (bop == IR_BOP_SUB) {
            s_rt2 |= RT2_LSUB; emit_cz("lsub");
        } else if (bop == IR_BOP_MUL) {
            if (s_flags & IR_FLG_Z180) {
                s_rt_z180 |= 2; emit_cz("lmul_z180");
            } else {
                s_rt2 |= RT2_LMUL; emit_cz("lmul");
            }
        } else if (bop == IR_BOP_DIV || bop == IR_BOP_MOD) {
            if (is_t_unsigned(ty)) {
                s_rt2 |= RT2_LUDIV; emit_cz("ludiv");
            } else {
                s_rt2 |= RT2_LSDIV; emit_cz("lsdiv");
            }
            if (bop == IR_BOP_MOD) {
                out_s("\tLD\tHL, (_CZ_LREM)\n\tLD\tDE, (_CZ_LREM+2)\n");
            }
        } else if (bop == IR_BOP_SHL) {
            s_rt2 |= RT2_LSHL; emit_cz("lshl");
        } else if (bop == IR_BOP_SHR) {
            if (is_t_unsigned(ty)) {
                s_rt2 |= RT2_LLSR; emit_cz("llsr");
            } else {
                s_rt2 |= RT2_LASR; emit_cz("lasr");
            }
        } else if (bop == IR_BOP_AND) {
            s_rt2 |= RT2_LBIT; emit_cz("land");
        } else if (bop == IR_BOP_OR) {
            s_rt2 |= RT2_LBIT; emit_cz("lor");
        } else if (bop == IR_BOP_XOR) {
            s_rt2 |= RT2_LBIT; emit_cz("lxor");
        } else if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
            s_rt2 |= RT2_LCMP;
            emit_cz("lucmp");
            emit_reload_bc();
            if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
            else emit_rel_flags(bop);
            return;
        } else {
            s_rt2 |= RT2_LCMP;
            emit_call(is_t_unsigned(ty) ? "__cz_lucmp" : "__cz_lscmp");
            emit_reload_bc();
            if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
            else emit_rel_flags(bop);
            return;
        }
        emit_reload_bc();
        return;
    }

    if (bop == IR_BOP_AND) { emit_bit16("AND", pop_de, ty); return; }
    if (bop == IR_BOP_OR)  { emit_bit16("OR", pop_de, ty);  return; }
    if (bop == IR_BOP_XOR) { emit_bit16("XOR", pop_de, ty); return; }

    if (pop_de) emit_pop_de();

    if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
        if (ty == IR_T_U8 || ty == IR_T_S8 || ty == IR_T_BOOL) {
            out_s("\tLD\tA, E\n\tCP\tL\n");
        } else {
            out_s("\tOR\tA\n\tSBC\tHL, DE\n");
        }
        if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
        else emit_rel_flags(bop);
        return;
    }

    if (bop == IR_BOP_ADD) {
        out_s("\tADD\tHL, DE\n");
    } else if (bop == IR_BOP_SUB) {
        out_s("\tEX\tDE, HL\n\tOR\tA\n\tSBC\tHL, DE\n");
    } else if (bop == IR_BOP_MUL) {
        emit_spill_bc();
        emit_call_mul16();
        emit_reload_bc();
    } else if (bop == IR_BOP_DIV || bop == IR_BOP_MOD) {
        emit_spill_bc();
        if (is_t_unsigned(ty)) {
            s_rt1 |= RT_UDIV16; emit_cz("udiv16");
        } else {
            s_rt1 |= RT_SDIV16; emit_cz("sdiv16");
        }
        if (bop == IR_BOP_MOD) emit_ex_dehl();
        emit_reload_bc();
    } else if (bop == IR_BOP_SHL) {
        emit_spill_bc();
        s_rt1 |= RT_SHL16; emit_cz("shl16");
        emit_reload_bc();
    } else if (bop == IR_BOP_SHR) {
        emit_spill_bc();
        if (is_t_unsigned(ty)) {
            s_rt1 |= RT_LSR16; emit_cz("lsr16");
        } else {
            s_rt1 |= RT_ASR16; emit_cz("asr16");
        }
        emit_reload_bc();
    } else {
        /* Unsigned LE/GT: HL - DE gives CY=(LHS>RHS), NC=(LHS<=RHS)! */
        if (!is_t_char(ty) && is_t_unsigned(ty) &&
            (bop == IR_BOP_LE || bop == IR_BOP_GT) && fused_jp) {
            int want_gt = (bop == IR_BOP_GT) ? (jp_cc == IR_CC_NZ)
                                             : (jp_cc == IR_CC_Z);
            out_s("\tOR\tA\n\tSBC\tHL, DE\n");
            emit_jp(want_gt ? IR_CC_C : IR_CC_NC, jp_lbl);
            return;
        }
        emit_cmp_de_hl(ty);
        if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
        else emit_rel_flags(bop);
    }
}

/* Folded LHS (in HL) op CONST16(k) emitter (+ optional fused branch) */
static void emit_binop_const(unsigned char bop, unsigned char ty,
                             unsigned int k, int lhs_u8, int lhs_s8,
                             int fused_jp, unsigned char jp_cc,
                             unsigned int jp_lbl)
{
    if (bop == IR_BOP_ADD) { emit_add_hl_const(k); return; }
    if (bop == IR_BOP_SUB) { emit_sub_hl_const(k); return; }
    if (bop == IR_BOP_AND && fused_jp && k <= 255) {
        out_s("\tLD\tA, L\n");
        if (s_flags & IR_FLG_Z180) {
            out_s("\tTST\t"); out_hex2(k); out_c('\n');
        } else {
            out_s("\tAND\t"); out_hex2(k); out_c('\n');
        }
        emit_jp(jp_cc, jp_lbl);
        return;
    }
    if (bop == IR_BOP_AND || bop == IR_BOP_OR || bop == IR_BOP_XOR) {
        emit_const_bit(bop, k);
        return;
    }
    if (bop == IR_BOP_MUL) { emit_mul_hl_const(k); return; }
    if (bop == IR_BOP_SHL) { emit_const_shl(k); return; }
    if (bop == IR_BOP_SHR) { emit_const_shr(ty, k); return; }
    if (bop == IR_BOP_DIV) {
        if (k == 1) return;
        if (is_t_unsigned(ty)) {
            emit_const_shr(IR_T_U16, log2_u16(k));
        } else {
            unsigned int lp = next_cg_lbl();
            out_s("\tBIT\t7, H\n\tJR\tZ, "); out_cg_lbl(lp); out_c('\n');
            if (k == 2) emit_inc_hl();
            else out_s("\tLD\tDE, 00003H\n\tADD\tHL, DE\n");
            out_cg_lbl(lp); emit_colon_nl();
            emit_const_shr(IR_T_S16, log2_u16(k));
        }
        return;
    }
    if (bop == IR_BOP_MOD) {
        if (k == 1) emit_hl_0();
        else emit_const_bit(IR_BOP_AND, k - 1);
        return;
    }
    if ((bop == IR_BOP_EQ || bop == IR_BOP_NE) && k == 0) {
        if (lhs_u8 || lhs_s8 || ty == IR_T_U8 || ty == IR_T_S8 ||
            ty == IR_T_BOOL) {
            out_s("\tLD\tA, L\n\tOR\tA\n");
        } else {
            emit_tst_hl();
        }
        if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
        else emit_rel_flags(bop);
        return;
    }
    /* Fast signed 8-bit compare against [-128..127] */
    if ((lhs_s8 || ty == IR_T_S8) && (k <= 127 || k >= 0xFF80U)) {
        if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
            emit_ld_al_cp(); out_hex2(k & 0xFFU); out_c('\n');
            if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
            else emit_rel_flags(bop);
            return;
        }
        if (!is_t_unsigned(ty)) {
            if (k == 0 && (bop == IR_BOP_LT || bop == IR_BOP_GE) && fused_jp) {
                int want_lt = (bop == IR_BOP_LT) ? (jp_cc == IR_CC_NZ)
                                                 : (jp_cc == IR_CC_Z);
                out_s("\tBIT\t7, L\n");
                emit_jp(want_lt ? IR_CC_NZ : IR_CC_Z, jp_lbl);
                return;
            }
            out_s("\tLD\tA, L\n\tXOR\t80H\n\tCP\t");
            if ((bop == IR_BOP_LE || bop == IR_BOP_GT) && k != 127) {
                out_hex2(((k + 1U) & 0xFFU) ^ 0x80U);
                bop = (bop == IR_BOP_LE) ? IR_BOP_LT : IR_BOP_GE;
            } else {
                out_hex2((k & 0xFFU) ^ 0x80U);
            }
            out_c('\n');
            if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
            else emit_rel_flags(bop);
            return;
        }
    }
    /* Fast unsigned 8-bit constant compare (0 <= k <= 255) */
    if ((ty == IR_T_U8 || ty == IR_T_BOOL || lhs_u8) && k <= 255) {
        if ((bop == IR_BOP_LE || bop == IR_BOP_GT) && k < 255) {
            emit_ld_al_cp(); out_hex2(k + 1); out_c('\n');
            bop = (bop == IR_BOP_LE) ? IR_BOP_LT : IR_BOP_GE;
        } else {
            emit_ld_al_cp(); out_hex2(k); out_c('\n');
        }
        if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
        else emit_rel_flags(bop);
        return;
    }
    if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
        if (k == 1) {
            out_s("\tDEC\tHL\n\tLD\tA, H\n\tOR\tL\n");
        } else if (k >= 2 && k <= 255) {
            out_s("\tLD\tA, L\n\tSUB\t"); out_hex2(k);
            out_s("\n\tOR\tH\n");
        } else if (k == 0xFFFFU || k == 0xFFFEU) {
            emit_inc_hl();
            if (k == 0xFFFEU) emit_inc_hl();
            emit_tst_hl();
        } else {
            emit_ldde_p(); out_hex4(k);
            emit_sbc_de();
        }
        if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
        else emit_rel_flags(bop);
        return;
    }
    if (is_t_unsigned(ty)) {
        if ((bop == IR_BOP_LE || bop == IR_BOP_GT) && k != 0xFFFFU) {
            k++;
            bop = (bop == IR_BOP_LE) ? IR_BOP_LT : IR_BOP_GE;
        }
        if ((bop == IR_BOP_LE || bop == IR_BOP_GT) && fused_jp) {
            int want_gt = (bop == IR_BOP_GT) ? (jp_cc == IR_CC_NZ)
                                             : (jp_cc == IR_CC_Z);
            emit_ex_ldhl(); out_hex4(k);
            emit_sbc_de();
            emit_jp(want_gt ? IR_CC_C : IR_CC_NC, jp_lbl);
            return;
        }
        emit_ldde_p(); out_hex4(k);
        emit_sbc_de();
        if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
        else emit_rel_flags(bop);
        return;
    }
    /* Fold signed <= k / > k (k != 32767) to single-branch < / >= (k + 1) */
    if ((bop == IR_BOP_LE || bop == IR_BOP_GT) && k != 0x7FFFU) {
        k = (k + 1U) & 0xFFFFU;
        bop = (bop == IR_BOP_LE) ? IR_BOP_LT : IR_BOP_GE;
    }
    /* Fast signed < 0 / >= 0 via BIT 7, H (also handles <= -1 and > -1) */
    if (k == 0 && (bop == IR_BOP_LT || bop == IR_BOP_GE) && fused_jp) {
        int want_lt = (bop == IR_BOP_LT) ? (jp_cc == IR_CC_NZ)
                                         : (jp_cc == IR_CC_Z);
        out_s("\tBIT\t7, H\n");
        emit_jp(want_lt ? IR_CC_NZ : IR_CC_Z, jp_lbl);
        return;
    }
    /* Signed 16-bit constant compare via compact BC-preserving helper */
    emit_ldde_p(); out_hex4(k ^ 0x8000U); out_c('\n');
    if (s_fn_flags & IR_FN_BANKED) {
        out_s("\tLD\tA, H\n\tXOR\t080H\n\tLD\tH, A\n"
              "\tOR\tA\n\tSBC\tHL, DE\n");
    } else {
        s_rt4 |= RT4_SCMP_K;
        emit_cz("scmp_k");
    }
    if (fused_jp) emit_rel_branch(bop, jp_cc, jp_lbl);
    else emit_rel_flags(bop);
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
    emit_db_p();
    out_udec((unsigned int)(bits & 0xFFUL)); emit_comma();
    out_udec((unsigned int)((bits >> 8) & 0xFFUL)); emit_comma();
    out_udec((unsigned int)((bits >> 16) & 0xFFUL)); emit_comma();
    out_udec((unsigned int)((bits >> 24) & 0xFFUL)); out_c('\n');
}

/* Register-slot lookup helpers */
static int find_or_add_slot(int off, unsigned char ty)
{
    unsigned int i;
    int found = -1;
    int sz1 = is_t_char(ty) ? 1 : (is_t_long(ty) ? 4 : 2);
    unsigned char ov = 0;
    CgSlot *sl = s_slots;
    for (i = 0; i < s_slot_cnt; i++, sl++) {
        if (sl->off == off) {
            found = (int)i;
            if (sl->ty != ty) sl->bad = 1;
            else return found;
        } else {
            int sz2 = is_t_char(sl->ty) ? 1
                      : (is_t_long(sl->ty) ? 4 : 2);
            if (off < sl->off + sz2 && sl->off < off + sz1) {
                sl->bad = 1;
                ov = 1;
            }
        }
    }
    if (found >= 0) {
        if (ov) s_slots[found].bad = 1;
        return found;
    }
    if (s_slot_cnt >= CG_MAX_SLOTS) return -1;
    i = s_slot_cnt++;
    sl = &s_slots[i];
    sl->off = off;
    sl->ty = ty;
    sl->bad = (is_t_long(ty) || ov) ? 1 : 0;
    sl->popped = 0;
    sl->is_reg = 0;
    sl->is_param = (off >= 4 ||
                    ((s_fn_flags & IR_FN_FASTCALL) &&
                     s_fn_np == 1 && off == -2)) ? 1 : 0;
    sl->score = 0;
    return (int)i;
}

static int off_reg_kind(int off) CZ_FAST
{
    if (s_bc_slot >= 0 && s_slots[s_bc_slot].off == off) return 1;
    if (s_iy_slot >= 0 && s_slots[s_iy_slot].off == off) return 2;
    return 0;
}

static int is_cold_slot(int off) CZ_FAST
{
    unsigned int i;
    for (i = 0; i < s_slot_cnt; i++) {
        if (s_slots[i].off == off) return s_slots[i].score < 80;
    }
    return 1;
}

/* Emit load/store for local slot (register BC, register IY, or IX+d) */
static void emit_load_loc(unsigned char ty, int off)
{
    int rk = off_reg_kind(off);
    int aoff;
    if (rk == 1) {
        emit_hl_bc();
        return;
    }
    if (rk == 2) {
        out_s("\tPUSH\tIY\n\tPOP\tHL\n");
        return;
    }
    aoff = adj_ix_off(off);
    if (is_t_long(ty)) {
        if (aoff >= -124 && aoff <= 123) {
            emit_ld_lp(); emit_ix_disp(aoff);
            out_s("\n\tLD\tH, "); emit_ix_disp(aoff + 1);
            out_s("\n\tLD\tE, "); emit_ix_disp(aoff + 2);
            out_s("\n\tLD\tD, "); emit_ix_disp(aoff + 3);
            out_c('\n');
        } else {
            emit_local_addr(off);
            emit_ind_load(ty);
        }
    } else if (aoff >= -126 && aoff <= 125) {
        if (s_use_ix && is_cold_slot(off) && !(s_fn_flags & IR_FN_BANKED)) {
            if (!is_t_char(ty)) {
                s_rt4 |= RT4_LDIX;
                emit_cz("ldix");
                emit_db_p(); out_hex2((unsigned int)aoff & 0xFFU);
                out_c('\n');
                return;
            }
            if (is_t_unsigned(ty)) {
                s_rt4 |= RT4_LDIX8U;
                emit_cz("ldix8u");
                emit_db_p(); out_hex2((unsigned int)aoff & 0xFFU);
                out_c('\n');
                return;
            }
        }
        emit_ld_lp(); emit_ix_disp(aoff); out_c('\n');
        if (is_t_char(ty)) {
            if (is_t_unsigned(ty)) emit_ld_h0();
            else emit_sign_ext_l();
        } else {
            out_s("\tLD\tH, "); emit_ix_disp(aoff + 1); out_c('\n');
        }
    } else {
        emit_local_addr(off);
        emit_ind_load(ty);
    }
}

static void emit_store_loc(unsigned char ty, int off)
{
    int rk = off_reg_kind(off);
    int aoff;
    if (rk == 1) {
        if (ty == IR_T_U8 || ty == IR_T_BOOL) {
            out_s("\tLD\tB, 0\n\tLD\tC, L\n");
        } else {
            if (ty == IR_T_S8) emit_sign_ext_l();
            emit_bc_hl();
        }
        return;
    }
    if (rk == 2) {
        if (ty == IR_T_U8 || ty == IR_T_BOOL) emit_ld_h0();
        else if (ty == IR_T_S8) emit_sign_ext_l();
        emit_hl_iy();
        return;
    }
    aoff = adj_ix_off(off);
    if (is_t_long(ty)) {
        if (aoff >= -124 && aoff <= 123) {
            emit_ld_p(); emit_ix_disp(aoff);
            out_s(", L\n\tLD\t"); emit_ix_disp(aoff + 1);
            out_s(", H\n\tLD\t"); emit_ix_disp(aoff + 2);
            out_s(", E\n\tLD\t"); emit_ix_disp(aoff + 3);
            out_s(", D\n");
        } else {
            emit_push_dehl();
            emit_local_addr(off);
            out_s("\tPOP\tBC\n\tLD\t(HL), C\n\tINC\tHL\n"
                  "\tLD\t(HL), B\n\tINC\tHL\n\tPOP\tDE\n"
                  "\tLD\t(HL), E\n\tINC\tHL\n\tLD\t(HL), D\n"
                  "\tLD\tH, B\n\tLD\tL, C\n");
        }
    } else if (aoff >= -126 && aoff <= 125) {
        if (!is_t_char(ty) && s_use_ix && is_cold_slot(off) &&
            !(s_fn_flags & IR_FN_BANKED)) {
            s_rt4 |= RT4_STIX;
            emit_cz("stix");
            emit_db_p(); out_hex2((unsigned int)aoff & 0xFFU);
            out_c('\n');
        } else {
            emit_ld_p(); emit_ix_disp(aoff); out_s(", L\n");
            if (!is_t_char(ty)) {
                emit_ld_p(); emit_ix_disp(aoff + 1); out_s(", H\n");
            }
        }
    } else {
        emit_push_hl();
        emit_local_addr(off);
        out_s("\tEX\tDE, HL\n\tPOP\tHL\n\tLD\tA, L\n\tLD\t(DE), A\n");
        if (!is_t_char(ty)) {
            out_s("\tINC\tDE\n\tLD\tA, H\n\tLD\t(DE), A\n");
        }
    }
}

/* Emit function prologue and epilogue */
static void emit_load_reg_param(int slot_idx, int reg_kind)
{
    int off = s_slots[slot_idx].off;
    unsigned char ty = s_slots[slot_idx].ty;
    int is_fc1 = ((s_fn_flags & IR_FN_FASTCALL) && s_fn_np == 1 && off == -2);

    if (is_fc1) {
        if (reg_kind == 1) {
            if (ty == IR_T_U8 || ty == IR_T_BOOL) {
                out_s("\tLD\tB, 0\n\tLD\tC, L\n");
            } else {
                if (ty == IR_T_S8) emit_sign_ext_l();
                emit_bc_hl();
            }
        } else {
            if (ty == IR_T_U8 || ty == IR_T_BOOL) emit_ld_h0();
            else if (ty == IR_T_S8) emit_sign_ext_l();
            emit_hl_iy();
        }
        return;
    }

    if (s_use_ix) {
        int aoff = adj_ix_off(off);
        if (reg_kind == 1) {
            out_s("\tLD\tC, "); emit_ix_disp(aoff); out_c('\n');
            if (ty == IR_T_U8 || ty == IR_T_BOOL) {
                out_s("\tLD\tB, 0\n");
            } else if (ty == IR_T_S8) {
                out_s("\tLD\tA, C\n\tRLCA\n\tSBC\tA, A\n\tLD\tB, A\n");
            } else {
                out_s("\tLD\tB, "); emit_ix_disp(aoff + 1); out_c('\n');
            }
        } else {
            emit_ld_lp(); emit_ix_disp(aoff); out_c('\n');
            if (ty == IR_T_U8 || ty == IR_T_BOOL) emit_ld_h0();
            else if (ty == IR_T_S8) emit_sign_ext_l();
            else { out_s("\tLD\tH, "); emit_ix_disp(aoff + 1); out_c('\n'); }
            emit_hl_iy();
        }
    } else {
        int sp_off = s_use_iy ? off : (off - 2);
        emit_ldhl_p(); out_hex4((unsigned int)sp_off);
        out_s("\n\tADD\tHL, SP\n");
        if (reg_kind == 1) {
            out_s("\tLD\tC, (HL)\n");
            if (ty == IR_T_U8 || ty == IR_T_BOOL) {
                out_s("\tLD\tB, 0\n");
            } else if (ty == IR_T_S8) {
                out_s("\tLD\tA, C\n\tRLCA\n\tSBC\tA, A\n\tLD\tB, A\n");
            } else {
                out_s("\tINC\tHL\n\tLD\tB, (HL)\n");
            }
        } else {
            out_s("\tLD\tE, (HL)\n");
            if (ty == IR_T_U8 || ty == IR_T_BOOL) {
                out_s("\tLD\tD, 0\n");
            } else if (ty == IR_T_S8) {
                out_s("\tLD\tA, E\n\tRLCA\n\tSBC\tA, A\n\tLD\tD, A\n");
            } else {
                out_s("\tINC\tHL\n\tLD\tD, (HL)\n");
            }
            out_s("\tPUSH\tDE\n\tPOP\tIY\n");
        }
    }
}

static void emit_func_prologue(void)
{
    if (s_emit_subsec) {
        out_s((s_fn_flags & IR_FN_BANKED) ? "\t.SECTION\tBANK._"
                                          : "\t.SECTION\tCODE._");
        out_s(s_fn_name);
        out_c('\n');
    }
    out_c('_'); out_s(s_fn_name); emit_colon_nl();
    if (s_fn_flags & IR_FN_NAKED) return;

    if (s_fn_flags & IR_FN_BANKED) {
        if (s_use_iy) emit_push_iy();
        if (s_use_ix) out_s("\tPUSH\tIX\n\tLD\tIX, 0\n\tADD\tIX, SP\n");
    } else if (s_use_ix && s_use_iy) {
        s_rt4 |= RT4_ENT_IXY;
        emit_cz("ent_ixy");
    } else if (s_use_ix) {
        s_rt4 |= RT4_ENT_IX;
        emit_cz("ent_ix");
    } else if (s_use_iy) {
        emit_push_iy();
    }

    if (s_sret_sz > 0) {
        if (s_fn_flags & (IR_FN_FASTCALL | IR_FN_VARARG)) {
            emit_bc_hl();
        }
        emit_ldhl_p();
        out_hex4((unsigned int)(-(int)s_sret_sz) & 0xFFFFU);
        out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n");
        if (s_fn_flags & (IR_FN_FASTCALL | IR_FN_VARARG)) {
            emit_hl_bc();
        }
    }

    if (s_fn_flags & IR_FN_VARARG) {
        unsigned int fb = (unsigned int)s_fn_np;
        out_s("\tEX\tDE, HL\n\tPUSH\tIX\n\tPOP\tHL\n"
              "\tADD\tHL, DE\n\tLD\tDE, ");
        out_hex4((unsigned int)(4 - (int)fb) & 0xFFFFU);
        out_s("\n\tADD\tHL, DE\n\tPUSH\tHL\n");
        if (fb > 0) {
            emit_ex_ldhl();
            out_hex4((unsigned int)(-(int)fb) & 0xFFFFU);
            out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n"
                  "\tEX\tDE, HL\n\tLD\tBC, ");
            out_hex4(fb);
            out_s("\n\tLDIR\n");
        }
        return;
    }

    if ((s_fn_flags & IR_FN_FASTCALL) && s_fn_np == 1) {
        if (s_fn_pb == 4) {
            emit_push_dehl();
        } else if (s_use_ix) {
            emit_push_hl();
        }
    } else if ((s_flags & IR_FLG_RELOC) && s_fn_main && s_fn_np >= 1) {
        int a4 = adj_ix_off(4);
        int a6 = adj_ix_off(6);
        s_need_argv = 1;
        emit_cz("argv");
        if (s_fn_np == 1) {
            emit_ld_p(); emit_ix_disp(a4);
            out_s(", L\n\tLD\t"); emit_ix_disp(a4 + 1); out_s(", H\n");
        } else {
            emit_ld_p(); emit_ix_disp(a6);
            out_s(", L\n\tLD\t"); emit_ix_disp(a6 + 1);
            out_s(", H\n\tLD\t"); emit_ix_disp(a4);
            out_s(", E\n\tLD\t"); emit_ix_disp(a4 + 1); out_s(", D\n");
        }
    }

    s_bc_live = 0;
    if (s_bc_slot >= 0 && s_slots[s_bc_slot].is_param) {
        emit_load_reg_param(s_bc_slot, 1);
        s_bc_live = 1;
    }
    if (s_iy_slot >= 0 && s_slots[s_iy_slot].is_param) {
        emit_load_reg_param(s_iy_slot, 2);
    }
}

static void emit_func_epilogue(int emit_ret, const char *tail_fn)
{
    unsigned int pb = ((s_fn_flags & IR_FN_CALLEE) &&
                       !(s_fn_flags & (IR_FN_VARARG | IR_FN_FASTCALL |
                                       IR_FN_BANKED))) ? s_fn_pb : 0;

    if (emit_ret && !tail_fn && pb == 0 && s_use_ix &&
        !(s_fn_flags & IR_FN_BANKED)) {
        if (s_use_iy) {
            s_rt4 |= RT4_RET_IXY;
            out_s("\tJP\t__cz_ret_ixy\n");
        } else {
            s_rt4 |= RT4_RET_IX;
            out_s("\tJP\t__cz_ret_ix\n");
        }
        return;
    }

    if (s_use_ix) out_s("\tLD\tSP, IX\n\tPOP\tIX\n");
    if (s_use_iy) out_s("\tPOP\tIY\n");

    if (tail_fn) {
        out_s("\tJP\t_"); out_s(tail_fn); out_c('\n');
        return;
    }
    if (!emit_ret) return;

    if (pb > 0) {
        unsigned int i;
        if (is_t_long(s_fn_rty)) {
            out_s("\tEX\tDE, HL\n\tEX\t(SP), HL\n\tLD\tB, H\n\tLD\tC, L\n"
                  "\tPOP\tHL\n");
            for (i = 0; i + 1 < pb; i += 2) out_s("\tPOP\tAF\n");
            if (pb & 1) out_s("\tINC\tSP\n");
            out_s("\tEX\tDE, HL\n\tPUSH\tBC\n\tRET\n");
        } else {
            emit_pop_de();
            if (pb <= 8) {
                for (i = 0; i + 1 < pb; i += 2) out_s("\tPOP\tBC\n");
                if (pb & 1) out_s("\tINC\tSP\n");
            } else {
                out_s("\tLD\tB, H\n\tLD\tC, L\n\tLD\tHL, ");
                out_udec(pb);
                out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n\tLD\tH, B\n\tLD\tL, C\n");
            }
            out_s("\tPUSH\tDE\n\tRET\n");
        }
    } else {
        out_s("\tRET\n");
    }
}

/* Switch emission: dense jump table (>=4), compact 8-bit CP, or 16-bit */
static void emit_switch(unsigned int def_lbl, unsigned int end_lbl,
                        unsigned int n)
{
    unsigned int i, fallback = def_lbl ? def_lbl : end_lbl;
    int min_v = 0, max_v = 0;
    unsigned char all_u8 = 1;
    long span = 0;

    if (n > 0) {
        min_v = s_sw_val[0];
        max_v = s_sw_val[0];
        for (i = 0; i < n; i++) {
            int v = s_sw_val[i];
            if (v < min_v) min_v = v;
            if (v > max_v) max_v = v;
            if (v < 0 || v > 255) all_u8 = 0;
        }
        span = (long)max_v - (long)min_v + 1L;
    }

    if (n >= 4 && span > 0 && span <= 128L && span <= (long)n * 2L + 2L) {
        unsigned int jt_lbl = next_cg_lbl();
        unsigned int s, sp = (unsigned int)span;
        if (min_v != 0) {
            emit_add_hl_const((unsigned int)(-min_v) & 0xFFFFU);
        }
        out_s("\tLD\tA, H\n\tOR\tA\n");
        emit_jp(IR_CC_NZ, fallback);
        emit_ld_al_cp(); out_hex2(sp); out_c('\n');
        emit_jp(IR_CC_NC, fallback);
        out_s("\tADD\tHL, HL\n\tLD\tDE, "); out_cg_lbl(jt_lbl);
        out_s("\n\tADD\tHL, DE\n\tLD\tE, (HL)\n\tINC\tHL\n"
              "\tLD\tD, (HL)\n\tEX\tDE, HL\n\tJP\t(HL)\n");
        out_cg_lbl(jt_lbl); emit_colon_nl();
        for (s = 0; s < sp; s++) {
            int target_v = min_v + (int)s;
            unsigned int tl = fallback;
            for (i = 0; i < n; i++) {
                if (s_sw_val[i] == target_v) { tl = s_sw_lbl[i]; break; }
            }
            out_s("\tDW\t_L"); out_udec(tl); out_c('\n');
        }
        return;
    }

    if (n >= 2 && all_u8) {
        out_s("\tLD\tA, H\n\tOR\tA\n");
        emit_jp(IR_CC_NZ, fallback);
        out_s("\tLD\tA, L\n");
        for (i = 0; i < n; i++) {
            out_s("\tCP\t"); out_hex2((unsigned int)s_sw_val[i]); out_c('\n');
            emit_jp(IR_CC_Z, s_sw_lbl[i]);
        }
        if (def_lbl) emit_jp(IR_CC_NONE, def_lbl);
        return;
    }

    emit_ex_dehl();
    for (i = 0; i < n; i++) {
        emit_ldhl_p(); out_hex4((unsigned int)s_sw_val[i] & 0xFFFFU);
        emit_sbc_de();
        emit_jp(IR_CC_Z, s_sw_lbl[i]);
    }
    if (def_lbl) emit_jp(IR_CC_NONE, def_lbl);
}

/* Read one Pass 1 op from s_in into s_fbuf (returns 0 on EOF/overflow/err) */
static int fb_push_u8(unsigned char v) CZ_FAST
{
    unsigned int lim = s_cg_far_active ? CG_FAR_FBUF : CG_TPA_FBUF;
    if (s_fbuf_len >= lim) return 0;
    if (!s_cg_far_active) {
        s_fbuf[s_fbuf_len++] = v;
    } else {
        if (s_fwin_len >= CG_WIN_FBUF) cg_far_flush_fb();
        s_fbuf[s_fwin_len++] = v;
        s_fbuf_len++;
    }
    return 1;
}

static int fb_copy_bytes(unsigned int n)
{
    unsigned int i;
    unsigned int lim = s_cg_far_active ? CG_FAR_FBUF : CG_TPA_FBUF;
    if (s_fbuf_len + n > lim) return 0;
    for (i = 0; i < n; i++) {
        int c = czf_getc(&s_in);
        if (c < 0) { s_ir_err = 1; return 0; }
        if (!fb_push_u8((unsigned char)c)) return 0;
    }
    return 1;
}

static int fb_copy_str(void)
{
    unsigned char len;
    if (!rd_u8(&len)) return 0;
    if (!fb_push_u8(len)) return 0;
    return fb_copy_bytes((unsigned int)len);
}

/* Compact IR opcode payload format table (shared by skip & buffer)
 * 0..6: N bytes; 0x10+N: str + N bytes; 0x20+N: N bytes + str;
 * 0x30: IR_SWITCH; 0x31: IR_STR_DEF; 0x32: IR_DATA_BYTES; 0xFF: invalid */
static const unsigned char s_ir_fmt[0x4B] = {
    0xFF, 0x15, 0x06, 0x02, 0x03, 0x02, 0x10, 0x30,
    0x10, 0x02, 0x13, 0x02, 0xFF, 0xFF, 0xFF, 0xFF,
    0x02, 0x04, 0x02, 0x10, 0x10, 0x02, 0x04, 0x03,
    0x21, 0x21, 0x03, 0x03, 0x01, 0x01, 0x03, 0x03,
    0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00,
    0x02, 0x02, 0x03, 0x02, 0x01, 0x01, 0x02, 0x01,
    0x02, 0x02, 0x14, 0x03, 0x04, 0x01, 0x00, 0x10,
    0x01, 0x01, 0x02, 0x02, 0x02, 0xFF, 0xFF, 0xFF,
    0x22, 0x31, 0x10, 0x32, 0x02, 0x23, 0x00, 0x12,
    0x10, 0x21, 0x04
};

/* Skip any IR opcode payload during Pass 1/Pass 2 */
static int skip_ir_op(unsigned char op)
{
    unsigned char fmt;
    unsigned int u1, u2;
    if (op >= sizeof(s_ir_fmt) || (fmt = s_ir_fmt[op]) == 0xFF) {
        s_ir_err = 1;
        return 0;
    }
    if (fmt <= 6) return fmt ? skip_bytes(fmt) : 1;
    if (fmt < 0x20) {
        return skip_str() && ((fmt & 15) ? skip_bytes(fmt & 15) : 1);
    }
    if (fmt < 0x30) return skip_bytes(fmt & 15) && skip_str();
    if (fmt == 0x30) {
        if (!skip_bytes(4) || !rd_u16(&u1)) return 0;
        return skip_bytes(u1 * 4);
    }
    if (fmt == 0x31) {
        if (!rd_u16(&u1) || !rd_u16(&u2)) return 0;
        return skip_bytes(u2);
    }
    if (!rd_u16(&u1)) return 0;
    return skip_bytes(u1);
}

static int buffer_one_op(unsigned char op)
{
    unsigned char fmt;
    unsigned int u1;
    if (op >= 0x40 && op != IR_BUILTIN_REF) return skip_ir_op(op);
    if (op == IR_FUNC_BEGIN || op >= sizeof(s_ir_fmt) ||
        (fmt = s_ir_fmt[op]) == 0xFF) {
        s_ir_err = 1;
        return 0;
    }
    if (!s_cg_far_active &&
        (s_op_cnt >= CG_TPA_OPS || s_fbuf_len + CG_OP_GUARD > CG_TPA_FBUF)) {
        if (!cg_far_activate()) return 0;
    }
    if (s_op_cnt >= (s_cg_far_active ? CG_FAR_OPS : CG_TPA_OPS) ||
        s_fbuf_len + CG_OP_GUARD >
            (s_cg_far_active ? CG_FAR_FBUF : CG_TPA_FBUF)) {
        return 0;
    }
    if (!s_cg_far_active) {
        s_op_off[s_op_cnt++] = (unsigned short)s_fbuf_len;
    } else {
        if (s_owin_len >= CG_WIN_OPS) cg_far_flush_op();
        s_op_off[s_owin_len++] = (unsigned short)s_fbuf_len;
        s_op_cnt++;
    }
    if (!fb_push_u8(op)) return 0;
    if (fmt <= 6) return fmt ? fb_copy_bytes(fmt) : 1;
    if (fmt < 0x20) {
        return fb_copy_str() && ((fmt & 15) ? fb_copy_bytes(fmt & 15) : 1);
    }
    if (fmt < 0x30) return fb_copy_bytes(fmt & 15) && fb_copy_str();
    if (!fb_copy_bytes(4) || !rd_u16(&u1)) return 0;
    if (!fb_push_u8((unsigned char)(u1 & 0xFFU)) ||
        !fb_push_u8((unsigned char)(u1 >> 8))) return 0;
    return fb_copy_bytes(u1 * 4);
}

/* Check if op k starts an inlined Z180 constant-port inp(port) call */
static int match_z180_inp(unsigned int k, unsigned int *out_port,
                          unsigned int *out_len)
{
    unsigned int p0, p1, cidx;
    if (!(s_flags & IR_FLG_Z180) || k + 2 >= s_op_cnt) return 0;
    p0 = op_off(k); p1 = op_off(k + 1);
    if (fb_u8(p0) != IR_CONST16 || fb_u8(p1) != IR_PUSH16) return 0;
    if (fb_u16(p0 + 1) > 255) return 0;
    cidx = k + 2;
    if (cidx < s_op_cnt && op_at(cidx) == IR_BUILTIN_REF) cidx++;
    if (cidx >= s_op_cnt || op_at(cidx) != IR_CALL) return 0;
    fb_str(op_off(cidx) + 1, s_strbuf, sizeof(s_strbuf));
    if (cz_b_strcmp(s_strbuf, "inp") != 0) return 0;
    if (out_port) *out_port = fb_u16(p0 + 1);
    if (out_len) *out_len = cidx - k + 1;
    return 1;
}

/* Check if op k starts an inlined Z180 constant-port outp(port, simple_val) */
static int match_z180_outp(unsigned int k, unsigned int *out_port,
                           unsigned int *out_len)
{
    unsigned int p0, p1, p2, idx;
    unsigned char vop;
    if (!(s_flags & IR_FLG_Z180) || k + 4 >= s_op_cnt) return 0;
    p0 = op_off(k); p1 = op_off(k + 1); p2 = op_off(k + 2);
    if (fb_u8(p0) != IR_CONST16 || fb_u8(p1) != IR_PUSH16) return 0;
    if (fb_u16(p0 + 1) > 255) return 0;
    vop = fb_u8(p2);
    if (vop != IR_CONST16 && vop != IR_LOAD_LOC && vop != IR_LOAD_GLOB) {
        return 0;
    }
    idx = k + 3;
    if (idx < s_op_cnt && op_at(idx) == IR_NARROW) idx++;
    if (idx >= s_op_cnt || op_at(idx) != IR_PUSH16) return 0;
    idx++;
    if (idx < s_op_cnt && op_at(idx) == IR_BUILTIN_REF) idx++;
    if (idx >= s_op_cnt || op_at(idx) != IR_CALL) return 0;
    fb_str(op_off(idx) + 1, s_strbuf, sizeof(s_strbuf));
    if (cz_b_strcmp(s_strbuf, "outp") != 0) return 0;
    if (out_port) *out_port = fb_u16(p0 + 1);
    if (out_len) *out_len = idx - k + 1;
    return 1;
}

/* Pre-scan buffered function IR to allocate BC & IY and decide leaf IX */
static void analyze_func(void)
{
    unsigned int k, i, loop_lo = 0xFFFFU, loop_hi = 0, bc_clobs = 0;
    unsigned char f_no_bc = 0, f_has_asm = 0, f_has_addr = 0;
    unsigned char f_has_zero = 0, f_has_setjmp = 0, f_has_agg = 0;
    unsigned char f_has_long = 0;
    int cur_sp = 0, agg_lo = 0, agg_hi = -32768;

    s_slot_cnt = 0;
    s_bc_slot = -1;
    s_iy_slot = -1;
    s_use_ix = 1;
    s_use_iy = 0;
    s_use_bc = 0;
    s_bc_spill = 0;
    s_sret_sz = 0;
    s_fn_ret_lbl = 0;
    if (s_fn_flags & IR_FN_VARARG) cur_sp = -2 - (int)s_fn_pb;
    else if ((s_fn_flags & IR_FN_FASTCALL) && s_fn_np == 1) {
        cur_sp = -(int)s_fn_pb;
    }

    /* Pass A: detect backward-jump loop span */
    for (k = 0; k < s_op_cnt; k++) {
        unsigned int pos = op_off(k);
        if (fb_u8(pos) == IR_JP) {
            unsigned int tgt = fb_u16(pos + 2);
            unsigned int j;
            for (j = 0; j < k; j++) {
                unsigned int jp = op_off(j);
                if (fb_u8(jp) == IR_LABEL && fb_u16(jp + 1) == tgt) {
                    if (j < loop_lo) loop_lo = j;
                    if (k > loop_hi) loop_hi = k;
                    break;
                }
            }
        }
    }

    /* Pass B: scan slots, register hints, and BC/IX constraints */
    for (k = 0; k < s_op_cnt; k++) {
        unsigned int pos = op_off(k);
        unsigned char op = fb_u8(pos);
        cg_decode_op(pos);
        unsigned int w = (k >= loop_lo && k <= loop_hi) ? 5 : 1;

        {
            unsigned int mlen = 0;
            if (match_z180_inp(k, 0, &mlen)) { k += mlen - 1; continue; }
            if (match_z180_outp(k, 0, &mlen)) {
                unsigned int vp = op_off(k + 2);
                if (fb_u8(vp) == IR_LOAD_LOC) {
                    int si = find_or_add_slot((int)(short)fb_u16(vp + 2),
                                              fb_u8(vp + 1));
                    if (si >= 0) s_slots[si].score += w;
                }
                k += mlen - 1;
                continue;
            }
        }

        switch (op) {
        case IR_FUNC_END:
            s_fn_ret_lbl = s_cg_w1;
            break;
        case IR_DECL_LOC: {
            unsigned char dlf = s_cg_b1;
            unsigned char ty = s_cg_b2;
            int off = (int)(short)fb_u16(pos + 3);
            int si = find_or_add_slot(off, ty);
            cur_sp -= is_t_long(ty) ? 4 : 2;
            if (si >= 0) {
                if (dlf & IR_DL_REG) {
                    s_slots[si].is_reg = 1;
                    s_slots[si].score += 50;
                }
                if (dlf & IR_DL_INIT) s_slots[si].score += 1;
            }
            break;
        }
        case IR_REG_PARAM: {
            int si = find_or_add_slot((int)(short)s_cg_w2,
                                      s_cg_b1);
            if (si >= 0) {
                s_slots[si].is_reg = 1;
                s_slots[si].is_param = 1;
                s_slots[si].score += 50;
            }
            break;
        }
        case IR_LOAD_LOC:
        case IR_STORE_LOC: {
            unsigned char ty = s_cg_b1;
            int off = (int)(short)s_cg_w2;
            int si = find_or_add_slot(off, ty);
            if (si >= 0) s_slots[si].score += w;
            if (is_t_long(ty)) {
                f_has_long = 1;
                if (off < -120 || off > 120) f_no_bc = 1;
            }
            break;
        }
        case IR_ADDR_LOC:
            f_has_addr = 1;
            break;
        case IR_ZERO_LOC:
            f_has_zero = 1;
            f_no_bc = 1;
            break;
        case IR_SYNC_SP:
            f_has_agg = 1;
            break;
        case IR_ADJ_SP: {
            int d = (int)(short)s_cg_w1;
            if (d < 0) {
                int old_sp = cur_sp;
                cur_sp += d;
                f_has_agg = 1;
                if (cur_sp < agg_lo) agg_lo = cur_sp;
                if (old_sp > agg_hi) agg_hi = old_sp;
            } else if (d > 0) {
                cur_sp += d;
                f_has_agg = 1;
                for (i = 0; i < s_slot_cnt; i++) {
                    if (s_slots[i].off < cur_sp) s_slots[i].popped = 1;
                }
            }
            break;
        }
        case IR_ASM_LINE:
            f_has_asm = 1;
            f_no_bc = 1;
            break;
        case IR_CALL:
            bc_clobs++;
            fb_str(pos + 1, s_strbuf, sizeof(s_strbuf));
            if (cz_b_strcmp(s_strbuf, "setjmp") == 0) {
                f_has_setjmp = 1;
                f_no_bc = 1;
            }
            break;
        case IR_CALL_IND:
        case IR_STRUCT_COPY:
        case IR_PUSH_STRUCT:
            bc_clobs++;
            break;
        case IR_SRET_ADDR: {
            unsigned int so = s_cg_w1;
            if (so > s_sret_sz) s_sret_sz = so;
            break;
        }
        case IR_FLT_FMT:
        case IR_CONV_FLT:
        case IR_LOAD_FAR:
        case IR_STORE_FAR:
        case IR_BF_STORE:
        case IR_POST_IND16:
        case IR_POST_IND32:
        case IR_PROM_STK32:
            f_no_bc = 1;
            break;
        case IR_PUSH32:
        case IR_POP32:
        case IR_WIDEN32:
            break;
        case IR_LOAD_IND:
        case IR_STORE_IND:
            if (is_t_long(s_cg_b1)) f_no_bc = 1;
            break;
        case IR_UNARY:
            if (is_t_long(s_cg_b2)) f_no_bc = 1;
            break;
        case IR_SCALE16:
            if (!can_inline_mul_const(s_cg_w2)) bc_clobs++;
            break;
        case IR_PTR_DIFF: {
            unsigned int esz = s_cg_w1;
            if (esz != 1 && esz != 2 && esz != 4) bc_clobs++;
            break;
        }
        case IR_BINOP: {
            unsigned char bop = s_cg_b1;
            unsigned char ty = s_cg_b2;
            if (ty == IR_T_F32) { f_no_bc = 1; break; }
            if (is_t_long(ty)) { bc_clobs++; break; }
            if (bop == IR_BOP_MUL || bop == IR_BOP_DIV ||
                bop == IR_BOP_MOD || bop == IR_BOP_SHL ||
                bop == IR_BOP_SHR) {
                int inl = 0;
                if (k >= 2 && op_at(k - 2) == IR_PUSH16 &&
                    op_at(k - 1) == IR_CONST16) {
                    unsigned int kv = fb_u16(op_off(k - 1) + 1);
                    inl = can_inline_const_op(bop, ty, kv);
                }
                if (!inl) bc_clobs++;
            }
            break;
        }
        default:
            break;
        }
    }

    /* Re-mark any slot overlapped by ADDR_LOC / ZERO_LOC discovered earlier */
    if (f_has_addr || f_has_zero) {
        for (k = 0; k < s_op_cnt; k++) {
            unsigned int pos = op_off(k);
            if (fb_u8(pos) == IR_ADDR_LOC) {
                int off = (int)(short)fb_u16(pos + 1);
                for (i = 0; i < s_slot_cnt; i++) {
                    int d = s_slots[i].off - off;
                    if ((d >= -1 && d <= 1) ||
                        (off >= 4 && s_slots[i].off >= off)) {
                        s_slots[i].bad = 1;
                    }
                }
            } else if (fb_u8(pos) == IR_ZERO_LOC) {
                int zoff = (int)(short)fb_u16(pos + 1);
                unsigned int zsz = fb_u16(pos + 3);
                for (i = 0; i < s_slot_cnt; i++) {
                    if (s_slots[i].off + 2 > zoff &&
                        s_slots[i].off < zoff + (int)zsz) {
                        s_slots[i].bad = 1;
                    }
                }
            }
        }
    }

    if (agg_lo < agg_hi) {
        for (i = 0; i < s_slot_cnt; i++) {
            if (s_slots[i].off >= agg_lo && s_slots[i].off < agg_hi) {
                s_slots[i].bad = 1;
            }
        }
    }

    if (s_fn_main && s_fn_np >= 1) {
        for (i = 0; i < s_slot_cnt; i++) {
            if (s_slots[i].off == 4 || s_slots[i].off == 6) s_slots[i].bad = 1;
        }
    }

    if ((s_fn_flags & (IR_FN_NAKED | IR_FN_VARARG)) || f_has_asm) {
        s_use_ix = 1;
        return;
    }

    if (f_has_long && s_sret_sz > 0) f_no_bc = 1;

    /* Allocate Slot 1: BC (leaf zero-cost OR rare-call IX-spillable) */
    if (!f_no_bc && bc_clobs <= 4) {
        unsigned int min_sc = (bc_clobs == 0) ? 1 : (bc_clobs * 6 + 6);
        unsigned int best = 0;
        for (i = 0; i < s_slot_cnt; i++) {
            if (s_slots[i].bad || s_slots[i].score < min_sc) continue;
            if (bc_clobs > 0) {
                int ao = (s_slots[i].off < 0)
                         ? (s_slots[i].off - (int)s_sret_sz)
                         : s_slots[i].off;
                if (s_slots[i].popped || ao < -126 || ao > 123) continue;
            }
            if (s_slots[i].score > best) {
                best = s_slots[i].score;
                s_bc_slot = (int)i;
            }
        }
        if (s_bc_slot >= 0) {
            s_use_bc = 1;
            s_bc_spill = (bc_clobs > 0) ? 1 : 0;
        }
    }

    /* Allocate Slot 2: IY (callee-saved across ALL C/LIBC/BDOS/HBIOS calls!) */
    if (!f_has_setjmp) {
        unsigned int best = 0;
        int cand = -1;
        unsigned int iy_min = (!f_has_addr && !f_has_zero && !f_has_agg &&
                               !s_bc_spill && s_slot_cnt <= 2) ? 1 : 3;
        for (i = 0; i < s_slot_cnt; i++) {
            if ((int)i == s_bc_slot || s_slots[i].bad) continue;
            if (!s_slots[i].is_reg && s_slots[i].score < iy_min) continue;
            if (s_slots[i].score > best) {
                best = s_slots[i].score;
                cand = (int)i;
            }
        }
        if (cand >= 0) {
            s_iy_slot = cand;
            s_use_iy = 1;
        }
    }

    /* Decide leaf IX frame elision: skip IX iff zero stack slots remain */
    {
        unsigned char need_ix = f_has_addr || f_has_zero || f_has_agg ||
                                s_bc_spill || (s_sret_sz > 0) ||
                                (s_fn_main && s_fn_np >= 1) ||
                                ((s_fn_flags & IR_FN_FASTCALL) && s_fn_pb == 4);
        if (!need_ix) {
            for (i = 0; i < s_slot_cnt; i++) {
                if ((int)i != s_bc_slot && (int)i != s_iy_slot) {
                    need_ix = 1;
                    break;
                }
            }
        }
        s_use_ix = need_ix ? 1 : 0;
    }
}

/* Conservative liveness check: returns 1 iff HL is unconditionally dead at k */
static int is_hl_dead_step(unsigned int k, unsigned int depth)
{
    unsigned int pos;
    unsigned char op;
    if (k >= s_op_cnt || depth > 8) return 0;
    pos = op_off(k);
    op = fb_u8(pos);
    if (op == IR_CONST16 || op == IR_CONST32 || op == IR_CONST_F32 ||
        op == IR_STR_ADDR || op == IR_FN_ADDR || op == IR_ADDR_GLOB ||
        op == IR_ADDR_LOC || op == IR_SRET_ADDR || op == IR_LOAD_GLOB ||
        op == IR_LOAD_LOC || op == IR_ZERO_LOC || op == IR_CALL_IND) return 1;
    if (op == IR_CALL) {
        unsigned int slen = fb_u8(pos + 1);
        unsigned char cfl = fb_u8(pos + 5 + slen);
        if (!(cfl & IR_CF_FASTCALL)) return 1;
        return 0;
    }
    if (op == IR_DECL_LOC && !(fb_u8(pos + 1) & IR_DL_INIT)) return 1;
    if (op == IR_FUNC_END &&
        (s_fn_rty == IR_T_VOID || s_fn_main)) return 1;
    if (op == IR_LABEL || op == IR_DBG_LINE || op == IR_DBG_FILE ||
        op == IR_DBG_VAR || op == IR_BUILTIN_REF || op == IR_REG_PARAM ||
        op == IR_ADJ_SP) {
        return is_hl_dead_step(k + 1, depth + 1);
    }
    if (op == IR_JP && fb_u8(pos + 1) == IR_CC_NONE) {
        unsigned int tgt = fb_u16(pos + 2);
        unsigned int j;
        if (tgt == s_fn_ret_lbl) return (s_fn_rty == IR_T_VOID);
        for (j = 0; j + 1 < s_op_cnt; j++) {
            unsigned int jp = op_off(j);
            if (fb_u8(jp) == IR_LABEL && fb_u16(jp + 1) == tgt) {
                return is_hl_dead_step(j + 1, depth + 1);
            }
        }
    }
    return 0;
}

static int is_hl_dead_at(unsigned int k)
{
    return is_hl_dead_step(k, 0);
}

/* Check if op k+1..k+2 is IR_TEST(0) + IR_JP(Z|NZ, lbl) */
static int match_test_jp(unsigned int k, unsigned char *out_cc,
                         unsigned int *out_lbl)
{
    unsigned int p0, p1;
    if (k + 1 >= s_op_cnt) return 0;
    p0 = op_off(k); p1 = op_off(k + 1);
    if (fb_u8(p0) != IR_TEST || fb_u8(p0 + 1) != 0) return 0;
    if (fb_u8(p1) != IR_JP) return 0;
    if (fb_u8(p1 + 1) != IR_CC_Z && fb_u8(p1 + 1) != IR_CC_NZ) return 0;
    *out_cc = fb_u8(p1 + 1);
    *out_lbl = fb_u16(p1 + 2);
    return 1;
}

/* Check if op k is a simple 16-bit RHS load (does not clobber DE!) */
static int is_simple_rhs(unsigned int k)
{
    unsigned int pos;
    unsigned char op;
    if (k >= s_op_cnt) return 0;
    pos = op_off(k);
    op = fb_u8(pos);
    if (op == IR_CONST16 || op == IR_STR_ADDR || op == IR_FN_ADDR ||
        op == IR_ADDR_GLOB) return 1;
    if (op == IR_LOAD_GLOB && !is_t_long(fb_u8(pos + 1))) return 1;
    if (op == IR_LOAD_LOC && !is_t_long(fb_u8(pos + 1))) {
        int off = (int)(short)fb_u16(pos + 2);
        int aoff = adj_ix_off(off);
        if (off_reg_kind(off) > 0 || (aoff >= -126 && aoff <= 125)) return 1;
    }
    return 0;
}

/* Emit a single buffered op (used by both fused helpers and main emitter) */
static void emit_simple_load(unsigned int k)
{
    unsigned int pos = op_off(k);
    unsigned char op = fb_u8(pos);
    if (op == IR_CONST16) {
        emit_ldhl_p(); out_hex4(fb_u16(pos + 1)); out_c('\n');
    } else if (op == IR_STR_ADDR) {
        out_s("\tLD\tHL, _S"); out_udec(fb_u16(pos + 1)); out_c('\n');
    } else if (op == IR_FN_ADDR) {
        fb_str(pos + 1, s_strbuf, sizeof(s_strbuf));
        out_s("\tLD\tHL, _"); out_s(s_strbuf); out_c('\n');
    } else if (op == IR_ADDR_GLOB) {
        fb_str(pos + 1, s_strbuf, sizeof(s_strbuf));
        emit_ld_hlgn(); out_s(s_strbuf); out_c('\n');
    } else if (op == IR_LOAD_GLOB) {
        unsigned char ty = fb_u8(pos + 1);
        fb_str(pos + 2, s_strbuf, sizeof(s_strbuf));
        if (is_t_char(ty)) {
            emit_ld_ag(); out_s(s_strbuf);
            out_s(")\n\tLD\tL, A\n");
            if (is_t_unsigned(ty)) emit_ld_h0();
            else emit_sign_ext_l();
        } else {
            emit_ld_hlg(); out_s(s_strbuf); out_s(")\n");
        }
    } else if (op == IR_LOAD_LOC) {
        emit_load_loc(fb_u8(pos + 1), (int)(short)fb_u16(pos + 2));
    }
}

/* Emit buffered function IR with peephole/fusion/register patterns */
static void emit_func_ir(int emit_pro)
{
    unsigned int k = 0;
    unsigned char lhs_u8 = 0, lhs_s8 = 0;

    if (emit_pro) emit_func_prologue();

    while (k < s_op_cnt) {
        s_cg_pos = op_off(k);
        s_cg_op = fb_u8(s_cg_pos);
        cg_decode_op(s_cg_pos);
        unsigned char prev_u8 = lhs_u8, prev_s8 = lhs_s8;
        unsigned char next_u8 = 0, next_s8 = 0;
        lhs_u8 = 0;
        lhs_s8 = 0;

        /* Pattern 1: Z180 constant-port inp(port) -> IN0 L, (port) */
        {
            unsigned int port = 0, mlen = 0;
            if (match_z180_inp(k, &port, &mlen)) {
                out_s("\tIN0\tL, ("); out_hex2(port);
                out_s(")\n\tLD\tH, 0\n");
                lhs_u8 = 1; lhs_s8 = 0;
                k += mlen;
                continue;
            }
            if (match_z180_outp(k, &port, &mlen)) {
                emit_simple_load(k + 2);
                out_s("\tLD\tA, L\n\tOUT0\t("); out_hex2(port);
                out_s("), A\n");
                lhs_u8 = 0; lhs_s8 = 0;
                k += mlen;
                continue;
            }
        }

        /* Pattern 1b: IR_ADDR_GLOB + IR_ADD_CONST -> LD HL, _G_sym+off */
        if (s_cg_op == IR_ADDR_GLOB && k + 1 < s_op_cnt &&
            op_at(k + 1) == IR_ADD_CONST) {
            unsigned int off = fb_u16(op_off(k + 1) + 1);
            fb_str(s_cg_pos + 1, s_strbuf, sizeof(s_strbuf));
            emit_ld_hlgn(); out_s(s_strbuf);
            if (off > 0) { out_c('+'); out_udec(off); }
            out_c('\n');
            lhs_u8 = 0; lhs_s8 = 0; k += 2; continue;
        }

        /* Pattern 1c: Byte load stored as byte (skip sign-ext / narrow!) */
        if ((s_cg_op == IR_LOAD_IND || s_cg_op == IR_LOAD_GLOB || s_cg_op == IR_LOAD_LOC) &&
            is_t_char(s_cg_b1) && k + 1 < s_op_cnt) {
            unsigned int m = k + 1;
            unsigned char op1 = op_at(m);
            if (s_cg_b1 == IR_T_S8 && op1 == IR_NARROW &&
                fb_u8(op_off(m) + 1) == IR_T_U8) {
                if (s_cg_op == IR_LOAD_IND) {
                    out_s("\tLD\tL, (HL)\n\tLD\tH, 0\n");
                    lhs_u8 = 1; k += 2; continue;
                }
                if (s_cg_op == IR_LOAD_GLOB) {
                    fb_str(s_cg_pos + 2, s_strbuf, sizeof(s_strbuf));
                    emit_ld_ag(); out_s(s_strbuf);
                    out_s(")\n\tLD\tL, A\n\tLD\tH, 0\n");
                    lhs_u8 = 1; k += 2; continue;
                }
                if (s_cg_op == IR_LOAD_LOC) {
                    int loff = (int)(short)s_cg_w2;
                    int rk = off_reg_kind(loff), aoff = adj_ix_off(loff);
                    if (rk == 0 && aoff >= -126 && aoff <= 125) {
                        emit_ld_lp(); emit_ix_disp(aoff);
                        out_s("\n\tLD\tH, 0\n");
                        lhs_u8 = 1; k += 2; continue;
                    }
                }
            }
            if (op1 == IR_NARROW &&
                (fb_u8(op_off(m) + 1) == IR_T_S8 ||
                 fb_u8(op_off(m) + 1) == IR_T_U8) && m + 1 < s_op_cnt) {
                m++;
                op1 = op_at(m);
            }
            if ((op1 == IR_STORE_IND || op1 == IR_STORE_GLOB ||
                 op1 == IR_STORE_LOC) &&
                is_t_char(fb_u8(op_off(m) + 1)) && is_hl_dead_at(m + 1)) {
                if (s_cg_op == IR_LOAD_GLOB && op1 == IR_STORE_IND) {
                    fb_str(s_cg_pos + 2, s_strbuf, sizeof(s_strbuf));
                    emit_ld_ag(); out_s(s_strbuf);
                    out_s(")\n\tPOP\tDE\n\tLD\t(DE), A\n");
                    k = m + 1; continue;
                }
                if (s_cg_op == IR_LOAD_GLOB && op1 == IR_STORE_GLOB) {
                    fb_str(s_cg_pos + 2, s_strbuf, sizeof(s_strbuf));
                    emit_ld_ag(); out_s(s_strbuf); out_s(")\n");
                    fb_str(op_off(m) + 2, s_strbuf, sizeof(s_strbuf));
                    emit_ld_g(); out_s(s_strbuf); out_s("), A\n");
                    k = m + 1; continue;
                }
                if (s_cg_op == IR_LOAD_IND && s_cg_b1 == IR_T_S8) {
                    out_s("\tLD\tL, (HL)\n");
                    k = m; continue;
                }
                if (s_cg_op == IR_LOAD_LOC && s_cg_b1 == IR_T_S8) {
                    int loff = (int)(short)s_cg_w2;
                    int rk = off_reg_kind(loff), aoff = adj_ix_off(loff);
                    if (rk == 0 && aoff >= -126 && aoff <= 125) {
                        emit_ld_lp(); emit_ix_disp(aoff); out_c('\n');
                        k = m; continue;
                    }
                }
            }
        }

        /* Pattern 2b: Direct global increment & decrement with dead HL */
        if (s_cg_op == IR_LOAD_GLOB && !is_t_long(s_cg_b1)) {
            unsigned char ty = s_cg_b1;
            unsigned int m = k + 1, step = 0;
            int is_post = 0, is_inc = 0;
            if (m < s_op_cnt && op_at(m) == IR_PUSH16) {
                is_post = 1; m++;
            }
            if (m < s_op_cnt && (op_at(m) == IR_ADD_CONST ||
                                 op_at(m) == IR_SUB_CONST)) {
                is_inc = (op_at(m) == IR_ADD_CONST);
                step = fb_u16(op_off(m) + 1);
                m++;
                if (m < s_op_cnt && op_at(m) == IR_NARROW) m++;
                if (m < s_op_cnt && op_at(m) == IR_STORE_GLOB &&
                    fb_u8(op_off(m) + 1) == ty) {
                    char g1[40], g2[40];
                    fb_str(s_cg_pos + 2, g1, sizeof(g1));
                    fb_str(op_off(m) + 2, g2, sizeof(g2));
                    if (cz_b_strcmp(g1, g2) == 0) {
                        m++;
                        if (!is_post ||
                            (m + 1 < s_op_cnt &&
                             op_at(m) == IR_POP16_DE &&
                             op_at(m + 1) == IR_EX_DE_HL)) {
                            if (is_post) m += 2;
                            if (step >= 1 && step <= 2 && is_hl_dead_at(m)) {
                                unsigned int s;
                                if (is_t_char(ty)) {
                                    emit_ld_hlgn(); out_s(g1);
                                    out_c('\n');
                                    for (s = 0; s < step; s++) {
                                        out_s(is_inc ? "\tINC\t(HL)\n"
                                                     : "\tDEC\t(HL)\n");
                                    }
                                    k = m; continue;
                                }
                                if (is_post) {
                                    emit_ld_hlg(); out_s(g1);
                                    out_s(")\n");
                                    for (s = 0; s < step; s++) {
                                        out_s(is_inc ? "\tINC\tHL\n"
                                                     : "\tDEC\tHL\n");
                                    }
                                    emit_ld_g(); out_s(g1);
                                    out_s("), HL\n");
                                    k = m; continue;
                                }
                            }
                        }
                    }
                }
            }
        }

        /* Pattern 2: Direct local/reg increment & decrement with dead HL */
        if (s_cg_op == IR_LOAD_LOC && !is_t_long(s_cg_b1)) {
            unsigned char ty = s_cg_b1;
            int off = (int)(short)s_cg_w2;
            unsigned int m = k + 1;
            int is_post = 0, is_inc = 0;
            unsigned int step = 0;

            if (m < s_op_cnt && op_at(m) == IR_PUSH16) {
                is_post = 1;
                m++;
            }
            if (m < s_op_cnt && (op_at(m) == IR_ADD_CONST ||
                                 op_at(m) == IR_SUB_CONST)) {
                is_inc = (op_at(m) == IR_ADD_CONST);
                step = fb_u16(op_off(m) + 1);
                m++;
                if (m < s_op_cnt && op_at(m) == IR_NARROW) m++;
                if (m < s_op_cnt && op_at(m) == IR_STORE_LOC &&
                    fb_u8(op_off(m) + 1) == ty &&
                    (int)(short)fb_u16(op_off(m) + 2) == off) {
                    m++;
                    if (!is_post ||
                        (m + 1 < s_op_cnt &&
                         op_at(m) == IR_POP16_DE &&
                         op_at(m + 1) == IR_EX_DE_HL)) {
                        if (is_post) m += 2;
                        if (step >= 1 && step <= 2 && is_hl_dead_at(m)) {
                            int rk = off_reg_kind(off);
                            int aoff = adj_ix_off(off);
                            unsigned int s;
                            if (rk == 1 && !is_t_char(ty)) {
                                for (s = 0; s < step; s++) {
                                    out_s(is_inc ? "\tINC\tBC\n"
                                                 : "\tDEC\tBC\n");
                                }
                                lhs_u8 = 0; k = m; continue;
                            }
                            if (rk == 1 && ty == IR_T_U8) {
                                for (s = 0; s < step; s++) {
                                    out_s(is_inc ? "\tINC\tC\n"
                                                 : "\tDEC\tC\n");
                                }
                                lhs_u8 = 0; k = m; continue;
                            }
                            if (rk == 2 && !is_t_char(ty)) {
                                for (s = 0; s < step; s++) {
                                    out_s(is_inc ? "\tINC\tIY\n"
                                                 : "\tDEC\tIY\n");
                                }
                                lhs_u8 = 0; k = m; continue;
                            }
                            if (rk == 0 && is_t_char(ty) &&
                                aoff >= -126 && aoff <= 125) {
                                for (s = 0; s < step; s++) {
                                    out_s(is_inc ? "\tINC\t" : "\tDEC\t");
                                    emit_ix_disp(aoff); out_c('\n');
                                }
                                lhs_u8 = 0; k = m; continue;
                            }
                            if (rk == 0 && !is_t_char(ty) && is_post) {
                                emit_load_loc(ty, off);
                                for (s = 0; s < step; s++) {
                                    out_s(is_inc ? "\tINC\tHL\n"
                                                 : "\tDEC\tHL\n");
                                }
                                emit_store_loc(ty, off);
                                lhs_u8 = 0; k = m; continue;
                            }
                        } else if (step >= 1 && step <= 2 && is_post &&
                                   !is_t_char(ty)) {
                            int rk = off_reg_kind(off);
                            unsigned int s;
                            if (rk == 1) {
                                emit_hl_bc();
                                for (s = 0; s < step; s++) {
                                    out_s(is_inc ? "\tINC\tBC\n"
                                                 : "\tDEC\tBC\n");
                                }
                                k = m; continue;
                            }
                            if (rk == 2) {
                                if (step == 1 && is_inc && m + 2 < s_op_cnt &&
                                    op_at(m) == IR_PUSH16 &&
                                    op_at(m + 1) == IR_CONST16 &&
                                    op_at(m + 2) == IR_STORE_IND &&
                                    is_t_char(fb_u8(op_off(m + 2) + 1)) &&
                                    is_hl_dead_at(m + 3)) {
                                    unsigned int cv = fb_u16(op_off(m + 1) + 1);
                                    out_s("\tLD\t(IY+0), ");
                                    out_hex2(cv & 0xFFU);
                                    out_s("\n\tINC\tIY\n");
                                    k = m + 3; continue;
                                }
                                out_s("\tPUSH\tIY\n\tPOP\tHL\n");
                                for (s = 0; s < step; s++) {
                                    out_s(is_inc ? "\tINC\tIY\n"
                                                 : "\tDEC\tIY\n");
                                }
                                k = m; continue;
                            }
                        }
                    }
                }
            }
        }

        /* Pattern 3: IY += BC (2 bytes!) or reg += reg with dead HL */
        if (s_cg_op == IR_LOAD_LOC && !is_t_char(s_cg_b1) &&
            !is_t_long(s_cg_b1) && k + 4 < s_op_cnt) {
            int o1 = (int)(short)s_cg_w2;
            unsigned int p1 = op_off(k + 1), p2 = op_off(k + 2);
            unsigned int p3 = op_off(k + 3), p4 = op_off(k + 4);
            if (fb_u8(p1) == IR_PUSH16 && fb_u8(p2) == IR_LOAD_LOC &&
                !is_t_char(fb_u8(p2 + 1)) && !is_t_long(fb_u8(p2 + 1)) &&
                fb_u8(p3) == IR_BINOP && fb_u8(p3 + 1) == IR_BOP_ADD &&
                !is_t_long(fb_u8(p3 + 2)) &&
                fb_u8(p4) == IR_STORE_LOC &&
                (int)(short)fb_u16(p4 + 2) == o1 && is_hl_dead_at(k + 5)) {
                int o2 = (int)(short)fb_u16(p2 + 2);
                int rk1 = off_reg_kind(o1), rk2 = off_reg_kind(o2);
                if (rk1 == 2 && rk2 == 1) {
                    out_s("\tADD\tIY, BC\n");
                    lhs_u8 = 0; k += 5; continue;
                }
                if (rk1 == 2 && rk2 == 2) {
                    out_s("\tADD\tIY, IY\n");
                    lhs_u8 = 0; k += 5; continue;
                }
            }
        }

        /* Pattern 3b: BC unsigned <= or > constant + fused branch */
        if (s_cg_op == IR_LOAD_LOC && off_reg_kind((int)(short)s_cg_w2) == 1 &&
            k + 5 < s_op_cnt) {
            unsigned int p1 = op_off(k + 1), p2 = op_off(k + 2);
            unsigned int p3 = op_off(k + 3);
            if (fb_u8(p1) == IR_PUSH16 && fb_u8(p2) == IR_CONST16 &&
                fb_u8(p3) == IR_BINOP && is_t_unsigned(fb_u8(p3 + 2)) &&
                !is_t_char(fb_u8(p3 + 2)) && !is_t_long(fb_u8(p3 + 2)) &&
                (fb_u8(p3 + 1) == IR_BOP_LE || fb_u8(p3 + 1) == IR_BOP_GT)) {
                unsigned char jcc;
                unsigned int jlbl;
                if (match_test_jp(k + 4, &jcc, &jlbl)) {
                    int want_gt = (fb_u8(p3 + 1) == IR_BOP_GT)
                                  ? (jcc == IR_CC_NZ) : (jcc == IR_CC_Z);
                    emit_ldhl_p(); out_hex4(fb_u16(p2 + 1));
                    out_s("\n\tOR\tA\n\tSBC\tHL, BC\n");
                    emit_jp(want_gt ? IR_CC_C : IR_CC_NC, jlbl);
                    lhs_u8 = 0; k += 6; continue;
                }
            }
        }

        /* Pattern 4: Direct constant init/store into reg or 8-bit local/glob */
        if (s_cg_op == IR_CONST16 && k + 1 < s_op_cnt) {
            unsigned int cv = s_cg_w1;
            unsigned int m = k + 1;
            unsigned int p1 = op_off(m);
            unsigned char op1 = fb_u8(p1);
            if (op1 == IR_NARROW &&
                (fb_u8(p1 + 1) == IR_T_U8 || fb_u8(p1 + 1) == IR_T_S8) &&
                m + 1 < s_op_cnt) {
                m++;
                p1 = op_off(m);
                op1 = fb_u8(p1);
            }
            if (m == k + 1 && op1 == IR_DECL_LOC &&
                (fb_u8(p1 + 1) & IR_DL_INIT) && !is_t_long(fb_u8(p1 + 2))) {
                unsigned char ty = fb_u8(p1 + 2);
                int off = (int)(short)fb_u16(p1 + 3);
                int rk = off_reg_kind(off);
                if (rk == 1 || rk == 2) {
                    unsigned int mv = (ty == IR_T_U8 || ty == IR_T_BOOL)
                                      ? (cv & 0xFFU)
                                      : ((ty == IR_T_S8)
                                         ? (unsigned int)(int)(signed char)cv
                                         : cv);
                    if (rk == 1) {
                        emit_ld_bcp(); out_hex4(mv & 0xFFFFU); out_c('\n');
                        if (s_use_ix) out_s("\tPUSH\tBC\n");
                        s_bc_live = 1;
                    } else {
                        out_s("\tLD\tIY, "); out_hex4(mv & 0xFFFFU); out_c('\n');
                        if (s_use_ix) emit_push_iy();
                    }
                    lhs_u8 = 0; k = m + 1; continue;
                }
            } else if (op1 == IR_STORE_LOC && !is_t_long(fb_u8(p1 + 1)) &&
                       is_hl_dead_at(m + 1)) {
                unsigned char ty = fb_u8(p1 + 1);
                int off = (int)(short)fb_u16(p1 + 2);
                int rk = off_reg_kind(off);
                int aoff = adj_ix_off(off);
                if (rk == 1) {
                    unsigned int mv = (ty == IR_T_U8 || ty == IR_T_BOOL)
                                      ? (cv & 0xFFU) : cv;
                    emit_ld_bcp(); out_hex4(mv & 0xFFFFU); out_c('\n');
                    lhs_u8 = 0; k = m + 1; continue;
                }
                if (rk == 2) {
                    unsigned int mv = (ty == IR_T_U8 || ty == IR_T_BOOL)
                                      ? (cv & 0xFFU) : cv;
                    out_s("\tLD\tIY, "); out_hex4(mv & 0xFFFFU); out_c('\n');
                    lhs_u8 = 0; k = m + 1; continue;
                }
                if (is_t_char(ty) && aoff >= -126 && aoff <= 125) {
                    emit_ld_p(); emit_ix_disp(aoff); emit_comma();
                    out_hex2(cv & 0xFFU); out_c('\n');
                    lhs_u8 = 0; k = m + 1; continue;
                }
            } else if (op1 == IR_STORE_GLOB && is_t_char(fb_u8(p1 + 1)) &&
                       is_hl_dead_at(m + 1)) {
                fb_str(p1 + 2, s_strbuf, sizeof(s_strbuf));
                if ((cv & 0xFFU) == 0) out_s("\tXOR\tA\n");
                else { out_s("\tLD\tA, "); out_hex2(cv & 0xFFU); out_c('\n'); }
                emit_ld_g(); out_s(s_strbuf); out_s("), A\n");
                k = m + 1; continue;
            }
        }

        /* Pattern 5: Fused 8-bit load + IR_TEST(0) + IR_JP(Z|NZ) */
        if ((s_cg_op == IR_LOAD_IND || s_cg_op == IR_LOAD_LOC || s_cg_op == IR_LOAD_GLOB) &&
            is_t_char(s_cg_b1)) {
            unsigned char jcc;
            unsigned int jlbl;
            if (match_test_jp(k + 1, &jcc, &jlbl)) {
                if (s_cg_op == IR_LOAD_IND) {
                    out_s("\tLD\tA, (HL)\n\tOR\tA\n");
                    emit_jp(jcc, jlbl);
                    lhs_u8 = 0; k += 3; continue;
                }
                if (s_cg_op == IR_LOAD_GLOB) {
                    fb_str(s_cg_pos + 2, s_strbuf, sizeof(s_strbuf));
                    emit_ld_ag(); out_s(s_strbuf);
                    out_s(")\n\tOR\tA\n");
                    emit_jp(jcc, jlbl);
                    lhs_u8 = 0; k += 3; continue;
                }
                if (s_cg_op == IR_LOAD_LOC) {
                    int off = (int)(short)s_cg_w2;
                    int rk = off_reg_kind(off);
                    int aoff = adj_ix_off(off);
                    if (rk == 1) {
                        out_s("\tLD\tA, C\n\tOR\tA\n");
                        emit_jp(jcc, jlbl);
                        lhs_u8 = 0; k += 3; continue;
                    }
                    if (rk == 0 && aoff >= -126 && aoff <= 125) {
                        out_s("\tLD\tA, "); emit_ix_disp(aoff);
                        out_s("\n\tOR\tA\n");
                        emit_jp(jcc, jlbl);
                        lhs_u8 = 0; k += 3; continue;
                    }
                }
            }
        }

        /* Pattern 6: PUSH16 + CONST8 + STORE_IND(U8/S8) -> LD (HL), val! */
        if (s_cg_op == IR_PUSH16 && k + 2 < s_op_cnt) {
            unsigned int p1 = op_off(k + 1), p2 = op_off(k + 2);
            if (fb_u8(p1) == IR_CONST16 && fb_u8(p2) == IR_STORE_IND &&
                is_t_char(fb_u8(p2 + 1))) {
                unsigned int cv = fb_u16(p1 + 1);
                out_s("\tLD\t(HL), "); out_hex2(cv & 0xFFU); out_c('\n');
                if (!is_hl_dead_at(k + 3)) {
                    emit_ldhl_p(); out_hex4(cv); out_c('\n');
                }
                lhs_u8 = 0; k += 3; continue;
            }
        }

        /* Pattern 7: PUSH16 + CONST16 + BINOP [+ TEST + JP] */
        if (s_cg_op == IR_PUSH16 && k + 2 < s_op_cnt) {
            unsigned int p1 = op_off(k + 1), p2 = op_off(k + 2);
            if (fb_u8(p1) == IR_CONST16 && fb_u8(p2) == IR_BINOP) {
                unsigned int kv = fb_u16(p1 + 1);
                unsigned char bop = fb_u8(p2 + 1);
                unsigned char ty = fb_u8(p2 + 2);
                if (can_inline_const_op(bop, ty, kv)) {
                    unsigned char jcc = 0;
                    unsigned int jlbl = 0;
                    int fjp = ((bop >= IR_BOP_EQ ||
                                (bop == IR_BOP_AND && kv <= 255)) &&
                               match_test_jp(k + 3, &jcc, &jlbl));
                    emit_binop_const(bop, ty, kv, prev_u8, prev_s8,
                                     fjp, jcc, jlbl);
                    lhs_u8 = (!fjp && (ty == IR_T_U8 || ty == IR_T_BOOL) &&
                              bop >= IR_BOP_AND && bop <= IR_BOP_XOR) ? 1 : 0;
                    lhs_s8 = 0;
                    k += fjp ? 5 : 3;
                    continue;
                }
            }
            /* Pattern 8: PUSH16 + simple RHS + BINOP [+ TEST + JP] */
            if (is_simple_rhs(k + 1) && fb_u8(p2) == IR_BINOP &&
                !is_t_long(fb_u8(p2 + 2))) {
                unsigned char bop = fb_u8(p2 + 1);
                unsigned char ty = fb_u8(p2 + 2);
                unsigned char jcc = 0;
                unsigned int jlbl = 0;
                int fjp = (bop >= IR_BOP_EQ &&
                           match_test_jp(k + 3, &jcc, &jlbl));
                /* Fast path when RHS is in register BC! */
                if (fb_u8(p1) == IR_LOAD_LOC &&
                    off_reg_kind((int)(short)fb_u16(p1 + 2)) == 1) {
                    if (bop == IR_BOP_ADD) {
                        out_s("\tADD\tHL, BC\n");
                        lhs_u8 = 0; k += 3; continue;
                    }
                    if (bop == IR_BOP_SUB) {
                        emit_sbc_bc();
                        lhs_u8 = 0; k += 3; continue;
                    }
                    if (bop == IR_BOP_EQ || bop == IR_BOP_NE) {
                        if (ty == IR_T_U8 || ty == IR_T_S8 || ty == IR_T_BOOL) {
                            out_s("\tLD\tA, L\n\tCP\tC\n");
                        } else {
                            emit_sbc_bc();
                        }
                        if (fjp) emit_rel_branch(bop, jcc, jlbl);
                        else emit_rel_flags(bop);
                        lhs_u8 = 0; k += fjp ? 5 : 3; continue;
                    }
                    if ((ty == IR_T_U8 || ty == IR_T_BOOL) &&
                        bop >= IR_BOP_LT) {
                        out_s("\tLD\tA, L\n\tCP\tC\n");
                        if (fjp) emit_rel_branch(bop, jcc, jlbl);
                        else emit_rel_flags(bop);
                        lhs_u8 = 0; k += fjp ? 5 : 3; continue;
                    }
                    if (is_t_unsigned(ty) && !is_t_char(ty) &&
                        (bop == IR_BOP_LT || bop == IR_BOP_GE)) {
                        emit_sbc_bc();
                        if (fjp) emit_rel_branch(bop, jcc, jlbl);
                        else emit_rel_flags(bop);
                        lhs_u8 = 0; k += fjp ? 5 : 3; continue;
                    }
                }
                /* Z180 fast 8x8 unsigned multiply (u8 * u8 -> MLT HL!) */
                if (bop == IR_BOP_MUL && (s_flags & IR_FLG_Z180) && prev_u8 &&
                    (fb_u8(p1) == IR_LOAD_LOC || fb_u8(p1) == IR_LOAD_GLOB) &&
                    fb_u8(p1 + 1) == IR_T_U8) {
                    emit_ex_dehl();
                    emit_simple_load(k + 1);
                    out_s("\tLD\tH, E\n\tMLT\tHL\n");
                    lhs_u8 = 0; k += 3; continue;
                }
                emit_ex_dehl();
                emit_simple_load(k + 1);
                emit_binop_ex(bop, ty, 0, fjp, jcc, jlbl);
                lhs_u8 = 0;
                k += fjp ? 5 : 3;
                continue;
            }
        }

        /* Pattern 9: Standalone compare IR_BINOP + IR_TEST(0) + IR_JP */
        if (s_cg_op == IR_BINOP && s_cg_b1 >= IR_BOP_EQ &&
            s_cg_b2 != IR_T_F32) {
            unsigned char jcc = 0;
            unsigned int jlbl = 0;
            if (match_test_jp(k + 1, &jcc, &jlbl)) {
                emit_binop_ex(s_cg_b1, s_cg_b2, 1, 1,
                              jcc, jlbl);
                lhs_u8 = 0; k += 3; continue;
            }
        }

        /* Pattern 10: Direct tail-call CALL(0 stack args) + JP ret_lbl */
        if (s_cg_op == IR_CALL && fb_u16(s_cg_pos + 2 + s_cg_b1) == 0 &&
            !(fb_u8(s_cg_pos + 5 + s_cg_b1) &
              (IR_CF_VARARG | IR_CF_CALLEE)) &&
            !((s_fn_flags & IR_FN_CALLEE) && s_fn_pb > 0) &&
            !(s_fn_flags & (IR_FN_NAKED | IR_FN_BANKED)) && k + 1 < s_op_cnt) {
            unsigned int p1 = op_off(k + 1);
            if (fb_u8(p1) == IR_JP && fb_u8(p1 + 1) == IR_CC_NONE &&
                fb_u16(p1 + 2) == s_fn_ret_lbl) {
                fb_str(s_cg_pos + 1, s_strbuf, sizeof(s_strbuf));
                emit_func_epilogue(0, s_strbuf);
                lhs_u8 = 0; k += 2; continue;
            }
        }

        /* Single-opcode emission */
        switch (s_cg_op) {
        case IR_FUNC_END: {
            unsigned int rlbl = s_cg_w1;
            if (s_fn_flags & IR_FN_NAKED) {
                out_s("_L"); out_udec(rlbl); emit_colon_nl();
            } else {
                if (s_fn_main && s_fn_rty != IR_T_VOID) {
                    out_s("\tLD\tHL, 0\n");
                }
                out_s("_L"); out_udec(rlbl); emit_colon_nl();
                emit_func_epilogue(1, 0);
            }
            break;
        }
        case IR_LABEL:
            out_s("_L"); out_udec(s_cg_w1); emit_colon_nl();
            break;
        case IR_DBG_FILE:
            fb_str(s_cg_pos + 1, s_strbuf, sizeof(s_strbuf));
            out_s("\t.DBGF\t"); out_s(s_strbuf); out_c('\n');
            break;
        case IR_DBG_LINE:
            out_s("\t.DBGL\t"); out_udec(s_cg_w1); out_c('\n');
            break;
        case IR_DBG_VAR: {
            unsigned int nlen = s_cg_b1;
            unsigned int vp = s_cg_pos + 2 + nlen;
            unsigned char vty = fb_u8(vp);
            int voff = (int)(short)fb_u16(vp + 1);
            int rk = off_reg_kind(voff);
            fb_str(s_cg_pos + 1, s_strbuf, sizeof(s_strbuf));
            out_s("\t.DBGV\t"); out_s(s_strbuf); emit_comma();
            out_udec(vty); emit_comma();
            if (rk == 1) out_s("BC\n");
            else if (rk == 2) out_s("IY\n");
            else { out_dec(adj_ix_off(voff)); out_c('\n'); }
            break;
        }
        case IR_JP:
            emit_jp(s_cg_b1, s_cg_w2);
            break;
        case IR_ADJ_SP:
            emit_adj_sp((int)(short)s_cg_w1);
            break;
        case IR_SYNC_SP: {
            int aoff = (int)(short)s_cg_w1 - (int)s_sret_sz;
            if (aoff == 0) {
                out_s("\tLD\tSP, IX\n");
            } else {
                emit_ix_addr(aoff);
                out_s("\tLD\tSP, HL\n");
            }
            break;
        }
        case IR_ASM_LINE:
            fb_str(s_cg_pos + 1, s_strbuf, sizeof(s_strbuf));
            out_s(s_strbuf); out_c('\n');
            break;
        case IR_SWITCH: {
            unsigned int dl = s_cg_w1;
            unsigned int el = fb_u16(s_cg_pos + 3);
            unsigned int nc = fb_u16(s_cg_pos + 5);
            unsigned int i, cp = s_cg_pos + 7;
            if (nc > CG_MAX_SW) nc = CG_MAX_SW;
            for (i = 0; i < nc; i++) {
                s_sw_val[i] = (int)(short)fb_u16(cp);
                s_sw_lbl[i] = fb_u16(cp + 2);
                cp += 4;
            }
            emit_switch(dl, el, nc);
            break;
        }
        case IR_CONST16:
        case IR_STR_ADDR:
        case IR_FN_ADDR:
        case IR_ADDR_GLOB:
            emit_simple_load(k);
            break;
        case IR_CONST32: {
            unsigned long ul = fb_u32(s_cg_pos + 1);
            emit_ldhl_p(); out_hex4((unsigned int)(ul & 0xFFFFUL));
            out_s("\n\tLD\tDE, ");
            out_hex4((unsigned int)((ul >> 16) & 0xFFFFUL));
            out_c('\n');
            break;
        }
        case IR_ADDR_LOC:
            emit_local_addr((int)(short)s_cg_w1);
            break;
        case IR_DECL_LOC: {
            unsigned char dlf = s_cg_b1;
            unsigned char ty = s_cg_b2;
            int off = (int)(short)fb_u16(s_cg_pos + 3);
            int rk = off_reg_kind(off);
            if (is_t_long(ty)) {
                emit_push_dehl();
            } else if (rk == 1) {
                if (dlf & IR_DL_INIT) emit_store_loc(ty, off);
                if (s_use_ix) out_s("\tPUSH\tBC\n");
                s_bc_live = 1;
            } else if (rk == 2) {
                if (dlf & IR_DL_INIT) emit_store_loc(ty, off);
                if (s_use_ix) emit_push_iy();
            } else {
                emit_push_hl();
            }
            break;
        }
        case IR_REG_PARAM:
            break;
        case IR_LOAD_GLOB: {
            unsigned char ty = s_cg_b1;
            fb_str(s_cg_pos + 2, s_strbuf, sizeof(s_strbuf));
            if (is_t_long(ty)) {
                emit_ld_hlg(); out_s(s_strbuf);
                out_s(")\n\tLD\tDE, (_G_"); out_s(s_strbuf); out_s("+2)\n");
            } else {
                emit_simple_load(k);
                if (ty == IR_T_U8 || ty == IR_T_BOOL) next_u8 = 1;
                else if (ty == IR_T_S8) next_s8 = 1;
            }
            break;
        }
        case IR_STORE_GLOB: {
            unsigned char ty = s_cg_b1;
            fb_str(s_cg_pos + 2, s_strbuf, sizeof(s_strbuf));
            if (is_t_long(ty)) {
                emit_ld_g(); out_s(s_strbuf);
                out_s("), HL\n\tLD\t(_G_"); out_s(s_strbuf);
                out_s("+2), DE\n");
            } else if (is_t_char(ty)) {
                out_s("\tLD\tA, L\n\tLD\t(_G_"); out_s(s_strbuf); out_s("), A\n");
            } else {
                emit_ld_g(); out_s(s_strbuf); out_s("), HL\n");
            }
            break;
        }
        case IR_LOAD_LOC: {
            unsigned char ty = s_cg_b1;
            int off = (int)(short)s_cg_w2;
            int aoff = adj_ix_off(off);
            if (!is_t_char(ty) && !is_t_long(ty) && off_reg_kind(off) == 0 &&
                s_use_ix && !(s_fn_flags & IR_FN_BANKED) &&
                aoff >= -126 && aoff <= 125 && is_cold_slot(off)) {
                if (k + 1 < s_op_cnt && op_at(k + 1) == IR_PUSH16 &&
                    is_hl_dead_at(k + 2) &&
                    (k + 3 >= s_op_cnt ||
                     (op_at(k + 3) != IR_BINOP &&
                      op_at(k + 3) != IR_STORE_IND))) {
                    s_rt4 |= RT4_LDIXP;
                    emit_cz("ldixp");
                    emit_db_p(); out_hex2((unsigned int)aoff & 0xFFU);
                    out_c('\n');
                    k++;
                    break;
                }
            }
            emit_load_loc(ty, off);
            if (ty == IR_T_U8 || ty == IR_T_BOOL) next_u8 = 1;
            else if (ty == IR_T_S8) next_s8 = 1;
            break;
        }
        case IR_STORE_LOC:
            emit_store_loc(s_cg_b1, (int)(short)s_cg_w2);
            break;
        case IR_LOAD_IND:
            emit_ind_load(s_cg_b1);
            if (s_cg_b1 == IR_T_U8 || s_cg_b1 == IR_T_BOOL) {
                next_u8 = 1;
            } else if (s_cg_b1 == IR_T_S8) {
                next_s8 = 1;
            }
            break;
        case IR_STORE_IND: {
            unsigned char ty = s_cg_b1;
            if (is_t_long(ty)) {
                out_s("\tLD\tB, H\n\tLD\tC, L\n\tPOP\tHL\n\tLD\t(HL), C\n"
                      "\tINC\tHL\n\tLD\t(HL), B\n\tINC\tHL\n\tLD\t(HL), E\n"
                      "\tINC\tHL\n\tLD\t(HL), D\n\tLD\tH, B\n\tLD\tL, C\n");
            } else {
                out_s("\tPOP\tDE\n\tLD\tA, L\n\tLD\t(DE), A\n");
                if (!is_t_char(ty)) {
                    out_s("\tINC\tDE\n\tLD\tA, H\n\tLD\t(DE), A\n");
                }
            }
            break;
        }
        case IR_BF_LOAD:
            emit_bf_load(s_cg_b1, s_cg_b2, fb_u8(s_cg_pos + 3));
            break;
        case IR_BF_STORE:
            emit_bf_store(s_cg_b1, s_cg_b2, fb_u8(s_cg_pos + 3));
            break;
        case IR_LOAD_FAR: {
            unsigned char ty = s_cg_b1;
            if (is_t_long(ty)) {
                s_rt4 |= RT4_FLD32; emit_call("___cz_far_ld32");
            } else if (is_t_char(ty)) {
                s_rt4 |= RT4_FLD8; emit_call("___cz_far_ld8");
                if (ty == IR_T_S8) emit_sign_ext_l();
            } else {
                s_rt4 |= RT4_FLD16; emit_call("___cz_far_ld16");
            }
            break;
        }
        case IR_STORE_FAR: {
            unsigned char ty = s_cg_b1;
            if (is_t_long(ty)) {
                s_rt4 |= RT4_FST32; emit_call("___cz_far_st32");
            } else if (is_t_char(ty)) {
                s_rt4 |= RT4_FST8; emit_call("___cz_far_st8");
            } else {
                s_rt4 |= RT4_FST16; emit_call("___cz_far_st16");
            }
            break;
        }
        case IR_PUSH16:
            emit_push_hl();
            break;
        case IR_PUSH32:
            emit_push_dehl();
            break;
        case IR_POP16_DE:
            emit_pop_de();
            break;
        case IR_POP32:
            out_s("\tPOP\tHL\n\tPOP\tDE\n");
            break;
        case IR_POP_BC: {
            unsigned int i, cnt = s_cg_b1;
            for (i = 0; i < cnt; i++) {
                out_s(s_use_bc ? "\tPOP\tAF\n" : "\tPOP\tBC\n");
            }
            break;
        }
        case IR_EX_DE_HL:
            emit_ex_dehl();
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
            emit_add_hl_const(s_cg_w1);
            break;
        case IR_SUB_CONST:
            emit_sub_hl_const(s_cg_w1);
            break;
        case IR_SCALE16: {
            unsigned char in_de = s_cg_b1;
            unsigned int sz = s_cg_w2;
            if (sz > 1) {
                if (in_de) emit_ex_dehl();
                emit_scale_hl(sz);
                if (in_de) emit_ex_dehl();
            }
            break;
        }
        case IR_PTR_DIFF: {
            unsigned int esz = s_cg_w1;
            if (esz == 2) out_s("\tSRA\tH\n\tRR\tL\n");
            else if (esz == 4) {
                out_s("\tSRA\tH\n\tRR\tL\n\tSRA\tH\n\tRR\tL\n");
            } else if (esz > 1) {
                emit_spill_bc();
                emit_ex_ldhl(); out_hex4(esz); out_c('\n');
                s_rt1 |= RT_SDIV16;
                emit_cz("sdiv16");
                emit_reload_bc();
            }
            break;
        }
        case IR_WIDEN32:
            if (s_cg_b1) out_s("\tLD\tDE, 0\n");
            else out_s("\tLD\tA, H\n\tRLCA\n\tSBC\tA, A\n"
                       "\tLD\tD, A\n\tLD\tE, A\n");
            break;
        case IR_PROM_STK32:
            s_rt2 |= RT2_LPROM;
            emit_call(s_cg_b1 ? "__cz_prom_u" : "__cz_prom_s");
            break;
        case IR_NARROW: {
            unsigned char dst = s_cg_b1, src = s_cg_b2;
            if (dst == IR_T_BOOL) {
                unsigned int lbl = next_cg_lbl();
                if (src == IR_T_F32) {
                    emit_f32_nz();
                } else {
                    emit_tst_hl();
                    if (is_t_long(src)) emit_or_de();
                }
                out_s("\tJP\tZ, "); out_cg_lbl(lbl);
                out_s("\n\tLD\tHL, 1\n");
                out_cg_lbl(lbl); emit_colon_nl();
                next_u8 = 1;
            } else if (dst == IR_T_U8) {
                if (!prev_u8) emit_ld_h0();
                next_u8 = 1;
            } else if (dst == IR_T_S8) {
                if (!prev_s8) emit_sign_ext_l();
                next_s8 = 1;
            }
            break;
        }
        case IR_TEST: {
            unsigned char m = s_cg_b1;
            if (m == 2) {
                emit_f32_nz();
            } else {
                emit_tst_hl();
                if (m) emit_or_de();
            }
            break;
        }
        case IR_UNARY: {
            unsigned char uop = s_cg_b1, ty = s_cg_b2;
            if (uop == IR_UOP_NEG) {
                if (ty == IR_T_F32) {
                    s_rt3 |= RT3_FNEG;
                    emit_push_dehl();
                    emit_call("_f32_neg");
                    emit_clean_stack(4, IR_T_F32);
                } else if (is_t_long(ty)) {
                    s_rt2 |= RT2_LNEG;
                    emit_cz("lneg");
                } else {
                    out_s("\tXOR\tA\n\tSUB\tL\n\tLD\tL, A\n"
                          "\tSBC\tA, A\n\tSUB\tH\n\tLD\tH, A\n");
                }
            } else if (uop == IR_UOP_NOT) {
                out_s("\tLD\tA, L\n\tCPL\n\tLD\tL, A\n"
                      "\tLD\tA, H\n\tCPL\n\tLD\tH, A\n");
                if (is_t_long(ty)) {
                    out_s("\tLD\tA, E\n\tCPL\n\tLD\tE, A\n"
                          "\tLD\tA, D\n\tCPL\n\tLD\tD, A\n");
                }
            } else {
                unsigned int lbl = next_cg_lbl();
                if (ty == IR_T_F32) {
                    emit_f32_nz();
                } else {
                    emit_tst_hl();
                    if (is_t_long(ty)) emit_or_de();
                }
                out_s("\tLD\tHL, 1\n\tJP\tZ, "); out_cg_lbl(lbl);
                emit_nl_dechl();
                out_cg_lbl(lbl); emit_colon_nl();
            }
            break;
        }
        case IR_BINOP:
            emit_binop_ex(s_cg_b1, s_cg_b2, 1, 0, 0, 0);
            break;
        case IR_CALL: {
            unsigned int slen = s_cg_b1;
            unsigned int cln = fb_u16(s_cg_pos + 2 + slen);
            unsigned char rty = fb_u8(s_cg_pos + 4 + slen);
            unsigned char cfl = fb_u8(s_cg_pos + 5 + slen);
            fb_str(s_cg_pos + 1, s_strbuf, sizeof(s_strbuf));
            emit_spill_bc();
            if (cfl & IR_CF_VARARG) {
                emit_ldhl_p(); out_hex4(cln); out_c('\n');
            }
            out_s("\tCALL\t_"); out_s(s_strbuf); out_c('\n');
            emit_clean_stack(cln, rty);
            emit_reload_bc();
            if (rty == IR_T_U8 || rty == IR_T_BOOL) next_u8 = 1;
            break;
        }
        case IR_CALL_IND: {
            unsigned int ab = s_cg_w1;
            unsigned char rty = fb_u8(s_cg_pos + 3);
            emit_spill_bc();
            emit_ldhl_p(); out_udec(ab);
            out_s("\n\tADD\tHL, SP\n\tLD\tE, (HL)\n\tINC\tHL\n"
                  "\tLD\tD, (HL)\n\tEX\tDE, HL\n");
            s_rt1 |= RT_CALL_HL;
            emit_cz("call_hl");
            emit_clean_stack(ab + 2, rty);
            emit_reload_bc();
            break;
        }
        case IR_ZERO_LOC: {
            int zoff = (int)(short)s_cg_w1;
            unsigned int zsz = fb_u16(s_cg_pos + 3);
            if (zsz > 0) {
                unsigned int lbl = next_cg_lbl();
                emit_local_addr(zoff);
                emit_ld_bcp(); out_hex4(zsz); out_c('\n');
                out_cg_lbl(lbl);
                out_s(":\n\tLD\t(HL), 0\n\tINC\tHL\n\tDEC\tBC\n"
                      "\tLD\tA, B\n\tOR\tC\n\tJR\tNZ, ");
                out_cg_lbl(lbl); out_c('\n');
            }
            break;
        }
        case IR_STRUCT_COPY: {
            unsigned int csz = s_cg_w1;
            int keep = !is_hl_dead_step(k + 1, 0);
            emit_spill_bc();
            emit_pop_de();
            if (keep) out_s("\tPUSH\tDE\n");
            emit_ld_bcp(); out_hex4(csz);
            out_s("\n\tLDIR\n");
            if (keep) out_s("\tPOP\tHL\n");
            emit_reload_bc();
            break;
        }
        case IR_PUSH_STRUCT: {
            unsigned int psz = s_cg_w1;
            emit_spill_bc();
            out_s("\tEX\tDE, HL\n\tLD\tHL, ");
            out_hex4((unsigned int)(-(int)psz) & 0xFFFFU);
            out_s("\n\tADD\tHL, SP\n\tLD\tSP, HL\n"
                  "\tEX\tDE, HL\n\tLD\tBC, ");
            out_hex4(psz);
            out_s("\n\tLDIR\n");
            emit_reload_bc();
            break;
        }
        case IR_SRET_ADDR:
            emit_ix_addr(-(int)s_cg_w1);
            break;
        case IR_CONV_FLT:
            emit_conv_flt(s_cg_b1);
            break;
        case IR_FLT_FMT:
            s_rt3 |= RT3_FFMT;
            emit_call("_printf_float_on");
            break;
        case IR_CONST_F32: {
            unsigned long ul;
            fb_str(s_cg_pos + 1, s_strbuf, sizeof(s_strbuf));
            ul = parse_f32_str(s_strbuf);
            emit_ldde_p();
            out_hex4((unsigned int)((ul >> 16) & 0xFFFFUL));
            out_s("\n\tLD\tHL, ");
            out_hex4((unsigned int)(ul & 0xFFFFUL));
            out_c('\n');
            break;
        }
        case IR_BUILTIN_REF:
            fb_str(s_cg_pos + 1, s_strbuf, sizeof(s_strbuf));
            mark_builtin_rt(s_strbuf);
            break;
        default:
            s_ir_err = 1;
            break;
        }
        lhs_u8 = next_u8;
        lhs_s8 = next_s8;
        k++;
        if (s_ir_err || s_out.err) break;
    }
}

/* Chunked streaming fallback if a huge function exceeds CG_FBUF_SZ */
static void stream_overflow_func(unsigned char pending_op)
{
    unsigned char op = pending_op;
    s_slot_cnt = 0;
    s_bc_slot = -1; s_iy_slot = -1;
    s_use_ix = 1; s_use_iy = 0; s_use_bc = 0; s_bc_spill = 0;
    s_sret_sz = 0;
    s_fn_ret_lbl = 0xFFFFU;
    cg_far_begin_read();
    emit_func_ir(1);
    for (;;) {
        int done = 0, has_next = 0;
        unsigned char next_op = 0;
        cg_buf_reset();
        if (!buffer_one_op(op)) break;
        if (op == IR_FUNC_END) {
            done = 1;
        } else {
            while (!s_ir_err && rd_u8(&next_op) && next_op != IR_EOF) {
                if (!buffer_one_op(next_op)) {
                    if (!s_ir_err) has_next = 1;
                    break;
                }
                if (next_op == IR_FUNC_END) { done = 1; break; }
            }
        }
        if (s_op_cnt > 0) {
            cg_far_begin_read();
            emit_func_ir(0);
        }
        if (done || s_ir_err || s_out.err || !has_next) break;
        op = next_op;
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

/* Pass 1: emit .SECTION CODE per function */
static int run_pass1(const char *in_path)
{
    unsigned char op;

    if (!open_ir_stream(in_path)) return 0;
    if (s_flags & IR_FLG_Z180) out_s("; SECZ80 Pass 2 (Z180)\n");
    else out_s("; SECZ80 Pass 2\n");
    out_s("\t.SECTION\tCODE\n");

    while (rd_u8(&op) && op != IR_EOF) {
        if (op >= 0x40 && op != IR_BUILTIN_REF) {
            if (!skip_ir_op(op)) break;
            continue;
        }
        if (op == IR_BUILTIN_REF) {
            if (!rd_str(s_strbuf, sizeof(s_strbuf))) break;
            mark_builtin_rt(s_strbuf);
            continue;
        }
        if (op == IR_FUNC_BEGIN) {
            unsigned char fop;
            int ovf = 0;
            if (!rd_str(s_fn_name, sizeof(s_fn_name)) ||
                !rd_u8(&s_fn_flags) || !rd_u8(&s_fn_np) ||
                !rd_u8(&s_fn_main) || !rd_u8(&s_fn_rty) ||
                !rd_u8(&s_fn_pb)) break;
            cg_buf_reset();
            while (rd_u8(&fop) && fop != IR_EOF) {
                if (!buffer_one_op(fop)) {
                    if (!s_ir_err) { ovf = 1; stream_overflow_func(fop); }
                    break;
                }
                if (fop == IR_FUNC_END) break;
            }
            if (!ovf && !s_ir_err) {
                cg_far_begin_read();
                analyze_func();
                emit_func_ir(1);
            }
            if (s_ir_err || s_out.err) break;
            continue;
        }
        if (!skip_ir_op(op)) break;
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
                else if (*p == '@') out_s("_f32_");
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
            emit_db_p();
        } else {
            emit_comma();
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
    unsigned char has_strs = 0;

    if (!open_ir_stream(in_path)) return 0;

    emit_rt_ext_list(s_rt1,
        "~mul16 ~sdiv16 ~udiv16 ~shl16 ~asr16 ~lsr16 ~scmp ~ucmp "
        "_putchar _puts _getchar _bdos !int !uint !hex ~call_hl");
    emit_rt_ext_list(s_rt2,
        "~ladd ~lsub ~lmul ~ludiv,_CZ_LREM ~lsdiv,_CZ_LREM "
        "~lshl ~llsr ~lasr ~land,~lor,~lxor ~lucmp,~lscmp "
        "~prom_u,~prom_s ~lneg !long !ulong _inp _outp");
    emit_rt_ext_list(s_rt3,
        "@add @sub @mul @div @cmp @neg "
        "@from_int @from_uint @from_long @from_ulong "
        "@to_int @to_uint @to_long @to_ulong "
        "_printf_float_on @mul_z180");
    emit_rt_ext_list(s_rt4,
        "_~far_ld8 _~far_ld16 _~far_ld32 _~far_st8 _~far_st16 _~far_st32 "
        "~ent_ix ~ent_ixy ~ret_ix ~ret_ixy ~scmp_k ~ldix ~ldixp ~ldixa "
        "~stix ~ldix8u");
    if (s_need_argv) out_s("\t.EXTERN\t__cz_argv\n");
    if (s_need_ldix16) out_s("\t.EXTERN\t__cz_ldix16\n");
    if (s_rt_z180 & 1) out_s("\t.EXTERN\t__cz_mul16_z180\n");
    if (s_rt_z180 & 2) out_s("\t.EXTERN\t__cz_lmul_z180\n");

    emit_sec_data();

    while (rd_u8(&op) && op != IR_EOF) {
        unsigned char a, b;
        unsigned int u1;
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
            has_strs = 1;
            if (!skip_ir_op(op)) s_ir_err = 1;
            break;

        case IR_DATA_BEGIN:
            if (!rd_str(s_strbuf, sizeof(s_strbuf))) break;
            if (in_bss) { emit_sec_data(); in_bss = 0; }
            out_s("_G_"); out_s(s_strbuf); emit_colon_nl();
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
    if (has_strs && !s_ir_err && !s_out.err) {
        if (!open_ir_stream(in_path)) return 0;
        if (in_bss) emit_sec_data();
        while (rd_u8(&op) && op != IR_EOF) {
            if (op == IR_STR_DEF) {
                unsigned int u1, u2;
                if (!rd_u16(&u1) || !rd_u16(&u2)) break;
                out_s("_S"); out_udec(u1); emit_colon_nl();
                if (u2 > 0) emit_db_stream(u2);
                out_s("\tDB\t0\n");
            } else if (!skip_ir_op(op)) {
                break;
            }
            if (s_ir_err || s_out.err) break;
        }
        czf_close(&s_in, 0);
    }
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

static unsigned char cg_parse_u8(const char *s)
{
    unsigned int v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10U + (unsigned int)(*s++ - '0');
        if (v > 255U) v = 255U;
    }
    return (unsigned char)v;
}

static int run_cg(const char *in_p, const char *out_p)
{
    s_rt1 = 0; s_rt2 = 0; s_rt3 = 0; s_rt4 = 0;
    s_need_ldix16 = 0; s_rt_z180 = 0;
    s_need_argv = 0; s_cg_lbl = 0; s_ir_err = 0;
    s_cg_far_active = 0;
    cg_buf_reset();
    if (s_cg_mem_policy == CZ_MEM_FAR) {
        if (!cg_far_activate()) {
            cz_con_puts("SEZCG: -MFAR needs >=2 banks\n");
            return 1;
        }
    }
    if (!czf_open_w(&s_out, out_p)) {
        cz_con_puts("SEZCG: bad out\n");
        return 1;
    }
    if (!run_pass1(in_p) || !run_pass2(in_p)) {
        czf_close(&s_out, 0x1A);
        cz_con_puts(s_out.err ? "SEZCG: write error (disk full?)\n"
                              : "SEZCG: bad IR\n");
        return 1;
    }
    if (!czf_close(&s_out, 0x1A)) {
        cz_con_puts("SEZCG: write error (disk full?)\n");
        return 1;
    }
    cz_con_puts("SEZCG: OK -> ");
    cz_con_puts(out_p);
    cz_con_puts(s_cg_far_active ? " (FarRAM)\n" : " (TPA)\n");
    return 0;
}

typedef struct {
    const char    *name;
    unsigned char *dst;
    unsigned char  val;
} CgFlag;

static int run_cg_cli(int argc, char **argv)
{
    static const CgFlag ftab[] = {
        { "MAUTO", &s_cg_mem_policy, CZ_MEM_AUTO },
        { "MFAR",  &s_cg_mem_policy, CZ_MEM_FAR },
        { "MTPA",  &s_cg_mem_policy, CZ_MEM_TPA },
        { "MMAP",  &s_cg_mem_map,    1 },
        { 0, 0, 0 }
    };
    int i, rc;
    const char *in_p = 0, *out_p = 0;
#ifdef __CPM__
    static char s_auto_out[20];
#else
    static char s_auto_out[160];
#endif

    s_cg_mem_policy = CZ_MEM_AUTO;
    s_cg_req_banks = 0;
    s_cg_mem_map = 0;

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            const char *f = a + 1;
            const CgFlag *ft;
            if (cz_b_stricmp(f, "V") == 0 ||
                cz_b_stricmp(f, "-VERSION") == 0) {
#ifdef __CPM__
                cz_con_puts("SEZCG.COM ");
#else
                cz_con_puts("sezcg ");
#endif
                cz_con_puts(SECZ80_VER_STR);
                cz_con_putc('\n');
                return 0;
            }
            for (ft = ftab; ft->name; ft++) {
                if (cz_b_stricmp(f, ft->name) == 0) {
                    *(ft->dst) = ft->val;
                    break;
                }
            }
            if (ft->name) continue;
            if (cz_b_stricmp(f, "MBANKS") == 0 && i + 1 < argc) {
                s_cg_req_banks = cg_parse_u8(argv[++i]);
                if (s_cg_req_banks < 2) {
                    cz_con_puts("SEZCG: -MBANKS >= 2\n");
                    return 1;
                }
            } else if (cz_b_stricmp(f, "O") == 0 && i + 1 < argc) {
                out_p = argv[++i];
            }
            continue;
        }
        if (!in_p) in_p = a;
        else if (!out_p) out_p = a;
    }

    cz_far_probe(&s_cg_far, s_cg_req_banks);
    if (s_cg_mem_map || in_p) {
        unsigned char pb = (s_cg_far.max_banks >= 2) ? 2 : 0;
        cz_far_print_probe("SEZCG", &s_cg_far, s_cg_mem_policy,
                           CG_TPA_FBUF, CG_FAR_FBUF, pb);
    }
    if (s_cg_mem_map) {
        cz_far_host_free();
        return 0;
    }
    if (!in_p) {
        cz_con_puts("Usage: SEZCG [-MAUTO|-MFAR|-MTPA] FILE.IR [OUT.ASM]\n");
        cz_far_host_free();
        return 1;
    }
    if (!out_p) {
        make_default_out(in_p, s_auto_out, sizeof(s_auto_out));
        out_p = s_auto_out;
    }
    rc = run_cg(in_p, out_p);
    cz_far_host_free();
    return rc;
}

#ifdef __CPM__

static char s_cmd_buf[130];
static char *s_av[12];

int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd_buf, s_av, 12);
    int rc = run_cg_cli(ac, s_av);
    if (rc != 0) czf_erase("A:$$$.SUB");
    return rc;
}

#else /* Host Linux / POSIX */

int main(int argc, char **argv)
{
    return run_cg_cli(argc - 1, argv + 1);
}

#endif /* __CPM__ */
