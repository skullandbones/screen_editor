/*
 * czas_main.c - 2-Pass Relocating Z80/Z180 Assembler (SEZAS / SEZAS.COM)
 * Emits CZ01 relocatable .OBJ files (or flat .COM with -b).
 * Dual-target: Linux host (sezas) and native CP/M-80 (SEZAS.COM).
 */

#include "cz80_obj.h"
#include "cz80_far.h"
#include "cz80_ver.h"

#ifdef __CPM__
#define AS_TPA_SYMS     40
#define AS_HASH_SZ      256
#define AS_CACHE_SZ     16
#define AS_SD_MAX       32
#define AS_SD_POOL      256
#else
#define AS_TPA_SYMS     256
#define AS_HASH_SZ      256
#define AS_CACHE_SZ     64
#define AS_SD_MAX       256
#define AS_SD_POOL      2560
#endif
#define AS_SD_FAR_MAX   256
#define AS_SD_FAR_POOL  2560
#define AS_SD_FAR_BASE  0x7000U
#define AS_SD_FAR_META  0x7A00U
#define AS_FAR_MAX_SYMS 4096
#define AS_SYM_NAME_MAX 64
#define AS_INC_MAX      4
#define AS_IF_MAX       8
#define AS_IF_HIST_SZ   64
#define AS_MAX_DEFS     8
#define AS_DEQU_MAX     108
#define AS_DEQU_LEN     40

#ifdef __CPM__
#define AS_MAX_LLBL   2304
#define AS_MAX_LHI    256
#define AS_MAX_LCJ    160
#define AS_MAX_SLBL   640
#define AS_MAX_CHUNKS 128
#define AS_MAX_DBG    1024
#define AS_LINE_LEN   104
#define AS_OP_LEN     80
#else
#define AS_MAX_CODE   65536
#define AS_MAX_DATA   32768
#define AS_MAX_LLBL   8192
#define AS_MAX_LHI    1024
#define AS_MAX_LCJ    1024
#define AS_MAX_SLBL   2048
#define AS_MAX_RELS   16384
#define AS_MAX_CHUNKS 1024
#define AS_MAX_DBG    16384
#define AS_LINE_LEN   256
#define AS_OP_LEN     160
#endif

#define AS_SD_LEN     48

typedef struct {
    char          name[AS_SYM_NAME_MAX];
    unsigned int  idx;
    unsigned int  val;
    unsigned char sec;
    unsigned char flags;
} FarCacheSlot;

#ifdef __CPM__
static CzFile        s_fcode;
static CzFile        s_fdata;
static CzFile        s_frel;
#else
static unsigned char s_code[AS_MAX_CODE];
static unsigned char s_data[AS_MAX_DATA];
static CzObjRel      s_rels[AS_MAX_RELS];
#endif
static union {
    CzObjSym     tpa[AS_TPA_SYMS];
    FarCacheSlot cache[AS_CACHE_SZ];
} s_sym_u;
static unsigned int  s_sym_head[AS_HASH_SZ];
static unsigned int  s_sym_next[AS_TPA_SYMS];
static unsigned char s_sym_used[AS_TPA_SYMS];
static CzFarInfo     s_far_info;
static unsigned char s_mem_policy = CZ_MEM_AUTO;
static unsigned char s_req_banks = 0;
static unsigned char s_mem_map = 0;
static unsigned char s_far_active = 0;
static unsigned char s_far_nbnk = 1;
static unsigned int  s_far_noff = 0;
static unsigned char s_far_nbnk_max = 1;
static int           s_mru_idx = -1;
static unsigned char s_mru_sec = 0;
static unsigned char s_mru_flg = 0;
static unsigned int  s_mru_val = 0;

static CzFile        s_inc_f0;
static union {
    unsigned char dbg_buf[AS_MAX_DBG];
    CzFile        inc_sub[AS_INC_MAX - 1];
} s_aux_u;
static unsigned int  s_inc_ln[AS_INC_MAX];
static int           s_inc_sp = -1;
static char          s_base_dir[64];
static const char   *s_inc_dir = 0;
static const char   *s_cli_defs[AS_MAX_DEFS];
static unsigned int  s_cli_def_cnt = 0;
static unsigned char s_if_act[AS_IF_MAX];
static unsigned char s_if_par[AS_IF_MAX];
static unsigned char s_if_else[AS_IF_MAX];
static unsigned char s_if_sp = 0;
static unsigned char s_if_hist[AS_IF_HIST_SZ];
static unsigned int  s_if_seq = 0;
static unsigned char s_in_equ = 0;
static unsigned char s_equ_unres = 0;
static unsigned char s_equ_ovf = 0;
static unsigned char s_need_val = 0;
static unsigned char s_dequ_cnt = 0;
static char          s_line[AS_LINE_LEN];
static char          s_op_a[AS_OP_LEN];
static char          s_op_b[AS_OP_LEN];
static char          s_op_buf[AS_OP_LEN];
static char          s_op_in[AS_OP_LEN];
static unsigned char s_far_nb[AS_SYM_NAME_MAX + 1];

static CzFile *inc_slot(int idx)
{
    if (idx <= 0) return &s_inc_f0;
    return &s_aux_u.inc_sub[idx - 1];
}
typedef struct {
    int  idx[AS_DEQU_MAX];
    char expr[AS_DEQU_MAX][AS_DEQU_LEN];
} DequTbl;

static union {
    unsigned int llbl_val[AS_MAX_LLBL];
    DequTbl      dequ;
} s_llbl_u;
static unsigned int  s_lhi_val[AS_MAX_LHI];
static unsigned int  s_lcj_val[AS_MAX_LCJ];
static unsigned int  s_slbl_val[AS_MAX_SLBL];
static unsigned char s_slbl_dup[(AS_MAX_SLBL + 7) / 8];
static unsigned char s_sd_pool[AS_SD_POOL];
static unsigned int  s_sd_off[AS_SD_MAX];
static unsigned char s_sd_len[AS_SD_FAR_MAX];
static unsigned int  s_sd_pc[AS_SD_MAX];
static unsigned int  s_sd_cnt = 0;
static unsigned int  s_sd_used = 0;
static unsigned char s_sd_far = 0;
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
static unsigned int  s_dbg_len = 0;
static unsigned int  s_dbg_fn_pc = 0;

static unsigned int  s_sym_cnt = 0;
static unsigned int  s_rel_cnt = 0;
static unsigned int  s_pc[4];
static unsigned char s_cur_sec = CZ_SEC_CODE;
static unsigned int  s_org = 0;
static unsigned char s_org_override = 0;
static unsigned int  s_cli_org = 0;
static unsigned char s_flat_bin = 0;
static unsigned int  s_obj_flags = CZ_FLG_REL;
static unsigned char s_pass = 1;
static unsigned int  s_line_no = 0;
static unsigned int  s_err_cnt = 0;

static void as_err(const char *msg)
{
    s_err_cnt++;
    if (s_err_cnt <= 20) {
        cz_con_puts("SEZAS L");
        cz_con_udec(s_line_no);
        cz_con_puts(": ");
        cz_con_puts(msg);
        cz_con_putc('\n');
        if (s_err_cnt == 20) {
            cz_con_puts("SEZAS: too many errors, aborting\n");
        }
    }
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
    return h & (AS_HASH_SZ - 1U);
}

static unsigned char far_tag4(const char *s, unsigned int len)
{
    return (unsigned char)(((unsigned char)s[0] ^ (unsigned char)len) & 0x0FU);
}

static void far_desc_read(unsigned int idx, unsigned char *raw)
{
    cz_far_read(&s_far_info, 0, idx * 8U, raw, 8);
}

static void far_desc_write(unsigned int idx, const unsigned char *raw)
{
    cz_far_write(&s_far_info, 0, idx * 8U, raw, 8);
}

static void far_cache_put(unsigned int h, unsigned int idx, const char *name,
                          unsigned char sec, unsigned char flg,
                          unsigned int val)
{
    FarCacheSlot *cs = &s_sym_u.cache[h & (AS_CACHE_SZ - 1U)];
    cz_b_strcpy(cs->name, name, AS_SYM_NAME_MAX);
    cs->idx = idx;
    cs->val = val;
    cs->sec = sec;
    cs->flags = flg;
    s_mru_idx = (int)idx;
    s_mru_sec = sec;
    s_mru_flg = flg;
    s_mru_val = val;
}

static void far_cache_sync_idx(unsigned int idx, unsigned char sec,
                               unsigned char flg, unsigned int val)
{
    unsigned int k;
    for (k = 0; k < AS_CACHE_SZ; k++) {
        if (s_sym_u.cache[k].idx == idx) {
            s_sym_u.cache[k].sec = sec;
            s_sym_u.cache[k].flags = flg;
            s_sym_u.cache[k].val = val;
        }
    }
    s_mru_idx = (int)idx;
    s_mru_sec = sec;
    s_mru_flg = flg;
    s_mru_val = val;
}

static int far_put_new(unsigned int idx, const char *name, unsigned char sec,
                       unsigned char flg, unsigned int val,
                       unsigned char used, unsigned int h)
{
    unsigned char raw[8];
    unsigned int nlen = cz_b_strlen(name);
    unsigned int k;

    unsigned int bnk_lim = (s_far_nbnk == 1) ? AS_SD_FAR_BASE : CZ_FAR_BANK_SZ;

    if (nlen >= AS_SYM_NAME_MAX) nlen = AS_SYM_NAME_MAX - 1;
    if (s_far_noff + 1U + nlen > bnk_lim) {
        s_far_nbnk++;
        s_far_noff = 0;
    }
    if (s_far_nbnk >= s_far_info.max_banks) {
        as_err("far name banks full");
        return 0;
    }
    if (s_far_nbnk > s_far_nbnk_max) s_far_nbnk_max = s_far_nbnk;

    s_far_nb[0] = (unsigned char)nlen;
    for (k = 0; k < nlen; k++) s_far_nb[1 + k] = (unsigned char)name[k];
    if (!cz_far_write(&s_far_info, s_far_nbnk, s_far_noff, s_far_nb,
                      1U + nlen)) {
        as_err("far write error");
        return 0;
    }

    raw[0] = (unsigned char)(val & 0xFFU);
    raw[1] = (unsigned char)((val >> 8) & 0xFFU);
    raw[2] = (unsigned char)(s_sym_head[h] & 0xFFU);
    raw[3] = (unsigned char)((s_sym_head[h] >> 8) & 0xFFU);
    raw[4] = (unsigned char)(s_far_noff & 0xFFU);
    raw[5] = (unsigned char)((s_far_noff >> 8) & 0xFFU);
    raw[6] = (unsigned char)((s_far_nbnk & 0x0FU) |
                             (far_tag4(name, nlen) << 4));
    raw[7] = (unsigned char)((sec & 0x07U) | ((flg & 0x03U) << 3) |
                             (used ? 0x20U : 0U));
    far_desc_write(idx, raw);

    s_far_noff += 1U + nlen;
    s_sym_head[h] = idx;
    return 1;
}

static int far_activate(void)
{
    unsigned int i;
    if (s_far_active) return 1;
    if (!s_far_info.safe_ok || s_far_info.max_banks < 2) {
        as_err("no safe Far RAM");
        return 0;
    }
    cz_far_print_activate("SEZAS", &s_far_info, 1,
                          (unsigned char)(s_far_info.max_banks - 1));
    s_far_nbnk = 1;
    s_far_noff = 0;
    s_far_nbnk_max = 1;
    s_mru_idx = -1;
    for (i = 0; i < AS_HASH_SZ; i++) s_sym_head[i] = 0xFFFFU;
    for (i = 0; i < s_sym_cnt; i++) {
        char tn[CZ_SYM_NAME_MAX];
        unsigned char ts = s_sym_u.tpa[i].sec;
        unsigned char tf = s_sym_u.tpa[i].flags;
        unsigned int tv = s_sym_u.tpa[i].val;
        unsigned char u = s_sym_used[i];
        cz_b_strcpy(tn, s_sym_u.tpa[i].name, CZ_SYM_NAME_MAX);
        if (!far_put_new(i, tn, ts, tf, tv, u, sym_hash(tn))) {
            return 0;
        }
    }
    s_far_active = 1;
    for (i = 0; i < AS_CACHE_SZ; i++) s_sym_u.cache[i].idx = 0xFFFFU;
    return 1;
}

static void sym_get(int idx, unsigned char *sec, unsigned char *flg,
                    unsigned int *val)
{
    if (!s_far_active) {
        if (sec) *sec = s_sym_u.tpa[idx].sec;
        if (flg) *flg = s_sym_u.tpa[idx].flags;
        if (val) *val = s_sym_u.tpa[idx].val;
        return;
    }
    if (s_mru_idx == idx) {
        if (sec) *sec = s_mru_sec;
        if (flg) *flg = s_mru_flg;
        if (val) *val = s_mru_val;
        return;
    }
    {
        unsigned char raw[8];
        far_desc_read((unsigned int)idx, raw);
        s_mru_idx = idx;
        s_mru_val = (unsigned int)raw[0] | ((unsigned int)raw[1] << 8);
        s_mru_sec = (unsigned char)(raw[7] & 0x07U);
        s_mru_flg = (unsigned char)((raw[7] >> 3) & 0x03U);
        if (sec) *sec = s_mru_sec;
        if (flg) *flg = s_mru_flg;
        if (val) *val = s_mru_val;
    }
}

static void sym_set(int idx, unsigned char sec, unsigned char flg,
                    unsigned int val)
{
    if (!s_far_active) {
        s_sym_u.tpa[idx].sec = sec;
        s_sym_u.tpa[idx].flags = flg;
        s_sym_u.tpa[idx].val = val;
        return;
    }
    {
        unsigned char raw[8];
        far_desc_read((unsigned int)idx, raw);
        raw[0] = (unsigned char)(val & 0xFFU);
        raw[1] = (unsigned char)((val >> 8) & 0xFFU);
        raw[7] = (unsigned char)((raw[7] & 0x20U) | (sec & 0x07U) |
                                 ((flg & 0x03U) << 3));
        far_desc_write((unsigned int)idx, raw);
        far_cache_sync_idx((unsigned int)idx, sec, flg, val);
    }
}

static void sym_set_def(int idx, unsigned char sec, unsigned int val)
{
    unsigned char flg = CZ_SYM_LOCAL;
    sym_get(idx, 0, &flg, 0);
    sym_set(idx, sec, flg, val);
}

static void sym_set_flags(int idx, unsigned char flg)
{
    unsigned char sec = CZ_SEC_UNDEF;
    unsigned int val = 0;
    sym_get(idx, &sec, 0, &val);
    sym_set(idx, sec, flg, val);
}

static void sym_mark_used(int idx)
{
    if (!s_far_active) {
        s_sym_used[idx] = 1;
        return;
    }
    {
        unsigned char raw[8];
        far_desc_read((unsigned int)idx, raw);
        raw[7] |= 0x20U;
        far_desc_write((unsigned int)idx, raw);
    }
}

static unsigned char sym_is_used(unsigned int idx)
{
    if (!s_far_active) return s_sym_used[idx];
    {
        unsigned char raw[8];
        far_desc_read(idx, raw);
        return (unsigned char)((raw[7] & 0x20U) ? 1 : 0);
    }
}

static void sym_set_remap(unsigned int idx, unsigned int rval)
{
    if (!s_far_active) {
        s_sym_next[idx] = rval;
        return;
    }
    {
        unsigned char raw[8];
        far_desc_read(idx, raw);
        raw[2] = (unsigned char)(rval & 0xFFU);
        raw[3] = (unsigned char)((rval >> 8) & 0xFFU);
        far_desc_write(idx, raw);
    }
}

static unsigned int sym_get_remap(unsigned int idx)
{
    if (!s_far_active) return s_sym_next[idx];
    {
        unsigned char raw[8];
        far_desc_read(idx, raw);
        return (unsigned int)raw[2] | ((unsigned int)raw[3] << 8);
    }
}

static void sym_get_name(unsigned int idx, char *out, unsigned int maxn)
{
    if (!s_far_active) {
        cz_b_strcpy(out, s_sym_u.tpa[idx].name, maxn);
        return;
    }
    {
        unsigned char raw[8];
        unsigned char bnk, nlen;
        unsigned int off, k;
        far_desc_read(idx, raw);
        off = (unsigned int)raw[4] | ((unsigned int)raw[5] << 8);
        bnk = (unsigned char)(raw[6] & 0x0FU);
        nlen = 0;
        cz_far_read(&s_far_info, bnk, off, &nlen, 1);
        if (nlen >= AS_SYM_NAME_MAX) nlen = AS_SYM_NAME_MAX - 1;
        if (nlen > 0) cz_far_read(&s_far_info, bnk, off + 1U, s_far_nb, nlen);
        for (k = 0; k < nlen && k + 1 < maxn; k++) out[k] = (char)s_far_nb[k];
        out[k] = 0;
    }
}

static int sym_find(const char *name)
{
    unsigned int h = sym_hash(name);
    unsigned int i;
    char c0 = name[0];

    if (!s_far_active) {
        i = s_sym_head[h];
        while (i != 0xFFFFU) {
            if (s_sym_u.tpa[i].name[0] == c0 &&
                cz_b_strcmp(s_sym_u.tpa[i].name, name) == 0) return (int)i;
            i = s_sym_next[i];
        }
        return -1;
    }
    {
        FarCacheSlot *cs = &s_sym_u.cache[h & (AS_CACHE_SZ - 1U)];
        unsigned int nlen = cz_b_strlen(name);
        unsigned char tag = far_tag4(name, nlen);
        if (cs->idx != 0xFFFFU && cs->name[0] == c0 &&
            cz_b_strcmp(cs->name, name) == 0) {
            s_mru_idx = (int)cs->idx;
            s_mru_sec = cs->sec;
            s_mru_flg = cs->flags;
            s_mru_val = cs->val;
            return (int)cs->idx;
        }
        i = s_sym_head[h];
        while (i != 0xFFFFU) {
            unsigned char raw[8];
            far_desc_read(i, raw);
            if (((raw[6] >> 4) & 0x0FU) == tag) {
                unsigned char bnk = (unsigned char)(raw[6] & 0x0FU);
                unsigned int off =
                    (unsigned int)raw[4] | ((unsigned int)raw[5] << 8);
                unsigned int rlen = nlen + 1U;
                if (off + rlen <= CZ_FAR_BANK_SZ &&
                    cz_far_read(&s_far_info, bnk, off, s_far_nb, rlen) &&
                    s_far_nb[0] == (unsigned char)nlen) {
                    unsigned int k = 0;
                    while (k < nlen &&
                           s_far_nb[1 + k] == (unsigned char)name[k]) {
                        k++;
                    }
                    if (k == nlen) {
                        unsigned int v =
                            (unsigned int)raw[0] | ((unsigned int)raw[1] << 8);
                        unsigned char sc = (unsigned char)(raw[7] & 0x07U);
                        unsigned char fl =
                            (unsigned char)((raw[7] >> 3) & 0x03U);
                        far_cache_put(h, i, name, sc, fl, v);
                        return (int)i;
                    }
                }
            }
            i = (unsigned int)raw[2] | ((unsigned int)raw[3] << 8);
        }
        return -1;
    }
}

static int sym_add(const char *name)
{
    int idx = sym_find(name);
    unsigned int h, nlen;
    if (idx >= 0) return idx;
    nlen = cz_b_strlen(name);

    if (!s_far_active &&
        (s_sym_cnt >= AS_TPA_SYMS || nlen >= CZ_SYM_NAME_MAX)) {
        if (s_mem_policy == CZ_MEM_TPA) {
            as_err("sym table full (-MTPA)");
            return 0;
        }
        if (!far_activate()) return 0;
    }

    if (!s_far_active) {
        idx = (int)s_sym_cnt++;
        cz_b_strcpy(s_sym_u.tpa[idx].name, name, CZ_SYM_NAME_MAX);
        s_sym_u.tpa[idx].sec = CZ_SEC_UNDEF;
        s_sym_u.tpa[idx].flags = CZ_SYM_LOCAL;
        s_sym_u.tpa[idx].val = 0;
        s_sym_used[idx] = 0;
        h = sym_hash(name);
        s_sym_next[idx] = s_sym_head[h];
        s_sym_head[h] = (unsigned int)idx;
        return idx;
    }

    if (s_sym_cnt >= AS_FAR_MAX_SYMS) {
        as_err("far sym table full");
        return 0;
    }
    idx = (int)s_sym_cnt++;
    h = sym_hash(name);
    if (!far_put_new((unsigned int)idx, name, CZ_SEC_UNDEF, CZ_SYM_LOCAL, 0,
                     0, h)) {
        return 0;
    }
    far_cache_put(h, (unsigned int)idx, name, CZ_SEC_UNDEF, CZ_SYM_LOCAL, 0);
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
    if (kind == 1) s_llbl_u.llbl_val[id] = val;
    else if (kind == 2) s_lhi_val[id] = val;
    else if (kind == 3) s_lcj_val[id] = val;
    else if (kind == 4) s_slbl_val[id] = val;
}

static int clbl_get(int kind, unsigned int id, unsigned int *out_val,
                    unsigned char *out_sec)
{
    unsigned int v = 0xFFFFU;
    if (kind == 1) { v = s_llbl_u.llbl_val[id]; *out_sec = CZ_SEC_CODE; }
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
        sym_set(s_anc_data, CZ_SEC_DATA, CZ_SYM_LOCAL, 0);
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
        sym_set(idx, CZ_SEC_CODE, CZ_SYM_LOCAL, s_cur_chk_start);
        s_cur_fn_sym = idx;
        return idx;
    }
    if (s_anc_code < 0) {
        s_anc_code = sym_add(".__c0");
        sym_set(s_anc_code, CZ_SEC_CODE, CZ_SYM_LOCAL, 0);
    }
    return s_anc_code;
}

static void sd_far_put_meta(unsigned int idx, unsigned int off,
                            unsigned int pc)
{
    unsigned char m[4];
    m[0] = (unsigned char)(off & 0xFFU);
    m[1] = (unsigned char)((off >> 8) & 0xFFU);
    m[2] = (unsigned char)(pc & 0xFFU);
    m[3] = (unsigned char)((pc >> 8) & 0xFFU);
    cz_far_rw(&s_far_info, 1, AS_SD_FAR_META + idx * 4U, m, 4, 1);
}

static int sd_far_promote(void)
{
    unsigned int i;
    if (s_sd_far) return 1;
    if (s_mem_policy == CZ_MEM_TPA || !s_far_info.safe_ok ||
        s_far_info.max_banks < 2) {
        return 0;
    }
    if (!s_far_active && !far_activate()) return 0;
    if (s_sd_used > 0) {
        cz_far_rw(&s_far_info, 1, AS_SD_FAR_BASE, s_sd_pool, s_sd_used, 1);
    }
    for (i = 0; i < s_sd_cnt; i++) {
        sd_far_put_meta(i, s_sd_off[i], s_sd_pc[i]);
    }
    s_sd_far = 1;
    return 1;
}

static void flush_pending_str(void)
{
    unsigned int i, j;
    if (s_cap_sid < 0) return;
    if (s_pass == 1 && s_cap_ok && s_cap_len > 0) {
        for (i = 0; i < s_sd_cnt; i++) {
            if ((unsigned int)s_sd_len[i] == s_cap_len) {
                unsigned int spc;
                if (s_sd_far) {
                    unsigned char m[4];
                    unsigned int soff;
                    cz_far_rw(&s_far_info, 1, AS_SD_FAR_META + i * 4U,
                              m, 4, 0);
                    soff = (unsigned int)m[0] | ((unsigned int)m[1] << 8);
                    spc = (unsigned int)m[2] | ((unsigned int)m[3] << 8);
                    cz_far_rw(&s_far_info, 1, AS_SD_FAR_BASE + soff,
                              s_far_nb, s_cap_len, 0);
                    for (j = 0; j < s_cap_len; j++) {
                        if (s_far_nb[j] != s_cur_str[j]) break;
                    }
                } else {
                    unsigned char *sp = s_sd_pool + s_sd_off[i];
                    spc = s_sd_pc[i];
                    for (j = 0; j < s_cap_len; j++) {
                        if (sp[j] != s_cur_str[j]) break;
                    }
                }
                if (j == s_cap_len) {
                    s_slbl_val[s_cap_sid] = spc;
                    s_slbl_dup[s_cap_sid >> 3] |=
                        (unsigned char)(1U << (s_cap_sid & 7));
                    s_pc[CZ_SEC_DATA] = s_cap_pc;
                    s_cap_sid = -1;
                    return;
                }
            }
        }
        if (!s_sd_far && (s_sd_cnt >= AS_SD_MAX ||
                          s_sd_used + s_cap_len > AS_SD_POOL)) {
            sd_far_promote();
        }
        if (s_sd_far) {
            if (s_sd_cnt < AS_SD_FAR_MAX &&
                s_sd_used + s_cap_len <= AS_SD_FAR_POOL) {
                cz_far_rw(&s_far_info, 1, AS_SD_FAR_BASE + s_sd_used,
                          s_cur_str, s_cap_len, 1);
                sd_far_put_meta(s_sd_cnt, s_sd_used, s_cap_pc);
                s_sd_len[s_sd_cnt] = (unsigned char)s_cap_len;
                s_sd_used += s_cap_len;
                s_sd_cnt++;
            }
        } else if (s_sd_cnt < AS_SD_MAX &&
                   s_sd_used + s_cap_len <= AS_SD_POOL) {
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
    if (s_pass != 2) {
        if (s_pass == 1 && s_cap_sid >= 0) {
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
    sym_mark_used(sym_idx);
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
    sym_mark_used(sym_idx);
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
        char name[AS_SYM_NAME_MAX];
        unsigned int n = 0, sval = 0;
        unsigned char ssec = 0;
        int idx;
        while (is_alnum_sym(*p)) {
            if (n + 1 < AS_SYM_NAME_MAX) name[n++] = *p;
            p++;
        }
        name[n] = 0;
        *pp = p;
        if (s_pass == 1 && !s_need_val) return;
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
                    unsigned int aval = 0;
                    sym_get(anc, 0, 0, &aval);
                    r->sym = anc;
                    r->sec = csec;
                    r->val = (long)cval - (long)aval;
                }
                return;
            }
        }
        idx = sym_find(name);
        if (idx < 0) {
            if (s_in_equ) s_equ_unres = 1;
            if (s_pass == 2) as_err("undef sym");
            return;
        }
        sym_get(idx, &ssec, 0, &sval);
        if (ssec == CZ_SEC_UNDEF && s_in_equ) s_equ_unres = 1;
        if (ssec == CZ_SEC_ABS) {
            r->val = (long)sval;
        } else if (s_flat_bin) {
            r->val = (long)(sval + s_org);
        } else {
            r->sym = idx;
            r->sec = ssec;
            r->val = 0;
        }
        return;
    }
    *pp = p;
}

static int op_prec(const char *p, unsigned char *op, unsigned char *len)
{
    *len = 1;
    if (*p == '*' || *p == '/' || *p == '%') { *op = (unsigned char)*p; return 5; }
    if (*p == '+' || *p == '-') { *op = (unsigned char)*p; return 4; }
    if (p[0] == '<' && p[1] == '<') { *op = 'L'; *len = 2; return 3; }
    if (p[0] == '>' && p[1] == '>') { *op = 'R'; *len = 2; return 3; }
    if (*p == '&') { *op = '&'; return 2; }
    if (*p == '^') { *op = '^'; return 1; }
    if (*p == '|') { *op = '|'; return 0; }
    return -1;
}

static void eval_binop(const char **pp, ExprVal *l, int min_p)
{
    eval_atom(pp, l);
    for (;;) {
        const char *p = skip_ws(*pp);
        unsigned char op = 0, oplen = 1;
        int pr = op_prec(p, &op, &oplen);
        ExprVal r;
        if (pr < min_p) break;
        p += oplen;
        eval_binop(&p, &r, pr + 1);
        *pp = p;
        if (op == '+') {
            l->val += r.val;
            if (l->sym < 0 && r.sym >= 0) { l->sym = r.sym; l->sec = r.sec; }
        } else if (op == '-') {
            if (l->sym >= 0 && r.sym >= 0 && l->sec == r.sec &&
                l->sec != CZ_SEC_UNDEF) {
                unsigned int lv = 0, rv = 0;
                sym_get(l->sym, 0, 0, &lv);
                sym_get(r.sym, 0, 0, &rv);
                l->val = (long)lv - (long)rv + (l->val - r.val);
                l->sym = -1;
                l->sec = CZ_SEC_ABS;
            } else {
                l->val -= r.val;
            }
        } else if (op == '*') l->val *= r.val;
        else if (op == '/' && r.val != 0) l->val /= r.val;
        else if (op == '%' && r.val != 0) l->val %= r.val;
        else if (op == 'L') {
            l->val = (long)((unsigned int)l->val << (unsigned int)r.val);
        } else if (op == 'R') {
            l->val = (long)((unsigned int)l->val >> (unsigned int)r.val);
        } else if (op == '&') l->val &= r.val;
        else if (op == '^') l->val ^= r.val;
        else if (op == '|') l->val |= r.val;
    }
}

static void eval_expr(const char **pp, ExprVal *l)
{
    eval_binop(pp, l, 0);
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
    int r;

    o->kind = OP_NONE; o->reg = 0; o->pfx = 0; o->disp = 0;
    o->ev.val = 0; o->ev.sym = -1; o->ev.sec = CZ_SEC_ABS;
    trim_copy(s_op_buf, raw, sizeof(s_op_buf));
    if (!s_op_buf[0]) return;

    if (s_op_buf[0] == '(') {
        unsigned int n = cz_b_strlen(s_op_buf);
        int depth = 0, wraps = 1, in_q = 0;
        unsigned int k;
        if (n >= 2 && s_op_buf[n - 1] == ')') {
            for (k = 0; k < n - 1; k++) {
                if (s_op_buf[k] == '\'' || s_op_buf[k] == '"') {
                    if (!in_q) in_q = s_op_buf[k];
                    else if (in_q == s_op_buf[k]) in_q = 0;
                } else if (!in_q) {
                    if (s_op_buf[k] == '(') depth++;
                    else if (s_op_buf[k] == ')') {
                        depth--;
                        if (depth == 0) { wraps = 0; break; }
                    }
                }
            }
        } else {
            wraps = 0;
        }
        if (wraps) {
            const char *p;
            s_op_buf[n - 1] = 0;
            trim_copy(s_op_in, s_op_buf + 1, sizeof(s_op_in));
            if (cz_b_stricmp(s_op_in, "HL") == 0) {
                o->kind = OP_INDHL; o->reg = 6; return;
            }
            if (cz_b_stricmp(s_op_in, "BC") == 0) {
                o->kind = OP_INDBC; return;
            }
            if (cz_b_stricmp(s_op_in, "DE") == 0) {
                o->kind = OP_INDDE; return;
            }
            if (cz_b_stricmp(s_op_in, "SP") == 0) {
                o->kind = OP_INDSP; return;
            }
            if (cz_b_stricmp(s_op_in, "C") == 0) {
                o->kind = OP_INDC; return;
            }
            if (cz_b_stricmp(s_op_in, "IX") == 0 ||
                cz_b_stricmp(s_op_in, "IY") == 0) {
                o->kind = OP_INDIX; o->reg = 6;
                o->pfx = (cz_b_toupper(s_op_in[1]) == 'X') ? 0xDD : 0xFD;
                o->disp = 0;
                return;
            }
            if ((cz_b_toupper(s_op_in[0]) == 'I') &&
                (cz_b_toupper(s_op_in[1]) == 'X' ||
                 cz_b_toupper(s_op_in[1]) == 'Y')) {
                const char *q = skip_ws(s_op_in + 2);
                if (*q == '+' || *q == '-') {
                    ExprVal d;
                    eval_expr(&q, &d);
                    o->kind = OP_INDIX; o->reg = 6;
                    o->pfx = (cz_b_toupper(s_op_in[1]) == 'X') ? 0xDD : 0xFD;
                    o->disp = (signed char)d.val;
                    return;
                }
            }
            p = s_op_in;
            o->kind = OP_MEM;
            eval_expr(&p, &o->ev);
            return;
        }
    }

    if (cz_b_stricmp(s_op_buf, "AF'") == 0) { o->kind = OP_AFP; return; }
    if (prefer_cc) {
        r = parse_cc_name(s_op_buf);
        if (r >= 0) { o->kind = OP_CC; o->reg = (unsigned char)r; return; }
    }
    r = parse_reg16_name(s_op_buf);
    if (r >= 0) {
        o->kind = OP_REG16; o->reg = (unsigned char)r;
        if (r == 5) o->pfx = 0xDD;
        else if (r == 6) o->pfx = 0xFD;
        return;
    }
    r = parse_reg8_name(s_op_buf);
    if (r >= 0) { o->kind = OP_REG8; o->reg = (unsigned char)r; return; }
    if (cz_b_stricmp(s_op_buf, "I") == 0) {
        o->kind = OP_IR; o->reg = 0; return;
    }
    if (cz_b_stricmp(s_op_buf, "R") == 0) {
        o->kind = OP_IR; o->reg = 1; return;
    }

    {
        const char *p = s_op_buf;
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
            unsigned char ssec = 0;
            unsigned int sval = 0;
            sym_get(ev->sym, &ssec, 0, &sval);
            if (ssec != s_cur_sec) {
                as_err("JR cross-sec");
            }
            target = (long)sval + ev->val;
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
        if (na + 1 < AS_OP_LEN) a[na++] = *p;
        p++;
    }
    a[na] = 0;
    while (*p) {
        if (nb + 1 < AS_OP_LEN) b[nb++] = *p;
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
    /* z88dk-z80asm synthetic LD (DE),r / LD r,(DE) / LD (DE),n via EX DE,HL */
    {
        static const unsigned char de_sw[8] = { 0, 1, 4, 5, 2, 3, 6, 7 };
        if (d->kind == OP_INDDE && s->kind == OP_REG8) {
            emit_b(0xEB); emit_b((unsigned char)(0x70 | de_sw[s->reg]));
            emit_b(0xEB);
            return;
        }
        if (d->kind == OP_INDDE && s->kind == OP_IMM) {
            emit_b(0xEB); emit_b(0x36);
            emit_b((unsigned char)(s->ev.val & 0xFF));
            emit_b(0xEB);
            return;
        }
        if (d->kind == OP_REG8 && s->kind == OP_INDDE) {
            emit_b(0xEB);
            emit_b((unsigned char)(0x46 | (de_sw[d->reg] << 3)));
            emit_b(0xEB);
            return;
        }
    }
    /* z88dk-z80asm synthetic 16-bit LD rr,rr' (BC/DE/HL) */
    if (d->kind == OP_REG16 && s->kind == OP_REG16 &&
        !d->pfx && !s->pfx && d->reg <= 2 && s->reg <= 2) {
        unsigned char dh = (unsigned char)(d->reg * 2);
        unsigned char sh = (unsigned char)(s->reg * 2);
        emit_b((unsigned char)(0x40 | (dh << 3) | sh));
        emit_b((unsigned char)(0x40 | ((dh + 1) << 3) | (sh + 1)));
        return;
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
    Operand a, b;
    char c0 = cz_b_toupper(mnem[0]);

    /* 0-operand table: only scan when operand string is empty */
    if (!ops[0]) {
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
            "OTIR", "LDDR", "CPDR", "INDR", "OTDR", "RRD", "RLD",
            "OTIM", "OTDM", "OTIMR", "OTDMR", "SLP", 0
        };
        static const unsigned char ed0c[] = {
            0x44, 0x45, 0x4D, 0xA0, 0xA1, 0xA2, 0xA3,
            0xA8, 0xA9, 0xAA, 0xAB, 0xB0, 0xB1, 0xB2,
            0xB3, 0xB8, 0xB9, 0xBA, 0xBB, 0x67, 0x6F,
            0x83, 0x8B, 0x93, 0x9B, 0x76
        };
        unsigned int i;
        if (c0 == 'R' && cz_b_stricmp(mnem, "RET") == 0) {
            emit_b(0xC9); return;
        }
        for (i = 0; z0n[i]; i++) {
            if (z0n[i][0] == c0 && cz_b_stricmp(mnem, z0n[i]) == 0) {
                emit_b(z0c[i]); return;
            }
        }
        for (i = 0; ed0n[i]; i++) {
            if (ed0n[i][0] == c0 && cz_b_stricmp(mnem, ed0n[i]) == 0) {
                if (i >= 21) s_obj_flags |= CZ_FLG_Z180;
                emit_b(0xED); emit_b(ed0c[i]); return;
            }
        }
    }

    split_ops(ops, s_op_a, s_op_b);

    if (c0 == 'L' && cz_b_toupper(mnem[1]) == 'D' && mnem[2] == 0) {
        parse_operand(s_op_a, 0, &a); parse_operand(s_op_b, 0, &b);
        assemble_ld(&a, &b);
        return;
    }
    if (cz_b_stricmp(mnem, "PUSH") == 0 || cz_b_stricmp(mnem, "POP") == 0) {
        int is_push = (cz_b_toupper(mnem[1]) == 'U');
        parse_operand(s_op_a, 0, &a);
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
        parse_operand(s_op_a, 0, &a); parse_operand(s_op_b, 0, &b);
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
        parse_operand(s_op_a, 0, &a);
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
        parse_operand(s_op_a, 0, &a); parse_operand(s_op_b, 0, &b);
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
        parse_operand(s_op_b[0] ? s_op_b : s_op_a, 0, &a);
        emit_alu8(g, &a);
        return;
    }
    if (cz_b_stricmp(mnem, "JP") == 0) {
        if (s_op_b[0]) {
            parse_operand(s_op_a, 1, &a); parse_operand(s_op_b, 0, &b);
            emit_b((unsigned char)(0xC2 | (a.reg << 3)));
            emit_w_expr(&b.ev);
            return;
        }
        parse_operand(s_op_a, 0, &a);
        if (a.kind == OP_INDHL) { emit_b(0xE9); return; }
        if (a.kind == OP_INDIX && a.disp == 0) {
            emit_b(a.pfx); emit_b(0xE9); return;
        }
        emit_b(0xC3); emit_w_expr(&a.ev); return;
    }
    if (cz_b_stricmp(mnem, "JR") == 0) {
        if (s_op_b[0]) {
            parse_operand(s_op_a, 1, &a); parse_operand(s_op_b, 0, &b);
            emit_b((unsigned char)(0x20 | (a.reg << 3)));
            emit_jr_target(&b.ev);
            return;
        }
        parse_operand(s_op_a, 0, &a);
        emit_b(0x18); emit_jr_target(&a.ev); return;
    }
    if (cz_b_stricmp(mnem, "DJNZ") == 0) {
        parse_operand(s_op_a, 0, &a);
        emit_b(0x10); emit_jr_target(&a.ev); return;
    }
    if (cz_b_stricmp(mnem, "CALL") == 0) {
        if (s_op_b[0]) {
            parse_operand(s_op_a, 1, &a); parse_operand(s_op_b, 0, &b);
            emit_b((unsigned char)(0xC4 | (a.reg << 3)));
            emit_w_expr(&b.ev);
            return;
        }
        parse_operand(s_op_a, 0, &a);
        emit_b(0xCD); emit_w_expr(&a.ev); return;
    }
    if (cz_b_stricmp(mnem, "RET") == 0) {
        if (!s_op_a[0]) { emit_b(0xC9); return; }
        parse_operand(s_op_a, 1, &a);
        emit_b((unsigned char)(0xC0 | (a.reg << 3))); return;
    }
    if (cz_b_stricmp(mnem, "RST") == 0) {
        parse_operand(s_op_a, 0, &a);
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
                parse_operand(s_op_a, 0, &a);
                emit_cb_op((unsigned char)(i << 3), &a);
                return;
            }
        }
    }
    if (cz_b_stricmp(mnem, "BIT") == 0 || cz_b_stricmp(mnem, "RES") == 0 ||
        cz_b_stricmp(mnem, "SET") == 0) {
        unsigned char base = (cz_b_toupper(mnem[0]) == 'B') ? 0x40 :
                             ((cz_b_toupper(mnem[0]) == 'R') ? 0x80 : 0xC0);
        parse_operand(s_op_a, 0, &a); parse_operand(s_op_b, 0, &b);
        emit_cb_op((unsigned char)(base | ((a.ev.val & 7) << 3)), &b);
        return;
    }
    if (cz_b_stricmp(mnem, "IN") == 0) {
        parse_operand(s_op_a, 0, &a); parse_operand(s_op_b, 0, &b);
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
        parse_operand(s_op_a, 0, &a); parse_operand(s_op_b, 0, &b);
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
        parse_operand(s_op_a, 0, &a);
        emit_b(0xED);
        emit_b(a.ev.val == 0 ? 0x46 : (a.ev.val == 1 ? 0x56 : 0x5E));
        return;
    }
    if (cz_b_stricmp(mnem, "MLT") == 0) {
        parse_operand(s_op_a, 0, &a);
        s_obj_flags |= CZ_FLG_Z180;
        emit_b(0xED); emit_b((unsigned char)(0x4C | (a.reg << 4)));
        return;
    }
    if (cz_b_stricmp(mnem, "TST") == 0) {
        parse_operand(s_op_a, 0, &a);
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
        parse_operand(s_op_a, 0, &a);
        s_obj_flags |= CZ_FLG_Z180;
        emit_b(0xED); emit_b(0x74);
        emit_b((unsigned char)(a.ev.val & 0xFF));
        return;
    }
    if (cz_b_stricmp(mnem, "IN0") == 0) {
        parse_operand(s_op_a, 0, &a); parse_operand(s_op_b, 0, &b);
        s_obj_flags |= CZ_FLG_Z180;
        if (a.kind == OP_REG8 && b.kind == OP_MEM) {
            emit_b(0xED); emit_b((unsigned char)(a.reg << 3));
            emit_b((unsigned char)(b.ev.val & 0xFF));
            return;
        }
        as_err("bad IN0"); return;
    }
    if (cz_b_stricmp(mnem, "OUT0") == 0) {
        parse_operand(s_op_a, 0, &a); parse_operand(s_op_b, 0, &b);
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
                if (*p == '\\' && (p[1] == '"' || p[1] == '\\')) p++;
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

static int cond_active(void)
{
    if (s_if_sp == 0) return 1;
    return s_if_act[s_if_sp - 1] != 0;
}

static int handle_cond(const char *tok, const char *p)
{
    int is_ifdef = (cz_b_stricmp(tok, "IFDEF") == 0);
    int is_ifndef = (cz_b_stricmp(tok, "IFNDEF") == 0);
    if (is_ifdef || is_ifndef) {
        unsigned char par = (unsigned char)cond_active();
        unsigned char taken = 0;
        if (s_if_sp >= AS_IF_MAX) {
            as_err("IFDEF nesting");
            return 1;
        }
        if (par) {
            if (s_pass != 1 && s_if_seq < (unsigned int)(AS_IF_HIST_SZ * 8)) {
                taken = (unsigned char)
                    ((s_if_hist[s_if_seq >> 3] >> (s_if_seq & 7U)) & 1U);
            } else {
                char sym[AS_SYM_NAME_MAX];
                unsigned int n = 0;
                int defd;
                while (is_alnum_sym(*p)) {
                    if (n + 1 < AS_SYM_NAME_MAX) sym[n++] = *p;
                    p++;
                }
                sym[n] = 0;
                defd = (sym_find(sym) >= 0) ? 1 : 0;
                taken = (unsigned char)(is_ifdef ? defd : !defd);
                if (s_pass == 1 &&
                    s_if_seq < (unsigned int)(AS_IF_HIST_SZ * 8)) {
                    if (taken) {
                        s_if_hist[s_if_seq >> 3] |=
                            (unsigned char)(1U << (s_if_seq & 7U));
                    } else {
                        s_if_hist[s_if_seq >> 3] &=
                            (unsigned char)~(1U << (s_if_seq & 7U));
                    }
                }
            }
            s_if_seq++;
        }
        s_if_par[s_if_sp] = par;
        s_if_act[s_if_sp] = (unsigned char)(par && taken);
        s_if_else[s_if_sp] = 0;
        s_if_sp++;
        return 1;
    }
    if (cz_b_stricmp(tok, "ELSE") == 0) {
        if (s_if_sp == 0 || s_if_else[s_if_sp - 1]) {
            as_err("unexpected ELSE");
            return 1;
        }
        s_if_else[s_if_sp - 1] = 1;
        if (s_if_par[s_if_sp - 1]) {
            s_if_act[s_if_sp - 1] = (unsigned char)(!s_if_act[s_if_sp - 1]);
        }
        return 1;
    }
    if (cz_b_stricmp(tok, "ENDIF") == 0) {
        if (s_if_sp == 0) {
            as_err("unexpected ENDIF");
            return 1;
        }
        s_if_sp--;
        return 1;
    }
    return 0;
}

static void cat_path(char *dst, const char *a, const char *b,
                     unsigned int maxn)
{
    unsigned int na;
    cz_b_strcpy(dst, a, maxn);
    na = cz_b_strlen(dst);
    if (na < maxn) cz_b_strcpy(dst + na, b, maxn - na);
}

#ifdef __CPM__
static int rel_matches(const char *rhs, const char *inc_p)
{
    unsigned int lr, li;
    if (cz_b_stricmp(rhs, inc_p) == 0) return 1;
    lr = cz_b_strlen(rhs);
    li = cz_b_strlen(inc_p);
    if (lr > li && rhs[lr - li - 1] == '/' &&
        cz_b_stricmp(rhs + lr - li, inc_p) == 0) {
        return 1;
    }
    return 0;
}

static int lookup_files_git(const char *inc_p, char *out_cpm,
                            unsigned int maxn)
{
    CzFile gf;
    char gpath[32];
    unsigned int n = 0;
    int c;

    cat_path(gpath, s_base_dir, "FILES.GIT", sizeof(gpath));
    if (!czf_open_r(&gf, gpath)) {
        if (!s_base_dir[0] || !czf_open_r(&gf, "FILES.GIT")) return 0;
    }
    for (;;) {
        c = czf_getc(&gf);
        if (c == '\r') continue;
        if (c == '\n' || c == 0x1A || c < 0) {
            s_op_buf[n] = 0;
            if (n > 2 && s_op_buf[0] != ';' && s_op_buf[0] != '[') {
                char *eq = s_op_buf;
                while (*eq && *eq != '=') eq++;
                if (*eq == '=') {
                    *eq = 0;
                    if (rel_matches(eq + 1, inc_p)) {
                        cz_b_strcpy(out_cpm, s_op_buf, maxn);
                        czf_close(&gf, 0);
                        return 1;
                    }
                }
            }
            n = 0;
            if (c == 0x1A || c < 0) break;
        } else if (n + 1 < sizeof(s_op_buf)) {
            s_op_buf[n++] = (char)c;
        }
    }
    czf_close(&gf, 0);
    return 0;
}

static const char *cpm_hal_alias(const char *base)
{
    if (cz_b_stricmp(base, "hal_cpm_memory.asm") == 0) return "HAL_MEM.ASM";
    if (cz_b_stricmp(base, "hal_cpm_storage.asm") == 0) return "HAL_STOR.ASM";
    if (cz_b_stricmp(base, "hal_cpm_console.asm") == 0) return "HAL_CON.ASM";
    if (cz_b_stricmp(base, "cpnet_crypto.inc") == 0) return "CPNET_CR.INC";
    return 0;
}

static const char *plg_ver_fallback(const char *b)
{
    unsigned int n = cz_b_strlen(b);
    if (n <= 4 || cz_b_stricmp(b + n - 4, ".inc") != 0) return 0;
    if (n > 8 && cz_b_stricmp(b + n - 8, "_raw.inc") == 0) return "PLGVR.INC";
    if (b[3] == '_' && (b[0] == 'v' || b[0] == 'V')) return "PLGVER.INC";
    if (b[4] == '_' && (b[0] == 'd' || b[0] == 'D')) return "PLGDAT.INC";
    return 0;
}
#endif

static void push_include(const char *arg)
{
    char inc_p[96], cand[128], base[32];
    const char *p = skip_ws(arg);
    unsigned int n = 0;
    char q = 0;
    int ok = 0;

    if (s_inc_sp + 1 >= AS_INC_MAX) {
        as_err("INCLUDE depth");
        return;
    }
    if (*p == '"' || *p == '\'') q = *p++;
    while (*p) {
        if (q) {
            if (*p == q) break;
        } else if (*p == ' ' || *p == '\t') {
            break;
        }
        if (n + 1 < sizeof(inc_p)) inc_p[n++] = *p;
        p++;
    }
    inc_p[n] = 0;
    if (!inc_p[0]) {
        as_err("bad INCLUDE");
        return;
    }

#ifdef __CPM__
    {
        char mapped[24];
        const char *alias;
        cz_b_basename(inc_p, base, sizeof(base));
        if (lookup_files_git(inc_p, mapped, sizeof(mapped)) ||
            lookup_files_git(base, mapped, sizeof(mapped))) {
            cat_path(cand, s_base_dir, mapped, sizeof(cand));
            ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
        }
        if (!ok) {
            alias = cpm_hal_alias(base);
            if (alias) {
                cat_path(cand, s_base_dir, alias, sizeof(cand));
                ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
            }
        }
        if (!ok) {
            cat_path(cand, s_base_dir, base, sizeof(cand));
            ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
        }
        if (!ok && s_inc_dir && s_inc_dir[0]) {
            cat_path(cand, s_inc_dir, base, sizeof(cand));
            ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
        }
        if (!ok && cz_b_stricmp(base, "se_version.inc") == 0) {
            cat_path(cand, s_base_dir, "SE_VER.INC", sizeof(cand));
            ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
        }
        if (!ok) {
            alias = plg_ver_fallback(base);
            if (alias) {
                cat_path(cand, s_base_dir, alias, sizeof(cand));
                ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
            }
        }
    }
#else
    if (!ok && s_inc_dir && s_inc_dir[0]) {
        char tmp[128];
        cat_path(tmp, s_inc_dir, "/", sizeof(tmp));
        cat_path(cand, tmp, inc_p, sizeof(cand));
        ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
    }
    if (!ok && s_base_dir[0]) {
        cat_path(cand, s_base_dir, inc_p, sizeof(cand));
        ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
    }
    if (!ok) {
        ok = czf_open_r(inc_slot(s_inc_sp + 1), inc_p);
    }
    if (!ok) {
        cz_b_basename(inc_p, base, sizeof(base));
        if (cz_b_stricmp(base, "se_version.inc") == 0) {
            cat_path(cand, s_base_dir, "SE_VER.INC", sizeof(cand));
            ok = czf_open_r(inc_slot(s_inc_sp + 1), cand);
        }
    }
#endif
    if (!ok) {
        cz_con_puts("SEZAS: cannot INCLUDE ");
        cz_con_puts(inc_p);
        cz_con_putc('\n');
        s_err_cnt++;
        return;
    }
    s_inc_ln[s_inc_sp] = s_line_no;
    s_inc_sp++;
    s_line_no = 0;
    if (s_flat_bin) cz_con_putc('.');
}

static void process_line(char *line)
{
    char *p;
    char tok[32];
    char c0;
    unsigned int n;
    int in_str = 0;

    /* Strip comments outside quotes (preserve EX AF,AF' and \" escapes) */
    for (p = line; *p; p++) {
        if (in_str && *p == '\\' && p[1]) {
            p++;
        } else if (*p == '"' || *p == '\'') {
            if (!in_str) {
                if (!(*p == '\'' && p >= line + 2 &&
                      cz_b_toupper(p[-2]) == 'A' &&
                      cz_b_toupper(p[-1]) == 'F')) {
                    in_str = *p;
                }
            } else if (in_str == *p) {
                in_str = 0;
            }
        } else if (!in_str && *p == ';') {
            *p = 0;
            break;
        }
    }

    p = (char *)skip_ws(line);
    if (!*p) return;

    /* Handle conditional directives before skipping inactive branches */
    c0 = cz_b_toupper(*p);
    if (c0 == 'I' || c0 == 'E') {
        char *q = p;
        n = 0;
        while (*q && *q != ' ' && *q != '\t') {
            if (n + 1 < sizeof(tok)) tok[n++] = *q;
            q++;
        }
        tok[n] = 0;
        if (handle_cond(tok, skip_ws(q))) return;
    }
    if (!cond_active()) return;

    /* Check label: or LABEL EQU expr */
    {
        char *q = p;
        while (is_alnum_sym(*q)) q++;
        if (*q == ':') {
            char lname[AS_SYM_NAME_MAX];
            unsigned int ln = (unsigned int)(q - p), cid = 0;
            int idx, ck;
            if (ln >= AS_SYM_NAME_MAX) ln = AS_SYM_NAME_MAX - 1;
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
                    sym_set_def(idx, s_cur_sec, s_pc[s_cur_sec]);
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
                        if (idx >= 0) {
                            unsigned char ssec = 0;
                            unsigned int sval = 0;
                            sym_get(idx, &ssec, 0, &sval);
                            if (ssec == CZ_SEC_CODE &&
                                sval == s_cur_chk_start) {
                                s_cur_fn_sym = idx;
                            }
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
                char lname[AS_SYM_NAME_MAX];
                unsigned int ln = (unsigned int)(q - p);
                const char *ep = r + 3;
                ExprVal ev;
                int idx;
                s_in_equ = 1;
                s_equ_unres = 0;
                s_need_val = 1;
                eval_expr(&ep, &ev);
                s_need_val = 0;
                s_in_equ = 0;
                if (ln >= AS_SYM_NAME_MAX) ln = AS_SYM_NAME_MAX - 1;
                for (n = 0; n < ln; n++) lname[n] = p[n];
                lname[ln] = 0;
                idx = sym_add(lname);
                if (s_pass == 1 && s_equ_unres) {
                    if (s_dequ_cnt < AS_DEQU_MAX) {
                        s_llbl_u.dequ.idx[s_dequ_cnt] = idx;
                        trim_copy(s_llbl_u.dequ.expr[s_dequ_cnt], r + 3,
                                  AS_DEQU_LEN);
                        s_dequ_cnt++;
                    } else {
                        s_equ_ovf = 1;
                    }
                } else {
                    sym_set_def(idx, CZ_SEC_ABS,
                                (unsigned int)(ev.val & 0xFFFF));
                }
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
    c0 = cz_b_toupper(tok[0]);

    if (c0 == 'D' &&
        (cz_b_stricmp(tok, "DB") == 0 || cz_b_stricmp(tok, "DEFB") == 0)) {
        parse_db_list(p);
        return;
    }
    if (c0 == 'D' &&
        (cz_b_stricmp(tok, "DW") == 0 || cz_b_stricmp(tok, "DEFW") == 0)) {
        flush_pending_str();
        s_skip_dup = 0;
        parse_dw_list(p);
        return;
    }
    if (c0 == 'D' &&
        (cz_b_stricmp(tok, "DS") == 0 || cz_b_stricmp(tok, "DEFS") == 0)) {
        const char *ep = p;
        ExprVal cnt, fev;
        unsigned char fill = 0;
        unsigned int k;
        flush_pending_str();
        s_skip_dup = 0;
        s_need_val = 1;
        eval_expr(&ep, &cnt);
        ep = skip_ws(ep);
        if (*ep == ',') {
            ep++;
            eval_expr(&ep, &fev);
            fill = (unsigned char)(fev.val & 0xFF);
        }
        s_need_val = 0;
        if (s_cur_sec == CZ_SEC_BSS) {
            s_pc[CZ_SEC_BSS] += (unsigned int)cnt.val;
        } else {
            for (k = 0; k < (unsigned int)cnt.val; k++) emit_b(fill);
        }
        return;
    }
    if ((c0 == '.' || c0 == 'S') &&
        (cz_b_stricmp(tok, ".SECTION") == 0 ||
         cz_b_stricmp(tok, "SECTION") == 0)) {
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
    if (c0 == '.' && cz_b_stricmp(tok, ".DBGF") == 0) {
        if (s_pass == 2) {
            char fn[32];
            unsigned int flen, k;
            trim_copy(fn, p, sizeof(fn));
            flen = cz_b_strlen(fn);
            if (s_dbg_len + 2 + flen <= AS_MAX_DBG) {
                s_aux_u.dbg_buf[s_dbg_len++] = 0x01;
                s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)flen;
                for (k = 0; k < flen; k++) {
                    s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)fn[k];
                }
            }
        }
        return;
    }
    if (c0 == '.' && cz_b_stricmp(tok, ".DBGL") == 0) {
        if (s_pass == 2 && s_dbg_len + 5 <= AS_MAX_DBG) {
            unsigned int ln = 0, pc = s_pc[CZ_SEC_CODE];
            while (*p >= '0' && *p <= '9') {
                ln = ln * 10 + (unsigned int)(*p++ - '0');
            }
            s_aux_u.dbg_buf[s_dbg_len++] = 0x02;
            s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)(pc & 0xFF);
            s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)((pc >> 8) & 0xFF);
            s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)(ln & 0xFF);
            s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)((ln >> 8) & 0xFF);
        }
        return;
    }
    if (c0 == '.' && cz_b_stricmp(tok, ".DBGV") == 0) {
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
                s_aux_u.dbg_buf[s_dbg_len++] = 0x03;
                s_aux_u.dbg_buf[s_dbg_len++] =
                    (unsigned char)(s_dbg_fn_pc & 0xFF);
                s_aux_u.dbg_buf[s_dbg_len++] =
                    (unsigned char)((s_dbg_fn_pc >> 8) & 0xFF);
                s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)ty;
                s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)lk;
                s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)(uo & 0xFF);
                s_aux_u.dbg_buf[s_dbg_len++] =
                    (unsigned char)((uo >> 8) & 0xFF);
                s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)vlen;
                for (k = 0; k < vlen; k++) {
                    s_aux_u.dbg_buf[s_dbg_len++] = (unsigned char)vn[k];
                }
            }
        }
        return;
    }
    if ((c0 == '.' || c0 == 'P' || c0 == 'G') &&
        (cz_b_stricmp(tok, ".PUBLIC") == 0 ||
         cz_b_stricmp(tok, "PUBLIC") == 0 ||
         cz_b_stricmp(tok, "GLOBAL") == 0)) {
        char sn[AS_SYM_NAME_MAX];
        int idx;
        trim_copy(sn, p, sizeof(sn));
        idx = sym_add(sn);
        sym_set_flags(idx, CZ_SYM_GLOBAL);
        sym_mark_used(idx);
        return;
    }
    if ((c0 == '.' || c0 == 'E') &&
        (cz_b_stricmp(tok, ".EXTERN") == 0 ||
         cz_b_stricmp(tok, "EXTERN") == 0 ||
         cz_b_stricmp(tok, "EXTRN") == 0)) {
        char sn[AS_SYM_NAME_MAX];
        unsigned char ssec = CZ_SEC_UNDEF;
        int idx;
        trim_copy(sn, p, sizeof(sn));
        idx = sym_add(sn);
        sym_get(idx, &ssec, 0, 0);
        if (ssec == CZ_SEC_UNDEF) {
            sym_set_flags(idx, CZ_SYM_EXTERN);
        }
        return;
    }
    if ((c0 == 'I' || c0 == '.') &&
        (cz_b_stricmp(tok, "INCLUDE") == 0 ||
         cz_b_stricmp(tok, ".INCLUDE") == 0)) {
        push_include(p);
        return;
    }
    if ((c0 == 'A' || c0 == '.') &&
        (cz_b_stricmp(tok, "ALIGN") == 0 ||
         cz_b_stricmp(tok, ".ALIGN") == 0)) {
        const char *ep = p;
        ExprVal ev;
        unsigned int al, cur, rem, pad;
        flush_pending_str();
        s_skip_dup = 0;
        s_need_val = 1;
        eval_expr(&ep, &ev);
        s_need_val = 0;
        al = (unsigned int)ev.val;
        if (al > 1) {
            cur = (s_pc[s_cur_sec] + s_org) & 0xFFFFU;
            rem = cur % al;
            if (rem != 0) {
                pad = al - rem;
                if (s_cur_sec == CZ_SEC_BSS) {
                    s_pc[CZ_SEC_BSS] += pad;
                } else {
                    while (pad--) emit_b(0);
                }
            }
        }
        return;
    }
    if (c0 == 'O' && cz_b_stricmp(tok, "ORG") == 0) {
        const char *ep = p;
        ExprVal ev;
        s_need_val = 1;
        eval_expr(&ep, &ev);
        s_need_val = 0;
        s_org = (s_org_override && s_pc[s_cur_sec] == 0)
                ? s_cli_org : (unsigned int)(ev.val & 0xFFFF);
        return;
    }
    if (c0 == 'E' && cz_b_stricmp(tok, "END") == 0) {
        flush_pending_str();
        s_skip_dup = 0;
        return;
    }

    flush_pending_str();
    s_skip_dup = 0;
    assemble_insn(tok, p);
}

static void extract_base_dir(const char *path)
{
    const char *last = 0, *p = path;
    unsigned int n = 0;
    while (*p) {
#ifdef __CPM__
        if (*p == ':') last = p;
#else
        if (*p == '/' || *p == '\\') last = p;
#endif
        p++;
    }
    if (!last) { s_base_dir[0] = 0; return; }
    n = (unsigned int)(last - path + 1);
    if (n >= sizeof(s_base_dir)) n = sizeof(s_base_dir) - 1;
    for (p = path; n > 0; n--) s_base_dir[p - path] = *p, p++;
    s_base_dir[p - path] = 0;
}

static int run_pass(const char *in_path, unsigned char pass)
{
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
    s_if_sp = 0;
    s_if_seq = 0;
    s_inc_sp = -1;
    s_need_val = 0;
    extract_base_dir(in_path);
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

    if (!czf_open_r(inc_slot(0), in_path)) {
        cz_con_puts("SEZAS: cannot open input\n");
        return 0;
    }
    s_inc_sp = 0;
    s_inc_ln[0] = 0;
    {
        unsigned char skip_cmt = 0;
        while (s_inc_sp >= 0 && s_err_cnt < 20) {
            c = czf_getc(inc_slot(s_inc_sp));
            if (c == '\r') continue;
            if (c == 0x1A || c < 0) {
                if (n > 0) {
                    s_line[n] = 0; s_line_no++;
                    process_line(s_line);
                    n = 0;
                }
                skip_cmt = 0;
                czf_close(inc_slot(s_inc_sp), 0);
                s_inc_sp--;
                if (s_inc_sp >= 0) s_line_no = s_inc_ln[s_inc_sp];
                continue;
            }
            if (c == '\n') {
                s_line_no++;
                if (n > 0) {
                    s_line[n] = 0;
                    process_line(s_line);
                    n = 0;
                }
                skip_cmt = 0;
            } else if (!skip_cmt) {
                if (n == 0) {
                    if (c == ' ' || c == '\t') continue;
                    if (c == ';') { skip_cmt = 1; continue; }
                }
                if (n + 1 < sizeof(s_line)) s_line[n++] = (char)c;
            }
        }
    }
    while (s_inc_sp >= 0) {
        czf_close(inc_slot(s_inc_sp), 0);
        s_inc_sp--;
    }
    flush_pending_str();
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

    if (!czf_open_w(&f, out_path)) {
        cz_con_puts("SEZAS: cannot create output\n");
        return 0;
    }
    if (s_flat_bin) {
        if (s_flat_bin == 2) {
            unsigned int tot = s_pc[CZ_SEC_CODE] + s_pc[CZ_SEC_DATA];
            unsigned char ph[8];
            ph[0] = 'Z'; ph[1] = 'P'; ph[2] = 'R'; ph[3] = 'L';
            ph[4] = (unsigned char)(tot & 0xFF);
            ph[5] = (unsigned char)((tot >> 8) & 0xFF);
            ph[6] = (unsigned char)(~ph[4]);
            ph[7] = (unsigned char)(~ph[5]);
            czf_write(&f, ph, 8);
        }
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
        unsigned char flg = 0;
        sym_get((int)i, 0, &flg, 0);
        if (flg == CZ_SYM_GLOBAL || sym_is_used(i)) {
            sym_set_remap(i, keep_cnt++);
        } else {
            sym_set_remap(i, 0xFFFFU);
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
        char sname[CZ_SYM_NAME_MAX];
        unsigned char ssec = 0, sflg = 0;
        unsigned int sval = 0, j;
        if (sym_get_remap(i) == 0xFFFFU) continue;
        sym_get_name(i, sname, sizeof(sname));
        sym_get((int)i, &ssec, &sflg, &sval);
        for (j = 0; j < CZ_SYM_NAME_MAX; j++) nb[j] = 0;
        for (j = 0; j < CZ_SYM_NAME_MAX && sname[j]; j++) {
            nb[j] = (unsigned char)sname[j];
        }
        czf_write(&f, nb, CZ_SYM_NAME_MAX);
        czf_putc(&f, ssec);
        czf_putc(&f, sflg);
        czf_write_u16(&f, sval);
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
                rsym = sym_get_remap(rsym);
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
        czf_write_u16(&f, sym_get_remap(s_rels[i].sym));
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
        czf_write(&f, s_aux_u.dbg_buf, s_dbg_len);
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

static unsigned char parse_u8_dec(const char *s)
{
    unsigned int v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10U + (unsigned int)(*s++ - '0');
        if (v > 255U) return 255;
    }
    return (unsigned char)v;
}

static int run_sezas(int argc, char **argv)
{
    const char *in_p = 0, *out_p = 0;
    char auto_out[96];
    int i, rc = 1;

    s_sym_cnt = 0; s_rel_cnt = 0; s_err_cnt = 0;
    s_flat_bin = 0; s_org = 0; s_org_override = 0; s_cli_org = 0;
    s_obj_flags = CZ_FLG_REL;
    s_sd_cnt = 0; s_sd_used = 0; s_sd_far = 0; s_cap_sid = -1; s_skip_dup = 0;
    s_anc_code = -1; s_anc_data = -1; s_anc_seq = 0;
    s_mem_policy = CZ_MEM_AUTO;
    s_req_banks = 0;
    s_mem_map = 0;
    s_far_active = 0;
    s_far_nbnk = 1;
    s_far_noff = 0;
    s_far_nbnk_max = 1;
    s_mru_idx = -1;
    s_inc_dir = 0;
    s_cli_def_cnt = 0;
    {
        unsigned int k;
        for (k = 0; k < AS_HASH_SZ; k++) s_sym_head[k] = 0xFFFFU;
        for (k = 0; k < AS_MAX_LLBL; k++) s_llbl_u.llbl_val[k] = 0xFFFFU;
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
            else if (cz_b_stricmp(a, "-p") == 0) s_flat_bin = 2;
            else if (cz_b_stricmp(a, "-org") == 0 && i + 1 < argc) {
                const char *ep = argv[++i];
                ExprVal ev;
                eval_expr(&ep, &ev);
                s_cli_org = (unsigned int)(ev.val & 0xFFFF);
                s_org_override = 1;
            } else if (cz_b_stricmp(a, "-mauto") == 0) {
                s_mem_policy = CZ_MEM_AUTO;
            } else if (cz_b_stricmp(a, "-mfar") == 0) {
                s_mem_policy = CZ_MEM_FAR;
            } else if (cz_b_stricmp(a, "-mtpa") == 0) {
                s_mem_policy = CZ_MEM_TPA;
            } else if (cz_b_stricmp(a, "-mmap") == 0) {
                s_mem_map = 1;
            } else if (cz_b_stricmp(a, "-mbanks") == 0 && i + 1 < argc) {
                s_req_banks = parse_u8_dec(argv[++i]);
                if (s_req_banks < 2) {
                    cz_con_puts("SEZAS: -MBANKS requires >= 2\n");
                    return 1;
                }
            } else if (cz_b_stricmp(a, "-o") == 0 && i + 1 < argc) {
                out_p = argv[++i];
            } else if (cz_b_stricmp(a, "-i") == 0 && i + 1 < argc) {
                s_inc_dir = argv[++i];
            } else if (cz_b_stricmp(a, "-d") == 0 && i + 1 < argc) {
                if (s_cli_def_cnt < AS_MAX_DEFS) {
                    s_cli_defs[s_cli_def_cnt++] = argv[++i];
                }
            } else if ((a[1] == 'D' || a[1] == 'd') && a[2]) {
                if (s_cli_def_cnt < AS_MAX_DEFS) {
                    s_cli_defs[s_cli_def_cnt++] = a + 2;
                }
            }
        } else if (!in_p) in_p = a;
        else if (!out_p) out_p = a;
    }

    cz_far_probe(&s_far_info, s_req_banks);
    if (s_mem_map || in_p) {
        cz_far_print_probe("SEZAS", &s_far_info, s_mem_policy,
                           AS_TPA_SYMS, AS_FAR_MAX_SYMS,
                           s_far_info.max_banks);
    }
    if (s_mem_map) {
        cz_far_host_free();
        return 0;
    }
    if (!in_p) {
        cz_con_puts("Usage: SEZAS [-b] [-MAUTO|-MFAR|-MTPA] [-MBANKS N] "
                    "[-MMAP] [-D SYM] [-o OUT] IN.ASM\n");
        return 1;
    }
    if (s_mem_policy == CZ_MEM_FAR) {
        if (!s_far_info.safe_ok || s_far_info.max_banks < 2) {
            cz_con_puts("SEZAS: -MFAR requires >=2 safe AppFar banks\n");
            return 1;
        }
        if (!far_activate()) {
            cz_far_host_free();
            return 1;
        }
    }
    for (i = 0; i < (int)s_cli_def_cnt; i++) {
        int idx = sym_add(s_cli_defs[i]);
        sym_set_def(idx, CZ_SEC_ABS, 1);
    }
    if (!out_p) {
        make_obj_out(in_p, auto_out, sizeof(auto_out),
                     s_flat_bin ? ".COM" : ".OBJ");
        out_p = auto_out;
    }
    s_in_equ = 0;
    s_equ_unres = 0;
    s_equ_ovf = 0;
    s_dequ_cnt = 0;
    if (s_flat_bin) cz_con_puts("SEZAS: Pass 1");
    if (run_pass(in_p, 1)) {
        int p1_ok = 1;
        if (s_flat_bin) cz_con_putc('\n');
        if (s_equ_ovf) {
            p1_ok = run_pass(in_p, 3);
        } else if (s_dequ_cnt > 0) {
            unsigned int rp, dk;
            s_pass = 3;
            s_need_val = 1;
            for (rp = 0; rp < 3; rp++) {
                for (dk = 0; dk < s_dequ_cnt; dk++) {
                    const char *ep = s_llbl_u.dequ.expr[dk];
                    ExprVal ev;
                    eval_expr(&ep, &ev);
                    sym_set_def(s_llbl_u.dequ.idx[dk], CZ_SEC_ABS,
                                (unsigned int)(ev.val & 0xFFFF));
                }
            }
            s_need_val = 0;
        }
        if (p1_ok) {
            if (s_flat_bin) cz_con_puts("SEZAS: Pass 2");
            if (run_pass(in_p, 2) && write_output(out_p)) {
                if (s_flat_bin) cz_con_putc('\n');
                cz_con_puts("SEZAS: Mem used: ");
                if (s_far_active) {
                    unsigned int used_bnks = (unsigned int)s_far_nbnk_max + 1U;
                    cz_con_puts("Far (syms=");
                    cz_con_udec(s_sym_cnt);
                    cz_con_putc('/');
                    cz_con_udec(AS_FAR_MAX_SYMS);
                    cz_con_puts(", banks=");
                    cz_con_udec(used_bnks);
                    cz_con_putc('/');
                    cz_con_udec(s_far_info.max_banks);
                    cz_con_puts(" [");
                    cz_con_udec(used_bnks * 32U);
                    cz_con_puts("K])\n");
                } else {
                    cz_con_puts("TPA (syms=");
                    cz_con_udec(s_sym_cnt);
                    cz_con_putc('/');
                    cz_con_udec(AS_TPA_SYMS);
                    cz_con_puts(")\n");
                }
                cz_con_puts("SEZAS: OK -> ");
                cz_con_puts(out_p);
                cz_con_puts(" (C:");
                cz_con_udec(s_pc[CZ_SEC_CODE]);
                cz_con_puts(" D:");
                cz_con_udec(s_pc[CZ_SEC_DATA]);
                cz_con_puts(" B:");
                cz_con_udec(s_pc[CZ_SEC_BSS]);
                cz_con_puts(")\n");
                rc = 0;
            }
        }
    }
    cz_far_host_free();
    return rc;
}

#ifdef __CPM__
static char s_cmd[130];
static char *s_av[16];
int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd, s_av, 16);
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
