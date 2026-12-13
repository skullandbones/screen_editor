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

unsigned int  g_err_count = 0;
unsigned int  g_cur_line = 1;
char          g_inc_dir[INC_DIR_MAX];

#ifdef __CPM__
#define OPT_MAX_LINES   300
#define OPT_LINE_LEN    36
#else
#define OPT_MAX_LINES   4096
#define OPT_LINE_LEN    80
#endif

static char         s_lines[OPT_MAX_LINES][OPT_LINE_LEN];
static char        *s_lp[OPT_MAX_LINES];
static unsigned int s_nlines = 0;
static unsigned int s_opts_applied = 0;
static unsigned char s_in_runtime = 0;
static unsigned char s_z180 = 0;
static unsigned char s_is_reloc = 0;
static unsigned char s_in_bank = 0;
static unsigned char s_used_sext = 0;
static unsigned char s_used_sti = 0;
static unsigned char s_used_stde = 0;
static unsigned int s_cj_id = 0;

static int is_data_or_asm(const char *s);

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

static void del_lines(unsigned int idx, unsigned int cnt)
{
    unsigned int i;
    if (idx + cnt > s_nlines) cnt = s_nlines - idx;
    for (i = idx; i + cnt < s_nlines; i++) {
        s_lp[i] = s_lp[i + cnt];
    }
    s_nlines -= cnt;
    s_opts_applied++;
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
    if (!starts_with(s, "\tLD\tHL, ")) return 0;
    return parse_hex_tok(s + 8, out_val);
}

static void fmt_iy_disp(char *dst, const char *pfx, unsigned int off,
                        const char *sfx)
{
    char nb[8];
    unsigned int n = 0, p;
    cz_strcpy(dst, pfx, OPT_LINE_LEN);
    p = cz_strlen(dst);
    dst[p++] = '('; dst[p++] = 'I'; dst[p++] = 'Y';
    if (off > 0) {
        dst[p++] = '+';
        while (off > 0) { nb[n++] = (char)('0' + (off % 10)); off /= 10; }
        while (n > 0) dst[p++] = nb[--n];
    } else {
        dst[p++] = '+'; dst[p++] = '0';
    }
    dst[p++] = ')';
    cz_strcpy(dst + p, sfx, OPT_LINE_LEN - p);
}

static int is_local_ld_hl(unsigned int i)
{
    if (i + 1 >= s_nlines) return 0;
    if ((starts_with(s_lp[i], "\tLD\tL, (IX") &&
         (starts_with(s_lp[i + 1], "\tLD\tH, (IX") ||
          cz_strcmp(s_lp[i + 1], "\tLD\tH, 0") == 0)) ||
        (starts_with(s_lp[i], "\tLD\tL, (IY") &&
         (starts_with(s_lp[i + 1], "\tLD\tH, (IY") ||
          cz_strcmp(s_lp[i + 1], "\tLD\tH, 0") == 0))) return 1;
    if (cz_strcmp(s_lp[i], "\tLD\tH, B") == 0 &&
        cz_strcmp(s_lp[i + 1], "\tLD\tL, C") == 0) return 1;
    if (cz_strcmp(s_lp[i], "\tPUSH\tIY") == 0 &&
        cz_strcmp(s_lp[i + 1], "\tPOP\tHL") == 0) return 1;
    if ((cz_strcmp(s_lp[i], "\tCALL\t__cz_ldix") == 0 ||
         cz_strcmp(s_lp[i], "\tCALL\t__cz_ldix8u") == 0) &&
        starts_with(s_lp[i + 1], "\tDB\t0")) return 1;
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
    if (starts_with(s_lp[i], "\tDB\t0") && cz_strlen(s_lp[i]) <= 8 &&
        (starts_with(s_lp[i - 1], "\tCALL\t__cz_ldix") ||
         starts_with(s_lp[i - 1], "\tCALL\t__cz_stix"))) return 1;
    if (starts_with(s_lp[i], "\tDW\t") &&
        cz_strcmp(s_lp[i - 1], "\tCALL\t__cz_ldix16") == 0) return 1;
    return 0;
}

static unsigned int insn_max_bytes(const char *s)
{
    if (s[0] != '\t') return 0;
    if (starts_with(s, "\t.DBG")) return 0;
    if (starts_with(s, "\tDB\t0") && cz_strlen(s) <= 8) return 1;
    if (contains_str(s, "(IX") || contains_str(s, "(IY")) return 4;
    if (contains_str(s, "IX") || contains_str(s, "IY")) return 4;
    if (starts_with(s, "\tLD\tHL, ") || starts_with(s, "\tLD\tDE, ") ||
        starts_with(s, "\tLD\tBC, ") || starts_with(s, "\tLD\t(_") ||
        starts_with(s, "\tLD\tA, (_") || starts_with(s, "\tIN0\t") ||
        starts_with(s, "\tOUT0\t") || starts_with(s, "\tTST\t") ||
        starts_with(s, "\tMLT\t")) return 3;
    if (starts_with(s, "\tJP\t") || starts_with(s, "\tCALL\t")) return 3;
    if (starts_with(s, "\tJR\t") || starts_with(s, "\tDJNZ\t") ||
        starts_with(s, "\tCP\t") || starts_with(s, "\tAND\t") ||
        starts_with(s, "\tOR\t0") || starts_with(s, "\tSUB\t0") ||
        starts_with(s, "\tADD\tA, 0") || starts_with(s, "\tDW\t") ||
        starts_with(s, "\tXOR\t0") || starts_with(s, "\tXOR\t8") ||
        starts_with(s, "\tBIT\t") || starts_with(s, "\tSRL\t") ||
        starts_with(s, "\tSRA\t") || starts_with(s, "\tSLA\t") ||
        starts_with(s, "\tRR\t") || starts_with(s, "\tRL\t") ||
        starts_with(s, "\tSBC\tHL") || starts_with(s, "\tADC\tHL") ||
        starts_with(s, "\tLD\tA, 0") || starts_with(s, "\tLD\tH, 0") ||
        starts_with(s, "\tLD\tL, 0") || starts_with(s, "\tLD\tB, 0") ||
        starts_with(s, "\tLD\tC, 0") || starts_with(s, "\tLD\tD, 0") ||
        starts_with(s, "\tLD\tE, 0") || starts_with(s, "\tLD\t(HL), ")) {
        return 2;
    }
    return 1;
}

static int ins_line(unsigned int idx, const char *txt)
{
    unsigned int i, slot;
    if (s_nlines >= OPT_MAX_LINES) return 0;
    for (slot = 0; slot < OPT_MAX_LINES; slot++) {
        char *p = s_lines[slot];
        int in_use = 0;
        for (i = 0; i < s_nlines; i++) {
            if (s_lp[i] == p) { in_use = 1; break; }
        }
        if (!in_use) {
            for (i = s_nlines; i > idx; i--) s_lp[i] = s_lp[i - 1];
            s_lp[idx] = p;
            cz_strcpy(p, txt, OPT_LINE_LEN);
            s_nlines++;
            return 1;
        }
    }
    return 0;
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
           cz_strcmp(s_lp[i], "\tLD\tA, L") == 0 &&
           cz_strcmp(s_lp[i + 1], "\tRLCA") == 0 &&
           cz_strcmp(s_lp[i + 2], "\tSBC\tA, A") == 0 &&
           cz_strcmp(s_lp[i + 3], "\tLD\tH, A") == 0;
}

static int is_hl_clobber(unsigned int i)
{
    const char *s;
    if (i >= s_nlines) return 0;
    s = s_lp[i];
    if (starts_with(s, "\tLD\tHL, ") || cz_strcmp(s, "\tPOP\tHL") == 0) {
        return 1;
    }
    if (i + 1 < s_nlines) {
        const char *n = s_lp[i + 1];
        if (cz_strcmp(s, "\tLD\tH, B") == 0 &&
            cz_strcmp(n, "\tLD\tL, C") == 0) return 1;
        if (cz_strcmp(s, "\tPUSH\tIY") == 0 &&
            cz_strcmp(n, "\tPOP\tHL") == 0) return 1;
        if (starts_with(s, "\tLD\tA, (_G_") &&
            cz_strcmp(n, "\tLD\tL, A") == 0) return 1;
        if (starts_with(s, "\tLD\tL, (IX") &&
            (starts_with(n, "\tLD\tH, (IX") ||
             cz_strcmp(n, "\tLD\tH, 0") == 0 ||
             cz_strcmp(n, "\tLD\tA, L") == 0)) return 1;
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
    s = s_lp[i];
    if (is_label_line(s) || starts_with(s, "\t.DBG")) {
        return is_hl_dead_step(i + 1, depth + 1);
    }
    if (starts_with(s, "\tLD\t(IX") && !contains_str(s, "), L") &&
        !contains_str(s, "), H")) {
        return is_hl_dead_step(i + 1, depth + 1);
    }
    if ((starts_with(s, "\tINC\t(IX") || starts_with(s, "\tDEC\t(IX") ||
         cz_strcmp(s, "\tINC\tBC") == 0 || cz_strcmp(s, "\tDEC\tBC") == 0 ||
         cz_strcmp(s, "\tINC\tIY") == 0 || cz_strcmp(s, "\tDEC\tIY") == 0 ||
         starts_with(s, "\tLD\tBC, ") || starts_with(s, "\tLD\tIY, "))) {
        return is_hl_dead_step(i + 1, depth + 1);
    }
    if (i + 1 < s_nlines &&
        (cz_strcmp(s, "\tXOR\tA") == 0 || starts_with(s, "\tLD\tA, 0")) &&
        starts_with(s_lp[i + 1], "\tLD\t(_G_")) {
        return is_hl_dead_step(i + 2, depth + 1);
    }
    if (starts_with(s, "\tJP\t_L") || starts_with(s, "\tJR\t_L")) {
        const char *tgt = s + 4;
        unsigned int tl = cz_strlen(tgt), k;
        for (k = 0; k + 1 < s_nlines; k++) {
            if (is_label_line(s_lp[k]) && starts_with(s_lp[k], tgt) &&
                s_lp[k][tl] == ':' && s_lp[k][tl + 1] == 0) {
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
    unsigned int k, tl = cz_strlen(lbl);
    for (k = 0; k + 1 < s_nlines; k++) {
        if (is_label_line(s_lp[k]) && starts_with(s_lp[k], lbl) &&
            s_lp[k][tl] == ':' && s_lp[k][tl + 1] == 0) {
            return is_hl_dead_step(k + 1, 1);
        }
    }
    return 0;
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
    char *l0 = s_lp[i];
    if (i + 2 >= s_nlines ||
        cz_strcmp(l0, "\tPUSH\tIY") != 0 ||
        cz_strcmp(s_lp[i + 1], "\tPOP\tHL") != 0) return 0;
    if (j + 1 < s_nlines &&
        parse_de_u8(s_lp[j], &dv) && dv <= 125 &&
        cz_strcmp(s_lp[j + 1], "\tADD\tHL, DE") == 0) {
        off = dv;
        j += 2;
    } else {
        while (j < s_nlines && off < 4 &&
               cz_strcmp(s_lp[j], "\tINC\tHL") == 0) {
            off++;
            j++;
        }
    }
    if (j + 3 < s_nlines && off <= 125 &&
        cz_strcmp(s_lp[j], "\tLD\tE, (HL)") == 0 &&
        cz_strcmp(s_lp[j + 1], "\tINC\tHL") == 0 &&
        cz_strcmp(s_lp[j + 2], "\tLD\tD, (HL)") == 0 &&
        cz_strcmp(s_lp[j + 3], "\tEX\tDE, HL") == 0) {
        fmt_iy_disp(l0, "\tLD\tL, ", off, "");
        fmt_iy_disp(s_lp[i + 1], "\tLD\tH, ", off + 1, "");
        del_lines(i + 2, (j + 4) - (i + 2));
        return 1;
    }
    if (j + 1 < s_nlines && off <= 126 &&
        cz_strcmp(s_lp[j], "\tLD\tL, (HL)") == 0 &&
        cz_strcmp(s_lp[j + 1], "\tLD\tH, 0") == 0) {
        fmt_iy_disp(l0, "\tLD\tL, ", off, "");
        cz_strcpy(s_lp[i + 1], "\tLD\tH, 0", OPT_LINE_LEN);
        del_lines(i + 2, (j + 2) - (i + 2));
        return 1;
    }
    if (j + 2 < s_nlines && off <= 126 &&
        cz_strcmp(s_lp[j], "\tLD\tA, (HL)") == 0 &&
        (cz_strcmp(s_lp[j + 1], "\tOR\tA") == 0 ||
         starts_with(s_lp[j + 1], "\tCP\t") ||
         cz_strcmp(s_lp[j + 1], "\tXOR\t080H") == 0) &&
        (starts_with(s_lp[j + 2], "\tJP\t") ||
         starts_with(s_lp[j + 2], "\tJR\t"))) {
        fmt_iy_disp(l0, "\tLD\tA, ", off, "");
        del_lines(i + 1, j - i);
        return 1;
    }
    if (j < s_nlines && off <= 126 &&
        starts_with(s_lp[j], "\tLD\t(HL), ") &&
        s_lp[j][10] >= '0' && s_lp[j][10] <= '9' &&
        is_hl_dead(j + 1)) {
        char imm[12];
        cz_strcpy(imm, s_lp[j] + 8, sizeof(imm));
        fmt_iy_disp(l0, "\tLD\t", off, imm);
        del_lines(i + 1, j - i);
        return 1;
    }
    return 0;
}

static unsigned int count_lbl_refs(const char *lbl)
{
    unsigned int k, cnt = 0, tl = cz_strlen(lbl);
    for (k = 0; k < s_nlines; k++) {
        const char *s = s_lp[k];
        if (starts_with(s, lbl) && s[tl] == ':' && s[tl + 1] == 0) {
            cnt++;
        } else {
            unsigned int off = jp_target_off(s);
            if (off && cz_strcmp(s + off, lbl) == 0) cnt++;
            else if (starts_with(s, "\tDW\t") && cz_strcmp(s + 4, lbl) == 0) {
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
    if (!is_label_line(s_lp[0])) return;
    if (cz_strcmp(s_lp[1], "\tPUSH\tIX") != 0 ||
        cz_strcmp(s_lp[2], "\tLD\tIX, 0") != 0 ||
        cz_strcmp(s_lp[3], "\tADD\tIX, SP") != 0) {
        return;
    }
    ret_idx = s_nlines - 3;
    if (cz_strcmp(s_lp[ret_idx], "\tLD\tSP, IX") != 0 ||
        cz_strcmp(s_lp[ret_idx + 1], "\tPOP\tIX") != 0 ||
        cz_strcmp(s_lp[ret_idx + 2], "\tRET") != 0) {
        return;
    }
    for (i = 4; i < ret_idx; i++) {
        if (contains_str(s_lp[i], "IX") ||
            contains_str(s_lp[i], "SP") ||
            cz_strcmp(s_lp[i], ";#asm") == 0) {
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
        char *l0 = s_lp[i];
        char c1;

        if (cz_strcmp(l0, ";#asm") == 0) {
            in_asm = 1;
            i++;
            continue;
        }
        if (cz_strcmp(l0, ";#endasm") == 0) {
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
                cz_strcmp(l0, "\tPUSH\tHL") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tPOP\tDE") == 0) {
                cz_strcpy(l0, "\tEX\tDE, HL", OPT_LINE_LEN);
                del_lines(i + 1, 1);
                goto matched;
            }

            /* Rule 1b: POP DE / EX DE, HL / (POP DE | LD DE,) -> POP HL */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tPOP\tDE") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tEX\tDE, HL") == 0 &&
                (cz_strcmp(s_lp[i + 2], "\tPOP\tDE") == 0 ||
                 starts_with(s_lp[i + 2], "\tLD\tDE, "))) {
                cz_strcpy(l0, "\tPOP\tHL", OPT_LINE_LEN);
                del_lines(i + 1, 1);
                goto matched;
            }

            /* Rule 2: PUSH HL / LD HL, imm|global / POP DE */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tPUSH\tHL") == 0 &&
                (is_const_ld_hl(s_lp[i + 1], 0) ||
                 is_global_ld_hl(s_lp[i + 1])) &&
                cz_strcmp(s_lp[i + 2], "\tPOP\tDE") == 0) {
                cz_strcpy(l0, "\tEX\tDE, HL", OPT_LINE_LEN);
                del_lines(i + 2, 1);
                goto matched;
            }

            /* Rule 3: PUSH HL / LD L,(IX+d) / LD H,(IX+d+1) / POP DE */
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tPUSH\tHL") == 0 &&
                is_local_ld_hl(i + 1) &&
                cz_strcmp(s_lp[i + 3], "\tPOP\tDE") == 0) {
                cz_strcpy(l0, "\tEX\tDE, HL", OPT_LINE_LEN);
                del_lines(i + 3, 1);
                goto matched;
            }
            /* Rule 3c: PUSH HL / global byte load / POP DE -> EX DE, HL */
            if (i + 4 < s_nlines &&
                cz_strcmp(l0, "\tPUSH\tHL") == 0 &&
                starts_with(s_lp[i + 1], "\tLD\tA, (_G_") &&
                cz_strcmp(s_lp[i + 2], "\tLD\tL, A") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tLD\tH, 0") == 0 &&
                cz_strcmp(s_lp[i + 4], "\tPOP\tDE") == 0) {
                cz_strcpy(l0, "\tEX\tDE, HL", OPT_LINE_LEN);
                del_lines(i + 4, 1);
                goto matched;
            }
            if (i + 7 < s_nlines &&
                cz_strcmp(l0, "\tPUSH\tHL") == 0 &&
                starts_with(s_lp[i + 1], "\tLD\tA, (_G_") &&
                cz_strcmp(s_lp[i + 2], "\tLD\tL, A") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tRLCA") == 0 &&
                cz_strcmp(s_lp[i + 4], "\tSBC\tA, A") == 0 &&
                cz_strcmp(s_lp[i + 5], "\tLD\tH, A") == 0 &&
                cz_strcmp(s_lp[i + 6], "\tPOP\tDE") == 0) {
                cz_strcpy(l0, "\tEX\tDE, HL", OPT_LINE_LEN);
                del_lines(i + 6, 1);
                goto matched;
            }
            /* Rule 3b: PUSH HL / POP IY / PUSH IY / POP HL -> drop reload */
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tPUSH\tHL") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tPOP\tIY") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tPUSH\tIY") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tPOP\tHL") == 0) {
                del_lines(i + 2, 2);
                goto matched;
            }
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tPUSH\tIY") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tPOP\tHL") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tPUSH\tHL") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tPOP\tIY") == 0) {
                del_lines(i + 2, 2);
                goto matched;
            }
            /* Rule 3e: PUSH IY / POP HL / PUSH HL / <hl_dead> -> PUSH IY */
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tPUSH\tIY") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tPOP\tHL") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tPUSH\tHL") == 0 &&
                is_hl_dead(i + 3)) {
                del_lines(i + 1, 2);
                goto matched;
            }
            /* Rule 3g: PUSH BC / load HL / POP DE / ADD HL, DE -> load / ADD HL, BC */
            if (cz_strcmp(l0, "\tPUSH\tBC") == 0) {
                if (i + 3 < s_nlines &&
                    (is_const_ld_hl(s_lp[i + 1], 0) ||
                     is_global_ld_hl(s_lp[i + 1])) &&
                    cz_strcmp(s_lp[i + 2], "\tPOP\tDE") == 0 &&
                    cz_strcmp(s_lp[i + 3], "\tADD\tHL, DE") == 0) {
                    cz_strcpy(s_lp[i + 3], "\tADD\tHL, BC", OPT_LINE_LEN);
                    del_lines(i + 2, 1);
                    del_lines(i, 1);
                    goto matched;
                }
                if (i + 5 < s_nlines &&
                    starts_with(s_lp[i + 1], "\tLD\tA, (_G_") &&
                    cz_strcmp(s_lp[i + 2], "\tLD\tL, A") == 0 &&
                    cz_strcmp(s_lp[i + 3], "\tLD\tH, 0") == 0 &&
                    cz_strcmp(s_lp[i + 4], "\tPOP\tDE") == 0 &&
                    cz_strcmp(s_lp[i + 5], "\tADD\tHL, DE") == 0) {
                    cz_strcpy(s_lp[i + 5], "\tADD\tHL, BC", OPT_LINE_LEN);
                    del_lines(i + 4, 1);
                    del_lines(i, 1);
                    goto matched;
                }
            }
            /* Rule 3f: Dead post-inc save PUSH HL / INC|DEC / LD (_G),HL /
             *          POP DE / EX DE, HL / <hl_dead> */
            if (i + 5 < s_nlines &&
                cz_strcmp(l0, "\tPUSH\tHL") == 0 &&
                (cz_strcmp(s_lp[i + 1], "\tINC\tHL") == 0 ||
                 cz_strcmp(s_lp[i + 1], "\tDEC\tHL") == 0) &&
                starts_with(s_lp[i + 2], "\tLD\t(_G_") &&
                contains_str(s_lp[i + 2], "), HL") &&
                cz_strcmp(s_lp[i + 3], "\tPOP\tDE") == 0 &&
                cz_strcmp(s_lp[i + 4], "\tEX\tDE, HL") == 0 &&
                is_hl_dead(i + 5)) {
                del_lines(i + 3, 2);
                del_lines(i, 1);
                goto matched;
            }
            /* Rule 3h: IY-indexed struct field loads and immediate byte store */
            if (opt_iy_field(i)) goto matched;
        } else if (c1 == 'E') {
            /* Rule 4: EX DE, HL / EX DE, HL -> delete both */
            if (i + 1 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tEX\tDE, HL") == 0) {
                del_lines(i, 2);
                goto matched;
            }

            /* Rule 4b: EX DE, HL / LD HL, imm / LD A, L / LD (DE), A
             * when HL is dead afterward -> LD (HL), imm8 */
            if (i + 4 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) &&
                cz_strcmp(s_lp[i + 2], "\tLD\tA, L") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tLD\t(DE), A") == 0 &&
                cz_strcmp(s_lp[i + 4], "\tINC\tDE") != 0 &&
                is_hl_dead(i + 4)) {
                char tmp[24];
                cz_strcpy(tmp, "\tLD\t(HL), ", sizeof(tmp));
                fmt_hex2(tmp + 10, v & 0xFFU);
                cz_strcpy(l0, tmp, OPT_LINE_LEN);
                del_lines(i + 1, 3);
                goto matched;
            }

            /* Rule 4c: EX DE, HL / LD HL, imm / ADD HL, DE -> LD DE, imm / ADD */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) && v > 2 &&
                cz_strcmp(s_lp[i + 2], "\tADD\tHL, DE") == 0) {
                char tmp[24];
                cz_strcpy(tmp, "\tLD\tDE, ", sizeof(tmp));
                cz_strcpy(tmp + 8, s_lp[i + 1] + 8, sizeof(tmp) - 8);
                cz_strcpy(l0, tmp, OPT_LINE_LEN);
                del_lines(i + 1, 1);
                goto matched;
            }

            /* Rule 4d: EX DE, HL / LD HL, (_G_x) / EX DE, HL -> LD DE, (_G_x) */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                starts_with(s_lp[i + 1], "\tLD\tHL, (_G_") &&
                cz_strcmp(s_lp[i + 2], "\tEX\tDE, HL") == 0) {
                char tmp[OPT_LINE_LEN];
                cz_strcpy(tmp, "\tLD\tDE, ", sizeof(tmp));
                cz_strcpy(tmp + 8, s_lp[i + 1] + 8, sizeof(tmp) - 8);
                cz_strcpy(l0, tmp, OPT_LINE_LEN);
                del_lines(i + 1, 2);
                goto matched;
            }

            /* Rule 5: Constant add (0, 1, 2) with EX DE,HL / LD HL,k / ADD */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) && v <= 2 &&
                cz_strcmp(s_lp[i + 2], "\tADD\tHL, DE") == 0) {
                if (v == 0) {
                    del_lines(i, 3);
                } else if (v == 1) {
                    cz_strcpy(l0, "\tINC\tHL", OPT_LINE_LEN);
                    del_lines(i + 1, 2);
                } else {
                    cz_strcpy(l0, "\tINC\tHL", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 1], "\tINC\tHL", OPT_LINE_LEN);
                    del_lines(i + 2, 1);
                }
                goto matched;
            }

            /* Rule 6: Constant sub (1, 2) */
            if (i + 4 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) && (v == 1 || v == 2) &&
                cz_strcmp(s_lp[i + 2], "\tEX\tDE, HL") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tOR\tA") == 0 &&
                cz_strcmp(s_lp[i + 4], "\tSBC\tHL, DE") == 0) {
                if (v == 1) {
                    cz_strcpy(l0, "\tDEC\tHL", OPT_LINE_LEN);
                    del_lines(i + 1, 4);
                } else {
                    cz_strcpy(l0, "\tDEC\tHL", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 1], "\tDEC\tHL", OPT_LINE_LEN);
                    del_lines(i + 2, 3);
                }
                goto matched;
            }

            /* Rule 7: Zero comparison folding before LD HL, 1 or JP Z|NZ */
            if (i + 4 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) && v == 0 &&
                cz_strcmp(s_lp[i + 2], "\tOR\tA") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tSBC\tHL, DE") == 0 &&
                !(i + 7 < s_nlines &&
                  cz_strcmp(s_lp[i + 7], "\tSBC\tHL, DE") == 0) &&
                (cz_strcmp(s_lp[i + 4], "\tLD\tHL, 1") == 0 ||
                 starts_with(s_lp[i + 4], "\tJP\tZ, _L") ||
                 starts_with(s_lp[i + 4], "\tJP\tNZ, _L"))) {
                cz_strcpy(l0, "\tLD\tA, H", OPT_LINE_LEN);
                cz_strcpy(s_lp[i + 1], "\tOR\tL", OPT_LINE_LEN);
                del_lines(i + 2, 2);
                goto matched;
            }
            /* Rule 7b: EX DE, HL / LD HL, imm / OR A / SBC HL, DE / JP Z|NZ
             *          -> LD DE, imm / OR A / SBC HL, DE / JP Z|NZ */
            if (i + 4 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) && v != 0 &&
                cz_strcmp(s_lp[i + 2], "\tOR\tA") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tSBC\tHL, DE") == 0 &&
                !(i + 7 < s_nlines &&
                  cz_strcmp(s_lp[i + 7], "\tSBC\tHL, DE") == 0) &&
                (starts_with(s_lp[i + 4], "\tJP\tZ, _L") ||
                 starts_with(s_lp[i + 4], "\tJP\tNZ, _L"))) {
                char tmp[24];
                cz_strcpy(tmp, "\tLD\tDE, ", sizeof(tmp));
                cz_strcpy(tmp + 8, s_lp[i + 1] + 8, sizeof(tmp) - 8);
                cz_strcpy(l0, tmp, OPT_LINE_LEN);
                del_lines(i + 1, 1);
                goto matched;
            }

            /* Rule 8: Constant multiply strength reduction */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) &&
                cz_strcmp(s_lp[i + 2], "\tCALL\t__cz_mul16") == 0) {
                if (v == 0) {
                    cz_strcpy(l0, "\tLD\tHL, 00000H", OPT_LINE_LEN);
                    del_lines(i + 1, 2);
                    goto matched;
                } else if (v == 1) {
                    del_lines(i, 3);
                    goto matched;
                } else if (v == 2) {
                    cz_strcpy(l0, "\tADD\tHL, HL", OPT_LINE_LEN);
                    del_lines(i + 1, 2);
                    goto matched;
                } else if (v == 4) {
                    cz_strcpy(l0, "\tADD\tHL, HL", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 1], "\tADD\tHL, HL", OPT_LINE_LEN);
                    del_lines(i + 2, 1);
                    goto matched;
                } else if (v == 8) {
                    cz_strcpy(l0, "\tADD\tHL, HL", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 1], "\tADD\tHL, HL", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 2], "\tADD\tHL, HL", OPT_LINE_LEN);
                    s_opts_applied++;
                    goto matched;
                } else if (v == 256) {
                    cz_strcpy(l0, "\tLD\tH, L", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 1], "\tLD\tL, 0", OPT_LINE_LEN);
                    del_lines(i + 2, 1);
                    goto matched;
                }
            }

            /* Rule 8b: Power-of-two unsigned div/mod strength reduction */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) &&
                cz_strcmp(s_lp[i + 2], "\tCALL\t__cz_udiv16") == 0) {
                if (i + 3 < s_nlines &&
                    cz_strcmp(s_lp[i + 3], "\tEX\tDE, HL") == 0) {
                    /* Unsigned modulo by power of two */
                    if (v == 256) {
                        cz_strcpy(l0, "\tLD\tH, 0", OPT_LINE_LEN);
                        del_lines(i + 1, 3);
                        goto matched;
                    }
                    if (v >= 2 && v <= 128 && (v & (v - 1)) == 0) {
                        char tmp[24];
                        cz_strcpy(l0, "\tLD\tA, L", OPT_LINE_LEN);
                        cz_strcpy(tmp, "\tAND\t", sizeof(tmp));
                        fmt_hex2(tmp + 5, v - 1);
                        cz_strcpy(s_lp[i + 1], tmp, OPT_LINE_LEN);
                        cz_strcpy(s_lp[i + 2], "\tLD\tL, A", OPT_LINE_LEN);
                        cz_strcpy(s_lp[i + 3], "\tLD\tH, 0", OPT_LINE_LEN);
                        s_opts_applied++;
                        goto matched;
                    }
                } else if (v == 2) {
                    cz_strcpy(l0, "\tSRL\tH", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 1], "\tRR\tL", OPT_LINE_LEN);
                    del_lines(i + 2, 1);
                    goto matched;
                } else if (v == 256) {
                    cz_strcpy(l0, "\tLD\tL, H", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 1], "\tLD\tH, 0", OPT_LINE_LEN);
                    del_lines(i + 2, 1);
                    goto matched;
                }
            }

            /* Rule 9: Constant shift strength reduction */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v)) {
                if (cz_strcmp(s_lp[i + 2], "\tCALL\t__cz_shl16") == 0 &&
                    (v == 1 || v == 2 || v == 3 || v == 8)) {
                    if (v == 8) {
                        cz_strcpy(l0, "\tLD\tH, L", OPT_LINE_LEN);
                        cz_strcpy(s_lp[i + 1], "\tLD\tL, 0", OPT_LINE_LEN);
                        del_lines(i + 2, 1);
                    } else {
                        cz_strcpy(l0, "\tADD\tHL, HL", OPT_LINE_LEN);
                        if (v == 1) {
                            del_lines(i + 1, 2);
                        } else if (v == 2) {
                            cz_strcpy(s_lp[i + 1], "\tADD\tHL, HL",
                                      OPT_LINE_LEN);
                            del_lines(i + 2, 1);
                        } else {
                            cz_strcpy(s_lp[i + 1], "\tADD\tHL, HL",
                                      OPT_LINE_LEN);
                            cz_strcpy(s_lp[i + 2], "\tADD\tHL, HL",
                                      OPT_LINE_LEN);
                            s_opts_applied++;
                        }
                    }
                    goto matched;
                }
                if (cz_strcmp(s_lp[i + 2], "\tCALL\t__cz_lsr16") == 0 &&
                    (v == 1 || v == 8)) {
                    if (v == 8) {
                        cz_strcpy(l0, "\tLD\tL, H", OPT_LINE_LEN);
                        cz_strcpy(s_lp[i + 1], "\tLD\tH, 0", OPT_LINE_LEN);
                    } else {
                        cz_strcpy(l0, "\tSRL\tH", OPT_LINE_LEN);
                        cz_strcpy(s_lp[i + 1], "\tRR\tL", OPT_LINE_LEN);
                    }
                    del_lines(i + 2, 1);
                    goto matched;
                }
                if (cz_strcmp(s_lp[i + 2], "\tCALL\t__cz_asr16") == 0 &&
                    v == 1) {
                    cz_strcpy(l0, "\tSRA\tH", OPT_LINE_LEN);
                    cz_strcpy(s_lp[i + 1], "\tRR\tL", OPT_LINE_LEN);
                    del_lines(i + 2, 1);
                    goto matched;
                }
            }
        } else if (c1 == 'L') {
            /* Rule 10: Redundant global store-then-reload */
            if (i + 1 < s_nlines &&
                starts_with(l0, "\tLD\t(_G_") &&
                contains_str(l0, "), HL") &&
                starts_with(s_lp[i + 1], "\tLD\tHL, (_G_")) {
                /* Compare variable name after (_G_ */
                const char *a = l0 + 8;
                const char *b = s_lp[i + 1] + 12;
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
                starts_with(s_lp[i + 1], "\tLD\tA, (_G_")) {
                const char *a = l0 + 8;
                const char *b = s_lp[i + 1] + 11;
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
                cz_strcmp(s_lp[i + 1], "\tLD\tA, L") == 0 &&
                starts_with(s_lp[i + 2], "\tSUB\t0") &&
                cz_strcmp(s_lp[i + 3], "\tOR\tH") == 0 &&
                jp_target_off(s_lp[i + 4])) {
                if (cz_strcmp(l0, s_lp[i + 5]) == 0) {
                    del_lines(i + 5, 1);
                    goto matched;
                }
                if (full_fn) {
                    const char *t = s_lp[i + 4] + jp_target_off(s_lp[i + 4]);
                    unsigned int tl = cz_strlen(t), k;
                    if (count_lbl_refs(t) == 2) {
                        for (k = 1; k + 1 < s_nlines; k++) {
                            if (is_label_line(s_lp[k]) &&
                                starts_with(s_lp[k], t) &&
                                s_lp[k][tl] == ':' && s_lp[k][tl + 1] == 0) {
                                if ((starts_with(s_lp[k - 1], "\tJP\t_L") ||
                                     starts_with(s_lp[k - 1], "\tJP\t__cz_r") ||
                                     cz_strcmp(s_lp[k - 1], "\tRET") == 0) &&
                                    cz_strcmp(l0, s_lp[k + 1]) == 0) {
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
                starts_with(s_lp[i + 1], "\tCP\t0") &&
                jp_target_off(s_lp[i + 2]) &&
                cz_strcmp(l0, s_lp[i + 3]) == 0) {
                del_lines(i + 3, 1);
                goto matched;
            }
            /* Rule 10u: LD L,(HL) / [LD H,0] / LD A,L / (OR A|CP|XOR 80H) */
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tLD\tL, (HL)") == 0) {
                unsigned int h0 = (cz_strcmp(s_lp[i + 1], "\tLD\tH, 0") == 0);
                unsigned int b = i + 1 + h0;
                if (b + 2 < s_nlines &&
                    cz_strcmp(s_lp[b], "\tLD\tA, L") == 0) {
                    unsigned int ji = 0;
                    if ((cz_strcmp(s_lp[b + 1], "\tOR\tA") == 0 ||
                         starts_with(s_lp[b + 1], "\tCP\t")) &&
                        jp_target_off(s_lp[b + 2])) {
                        ji = b + 2;
                    } else if (b + 3 < s_nlines &&
                               cz_strcmp(s_lp[b + 1], "\tXOR\t80H") == 0 &&
                               starts_with(s_lp[b + 2], "\tCP\t") &&
                               jp_target_off(s_lp[b + 3])) {
                        ji = b + 3;
                    }
                    if (ji && (ji + 1 >= s_nlines || is_hl_dead(ji + 1)) &&
                        is_lbl_hl_dead(s_lp[ji] + jp_target_off(s_lp[ji]))) {
                        cz_strcpy(l0, "\tLD\tA, (HL)", OPT_LINE_LEN);
                        del_lines(i + 1, 1 + h0);
                        goto matched;
                    }
                }
            }
            /* Rule 10d: Redundant LD L, A / LD A, L -> drop LD A, L */
            if (i + 1 < s_nlines &&
                cz_strcmp(l0, "\tLD\tL, A") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tLD\tA, L") == 0) {
                del_lines(i + 1, 1);
                goto matched;
            }
            /* Rule 10c: Duplicate or dead sign-ext (LD A,L/RLCA/SBC/LD H,A) */
            if (is_sext_l(i)) {
                if (is_sext_l(i + 4)) {
                    del_lines(i + 4, 4);
                    goto matched;
                }
                if (i + 4 < s_nlines &&
                    cz_strcmp(s_lp[i + 4], "\tLD\tH, 0") == 0) {
                    del_lines(i, 4);
                    goto matched;
                }
                if (i + 6 < s_nlines &&
                    cz_strcmp(s_lp[i + 4], "\tLD\tA, L") == 0 &&
                    starts_with(s_lp[i + 5], "\tLD\t(_G_") &&
                    contains_str(s_lp[i + 5], "), A") &&
                    is_hl_dead(i + 6)) {
                    del_lines(i, 4);
                    goto matched;
                }
                if (i + 7 < s_nlines &&
                    cz_strcmp(s_lp[i + 4], "\tPOP\tDE") == 0 &&
                    cz_strcmp(s_lp[i + 5], "\tLD\tA, L") == 0 &&
                    cz_strcmp(s_lp[i + 6], "\tLD\t(DE), A") == 0 &&
                    is_hl_dead(i + 7)) {
                    del_lines(i, 4);
                    goto matched;
                }
                if (i + 6 < s_nlines &&
                    cz_strcmp(s_lp[i + 4], "\tLD\tA, L") == 0 &&
                    (starts_with(s_lp[i + 5], "\tCP\t") ||
                     cz_strcmp(s_lp[i + 5], "\tOR\tA") == 0) &&
                    jp_target_off(s_lp[i + 6]) &&
                    (i + 7 >= s_nlines || is_hl_dead(i + 7)) &&
                    is_lbl_hl_dead(s_lp[i + 6] + jp_target_off(s_lp[i + 6]))) {
                    del_lines(i, 4);
                    goto matched;
                }
                if (i + 7 < s_nlines &&
                    cz_strcmp(s_lp[i + 4], "\tLD\tA, L") == 0 &&
                    cz_strcmp(s_lp[i + 5], "\tXOR\t80H") == 0 &&
                    starts_with(s_lp[i + 6], "\tCP\t") &&
                    jp_target_off(s_lp[i + 7]) &&
                    (i + 8 >= s_nlines || is_hl_dead(i + 8)) &&
                    is_lbl_hl_dead(s_lp[i + 7] + jp_target_off(s_lp[i + 7]))) {
                    del_lines(i, 4);
                    goto matched;
                }
                if (i + 5 < s_nlines &&
                    cz_strcmp(s_lp[i + 4], "\tBIT\t7, L") == 0 &&
                    jp_target_off(s_lp[i + 5]) &&
                    (i + 6 >= s_nlines || is_hl_dead(i + 6)) &&
                    is_lbl_hl_dead(s_lp[i + 5] + jp_target_off(s_lp[i + 5]))) {
                    del_lines(i, 4);
                    goto matched;
                }
            }
            /* Rule 10c2: 3-line RLCA / SBC A, A / LD H, A after LD L, A */
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tLD\tL, A") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tRLCA") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tSBC\tA, A") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tLD\tH, A") == 0) {
                if (i + 6 < s_nlines &&
                    cz_strcmp(s_lp[i + 4], "\tLD\tA, L") == 0 &&
                    (starts_with(s_lp[i + 5], "\tCP\t") ||
                     cz_strcmp(s_lp[i + 5], "\tOR\tA") == 0) &&
                    jp_target_off(s_lp[i + 6]) &&
                    (i + 7 >= s_nlines || is_hl_dead(i + 7)) &&
                    is_lbl_hl_dead(s_lp[i + 6] + jp_target_off(s_lp[i + 6]))) {
                    del_lines(i, 5);
                    goto matched;
                }
                if (i + 7 < s_nlines &&
                    cz_strcmp(s_lp[i + 4], "\tLD\tA, L") == 0 &&
                    cz_strcmp(s_lp[i + 5], "\tXOR\t80H") == 0 &&
                    starts_with(s_lp[i + 6], "\tCP\t") &&
                    jp_target_off(s_lp[i + 7]) &&
                    (i + 8 >= s_nlines || is_hl_dead(i + 8)) &&
                    is_lbl_hl_dead(s_lp[i + 7] + jp_target_off(s_lp[i + 7]))) {
                    del_lines(i, 5);
                    goto matched;
                }
            }
            /* Rule 16a: Fold LD HL,1 / JP cc,_L5.. / DEC HL / _L5..: /
             *           LD A,H / OR L / JP Z|NZ, _L2 -> JP [!]cc, _L2 */
            if (i + 6 < s_nlines &&
                cz_strcmp(l0, "\tLD\tHL, 1") == 0 &&
                (starts_with(s_lp[i + 1], "\tJP\tZ, _L5") ||
                 starts_with(s_lp[i + 1], "\tJP\tNZ, _L5") ||
                 starts_with(s_lp[i + 1], "\tJP\tC, _L5") ||
                 starts_with(s_lp[i + 1], "\tJP\tNC, _L5")) &&
                cz_strcmp(s_lp[i + 2], "\tDEC\tHL") == 0 &&
                is_label_line(s_lp[i + 3]) &&
                cz_strcmp(s_lp[i + 4], "\tLD\tA, H") == 0 &&
                cz_strcmp(s_lp[i + 5], "\tOR\tL") == 0 &&
                (starts_with(s_lp[i + 6], "\tJP\tZ, _L") ||
                 starts_with(s_lp[i + 6], "\tJP\tNZ, _L"))) {
                const char *l1 = (s_lp[i + 1][5] == ',') ? (s_lp[i + 1] + 7)
                                                         : (s_lp[i + 1] + 8);
                unsigned int tl = cz_strlen(l1);
                if (starts_with(s_lp[i + 3], l1) &&
                    s_lp[i + 3][tl] == ':' && s_lp[i + 3][tl + 1] == 0 &&
                    count_lbl_refs(l1) == 2) {
                    int inv = (s_lp[i + 6][4] == 'Z');
                    const char *l2 = inv ? (s_lp[i + 6] + 7)
                                         : (s_lp[i + 6] + 8);
                    char jb[32];
                    char cc0 = s_lp[i + 1][4], cc1 = s_lp[i + 1][5];
                    if (cc0 == 'Z') {
                        cz_strcpy(jb, inv ? "\tJP\tNZ, " : "\tJP\tZ, ",
                                  sizeof(jb));
                    } else if (cc0 == 'N' && cc1 == 'Z') {
                        cz_strcpy(jb, inv ? "\tJP\tZ, " : "\tJP\tNZ, ",
                                  sizeof(jb));
                    } else if (cc0 == 'C') {
                        cz_strcpy(jb, inv ? "\tJP\tNC, " : "\tJP\tC, ",
                                  sizeof(jb));
                    } else {
                        cz_strcpy(jb, inv ? "\tJP\tC, " : "\tJP\tNC, ",
                                  sizeof(jb));
                    }
                    cz_strcpy(jb + cz_strlen(jb), l2,
                              sizeof(jb) - cz_strlen(jb));
                    cz_strcpy(l0, jb, OPT_LINE_LEN);
                    del_lines(i + 1, 6);
                    goto matched;
                }
            }
            /* Rule 16b: Fold 1/0 or 0/1 short-circuit materialization before
             *           LD A,H / OR L / JP Z|NZ, _L7 */
            if (i + 7 < s_nlines &&
                is_const_ld_hl(l0, &v) && v <= 1 &&
                starts_with(s_lp[i + 1], "\tJP\t_L") &&
                is_label_line(s_lp[i + 2]) &&
                is_const_ld_hl(s_lp[i + 3], &v) && v <= 1 &&
                is_label_line(s_lp[i + 4]) &&
                cz_strcmp(s_lp[i + 5], "\tLD\tA, H") == 0 &&
                cz_strcmp(s_lp[i + 6], "\tOR\tL") == 0 &&
                (starts_with(s_lp[i + 7], "\tJP\tZ, _L") ||
                 starts_with(s_lp[i + 7], "\tJP\tNZ, _L"))) {
                unsigned int v1 = 0, v2 = 0;
                const char *l_dn = s_lp[i + 1] + 4;
                unsigned int dl = cz_strlen(l_dn);
                is_const_ld_hl(l0, &v1);
                is_const_ld_hl(s_lp[i + 3], &v2);
                if (v1 != v2 && starts_with(s_lp[i + 4], l_dn) &&
                    s_lp[i + 4][dl] == ':' && s_lp[i + 4][dl + 1] == 0 &&
                    count_lbl_refs(l_dn) == 2) {
                    int br_z = (s_lp[i + 7][4] == 'Z');
                    const char *l7 = br_z ? (s_lp[i + 7] + 7)
                                          : (s_lp[i + 7] + 8);
                    char jtgt[32];
                    cz_strcpy(jtgt, "\tJP\t", sizeof(jtgt));
                    cz_strcpy(jtgt + 4, l7, sizeof(jtgt) - 4);
                    if ((v1 == 1 && br_z) || (v1 == 0 && !br_z)) {
                        /* v1 falls through to _L9, v2 jumps to _L7 */
                        cz_strcpy(s_lp[i + 3], jtgt, OPT_LINE_LEN);
                        del_lines(i + 5, 3);
                        del_lines(i, 1);
                    } else {
                        /* v1 jumps to _L7, v2 falls through to _L9 */
                        cz_strcpy(s_lp[i + 1], jtgt, OPT_LINE_LEN);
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
                cz_strcmp(s_lp[i + 1], "\tLD\tL, A") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tLD\tH, 0") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tPUSH\tHL") == 0 &&
                (cz_strcmp(s_lp[i + 4], "\tINC\tHL") == 0 ||
                 cz_strcmp(s_lp[i + 4], "\tDEC\tHL") == 0)) {
                unsigned int off = 5;
                if (cz_strcmp(s_lp[i + off], "\tLD\tH, 0") == 0) off++;
                if (i + off + 4 < s_nlines &&
                    cz_strcmp(s_lp[i + off], "\tLD\tA, L") == 0 &&
                    starts_with(s_lp[i + off + 1], "\tLD\t(_G_") &&
                    contains_str(s_lp[i + off + 1], "), A") &&
                    cz_strcmp(s_lp[i + off + 2], "\tPOP\tDE") == 0 &&
                    cz_strcmp(s_lp[i + off + 3], "\tEX\tDE, HL") == 0 &&
                    is_hl_dead(i + off + 4)) {
                    const char *a = l0 + 8;
                    const char *b = s_lp[i + off + 1] + 5;
                    unsigned int k = 0;
                    while (a[k] && a[k] != ')' && a[k] == b[k]) k++;
                    if (a[k] == ')' && b[k] == ')') {
                        char hbuf[OPT_LINE_LEN];
                        unsigned int p = 0;
                        cz_strcpy(hbuf, "\tLD\tHL, ", sizeof(hbuf));
                        p = 8;
                        for (k = 0; a[k] && a[k] != ')' && p + 2 < sizeof(hbuf);
                             k++) hbuf[p++] = a[k];
                        hbuf[p] = 0;
                        cz_strcpy(l0, hbuf, OPT_LINE_LEN);
                        cz_strcpy(s_lp[i + 1],
                                  (s_lp[i + 4][1] == 'I') ? "\tINC\t(HL)"
                                                          : "\tDEC\t(HL)",
                                  OPT_LINE_LEN);
                        del_lines(i + 2, off + 2);
                        goto matched;
                    }
                }
            }
            /* Rule 10q: Global u8 load followed by CP or 8-bit SBC compare */
            if (i + 4 < s_nlines &&
                starts_with(l0, "\tLD\tA, (_G_") &&
                cz_strcmp(s_lp[i + 1], "\tLD\tL, A") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tLD\tH, 0") == 0) {
                unsigned int cv = 0;
                if (starts_with(s_lp[i + 3], "\tCP\t") &&
                    (starts_with(s_lp[i + 4], "\tJP\t") ||
                     starts_with(s_lp[i + 4], "\tJR\t")) &&
                    (i + 5 >= s_nlines || is_hl_dead(i + 5))) {
                    del_lines(i + 1, 2);
                    goto matched;
                }
                if (i + 6 < s_nlines &&
                    parse_de_u8(s_lp[i + 3], &cv) &&
                    cz_strcmp(s_lp[i + 4], "\tOR\tA") == 0 &&
                    cz_strcmp(s_lp[i + 5], "\tSBC\tHL, DE") == 0 &&
                    (starts_with(s_lp[i + 6], "\tJP\tZ, _L") ||
                     starts_with(s_lp[i + 6], "\tJP\tNZ, _L") ||
                     starts_with(s_lp[i + 6], "\tJP\tC, _L") ||
                     starts_with(s_lp[i + 6], "\tJP\tNC, _L"))) {
                    char cbuf[20];
                    cz_strcpy(cbuf, "\tCP\t", sizeof(cbuf));
                    fmt_hex2(cbuf + 4, cv);
                    cz_strcpy(s_lp[i + 1], cbuf, OPT_LINE_LEN);
                    del_lines(i + 2, 4);
                    goto matched;
                }
                if (i + 4 < s_nlines &&
                    starts_with(s_lp[i + 3], "\tLD\t(_G_") &&
                    contains_str(s_lp[i + 3], "), A") &&
                    is_hl_dead(i + 4)) {
                    del_lines(i + 1, 2);
                    goto matched;
                }
                if (i + 5 < s_nlines &&
                    cz_strcmp(s_lp[i + 3], "\tLD\tA, H") == 0 &&
                    cz_strcmp(s_lp[i + 4], "\tOR\tL") == 0 &&
                    (starts_with(s_lp[i + 5], "\tJP\tZ, _L") ||
                     starts_with(s_lp[i + 5], "\tJP\tNZ, _L")) &&
                    (i + 6 >= s_nlines || is_hl_dead(i + 6))) {
                    cz_strcpy(s_lp[i + 1], "\tOR\tA", OPT_LINE_LEN);
                    del_lines(i + 2, 3);
                    goto matched;
                }
            }
            /* Rule 10r: Fold LD HL, _G_x / LD DE, imm / ADD HL, DE */
            if (i + 2 < s_nlines &&
                starts_with(l0, "\tLD\tHL, _G_") &&
                starts_with(s_lp[i + 1], "\tLD\tDE, 0") &&
                cz_strcmp(s_lp[i + 2], "\tADD\tHL, DE") == 0) {
                unsigned int l0n = cz_strlen(l0);
                unsigned int dlen = cz_strlen(s_lp[i + 1] + 8);
                if (l0n + 1 + dlen < OPT_LINE_LEN) {
                    l0[l0n] = '+';
                    cz_strcpy(l0 + l0n + 1, s_lp[i + 1] + 8,
                              OPT_LINE_LEN - l0n - 1);
                    del_lines(i + 1, 2);
                    goto matched;
                }
            }
            /* Rule 10s: Dead LD H, 0 before LD A, L / LD (_G_x), A */
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tLD\tH, 0") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tLD\tA, L") == 0 &&
                starts_with(s_lp[i + 2], "\tLD\t(_G_") &&
                contains_str(s_lp[i + 2], "), A") &&
                is_hl_dead(i + 3)) {
                del_lines(i, 1);
                goto matched;
            }
            /* Rule 10g: LD HL, imm (<256) / LD H, 0 -> drop LD H, 0 */
            if (i + 1 < s_nlines &&
                is_const_ld_hl(l0, &v) && v <= 0xFFU &&
                cz_strcmp(s_lp[i + 1], "\tLD\tH, 0") == 0) {
                del_lines(i + 1, 1);
                goto matched;
            }
            /* Rule 10h: LD HL, imm / INC|DEC HL -> folded LD HL, imm+-1 */
            if (i + 1 < s_nlines &&
                is_const_ld_hl(l0, &v) &&
                (cz_strcmp(s_lp[i + 1], "\tINC\tHL") == 0 ||
                 cz_strcmp(s_lp[i + 1], "\tDEC\tHL") == 0)) {
                char tmp[24];
                v = (s_lp[i + 1][1] == 'I') ? ((v + 1U) & 0xFFFFU)
                                            : ((v - 1U) & 0xFFFFU);
                cz_strcpy(tmp, "\tLD\tHL, ", sizeof(tmp));
                fmt_hex4(tmp + 8, v);
                cz_strcpy(l0, tmp, OPT_LINE_LEN);
                del_lines(i + 1, 1);
                goto matched;
            }
            /* Rule 10i: LD HL, imm / unary neg -> LD HL, -imm */
            if (i + 6 < s_nlines &&
                is_const_ld_hl(l0, &v) &&
                cz_strcmp(s_lp[i + 1], "\tXOR\tA") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tSUB\tL") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tLD\tL, A") == 0 &&
                cz_strcmp(s_lp[i + 4], "\tSBC\tA, A") == 0 &&
                cz_strcmp(s_lp[i + 5], "\tSUB\tH") == 0 &&
                cz_strcmp(s_lp[i + 6], "\tLD\tH, A") == 0) {
                char tmp[24];
                v = (0U - v) & 0xFFFFU;
                cz_strcpy(tmp, "\tLD\tHL, ", sizeof(tmp));
                fmt_hex4(tmp + 8, v);
                cz_strcpy(l0, tmp, OPT_LINE_LEN);
                del_lines(i + 1, 6);
                goto matched;
            }
            /* Rule 10j: LD HL, imm / LD A, L / LD (_G_x), A / <hl_clob>
             *           -> XOR A (or LD A, imm8) / LD (_G_x), A */
            if (i + 3 < s_nlines &&
                is_const_ld_hl(l0, &v) &&
                cz_strcmp(s_lp[i + 1], "\tLD\tA, L") == 0 &&
                starts_with(s_lp[i + 2], "\tLD\t(_G_") &&
                contains_str(s_lp[i + 2], "), A") &&
                is_hl_dead(i + 3)) {
                if ((v & 0xFFU) == 0) {
                    cz_strcpy(l0, "\tXOR\tA", OPT_LINE_LEN);
                } else {
                    char tmp[24];
                    cz_strcpy(tmp, "\tLD\tA, ", sizeof(tmp));
                    fmt_hex2(tmp + 7, v & 0xFFU);
                    cz_strcpy(l0, tmp, OPT_LINE_LEN);
                }
                del_lines(i + 1, 1);
                goto matched;
            }
            /* Rule 10k: LD HL, X / PUSH HL / LD HL, X -> drop dup LD HL, X */
            if (i + 2 < s_nlines &&
                (is_const_ld_hl(l0, 0) || is_global_ld_hl(l0)) &&
                cz_strcmp(s_lp[i + 1], "\tPUSH\tHL") == 0 &&
                cz_strcmp(l0, s_lp[i + 2]) == 0) {
                del_lines(i + 2, 1);
                goto matched;
            }
            /* Rule 10l: LD L, A / LD H, 0 / LD A, L -> drop LD A, L */
            if (i + 2 < s_nlines &&
                cz_strcmp(l0, "\tLD\tL, A") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tLD\tH, 0") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tLD\tA, L") == 0) {
                del_lines(i + 2, 1);
                goto matched;
            }
            /* Rule 10m: LD H, B / LD L, C / PUSH HL / <hl_dead> -> PUSH BC */
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tLD\tH, B") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tLD\tL, C") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tPUSH\tHL") == 0 &&
                is_hl_dead(i + 3)) {
                cz_strcpy(l0, "\tPUSH\tBC", OPT_LINE_LEN);
                del_lines(i + 1, 2);
                goto matched;
            }
            /* Rule 10n: Signed < 0 / >= 0 via BIT 7, H */
            if (i + 6 < s_nlines &&
                cz_strcmp(l0, "\tLD\tA, H") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tXOR\t80H") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tLD\tH, A") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tLD\tDE, 08000H") == 0 &&
                cz_strcmp(s_lp[i + 4], "\tOR\tA") == 0 &&
                cz_strcmp(s_lp[i + 5], "\tSBC\tHL, DE") == 0 &&
                (starts_with(s_lp[i + 6], "\tJP\tC, _L") ||
                 starts_with(s_lp[i + 6], "\tJP\tNC, _L")) &&
                (i + 7 >= s_nlines ||
                 (!starts_with(s_lp[i + 7], "\tJP\tZ, ") &&
                  !starts_with(s_lp[i + 7], "\tJP\tNZ, ")))) {
                char jbuf[32];
                if (s_lp[i + 6][4] == 'C') {
                    cz_strcpy(jbuf, "\tJP\tNZ, ", sizeof(jbuf));
                    cz_strcpy(jbuf + 8, s_lp[i + 6] + 7, sizeof(jbuf) - 8);
                } else {
                    cz_strcpy(jbuf, "\tJP\tZ, ", sizeof(jbuf));
                    cz_strcpy(jbuf + 7, s_lp[i + 6] + 8, sizeof(jbuf) - 7);
                }
                cz_strcpy(l0, "\tBIT\t7, H", OPT_LINE_LEN);
                cz_strcpy(s_lp[i + 1], jbuf, OPT_LINE_LEN);
                del_lines(i + 2, 5);
                goto matched;
            }
            /* Rule 10o: Sign-ext L then eq/ne compare vs 0..127 -> CP imm8 */
            if (is_sext_l(i) && i + 7 < s_nlines &&
                starts_with(s_lp[i + 4], "\tLD\tDE, 000") &&
                cz_strcmp(s_lp[i + 5], "\tOR\tA") == 0 &&
                cz_strcmp(s_lp[i + 6], "\tSBC\tHL, DE") == 0 &&
                (starts_with(s_lp[i + 7], "\tJP\tZ, _L") ||
                 starts_with(s_lp[i + 7], "\tJP\tNZ, _L"))) {
                const char *hp = s_lp[i + 4] + 11;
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
                    cz_strcpy(s_lp[i + 1], cbuf, OPT_LINE_LEN);
                    del_lines(i + 2, 5);
                    goto matched;
                }
            }
            /* Rule 10b: Dead load, duplicate store, redundant reg moves */
            if (i + 1 < s_nlines &&
                is_const_ld_hl(l0, 0) &&
                (is_const_ld_hl(s_lp[i + 1], 0) ||
                 is_global_ld_hl(s_lp[i + 1]))) {
                del_lines(i, 1);
                goto matched;
            }
            if (i + 1 < s_nlines &&
                starts_with(l0, "\tLD\t(_G_") &&
                cz_strcmp(l0, s_lp[i + 1]) == 0) {
                del_lines(i + 1, 1);
                goto matched;
            }
            if (i + 1 < s_nlines &&
                cz_strcmp(l0, "\tLD\tA, L") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tLD\tL, A") == 0) {
                del_lines(i + 1, 1);
                goto matched;
            }
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tLD\tB, H") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tLD\tC, L") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tLD\tH, B") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tLD\tL, C") == 0) {
                del_lines(i + 2, 2);
                goto matched;
            }
            if (i + 3 < s_nlines &&
                cz_strcmp(l0, "\tLD\tH, B") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tLD\tL, C") == 0 &&
                cz_strcmp(s_lp[i + 2], "\tLD\tB, H") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tLD\tC, L") == 0) {
                del_lines(i + 2, 2);
                goto matched;
            }

            /* Rule 15: Z180 TST peephole when A is dead after branch */
            if (s_z180 && i + 3 < s_nlines &&
                starts_with(l0, "\tLD\tA, ") &&
                starts_with(s_lp[i + 1], "\tAND\t0") &&
                (starts_with(s_lp[i + 2], "\tJP\tZ, _L") ||
                 starts_with(s_lp[i + 2], "\tJP\tNZ, _L")) &&
                (starts_with(s_lp[i + 3], "\tLD\tA, ") ||
                 cz_strcmp(s_lp[i + 3], "\tXOR\tA") == 0 ||
                 starts_with(s_lp[i + 3], "\tLD\tHL, ") ||
                 cz_strcmp(s_lp[i + 3], "\tRET") == 0)) {
                char tmp[OPT_LINE_LEN];
                cz_strcpy(tmp, "\tTST\t", OPT_LINE_LEN);
                cz_strcpy(tmp + 5, s_lp[i + 1] + 5, OPT_LINE_LEN - 5);
                cz_strcpy(s_lp[i + 1], tmp, OPT_LINE_LEN);
                s_opts_applied++;
                goto matched;
            }

            /* Rule 11: Redundant local store-then-reload */
            if (i + 3 < s_nlines &&
                starts_with(l0, "\tLD\t(IX") &&
                contains_str(l0, "), L") &&
                starts_with(s_lp[i + 1], "\tLD\t(IX") &&
                contains_str(s_lp[i + 1], "), H") &&
                starts_with(s_lp[i + 2], "\tLD\tL, (IX") &&
                starts_with(s_lp[i + 3], "\tLD\tH, (IX")) {
                const char *d1 = l0 + 4;
                const char *d2 = s_lp[i + 2] + 7;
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
            if (i + 2 < s_nlines &&
                starts_with(s_lp[i + 1], "\tJP\t_L") &&
                is_label_line(s_lp[i + 2]) &&
                (starts_with(l0, "\tJP\tZ, _L") ||
                 starts_with(l0, "\tJP\tNZ, _L") ||
                 starts_with(l0, "\tJP\tC, _L") ||
                 starts_with(l0, "\tJP\tNC, _L"))) {
                const char *l1 = (l0[5] == ',') ? (l0 + 7) : (l0 + 8);
                unsigned int tl = cz_strlen(l1);
                if (starts_with(s_lp[i + 2], l1) &&
                    s_lp[i + 2][tl] == ':' && s_lp[i + 2][tl + 1] == 0) {
                    char nb[32];
                    if (l0[4] == 'Z') cz_strcpy(nb, "\tJP\tNZ, ", sizeof(nb));
                    else if (l0[4] == 'N' && l0[5] == 'Z')
                        cz_strcpy(nb, "\tJP\tZ, ", sizeof(nb));
                    else if (l0[4] == 'C')
                        cz_strcpy(nb, "\tJP\tNC, ", sizeof(nb));
                    else cz_strcpy(nb, "\tJP\tC, ", sizeof(nb));
                    cz_strcpy(nb + cz_strlen(nb), s_lp[i + 1] + 4,
                              sizeof(nb) - cz_strlen(nb));
                    cz_strcpy(l0, nb, OPT_LINE_LEN);
                    del_lines(i + 1, 1);
                    goto matched;
                }
            }
            /* Rule 12: JP _Lx immediately followed by _Lx: */
            if (i + 1 < s_nlines &&
                starts_with(l0, "\tJP\t_L") &&
                is_label_line(s_lp[i + 1])) {
                const char *tgt = l0 + 4;
                unsigned int tl = cz_strlen(tgt);
                if (starts_with(s_lp[i + 1], tgt) &&
                    s_lp[i + 1][tl] == ':' &&
                    s_lp[i + 1][tl + 1] == 0) {
                    del_lines(i, 1);
                    goto matched;
                }
            }

            /* Rule 12b: Leaf JP _Lret -> RET when _Lret: is followed by RET */
            if (full_fn && s_nlines >= 2 && starts_with(l0, "\tJP\t_L") &&
                is_label_line(s_lp[s_nlines - 2]) &&
                cz_strcmp(s_lp[s_nlines - 1], "\tRET") == 0) {
                const char *tgt = l0 + 4;
                unsigned int tl = cz_strlen(tgt);
                if (starts_with(s_lp[s_nlines - 2], tgt) &&
                    s_lp[s_nlines - 2][tl] == ':' &&
                    s_lp[s_nlines - 2][tl + 1] == 0) {
                    cz_strcpy(l0, "\tRET", OPT_LINE_LEN);
                    s_opts_applied++;
                    goto matched;
                }
            }

            /* Rule 14a: Dead code immediately after unconditional JP */
            if (i + 1 < s_nlines &&
                starts_with(l0, "\tJP\t_L") &&
                !is_label_line(s_lp[i + 1]) &&
                !is_data_or_asm(s_lp[i + 1]) &&
                s_lp[i + 1][0] != ';') {
                del_lines(i + 1, 1);
                goto matched;
            }
        } else if (c1 == 'C') {
            /* Rule 13: Tail-call CALL _fn / RET -> JP _fn (never __callee!) */
            if (!s_in_bank && i + 1 < s_nlines &&
                starts_with(l0, "\tCALL\t_") &&
                !starts_with(l0, "\tCALL\t__") &&
                cz_strcmp(s_lp[i + 1], "\tRET") == 0 &&
                (i == 0 ||
                 (!starts_with(s_lp[i - 1], "\tPUSH\t") &&
                  !starts_with(s_lp[i - 1], "\tDB\t")))) {
                char tmp[OPT_LINE_LEN];
                cz_strcpy(tmp, "\tJP\t", OPT_LINE_LEN);
                cz_strcpy(tmp + 4, l0 + 6, OPT_LINE_LEN - 4);
                cz_strcpy(l0, tmp, OPT_LINE_LEN);
                del_lines(i + 1, 1);
                goto matched;
            }
        } else if (c1 == 'R') {
            /* Rule 14b: Dead code immediately after RET */
            if (i + 1 < s_nlines &&
                cz_strcmp(l0, "\tRET") == 0 &&
                !is_label_line(s_lp[i + 1]) &&
                !is_data_or_asm(s_lp[i + 1]) &&
                s_lp[i + 1][0] != ';') {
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
                   cz_strcmp(s_lp[i - 1], ";#endasm") != 0) {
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
    if (cz_strcmp(s, ";#asm") == 0 || cz_strcmp(s, ";#endasm") == 0 ||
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
    const char *tgt;
    unsigned int tl;

    for (i = 0; i < s_nlines; i++) {
        char *l = s_lp[i];
        if (!starts_with(l, "\tJP\t")) continue;
        if (starts_with(l + 4, "_L")) {
            tgt = l + 4;
        } else if (starts_with(l + 4, "Z, _L") ||
                   starts_with(l + 4, "C, _L")) {
            tgt = l + 7;
        } else if (starts_with(l + 4, "NZ, _L") ||
                   starts_with(l + 4, "NC, _L")) {
            tgt = l + 8;
        } else {
            continue;
        }
        tl = cz_strlen(tgt);
        for (j = 0; j < s_nlines; j++) {
            if (is_label_line(s_lp[j]) &&
                starts_with(s_lp[j], tgt) &&
                s_lp[j][tl] == ':' && s_lp[j][tl + 1] == 0) {
                unsigned int lo = (j > i) ? i : j;
                unsigned int hi = (j > i) ? j : i;
                unsigned int bytes = 0;
                int safe = 1;
                for (k = lo; k <= hi; k++) {
                    if (is_data_or_asm(s_lp[k]) && !is_inline_db_arg(k)) {
                        safe = 0;
                        break;
                    }
                    bytes += insn_max_bytes(s_lp[k]);
                    if (bytes > 118) {
                        safe = 0;
                        break;
                    }
                }
                if (safe) {
                    l[2] = 'R'; /* \tJP\t -> \tJR\t */
                    s_opts_applied++;
                }
                break;
            }
        }
    }
}

static int is_tail_term(const char *s)
{
    return cz_strcmp(s, "\tRET") == 0 || starts_with(s, "\tJP\t_L") ||
           cz_strcmp(s, "\tJP\t__cz_ret_ix") == 0 ||
           cz_strcmp(s, "\tJP\t__cz_ret_ixy") == 0;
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
        if (cz_strcmp(s_lp[i], ";#asm") == 0) { has_asm = 1; break; }
    }
    for (i = 0; i < s_nlines; i++) {
        char c1;
        if (has_asm) {
            if (cz_strcmp(s_lp[i], ";#asm") == 0) { in_asm = 1; continue; }
            if (cz_strcmp(s_lp[i], ";#endasm") == 0) { in_asm = 0; continue; }
        }
        if (in_asm || !is_tail_term(s_lp[i])) continue;
        c1 = s_lp[i][1];

        for (j = i + 3; j < s_nlines; j++) {
            unsigned int ml = 0;
            if (s_lp[j][1] != c1 || cz_strcmp(s_lp[i], s_lp[j]) != 0) continue;
            if (has_asm) {
                int j_asm = 0;
                unsigned int k;
                for (k = i; k <= j; k++) {
                    if (cz_strcmp(s_lp[k], ";#asm") == 0) { j_asm = 1; break; }
                }
                if (j_asm) continue;
            }
            while (ml < 10 && i > ml && j > ml && (i < j - ml - 1) &&
                   is_mergeable_insn(s_lp[i - 1 - ml]) &&
                   is_mergeable_insn(s_lp[j - 1 - ml]) &&
                   cz_strcmp(s_lp[i - 1 - ml], s_lp[j - 1 - ml]) == 0) {
                ml++;
            }
            if (ml >= 2) {
                char lbl[24], jcmd[32];
                unsigned int dst_start = j - ml;
                if (dst_start > 0 && is_label_line(s_lp[dst_start - 1])) {
                    unsigned int ln = cz_strlen(s_lp[dst_start - 1]);
                    if (ln >= sizeof(lbl)) ln = sizeof(lbl) - 1;
                    cz_strcpy(lbl, s_lp[dst_start - 1], ln);
                    lbl[ln - 1] = 0;
                } else {
                    char ldef[24];
                    if (s_nlines + 1 >= OPT_MAX_LINES) continue;
                    s_cj_id++;
                    fmt_cj_lbl(lbl, s_cj_id, 0);
                    fmt_cj_lbl(ldef, s_cj_id, 1);
                    if (!ins_line(dst_start, ldef)) continue;
                }
                cz_strcpy(jcmd, "\tJP\t", sizeof(jcmd));
                cz_strcpy(jcmd + 4, lbl, sizeof(jcmd) - 4);
                cz_strcpy(s_lp[i - ml], jcmd, OPT_LINE_LEN);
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
        if (cz_strcmp(s_lp[i], ";#asm") == 0) { in_asm = 1; i++; continue; }
        if (cz_strcmp(s_lp[i], ";#endasm") == 0) { in_asm = 0; i++; continue; }
        if (!in_asm && i + 3 < s_nlines &&
            starts_with(s_lp[i], "\tLD\tA, (_G_") &&
            cz_strcmp(s_lp[i + 1], "\tLD\tL, A") == 0 &&
            cz_strcmp(s_lp[i + 2], "\tLD\tH, 0") == 0 &&
            !starts_with(s_lp[i + 3], "\tCP\t") &&
            !starts_with(s_lp[i + 3], "\tOR\t") &&
            !starts_with(s_lp[i + 3], "\tAND\t") &&
            !starts_with(s_lp[i + 3], "\tXOR\t") &&
            !starts_with(s_lp[i + 3], "\tSUB\t") &&
            !starts_with(s_lp[i + 3], "\tADD\tA") &&
            !starts_with(s_lp[i + 3], "\tLD\t(") &&
            !starts_with(s_lp[i + 3], "\tBIT\t")) {
            char tmp[OPT_LINE_LEN];
            cz_strcpy(tmp, "\tLD\tHL, ", sizeof(tmp));
            cz_strcpy(tmp + 8, s_lp[i] + 7, sizeof(tmp) - 8);
            cz_strcpy(s_lp[i], tmp, OPT_LINE_LEN);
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
        if (is_data_or_asm(s_lp[i]) && !starts_with(s_lp[i], "\t.DBG") &&
            !is_inline_db_arg(i)) {
            return 0;
        }
    }
    for (i = 1; i + 1 < s_nlines; i++) {
        const char *s = s_lp[i], *nxt = s_lp[i + 1];
        char la[24], lb[24];
        unsigned int ln;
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
            unsigned int off = jp_target_off(s_lp[j]);
            if (off && cz_strcmp(s_lp[j] + off, la) == 0) {
                if (off + cz_strlen(lb) < OPT_LINE_LEN) {
                    if (s_lp[j][2] == 'R') s_lp[j][2] = 'P';
                    cz_strcpy(s_lp[j] + off, lb, OPT_LINE_LEN - off);
                    changed = 1;
                    s_opts_applied++;
                }
            }
        }
    }
    i = 1;
    while (i < s_nlines) {
        const char *s = s_lp[i];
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

static void opt_sext_l(void)
{
    unsigned int i = 0;
    int in_asm = 0;
    if (!s_is_reloc || s_in_bank) return;
    while (i + 3 < s_nlines) {
        if (cz_strcmp(s_lp[i], ";#asm") == 0) { in_asm = 1; i++; continue; }
        if (cz_strcmp(s_lp[i], ";#endasm") == 0) { in_asm = 0; i++; continue; }
        if (!in_asm && is_sext_l(i)) {
            cz_strcpy(s_lp[i], "\tCALL\t__cz_sext_l", OPT_LINE_LEN);
            del_lines(i + 1, 3);
            s_used_sext = 1;
            continue;
        }
        if (!in_asm && i + 5 < s_nlines &&
            cz_strcmp(s_lp[i], "\tPOP\tDE") == 0 &&
            cz_strcmp(s_lp[i + 1], "\tLD\tA, L") == 0 &&
            cz_strcmp(s_lp[i + 2], "\tLD\t(DE), A") == 0 &&
            cz_strcmp(s_lp[i + 3], "\tINC\tDE") == 0 &&
            cz_strcmp(s_lp[i + 4], "\tLD\tA, H") == 0 &&
            cz_strcmp(s_lp[i + 5], "\tLD\t(DE), A") == 0) {
            cz_strcpy(s_lp[i], "\tCALL\t__cz_stind16", OPT_LINE_LEN);
            del_lines(i + 1, 5);
            s_used_sti = 1;
            continue;
        }
        if (!in_asm && i + 4 < s_nlines &&
            cz_strcmp(s_lp[i], "\tLD\tA, L") == 0 &&
            cz_strcmp(s_lp[i + 1], "\tLD\t(DE), A") == 0 &&
            cz_strcmp(s_lp[i + 2], "\tINC\tDE") == 0 &&
            cz_strcmp(s_lp[i + 3], "\tLD\tA, H") == 0 &&
            cz_strcmp(s_lp[i + 4], "\tLD\t(DE), A") == 0) {
            cz_strcpy(s_lp[i], "\tCALL\t__cz_stde16", OPT_LINE_LEN);
            del_lines(i + 1, 4);
            s_used_stde = 1;
            continue;
        }
        i++;
    }
}

static void flush_buffer(int mode)
{
    unsigned int i;
    if (s_nlines == 0) return;
    if (mode >= 1) {
        if (mode >= 2) opt_leaf_ix();
        opt_peephole(mode >= 2);
        if (mode >= 2 && opt_thread_jumps()) {
            opt_peephole(1);
            opt_thread_jumps();
        }
        opt_u8_ld_hl();
        opt_sext_l();
        opt_cross_jump();
        opt_shorten_jumps();
    }
    for (i = 0; i < s_nlines; i++) {
        io_puts(s_lp[i]);
        io_putc('\n');
    }
    s_nlines = 0;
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

    s_nlines = 0;
    s_opts_applied = 0;
    s_in_runtime = 0;
    s_z180 = 0;
    s_is_reloc = 0;
    s_in_bank = 0;
    s_used_sext = 0;
    s_used_sti = 0;
    s_used_stde = 0;
    s_cj_id = 0;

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
            if (buffering_fn) {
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
            s_lp[0] = s_lines[0];
            cz_strcpy(s_lp[0], line, OPT_LINE_LEN);
            s_nlines = 1;
            continue;
        }
        if (buffering_fn) {
            int flush_now = 0;
            if (s_nlines >= OPT_MAX_LINES) {
                flush_now = 1;
            } else if (s_nlines >= OPT_MAX_LINES - 16 && is_label_line(line)) {
                flush_now = 1;
            } else if (s_nlines == OPT_MAX_LINES - 1 &&
                       !starts_with(line, "\tDB\t") &&
                       !starts_with(line, "\tDW\t")) {
                flush_now = 1;
            }
            if (!flush_now) {
                s_lp[s_nlines] = s_lines[s_nlines];
                cz_strcpy(s_lp[s_nlines], line, OPT_LINE_LEN);
                s_nlines++;
            } else {
                /* Function larger than buffer: flush chunk at safe boundary */
                flush_buffer(1);
                buffering_fn = 1;
                s_lp[0] = s_lines[0];
                cz_strcpy(s_lp[0], line, OPT_LINE_LEN);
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
    io_info("\n");
    return 0;
}

#ifdef __CPM__

static char s_cmd_buf[130];
static char *s_argv[8];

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
    while (*p && argc < 8) {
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
    int argc;
    int rc;
    g_inc_dir[0] = 0;
    argc = parse_cpm_cmdline();
    if (argc < 2) {
        io_info("Usage: SEZOPT IN.ASM OUT.ASM\n");
        io_abort_submit();
        return 1;
    }
    rc = run_opt(s_argv[0], s_argv[1]);
    if (rc != 0) {
        io_abort_submit();
    }
    return rc;
}

#else

int main(int argc, char **argv)
{
    g_inc_dir[0] = 0;
    if (argc < 3) {
        io_info("Usage: sezopt in.asm out.asm\n");
        return 1;
    }
    return run_opt(argv[1], argv[2]);
}

#endif
