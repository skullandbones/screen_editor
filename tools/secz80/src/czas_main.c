/*
 * czas_main.c - 2-Pass Relocating Z80/Z180 Assembler (SEZAS / SEZAS.COM)
 * Emits CZ01 relocatable .OBJ files (or flat .COM with -b).
 * Dual-target: Linux host (sezas) and native CP/M-80 (SEZAS.COM).
 */

#include "cz80_obj.h"
#include "cz80_ver.h"

#ifdef __CPM__
#define AS_MAX_SYMS   320
#define AS_MAX_LLBL   2304
#define AS_MAX_LHI    256
#define AS_MAX_LCJ    160
#define AS_MAX_SLBL   640
#define AS_MAX_CHUNKS 128
#define AS_MAX_DBG    1024
#define AS_LINE_LEN   96
#else
#define AS_MAX_CODE   65536
#define AS_MAX_DATA   32768
#define AS_MAX_SYMS   4096
#define AS_MAX_LLBL   8192
#define AS_MAX_LHI    1024
#define AS_MAX_LCJ    1024
#define AS_MAX_SLBL   2048
#define AS_MAX_RELS   16384
#define AS_MAX_CHUNKS 1024
#define AS_MAX_DBG    16384
#define AS_LINE_LEN   256
#endif

#define AS_SD_MAX     256
#define AS_SD_POOL    2560
#define AS_SD_LEN     48

#ifdef __CPM__
static CzFile        s_fcode;
static CzFile        s_fdata;
static CzFile        s_frel;
#else
static unsigned char s_code[AS_MAX_CODE];
static unsigned char s_data[AS_MAX_DATA];
static CzObjRel      s_rels[AS_MAX_RELS];
#endif
static CzObjSym      s_syms[AS_MAX_SYMS];
static unsigned int  s_sym_head[64];
static unsigned int  s_sym_next[AS_MAX_SYMS];
static unsigned char s_sym_used[AS_MAX_SYMS];
static unsigned int  s_llbl_val[AS_MAX_LLBL];
static unsigned int  s_lhi_val[AS_MAX_LHI];
static unsigned int  s_lcj_val[AS_MAX_LCJ];
static unsigned int  s_slbl_val[AS_MAX_SLBL];
static unsigned char s_slbl_dup[(AS_MAX_SLBL + 7) / 8];
static unsigned char s_sd_pool[AS_SD_POOL];
static unsigned int  s_sd_off[AS_SD_MAX];
static unsigned char s_sd_len[AS_SD_MAX];
static unsigned int  s_sd_pc[AS_SD_MAX];
static unsigned int  s_sd_cnt = 0;
static unsigned int  s_sd_used = 0;
static unsigned char s_cur_str[AS_SD_LEN];
static int           s_cap_sid = -1;
static unsigned int  s_cap_pc = 0;
static unsigned int  s_cap_len = 0;
static unsigned char s_cap_ok = 0;
static unsigned char s_skip_dup = 0;
static unsigned int  s_chk_off[AS_MAX_CHUNKS + 1];
static unsigned char s_chk_bnk[AS_MAX_CHUNKS];
static unsigned int  s_chk_cnt = 0;
static unsigned char s_has_bank = 0;
static unsigned int  s_cur_chk_start = 0;
static unsigned char s_cur_chk_bnk = 0;
static int           s_cur_fn_sym = -1;
static int           s_anc_code = -1;
static int           s_anc_data = -1;
static unsigned int  s_anc_seq = 0;
static unsigned char s_dbg_buf[AS_MAX_DBG];
static unsigned int  s_dbg_len = 0;
static unsigned int  s_dbg_fn_pc = 0;

static unsigned int  s_sym_cnt = 0;
static unsigned int  s_rel_cnt = 0;
static unsigned int  s_pc[4];
static unsigned char s_cur_sec = CZ_SEC_CODE;
static unsigned int  s_org = 0;
static unsigned char s_flat_bin = 0;
static unsigned int  s_obj_flags = CZ_FLG_REL;
static unsigned char s_pass = 1;
static unsigned int  s_line_no = 0;
static unsigned int  s_err_cnt = 0;

static void as_err(const char *msg)
{
    s_err_cnt++;
    cz_con_puts("SEZAS L");
    cz_con_udec(s_line_no);
    cz_con_puts(": ");
    cz_con_puts(msg);
    cz_con_putc('\n');
}

static int is_alnum_sym(char c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
           (c >= '0' && c <= '9') || c == '_' || c == '.' || c == '@';
}

static unsigned int sym_hash(const char *s)
{
    unsigned int h = 0;
    while (*s) h = ((h << 2) + h) ^ (unsigned char)*s++;
    return h & 63U;
}

static int sym_find(const char *name)
{
    unsigned int i = s_sym_head[sym_hash(name)];
    char c0 = name[0];
    while (i != 0xFFFFU) {
        if (s_syms[i].name[0] == c0 &&
            cz_b_strcmp(s_syms[i].name, name) == 0) return (int)i;
        i = s_sym_next[i];
    }
    return -1;
}

static int sym_add(const char *name)
{
    int idx = sym_find(name);
    unsigned int h;
    if (idx >= 0) return idx;
    if (s_sym_cnt >= AS_MAX_SYMS) {
        as_err("sym table full");
        return 0;
    }
    idx = (int)s_sym_cnt++;
    cz_b_strcpy(s_syms[idx].name, name, CZ_SYM_NAME_MAX);
    s_syms[idx].sec = CZ_SEC_UNDEF;
    s_syms[idx].flags = CZ_SYM_LOCAL;
    s_syms[idx].val = 0;
    s_sym_used[idx] = 0;
    h = sym_hash(name);
    s_sym_next[idx] = s_sym_head[h];
    s_sym_head[h] = (unsigned int)idx;
    return idx;
}

static int parse_compact_lbl(const char *s, unsigned int *out_id)
{
    unsigned long v = 0;
    const char *p;
    int kind = 0;

    if (s[0] != '_') return 0;
    if (s[1] == 'L') {
        if (s[2] == 'c' && s[3] == 'j' && s[4] >= '0' && s[4] <= '9') {
            p = s + 4; kind = 3;
        } else if (s[2] >= '0' && s[2] <= '9') {
            p = s + 2; kind = 1;
        } else return 0;
    } else if (s[1] == 'S' && s[2] >= '0' && s[2] <= '9') {
        p = s + 2; kind = 4;
    } else {
        return 0;
    }
    while (*p >= '0' && *p <= '9') {
        v = v * 10UL + (unsigned long)(*p++ - '0');
        if (v > 65000UL) return 0;
    }
    if (*p != 0) return 0;
    if (kind == 1) {
        if (v < (unsigned long)AS_MAX_LLBL) {
            *out_id = (unsigned int)v; return 1;
        }
        if (v >= 50000UL && v < 50000UL + (unsigned long)AS_MAX_LHI) {
            *out_id = (unsigned int)(v - 50000UL); return 2;
        }
        return 0;
    }
    if (kind == 3 && v < (unsigned long)AS_MAX_LCJ) {
        *out_id = (unsigned int)v; return 3;
    }
    if (kind == 4 && v < (unsigned long)AS_MAX_SLBL) {
        *out_id = (unsigned int)v; return 4;
    }
    return 0;
}

static void clbl_set(int kind, unsigned int id, unsigned int val)
{
    if (kind == 1) s_llbl_val[id] = val;
    else if (kind == 2) s_lhi_val[id] = val;
    else if (kind == 3) s_lcj_val[id] = val;
    else if (kind == 4) s_slbl_val[id] = val;
}

static int clbl_get(int kind, unsigned int id, unsigned int *out_val,
                    unsigned char *out_sec)
{
    unsigned int v = 0xFFFFU;
    if (kind == 1) { v = s_llbl_val[id]; *out_sec = CZ_SEC_CODE; }
    else if (kind == 2) { v = s_lhi_val[id]; *out_sec = CZ_SEC_CODE; }
    else if (kind == 3) { v = s_lcj_val[id]; *out_sec = CZ_SEC_CODE; }
    else if (kind == 4) { v = s_slbl_val[id]; *out_sec = CZ_SEC_DATA; }
    if (v == 0xFFFFU) return 0;
    *out_val = v;
    return 1;
}

static int get_data_anchor(void)
{
    if (s_anc_data < 0) {
        s_anc_data = sym_add(".__d0");
        s_syms[s_anc_data].sec = CZ_SEC_DATA;
        s_syms[s_anc_data].flags = CZ_SYM_LOCAL;
        s_syms[s_anc_data].val = 0;
    }
    return s_anc_data;
}

static int get_code_anchor(void)
{
    if (s_cur_fn_sym >= 0) return s_cur_fn_sym;
    if (s_cur_chk_bnk || s_cur_chk_start > 0) {
        char an[16];
        unsigned int seq = s_anc_seq++, n = 0, p = 0;
        char nb[8];
        int idx;
        an[p++] = '.'; an[p++] = '_'; an[p++] = '_';
        an[p++] = s_cur_chk_bnk ? 'b' : 'c';
        if (seq == 0) nb[n++] = '0';
        while (seq > 0) { nb[n++] = (char)('0' + (seq % 10)); seq /= 10; }
        while (n > 0) an[p++] = nb[--n];
        an[p] = 0;
        idx = sym_add(an);
        s_syms[idx].sec = CZ_SEC_CODE;
        s_syms[idx].flags = CZ_SYM_LOCAL;
        s_syms[idx].val = s_cur_chk_start;
        s_cur_fn_sym = idx;
        return idx;
    }
    if (s_anc_code < 0) {
        s_anc_code = sym_add(".__c0");
        s_syms[s_anc_code].sec = CZ_SEC_CODE;
        s_syms[s_anc_code].flags = CZ_SYM_LOCAL;
        s_syms[s_anc_code].val = 0;
    }
    return s_anc_code;
}

static void flush_pending_str(void)
{
    unsigned int i, j;
    if (s_cap_sid < 0) return;
    if (s_pass == 1 && s_cap_ok && s_cap_len > 0) {
        for (i = 0; i < s_sd_cnt; i++) {
            if ((unsigned int)s_sd_len[i] == s_cap_len) {
                unsigned char *sp = s_sd_pool + s_sd_off[i];
                for (j = 0; j < s_cap_len; j++) {
                    if (sp[j] != s_cur_str[j]) break;
                }
                if (j == s_cap_len) {
                    s_slbl_val[s_cap_sid] = s_sd_pc[i];
                    s_slbl_dup[s_cap_sid >> 3] |=
                        (unsigned char)(1U << (s_cap_sid & 7));
                    s_pc[CZ_SEC_DATA] = s_cap_pc;
                    s_cap_sid = -1;
                    return;
                }
            }
        }
        if (s_sd_cnt < AS_SD_MAX && s_sd_used + s_cap_len <= AS_SD_POOL) {
            s_sd_off[s_sd_cnt] = s_sd_used;
            s_sd_len[s_sd_cnt] = (unsigned char)s_cap_len;
            s_sd_pc[s_sd_cnt] = s_cap_pc;
            for (j = 0; j < s_cap_len; j++) {
                s_sd_pool[s_sd_used++] = s_cur_str[j];
            }
            s_sd_cnt++;
        }
    }
    s_cap_sid = -1;
}

static void emit_b(unsigned char b)
{
    if (s_pass == 1) {
        if (s_cap_sid >= 0) {
            if (s_cur_sec == CZ_SEC_DATA && s_cap_len < AS_SD_LEN) {
                s_cur_str[s_cap_len++] = b;
            } else {
                s_cap_ok = 0;
            }
        }
        s_pc[s_cur_sec]++;
        return;
    }
    if (s_skip_dup) return;
#ifdef __CPM__
    if (s_cur_sec == CZ_SEC_CODE) czf_putc(&s_fcode, b);
    else if (s_cur_sec == CZ_SEC_DATA) czf_putc(&s_fdata, b);
#else
    {
        unsigned int pc = s_pc[s_cur_sec];
        if (s_cur_sec == CZ_SEC_CODE) {
            if (pc < AS_MAX_CODE) s_code[pc] = b;
            else as_err("CODE overflow");
        } else if (s_cur_sec == CZ_SEC_DATA) {
            if (pc < AS_MAX_DATA) s_data[pc] = b;
            else as_err("DATA overflow");
        }
    }
#endif
    s_pc[s_cur_sec]++;
}

static void add_rel(unsigned char type, int sym_idx)
{
    if (s_pass != 2 || sym_idx < 0 || s_flat_bin || s_skip_dup) return;
#ifdef __CPM__
    czf_putc(&s_frel, s_cur_sec);
    czf_putc(&s_frel, type);
    czf_write_u16(&s_frel, s_pc[s_cur_sec]);
    czf_write_u16(&s_frel, (unsigned int)sym_idx);
    s_sym_used[sym_idx] = 1;
    s_rel_cnt++;
#else
    if (s_rel_cnt >= AS_MAX_RELS) {
        as_err("reloc table full");
        return;
    }
    s_rels[s_rel_cnt].sec = s_cur_sec;
    s_rels[s_rel_cnt].type = type;
    s_rels[s_rel_cnt].off = s_pc[s_cur_sec];
    s_rels[s_rel_cnt].sym = (unsigned int)sym_idx;
    s_sym_used[sym_idx] = 1;
    s_rel_cnt++;
#endif
}

typedef struct {
    long          val;
    int           sym;    /* -1 if absolute */
    unsigned char sec;    /* section if sym >= 0 */
} ExprVal;

static const char *skip_ws(const char *p)
{
    while (*p == ' ' || *p == '\t') p++;
    return p;
}

static void eval_expr(const char **pp, ExprVal *out);

static void eval_atom(const char **pp, ExprVal *r)
{
    const char *p = skip_ws(*pp);
    r->val = 0; r->sym = -1; r->sec = CZ_SEC_ABS;

    if (*p == '(') {
        p++;
        eval_expr(&p, r);
        p = skip_ws(p);
        if (*p == ')') p++;
        *pp = p;
        return;
    }
    if (*p == '-' || *p == '+' || *p == '~') {
        char op = *p++;
        eval_atom(&p, r);
        if (op == '-') r->val = -r->val;
        else if (op == '~') r->val = ~r->val;
        *pp = p;
        return;
    }
    if (*p == '\'') {
        p++;
        if (*p == '\\' && p[1]) {
            p++;
            if (*p == 'n') r->val = 10;
            else if (*p == 'r') r->val = 13;
            else if (*p == 't') r->val = 9;
            else if (*p == '0') r->val = 0;
            else r->val = (unsigned char)*p;
            p++;
        } else if (*p) {
            r->val = (unsigned char)*p++;
        }
        if (*p == '\'') p++;
        *pp = p;
        return;
    }
    if (*p == '$' && !((p[1] >= '0' && p[1] <= '9') ||
                       (p[1] >= 'A' && p[1] <= 'F') ||
                       (p[1] >= 'a' && p[1] <= 'f'))) {
        r->val = (long)(s_pc[s_cur_sec] + s_org);
        *pp = p + 1;
        return;
    }
    if (*p == '$' || (*p >= '0' && *p <= '9')) {
        unsigned long v = 0;
        if (*p == '$') {
            p++;
            while ((*p >= '0' && *p <= '9') || (*p >= 'A' && *p <= 'F') ||
                   (*p >= 'a' && *p <= 'f')) {
                char c = cz_b_toupper(*p++);
                v = (v << 4) |
                    (unsigned long)(c <= '9' ? c - '0' : c - 'A' + 10);
            }
        } else if (*p == '0' && (p[1] == 'x' || p[1] == 'X')) {
            p += 2;
            while ((*p >= '0' && *p <= '9') || (*p >= 'A' && *p <= 'F') ||
                   (*p >= 'a' && *p <= 'f')) {
                char c = cz_b_toupper(*p++);
                v = (v << 4) |
                    (unsigned long)(c <= '9' ? c - '0' : c - 'A' + 10);
            }
        } else {
            const char *q = p;
            while ((*q >= '0' && *q <= '9') || (*q >= 'A' && *q <= 'F') ||
                   (*q >= 'a' && *q <= 'f')) q++;
            if (cz_b_toupper(*q) == 'H') {
                while (p < q) {
                    char c = cz_b_toupper(*p++);
                    v = (v << 4) |
                        (unsigned long)(c <= '9' ? c - '0' : c - 'A' + 10);
                }
                p++;
            } else if (cz_b_toupper(*q) == 'B') {
                while (p < q) v = (v << 1) | (unsigned long)(*p++ - '0');
                p++;
            } else {
                while (*p >= '0' && *p <= '9') {
                    v = v * 10UL + (unsigned long)(*p++ - '0');
                }
            }
        }
        r->val = (long)v;
        *pp = p;
        return;
    }
    if (is_alnum_sym(*p)) {
        char name[CZ_SYM_NAME_MAX];
        unsigned int n = 0;
        int idx;
        while (is_alnum_sym(*p)) {
            if (n + 1 < CZ_SYM_NAME_MAX) name[n++] = *p;
            p++;
        }
        name[n] = 0;
        *pp = p;
        {
            unsigned int cid = 0, cval = 0;
            unsigned char csec = 0;
            int ck = parse_compact_lbl(name, &cid);
            if (ck > 0) {
                if (s_pass == 1) return;
                if (!clbl_get(ck, cid, &cval, &csec)) {
                    as_err("undef sym");
                    return;
                }
                if (s_flat_bin) {
                    r->val = (long)(cval + s_org);
                } else {
                    int anc = (csec == CZ_SEC_DATA) ? get_data_anchor()
                                                    : get_code_anchor();
                    r->sym = anc;
                    r->sec = csec;
                    r->val = (long)cval - (long)s_syms[anc].val;
                }
                return;
            }
        }
        idx = sym_find(name);
        if (idx < 0) {
            if (s_pass == 2) as_err("undef sym");
            return;
        }
        if (s_syms[idx].sec == CZ_SEC_ABS) {
            r->val = (long)s_syms[idx].val;
        } else if (s_flat_bin) {
            r->val = (long)(s_syms[idx].val + s_org);
        } else {
            r->sym = idx;
            r->sec = s_syms[idx].sec;
            r->val = 0;
        }
        return;
    }
    *pp = p;
}

static void eval_expr(const char **pp, ExprVal *l)
{
    eval_atom(pp, l);
    for (;;) {
        const char *p = skip_ws(*pp);
        char op = *p;
        ExprVal r;
        if (op != '+' && op != '-' && op != '*' && op != '/' &&
            op != '&' && op != '|' && op != '^') break;
        p++;
        eval_atom(&p, &r);
        *pp = p;
        if (op == '+') {
            l->val += r.val;
            if (l->sym < 0 && r.sym >= 0) { l->sym = r.sym; l->sec = r.sec; }
        } else if (op == '-') {
            if (l->sym >= 0 && r.sym >= 0 && l->sec == r.sec &&
                l->sec != CZ_SEC_UNDEF) {
                l->val = (long)s_syms[l->sym].val - (long)s_syms[r.sym].val +
                         (l->val - r.val);
                l->sym = -1;
                l->sec = CZ_SEC_ABS;
            } else {
                l->val -= r.val;
            }
        } else if (op == '*') l->val *= r.val;
        else if (op == '/' && r.val != 0) l->val /= r.val;
        else if (op == '&') l->val &= r.val;
        else if (op == '|') l->val |= r.val;
        else if (op == '^') l->val ^= r.val;
    }
}

static void emit_w_expr(const ExprVal *e)
{
    if (e->sym >= 0) add_rel(CZ_REL_ABS16, e->sym);
    emit_b((unsigned char)(e->val & 0xFF));
    emit_b((unsigned char)((e->val >> 8) & 0xFF));
}

/* Operand parsing */
#define OP_NONE   0
#define OP_REG8   1   /* B..A (0..7, except 6) */
#define OP_REG16  2   /* BC=0, DE=1, HL=2, SP=3, AF=4, IX=5, IY=6 */
#define OP_INDHL  3   /* (HL) */
#define OP_INDIX  4   /* (IX+d) / (IY+d), idx_pfx=0xDD/0xFD, disp */
#define OP_INDBC  5   /* (BC) */
#define OP_INDDE  6   /* (DE) */
#define OP_INDSP  7   /* (SP) */
#define OP_INDC   8   /* (C) */
#define OP_MEM    9   /* (expr) */
#define OP_IMM    10  /* expr */
#define OP_CC     11  /* NZ..M (0..7) */
#define OP_IR     12  /* I=0, R=1 */
#define OP_AFP    13  /* AF' */

typedef struct {
    unsigned char kind;
    unsigned char reg;
    unsigned char pfx;
    signed char   disp;
    ExprVal       ev;
} Operand;

static int parse_reg8_name(const char *s)
{
    if (s[1] != 0) return -1;
    switch (cz_b_toupper(s[0])) {
    case 'B': return 0;
    case 'C': return 1;
    case 'D': return 2;
    case 'E': return 3;
    case 'H': return 4;
    case 'L': return 5;
    case 'A': return 7;
    default:  return -1;
    }
}

static int parse_reg16_name(const char *s)
{
    if (cz_b_stricmp(s, "BC") == 0) return 0;
    if (cz_b_stricmp(s, "DE") == 0) return 1;
    if (cz_b_stricmp(s, "HL") == 0) return 2;
    if (cz_b_stricmp(s, "SP") == 0) return 3;
    if (cz_b_stricmp(s, "AF") == 0) return 4;
    if (cz_b_stricmp(s, "IX") == 0) return 5;
    if (cz_b_stricmp(s, "IY") == 0) return 6;
    return -1;
}

static int parse_cc_name(const char *s)
{
    if (cz_b_stricmp(s, "NZ") == 0) return 0;
    if (cz_b_stricmp(s, "Z") == 0)  return 1;
    if (cz_b_stricmp(s, "NC") == 0) return 2;
    if (cz_b_stricmp(s, "C") == 0)  return 3;
    if (cz_b_stricmp(s, "PO") == 0) return 4;
    if (cz_b_stricmp(s, "PE") == 0) return 5;
    if (cz_b_stricmp(s, "P") == 0)  return 6;
    if (cz_b_stricmp(s, "M") == 0)  return 7;
    return -1;
}

static void trim_copy(char *dst, const char *src, unsigned int maxn)
{
    unsigned int n;
    src = skip_ws(src);
    cz_b_strcpy(dst, src, maxn);
    n = cz_b_strlen(dst);
    while (n > 0 && (dst[n - 1] == ' ' || dst[n - 1] == '\t')) {
        dst[--n] = 0;
    }
}

static void parse_operand(const char *raw, int prefer_cc, Operand *o)
{
    char buf[AS_LINE_LEN];
    int r;

    o->kind = OP_NONE; o->reg = 0; o->pfx = 0; o->disp = 0;
    o->ev.val = 0; o->ev.sym = -1; o->ev.sec = CZ_SEC_ABS;
    trim_copy(buf, raw, sizeof(buf));
    if (!buf[0]) return;

    if (buf[0] == '(') {
        unsigned int n = cz_b_strlen(buf);
        if (n >= 2 && buf[n - 1] == ')') {
            char inner[AS_LINE_LEN];
            const char *p;
            buf[n - 1] = 0;
            trim_copy(inner, buf + 1, sizeof(inner));
            if (cz_b_stricmp(inner, "HL") == 0) {
                o->kind = OP_INDHL; o->reg = 6; return;
            }
            if (cz_b_stricmp(inner, "BC") == 0) {
                o->kind = OP_INDBC; return;
            }
            if (cz_b_stricmp(inner, "DE") == 0) {
                o->kind = OP_INDDE; return;
            }
            if (cz_b_stricmp(inner, "SP") == 0) {
                o->kind = OP_INDSP; return;
            }
            if (cz_b_stricmp(inner, "C") == 0) {
                o->kind = OP_INDC; return;
            }
            if (cz_b_stricmp(inner, "IX") == 0 ||
                cz_b_stricmp(inner, "IY") == 0) {
                o->kind = OP_INDIX; o->reg = 6;
                o->pfx = (cz_b_toupper(inner[1]) == 'X') ? 0xDD : 0xFD;
                o->disp = 0;
                return;
            }
            if ((cz_b_toupper(inner[0]) == 'I') &&
                (cz_b_toupper(inner[1]) == 'X' ||
                 cz_b_toupper(inner[1]) == 'Y')) {
                const char *q = skip_ws(inner + 2);
                if (*q == '+' || *q == '-') {
                    ExprVal d;
                    eval_expr(&q, &d);
                    o->kind = OP_INDIX; o->reg = 6;
                    o->pfx = (cz_b_toupper(inner[1]) == 'X') ? 0xDD : 0xFD;
                    o->disp = (signed char)d.val;
                    return;
                }
            }
            p = inner;
            o->kind = OP_MEM;
            eval_expr(&p, &o->ev);
            return;
        }
    }

    if (cz_b_stricmp(buf, "AF'") == 0) { o->kind = OP_AFP; return; }
    if (prefer_cc) {
        r = parse_cc_name(buf);
        if (r >= 0) { o->kind = OP_CC; o->reg = (unsigned char)r; return; }
    }
    r = parse_reg16_name(buf);
    if (r >= 0) {
        o->kind = OP_REG16; o->reg = (unsigned char)r;
        if (r == 5) o->pfx = 0xDD;
        else if (r == 6) o->pfx = 0xFD;
        return;
    }
    r = parse_reg8_name(buf);
    if (r >= 0) { o->kind = OP_REG8; o->reg = (unsigned char)r; return; }
    if (cz_b_stricmp(buf, "I") == 0) { o->kind = OP_IR; o->reg = 0; return; }
    if (cz_b_stricmp(buf, "R") == 0) { o->kind = OP_IR; o->reg = 1; return; }

    {
        const char *p = buf;
        o->kind = OP_IMM;
        eval_expr(&p, &o->ev);
    }
}

static int is_r8_or_mem(Operand *o)
{
    return o->kind == OP_REG8 || o->kind == OP_INDHL || o->kind == OP_INDIX;
}

static void emit_alu8(unsigned char grp, Operand *o)
{
    if (o->kind == OP_REG8 || o->kind == OP_INDHL) {
        emit_b((unsigned char)(0x80 | (grp << 3) | o->reg));
    } else if (o->kind == OP_INDIX) {
        emit_b(o->pfx);
        emit_b((unsigned char)(0x80 | (grp << 3) | 6));
        emit_b((unsigned char)o->disp);
    } else if (o->kind == OP_IMM) {
        emit_b((unsigned char)(0xC6 | (grp << 3)));
        emit_b((unsigned char)(o->ev.val & 0xFF));
    } else {
        as_err("bad alu op");
    }
}

static void emit_cb_op(unsigned char base, Operand *o)
{
    if (o->kind == OP_REG8 || o->kind == OP_INDHL) {
        emit_b(0xCB);
        emit_b((unsigned char)(base | o->reg));
    } else if (o->kind == OP_INDIX) {
        emit_b(o->pfx);
        emit_b(0xCB);
        emit_b((unsigned char)o->disp);
        emit_b((unsigned char)(base | 6));
    } else {
        as_err("bad cb op");
    }
}

static void emit_jr_target(const ExprVal *ev)
{
    long rel = 0;
    if (s_pass == 2) {
        long target;
        if (ev->sym >= 0) {
            if (s_syms[ev->sym].sec != s_cur_sec) {
                as_err("JR cross-sec");
            }
            target = (long)s_syms[ev->sym].val + ev->val;
        } else {
            target = ev->val - (long)s_org;
        }
        rel = target - (long)(s_pc[s_cur_sec] + 1);
        if (rel < -128 || rel > 127) as_err("JR range");
    }
    emit_b((unsigned char)(rel & 0xFF));
}

static void split_ops(const char *s, char *a, char *b)
{
    int depth = 0, in_str = 0;
    unsigned int na = 0, nb = 0;
    const char *p = s;

    a[0] = 0; b[0] = 0;
    while (*p) {
        if (*p == '\'' || *p == '"') {
            if (!in_str) in_str = *p;
            else if (in_str == *p) in_str = 0;
        } else if (!in_str) {
            if (*p == '(') depth++;
            else if (*p == ')' && depth > 0) depth--;
            else if (*p == ',' && depth == 0) { p++; break; }
        }
        if (na + 1 < AS_LINE_LEN) a[na++] = *p;
        p++;
    }
    a[na] = 0;
    while (*p) {
        if (nb + 1 < AS_LINE_LEN) b[nb++] = *p;
        p++;
    }
    b[nb] = 0;
}

static void assemble_ld(Operand *d, Operand *s)
{
    /* 8-bit register / (HL) / (IX+d) loads */
    if (is_r8_or_mem(d) && is_r8_or_mem(s)) {
        if (d->kind == OP_INDIX && s->kind == OP_INDIX) {
            as_err("bad LD"); return;
        }
        if (d->kind == OP_INDIX) {
            emit_b(d->pfx);
            emit_b((unsigned char)(0x40 | (6 << 3) | s->reg));
            emit_b((unsigned char)d->disp);
        } else if (s->kind == OP_INDIX) {
            emit_b(s->pfx);
            emit_b((unsigned char)(0x40 | (d->reg << 3) | 6));
            emit_b((unsigned char)s->disp);
        } else {
            emit_b((unsigned char)(0x40 | (d->reg << 3) | s->reg));
        }
        return;
    }
    if (is_r8_or_mem(d) && s->kind == OP_IMM) {
        if (d->kind == OP_INDIX) {
            emit_b(d->pfx);
            emit_b(0x36);
            emit_b((unsigned char)d->disp);
        } else {
            emit_b((unsigned char)(0x06 | (d->reg << 3)));
        }
        emit_b((unsigned char)(s->ev.val & 0xFF));
        return;
    }
    /* A <-> (BC)/(DE)/(nn)/I/R */
    if (d->kind == OP_REG8 && d->reg == 7) {
        if (s->kind == OP_INDBC) { emit_b(0x0A); return; }
        if (s->kind == OP_INDDE) { emit_b(0x1A); return; }
        if (s->kind == OP_MEM) { emit_b(0x3A); emit_w_expr(&s->ev); return; }
        if (s->kind == OP_IR) {
            emit_b(0xED); emit_b(s->reg ? 0x5F : 0x57); return;
        }
    }
    if (s->kind == OP_REG8 && s->reg == 7) {
        if (d->kind == OP_INDBC) { emit_b(0x02); return; }
        if (d->kind == OP_INDDE) { emit_b(0x12); return; }
        if (d->kind == OP_MEM) { emit_b(0x32); emit_w_expr(&d->ev); return; }
        if (d->kind == OP_IR) {
            emit_b(0xED); emit_b(d->reg ? 0x4F : 0x47); return;
        }
    }
    /* 16-bit immediate / memory / SP */
    if (d->kind == OP_REG16 && s->kind == OP_IMM) {
        if (d->pfx) { emit_b(d->pfx); emit_b(0x21); }
        else emit_b((unsigned char)(0x01 | (d->reg << 4)));
        emit_w_expr(&s->ev);
        return;
    }
    if (d->kind == OP_REG16 && s->kind == OP_MEM) {
        if (d->reg == 2) { emit_b(0x2A); }
        else if (d->pfx) { emit_b(d->pfx); emit_b(0x2A); }
        else { emit_b(0xED); emit_b((unsigned char)(0x4B | (d->reg << 4))); }
        emit_w_expr(&s->ev);
        return;
    }
    if (d->kind == OP_MEM && s->kind == OP_REG16) {
        if (s->reg == 2) { emit_b(0x22); }
        else if (s->pfx) { emit_b(s->pfx); emit_b(0x22); }
        else { emit_b(0xED); emit_b((unsigned char)(0x43 | (s->reg << 4))); }
        emit_w_expr(&d->ev);
        return;
    }
    if (d->kind == OP_REG16 && d->reg == 3 && s->kind == OP_REG16) {
        if (s->reg == 2) { emit_b(0xF9); return; }
        if (s->pfx) { emit_b(s->pfx); emit_b(0xF9); return; }
    }
    as_err("unsupported LD");
}

static void assemble_insn(const char *mnem, const char *ops)
{
    char sa[AS_LINE_LEN], sb[AS_LINE_LEN];
    Operand a, b;

    /* 0-operand table */
    {
        static const char * const z0n[] = {
            "NOP", "HALT", "DI", "EI", "EXX", "RLCA", "RRCA", "RLA",
            "RRA", "DAA", "CPL", "SCF", "CCF", 0
        };
        static const unsigned char z0c[] = {
            0x00, 0x76, 0xF3, 0xFB, 0xD9, 0x07, 0x0F, 0x17,
            0x1F, 0x27, 0x2F, 0x37, 0x3F
        };
        static const char * const ed0n[] = {
            "NEG", "RETN", "RETI", "LDI", "CPI", "INI", "OUTI",
            "LDD", "CPD", "IND", "OUTD", "LDIR", "CPIR", "INIR",
            "OTIR", "LDDR", "CPDR", "INDR", "OTDR",
            "OTIM", "OTDM", "OTIMR", "OTDMR", "SLP", 0
        };
        static const unsigned char ed0c[] = {
            0x44, 0x45, 0x4D, 0xA0, 0xA1, 0xA2, 0xA3,
            0xA8, 0xA9, 0xAA, 0xAB, 0xB0, 0xB1, 0xB2,
            0xB3, 0xB8, 0xB9, 0xBA, 0xBB,
            0x83, 0x8B, 0x93, 0x9B, 0x76
        };
        unsigned int i;
        for (i = 0; z0n[i]; i++) {
            if (cz_b_stricmp(mnem, z0n[i]) == 0) { emit_b(z0c[i]); return; }
        }
        for (i = 0; ed0n[i]; i++) {
            if (cz_b_stricmp(mnem, ed0n[i]) == 0) {
                if (i >= 19) s_obj_flags |= CZ_FLG_Z180;
                emit_b(0xED); emit_b(ed0c[i]); return;
            }
        }
    }

    split_ops(ops, sa, sb);

    if (cz_b_stricmp(mnem, "LD") == 0) {
        parse_operand(sa, 0, &a); parse_operand(sb, 0, &b);
        assemble_ld(&a, &b);
        return;
    }
    if (cz_b_stricmp(mnem, "PUSH") == 0 || cz_b_stricmp(mnem, "POP") == 0) {
        int is_push = (cz_b_toupper(mnem[1]) == 'U');
        parse_operand(sa, 0, &a);
        if (a.kind == OP_REG16) {
            if (a.pfx) { emit_b(a.pfx); emit_b(is_push ? 0xE5 : 0xE1); }
            else {
                unsigned char r = (a.reg == 4) ? 3 : a.reg;
                emit_b((unsigned char)((is_push ? 0xC5 : 0xC1) | (r << 4)));
            }
            return;
        }
        as_err("bad PUSH/POP"); return;
    }
    if (cz_b_stricmp(mnem, "EX") == 0) {
        parse_operand(sa, 0, &a); parse_operand(sb, 0, &b);
        if (a.kind == OP_REG16 && a.reg == 1 && b.kind == OP_REG16 &&
            b.reg == 2) { emit_b(0xEB); return; }
        if (a.kind == OP_REG16 && a.reg == 4 && b.kind == OP_AFP) {
            emit_b(0x08); return;
        }
        if (a.kind == OP_INDSP && b.kind == OP_REG16) {
            if (b.reg == 2) { emit_b(0xE3); return; }
            if (b.pfx) { emit_b(b.pfx); emit_b(0xE3); return; }
        }
        as_err("bad EX"); return;
    }
    if (cz_b_stricmp(mnem, "INC") == 0 || cz_b_stricmp(mnem, "DEC") == 0) {
        int is_dec = (cz_b_toupper(mnem[0]) == 'D');
        parse_operand(sa, 0, &a);
        if (a.kind == OP_REG16) {
            if (a.pfx) { emit_b(a.pfx); emit_b(is_dec ? 0x2B : 0x23); }
            else emit_b((unsigned char)((is_dec ? 0x0B : 0x03) |
                                        (a.reg << 4)));
            return;
        }
        if (a.kind == OP_REG8 || a.kind == OP_INDHL) {
            emit_b((unsigned char)((is_dec ? 0x05 : 0x04) | (a.reg << 3)));
            return;
        }
        if (a.kind == OP_INDIX) {
            emit_b(a.pfx); emit_b(is_dec ? 0x35 : 0x34);
            emit_b((unsigned char)a.disp); return;
        }
        as_err("bad INC/DEC"); return;
    }
    if (cz_b_stricmp(mnem, "ADD") == 0 || cz_b_stricmp(mnem, "ADC") == 0 ||
        cz_b_stricmp(mnem, "SBC") == 0) {
        parse_operand(sa, 0, &a); parse_operand(sb, 0, &b);
        if (a.kind == OP_REG16 && b.kind == OP_REG16) {
            unsigned char br = (b.reg >= 5) ? 2 : b.reg;
            if (cz_b_stricmp(mnem, "ADD") == 0) {
                if (a.pfx) emit_b(a.pfx);
                emit_b((unsigned char)(0x09 | (br << 4)));
                return;
            }
            emit_b(0xED);
            emit_b((unsigned char)(((cz_b_toupper(mnem[0]) == 'A') ?
                                    0x4A : 0x42) | (br << 4)));
            return;
        }
        emit_alu8(cz_b_stricmp(mnem, "ADD") == 0 ? 0 :
                  (cz_b_stricmp(mnem, "ADC") == 0 ? 1 : 3),
                  (b.kind == OP_NONE) ? &a : &b);
        return;
    }
    if (cz_b_stricmp(mnem, "SUB") == 0 || cz_b_stricmp(mnem, "AND") == 0 ||
        cz_b_stricmp(mnem, "XOR") == 0 || cz_b_stricmp(mnem, "OR") == 0 ||
        cz_b_stricmp(mnem, "CP") == 0) {
        unsigned char g = 2;
        if (cz_b_toupper(mnem[0]) == 'A') g = 4;
        else if (cz_b_toupper(mnem[0]) == 'X') g = 5;
        else if (cz_b_toupper(mnem[0]) == 'O') g = 6;
        else if (cz_b_toupper(mnem[0]) == 'C') g = 7;
        parse_operand(sb[0] ? sb : sa, 0, &a);
        emit_alu8(g, &a);
        return;
    }
    if (cz_b_stricmp(mnem, "JP") == 0) {
        if (sb[0]) {
            parse_operand(sa, 1, &a); parse_operand(sb, 0, &b);
            emit_b((unsigned char)(0xC2 | (a.reg << 3)));
            emit_w_expr(&b.ev);
            return;
        }
        parse_operand(sa, 0, &a);
        if (a.kind == OP_INDHL) { emit_b(0xE9); return; }
        if (a.kind == OP_INDIX && a.disp == 0) {
            emit_b(a.pfx); emit_b(0xE9); return;
        }
        emit_b(0xC3); emit_w_expr(&a.ev); return;
    }
    if (cz_b_stricmp(mnem, "JR") == 0) {
        if (sb[0]) {
            parse_operand(sa, 1, &a); parse_operand(sb, 0, &b);
            emit_b((unsigned char)(0x20 | (a.reg << 3)));
            emit_jr_target(&b.ev);
            return;
        }
        parse_operand(sa, 0, &a);
        emit_b(0x18); emit_jr_target(&a.ev); return;
    }
    if (cz_b_stricmp(mnem, "DJNZ") == 0) {
        parse_operand(sa, 0, &a);
        emit_b(0x10); emit_jr_target(&a.ev); return;
    }
    if (cz_b_stricmp(mnem, "CALL") == 0) {
        if (sb[0]) {
            parse_operand(sa, 1, &a); parse_operand(sb, 0, &b);
            emit_b((unsigned char)(0xC4 | (a.reg << 3)));
            emit_w_expr(&b.ev);
            return;
        }
        parse_operand(sa, 0, &a);
        emit_b(0xCD); emit_w_expr(&a.ev); return;
    }
    if (cz_b_stricmp(mnem, "RET") == 0) {
        if (!sa[0]) { emit_b(0xC9); return; }
        parse_operand(sa, 1, &a);
        emit_b((unsigned char)(0xC0 | (a.reg << 3))); return;
    }
    if (cz_b_stricmp(mnem, "RST") == 0) {
        parse_operand(sa, 0, &a);
        emit_b((unsigned char)(0xC7 | (a.ev.val & 0x38))); return;
    }
    /* CB rotates/shifts */
    {
        static const char * const cbn[] = {
            "RLC", "RRC", "RL", "RR", "SLA", "SRA", 0, "SRL"
        };
        unsigned int i;
        for (i = 0; i < 8; i++) {
            if (cbn[i] && cz_b_stricmp(mnem, cbn[i]) == 0) {
                parse_operand(sa, 0, &a);
                emit_cb_op((unsigned char)(i << 3), &a);
                return;
            }
        }
    }
    if (cz_b_stricmp(mnem, "BIT") == 0 || cz_b_stricmp(mnem, "RES") == 0 ||
        cz_b_stricmp(mnem, "SET") == 0) {
        unsigned char base = (cz_b_toupper(mnem[0]) == 'B') ? 0x40 :
                             ((cz_b_toupper(mnem[0]) == 'R') ? 0x80 : 0xC0);
        parse_operand(sa, 0, &a); parse_operand(sb, 0, &b);
        emit_cb_op((unsigned char)(base | ((a.ev.val & 7) << 3)), &b);
        return;
    }
    if (cz_b_stricmp(mnem, "IN") == 0) {
        parse_operand(sa, 0, &a); parse_operand(sb, 0, &b);
        if (b.kind == OP_INDC && a.kind == OP_REG8) {
            emit_b(0xED); emit_b((unsigned char)(0x40 | (a.reg << 3)));
            return;
        }
        if (a.kind == OP_REG8 && a.reg == 7 && b.kind == OP_MEM) {
            emit_b(0xDB); emit_b((unsigned char)(b.ev.val & 0xFF)); return;
        }
        as_err("bad IN"); return;
    }
    if (cz_b_stricmp(mnem, "OUT") == 0) {
        parse_operand(sa, 0, &a); parse_operand(sb, 0, &b);
        if (a.kind == OP_INDC && b.kind == OP_REG8) {
            emit_b(0xED); emit_b((unsigned char)(0x41 | (b.reg << 3)));
            return;
        }
        if (a.kind == OP_MEM && b.kind == OP_REG8 && b.reg == 7) {
            emit_b(0xD3); emit_b((unsigned char)(a.ev.val & 0xFF)); return;
        }
        as_err("bad OUT"); return;
    }
    if (cz_b_stricmp(mnem, "IM") == 0) {
        parse_operand(sa, 0, &a);
        emit_b(0xED);
        emit_b(a.ev.val == 0 ? 0x46 : (a.ev.val == 1 ? 0x56 : 0x5E));
        return;
    }
    if (cz_b_stricmp(mnem, "MLT") == 0) {
        parse_operand(sa, 0, &a);
        s_obj_flags |= CZ_FLG_Z180;
        emit_b(0xED); emit_b((unsigned char)(0x4C | (a.reg << 4)));
        return;
    }
    if (cz_b_stricmp(mnem, "TST") == 0) {
        parse_operand(sa, 0, &a);
        s_obj_flags |= CZ_FLG_Z180;
        if (a.kind == OP_REG8 || a.kind == OP_INDHL) {
            emit_b(0xED); emit_b((unsigned char)(0x04 | (a.reg << 3)));
            return;
        }
        if (a.kind == OP_IMM) {
            emit_b(0xED); emit_b(0x64);
            emit_b((unsigned char)(a.ev.val & 0xFF));
            return;
        }
        as_err("bad TST"); return;
    }
    if (cz_b_stricmp(mnem, "TSTIO") == 0) {
        parse_operand(sa, 0, &a);
        s_obj_flags |= CZ_FLG_Z180;
        emit_b(0xED); emit_b(0x74);
        emit_b((unsigned char)(a.ev.val & 0xFF));
        return;
    }
    if (cz_b_stricmp(mnem, "IN0") == 0) {
        parse_operand(sa, 0, &a); parse_operand(sb, 0, &b);
        s_obj_flags |= CZ_FLG_Z180;
        if (a.kind == OP_REG8 && b.kind == OP_MEM) {
            emit_b(0xED); emit_b((unsigned char)(a.reg << 3));
            emit_b((unsigned char)(b.ev.val & 0xFF));
            return;
        }
        as_err("bad IN0"); return;
    }
    if (cz_b_stricmp(mnem, "OUT0") == 0) {
        parse_operand(sa, 0, &a); parse_operand(sb, 0, &b);
        s_obj_flags |= CZ_FLG_Z180;
        if (a.kind == OP_MEM && b.kind == OP_REG8) {
            emit_b(0xED); emit_b((unsigned char)(0x01 | (b.reg << 3)));
            emit_b((unsigned char)(a.ev.val & 0xFF));
            return;
        }
        as_err("bad OUT0"); return;
    }
    as_err("unknown opcode");
}

static void parse_db_list(const char *p)
{
    for (;;) {
        p = skip_ws(p);
        if (!*p) break;
        if (*p == '"') {
            p++;
            while (*p && *p != '"') {
                emit_b((unsigned char)*p++);
            }
            if (*p == '"') p++;
            else as_err("unterminated str");
        } else {
            ExprVal e;
            eval_expr(&p, &e);
            if (e.sym >= 0) s_cap_ok = 0;
            emit_b((unsigned char)(e.val & 0xFF));
        }
        p = skip_ws(p);
        if (*p == ',') p++;
        else break;
    }
}

static void parse_dw_list(const char *p)
{
    for (;;) {
        ExprVal e;
        p = skip_ws(p);
        if (!*p) break;
        eval_expr(&p, &e);
        emit_w_expr(&e);
        p = skip_ws(p);
        if (*p == ',') p++;
        else break;
    }
}

static void process_line(char *line)
{
    char *p;
    char tok[32];
    unsigned int n;
    int in_str = 0;

    /* Strip comments outside quotes */
    for (p = line; *p; p++) {
        if (*p == '"' || *p == '\'') {
            if (!in_str) in_str = *p;
            else if (in_str == *p) in_str = 0;
        } else if (!in_str && *p == ';') {
            *p = 0;
            break;
        }
    }

    p = (char *)skip_ws(line);
    if (!*p) return;

    /* Check label: or LABEL EQU expr */
    {
        char *q = p;
        while (is_alnum_sym(*q)) q++;
        if (*q == ':') {
            char lname[CZ_SYM_NAME_MAX];
            unsigned int ln = (unsigned int)(q - p), cid = 0;
            int idx, ck;
            if (ln >= CZ_SYM_NAME_MAX) ln = CZ_SYM_NAME_MAX - 1;
            for (n = 0; n < ln; n++) lname[n] = p[n];
            lname[ln] = 0;
            ck = parse_compact_lbl(lname, &cid);
            if (s_pass == 1) {
                flush_pending_str();
                if (ck == 4 && s_cur_sec == CZ_SEC_DATA) {
                    clbl_set(4, cid, s_pc[CZ_SEC_DATA]);
                    s_cap_sid = (int)cid;
                    s_cap_pc = s_pc[CZ_SEC_DATA];
                    s_cap_len = 0;
                    s_cap_ok = 1;
                } else if (ck >= 1 && ck <= 3 && s_cur_sec == CZ_SEC_CODE) {
                    clbl_set(ck, cid, s_pc[CZ_SEC_CODE]);
                } else {
                    idx = sym_add(lname);
                    s_syms[idx].sec = s_cur_sec;
                    s_syms[idx].val = s_pc[s_cur_sec];
                }
            } else {
                if (ck == 4 && s_cur_sec == CZ_SEC_DATA) {
                    s_skip_dup = (unsigned char)
                        ((s_slbl_dup[cid >> 3] >> (cid & 7)) & 1);
                } else {
                    s_skip_dup = 0;
                    if (ck == 0 && s_cur_sec == CZ_SEC_CODE &&
                        s_cur_fn_sym < 0 && !s_cur_chk_bnk &&
                        s_pc[CZ_SEC_CODE] == s_cur_chk_start) {
                        idx = sym_find(lname);
                        if (idx >= 0 && s_syms[idx].sec == CZ_SEC_CODE &&
                            s_syms[idx].val == s_cur_chk_start) {
                            s_cur_fn_sym = idx;
                        }
                    }
                }
            }
            p = (char *)skip_ws(q + 1);
            if (!*p) return;
        } else {
            char *r = (char *)skip_ws(q);
            if ((cz_b_toupper(r[0]) == 'E') && (cz_b_toupper(r[1]) == 'Q') &&
                (cz_b_toupper(r[2]) == 'U') &&
                (r[3] == ' ' || r[3] == '\t')) {
                char lname[CZ_SYM_NAME_MAX];
                unsigned int ln = (unsigned int)(q - p);
                const char *ep = r + 3;
                ExprVal ev;
                int idx;
                eval_expr(&ep, &ev);
                if (ln >= CZ_SYM_NAME_MAX) ln = CZ_SYM_NAME_MAX - 1;
                for (n = 0; n < ln; n++) lname[n] = p[n];
                lname[ln] = 0;
                idx = sym_add(lname);
                s_syms[idx].sec = CZ_SEC_ABS;
                s_syms[idx].val = (unsigned int)(ev.val & 0xFFFF);
                return;
            }
        }
    }

    /* Parse directive or mnemonic */
    n = 0;
    while (*p && *p != ' ' && *p != '\t') {
        if (n + 1 < sizeof(tok)) tok[n++] = *p;
        p++;
    }
    tok[n] = 0;
    p = (char *)skip_ws(p);

    if (cz_b_stricmp(tok, ".SECTION") == 0 ||
        cz_b_stricmp(tok, "SECTION") == 0) {
        char sn[32];
        int is_sub = 0, is_bnk = 0;
        flush_pending_str();
        s_skip_dup = 0;
        trim_copy(sn, p, sizeof(sn));
        if (cz_b_stricmp(sn, "CODE") == 0) {
            s_cur_sec = CZ_SEC_CODE;
            s_cur_chk_start = 0;
            s_cur_chk_bnk = 0;
            s_cur_fn_sym = -1;
        } else if (cz_b_toupper(sn[0]) == 'C' && cz_b_toupper(sn[1]) == 'O' &&
                   cz_b_toupper(sn[2]) == 'D' && cz_b_toupper(sn[3]) == 'E' &&
                   sn[4] == '.') {
            is_sub = 1;
        } else if (cz_b_toupper(sn[0]) == 'B' && cz_b_toupper(sn[1]) == 'A' &&
                   cz_b_toupper(sn[2]) == 'N' && cz_b_toupper(sn[3]) == 'K' &&
                   (sn[4] == 0 || sn[4] == '.')) {
            is_sub = 1;
            is_bnk = 1;
        } else if (cz_b_stricmp(sn, "DATA") == 0 ||
                   cz_b_stricmp(sn, "RODATA") == 0) {
            s_cur_sec = CZ_SEC_DATA;
        } else if (cz_b_stricmp(sn, "BSS") == 0) {
            s_cur_sec = CZ_SEC_BSS;
        } else {
            as_err("bad section");
            return;
        }
        if (is_sub) {
            s_cur_sec = CZ_SEC_CODE;
            s_cur_chk_start = s_pc[CZ_SEC_CODE];
            s_cur_chk_bnk = (unsigned char)is_bnk;
            s_cur_fn_sym = -1;
            s_dbg_fn_pc = s_pc[CZ_SEC_CODE];
            if (is_bnk) s_has_bank = 1;
            if (s_pass == 1) {
                unsigned int pc = s_pc[CZ_SEC_CODE];
                if (s_chk_cnt == 0) {
                    s_chk_off[0] = 0;
                    if (pc > 0 && AS_MAX_CHUNKS >= 2) {
                        s_chk_bnk[0] = 0;
                        s_chk_off[1] = pc;
                        s_chk_bnk[1] = (unsigned char)is_bnk;
                        s_chk_cnt = 2;
                    } else {
                        s_chk_bnk[0] = (unsigned char)is_bnk;
                        s_chk_cnt = 1;
                    }
                } else if (pc == s_chk_off[s_chk_cnt - 1]) {
                    s_chk_bnk[s_chk_cnt - 1] = (unsigned char)is_bnk;
                } else if (s_chk_cnt < AS_MAX_CHUNKS) {
                    s_chk_bnk[s_chk_cnt] = (unsigned char)is_bnk;
                    s_chk_off[s_chk_cnt++] = pc;
                }
            }
        }
        return;
    }
    if (cz_b_stricmp(tok, ".DBGF") == 0) {
        if (s_pass == 2) {
            char fn[32];
            unsigned int flen, k;
            trim_copy(fn, p, sizeof(fn));
            flen = cz_b_strlen(fn);
            if (s_dbg_len + 2 + flen <= AS_MAX_DBG) {
                s_dbg_buf[s_dbg_len++] = 0x01;
                s_dbg_buf[s_dbg_len++] = (unsigned char)flen;
                for (k = 0; k < flen; k++) {
                    s_dbg_buf[s_dbg_len++] = (unsigned char)fn[k];
                }
            }
        }
        return;
    }
    if (cz_b_stricmp(tok, ".DBGL") == 0) {
        if (s_pass == 2 && s_dbg_len + 5 <= AS_MAX_DBG) {
            unsigned int ln = 0, pc = s_pc[CZ_SEC_CODE];
            while (*p >= '0' && *p <= '9') {
                ln = ln * 10 + (unsigned int)(*p++ - '0');
            }
            s_dbg_buf[s_dbg_len++] = 0x02;
            s_dbg_buf[s_dbg_len++] = (unsigned char)(pc & 0xFF);
            s_dbg_buf[s_dbg_len++] = (unsigned char)((pc >> 8) & 0xFF);
            s_dbg_buf[s_dbg_len++] = (unsigned char)(ln & 0xFF);
            s_dbg_buf[s_dbg_len++] = (unsigned char)((ln >> 8) & 0xFF);
        }
        return;
    }
    if (cz_b_stricmp(tok, ".DBGV") == 0) {
        if (s_pass == 2) {
            char vn[20], loc[12];
            unsigned int vlen = 0, ty = 0, lk = 0, k;
            int off = 0, neg = 0;
            while (*p && *p != ',' && *p != ' ' && *p != '\t') {
                if (vlen + 1 < sizeof(vn)) vn[vlen++] = *p;
                p++;
            }
            vn[vlen] = 0;
            while (*p && *p != ',') p++;
            if (*p == ',') p++;
            p = (char *)skip_ws(p);
            while (*p >= '0' && *p <= '9') {
                ty = ty * 10 + (unsigned int)(*p++ - '0');
            }
            while (*p && *p != ',') p++;
            if (*p == ',') p++;
            trim_copy(loc, p, sizeof(loc));
            if (cz_b_stricmp(loc, "BC") == 0) lk = 1;
            else if (cz_b_stricmp(loc, "IY") == 0) lk = 2;
            else {
                const char *q = loc;
                if (*q == '-') { neg = 1; q++; }
                while (*q >= '0' && *q <= '9') off = off * 10 + (*q++ - '0');
                if (neg) off = -off;
            }
            if (s_dbg_len + 8 + vlen <= AS_MAX_DBG) {
                unsigned int uo = (unsigned int)off;
                s_dbg_buf[s_dbg_len++] = 0x03;
                s_dbg_buf[s_dbg_len++] = (unsigned char)(s_dbg_fn_pc & 0xFF);
                s_dbg_buf[s_dbg_len++] =
                    (unsigned char)((s_dbg_fn_pc >> 8) & 0xFF);
                s_dbg_buf[s_dbg_len++] = (unsigned char)ty;
                s_dbg_buf[s_dbg_len++] = (unsigned char)lk;
                s_dbg_buf[s_dbg_len++] = (unsigned char)(uo & 0xFF);
                s_dbg_buf[s_dbg_len++] = (unsigned char)((uo >> 8) & 0xFF);
                s_dbg_buf[s_dbg_len++] = (unsigned char)vlen;
                for (k = 0; k < vlen; k++) {
                    s_dbg_buf[s_dbg_len++] = (unsigned char)vn[k];
                }
            }
        }
        return;
    }
    if (cz_b_stricmp(tok, ".PUBLIC") == 0 ||
        cz_b_stricmp(tok, "PUBLIC") == 0 ||
        cz_b_stricmp(tok, "GLOBAL") == 0) {
        char sn[CZ_SYM_NAME_MAX];
        int idx;
        trim_copy(sn, p, sizeof(sn));
        idx = sym_add(sn);
        s_syms[idx].flags = CZ_SYM_GLOBAL;
        s_sym_used[idx] = 1;
        return;
    }
    if (cz_b_stricmp(tok, ".EXTERN") == 0 ||
        cz_b_stricmp(tok, "EXTERN") == 0 ||
        cz_b_stricmp(tok, "EXTRN") == 0) {
        char sn[CZ_SYM_NAME_MAX];
        int idx;
        trim_copy(sn, p, sizeof(sn));
        idx = sym_add(sn);
        if (s_syms[idx].sec == CZ_SEC_UNDEF) {
            s_syms[idx].flags = CZ_SYM_EXTERN;
        }
        return;
    }
    if (cz_b_stricmp(tok, "ORG") == 0) {
        const char *ep = p;
        ExprVal ev;
        eval_expr(&ep, &ev);
        s_org = (unsigned int)(ev.val & 0xFFFF);
        return;
    }
    if (cz_b_stricmp(tok, "DB") == 0 || cz_b_stricmp(tok, "DEFB") == 0) {
        parse_db_list(p);
        return;
    }
    if (cz_b_stricmp(tok, "DW") == 0 || cz_b_stricmp(tok, "DEFW") == 0) {
        flush_pending_str();
        s_skip_dup = 0;
        parse_dw_list(p);
        return;
    }
    if (cz_b_stricmp(tok, "DS") == 0 || cz_b_stricmp(tok, "DEFS") == 0) {
        const char *ep = p;
        ExprVal cnt, fev;
        unsigned char fill = 0;
        unsigned int k;
        flush_pending_str();
        s_skip_dup = 0;
        eval_expr(&ep, &cnt);
        ep = skip_ws(ep);
        if (*ep == ',') {
            ep++;
            eval_expr(&ep, &fev);
            fill = (unsigned char)(fev.val & 0xFF);
        }
        if (s_cur_sec == CZ_SEC_BSS) {
            s_pc[CZ_SEC_BSS] += (unsigned int)cnt.val;
        } else {
            for (k = 0; k < (unsigned int)cnt.val; k++) emit_b(fill);
        }
        return;
    }
    if (cz_b_stricmp(tok, "END") == 0) {
        flush_pending_str();
        s_skip_dup = 0;
        return;
    }

    flush_pending_str();
    s_skip_dup = 0;
    assemble_insn(tok, p);
}

static int run_pass(const char *in_path, unsigned char pass)
{
    CzFile f;
    char line[AS_LINE_LEN];
    unsigned int n = 0;
    int c;

    s_pass = pass;
    s_cur_sec = CZ_SEC_CODE;
    s_pc[0] = 0; s_pc[1] = 0; s_pc[2] = 0; s_pc[3] = 0;
    s_line_no = 0;
    s_cap_sid = -1;
    s_skip_dup = 0;
    s_cur_chk_start = 0;
    s_cur_chk_bnk = 0;
    s_cur_fn_sym = -1;
    if (pass == 1) { s_chk_cnt = 0; s_chk_off[0] = 0; s_has_bank = 0; }
    if (pass == 2) {
        s_rel_cnt = 0; s_dbg_len = 0; s_dbg_fn_pc = 0;
#ifdef __CPM__
        if (!czf_open_w(&s_fcode, "$ASCOD.$$$") ||
            !czf_open_w(&s_fdata, "$ASDAT.$$$") ||
            (!s_flat_bin && !czf_open_w(&s_frel, "$ASREL.$$$"))) {
            cz_con_puts("SEZAS: cannot create temp file\n");
            return 0;
        }
#endif
    }

    if (!czf_open_r(&f, in_path)) {
        cz_con_puts("SEZAS: cannot open input\n");
        return 0;
    }
    for (;;) {
        c = czf_getc(&f);
        if (c == '\r') continue;
        if (c == 0x1A || c < 0) {
            if (n > 0) {
                line[n] = 0; s_line_no++;
                process_line(line);
            }
            break;
        }
        if (c == '\n') {
            line[n] = 0; s_line_no++;
            process_line(line);
            n = 0;
        } else if (n + 1 < sizeof(line)) {
            line[n++] = (char)c;
        }
    }
    flush_pending_str();
    czf_close(&f, 0);
#ifdef __CPM__
    if (pass == 2) {
        if (!czf_close(&s_fcode, 0) || !czf_close(&s_fdata, 0) ||
            (!s_flat_bin && !czf_close(&s_frel, 0))) {
            cz_con_puts("SEZAS: temp write error\n");
            return 0;
        }
    }
#endif
    return s_err_cnt == 0;
}

#ifdef __CPM__
static int stream_copy(CzFile *dst, const char *src_path, unsigned int n)
{
    CzFile sf;
    unsigned char buf[128];
    if (n == 0) return 1;
    if (!czf_open_r(&sf, src_path)) return 0;
    while (n > 0) {
        unsigned int c = (n > sizeof(buf)) ? sizeof(buf) : n;
        if (!czf_read(&sf, buf, c) || !czf_write(dst, buf, c)) {
            czf_close(&sf, 0);
            return 0;
        }
        n -= c;
    }
    czf_close(&sf, 0);
    return 1;
}
#endif

static int write_output(const char *out_path)
{
    CzFile f;
    unsigned int i, keep_cnt = 0;
    static unsigned int s_remap[AS_MAX_SYMS];

    if (!czf_open_w(&f, out_path)) {
        cz_con_puts("SEZAS: cannot create output\n");
        return 0;
    }
    if (s_flat_bin) {
#ifdef __CPM__
        stream_copy(&f, "$ASCOD.$$$", s_pc[CZ_SEC_CODE]);
        stream_copy(&f, "$ASDAT.$$$", s_pc[CZ_SEC_DATA]);
        czf_erase("$ASCOD.$$$");
        czf_erase("$ASDAT.$$$");
#else
        czf_write(&f, s_code, s_pc[CZ_SEC_CODE]);
        czf_write(&f, s_data, s_pc[CZ_SEC_DATA]);
#endif
        if (!czf_close(&f, 0)) {
            cz_con_puts("SEZAS: write error (disk full?)\n");
            return 0;
        }
        return 1;
    }

    /* Compact symbol table: keep PUBLIC globals & any symbol with relocs */
    for (i = 0; i < s_sym_cnt; i++) {
        if (s_syms[i].flags == CZ_SYM_GLOBAL || s_sym_used[i]) {
            s_remap[i] = keep_cnt++;
        } else {
            s_remap[i] = 0xFFFF;
        }
    }

    /* Append CODE/BANK chunk table when >= 2 sub-sections or banked exist */
    if ((s_chk_cnt >= 2 || s_has_bank) && s_pc[CZ_SEC_CODE] > 0) {
        s_chk_off[s_chk_cnt] = s_pc[CZ_SEC_CODE];
        s_obj_flags |= CZ_FLG_GC;
    } else {
        s_chk_cnt = 0;
    }
    if (s_dbg_len > 0) s_obj_flags |= CZ_FLG_DBG;

    czf_putc(&f, CZ_OBJ_MAGIC0);
    czf_putc(&f, CZ_OBJ_MAGIC1);
    czf_putc(&f, CZ_OBJ_MAGIC2);
    czf_putc(&f, CZ_OBJ_MAGIC3);
    czf_write_u16(&f, s_obj_flags);
    czf_write_u16(&f, s_pc[CZ_SEC_CODE]);
    czf_write_u16(&f, s_pc[CZ_SEC_DATA]);
    czf_write_u16(&f, s_pc[CZ_SEC_BSS]);
    czf_write_u16(&f, keep_cnt);
    czf_write_u16(&f, s_rel_cnt);

#ifdef __CPM__
    stream_copy(&f, "$ASCOD.$$$", s_pc[CZ_SEC_CODE]);
    stream_copy(&f, "$ASDAT.$$$", s_pc[CZ_SEC_DATA]);
#else
    czf_write(&f, s_code, s_pc[CZ_SEC_CODE]);
    czf_write(&f, s_data, s_pc[CZ_SEC_DATA]);
#endif

    for (i = 0; i < s_sym_cnt; i++) {
        unsigned char nb[CZ_SYM_NAME_MAX];
        unsigned int j;
        if (s_remap[i] == 0xFFFF) continue;
        for (j = 0; j < CZ_SYM_NAME_MAX; j++) nb[j] = 0;
        for (j = 0; j < CZ_SYM_NAME_MAX && s_syms[i].name[j]; j++) {
            nb[j] = (unsigned char)s_syms[i].name[j];
        }
        czf_write(&f, nb, CZ_SYM_NAME_MAX);
        czf_putc(&f, s_syms[i].sec);
        czf_putc(&f, s_syms[i].flags);
        czf_write_u16(&f, s_syms[i].val);
    }

#ifdef __CPM__
    if (s_rel_cnt > 0) {
        CzFile rf;
        if (czf_open_r(&rf, "$ASREL.$$$")) {
            for (i = 0; i < s_rel_cnt; i++) {
                unsigned char rb[6];
                unsigned int rsym;
                if (!czf_read(&rf, rb, 6)) break;
                rsym = (unsigned int)rb[4] | ((unsigned int)rb[5] << 8);
                rsym = s_remap[rsym];
                czf_write(&f, rb, 4);
                czf_write_u16(&f, rsym);
            }
            czf_close(&rf, 0);
        }
    }
    czf_erase("$ASCOD.$$$");
    czf_erase("$ASDAT.$$$");
    czf_erase("$ASREL.$$$");
#else
    for (i = 0; i < s_rel_cnt; i++) {
        czf_putc(&f, s_rels[i].sec);
        czf_putc(&f, s_rels[i].type);
        czf_write_u16(&f, s_rels[i].off);
        czf_write_u16(&f, s_remap[s_rels[i].sym]);
    }
#endif

    if (s_obj_flags & CZ_FLG_GC) {
        czf_write_u16(&f, s_chk_cnt);
        for (i = 0; i < s_chk_cnt; i++) {
            unsigned int cw = (s_chk_off[i + 1] - s_chk_off[i]) |
                              (s_chk_bnk[i] ? 0x8000U : 0U);
            czf_write_u16(&f, cw);
        }
    }
    if (s_obj_flags & CZ_FLG_DBG) {
        czf_write_u16(&f, s_dbg_len);
        czf_write(&f, s_dbg_buf, s_dbg_len);
    }

    if (!czf_close(&f, 0)) {
        cz_con_puts("SEZAS: write error (disk full?)\n");
        return 0;
    }
    return 1;
}

static void make_obj_out(const char *in_p, char *out_p, unsigned int maxn,
                         const char *ext)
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
    cz_b_strcpy(out_p + i, ext, maxn - i);
}

static int run_sezas(int argc, char **argv)
{
    const char *in_p = 0, *out_p = 0;
    char auto_out[96];
    int i;

    s_sym_cnt = 0; s_rel_cnt = 0; s_err_cnt = 0;
    s_flat_bin = 0; s_org = 0; s_obj_flags = CZ_FLG_REL;
    s_sd_cnt = 0; s_sd_used = 0; s_cap_sid = -1; s_skip_dup = 0;
    s_anc_code = -1; s_anc_data = -1; s_anc_seq = 0;
    {
        unsigned int k;
        for (k = 0; k < 64; k++) s_sym_head[k] = 0xFFFFU;
        for (k = 0; k < AS_MAX_LLBL; k++) s_llbl_val[k] = 0xFFFFU;
        for (k = 0; k < AS_MAX_LHI; k++) s_lhi_val[k] = 0xFFFFU;
        for (k = 0; k < AS_MAX_LCJ; k++) s_lcj_val[k] = 0xFFFFU;
        for (k = 0; k < AS_MAX_SLBL; k++) s_slbl_val[k] = 0xFFFFU;
        for (k = 0; k < sizeof(s_slbl_dup); k++) s_slbl_dup[k] = 0;
    }

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-v") == 0 ||
                cz_b_stricmp(a, "--version") == 0) {
#ifdef __CPM__
                cz_con_puts("SEZAS.COM ");
#else
                cz_con_puts("sezas ");
#endif
                cz_con_puts(SECZ80_VER_STR);
                cz_con_putc('\n');
                return 0;
            }
            if (cz_b_stricmp(a, "-b") == 0) s_flat_bin = 1;
            else if (cz_b_stricmp(a, "-o") == 0 && i + 1 < argc) {
                out_p = argv[++i];
            }
        } else if (!in_p) in_p = a;
        else if (!out_p) out_p = a;
    }
    if (!in_p) {
        cz_con_puts("Usage: SEZAS [-b] [-o OUT.OBJ] IN.ASM [OUT.OBJ]\n");
        return 1;
    }
    if (!out_p) {
        make_obj_out(in_p, auto_out, sizeof(auto_out),
                     s_flat_bin ? ".COM" : ".OBJ");
        out_p = auto_out;
    }
    if (!run_pass(in_p, 1)) return 1;
    if (!run_pass(in_p, 2)) return 1;
    if (!write_output(out_p)) return 1;

    cz_con_puts("SEZAS: OK -> ");
    cz_con_puts(out_p);
    cz_con_puts(" (C:");
    cz_con_udec(s_pc[CZ_SEC_CODE]);
    cz_con_puts(" D:");
    cz_con_udec(s_pc[CZ_SEC_DATA]);
    cz_con_puts(" B:");
    cz_con_udec(s_pc[CZ_SEC_BSS]);
    cz_con_puts(")\n");
    return 0;
}

#ifdef __CPM__
static char s_cmd[130];
static char *s_av[12];
int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd, s_av, 12);
    int rc = run_sezas(ac, s_av);
    if (rc != 0) czf_erase("A:$$$.SUB");
    return rc;
}
#else
int main(int argc, char **argv)
{
    return run_sezas(argc - 1, argv + 1);
}
#endif
