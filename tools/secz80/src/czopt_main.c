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

#include "cz80_defs.h"

unsigned int  g_err_count = 0;
unsigned int  g_cur_line = 1;
char          g_inc_dir[INC_DIR_MAX];

/* Identical window on host & CP/M ensures 100% bit-exact parity */
#define OPT_MAX_LINES   384
#define OPT_LINE_LEN    80

static char         s_lines[OPT_MAX_LINES][OPT_LINE_LEN];
static char        *s_lp[OPT_MAX_LINES];
static unsigned int s_nlines = 0;
static unsigned int s_opts_applied = 0;
static unsigned char s_in_runtime = 0;
static unsigned char s_z180 = 0;
static unsigned char s_in_bank = 0;
static unsigned int s_cj_id = 0;

static int is_data_or_asm(const char *s);

static int starts_with(const char *s, const char *pfx)
{
    while (*pfx) {
        if (*s++ != *pfx++) return 0;
    }
    return 1;
}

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

static int is_const_ld_hl(const char *s, unsigned int *out_val)
{
    const char *p;
    unsigned int v = 0;
    if (!starts_with(s, "\tLD\tHL, ")) return 0;
    p = s + 8;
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

static int is_local_ld_hl(unsigned int i)
{
    if (i + 1 >= s_nlines) return 0;
    if (starts_with(s_lp[i], "\tLD\tL, (IX") &&
        (starts_with(s_lp[i + 1], "\tLD\tH, (IX") ||
         cz_strcmp(s_lp[i + 1], "\tLD\tH, 0") == 0)) return 1;
    if (cz_strcmp(s_lp[i], "\tLD\tH, B") == 0 &&
        cz_strcmp(s_lp[i + 1], "\tLD\tL, C") == 0) return 1;
    if (cz_strcmp(s_lp[i], "\tPUSH\tIY") == 0 &&
        cz_strcmp(s_lp[i + 1], "\tPOP\tHL") == 0) return 1;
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

static void opt_peephole(void)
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
        } else if (c1 == 'E') {
            /* Rule 4: EX DE, HL / EX DE, HL -> delete both */
            if (i + 1 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                cz_strcmp(s_lp[i + 1], "\tEX\tDE, HL") == 0) {
                del_lines(i, 2);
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

            /* Rule 7: Zero comparison folding before LD HL, 1 */
            if (i + 4 < s_nlines &&
                cz_strcmp(l0, "\tEX\tDE, HL") == 0 &&
                is_const_ld_hl(s_lp[i + 1], &v) && v == 0 &&
                cz_strcmp(s_lp[i + 2], "\tOR\tA") == 0 &&
                cz_strcmp(s_lp[i + 3], "\tSBC\tHL, DE") == 0 &&
                cz_strcmp(s_lp[i + 4], "\tLD\tHL, 1") == 0) {
                cz_strcpy(l0, "\tLD\tA, H", OPT_LINE_LEN);
                cz_strcpy(s_lp[i + 1], "\tOR\tL", OPT_LINE_LEN);
                del_lines(i + 2, 2);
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
            if (s_nlines >= 2 && starts_with(l0, "\tJP\t_L") &&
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
            /* Rule 13: Tail-call CALL _fn / RET -> JP _fn */
            if (!s_in_bank && i + 1 < s_nlines &&
                starts_with(l0, "\tCALL\t_") &&
                cz_strcmp(s_lp[i + 1], "\tRET") == 0) {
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
                unsigned int dist = hi - lo;
                int safe = (dist <= 28);
                if (safe) {
                    for (k = lo; k <= hi; k++) {
                        if (is_data_or_asm(s_lp[k])) {
                            safe = 0;
                            break;
                        }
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
    return cz_strcmp(s, "\tRET") == 0 || starts_with(s, "\tJP\t_L");
}

static int is_mergeable_insn(const char *s)
{
    if (s[0] != '\t' || is_label_line(s) || is_data_or_asm(s)) return 0;
    if (starts_with(s, "\tJR\t") || starts_with(s, "\tDJNZ\t")) return 0;
    return 1;
}

static void opt_cross_jump(void)
{
    unsigned int i, j;
    int in_asm = 0;

    for (i = 0; i < s_nlines; i++) {
        if (cz_strcmp(s_lp[i], ";#asm") == 0) { in_asm = 1; continue; }
        if (cz_strcmp(s_lp[i], ";#endasm") == 0) { in_asm = 0; continue; }
        if (in_asm || !is_tail_term(s_lp[i])) continue;

        for (j = i + 3; j < s_nlines; j++) {
            unsigned int ml = 0;
            int j_asm = 0;
            unsigned int k;
            if (cz_strcmp(s_lp[i], s_lp[j]) != 0) continue;
            for (k = i; k <= j; k++) {
                if (cz_strcmp(s_lp[k], ";#asm") == 0) j_asm = 1;
            }
            if (j_asm) continue;
            while (ml < 6 && i > ml && j > ml && (i < j - ml - 1) &&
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

static void flush_buffer(int optimize)
{
    unsigned int i;
    if (s_nlines == 0) return;
    if (optimize) {
        opt_leaf_ix();
        opt_peephole();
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
    s_in_bank = 0;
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
                flush_buffer(1);
                buffering_fn = 0;
            }
            s_in_bank = (unsigned char)starts_with(line, "\t.SECTION\tBANK");
            io_puts(line);
            io_putc('\n');
            continue;
        }
        if (!in_asm && !s_in_runtime && is_runtime_boundary(line)) {
            if (buffering_fn) {
                flush_buffer(1);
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
            if (buffering_fn) flush_buffer(1);
            buffering_fn = 1;
            s_lp[0] = s_lines[0];
            cz_strcpy(s_lp[0], line, OPT_LINE_LEN);
            s_nlines = 1;
            continue;
        }
        if (buffering_fn) {
            if (s_nlines < OPT_MAX_LINES) {
                s_lp[s_nlines] = s_lines[s_nlines];
                cz_strcpy(s_lp[s_nlines], line, OPT_LINE_LEN);
                s_nlines++;
            } else {
                /* Function larger than buffer: flush unoptimized safely */
                flush_buffer(0);
                buffering_fn = 0;
                io_puts(line);
                io_putc('\n');
            }
        } else {
            io_puts(line);
            io_putc('\n');
        }
    }
    if (buffering_fn) {
        flush_buffer(1);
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
