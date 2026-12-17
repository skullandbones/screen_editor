/*
 * czopt_main.c - Z80/Z180 Peephole & Branch-Shortening Optimizer (SEZOPT)
 * Dual-target: Linux host (sezopt) and native CP/M-80 (SEZOPT.COM).
 *
 * Optimizations applied per function:
 *  - Leaf-function IX frame-pointer omission
 *  - PUSH HL / load / POP DE -> EX DE, HL / load (constants, locals, globals)
 *  - PUSH HL / POP DE -> EX DE, HL; redundant EX DE, HL pair removal
 *  - Constant add/sub/mul/shift strength reduction (+0..2, -1..2, mul 0..4)
 *  - Zero comparison folding (EX DE,HL / LD HL,0 / OR A / SBC HL,DE)
 *  - Redundant store-then-reload elimination (locals & globals)
 *  - Redundant JP to next label, tail-call CALL+RET -> JP, dead-code removal
 *  - Safe intra-function JP -> JR shortening (<= 28 instructions)
 */

#define CZ_IO_ONLY
#include "cz80_defs.h"
#include "cz80_far.h"
#include "cz80_ver.h"

unsigned int  g_err_count = 0;
unsigned int  g_cur_line = 1;
char          g_inc_dir[INC_DIR_MAX];

#ifdef __CPM__
#define OPT_TPA_LINES   32
#define OPT_FAR_LINES   1408
#define OPT_LINE_LEN    48
#define OPT_CACHE_SZ    32
#define OPT_CACHE_MASK  31
#else
#define OPT_TPA_LINES   4096
#define OPT_FAR_LINES   4096
#define OPT_LINE_LEN    80
#define OPT_CACHE_SZ    32
#define OPT_CACHE_MASK  31
#endif
#define OPT_PER_BNK     (CZ_FAR_BANK_SZ / OPT_LINE_LEN)

static char          s_lines[OPT_TPA_LINES][OPT_LINE_LEN];
static unsigned int  s_lslot[OPT_FAR_LINES];
static unsigned char s_slot2c[OPT_FAR_LINES];
static unsigned char s_lbl_bm[(OPT_FAR_LINES + 7) / 8];
static unsigned char s_jmp_bm[(OPT_FAR_LINES + 7) / 8];
static unsigned int  s_cslot[OPT_CACHE_SZ];
static unsigned char s_cdirty[OPT_CACHE_SZ];
static unsigned char s_cnext = 0;
static unsigned char s_last_c = 0xFFU;
static unsigned int  s_slot_hi = 0;
static unsigned int  s_nlines = 0;
static unsigned int  s_max_lines = OPT_TPA_LINES;
static unsigned int  s_far_cap = 0;
static unsigned int  s_peak_lines = 0;
static unsigned int  s_opts_applied = 0;
static CzFarInfo     s_far_info;
static unsigned char s_mem_policy = CZ_MEM_AUTO;
static unsigned char s_req_banks = 0;
static unsigned char s_mem_map = 0;
static unsigned char s_far_active = 0;
static unsigned char s_ever_far = 0;
static unsigned char s_in_runtime = 0;
static unsigned char s_z180 = 0;
static unsigned char s_is_reloc = 0;
static unsigned char s_in_bank = 0;
static unsigned char s_used_sext = 0;
static unsigned char s_used_sti = 0;
static unsigned char s_used_stde = 0;
static unsigned char s_opt2 = 0;
static unsigned int s_cj_id = 0;

static const char S_EX_DEHL[]  = "\tEX\tDE, HL";
static const char S_LD_H0[]    = "\tLD\tH, 0";
static const char S_PUSH_HL[]  = "\tPUSH\tHL";
static const char S_LD_HL_P[]  = "\tLD\tHL, ";
static const char S_POP_DE[]   = "\tPOP\tDE";
static const char S_ADD_HLDE[] = "\tADD\tHL, DE";
static const char S_POP_HL[]   = "\tPOP\tHL";
static const char S_PUSH_IY[]  = "\tPUSH\tIY";

static int is_data_or_asm(const char *s);
static unsigned int jp_target_off(const char *s);
static void fmt_hex2(char *dst, unsigned int v);
static void fmt_hex4(char *dst, unsigned int v);

#ifdef __SECZ80__
static int starts_with(const char *s, const char *pfx) __naked
{
#asm
	LD	HL, 2
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	INC	HL
	LD	A, (HL)
	INC	HL
	LD	H, (HL)
	LD	L, A
_sw_lp:
	LD	A, (DE)
	OR	A
	JR	Z, _sw_yes
	CP	(HL)
	JR	NZ, _sw_no
	INC	HL
	INC	DE
	JR	_sw_lp
_sw_yes:
	LD	HL, 1
	RET
_sw_no:
	LD	HL, 0
	RET
#endasm
}
#else
static int starts_with(const char *s, const char *pfx)
{
    while (*pfx) {
        if (*s++ != *pfx++) return 0;
    }
    return 1;
}
#endif

static int contains_str(const char *s, const char *sub)
{
    unsigned int i, j;
    for (i = 0; s[i]; i++) {
        j = 0;
        while (sub[j] && s[i + j] == sub[j]) j++;
        if (!sub[j]) return 1;
    }
    return 0;
}

static int is_label_line(const char *s)
{
    unsigned int n = cz_strlen(s);
    if (n == 0 || s[0] == '\t' || s[0] == ' ' || s[0] == ';') return 0;
    return s[n - 1] == ':';
}

static void opt_slot_io(unsigned int slot, char *buf, int is_wr)
{
    unsigned char bnk = 0;
    unsigned int rem = slot;
    while (rem >= OPT_PER_BNK) {
        rem -= OPT_PER_BNK;
        bnk++;
    }
    cz_far_rw(&s_far_info, bnk, rem * OPT_LINE_LEN, buf, OPT_LINE_LEN,
              (unsigned char)is_wr);
}

static void lbl_bm_set(unsigned int sl, int is_lbl)
{
    unsigned char m = (unsigned char)(1U << (sl & 7U));
    if (is_lbl) s_lbl_bm[sl >> 3] |= m;
    else s_lbl_bm[sl >> 3] &= (unsigned char)~m;
}

static int lbl_bm_get(unsigned int sl) CZ_IO_FAST
{
    return (s_lbl_bm[sl >> 3] & (unsigned char)(1U << (sl & 7U))) != 0;
}

static void jmp_bm_set(unsigned int sl, int is_j)
{
    unsigned char m = (unsigned char)(1U << (sl & 7U));
    if (is_j) s_jmp_bm[sl >> 3] |= m;
    else s_jmp_bm[sl >> 3] &= (unsigned char)~m;
}

static int jmp_bm_get(unsigned int sl) CZ_IO_FAST
{
    return (s_jmp_bm[sl >> 3] & (unsigned char)(1U << (sl & 7U))) != 0;
}

static void opt_print_hex2(unsigned char v)
{
    static const char hx[] = "0123456789ABCDEF";
    cz_con_putc(hx[(v >> 4) & 0x0FU]);
    cz_con_putc(hx[v & 0x0FU]);
}

static int opt_far_activate(void)
{
    unsigned int k, cap;
    unsigned char bnks, first_b, last_b;
    if (s_far_active) return 1;
    if (!s_far_info.safe_ok || s_far_info.max_banks < 1) return 0;
    cap = (unsigned int)s_far_info.max_banks * OPT_PER_BNK;
    if (cap > OPT_FAR_LINES) cap = OPT_FAR_LINES;
    if (cap <= OPT_TPA_LINES && s_mem_policy != CZ_MEM_FAR) return 0;
    bnks = (unsigned char)((cap + OPT_PER_BNK - 1U) / OPT_PER_BNK);
    if (bnks > s_far_info.max_banks) bnks = s_far_info.max_banks;
    first_b = s_far_info.app_first;
    last_b = (unsigned char)(first_b + bnks - 1U);
    cz_con_puts("SEZOPT: Activating Far RAM [");
    opt_print_hex2(first_b);
    cz_con_puts("h..");
    opt_print_hex2(last_b);
    cz_con_puts("h=Lines ");
    cz_con_udec((unsigned int)bnks * 32U);
    cz_con_puts("K] (MD0 untouched)\n");

    s_far_cap = cap;
    s_max_lines = cap;
    for (k = 0; k < cap; k++) {
        if (k >= s_nlines) s_lslot[k] = k;
        s_slot2c[k] = 0xFFU;
    }
    for (k = 0; k < OPT_CACHE_SZ; k++) {
        s_cslot[k] = 0xFFFFU;
        s_cdirty[k] = 0;
    }
    for (k = 0; k < s_nlines; k++) {
        unsigned int sl = s_lslot[k];
        if (sl < OPT_CACHE_SZ) {
            s_cslot[sl] = sl;
            s_cdirty[sl] = 1;
            s_slot2c[sl] = (unsigned char)sl;
        } else {
            opt_slot_io(sl, s_lines[sl], 1);
        }
    }
    s_slot_hi = s_nlines;
    s_cnext = 0;
    s_last_c = 0xFFU;
    s_far_active = 1;
    s_ever_far = 1;
    return 1;
}

static void opt_reset_buf(void)
{
    unsigned int k;
    unsigned int lim = s_slot_hi;
    if (s_nlines > lim) lim = s_nlines;
    if (lim == 0) lim = s_max_lines;
    if (lim > s_max_lines) lim = s_max_lines;
    for (k = 0; k < lim; k++) {
        s_lslot[k] = k;
        if (s_far_active) s_slot2c[k] = 0xFFU;
    }
    for (k = 0; k < (lim + 7U) / 8U; k++) {
        s_lbl_bm[k] = 0;
        s_jmp_bm[k] = 0;
    }
    if (s_far_active) {
        for (k = 0; k < OPT_CACHE_SZ; k++) {
            s_cslot[k] = 0xFFFFU;
            s_cdirty[k] = 0;
        }
        s_cnext = 0;
        s_last_c = 0xFFU;
    }
    s_nlines = 0;
    s_slot_hi = 0;
}

static char *opt_get_slot(unsigned int slot, int dirty, int skip_rd)
{
    unsigned char c;
    if (!s_far_active) return s_lines[slot];
    c = s_slot2c[slot];
    if (c != 0xFFU) {
        if (dirty) s_cdirty[c] = 1;
        s_last_c = c;
        return s_lines[c];
    }
    c = s_cnext;
    if (c == s_last_c) c = (unsigned char)((c + 1U) & OPT_CACHE_MASK);
    s_cnext = (unsigned char)((c + 1U) & OPT_CACHE_MASK);
    if (s_cslot[c] != 0xFFFFU) {
        if (s_cdirty[c]) opt_slot_io(s_cslot[c], s_lines[c], 1);
        s_slot2c[s_cslot[c]] = 0xFFU;
    }
    if (!skip_rd) opt_slot_io(slot, s_lines[c], 0);
    s_cslot[c] = slot;
    s_cdirty[c] = (unsigned char)(dirty ? 1 : 0);
    s_slot2c[slot] = c;
    s_last_c = c;
    return s_lines[c];
}

static char *get_l(unsigned int idx) CZ_IO_FAST
{
    return opt_get_slot(s_lslot[idx], 0, 0);
}

static char *get_lm(unsigned int idx) CZ_IO_FAST
{
    return opt_get_slot(s_lslot[idx], 1, 0);
}

static void set_s(char *dst, const char *s)
{
    cz_strcpy(dst, s, OPT_LINE_LEN);
}

static void set_l(unsigned int idx, const char *s)
{
    unsigned int sl = s_lslot[idx];
    if (sl >= s_slot_hi) s_slot_hi = sl + 1U;
    lbl_bm_set(sl, is_label_line(s));
    jmp_bm_set(sl, s[0] == '\t' && (s[1] == 'J' || s[1] == 'R'));
    cz_strcpy(opt_get_slot(sl, 1, 1), s, OPT_LINE_LEN);
}

static int eq_s(const char *a, const char *b)
{
    return cz_strcmp(a, b) == 0;
}

static int eq_l(unsigned int idx, const char *s)
{
    return idx < s_nlines && cz_strcmp(get_l(idx), s) == 0;
}

static int sw_l(unsigned int idx, const char *pfx)
{
    return idx < s_nlines && starts_with(get_l(idx), pfx);
}

static int is_lbl_eq(unsigned int idx, const char *lbl)
{
    unsigned int tl;
    const char *s;
    if (idx >= s_nlines) return 0;
    if (!lbl_bm_get(s_lslot[idx])) return 0;
    s = get_l(idx);
    tl = cz_strlen(lbl);
    return starts_with(s, lbl) && s[tl] == ':' && s[tl + 1] == 0;
}

static int is_jp_cc(unsigned int idx)
{
    return idx < s_nlines && sw_l(idx, "\tJP\t") &&
           jp_target_off(get_l(idx)) >= 7;
}

static void fmt_op_hex(char *dst, const char *pfx, unsigned int v, int is4)
{
    unsigned int pl = cz_strlen(pfx);
    set_s(dst, pfx);
    if (is4) fmt_hex4(dst + pl, v);
    else fmt_hex2(dst + pl, v & 0xFFU);
}

static void fmt_jp_cc(char *dst, const char *cc_jp, int inv, const char *tgt)
{
    static const char * const ccs[4] = {
        "\tJP\tZ, ", "\tJP\tNZ, ", "\tJP\tC, ", "\tJP\tNC, "
    };
    unsigned int idx = (cc_jp[4] == 'Z') ? 0 :
                       (cc_jp[4] == 'C') ? 2 :
                       (cc_jp[5] == 'Z') ? 1 : 3;
    unsigned int pl;
    if (inv) idx ^= 1;
    set_s(dst, ccs[idx]);
    pl = cz_strlen(dst);
    cz_strcpy(dst + pl, tgt, OPT_LINE_LEN - pl);
}

static int eq_seq(unsigned int idx, const char *seq)
{
    const char *p = seq;
    while (*p) {
        const char *s;
        if (idx >= s_nlines) return 0;
        s = get_l(idx++);
        while (*p && *p != '\n') {
            if (*s++ != *p++) return 0;
        }
        if (*s != 0) return 0;
        if (*p == '\n') p++;
    }
    return 1;
}

static void del_lines(unsigned int idx, unsigned int cnt)
{
    unsigned int i;
    if (idx + cnt > s_nlines) cnt = s_nlines - idx;
    while (cnt--) {
        unsigned int freed = s_lslot[idx];
        for (i = idx; i + 1 < s_nlines; i++) {
            s_lslot[i] = s_lslot[i + 1];
        }
        s_lslot[--s_nlines] = freed;
    }
    s_opts_applied++;
}

static int ins_line(unsigned int idx, const char *s)
{
    unsigned int i, slot;
    if (s_nlines >= s_max_lines) return 0;
    slot = s_lslot[s_nlines];
    for (i = s_nlines; i > idx; i--) s_lslot[i] = s_lslot[i - 1];
    s_lslot[idx] = slot;
    set_l(idx, s);
    s_nlines++;
    if (s_nlines > s_peak_lines) s_peak_lines = s_nlines;
    s_opts_applied++;
    return 1;
}

static int repl_lines(unsigned int idx, unsigned int del_n, const char *seq)
{
    unsigned int add_n = 1, k = 0;
    const char *p = seq;
    char tmp[OPT_LINE_LEN];
    while (*p) { if (*p == '\n') add_n++; p++; }
    if (s_nlines + add_n - del_n > s_max_lines) return 0;
    if (del_n > add_n) del_lines(idx + add_n, del_n - add_n);
    p = seq;
    while (*p) {
        unsigned int n = 0;
        while (*p && *p != '\n') {
            if (n + 1 < OPT_LINE_LEN) tmp[n++] = *p;
            p++;
        }
        tmp[n] = 0;
        if (*p == '\n') p++;
        if (k < del_n) set_l(idx + k, tmp);
        else ins_line(idx + k, tmp);
        k++;
    }
    s_opts_applied++;
    return (int)add_n;
}

static int parse_hex_tok(const char *p, unsigned int *out_val)
{
    unsigned int v = 0;
    if (p[0] < '0' || p[0] > '9') return 0;
    while ((*p >= '0' && *p <= '9') || (*p >= 'A' && *p <= 'F')) {
        unsigned int d = (*p <= '9') ? (unsigned int)(*p - '0')
                                     : (unsigned int)(*p - 'A' + 10);
        v = (v << 4) | d;
        p++;
    }
    if (*p != 'H' || p[1] != 0) return 0;
    if (out_val) *out_val = v;
    return 1;
}

static int is_const_ld_hl(const char *s, unsigned int *out_val)
{
    if (!starts_with(s, S_LD_HL_P)) return 0;
    return parse_hex_tok(s + 8, out_val);
}

static void fmt_idx_disp(char *dst, const char *pfx, char reg, int off,
                         const char *sfx)
{
    char nb[8];
    unsigned int n = 0, p, uv;
    set_s(dst, pfx);
    p = cz_strlen(dst);
    dst[p++] = '('; dst[p++] = 'I'; dst[p++] = reg;
    if (off < 0) {
        dst[p++] = '-';
        uv = (unsigned int)(-off);
    } else {
        dst[p++] = '+';
        uv = (unsigned int)off;
    }
    if (uv == 0) nb[n++] = '0';
    while (uv > 0) { nb[n++] = (char)('0' + (uv % 10)); uv /= 10; }
    while (n > 0) dst[p++] = nb[--n];
    dst[p++] = ')';
    cz_strcpy(dst + p, sfx, OPT_LINE_LEN - p);
}

static int is_local_ld_hl(unsigned int i)
{
    if (i + 1 >= s_nlines) return 0;
    if ((sw_l(i, "\tLD\tL, (IX") &&
         (sw_l(i + 1, "\tLD\tH, (IX") ||
          eq_l(i + 1, S_LD_H0))) ||
        (sw_l(i, "\tLD\tL, (IY") &&
         (sw_l(i + 1, "\tLD\tH, (IY") ||
          eq_l(i + 1, S_LD_H0)))) return 1;
    if (eq_seq(i, "\tLD\tH, B\n\tLD\tL, C")) return 1;
    if (eq_seq(i, "\tPUSH\tIY\n\tPOP\tHL")) return 1;
    if ((eq_l(i, "\tCALL\t__cz_ldix") ||
         eq_l(i, "\tCALL\t__cz_ldix8u")) &&
        sw_l(i + 1, "\tDB\t0")) return 1;
    return 0;
}

static void fmt_cj_lbl(char *dst, unsigned int id, int with_colon)
{
    char nb[8];
    unsigned int n = 0, p = 0;
    dst[p++] = '_'; dst[p++] = 'L'; dst[p++] = 'c'; dst[p++] = 'j';
    if (id == 0) nb[n++] = '0';
    while (id > 0) { nb[n++] = (char)('0' + (id % 10)); id /= 10; }
    while (n > 0) dst[p++] = nb[--n];
    if (with_colon) dst[p++] = ':';
    dst[p] = 0;
}

static void fmt_hex2(char *dst, unsigned int v)
{
    static const char hx[] = "0123456789ABCDEF";
    dst[0] = '0';
    dst[1] = hx[(v >> 4) & 0x0F];
    dst[2] = hx[v & 0x0F];
    dst[3] = 'H';
    dst[4] = 0;
}

static void fmt_hex4(char *dst, unsigned int v)
{
    static const char hx[] = "0123456789ABCDEF";
    dst[0] = '0';
    dst[1] = hx[(v >> 12) & 0x0F];
    dst[2] = hx[(v >> 8) & 0x0F];
    dst[3] = hx[(v >> 4) & 0x0F];
    dst[4] = hx[v & 0x0F];
    dst[5] = 'H';
    dst[6] = 0;
}

static int is_inline_db_arg(unsigned int i)
{
    if (i == 0) return 0;
    if (sw_l(i, "\tDB\t0") && cz_strlen(get_l(i)) <= 8 &&
        (sw_l(i - 1, "\tCALL\t__cz_ldix") ||
         sw_l(i - 1, "\tCALL\t__cz_stix"))) return 1;
    if (sw_l(i, "\tDW\t") &&
        eq_l(i - 1, "\tCALL\t__cz_ldix16")) return 1;
    return 0;
}

static int sw_list(const char *s, const char *lst)
{
    while (*lst) {
        const char *a = s;
        while (*lst && *lst != '|' && *a == *lst) { a++; lst++; }
        if (*lst == '|' || !*lst) return 1;
        while (*lst && *lst != '|') lst++;
        if (*lst == '|') lst++;
    }
    return 0;
}

static unsigned int insn_max_bytes(const char *s)
{
    static const char mb3[] =
        "LD\tHL, |LD\tDE, |LD\tBC, |LD\t(_|LD\tA, (_|"
        "IN0\t|OUT0\t|TST\t|MLT\t|JP\t|CALL\t";
    static const char mb2[] =
        "JR\t|DJNZ\t|CP\t|AND\t|OR\t0|SUB\t0|ADD\tA, 0|DW\t|"
        "XOR\t0|XOR\t8|BIT\t|SRL\t|SRA\t|SLA\t|RR\t|RL\t|"
        "SBC\tHL|ADC\tHL|LD\tA, 0|LD\tH, 0|LD\tL, 0|LD\tB, 0|"
        "LD\tC, 0|LD\tD, 0|LD\tE, 0|LD\t(HL), ";
    if (s[0] != '\t') return 0;
    if (starts_with(s, "\t.DBG")) return 0;
    if (starts_with(s, "\tDB\t0") && cz_strlen(s) <= 8) return 1;
    if (contains_str(s, "IX") || contains_str(s, "IY")) return 4;
    if (sw_list(s + 1, mb3)) return 3;
    if (sw_list(s + 1, mb2)) return 2;
    return 1;
}

static int is_global_ld_hl(const char *s)
{
    return starts_with(s, "\tLD\tHL, (_G_") ||
           starts_with(s, "\tLD\tHL, _G_") ||
           starts_with(s, "\tLD\tHL, _S");
}

static int is_sext_l(unsigned int i)
{
    return i + 3 < s_nlines &&
           eq_seq(i, "\tLD\tA, L\n\tRLCA\n\tSBC\tA, A\n\tLD\tH, A");
}

static int is_hl_clobber(unsigned int i)
{
    const char *s;
    if (i >= s_nlines) return 0;
    s = get_l(i);
    if (starts_with(s, S_LD_HL_P) || eq_s(s, S_POP_HL)) {
        return 1;
    }
    if (i + 1 < s_nlines) {
        const char *n = get_l(i + 1);
        if (eq_s(s, "\tLD\tH, B") &&
            eq_s(n, "\tLD\tL, C")) return 1;
        if (eq_s(s, S_PUSH_IY) &&
            eq_s(n, S_POP_HL)) return 1;
        if (starts_with(s, "\tLD\tA, (_G_") &&
            eq_s(n, "\tLD\tL, A")) return 1;
        if (starts_with(s, "\tLD\tL, (IX") &&
            (starts_with(n, "\tLD\tH, (IX") ||
             eq_s(n, S_LD_H0) ||
             eq_s(n, "\tLD\tA, L"))) return 1;
    }
    return 0;
}

static unsigned int jp_target_off(const char *s)
{
    if (!starts_with(s, "\tJP\t") && !starts_with(s, "\tJR\t")) return 0;
    if (starts_with(s + 4, "_L")) return 4;
    if (starts_with(s + 4, "Z, _L") || starts_with(s + 4, "C, _L")) return 7;
    if (starts_with(s + 4, "NZ, _L") || starts_with(s + 4, "NC, _L")) return 8;
    return 0;
}

static int is_hl_dead_step(unsigned int i, unsigned int depth)
{
    const char *s;
    if (i >= s_nlines || depth > 8) return 0;
    if (is_hl_clobber(i)) return 1;
    s = get_l(i);
    if (is_label_line(s) || starts_with(s, "\t.DBG")) {
        return is_hl_dead_step(i + 1, depth + 1);
    }
    if (starts_with(s, "\tLD\t(IX") && !contains_str(s, "), L") &&
        !contains_str(s, "), H")) {
        return is_hl_dead_step(i + 1, depth + 1);
    }
    if ((starts_with(s, "\tINC\t(IX") || starts_with(s, "\tDEC\t(IX") ||
         eq_s(s, "\tINC\tBC") || eq_s(s, "\tDEC\tBC") ||
         eq_s(s, "\tINC\tIY") || eq_s(s, "\tDEC\tIY") ||
         starts_with(s, "\tLD\tBC, ") || starts_with(s, "\tLD\tIY, ") ||
         starts_with(s, "\tLD\tDE, "))) {
        return is_hl_dead_step(i + 1, depth + 1);
    }
    if (i + 1 < s_nlines &&
        (eq_s(s, "\tXOR\tA") || starts_with(s, "\tLD\tA, 0")) &&
        sw_l(i + 1, "\tLD\t(_G_")) {
        return is_hl_dead_step(i + 2, depth + 1);
    }
    if (starts_with(s, "\tJP\t_L") || starts_with(s, "\tJR\t_L")) {
        char tgt[24];
        unsigned int k;
        cz_strcpy(tgt, s + 4, sizeof(tgt));
        for (k = 0; k + 1 < s_nlines; k++) {
            if (is_lbl_eq(k, tgt)) {
                return is_hl_dead_step(k + 1, depth + 1);
            }
        }
    }
    return 0;
}

static int is_hl_dead(unsigned int i)
{
    return is_hl_dead_step(i, 0);
}

static int is_lbl_hl_dead(const char *lbl)
{
    char lbuf[24];
    unsigned int k;
    cz_strcpy(lbuf, lbl, sizeof(lbuf));
    for (k = 0; k + 1 < s_nlines; k++) {
        if (is_lbl_eq(k, lbuf)) {
            return is_hl_dead_step(k + 1, 1);
        }
    }
    return 0;
}

static int dead_branch(unsigned int ji)
{
    const char *lp = get_l(ji);
    unsigned int off = jp_target_off(lp);
    if (!off) return 0;
    if (ji + 1 < s_nlines && !is_hl_dead(ji + 1)) return 0;
    lp = get_l(ji);
    return is_lbl_hl_dead(lp + off);
}

static int parse_de_u8(const char *s, unsigned int *out_v)
{
    unsigned int h1, h2;
    if (!starts_with(s, "\tLD\tDE, 000")) return 0;
    if (s[11] >= '0' && s[11] <= '9') h1 = (unsigned int)(s[11] - '0');
    else if (s[11] >= 'A' && s[11] <= 'F') h1 = (unsigned int)(s[11] - 'A' + 10);
    else return 0;
    if (s[12] >= '0' && s[12] <= '9') h2 = (unsigned int)(s[12] - '0');
    else if (s[12] >= 'A' && s[12] <= 'F') h2 = (unsigned int)(s[12] - 'A' + 10);
    else return 0;
    if (s[13] != 'H' || s[14] != 0) return 0;
    *out_v = (h1 << 4) | h2;
    return 1;
}

static int opt_iy_field(unsigned int i)
{
    unsigned int j = i + 2, off = 0, dv;
    char *l0 = get_lm(i);
    if (i + 2 >= s_nlines ||
        !eq_s(l0, S_PUSH_IY) ||
        !eq_l(i + 1, S_POP_HL)) return 0;
    if (j + 1 < s_nlines &&
        parse_de_u8(get_l(j), &dv) && dv <= 125 &&
        eq_l(j + 1, S_ADD_HLDE)) {
        off = dv;
        j += 2;
    } else {
        while (j < s_nlines && off < 4 &&
               eq_l(j, "\tINC\tHL")) {
            off++;
            j++;
        }
    }
    if (j + 3 < s_nlines && off <= 125 &&
        eq_l(j, "\tLD\tE, (HL)") &&
        eq_l(j + 1, "\tINC\tHL") &&
        eq_l(j + 2, "\tLD\tD, (HL)") &&
        eq_l(j + 3, S_EX_DEHL)) {
        fmt_idx_disp(l0, "\tLD\tL, ", 'Y', (int)off, "");
        fmt_idx_disp(get_lm(i + 1), "\tLD\tH, ", 'Y', (int)(off + 1), "");
        del_lines(i + 2, (j + 4) - (i + 2));
        return 1;
    }
    if (j + 1 < s_nlines && off <= 126 &&
        eq_l(j, "\tLD\tL, (HL)") &&
        eq_l(j + 1, S_LD_H0)) {
        fmt_idx_disp(l0, "\tLD\tL, ", 'Y', (int)off, "");
        set_l(i + 1, S_LD_H0);
        del_lines(i + 2, (j + 2) - (i + 2));
        return 1;
    }
    if (j + 2 < s_nlines && off <= 126 &&
        eq_l(j, "\tLD\tA, (HL)") &&
        (eq_l(j + 1, "\tOR\tA") ||
         sw_l(j + 1, "\tCP\t") ||
         eq_l(j + 1, "\tXOR\t080H")) &&
        (sw_l(j + 2, "\tJP\t") ||
         sw_l(j + 2, "\tJR\t"))) {
        fmt_idx_disp(l0, "\tLD\tA, ", 'Y', (int)off, "");
        del_lines(i + 1, j - i);
        return 1;
    }
    if (j < s_nlines && off <= 126 &&
        sw_l(j, "\tLD\t(HL), ") &&
        get_l(j)[10] >= '0' && get_l(j)[10] <= '9' &&
        is_hl_dead(j + 1)) {
        char imm[12];
        cz_strcpy(imm, get_l(j) + 8, sizeof(imm));
        fmt_idx_disp(get_lm(i), "\tLD\t", 'Y', (int)off, imm);
        del_lines(i + 1, j - i);
        return 1;
    }
    return 0;
}

static unsigned int count_lbl_refs(const char *lbl)
{
    char lbuf[24];
    unsigned int k, cnt = 0;
    cz_strcpy(lbuf, lbl, sizeof(lbuf));
    for (k = 0; k < s_nlines; k++) {
        const char *s = get_l(k);
        if (is_lbl_eq(k, lbuf)) {
            cnt++;
        } else {
            unsigned int off = jp_target_off(s);
            if (off && cz_strcmp(s + off, lbuf) == 0) cnt++;
            else if (starts_with(s, "\tDW\t") && cz_strcmp(s + 4, lbuf) == 0) {
                cnt++;
            }
        }
    }
    return cnt;
}

static void opt_leaf_ix(void)
{
    unsigned int i;
    unsigned int ret_idx;

    if (s_nlines < 7) return;
    if (!is_label_line(get_l(0))) return;
    if (!eq_l(1, "\tPUSH\tIX") ||
        !eq_l(2, "\tLD\tIX, 0") ||
        !eq_l(3, "\tADD\tIX, SP")) {
        return;
    }
    ret_idx = s_nlines - 3;
    if (!eq_l(ret_idx, "\tLD\tSP, IX") ||
        !eq_l(ret_idx + 1, "\tPOP\tIX") ||
        !eq_l(ret_idx + 2, "\tRET")) {
        return;
    }
    for (i = 4; i < ret_idx; i++) {
        if (contains_str(get_l(i), "IX") ||
            contains_str(get_l(i), "SP") ||
            eq_l(i, ";#asm")) {
            return;
        }
    }
    /* Leaf function uses neither IX nor SP adjustments: strip frame! */
    del_lines(ret_idx, 2);
    del_lines(1, 3);
}

static void opt_peephole(int full_fn)
{
    unsigned int i = 0, v;
    int in_asm = 0;

    while (i < s_nlines) {
        char *l0 = get_lm(i);
        char c1;

        if (eq_s(l0, ";#asm")) {
            in_asm = 1;
            i++;
            continue;
        }
        if (eq_s(l0, ";#endasm")) {
            in_asm = 0;
            i++;
            continue;
        }
        if (in_asm || l0[0] != '\t') {
            i++;
            continue;
        }
        c1 = l0[1];

        if (c1 == 'P') {
            /* Rule 1: PUSH HL / POP DE -> EX DE, HL */
            if (i + 1 < s_nlines &&
                eq_seq(i, "\tPUSH\tHL\n\tPOP\tDE")) {
                set_s(l0, S_EX_DEHL);
                del_lines(i + 1, 1);
                goto matched;
            }

            /* Rule 1b: POP DE / EX DE, HL / (POP DE | LD DE,) -> POP HL */
            if (i + 2 < s_nlines &&
                eq_seq(i, "\tPOP\tDE\n\tEX\tDE, HL") &&
                (eq_l(i + 2, S_POP_DE) ||
                 sw_l(i + 2, "\tLD\tDE, "))) {
                set_s(l0, S_POP_HL);
                del_lines(i + 1, 1);
                goto matched;
            }

            /* Rule 2: PUSH HL / LD HL, imm|global / POP DE */
            if (i + 2 < s_nlines &&
                eq_s(l0, S_PUSH_HL) &&
                (is_const_ld_hl(get_l(i + 1), 0) ||
                 is_global_ld_hl(get_l(i + 1))) &&
                eq_l(i + 2, S_POP_DE)) {
                set_s(l0, S_EX_DEHL);
                del_lines(i + 2, 1);
                goto matched;
            }

            /* Rule 3: PUSH HL / LD L,(IX+d) / LD H,(IX+d+1) / POP DE */
            if (i + 3 < s_nlines &&
                eq_s(l0, S_PUSH_HL) &&
                is_local_ld_hl(i + 1) &&
                eq_l(i + 3, S_POP_DE)) {
                set_s(l0, S_EX_DEHL);
                del_lines(i + 3, 1);
                goto matched;
            }
            /* Rule 3c: PUSH HL / global byte load / POP DE -> EX DE, HL */
            if (i + 4 < s_nlines &&
                eq_s(l0, S_PUSH_HL) &&
                sw_l(i + 1, "\tLD\tA, (_G_") &&
                eq_seq(i + 2, "\tLD\tL, A\n\tLD\tH, 0\n\tPOP\tDE")) {
                set_s(l0, S_EX_DEHL);
                del_lines(i + 4, 1);
                goto matched;
            }
            if (i + 7 < s_nlines &&
                eq_s(l0, S_PUSH_HL) &&
                sw_l(i + 1, "\tLD\tA, (_G_") &&
                eq_seq(i + 2, "\tLD\tL, A\n\tRLCA\n\tSBC\tA, A\n\tLD\tH, A\n"
                              "\tPOP\tDE")) {
                set_s(l0, S_EX_DEHL);
                del_lines(i + 6, 1);
                goto matched;
            }
            /* Rule 3b: PUSH HL / POP IY / PUSH IY / POP HL -> drop reload */
            if (i + 3 < s_nlines &&
                eq_seq(i, "\tPUSH\tHL\n\tPOP\tIY\n\tPUSH\tIY\n\tPOP\tHL")) {
                del_lines(i + 2, 2);
                goto matched;
            }
            if (i + 3 < s_nlines &&
                eq_seq(i, "\tPUSH\tIY\n\tPOP\tHL\n\tPUSH\tHL\n\tPOP\tIY")) {
                del_lines(i + 2, 2);
                goto matched;
            }
            /* Rule 3e: PUSH IY / POP HL / PUSH HL / <hl_dead> -> PUSH IY */
            if (i + 3 < s_nlines &&
                eq_seq(i, "\tPUSH\tIY\n\tPOP\tHL\n\tPUSH\tHL") &&
                is_hl_dead(i + 3)) {
                del_lines(i + 1, 2);
                goto matched;
            }
            /* Rule 3g: PUSH BC / load HL / POP DE / ADD HL, DE -> load / ADD HL, BC */
            if (eq_s(l0, "\tPUSH\tBC")) {
                if (i + 3 < s_nlines &&
                    (is_const_ld_hl(get_l(i + 1), 0) ||
                     is_global_ld_hl(get_l(i + 1))) &&
                    eq_seq(i + 2, "\tPOP\tDE\n\tADD\tHL, DE")) {
                    set_l(i + 3, "\tADD\tHL, BC");
                    del_lines(i + 2, 1);
                    del_lines(i, 1);
                    goto matched;
                }
                if (i + 5 < s_nlines &&
                    sw_l(i + 1, "\tLD\tA, (_G_") &&
                    eq_seq(i + 2, "\tLD\tL, A\n\tLD\tH, 0\n\tPOP\tDE\n"
                                  "\tADD\tHL, DE")) {
                    set_l(i + 5, "\tADD\tHL, BC");
                    del_lines(i + 4, 1);
                    del_lines(i, 1);
                    goto matched;
                }
            }
            /* Rule 3f: Dead post-inc save PUSH HL / INC|DEC / LD (_G),HL /
             *          POP DE / EX DE, HL / <hl_dead> */
            if (i + 5 < s_nlines &&
                eq_s(l0, S_PUSH_HL) &&
                (eq_l(i + 1, "\tINC\tHL") ||
                 eq_l(i + 1, "\tDEC\tHL")) &&
                sw_l(i + 2, "\tLD\t(_G_") &&
                contains_str(get_l(i + 2), "), HL") &&
                eq_seq(i + 3, "\tPOP\tDE\n\tEX\tDE, HL") &&
                is_hl_dead(i + 5)) {
                del_lines(i + 3, 2);
                del_lines(i, 1);
                goto matched;
            }
            /* Rule 3h: IY-indexed struct field loads and immediate byte store */
            if (opt_iy_field(i)) goto matched;
        } else if (c1 == 'E' && i + 1 < s_nlines && eq_s(l0, S_EX_DEHL)) {
            char *l1 = get_lm(i + 1);
            /* Rule 4: EX DE, HL / EX DE, HL -> delete both */
            if (eq_s(l1, S_EX_DEHL)) {
                del_lines(i, 2);
                goto matched;
            }
            /* Rule 4d: EX DE, HL / LD HL, (_G_x) / EX DE, HL -> LD DE */
            if (i + 2 < s_nlines &&
                starts_with(l1, "\tLD\tHL, (_G_") &&
                eq_l(i + 2, S_EX_DEHL)) {
                l1[4] = 'D';
                l1[5] = 'E';
                del_lines(i + 2, 1);
                del_lines(i, 1);
                goto matched;
            }
            if (i + 2 < s_nlines && is_const_ld_hl(l1, &v)) {
                char *l2 = get_lm(i + 2);
                /* Rule 4b: EX DE,HL / LD HL,imm / LD A,L / LD (DE),A */
                if (i + 4 < s_nlines &&
                    eq_seq(i + 2, "\tLD\tA, L\n\tLD\t(DE), A") &&
                    !eq_l(i + 4, "\tINC\tDE") &&
                    is_hl_dead(i + 4)) {
                    fmt_op_hex(get_lm(i), "\tLD\t(HL), ", v, 0);
                    del_lines(i + 1, 3);
                    goto matched;
                }
                /* Rules 4c & 5: EX DE, HL / LD HL, imm / ADD HL, DE */
                if (eq_s(l2, S_ADD_HLDE)) {
                    if (v == 0) {
                        del_lines(i, 3);
                    } else if (v == 1) {
                        set_s(l0, "\tINC\tHL");
                        del_lines(i + 1, 2);
                    } else if (v == 2) {
                        set_s(l0, "\tINC\tHL");
                        set_s(l1, "\tINC\tHL");
                        del_lines(i + 2, 1);
                    } else {
                        l1[4] = 'D';
                        l1[5] = 'E';
                        del_lines(i, 1);
                    }
                    goto matched;
                }
                /* Rule 6: Constant sub (1, 2) */
                if (i + 4 < s_nlines && (v == 1 || v == 2) &&
                    eq_seq(i + 2, "\tEX\tDE, HL\n\tOR\tA\n\tSBC\tHL, DE")) {
                    set_s(l0, "\tDEC\tHL");
                    if (v == 1) {
                        del_lines(i + 1, 4);
                    } else {
                        set_s(l1, "\tDEC\tHL");
                        del_lines(i + 2, 3);
                    }
                    goto matched;
                }
                /* Rules 7 & 7b: Zero / imm comparison folding */
                if (i + 4 < s_nlines &&
                    eq_seq(i + 2, "\tOR\tA\n\tSBC\tHL, DE") &&
                    !eq_l(i + 7, "\tSBC\tHL, DE")) {
                    if (v == 0 &&
                        (eq_l(i + 4, "\tLD\tHL, 1") ||
                         sw_l(i + 4, "\tJP\tZ, _L") ||
                         sw_l(i + 4, "\tJP\tNZ, _L"))) {
                        set_s(l0, "\tLD\tA, H");
                        set_s(l1, "\tOR\tL");
                        del_lines(i + 2, 2);
                        goto matched;
                    }
                    if (v != 0 &&
                        (sw_l(i + 4, "\tJP\tZ, _L") ||
                         sw_l(i + 4, "\tJP\tNZ, _L"))) {
                        l1[4] = 'D';
                        l1[5] = 'E';
                        del_lines(i, 1);
                        goto matched;
                    }
                }
                /* Rule 8: Constant multiply strength reduction */
                if (eq_s(l2, "\tCALL\t__cz_mul16") ||
                    eq_s(l2, "\tCALL\t__cz_mul16_z180")) {
                    if (v == 0) {
                        set_s(l0, "\tLD\tHL, 00000H");
                        del_lines(i + 1, 2);
                        goto matched;
                    } else if (v == 1) {
                        del_lines(i, 3);
                        goto matched;
                    } else if (v == 2 || v == 4 || v == 8) {
                        set_s(l0, "\tADD\tHL, HL");
                        if (v == 2) del_lines(i + 1, 2);
                        else {
                            set_s(l1, "\tADD\tHL, HL");
                            if (v == 4) del_lines(i + 2, 1);
                            else { set_s(l2, "\tADD\tHL, HL"); s_opts_applied++; }
                        }
                        goto matched;
                    } else if (v == 256) {
                        set_s(l0, "\tLD\tH, L");
                        set_s(l1, "\tLD\tL, 0");
                        del_lines(i + 2, 1);
                        goto matched;
                    }
                }
                /* Rule 8b: Power-of-two unsigned div/mod strength reduction */
                if (eq_s(l2, "\tCALL\t__cz_udiv16")) {
                    if (eq_l(i + 3, S_EX_DEHL)) {
                        if (v == 256) {
                            set_s(l0, S_LD_H0);
                            del_lines(i + 1, 3);
                            goto matched;
                        }
                        if (v >= 2 && v <= 128 && (v & (v - 1)) == 0) {
                            set_s(l0, "\tLD\tA, L");
                            fmt_op_hex(l1, "\tAND\t", v - 1, 0);
                            set_s(l2, "\tLD\tL, A");
                            set_l(i + 3, S_LD_H0);
                            s_opts_applied++;
                            goto matched;
                        }
                    } else if (v == 2) {
                        repl_lines(i, 3, "\tSRL\tH\n\tRR\tL");
                        goto matched;
                    } else if (v == 256) {
                        repl_lines(i, 3, "\tLD\tL, H\n\tLD\tH, 0");
                        goto matched;
                    }
                }
                /* Rule 9: Constant shift strength reduction */
                if (eq_s(l2, "\tCALL\t__cz_shl16") &&
                    (v == 1 || v == 2 || v == 3 || v == 8)) {
                    if (v == 8) repl_lines(i, 3, "\tLD\tH, L\n\tLD\tL, 0");
                    else if (v == 1) repl_lines(i, 3, "\tADD\tHL, HL");
                    else if (v == 2)
                        repl_lines(i, 3, "\tADD\tHL, HL\n\tADD\tHL, HL");
                    else repl_lines(i, 3,
                                    "\tADD\tHL, HL\n\tADD\tHL, HL\n\tADD\tHL, HL");
                    goto matched;
                }
                if (eq_s(l2, "\tCALL\t__cz_lsr16") && (v == 1 || v == 8)) {
                    repl_lines(i, 3, (v == 8) ? "\tLD\tL, H\n\tLD\tH, 0"
                                              : "\tSRL\tH\n\tRR\tL");
                    goto matched;
                }
                if (eq_s(l2, "\tCALL\t__cz_asr16") && v == 1) {
                    repl_lines(i, 3, "\tSRA\tH\n\tRR\tL");
                    goto matched;
                }
            }
        } else if (c1 == 'L') {
            /* Rule 10: Redundant global store-then-reload */
            if (i + 1 < s_nlines &&
                starts_with(l0, "\tLD\t(_G_") &&
                contains_str(l0, "), HL") &&
                sw_l(i + 1, "\tLD\tHL, (_G_")) {
                /* Compare variable name after (_G_ */
                const char *a = l0 + 8;
                const char *b = get_l(i + 1) + 12;
                unsigned int k = 0;
                while (a[k] && a[k] != ')' && a[k] == b[k]) k++;
                if (a[k] == ')' && b[k] == ')' && b[k + 1] == 0) {
                    del_lines(i + 1, 1);
                    goto matched;
                }
            }

            /* Rule 10e: Redundant 8-bit global store-then-reload */
            if (i + 1 < s_nlines &&
                starts_with(l0, "\tLD\t(_G_") &&
                contains_str(l0, "), A") &&
                sw_l(i + 1, "\tLD\tA, (_G_")) {
                const char *a = l0 + 8;
                const char *b = get_l(i + 1) + 11;
                unsigned int k = 0;
                while (a[k] && a[k] != ')' && a[k] == b[k]) k++;
                if (a[k] == ')' && b[k] == ')' && b[k + 1] == 0) {
                    del_lines(i + 1, 1);
                    goto matched;
                }
            }
            /* Rule 10v: Drop redundant LD HL,(_G) / LD A,(_G) across cmp+JP */
            if (i + 5 < s_nlines &&
                starts_with(l0, "\tLD\tHL, (_G_") &&
                eq_l(i + 1, "\tLD\tA, L") &&
                sw_l(i + 2, "\tSUB\t0") &&
                eq_l(i + 3, "\tOR\tH") &&
                jp_target_off(get_l(i + 4))) {
                if (cz_strcmp(l0, get_l(i + 5)) == 0) {
                    del_lines(i + 5, 1);
                    goto matched;
                }
                if (full_fn) {
                    const char *p4 = get_l(i + 4);
                    char tb[24];
                    unsigned int k;
                    cz_strcpy(tb, p4 + jp_target_off(p4), sizeof(tb));
                    if (count_lbl_refs(tb) == 2) {
                        for (k = 1; k + 1 < s_nlines; k++) {
                            if (is_lbl_eq(k, tb)) {
                                if ((sw_l(k - 1, "\tJP\t_L") ||
                                     sw_l(k - 1, "\tJP\t__cz_r") ||
                                     eq_l(k - 1, "\tRET")) &&
                                    cz_strcmp(get_l(i), get_l(k + 1)) == 0) {
                                    del_lines(k + 1, 1);
                                    goto matched;
                                }
                                break;
                            }
                        }
                    }
                }
            }
            if (i + 3 < s_nlines &&
                starts_with(l0, "\tLD\tA, (_G_") &&
                sw_l(i + 1, "\tCP\t0") &&
                jp_target_off(get_l(i + 2)) &&
                cz_strcmp(l0, get_l(i + 3)) == 0) {
                del_lines(i + 3, 1);
                goto matched;
            }
            /* Rule 10u: LD L,(HL) / [LD H,0] / LD A,L / (OR A|CP|XOR 80H) */
            if (i + 3 < s_nlines &&
                eq_s(l0, "\tLD\tL, (HL)")) {
                unsigned int h0 = (eq_l(i + 1, S_LD_H0));
                unsigned int b = i + 1 + h0;
                if (b + 2 < s_nlines &&
                    eq_l(b, "\tLD\tA, L")) {
                    unsigned int ji = 0;
                    if ((eq_l(b + 1, "\tOR\tA") ||
                         sw_l(b + 1, "\tCP\t")) &&
                        jp_target_off(get_l(b + 2))) {
                        ji = b + 2;
                    } else if (b + 3 < s_nlines &&
                               eq_l(b + 1, "\tXOR\t80H") &&
                               sw_l(b + 2, "\tCP\t") &&
                               jp_target_off(get_l(b + 3))) {
                        ji = b + 3;
                    }
                    if (ji && dead_branch(ji)) {
                        set_l(i, "\tLD\tA, (HL)");
                        del_lines(i + 1, 1 + h0);
                        goto matched;
                    }
                }
            }
            /* Rule 10d: Redundant LD L, A / LD A, L -> drop LD A, L */
            if (eq_seq(i, "\tLD\tL, A\n\tLD\tA, L")) {
                del_lines(i + 1, 1);
                goto matched;
            }
            /* Rule 10c: Duplicate or dead sign-ext (LD A,L/RLCA/SBC/LD H,A) */
            if (is_sext_l(i)) {
                if (is_sext_l(i + 4)) {
                    del_lines(i + 4, 4);
                    goto matched;
                }
                if (eq_l(i + 4, S_LD_H0)) {
                    del_lines(i, 4);
                    goto matched;
                }
                if (eq_l(i + 4, "\tLD\tA, L") && sw_l(i + 5, "\tLD\t(_G_") &&
                    contains_str(get_l(i + 5), "), A") && is_hl_dead(i + 6)) {
                    del_lines(i, 4);
                    goto matched;
                }
                if (eq_seq(i + 4, "\tPOP\tDE\n\tLD\tA, L\n\tLD\t(DE), A") &&
                    is_hl_dead(i + 7)) {
                    del_lines(i, 4);
                    goto matched;
                }
                if ((eq_l(i + 4, "\tLD\tA, L") &&
                     (sw_l(i + 5, "\tCP\t") || eq_l(i + 5, "\tOR\tA")) &&
                     dead_branch(i + 6)) ||
                    (eq_seq(i + 4, "\tLD\tA, L\n\tXOR\t80H") &&
                     sw_l(i + 6, "\tCP\t") && dead_branch(i + 7)) ||
                    (eq_l(i + 4, "\tBIT\t7, L") && dead_branch(i + 5))) {
                    del_lines(i, 4);
                    goto matched;
                }
            }
            /* Rule 10c2: 3-line RLCA / SBC A, A / LD H, A after LD L, A */
            if (eq_seq(i, "\tLD\tL, A\n\tRLCA\n\tSBC\tA, A\n\tLD\tH, A") &&
                ((eq_l(i + 4, "\tLD\tA, L") &&
                  (sw_l(i + 5, "\tCP\t") || eq_l(i + 5, "\tOR\tA")) &&
                  dead_branch(i + 6)) ||
                 (eq_seq(i + 4, "\tLD\tA, L\n\tXOR\t80H") &&
                  sw_l(i + 6, "\tCP\t") && dead_branch(i + 7)))) {
                del_lines(i, 5);
                goto matched;
            }
            /* Rule 16a: Fold LD HL,1 / JP cc,_L5.. / DEC HL / _L5..: /
             *           LD A,H / OR L / JP Z|NZ, _L2 -> JP [!]cc, _L2 */
            if (eq_s(l0, "\tLD\tHL, 1") && is_jp_cc(i + 1) &&
                eq_l(i + 2, "\tDEC\tHL") &&
                eq_seq(i + 4, "\tLD\tA, H\n\tOR\tL") &&
                (sw_l(i + 6, "\tJP\tZ, _L") ||
                 sw_l(i + 6, "\tJP\tNZ, _L"))) {
                const char *p1 = get_l(i + 1);
                char l1[24];
                cz_strcpy(l1, p1 + jp_target_off(p1), sizeof(l1));
                if (starts_with(l1, "_L5") && is_lbl_eq(i + 3, l1) &&
                    count_lbl_refs(l1) == 2) {
                    const char *p6 = get_l(i + 6);
                    int inv = (p6[4] == 'Z');
                    char l2[24], j1[OPT_LINE_LEN];
                    cz_strcpy(l2, p6 + jp_target_off(p6), sizeof(l2));
                    cz_strcpy(j1, get_l(i + 1), sizeof(j1));
                    fmt_jp_cc(get_lm(i), j1, inv, l2);
                    del_lines(i + 1, 6);
                    goto matched;
                }
            }
            /* Rule 16b: Fold 1/0 or 0/1 short-circuit materialization before
             *           LD A,H / OR L / JP Z|NZ, _L7 */
            if (i + 7 < s_nlines &&
                is_const_ld_hl(l0, &v) && v <= 1 &&
                sw_l(i + 1, "\tJP\t_L") &&
                is_label_line(get_l(i + 2)) &&
                is_const_ld_hl(get_l(i + 3), &v) && v <= 1 &&
                is_label_line(get_l(i + 4)) &&
                eq_seq(i + 5, "\tLD\tA, H\n\tOR\tL") &&
                (sw_l(i + 7, "\tJP\tZ, _L") ||
                 sw_l(i + 7, "\tJP\tNZ, _L"))) {
                unsigned int v1 = 0, v2 = 0;
                char l_dn[24];
                unsigned int dl;
                cz_strcpy(l_dn, get_l(i + 1) + 4, sizeof(l_dn));
                dl = cz_strlen(l_dn);
                is_const_ld_hl(get_l(i), &v1);
                is_const_ld_hl(get_l(i + 3), &v2);
                if (v1 != v2 && starts_with(get_l(i + 4), l_dn) &&
                    get_l(i + 4)[dl] == ':' && get_l(i + 4)[dl + 1] == 0 &&
                    count_lbl_refs(l_dn) == 2) {
                    int br_z = (get_l(i + 7)[4] == 'Z');
                    const char *l7 = br_z ? (get_l(i + 7) + 7)
                                          : (get_l(i + 7) + 8);
                    char jtgt[32];
                    cz_strcpy(jtgt, "\tJP\t", sizeof(jtgt));
                    cz_strcpy(jtgt + 4, l7, sizeof(jtgt) - 4);
                    if ((v1 == 1 && br_z) || (v1 == 0 && !br_z)) {
                        /* v1 falls through to _L9, v2 jumps to _L7 */
                        set_l(i + 3, jtgt);
                        del_lines(i + 5, 3);
                        del_lines(i, 1);
                    } else {
                        /* v1 jumps to _L7, v2 falls through to _L9 */
                        set_l(i + 1, jtgt);
                        del_lines(i + 5, 3);
                        del_lines(i + 3, 1);
                        del_lines(i, 1);
                    }
                    goto matched;
                }
            }
            /* Rule 10p: Global u8 dead post-inc/dec -> LD HL, _G_x / INC (HL) */
            if (i + 9 < s_nlines &&
                starts_with(l0, "\tLD\tA, (_G_") &&
                eq_seq(i + 1, "\tLD\tL, A\n\tLD\tH, 0\n\tPUSH\tHL") &&
                (eq_l(i + 4, "\tINC\tHL") ||
                 eq_l(i + 4, "\tDEC\tHL"))) {
                unsigned int off = 5;
                if (eq_l(i + off, S_LD_H0)) off++;
                if (i + off + 4 < s_nlines &&
                    eq_l(i + off, "\tLD\tA, L") &&
                    sw_l(i + off + 1, "\tLD\t(_G_") &&
                    contains_str(get_l(i + off + 1), "), A") &&
                    eq_l(i + off + 2, S_POP_DE) &&
                    eq_l(i + off + 3, S_EX_DEHL) &&
                    is_hl_dead(i + off + 4)) {
                    const char *a = get_l(i) + 8;
                    const char *b = get_l(i + off + 1) + 5;
                    unsigned int k = 0;
                    while (a[k] && a[k] != ')' && a[k] == b[k]) k++;
                    if (a[k] == ')' && b[k] == ')') {
                        char hbuf[OPT_LINE_LEN];
                        unsigned int p = 0;
                        cz_strcpy(hbuf, S_LD_HL_P, sizeof(hbuf));
                        p = 8;
                        for (k = 0; a[k] && a[k] != ')' && p + 2 < sizeof(hbuf);
                             k++) hbuf[p++] = a[k];
                        hbuf[p] = 0;
                        set_s(l0, hbuf);
                        set_l(i + 1, (get_l(i + 4)[1] == 'I') ? "\tINC\t(HL)"
                                                          : "\tDEC\t(HL)");
                        del_lines(i + 2, off + 2);
                        goto matched;
                    }
                }
            }
            /* Rule 10q: Global u8 load followed by CP or 8-bit SBC compare */
            if (i + 4 < s_nlines &&
                starts_with(l0, "\tLD\tA, (_G_") &&
                eq_seq(i + 1, "\tLD\tL, A\n\tLD\tH, 0")) {
                unsigned int cv = 0;
                if (sw_l(i + 3, "\tCP\t") &&
                    (sw_l(i + 4, "\tJP\t") ||
                     sw_l(i + 4, "\tJR\t")) &&
                    (i + 5 >= s_nlines || is_hl_dead(i + 5))) {
                    del_lines(i + 1, 2);
                    goto matched;
                }
                if (i + 6 < s_nlines &&
                    parse_de_u8(get_l(i + 3), &cv) &&
                    eq_seq(i + 4, "\tOR\tA\n\tSBC\tHL, DE") &&
                    is_jp_cc(i + 6)) {
                    fmt_op_hex(get_lm(i + 1), "\tCP\t", cv, 0);
                    del_lines(i + 2, 4);
                    goto matched;
                }
                if (i + 4 < s_nlines &&
                    sw_l(i + 3, "\tLD\t(_G_") &&
                    contains_str(get_l(i + 3), "), A") &&
                    is_hl_dead(i + 4)) {
                    del_lines(i + 1, 2);
                    goto matched;
                }
                if (i + 5 < s_nlines &&
                    eq_seq(i + 3, "\tLD\tA, H\n\tOR\tL") &&
                    (sw_l(i + 5, "\tJP\tZ, _L") ||
                     sw_l(i + 5, "\tJP\tNZ, _L")) &&
                    (i + 6 >= s_nlines || is_hl_dead(i + 6))) {
                    set_l(i + 1, "\tOR\tA");
                    del_lines(i + 2, 3);
                    goto matched;
                }
            }
            /* Rule 10r: Fold LD HL, _G_x / LD DE, imm / ADD HL, DE */
            if (i + 2 < s_nlines &&
                starts_with(l0, "\tLD\tHL, _G_") &&
                sw_l(i + 1, "\tLD\tDE, 0") &&
                eq_l(i + 2, S_ADD_HLDE)) {
                unsigned int l0n = cz_strlen(l0);
                unsigned int dlen = cz_strlen(get_l(i + 1) + 8);
                if (l0n + 1 + dlen < OPT_LINE_LEN) {
                    l0[l0n] = '+';
                    cz_strcpy(l0 + l0n + 1, get_l(i + 1) + 8,
                              OPT_LINE_LEN - l0n - 1);
                    del_lines(i + 1, 2);
                    goto matched;
                }
            }
            /* Rule 10s: Dead LD H, 0 before LD A, L / LD (_G_x), A */
            if (i + 3 < s_nlines &&
                eq_seq(i, "\tLD\tH, 0\n\tLD\tA, L") &&
                sw_l(i + 2, "\tLD\t(_G_") &&
                contains_str(get_l(i + 2), "), A") &&
                is_hl_dead(i + 3)) {
                del_lines(i, 1);
                goto matched;
            }
            /* Rule 10g: LD HL, imm (<256) / LD H, 0 -> drop LD H, 0 */
            if (i + 1 < s_nlines &&
                is_const_ld_hl(l0, &v) && v <= 0xFFU &&
                eq_l(i + 1, S_LD_H0)) {
                del_lines(i + 1, 1);
                goto matched;
            }
            /* Rule 10h: LD HL, imm / INC|DEC HL -> folded LD HL, imm+-1 */
            if (is_const_ld_hl(l0, &v) &&
                (eq_l(i + 1, "\tINC\tHL") ||
                 eq_l(i + 1, "\tDEC\tHL"))) {
                v = (get_l(i + 1)[1] == 'I') ? ((v + 1U) & 0xFFFFU)
                                            : ((v - 1U) & 0xFFFFU);
                fmt_op_hex(l0, S_LD_HL_P, v, 1);
                del_lines(i + 1, 1);
                goto matched;
            }
            /* Rule 10i: LD HL, imm / unary neg -> LD HL, -imm */
            if (is_const_ld_hl(l0, &v) &&
                eq_seq(i + 1, "\tXOR\tA\n\tSUB\tL\n\tLD\tL, A\n\tSBC\tA, A\n"
                              "\tSUB\tH\n\tLD\tH, A")) {
                fmt_op_hex(l0, S_LD_HL_P, (0U - v) & 0xFFFFU, 1);
                del_lines(i + 1, 6);
                goto matched;
            }
            /* Rule 10j: LD HL, imm / LD A, L / LD (_G_x), A / <hl_clob>
             *           -> XOR A (or LD A, imm8) / LD (_G_x), A */
            if (is_const_ld_hl(l0, &v) &&
                eq_l(i + 1, "\tLD\tA, L") &&
                sw_l(i + 2, "\tLD\t(_G_") &&
                contains_str(get_l(i + 2), "), A") &&
                is_hl_dead(i + 3)) {
                l0 = get_lm(i);
                if ((v & 0xFFU) == 0) set_s(l0, "\tXOR\tA");
                else fmt_op_hex(l0, "\tLD\tA, ", v, 0);
                del_lines(i + 1, 1);
                goto matched;
            }
            /* Rule 10k: LD HL, X / PUSH HL / LD HL, X -> drop dup LD HL, X */
            if (i + 2 < s_nlines &&
                (is_const_ld_hl(l0, 0) || is_global_ld_hl(l0)) &&
                eq_l(i + 1, S_PUSH_HL) &&
                cz_strcmp(l0, get_l(i + 2)) == 0) {
                del_lines(i + 2, 1);
                goto matched;
            }
            /* Rule 10l: LD L, A / LD H, 0 / LD A, L -> drop LD A, L */
            if (i + 2 < s_nlines &&
                eq_seq(i, "\tLD\tL, A\n\tLD\tH, 0\n\tLD\tA, L")) {
                del_lines(i + 2, 1);
                goto matched;
            }
            /* Rule 10m: LD H, B / LD L, C / PUSH HL / <hl_dead> -> PUSH BC */
            if (i + 3 < s_nlines &&
                eq_seq(i, "\tLD\tH, B\n\tLD\tL, C\n\tPUSH\tHL") &&
                is_hl_dead(i + 3)) {
                set_l(i, "\tPUSH\tBC");
                del_lines(i + 1, 2);
                goto matched;
            }
            /* Rule 10n: Signed < 0 / >= 0 via BIT 7, H */
            if (i + 6 < s_nlines &&
                eq_seq(i, "\tLD\tA, H\n\tXOR\t80H\n\tLD\tH, A\n"
                          "\tLD\tDE, 08000H\n\tOR\tA\n\tSBC\tHL, DE") &&
                (sw_l(i + 6, "\tJP\tC, _L") ||
                 sw_l(i + 6, "\tJP\tNC, _L")) &&
                (i + 7 >= s_nlines ||
                 (!sw_l(i + 7, "\tJP\tZ, ") &&
                  !sw_l(i + 7, "\tJP\tNZ, ")))) {
                char jbuf[32];
                if (get_l(i + 6)[4] == 'C') {
                    cz_strcpy(jbuf, "\tJP\tNZ, ", sizeof(jbuf));
                    cz_strcpy(jbuf + 8, get_l(i + 6) + 7, sizeof(jbuf) - 8);
                } else {
                    cz_strcpy(jbuf, "\tJP\tZ, ", sizeof(jbuf));
                    cz_strcpy(jbuf + 7, get_l(i + 6) + 8, sizeof(jbuf) - 7);
                }
                set_s(l0, "\tBIT\t7, H");
                set_l(i + 1, jbuf);
                del_lines(i + 2, 5);
                goto matched;
            }
            /* Rule 10o: Sign-ext L then eq/ne compare vs 0..127 -> CP imm8 */
            if (is_sext_l(i) && i + 7 < s_nlines &&
                sw_l(i + 4, "\tLD\tDE, 000") &&
                eq_seq(i + 5, "\tOR\tA\n\tSBC\tHL, DE") &&
                (sw_l(i + 7, "\tJP\tZ, _L") ||
                 sw_l(i + 7, "\tJP\tNZ, _L"))) {
                const char *hp = get_l(i + 4) + 11;
                unsigned int h1 = 0, h2 = 0, ok = 1;
                if (hp[0] >= '0' && hp[0] <= '7') {
                    h1 = (unsigned int)(hp[0] - '0');
                } else ok = 0;
                if (hp[1] >= '0' && hp[1] <= '9') {
                    h2 = (unsigned int)(hp[1] - '0');
                } else if (hp[1] >= 'A' && hp[1] <= 'F') {
                    h2 = (unsigned int)(hp[1] - 'A' + 10);
                } else ok = 0;
                if (ok && hp[2] == 'H' && hp[3] == 0) {
                    char cbuf[20];
                    cz_strcpy(cbuf, "\tCP\t", sizeof(cbuf));
                    fmt_hex2(cbuf + 4, (h1 << 4) | h2);
                    set_l(i + 1, cbuf);
                    del_lines(i + 2, 5);
                    goto matched;
                }
            }
            /* Rule 10b: Dead load, duplicate store, redundant reg moves */
            if (i + 1 < s_nlines &&
                is_const_ld_hl(l0, 0) &&
                (is_const_ld_hl(get_l(i + 1), 0) ||
                 is_global_ld_hl(get_l(i + 1)))) {
                del_lines(i, 1);
                goto matched;
            }
            if (i + 1 < s_nlines &&
                starts_with(l0, "\tLD\t(_G_") &&
                cz_strcmp(l0, get_l(i + 1)) == 0) {
                del_lines(i + 1, 1);
                goto matched;
            }
            if (i + 1 < s_nlines &&
                eq_seq(i, "\tLD\tA, L\n\tLD\tL, A")) {
                del_lines(i + 1, 1);
                goto matched;
            }
            if (i + 3 < s_nlines &&
                eq_seq(i, "\tLD\tB, H\n\tLD\tC, L\n\tLD\tH, B\n\tLD\tL, C")) {
                del_lines(i + 2, 2);
                goto matched;
            }
            if (i + 3 < s_nlines &&
                eq_seq(i, "\tLD\tH, B\n\tLD\tL, C\n\tLD\tB, H\n\tLD\tC, L")) {
                del_lines(i + 2, 2);
                goto matched;
            }

            /* Rule 15: Z180 TST peephole when A is dead after branch */
            if (s_z180 && i + 3 < s_nlines &&
                starts_with(l0, "\tLD\tA, ") &&
                sw_l(i + 1, "\tAND\t0") &&
                (sw_l(i + 2, "\tJP\tZ, _L") ||
                 sw_l(i + 2, "\tJP\tNZ, _L")) &&
                (sw_l(i + 3, "\tLD\tA, ") ||
                 eq_l(i + 3, "\tXOR\tA") ||
                 sw_l(i + 3, S_LD_HL_P) ||
                 eq_l(i + 3, "\tRET"))) {
                char tmp[OPT_LINE_LEN];
                cz_strcpy(tmp, "\tTST\t", OPT_LINE_LEN);
                cz_strcpy(tmp + 5, get_l(i + 1) + 5, OPT_LINE_LEN - 5);
                set_l(i + 1, tmp);
                s_opts_applied++;
                goto matched;
            }

            /* Rule 15b: Z180 TST preserves A; drop redundant LD A, r */
            if (s_z180 && i + 3 < s_nlines &&
                starts_with(l0, "\tLD\tA, ") && l0[7] != '(' &&
                sw_l(i + 1, "\tTST\t0") &&
                (sw_l(i + 2, "\tJP\tZ, _L") ||
                 sw_l(i + 2, "\tJP\tNZ, _L")) &&
                eq_l(i + 3, l0)) {
                del_lines(i + 3, 1);
                goto matched;
            }

            /* Rule 11: Redundant local store-then-reload */
            if (i + 3 < s_nlines &&
                starts_with(l0, "\tLD\t(IX") &&
                contains_str(l0, "), L") &&
                sw_l(i + 1, "\tLD\t(IX") &&
                contains_str(get_l(i + 1), "), H") &&
                sw_l(i + 2, "\tLD\tL, (IX") &&
                sw_l(i + 3, "\tLD\tH, (IX")) {
                const char *d1 = l0 + 4;
                const char *d2 = get_l(i + 2) + 7;
                unsigned int k = 0;
                while (d1[k] && d1[k] != ')' && d1[k] == d2[k]) k++;
                if (d1[k] == ')' && d2[k] == ')') {
                    del_lines(i + 2, 2);
                    goto matched;
                }
            }
        } else if (c1 == 'J') {
            /* Rule 12c: Inverted conditional branch over JP:
             *   JP cc, _L1 / JP _L2 / _L1: -> JP !cc, _L2 / _L1: */
            if (is_jp_cc(i) && sw_l(i + 1, "\tJP\t_L")) {
                const char *l1 = l0 + jp_target_off(l0);
                if (is_lbl_eq(i + 2, l1)) {
                    char nb[32];
                    fmt_jp_cc(nb, l0, 1, get_l(i + 1) + 4);
                    set_s(l0, nb);
                    del_lines(i + 1, 1);
                    goto matched;
                }
            }
            /* Rule 12: JP _Lx immediately followed by _Lx: */
            if (starts_with(l0, "\tJP\t_L") && is_lbl_eq(i + 1, l0 + 4)) {
                del_lines(i, 1);
                goto matched;
            }

            /* Rule 12b: Leaf JP _Lret -> RET when _Lret: is followed by RET */
            if (full_fn && s_nlines >= 2 && starts_with(l0, "\tJP\t_L") &&
                is_lbl_eq(s_nlines - 2, l0 + 4) &&
                eq_l(s_nlines - 1, "\tRET")) {
                set_s(l0, "\tRET");
                s_opts_applied++;
                goto matched;
            }

            /* Rule 14a: Dead code immediately after unconditional JP */
            if (i + 1 < s_nlines &&
                starts_with(l0, "\tJP\t_L") &&
                !is_label_line(get_l(i + 1)) &&
                !is_data_or_asm(get_l(i + 1)) &&
                get_l(i + 1)[0] != ';') {
                del_lines(i + 1, 1);
                goto matched;
            }
        } else if (c1 == 'C') {
            /* Rule 13: Tail-call CALL _fn / RET -> JP _fn (never __callee!) */
            if (!s_in_bank && i + 1 < s_nlines &&
                starts_with(l0, "\tCALL\t_") &&
                !starts_with(l0, "\tCALL\t__") &&
                eq_l(i + 1, "\tRET") &&
                (i == 0 ||
                 (!sw_l(i - 1, "\tPUSH\t") &&
                  !sw_l(i - 1, "\tDB\t")))) {
                char tmp[OPT_LINE_LEN];
                cz_strcpy(tmp, "\tJP\t", OPT_LINE_LEN);
                cz_strcpy(tmp + 4, l0 + 6, OPT_LINE_LEN - 4);
                set_s(l0, tmp);
                del_lines(i + 1, 1);
                goto matched;
            }
        } else if (c1 == 'R') {
            /* Rule 14b: Dead code immediately after RET */
            if (i + 1 < s_nlines &&
                eq_s(l0, "\tRET") &&
                !is_label_line(get_l(i + 1)) &&
                !is_data_or_asm(get_l(i + 1)) &&
                get_l(i + 1)[0] != ';') {
                del_lines(i + 1, 1);
                goto matched;
            }
        }

        i++;
        continue;
matched:
        {
            unsigned int back = 4;
            while (back > 0 && i > 0 &&
                   !eq_l(i - 1, ";#endasm")) {
                i--;
                back--;
            }
        }
    }
}

static char up_ch(char c)
{
    return (c >= 'a' && c <= 'z') ? (char)(c - 32) : c;
}

static int is_ws_or_end(char c)
{
    return c == 0 || c == ' ' || c == '\t';
}

static int is_data_or_asm(const char *s)
{
    char a, b, c, d;
    if (eq_s(s, ";#asm") || eq_s(s, ";#endasm") ||
        starts_with(s, "\t.DBG")) return 1;
    while (*s == ' ' || *s == '\t') s++;
    a = up_ch(s[0]);
    if (a == 'D') {
        b = up_ch(s[1]);
        if ((b == 'B' || b == 'W' || b == 'D' || b == 'S') &&
            is_ws_or_end(s[2])) {
            return 1;
        }
        if (b == 'E' && up_ch(s[2]) == 'F') {
            d = up_ch(s[3]);
            if ((d == 'B' || d == 'W' || d == 'S') && is_ws_or_end(s[4])) {
                return 1;
            }
        }
    } else if (a == 'O') {
        b = up_ch(s[1]);
        c = up_ch(s[2]);
        if (b == 'R' && c == 'G' && is_ws_or_end(s[3])) return 1;
    }
    return 0;
}

static void opt_shorten_jumps(void)
{
    unsigned int i, j, k;
    char tgt[24];
    unsigned int tl;

    for (i = 0; i < s_nlines; i++) {
        const char *l;
        const char *tp;
        if (!jmp_bm_get(s_lslot[i])) continue;
        l = get_l(i);
        if (!starts_with(l, "\tJP\t")) continue;
        if (starts_with(l + 4, "_L")) {
            tp = l + 4;
        } else if (starts_with(l + 4, "Z, _L") ||
                   starts_with(l + 4, "C, _L")) {
            tp = l + 7;
        } else if (starts_with(l + 4, "NZ, _L") ||
                   starts_with(l + 4, "NC, _L")) {
            tp = l + 8;
        } else {
            continue;
        }
        cz_strcpy(tgt, tp, sizeof(tgt));
        tl = cz_strlen(tgt);
        for (j = 0; j < s_nlines; j++) {
            const char *lj;
            if (!lbl_bm_get(s_lslot[j])) continue;
            lj = get_l(j);
            if (is_label_line(lj) &&
                starts_with(lj, tgt) &&
                lj[tl] == ':' && lj[tl + 1] == 0) {
                unsigned int lo = (j > i) ? i : j;
                unsigned int hi = (j > i) ? j : i;
                unsigned int bytes = 0;
                int safe = 1;
                for (k = lo; k <= hi; k++) {
                    const char *lk = get_l(k);
                    if (is_data_or_asm(lk) && !is_inline_db_arg(k)) {
                        safe = 0;
                        break;
                    }
                    bytes += insn_max_bytes(lk);
                    if (bytes > 118) {
                        safe = 0;
                        break;
                    }
                }
                if (safe) {
                    get_lm(i)[2] = 'R'; /* \tJP\t -> \tJR\t */
                    s_opts_applied++;
                }
                break;
            }
        }
    }
}

static int is_tail_term(const char *s)
{
    return eq_s(s, "\tRET") || starts_with(s, "\tJP\t_L") ||
           eq_s(s, "\tJP\t__cz_ret_ix") ||
           eq_s(s, "\tJP\t__cz_ret_ixy");
}

static int is_mergeable_insn(const char *s)
{
    if (s[0] != '\t' || is_label_line(s) || is_data_or_asm(s)) return 0;
    if (starts_with(s, "\tJR\t") || starts_with(s, "\tDJNZ\t") ||
        starts_with(s, "\tCALL\t__cz_ldix") ||
        starts_with(s, "\tCALL\t__cz_stix")) return 0;
    return 1;
}

static void opt_cross_jump(void)
{
    unsigned int i, j;
    int in_asm = 0, has_asm = 0;

    for (i = 0; i < s_nlines; i++) {
        if (eq_l(i, ";#asm")) { has_asm = 1; break; }
    }
    for (i = 0; i < s_nlines; i++) {
        char c1;
        if (has_asm) {
            if (eq_l(i, ";#asm")) { in_asm = 1; continue; }
            if (eq_l(i, ";#endasm")) { in_asm = 0; continue; }
        }
        if (in_asm || !jmp_bm_get(s_lslot[i]) || !is_tail_term(get_l(i))) {
            continue;
        }
        c1 = get_l(i)[1];

        for (j = i + 3; j < s_nlines; j++) {
            unsigned int ml = 0;
            if (!jmp_bm_get(s_lslot[j]) || get_l(j)[1] != c1 ||
                cz_strcmp(get_l(i), get_l(j)) != 0) {
                continue;
            }
            if (has_asm) {
                int j_asm = 0;
                unsigned int k;
                for (k = i; k <= j; k++) {
                    if (eq_l(k, ";#asm")) { j_asm = 1; break; }
                }
                if (j_asm) continue;
            }
            while (ml < 10 && i > ml && j > ml && (i < j - ml - 1) &&
                   is_mergeable_insn(get_l(i - 1 - ml)) &&
                   is_mergeable_insn(get_l(j - 1 - ml)) &&
                   cz_strcmp(get_l(i - 1 - ml), get_l(j - 1 - ml)) == 0) {
                ml++;
            }
            if (ml >= 2) {
                char lbl[24], jcmd[32];
                unsigned int dst_start = j - ml;
                if (dst_start > 0 && is_label_line(get_l(dst_start - 1))) {
                    unsigned int ln = cz_strlen(get_l(dst_start - 1));
                    if (ln >= sizeof(lbl)) ln = sizeof(lbl) - 1;
                    cz_strcpy(lbl, get_l(dst_start - 1), ln);
                    lbl[ln - 1] = 0;
                } else {
                    char ldef[24];
                    if (s_nlines + 1 >= s_max_lines) continue;
                    s_cj_id++;
                    fmt_cj_lbl(lbl, s_cj_id, 0);
                    fmt_cj_lbl(ldef, s_cj_id, 1);
                    if (!ins_line(dst_start, ldef)) continue;
                }
                cz_strcpy(jcmd, "\tJP\t", sizeof(jcmd));
                cz_strcpy(jcmd + 4, lbl, sizeof(jcmd) - 4);
                set_l(i - ml, jcmd);
                del_lines(i - ml + 1, ml);
                i = i - ml;
                break;
            }
        }
    }
}

static void opt_u8_ld_hl(void)
{
    /* Compact remaining LD A, (_G_x) / LD L, A / LD H, 0 -> LD HL, (_G_x) / LD H, 0 */
    unsigned int i = 0;
    int in_asm = 0;
    while (i + 2 < s_nlines) {
        if (eq_l(i, ";#asm")) { in_asm = 1; i++; continue; }
        if (eq_l(i, ";#endasm")) { in_asm = 0; i++; continue; }
        if (!in_asm && i + 3 < s_nlines &&
            sw_l(i, "\tLD\tA, (_G_") &&
            eq_seq(i + 1, "\tLD\tL, A\n\tLD\tH, 0") &&
            !sw_l(i + 3, "\tCP\t") &&
            !sw_l(i + 3, "\tOR\t") &&
            !sw_l(i + 3, "\tAND\t") &&
            !sw_l(i + 3, "\tXOR\t") &&
            !sw_l(i + 3, "\tSUB\t") &&
            !sw_l(i + 3, "\tADD\tA") &&
            !sw_l(i + 3, "\tLD\t(") &&
            !sw_l(i + 3, "\tBIT\t")) {
            char tmp[OPT_LINE_LEN];
            cz_strcpy(tmp, S_LD_HL_P, sizeof(tmp));
            cz_strcpy(tmp + 8, get_l(i) + 7, sizeof(tmp) - 8);
            set_l(i, tmp);
            del_lines(i + 1, 1);
            continue;
        }
        i++;
    }
}

static int opt_thread_jumps(void)
{
    unsigned int i, j;
    int changed = 0;

    for (i = 0; i < s_nlines; i++) {
        if (is_data_or_asm(get_l(i)) && !sw_l(i, "\t.DBG") &&
            !is_inline_db_arg(i)) {
            return 0;
        }
    }
    for (i = 1; i + 1 < s_nlines; i++) {
        const char *s, *nxt;
        char la[24], lb[24];
        unsigned int ln;
        if (!lbl_bm_get(s_lslot[i])) continue;
        s = get_l(i);
        nxt = get_l(i + 1);
        if (!is_label_line(s) || s[0] != '_' || s[1] != 'L' ||
            s[2] < '0' || s[2] > '9') continue;
        ln = cz_strlen(s);
        if (ln < 4 || ln >= sizeof(la)) continue;
        cz_strcpy(la, s, ln);
        la[ln - 1] = 0;
        if (starts_with(nxt, "\tJP\t_L")) {
            cz_strcpy(lb, nxt + 4, sizeof(lb));
        } else if (is_label_line(nxt) && nxt[0] == '_' && nxt[1] == 'L' &&
                   nxt[2] >= '0' && nxt[2] <= '9') {
            unsigned int nln = cz_strlen(nxt);
            if (nln < 4 || nln >= sizeof(lb)) continue;
            cz_strcpy(lb, nxt, nln);
            lb[nln - 1] = 0;
        } else {
            continue;
        }
        if (cz_strcmp(la, lb) == 0) continue;
        for (j = 0; j < s_nlines; j++) {
            const char *lj_r;
            unsigned int off;
            if (!jmp_bm_get(s_lslot[j])) continue;
            lj_r = get_l(j);
            off = jp_target_off(lj_r);
            if (off && cz_strcmp(lj_r + off, la) == 0) {
                if (off + cz_strlen(lb) < OPT_LINE_LEN) {
                    char *lj = get_lm(j);
                    if (lj[2] == 'R') lj[2] = 'P';
                    cz_strcpy(lj + off, lb, OPT_LINE_LEN - off);
                    changed = 1;
                    s_opts_applied++;
                }
            }
        }
    }
    i = 1;
    while (i < s_nlines) {
        const char *s = get_l(i);
        if (is_label_line(s) && s[0] == '_' && s[1] == 'L' &&
            s[2] >= '0' && s[2] <= '9') {
            char la[24];
            unsigned int ln = cz_strlen(s);
            if (ln >= 4 && ln < sizeof(la)) {
                cz_strcpy(la, s, ln);
                la[ln - 1] = 0;
                if (count_lbl_refs(la) == 1) {
                    del_lines(i, 1);
                    changed = 1;
                    continue;
                }
            }
        }
        i++;
    }
    return changed;
}

static const char s_stde16[] =
    "\tLD\tA, L\n\tLD\t(DE), A\n\tINC\tDE\n\tLD\tA, H\n\tLD\t(DE), A";

static void opt_sext_l(void)
{
    unsigned int i = 0;
    int in_asm = 0;
    if (!s_is_reloc || s_in_bank) return;
    while (i + 3 < s_nlines) {
        if (eq_l(i, ";#asm")) { in_asm = 1; i++; continue; }
        if (eq_l(i, ";#endasm")) { in_asm = 0; i++; continue; }
        if (!in_asm && is_sext_l(i)) {
            set_l(i, "\tCALL\t__cz_sext_l");
            del_lines(i + 1, 3);
            s_used_sext = 1;
            continue;
        }
        if (!in_asm && eq_l(i, S_POP_DE) && eq_seq(i + 1, s_stde16)) {
            set_l(i, "\tCALL\t__cz_stind16");
            del_lines(i + 1, 5);
            s_used_sti = 1;
            continue;
        }
        if (!in_asm && eq_seq(i, s_stde16)) {
            set_l(i, "\tCALL\t__cz_stde16");
            del_lines(i + 1, 4);
            s_used_stde = 1;
            continue;
        }
        i++;
    }
}

static void fmt_ld_de_hex4(char *dst, unsigned int v)
{
    set_s(dst, "\tLD\tDE, ");
    fmt_hex4(dst + 8, v);
}

static void opt_o2_expand(void)
{
    unsigned int i = 0;
    int in_asm = 0, r;
    while (i < s_nlines) {
        char *l0 = get_lm(i);
        if (eq_s(l0, ";#asm")) { in_asm = 1; i++; continue; }
        if (eq_s(l0, ";#endasm")) { in_asm = 0; i++; continue; }
        if (in_asm) { i++; continue; }

        /* Inline __cz_ldix / __cz_stix / __cz_ldix8u / __cz_ldixp / ldixa */
        if (i + 1 < s_nlines && sw_l(i + 1, "\tDB\t0")) {
            unsigned int uv = 0;
            if (parse_hex_tok(get_l(i + 1) + 4, &uv)) {
                int d = (uv >= 128) ? (int)uv - 256 : (int)uv;
                if (eq_s(l0, "\tCALL\t__cz_ldix") && d >= -128 && d <= 126) {
                    fmt_idx_disp(l0, "\tLD\tL, ", 'X', d, "");
                    fmt_idx_disp(get_lm(i + 1), "\tLD\tH, ", 'X', d + 1, "");
                    i += 2; continue;
                }
                if (eq_s(l0, "\tCALL\t__cz_stix") && d >= -128 && d <= 126) {
                    fmt_idx_disp(l0, "\tLD\t", 'X', d, ", L");
                    fmt_idx_disp(get_lm(i + 1), "\tLD\t", 'X', d + 1, ", H");
                    i += 2; continue;
                }
                if (eq_s(l0, "\tCALL\t__cz_ldix8u")) {
                    fmt_idx_disp(l0, "\tLD\tL, ", 'X', d, "");
                    set_l(i + 1, S_LD_H0);
                    i += 2; continue;
                }
                if (eq_s(l0, "\tCALL\t__cz_ldixp") && d >= -128 && d <= 126 &&
                    s_nlines + 1 < s_max_lines) {
                    fmt_idx_disp(l0, "\tLD\tL, ", 'X', d, "");
                    fmt_idx_disp(get_lm(i + 1), "\tLD\tH, ", 'X', d + 1, "");
                    ins_line(i + 2, S_PUSH_HL);
                    i += 3; continue;
                }
                if (eq_s(l0, "\tCALL\t__cz_ldixa") &&
                    s_nlines + 2 < s_max_lines) {
                    char tmp[OPT_LINE_LEN];
                    set_s(l0, "\tPUSH\tIX");
                    set_l(i + 1, S_POP_HL);
                    fmt_ld_de_hex4(tmp, (unsigned int)(d & 0xFFFF));
                    ins_line(i + 2, tmp);
                    ins_line(i + 3, S_ADD_HLDE);
                    i += 4; continue;
                }
            }
        }

        /* Inline __cz_scmp_k (2-branch <= / > folding runs in opt_o2_peep) */
        if (i + 1 < s_nlines && starts_with(l0, "\tLD\tDE, 0") &&
            eq_l(i + 1, "\tCALL\t__cz_scmp_k")) {
            r = repl_lines(i + 1, 1,
                           "\tLD\tA, H\n\tXOR\t080H\n\tLD\tH, A\n"
                           "\tOR\tA\n\tSBC\tHL, DE");
            if (r) { i += (unsigned int)(r + 1); continue; }
        }

        /* Inline IX/IY prologue and epilogue helpers */
        r = 0;
        if (eq_s(l0, "\tCALL\t__cz_ent_ix"))
            r = repl_lines(i, 1, "\tPUSH\tIX\n\tLD\tIX, 0\n\tADD\tIX, SP");
        else if (eq_s(l0, "\tCALL\t__cz_ent_ixy"))
            r = repl_lines(i, 1,
                           "\tPUSH\tIY\n\tPUSH\tIX\n\tLD\tIX, 0\n\tADD\tIX, SP");
        else if (eq_s(l0, "\tJP\t__cz_ret_ix"))
            r = repl_lines(i, 1, "\tLD\tSP, IX\n\tPOP\tIX\n\tRET");
        else if (eq_s(l0, "\tJP\t__cz_ret_ixy"))
            r = repl_lines(i, 1, "\tLD\tSP, IX\n\tPOP\tIX\n\tPOP\tIY\n\tRET");
        if (r) { i += (unsigned int)r; continue; }
        i++;
    }
}

static int is_reg_rt_call(const char *s)
{
    return eq_s(s, "\tCALL\t__cz_mul16") ||
           eq_s(s, "\tCALL\t__cz_mul16_z180") ||
           eq_s(s, "\tCALL\t__cz_sdiv16") ||
           eq_s(s, "\tCALL\t__cz_udiv16") ||
           eq_s(s, "\tCALL\t__cz_shl16") ||
           eq_s(s, "\tCALL\t__cz_asr16") ||
           eq_s(s, "\tCALL\t__cz_lsr16");
}

static int is_hl_only_mid(unsigned int idx)
{
    const char *s = get_l(idx);
    return eq_l(idx, "\tLD\tH, B") || eq_l(idx, "\tLD\tL, C") ||
           eq_l(idx, "\tADD\tHL, HL") || eq_l(idx, "\tINC\tHL") ||
           eq_l(idx, "\tDEC\tHL") || eq_l(idx, S_LD_H0) ||
           starts_with(s, "\tLD\tL, (IX") ||
           starts_with(s, "\tLD\tH, (IX") ||
           starts_with(s, S_LD_HL_P);
}

static int scan_hl_mid(unsigned int start, unsigned int *out_pop)
{
    unsigned int k = start, lim = start + 10;
    if (lim > s_nlines) lim = s_nlines;
    if (start >= s_nlines || !is_hl_clobber(start)) return 0;
    while (k < lim) {
        if (k + 1 < s_nlines && eq_l(k, S_POP_DE) &&
            eq_l(k + 1, S_ADD_HLDE)) {
            if (k == start) return 0;
            *out_pop = k;
            return 1;
        }
        if (k + 1 < lim && eq_l(k, S_PUSH_IY) && eq_l(k + 1, S_POP_HL)) {
            k += 2;
            continue;
        }
        if (is_hl_only_mid(k)) {
            k++;
            continue;
        }
        break;
    }
    return 0;
}

static void opt_o2_peep(void)
{
    unsigned int i = 0;
    int in_asm = 0;
    while (i < s_nlines) {
        char *l0 = get_lm(i);
        unsigned int cv = 0;
        if (eq_l(i, ";#asm")) { in_asm = 1; i++; continue; }
        if (eq_l(i, ";#endasm")) { in_asm = 0; i++; continue; }
        if (in_asm) { i++; continue; }

        /* Constant sign-extend fold: LD HL, imm + sext_l -> LD HL, sext8 */
        if (i + 4 < s_nlines && is_const_ld_hl(l0, &cv) && is_sext_l(i + 1)) {
            unsigned int sv = (cv & 0x80U) ? (0xFF00U | (cv & 0xFFU))
                                           : (cv & 0xFFU);
            set_s(l0, S_LD_HL_P);
            fmt_hex4(l0 + 8, sv);
            del_lines(i + 1, 4);
            continue;
        }

        /* LD HL, sym_or_imm / EX DE, HL / <hl_dead> -> LD DE, sym_or_imm */
        if (i + 2 < s_nlines && starts_with(l0, S_LD_HL_P) &&
            l0[8] != '(' && eq_l(i + 1, S_EX_DEHL) &&
            is_hl_dead(i + 2)) {
            l0 = get_lm(i);
            l0[4] = 'D';
            l0[5] = 'E';
            del_lines(i + 1, 1);
            continue;
        }

        /* PUSH HL / LD HL, imm / POP DE / LD A, L / LD (DE), A -> LD (HL), k */
        if (eq_s(l0, S_PUSH_HL) && i + 4 < s_nlines &&
            is_const_ld_hl(get_l(i + 1), &cv) &&
            eq_seq(i + 2, "\tPOP\tDE\n\tLD\tA, L\n\tLD\t(DE), A") &&
            is_hl_dead(i + 5)) {
            l0 = get_lm(i);
            set_s(l0, "\tLD\t(HL), ");
            fmt_hex2(l0 + 10, cv & 0xFFU);
            del_lines(i + 1, 4);
            continue;
        }

        /* (PUSH HL|IY / LD HL, imm16 / POP DE | EX DE, HL / LD HL, imm16) /
         * stde16 -> direct immediate store */
        if ((eq_s(l0, S_PUSH_HL) || eq_s(l0, S_PUSH_IY) ||
             eq_s(l0, S_EX_DEHL)) &&
            i + 6 < s_nlines && is_const_ld_hl(get_l(i + 1), &cv)) {
            unsigned int st_i = eq_s(l0, S_EX_DEHL) ? i + 2 : i + 3;
            if ((st_i == i + 2 || eq_l(i + 2, S_POP_DE)) &&
                st_i + 5 <= s_nlines && eq_seq(st_i, s_stde16) &&
                is_hl_dead(st_i + 5)) {
                l0 = get_lm(i);
                if (eq_s(l0, S_PUSH_IY)) {
                    set_s(l0, "\tLD\t(IY+0), ");
                    fmt_hex2(l0 + 12, cv & 0xFFU);
                    set_l(i + 1, "\tLD\t(IY+1), ");
                    fmt_hex2(get_lm(i + 1) + 12, (cv >> 8) & 0xFFU);
                    del_lines(i + 2, 6);
                } else {
                    set_s(l0, "\tLD\t(HL), ");
                    fmt_hex2(l0 + 10, cv & 0xFFU);
                    set_l(i + 1, "\tINC\tHL");
                    set_l(i + 2, "\tLD\t(HL), ");
                    fmt_hex2(get_lm(i + 2) + 10, (cv >> 8) & 0xFFU);
                    del_lines(i + 3, st_i + 2 - i);
                }
                continue;
            }
        }

        /* IX-slot BC spill/reload around reg-only RT -> PUSH BC / CALL / POP */
        if (i + 4 < s_nlines && starts_with(l0, "\tLD\t(IX") &&
            contains_str(l0, "), C") && sw_l(i + 1, "\tLD\t(IX") &&
            contains_str(get_l(i + 1), "), B") &&
            is_reg_rt_call(get_l(i + 2)) &&
            sw_l(i + 3, "\tLD\tC, (IX") && sw_l(i + 4, "\tLD\tB, (IX")) {
            unsigned int dl = cz_strlen(l0);
            char *l3 = get_lm(i + 3);
            if (dl > 7 && cz_strlen(l3) == dl) {
                unsigned int m, ok = 1;
                for (m = 0; m < dl - 7; m++) {
                    if (l0[4 + m] != l3[7 + m]) { ok = 0; break; }
                }
                if (ok) {
                    set_s(l0, "\tPUSH\tBC");
                    del_lines(i + 1, 1);
                    set_l(i + 2, "\tPOP\tBC");
                    del_lines(i + 3, 1);
                    continue;
                }
            }
        }

        /* Self-add fold for IY and BC */
        if (eq_seq(i, "\tPUSH\tIY\n\tPOP\tHL\n\tEX\tDE, HL\n"
                      "\tPUSH\tIY\n\tPOP\tHL\n\tADD\tHL, DE") ||
            eq_seq(i, "\tLD\tH, B\n\tLD\tL, C\n\tEX\tDE, HL\n"
                      "\tLD\tH, B\n\tLD\tL, C\n\tADD\tHL, DE")) {
            set_l(i + 2, "\tADD\tHL, HL");
            del_lines(i + 3, 3);
            continue;
        }

        /* LD HL, sym / PUSH HL / <HL-only> / POP DE / ADD HL, DE -> LD DE */
        if (i + 3 < s_nlines && starts_with(l0, S_LD_HL_P) &&
            l0[8] != '(' && eq_l(i + 1, S_PUSH_HL)) {
            unsigned int pop_i = 0;
            if (scan_hl_mid(i + 2, &pop_i)) {
                char tmp[OPT_LINE_LEN];
                set_s(tmp, l0);
                tmp[4] = 'D';
                tmp[5] = 'E';
                set_l(pop_i, tmp);
                del_lines(i, 2);
                continue;
            }
        }

        /* LD HL, imm16 / LD (IX+d), L / LD (IX+d+1), H -> direct imm8 store */
        if (i + 3 < s_nlines && is_const_ld_hl(l0, &cv) && is_hl_dead(i + 3)) {
            char *l1 = get_lm(i + 1), *l2 = get_lm(i + 2);
            if (starts_with(l1, "\tLD\t(IX") && starts_with(l2, "\tLD\t(IX")) {
                unsigned int n1 = cz_strlen(l1), n2 = cz_strlen(l2);
                if (n1 > 4 && n2 > 4 && l1[n1 - 1] == 'L' &&
                    l2[n2 - 1] == 'H' && l1[n1 - 3] == ',' &&
                    n1 + 4 < OPT_LINE_LEN && n2 + 4 < OPT_LINE_LEN) {
                    fmt_hex2(l1 + n1 - 1, cv & 0xFFU);
                    fmt_hex2(l2 + n2 - 1, (cv >> 8) & 0xFFU);
                    del_lines(i, 1);
                    continue;
                }
            }
        }

        /* Load-into-HL + EX DE, HL + <hl_clob> -> direct load into DE */
        if (i + 3 < s_nlines && eq_l(i + 2, S_EX_DEHL) &&
            is_hl_clobber(i + 3)) {
            char *l1 = get_lm(i + 1);
            if (eq_s(l0, S_PUSH_IY) && eq_s(l1, S_POP_HL)) {
                set_s(l1, S_POP_DE);
                del_lines(i + 2, 1);
                continue;
            }
            if (eq_s(l0, "\tLD\tH, B") && eq_s(l1, "\tLD\tL, C")) {
                l0[4] = 'D';
                l1[4] = 'E';
                del_lines(i + 2, 1);
                continue;
            }
            if (starts_with(l0, "\tLD\tL, (IX") &&
                starts_with(l1, "\tLD\tH, (IX")) {
                l0[4] = 'E';
                l1[4] = 'D';
                del_lines(i + 2, 1);
                continue;
            }
        }

        /* EX DE, HL / PUSH HL / <hl_dead> -> PUSH DE */
        if (i + 2 < s_nlines && eq_s(l0, S_EX_DEHL) &&
            eq_l(i + 1, S_PUSH_HL) && is_hl_dead(i + 2)) {
            set_l(i, "\tPUSH\tDE");
            del_lines(i + 1, 1);
            continue;
        }

        /* Indirect 16-bit store when HL dead: EX DE,HL / LD (HL),E / ... */
        if (i + 5 < s_nlines && eq_seq(i, s_stde16) && is_hl_dead(i + 5) &&
            !eq_l(i + 5, "\tINC\tDE")) {
            repl_lines(i, 5,
                       "\tEX\tDE, HL\n\tLD\t(HL), E\n\tINC\tHL\n\tLD\t(HL), D");
            continue;
        }

        /* PUSH HL / <HL-only> / POP DE / ADD HL, DE -> EX DE, HL / ... */
        if (i + 2 < s_nlines && eq_l(i, S_PUSH_HL)) {
            unsigned int pop_i = 0;
            if (scan_hl_mid(i + 1, &pop_i)) {
                set_l(i, S_EX_DEHL);
                del_lines(pop_i, 1);
                continue;
            }
        }
        i++;
    }
}

static void opt_rotate_for(void)
{
    int changed = 1;
    while (changed) {
        unsigned int i;
        changed = 0;
        for (i = 0; i + 4 < s_nlines; i++) {
            const char *l_body, *l_step;
            char step_lbl[24], body_lbl[24], step_jp[28];
            unsigned int j, k, sl, m, ok;
            if (!sw_l(i, "\tJP\t_L")) continue;
            if (!is_label_line(get_l(i + 1)) ||
                !sw_l(i + 1, "_L")) continue;
            l_body = get_l(i) + 4;
            cz_strcpy(body_lbl, l_body, sizeof(body_lbl));
            l_step = get_l(i + 1);
            sl = cz_strlen(l_step);
            if (sl < 3 || sl >= sizeof(step_lbl)) continue;
            cz_strcpy(step_lbl, l_step, sizeof(step_lbl));
            step_lbl[sl - 1] = 0; /* strip ':' */

            /* Find end of step block (<= 16 insns, ends with JP _Lcond) */
            j = i + 2;
            ok = 0;
            while (j < s_nlines && j <= i + 18) {
                if (is_label_line(get_l(j)) || is_data_or_asm(get_l(j)) ||
                    eq_l(j, ";#asm")) break;
                if (sw_l(j, "\tJP\t_L")) {
                    if (cz_strcmp(get_l(j) + 4, step_lbl) != 0 &&
                        cz_strcmp(get_l(j) + 4, body_lbl) != 0) {
                        ok = 1;
                    }
                    break;
                }
                j++;
            }
            if (!ok || j + 2 >= s_nlines) continue;
            if (!is_label_line(get_l(j + 1)) ||
                !starts_with(get_l(j + 1), body_lbl) ||
                get_l(j + 1)[cz_strlen(body_lbl)] != ':') continue;

            /* Refuse if step_lbl appears in a DW jump table */
            for (m = 0; m < s_nlines; m++) {
                if (sw_l(m, "\tDW\t") &&
                    cz_strcmp(get_l(m) + 4, step_lbl) == 0) {
                    ok = 0;
                    break;
                }
            }
            if (!ok) continue;

            /* Find last unconditional JP step_lbl in loop body */
            cz_strcpy(step_jp, "\tJP\t", sizeof(step_jp));
            cz_strcpy(step_jp + 4, step_lbl, sizeof(step_jp) - 4);
            k = 0;
            for (m = j + 2; m < s_nlines; m++) {
                if (eq_l(m, step_jp) &&
                    (m + 1 == s_nlines || is_label_line(get_l(m + 1)))) {
                    k = m;
                }
            }
            if (k == 0) continue;

            /* Move [i+1 .. j] to overwrite k, and delete i (JP body) */
            {
                unsigned int blen = j - i;
                unsigned int r, idx;
                del_lines(k, 1);
                for (r = 0; r < blen; r++) {
                    unsigned int mv = s_lslot[i + 1];
                    for (idx = i + 1; idx + 1 < k; idx++) {
                        s_lslot[idx] = s_lslot[idx + 1];
                    }
                    s_lslot[k - 1] = mv;
                }
                del_lines(i, 1);
                changed = 1;
                break;
            }
        }
    }
}

static void opt_sync_bm(void)
{
    unsigned int i;
    for (i = 0; i < s_nlines; i++) {
        unsigned int sl = s_lslot[i];
        const char *s = get_l(i);
        lbl_bm_set(sl, is_label_line(s));
        jmp_bm_set(sl, s[0] == '\t' && (s[1] == 'J' || s[1] == 'R'));
    }
}

static void flush_buffer(int mode)
{
    unsigned int i;
    if (s_nlines == 0) return;
    if (mode >= 1) {
        if (mode >= 2) opt_leaf_ix();
        if (s_opt2) opt_o2_expand();
        opt_peephole(mode >= 2);
        if (s_opt2) {
            opt_o2_peep();
            opt_peephole(mode >= 2);
            if (mode >= 2) opt_rotate_for();
        }
        opt_sync_bm();
        if (mode >= 2 && opt_thread_jumps()) {
            opt_peephole(1);
            if (s_opt2) opt_o2_peep();
            opt_sync_bm();
            opt_thread_jumps();
        }
        opt_u8_ld_hl();
        if (!s_opt2) {
            opt_sext_l();
            opt_sync_bm();
            opt_cross_jump();
        }
        opt_shorten_jumps();
    }
    for (i = 0; i < s_nlines; i++) {
        io_puts(get_l(i));
        io_putc('\n');
    }
    opt_reset_buf();
}

static int read_asm_line(char *buf, unsigned int maxn, int *trunc)
{
    unsigned int n = 0;
    int c;
    *trunc = 0;
    for (;;) {
        c = io_getc();
        if (c == -1) {
            buf[n] = 0;
            return n > 0;
        }
        if (c == '\n') {
            buf[n] = 0;
            return 1;
        }
        buf[n++] = (char)c;
        if (n + 1 >= maxn) {
            buf[n] = 0;
            *trunc = 1;
            return 1;
        }
    }
}

static int is_digit_ch(char c)
{
    return c >= '0' && c <= '9';
}

static int is_func_start(const char *s)
{
    if (!is_label_line(s)) return 0;
    if (s[0] != '_') return 0;
    if (s[1] == '_' || starts_with(s, "_CZ_")) return 0;
    if ((s[1] == 'L' || s[1] == 'S') && is_digit_ch(s[2])) return 0;
    if (s[1] == 'G' && s[2] == '_') return 0;
    return 1;
}

static int is_runtime_boundary(const char *s)
{
    if (starts_with(s, "__cz_") || starts_with(s, "; --- ") ||
        starts_with(s, "\t.SECTION\tDATA") ||
        starts_with(s, "\t.SECTION\tBSS") ||
        starts_with(s, "\t.PUBLIC") ||
        starts_with(s, "\t.EXTERN") ||
        starts_with(s, "_putchar:") || starts_with(s, "_puts:") ||
        starts_with(s, "_getchar:") || starts_with(s, "_bdos:") ||
        starts_with(s, "_inp:") || starts_with(s, "_outp:") ||
        starts_with(s, "_print_")) {
        return 1;
    }
    return 0;
}

static int run_opt(const char *in_path, const char *out_path)
{
    char line[OPT_LINE_LEN];
    int buffering_fn = 0;
    int in_asm = 0;
    int trunc = 0;

    s_far_active = 0;
    s_ever_far = 0;
    s_max_lines = OPT_TPA_LINES;
    s_peak_lines = 0;
    s_nlines = 0;
    s_slot_hi = OPT_TPA_LINES;
    opt_reset_buf();
    s_opts_applied = 0;
    s_in_runtime = 0;
    s_z180 = 0;
    s_is_reloc = 0;
    s_in_bank = 0;
    s_used_sext = 0;
    s_used_sti = 0;
    s_used_stde = 0;
    s_cj_id = 0;

    if (s_mem_policy == CZ_MEM_FAR) {
        if (!s_far_info.safe_ok || s_far_info.max_banks < 1) {
            io_info("SEZOPT: -MFAR requires >=1 safe AppFar bank\n");
            return 1;
        }
        opt_far_activate();
    }

    if (!io_open_in(in_path)) {
        io_info("SEZOPT: cannot open input\n");
        return 1;
    }
    if (!io_open_out(out_path)) {
        io_close_in();
        io_info("SEZOPT: cannot create output\n");
        return 1;
    }

    while (read_asm_line(line, sizeof(line), &trunc)) {
        if (trunc) {
            int c;
            if (!in_asm && !s_in_runtime &&
                (starts_with(line, "\t.SECTION\tCODE") ||
                 starts_with(line, "\t.SECTION\tBANK"))) {
                if (buffering_fn) {
                    flush_buffer(buffering_fn);
                    buffering_fn = 0;
                }
                s_is_reloc = 1;
                s_in_bank = (unsigned char)starts_with(line,
                                                       "\t.SECTION\tBANK");
            } else if (buffering_fn) {
                flush_buffer(0);
                buffering_fn = 0;
            }
            io_puts(line);
            while ((c = io_getc()) != -1 && c != '\n') {
                io_putc((char)c);
            }
            io_putc('\n');
            continue;
        }
        if (cz_strcmp(line, ";#asm") == 0) in_asm = 1;
        else if (cz_strcmp(line, ";#endasm") == 0) in_asm = 0;
        if (starts_with(line, "; SECZ80 Pass 2 (Z180)")) s_z180 = 1;
        if (!in_asm && !s_in_runtime &&
            (starts_with(line, "\t.SECTION\tCODE") ||
             starts_with(line, "\t.SECTION\tBANK"))) {
            if (buffering_fn) {
                flush_buffer(buffering_fn);
                buffering_fn = 0;
            }
            s_is_reloc = 1;
            s_in_bank = (unsigned char)starts_with(line, "\t.SECTION\tBANK");
            io_puts(line);
            io_putc('\n');
            continue;
        }
        if (!in_asm && !s_in_runtime && is_runtime_boundary(line)) {
            if (buffering_fn) {
                flush_buffer(buffering_fn);
                buffering_fn = 0;
            }
            s_in_runtime = 1;
        }
        if (s_in_runtime) {
            io_puts(line);
            io_putc('\n');
            continue;
        }
        if (!in_asm && is_func_start(line)) {
            if (buffering_fn) flush_buffer(buffering_fn);
            buffering_fn = 2;
            set_l(0, line);
            s_nlines = 1;
            continue;
        }
        if (buffering_fn) {
            int flush_now = 0;
            if (!s_far_active && s_nlines >= OPT_TPA_LINES - 16 &&
                s_mem_policy != CZ_MEM_TPA && s_far_info.safe_ok &&
                s_far_info.max_banks >= 1) {
                opt_far_activate();
            }
            if (s_nlines >= s_max_lines) {
                flush_now = 1;
            } else if (s_nlines >= s_max_lines - 16 && is_label_line(line)) {
                flush_now = 1;
            } else if (s_nlines == s_max_lines - 1 &&
                       !starts_with(line, "\tDB\t") &&
                       !starts_with(line, "\tDW\t")) {
                flush_now = 1;
            }
            if (!flush_now) {
                set_l(s_nlines, line);
                s_nlines++;
                if (s_nlines > s_peak_lines) s_peak_lines = s_nlines;
            } else {
                /* Function larger than buffer: flush chunk at safe boundary */
                flush_buffer(1);
                buffering_fn = 1;
                set_l(0, line);
                s_nlines = 1;
            }
        } else {
            io_puts(line);
            io_putc('\n');
        }
    }
    if (buffering_fn) {
        flush_buffer(buffering_fn);
    }
    if (s_used_sext) {
        io_puts("\t.EXTERN\t__cz_sext_l\n");
    }
    if (s_used_sti) {
        io_puts("\t.EXTERN\t__cz_stind16\n");
    }
    if (s_used_stde) {
        io_puts("\t.EXTERN\t__cz_stde16\n");
    }

    io_close_in();
    if (!io_close_out()) {
        io_info("SEZOPT: write error (disk full?)\n");
        return 1;
    }
    io_info("SEZOPT: OK -> ");
    io_info(out_path);
    io_info(" (peak ");
    cz_con_udec(s_peak_lines);
    io_info(s_ever_far ? " lines, FarRAM)\n" : " lines, TPA)\n");
    return 0;
}

static int opt_stricmp(const char *a, const char *b)
{
    while (*a && *b) {
        char ca = *a, cb = *b;
        if (ca >= 'a' && ca <= 'z') ca = (char)(ca - 32);
        if (cb >= 'a' && cb <= 'z') cb = (char)(cb - 32);
        if (ca != cb) return (int)(unsigned char)ca - (int)(unsigned char)cb;
        a++; b++;
    }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}

static unsigned char opt_parse_u8(const char *s)
{
    unsigned int v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10U + (unsigned int)(*s++ - '0');
        if (v > 255U) v = 255U;
    }
    return (unsigned char)v;
}

static int run_sezopt_cli(int argc, char **argv)
{
    const char *in_p = 0, *out_p = 0;
    unsigned int fcap;
    int i, rc;

    g_inc_dir[0] = 0;
    s_opt2 = 0;
    s_mem_policy = CZ_MEM_AUTO;
    s_req_banks = 0;
    s_mem_map = 0;

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (opt_stricmp(a, "-v") == 0 ||
                opt_stricmp(a, "--version") == 0) {
#ifdef __CPM__
                io_info("SEZOPT.COM ");
#else
                io_info("sezopt ");
#endif
                io_info(SECZ80_VER_STR);
                io_info("\n");
                return 0;
            }
            if (opt_stricmp(a, "-o2") == 0) {
                s_opt2 = 1;
            } else if (opt_stricmp(a, "-mauto") == 0) {
                s_mem_policy = CZ_MEM_AUTO;
            } else if (opt_stricmp(a, "-mfar") == 0) {
                s_mem_policy = CZ_MEM_FAR;
            } else if (opt_stricmp(a, "-mtpa") == 0) {
                s_mem_policy = CZ_MEM_TPA;
            } else if (opt_stricmp(a, "-mmap") == 0) {
                s_mem_map = 1;
            } else if (opt_stricmp(a, "-mbanks") == 0 && i + 1 < argc) {
                s_req_banks = opt_parse_u8(argv[++i]);
                if (s_req_banks < 1) {
                    io_info("SEZOPT: -MBANKS requires >= 1\n");
                    return 1;
                }
            }
        } else if (!in_p) in_p = a;
        else if (!out_p) out_p = a;
    }

    cz_far_probe(&s_far_info, s_req_banks);
    fcap = (unsigned int)s_far_info.max_banks * OPT_PER_BNK;
    if (fcap > OPT_FAR_LINES) fcap = OPT_FAR_LINES;
    if (s_mem_map || (in_p && out_p)) {
        cz_far_print_probe("SEZOPT", &s_far_info, s_mem_policy,
                           OPT_TPA_LINES, fcap, s_far_info.max_banks);
    }
    if (s_mem_map) {
        cz_far_host_free();
        return 0;
    }
    if (!in_p || !out_p) {
        io_info("Usage: SEZOPT [-O2] [-MAUTO|-MFAR|-MTPA] [-MBANKS N] "
                "[-MMAP] IN.ASM OUT.ASM\n");
        cz_far_host_free();
        return 1;
    }
    rc = run_opt(in_p, out_p);
    cz_far_host_free();
    return rc;
}

#ifdef __CPM__

static char s_cmd_buf[130];
static char *s_argv[16];

static int parse_cpm_cmdline(void)
{
    unsigned char *tail = (unsigned char *)0x0080;
    unsigned int len = tail[0], i;
    int argc = 0;
    char *p;

    if (len > 127) len = 127;
    for (i = 0; i < len; i++) s_cmd_buf[i] = (char)tail[1 + i];
    s_cmd_buf[len] = 0;
    p = s_cmd_buf;
    while (*p && argc < 16) {
        while (*p == ' ' || *p == '\t') p++;
        if (!*p) break;
        s_argv[argc++] = p;
        while (*p && *p != ' ' && *p != '\t') p++;
        if (*p) *p++ = 0;
    }
    return argc;
}

int main(void)
{
    int argc = parse_cpm_cmdline();
    int rc = run_sezopt_cli(argc, s_argv);
    if (rc != 0) io_abort_submit();
    return rc;
}

#else

int main(int argc, char **argv)
{
    return run_sezopt_cli(argc - 1, argv + 1);
}

#endif
