/*
 * czcpp_main.c - Full C89 Preprocessor (sezcpp host / SEZCPP.COM CP/M)
 * Supports #include (4 deep), object & function-like #define, # stringize,
 * ## token pasting, #undef, #if/#elif/#else/#endif with defined() & full
 * C89 integer expressions, -D/-I/-mz180, __LINE__/__FILE__/__SECZ80__.
 */

#include "cz80_obj.h"
#include "cz80_far.h"
#include "cz80_ver.h"

#ifdef __CPM__
#define CPP_TPA_MACS    128
#define CPP_TPA_POOL    3072
#define CPP_FAR_MACS    1024
#define CPP_HASH_SZ     128
#define CPP_LINE_SZ     384
#define CPP_OUT_SZ      512
#define CPP_INC_DEPTH   4
#define CPP_IF_DEPTH    12
#define CPP_NAME_MAX    32
#define CPP_MAX_PARAMS  8
#define CPP_ARG_BUF     256
#define CPP_DIR_MAX     32
#define CPP_MAX_IDIRS   4
#else
#define CPP_TPA_MACS    128
#define CPP_TPA_POOL    4096
#define CPP_FAR_MACS    1024
#define CPP_HASH_SZ     128
#define CPP_LINE_SZ     1024
#define CPP_OUT_SZ      2048
#define CPP_INC_DEPTH   6
#define CPP_IF_DEPTH    16
#define CPP_NAME_MAX    32
#define CPP_MAX_PARAMS  8
#define CPP_ARG_BUF     1024
#define CPP_DIR_MAX     256
#define CPP_MAX_IDIRS   4
#endif
#define CPP_MAX_CDEFS   12

typedef struct {
    char          name[CPP_NAME_MAX];
    unsigned int  body_off;
    unsigned int  param_off;  /* NUL-sep param names in pool */
    signed char   nparams;    /* -1 = object-like, >=0 = function-like */
    unsigned char active;
    unsigned char expanding;
} CppMac;

typedef struct {
    CzFile        f;
    unsigned int  line_no;
    char          fname[48];
    char          dir[CPP_DIR_MAX];
    int           unget_c;
} InFrame;

static CppMac        s_macs[CPP_TPA_MACS];
static unsigned int  s_mac_head[CPP_HASH_SZ];
static unsigned int  s_mac_next[CPP_TPA_MACS];
static unsigned char s_mac_bloom[256];
static unsigned char s_has_fn_mac = 0;
static unsigned int  s_mac_cnt = 0;
static char          s_pool[CPP_TPA_POOL];
static unsigned int  s_pool_used = 0;

static CzFarInfo     s_far_info;
static unsigned char s_mem_policy = CZ_MEM_AUTO;
static unsigned char s_req_banks = 0;
static unsigned char s_mem_map = 0;
static unsigned char s_far_active = 0;
static unsigned char s_far_pbnk = 1;
static unsigned int  s_far_poff = 0;
static unsigned char s_far_pbnk_max = 1;
static char          s_line[CPP_LINE_SZ];
static char          s_out_line[CPP_OUT_SZ];
#ifdef __CPM__
static CzFile        s_git_f;
static char          s_git_ln[96];
#endif

static InFrame       s_in[CPP_INC_DEPTH + 1];
static int           s_in_sp = -1;
static CzFile        s_out;
static char          s_inc_dirs[CPP_MAX_IDIRS][CPP_DIR_MAX];
static unsigned int  s_inc_dir_cnt = 0;
static char          s_base_dir[CPP_DIR_MAX];
static const char   *s_cli_defs[CPP_MAX_CDEFS];
static unsigned int  s_cli_def_cnt = 0;
static unsigned char s_in_block_cmt = 0;
static unsigned char s_sync_line = 0;
static unsigned int  s_err_cnt = 0;

/* Conditional compilation stack: bit0=parent_active, bit1=cur_active,
 * bit2=branch_taken */
static unsigned char s_if_stk[CPP_IF_DEPTH];
static unsigned int  s_if_sp = 0;

static int is_active(void)
{
    if (s_if_sp == 0) return 1;
    return (s_if_stk[s_if_sp - 1] & 2) != 0;
}

static void cpp_err(const char *msg)
{
    s_err_cnt++;
    if (s_err_cnt > 12) return;
    cz_con_puts("SEZCPP L");
    if (s_in_sp >= 0) cz_con_udec(s_in[s_in_sp].line_no);
    else cz_con_udec(0);
    cz_con_puts(": ");
    cz_con_puts(msg);
    cz_con_putc('\n');
}

static int is_id_start(char c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
}

static int is_id_char(char c)
{
    return is_id_start(c) || (c >= '0' && c <= '9');
}

static const char *skip_ws(const char *p)
{
    while (*p == ' ' || *p == '\t') p++;
    return p;
}

static void out_putc(char c)
{
#ifdef __CPM__
    if (c == '\n') czf_putc(&s_out, '\r');
#endif
    czf_putc(&s_out, (unsigned char)c);
}

static void out_puts(const char *s)
{
    while (*s) out_putc(*s++);
}

static void out_udec(unsigned int v)
{
    char b[8];
    unsigned int k = 0;
    if (v == 0) { out_putc('0'); return; }
    while (v > 0) { b[k++] = (char)('0' + (v % 10)); v /= 10; }
    while (k > 0) out_putc(b[--k]);
}

static void emit_line_dir(unsigned int ln, const char *fname, int with_nl)
{
    out_puts("#line ");
    out_udec(ln);
    out_puts(" \"");
    out_puts(fname);
    out_putc('"');
    if (with_nl) out_putc('\n');
}

static unsigned int mac_hash11(const char *s)
{
    unsigned int h = 0;
    while (*s) h = ((h << 2) + h) ^ (unsigned char)*s++;
    return h & 2047U;
}

static unsigned int mac_hash(const char *s)
{
    return mac_hash11(s) & (CPP_HASH_SZ - 1U);
}

static unsigned char mac_tag4(const char *s, unsigned int len)
{
    return (unsigned char)(((unsigned char)s[0] ^ (unsigned char)len) & 0x0FU);
}

/* Far-RAM 16-byte macro descriptor in bank 0 (offset = idx * 16):
 * [0..1] name_off, [2..3] body_off, [4..5] param_off, [6..7] next,
 * [8] name_bnk, [9] body_bnk, [10] param_bnk, [11] nparams,
 * [12] flags (bit0=active, bit1=expanding, bits4..7=tag4),
 * [13] name_len, [14..15] body_len */
static void fmac_rd(unsigned int idx, unsigned char *r)
{
    cz_far_read(&s_far_info, 0, idx * 16U, r, 16);
}

static void fmac_wr(unsigned int idx, const unsigned char *r)
{
    cz_far_write(&s_far_info, 0, idx * 16U, r, 16);
}

static int fpool_add(const char *s, unsigned int len,
                     unsigned char *out_bnk, unsigned int *out_off)
{
    unsigned int need = len + 1U;
    if (s_far_poff + need > CZ_FAR_BANK_SZ) {
        s_far_pbnk++;
        s_far_poff = 0;
    }
    if (s_far_pbnk >= s_far_info.max_banks) {
        cpp_err("far macro pool full");
        return 0;
    }
    if (s_far_pbnk > s_far_pbnk_max) s_far_pbnk_max = s_far_pbnk;
    *out_bnk = s_far_pbnk;
    *out_off = s_far_poff;
    if (len > 0 && !cz_far_write(&s_far_info, s_far_pbnk, s_far_poff, s, len)) {
        cpp_err("far write err");
        return 0;
    }
    {
        unsigned char z = 0;
        cz_far_write(&s_far_info, s_far_pbnk, s_far_poff + len, &z, 1);
    }
    s_far_poff += need;
    return 1;
}

static int fmac_put_raw(unsigned int idx, const char *name, signed char np,
                        const char *pbuf, unsigned int plen, const char *body,
                        unsigned char active, unsigned int next_i)
{
    unsigned char r[16];
    unsigned char nb = 1, bb = 1, pb = 1;
    unsigned int no = 0, bo = 0, po = 0;
    unsigned int nlen = cz_b_strlen(name);
    unsigned int blen = cz_b_strlen(body);

    if (nlen >= CPP_NAME_MAX) nlen = CPP_NAME_MAX - 1;
    if (!fpool_add(name, nlen, &nb, &no)) return 0;
    if (!fpool_add(body, blen, &bb, &bo)) return 0;
    if (np > 0 && plen > 0) {
        if (!fpool_add(pbuf, plen, &pb, &po)) return 0;
    }
    r[0] = (unsigned char)(no & 0xFFU);
    r[1] = (unsigned char)((no >> 8) & 0xFFU);
    r[2] = (unsigned char)(bo & 0xFFU);
    r[3] = (unsigned char)((bo >> 8) & 0xFFU);
    r[4] = (unsigned char)(po & 0xFFU);
    r[5] = (unsigned char)((po >> 8) & 0xFFU);
    r[6] = (unsigned char)(next_i & 0xFFU);
    r[7] = (unsigned char)((next_i >> 8) & 0xFFU);
    r[8] = nb;
    r[9] = bb;
    r[10] = pb;
    r[11] = (unsigned char)np;
    r[12] = (unsigned char)((active ? 1U : 0U) | (mac_tag4(name, nlen) << 4));
    r[13] = (unsigned char)nlen;
    r[14] = (unsigned char)(blen & 0xFFU);
    r[15] = (unsigned char)((blen >> 8) & 0xFFU);
    fmac_wr(idx, r);
    return 1;
}

static int cpp_far_activate(void)
{
    unsigned int i;
    if (s_far_active) return 1;
    if (!s_far_info.safe_ok || s_far_info.max_banks < 2) {
        cpp_err("no safe Far RAM");
        return 0;
    }
    cz_far_print_activate("SEZCPP", &s_far_info, 1,
                          (unsigned char)(s_far_info.max_banks - 1));
    s_far_pbnk = 1;
    s_far_poff = 0;
    s_far_pbnk_max = 1;
    for (i = 0; i < CPP_HASH_SZ; i++) s_mac_head[i] = 0xFFFFU;
    for (i = 0; i < s_mac_cnt; i++) {
        unsigned int h = mac_hash(s_macs[i].name);
        unsigned int plen = 0;
        const char *pptr = 0;
        if (s_macs[i].nparams > 0) {
            const char *q = s_pool + s_macs[i].param_off;
            int k;
            pptr = q;
            for (k = 0; k < s_macs[i].nparams; k++) {
                while (*q) q++;
                q++;
            }
            plen = (unsigned int)(q - pptr);
        }
        if (!fmac_put_raw(i, s_macs[i].name, s_macs[i].nparams, pptr, plen,
                          s_pool + s_macs[i].body_off, s_macs[i].active,
                          s_mac_head[h])) {
            return 0;
        }
        s_mac_head[h] = i;
    }
    s_far_active = 1;
    return 1;
}

static int mac_find_slot(const char *name)
{
    unsigned int bh = mac_hash11(name);
    unsigned int i;
    char c0 = name[0];
    if (!(s_mac_bloom[bh >> 3] & (unsigned char)(1U << (bh & 7U)))) {
        return -1;
    }
    i = s_mac_head[bh & (CPP_HASH_SZ - 1U)];
    if (!s_far_active) {
        while (i != 0xFFFFU) {
            CppMac *m = &s_macs[i];
            if (m->name[0] == c0 && cz_b_strcmp(m->name, name) == 0) {
                return (int)i;
            }
            i = s_mac_next[i];
        }
        return -1;
    }
    {
        unsigned int nlen = cz_b_strlen(name);
        unsigned char tag = mac_tag4(name, nlen);
        while (i != 0xFFFFU) {
            unsigned char r[16];
            fmac_rd(i, r);
            if (r[13] == (unsigned char)nlen &&
                ((r[12] >> 4) & 0x0FU) == tag) {
                char nb[CPP_NAME_MAX];
                unsigned int no = (unsigned int)r[0] | ((unsigned int)r[1] << 8);
                if (cz_far_read(&s_far_info, r[8], no, nb, nlen + 1U) &&
                    nb[0] == c0 && cz_b_strcmp(nb, name) == 0) {
                    return (int)i;
                }
            }
            i = (unsigned int)r[6] | ((unsigned int)r[7] << 8);
        }
        return -1;
    }
}

static int mac_is_active(int idx)
{
    if (!s_far_active) return s_macs[idx].active != 0;
    {
        unsigned char r[16];
        fmac_rd((unsigned int)idx, r);
        return (r[12] & 1U) != 0;
    }
}

static int mac_is_expanding(int idx)
{
    if (!s_far_active) return s_macs[idx].expanding != 0;
    {
        unsigned char r[16];
        fmac_rd((unsigned int)idx, r);
        return (r[12] & 2U) != 0;
    }
}

static void mac_set_expanding(int idx, unsigned char v)
{
    if (!s_far_active) { s_macs[idx].expanding = v; return; }
    {
        unsigned char r[16];
        fmac_rd((unsigned int)idx, r);
        if (v) r[12] |= 2U;
        else r[12] &= (unsigned char)~2U;
        fmac_wr((unsigned int)idx, r);
    }
}

static signed char mac_get_nparams(int idx)
{
    if (!s_far_active) return s_macs[idx].nparams;
    {
        unsigned char r[16];
        fmac_rd((unsigned int)idx, r);
        return (signed char)r[11];
    }
}

static void mac_get_body(int idx, char *dst, unsigned int maxn)
{
    if (!s_far_active) {
        cz_b_strcpy(dst, s_pool + s_macs[idx].body_off, maxn);
        return;
    }
    {
        unsigned char r[16];
        unsigned int bo, bl;
        fmac_rd((unsigned int)idx, r);
        bo = (unsigned int)r[2] | ((unsigned int)r[3] << 8);
        bl = (unsigned int)r[14] | ((unsigned int)r[15] << 8);
        if (bl >= maxn) bl = maxn - 1;
        if (bl > 0) cz_far_read(&s_far_info, r[9], bo, dst, bl);
        dst[bl] = 0;
    }
}

static void mac_get_params(int idx, signed char nparams, char *dst,
                           unsigned int maxn)
{
    if (nparams <= 0 || maxn == 0) {
        if (maxn > 0) dst[0] = 0;
        return;
    }
    if (!s_far_active) {
        const char *q = s_pool + s_macs[idx].param_off;
        unsigned int pos = 0;
        int k;
        for (k = 0; k < nparams; k++) {
            while (*q) {
                if (pos + 1 < maxn) dst[pos++] = *q;
                q++;
            }
            if (pos + 1 < maxn) dst[pos++] = 0;
            q++;
        }
        dst[pos < maxn ? pos : maxn - 1] = 0;
        return;
    }
    {
        unsigned char r[16];
        unsigned int po, avail, n;
        fmac_rd((unsigned int)idx, r);
        po = (unsigned int)r[4] | ((unsigned int)r[5] << 8);
        avail = (po < CZ_FAR_BANK_SZ) ? (CZ_FAR_BANK_SZ - po) : 0;
        n = (maxn - 1 < avail) ? (maxn - 1) : avail;
        if (n > 0) cz_far_read(&s_far_info, r[10], po, dst, n);
        dst[n] = 0;
    }
}

static int mac_find(const char *name)
{
    int idx = mac_find_slot(name);
    return (idx >= 0 && mac_is_active(idx)) ? idx : -1;
}

static unsigned int pool_add(const char *s, unsigned int len)
{
    unsigned int off = s_pool_used, i;
    if (s_pool_used + len + 1 > CPP_TPA_POOL) {
        cpp_err("macro pool full");
        return 0;
    }
    for (i = 0; i < len; i++) s_pool[s_pool_used++] = s[i];
    s_pool[s_pool_used++] = 0;
    return off;
}

static void mac_define(const char *name, signed char nparams,
                       const char *pbuf, unsigned int plen, const char *body)
{
    unsigned int blen = cz_b_strlen(body);
    int idx = mac_find_slot(name);
    unsigned int bh = mac_hash11(name);
    s_mac_bloom[bh >> 3] |= (unsigned char)(1U << (bh & 7U));
    if (nparams >= 0) s_has_fn_mac = 1;

    if (!s_far_active &&
        ((idx < 0 && s_mac_cnt >= CPP_TPA_MACS) ||
         s_pool_used + blen + plen + 2U > CPP_TPA_POOL)) {
        if (s_mem_policy == CZ_MEM_TPA) {
            cpp_err("macro table/pool full (-MTPA)");
            return;
        }
        if (!cpp_far_activate()) return;
    }

    if (!s_far_active) {
        if (idx < 0) {
            unsigned int h;
            idx = (int)s_mac_cnt++;
            h = mac_hash(name);
            s_mac_next[idx] = s_mac_head[h];
            s_mac_head[h] = (unsigned int)idx;
        }
        cz_b_strcpy(s_macs[idx].name, name, CPP_NAME_MAX);
        s_macs[idx].nparams = nparams;
        s_macs[idx].param_off = (nparams > 0) ? pool_add(pbuf, plen) : 0;
        s_macs[idx].body_off = pool_add(body, blen);
        s_macs[idx].active = 1;
        s_macs[idx].expanding = 0;
        return;
    }

    if (idx < 0) {
        unsigned int h;
        if (s_mac_cnt >= CPP_FAR_MACS) {
            cpp_err("far macro table full");
            return;
        }
        idx = (int)s_mac_cnt++;
        h = mac_hash(name);
        if (!fmac_put_raw((unsigned int)idx, name, nparams, pbuf, plen, body,
                          1, s_mac_head[h])) {
            return;
        }
        s_mac_head[h] = (unsigned int)idx;
    } else {
        unsigned char r[16];
        unsigned int next_i;
        fmac_rd((unsigned int)idx, r);
        next_i = (unsigned int)r[6] | ((unsigned int)r[7] << 8);
        fmac_put_raw((unsigned int)idx, name, nparams, pbuf, plen, body,
                     1, next_i);
    }
}

static void mac_undef(const char *name)
{
    int idx = mac_find(name);
    if (idx < 0) return;
    if (!s_far_active) {
        s_macs[idx].active = 0;
    } else {
        unsigned char r[16];
        fmac_rd((unsigned int)idx, r);
        r[12] &= (unsigned char)~1U;
        fmac_wr((unsigned int)idx, r);
    }
}

static void extract_dir(const char *path, char *dir, unsigned int maxn)
{
    const char *p = path, *last = 0;
    unsigned int n;
    dir[0] = 0;
    while (*p) {
        if (*p == '/' || *p == '\\' || *p == ':') last = p;
        p++;
    }
    if (!last) return;
    n = (unsigned int)(last - path + 1);
    if (n >= maxn) n = maxn - 1;
    for (p = path; n > 0; n--) *dir++ = *p++;
    *dir = 0;
}

static int push_file(const char *path)
{
    if (s_in_sp + 1 > CPP_INC_DEPTH) {
        cpp_err("include too deep");
        return 0;
    }
    if (!czf_open_r(&s_in[s_in_sp + 1].f, path)) return 0;
    s_in_sp++;
    s_in[s_in_sp].line_no = 0;
    s_in[s_in_sp].unget_c = -1;
    cz_b_basename(path, s_in[s_in_sp].fname, 48);
    extract_dir(path, s_in[s_in_sp].dir, CPP_DIR_MAX);
    return 1;
}

#ifdef __CPM__
static const char *norm_inc_rel(const char *name)
{
    const char *p = name;
    while (*p) {
        if (p[0] == '.' && (p[1] == '/' || p[1] == '\\')) {
            p += 2;
            continue;
        }
        if (p[0] == '.' && p[1] == '.' &&
            (p[2] == '/' || p[2] == '\\')) {
            p += 3;
            continue;
        }
        if (p[0] == '/' || p[0] == '\\') {
            p++;
            continue;
        }
        break;
    }
    return p;
}

static const char *inc_basename(const char *name)
{
    const char *p = name, *base = name;
    while (*p) {
        if (*p == '/' || *p == '\\') base = p + 1;
        p++;
    }
    return base;
}

static int cpm_lookup_files_git(const char *inc_name, char *out83,
                                unsigned int maxn)
{
    const char *rel = norm_inc_rel(inc_name);
    unsigned int rel_len = cz_b_strlen(rel);
    char gpath[CPP_DIR_MAX + 16];
    int opened = 0;

    if (rel_len == 0) return 0;
    if (s_base_dir[0]) {
        unsigned int bl = cz_b_strlen(s_base_dir);
        cz_b_strcpy(gpath, s_base_dir, sizeof(gpath));
        cz_b_strcpy(gpath + bl, "FILES.GIT", sizeof(gpath) - bl);
        opened = czf_open_r(&s_git_f, gpath);
    }
    if (!opened) opened = czf_open_r(&s_git_f, "FILES.GIT");
    if (!opened) return 0;

    for (;;) {
        unsigned int n = 0;
        int c, eq = -1;
        for (;;) {
            c = czf_getc(&s_git_f);
            if (c == '\r') continue;
            if (c < 0 || c == 0x1A || c == '\n') break;
            if (n + 1 < sizeof(s_git_ln)) {
                if (c == '=' && eq < 0) eq = (int)n;
                s_git_ln[n++] = (char)c;
            }
        }
        s_git_ln[n] = 0;
        if (n == 0 && (c < 0 || c == 0x1A)) break;
        if (eq > 0 && s_git_ln[0] != ';' && s_git_ln[0] != '[') {
            const char *rhs = s_git_ln + eq + 1;
            unsigned int rlen = n - (unsigned int)(eq + 1);
            int match = 0;
            if (rlen == rel_len && cz_b_stricmp(rhs, rel) == 0) {
                match = 1;
            } else if (rlen > rel_len &&
                       (rhs[rlen - rel_len - 1] == '/' ||
                        rhs[rlen - rel_len - 1] == '\\') &&
                       cz_b_stricmp(rhs + rlen - rel_len, rel) == 0) {
                match = 1;
            }
            if (match) {
                s_git_ln[eq] = 0;
                cz_b_strcpy(out83, s_git_ln, maxn);
                czf_close(&s_git_f, 0);
                return 1;
            }
        }
        if (c < 0 || c == 0x1A) break;
    }
    czf_close(&s_git_f, 0);
    return 0;
}

static int try_open_dir_file(const char *dir, const char *fname)
{
    char tmp[CPP_DIR_MAX + 64];
    unsigned int n;
    cz_b_strcpy(tmp, dir, sizeof(tmp));
    n = cz_b_strlen(tmp);
    if (n > 0 && tmp[n - 1] != '/' && tmp[n - 1] != ':' &&
        n + 1 < sizeof(tmp)) {
        tmp[n++] = '/';
        tmp[n] = 0;
    }
    cz_b_strcpy(tmp + n, fname, sizeof(tmp) - n);
    return push_file(tmp);
}
#endif

static int open_include(const char *name, int is_angle)
{
    char tmp[CPP_DIR_MAX + 64];
    unsigned int n, k;

#ifdef __CPM__
    {
        char mapped[16];
        const char *base = inc_basename(name);
        if (!is_angle && cpm_lookup_files_git(name, mapped, sizeof(mapped))) {
            if (s_base_dir[0] && try_open_dir_file(s_base_dir, mapped)) {
                return 1;
            }
            if (push_file(mapped)) return 1;
            for (k = 0; k < s_inc_dir_cnt; k++) {
                if (try_open_dir_file(s_inc_dirs[k], mapped)) return 1;
            }
        }
        if (!is_angle && s_in_sp >= 0 && s_in[s_in_sp].dir[0]) {
            if (try_open_dir_file(s_in[s_in_sp].dir, base)) return 1;
        }
        if (!is_angle && push_file(base)) return 1;
        for (k = 0; k < s_inc_dir_cnt; k++) {
            if (try_open_dir_file(s_inc_dirs[k], base)) return 1;
        }
        if (is_angle && cpm_lookup_files_git(name, mapped, sizeof(mapped))) {
            if (s_base_dir[0] && try_open_dir_file(s_base_dir, mapped)) {
                return 1;
            }
            if (push_file(mapped)) return 1;
        }
        if (is_angle && push_file(base)) return 1;
    }
    cpp_err("cannot open include");
    return 0;
#else
    if (!is_angle && s_in_sp >= 0 && s_in[s_in_sp].dir[0]) {
        cz_b_strcpy(tmp, s_in[s_in_sp].dir, sizeof(tmp));
        n = cz_b_strlen(tmp);
        cz_b_strcpy(tmp + n, name, sizeof(tmp) - n);
        if (push_file(tmp)) return 1;
    }
    if (!is_angle && push_file(name)) return 1;
    for (k = 0; k < s_inc_dir_cnt; k++) {
        cz_b_strcpy(tmp, s_inc_dirs[k], sizeof(tmp));
        n = cz_b_strlen(tmp);
        if (n > 0 && tmp[n - 1] != '/' && tmp[n - 1] != ':' &&
            n + 1 < sizeof(tmp)) {
            tmp[n++] = '/';
            tmp[n] = 0;
        }
        cz_b_strcpy(tmp + n, name, sizeof(tmp) - n);
        if (push_file(tmp)) return 1;
    }
    if (is_angle && push_file(name)) return 1;
    cpp_err("cannot open include");
    return 0;
#endif
}

static int in_raw_getc(InFrame *fr)
{
    int c;
    if (fr->unget_c >= 0) {
        c = fr->unget_c;
        fr->unget_c = -1;
        return c;
    }
    for (;;) {
        c = czf_getc(&fr->f);
        if (c == '\r') continue;
        if (c == 0x1A || c == 0x00) return -1;
        return c;
    }
}

/* Read one logical line (strips comments & handles backslash-newline) */
static int read_logical_line(char *buf, unsigned int maxn)
{
    unsigned int n = 0;
    int in_str = 0;

    while (s_in_sp >= 0) {
        InFrame *fr = &s_in[s_in_sp];
        int c = in_raw_getc(fr);
        if (c < 0) {
            if (n > 0) { buf[n] = 0; return 1; }
            czf_close(&fr->f, 0);
            s_in_sp--;
            if (s_in_sp >= 0) {
                emit_line_dir(s_in[s_in_sp].line_no + 1,
                              s_in[s_in_sp].fname, 1);
            }
            continue;
        }
        if (n == 0) fr->line_no++;
        if (s_in_block_cmt) {
            if (c == '*') {
                int c2 = in_raw_getc(fr);
                if (c2 == '/') {
                    s_in_block_cmt = 0;
                    if (n + 1 < maxn) buf[n++] = ' ';
                } else if (c2 >= 0) {
                    fr->unget_c = c2;
                }
            } else if (c == '\n') {
                buf[n] = 0;
                return 1;
            }
            continue;
        }
        if (c == '\\') {
            int c2 = in_raw_getc(fr);
            if (c2 == '\n') { fr->line_no++; s_sync_line = 1; continue; }
            if (in_str && c2 >= 0) {
                if (n + 2 < maxn) { buf[n++] = '\\'; buf[n++] = (char)c2; }
                continue;
            }
            if (c2 >= 0) fr->unget_c = c2;
        }
        if (c == '\n') {
            buf[n] = 0;
            return 1;
        }
        if (!in_str && c == '/') {
            int c2 = in_raw_getc(fr);
            if (c2 == '*') { s_in_block_cmt = 1; continue; }
            if (c2 == '/') {
                while ((c2 = in_raw_getc(fr)) >= 0 && c2 != '\n') {}
                buf[n] = 0;
                return 1;
            }
            if (c2 >= 0) fr->unget_c = c2;
        }
        if (c == '"' || c == '\'') {
            if (!in_str) in_str = c;
            else if (in_str == c) in_str = 0;
        }
        if (n + 1 < maxn) buf[n++] = (char)c;
    }
    return 0;
}

static void append_ch(char *dst, unsigned int *pos, unsigned int maxn, char c)
{
    if (*pos + 1 < maxn) dst[(*pos)++] = c;
}

static void append_str(char *dst, unsigned int *pos, unsigned int maxn,
                       const char *s)
{
    while (*s) append_ch(dst, pos, maxn, *s++);
}

static void append_udec(char *dst, unsigned int *pos, unsigned int maxn,
                        unsigned int v)
{
    char b[8];
    unsigned int k = 0;
    if (v == 0) { append_ch(dst, pos, maxn, '0'); return; }
    while (v > 0) { b[k++] = (char)('0' + (v % 10)); v /= 10; }
    while (k > 0) append_ch(dst, pos, maxn, b[--k]);
}

static int find_param(signed char nparams, const char *pbuf, const char *name)
{
    const char *p = pbuf;
    int i;
    for (i = 0; i < nparams; i++) {
        if (cz_b_strcmp(p, name) == 0) return i;
        while (*p) p++;
        p++;
    }
    return -1;
}

static void expand_text(const char *src, char *dst, unsigned int maxn,
                        int for_if);

static void subst_func_mac(int mi, signed char nparams, char **args, char *out,
                           unsigned int maxn, int for_if)
{
    char body[CPP_OUT_SZ];
    char pbuf[128];
    const char *p;
    unsigned int pos = 0;

    mac_get_body(mi, body, sizeof(body));
    mac_get_params(mi, nparams, pbuf, sizeof(pbuf));
    p = body;

    while (*p) {
        if (*p == '"' || *p == '\'') {
            char q = *p;
            append_ch(out, &pos, maxn, *p++);
            while (*p && *p != q) {
                if (*p == '\\' && p[1]) append_ch(out, &pos, maxn, *p++);
                append_ch(out, &pos, maxn, *p++);
            }
            if (*p == q) append_ch(out, &pos, maxn, *p++);
            continue;
        }
        /* Token pasting: ## */
        if (*p == '#' && p[1] == '#') {
            while (pos > 0 && (out[pos - 1] == ' ' || out[pos - 1] == '\t')) {
                pos--;
            }
            p += 2;
            p = skip_ws(p);
            continue;
        }
        /* Stringize: #param */
        if (*p == '#' && p[1] != '#') {
            const char *q = skip_ws(p + 1);
            char id[CPP_NAME_MAX];
            unsigned int ni = 0;
            int pi;
            while (is_id_char(*q)) {
                if (ni + 1 < CPP_NAME_MAX) id[ni++] = *q;
                q++;
            }
            id[ni] = 0;
            pi = find_param(nparams, pbuf, id);
            if (pi >= 0) {
                const char *ap = args[pi];
                append_ch(out, &pos, maxn, '"');
                while (*ap) {
                    if (*ap == '"' || *ap == '\\') {
                        append_ch(out, &pos, maxn, '\\');
                    }
                    append_ch(out, &pos, maxn, *ap++);
                }
                append_ch(out, &pos, maxn, '"');
                p = q;
                continue;
            }
            append_ch(out, &pos, maxn, *p++);
            continue;
        }
        if (is_id_start(*p)) {
            char id[CPP_NAME_MAX];
            unsigned int ni = 0;
            int pi;
            while (is_id_char(*p)) {
                if (ni + 1 < CPP_NAME_MAX) id[ni++] = *p;
                p++;
            }
            id[ni] = 0;
            pi = find_param(nparams, pbuf, id);
            if (pi >= 0) {
                const char *nx = skip_ws(p);
                if (nx[0] == '#' && nx[1] == '#') {
                    append_str(out, &pos, maxn, args[pi]);
                } else {
                    char exp_arg[CPP_ARG_BUF];
                    expand_text(args[pi], exp_arg, sizeof(exp_arg), for_if);
                    append_str(out, &pos, maxn, exp_arg);
                }
            } else {
                append_str(out, &pos, maxn, id);
            }
            continue;
        }
        append_ch(out, &pos, maxn, *p++);
    }
    out[pos] = 0;
}

static void expand_text(const char *src, char *dst, unsigned int maxn,
                        int for_if)
{
    const char *p = src;
    unsigned int pos = 0;

    while (*p) {
        if (*p == '"' || *p == '\'') {
            char q = *p;
            append_ch(dst, &pos, maxn, *p++);
            while (*p && *p != q) {
                if (*p == '\\' && p[1]) append_ch(dst, &pos, maxn, *p++);
                append_ch(dst, &pos, maxn, *p++);
            }
            if (*p == q) append_ch(dst, &pos, maxn, *p++);
            continue;
        }
        if (is_id_start(*p)) {
            char id[CPP_NAME_MAX];
            unsigned int ni = 0;
            int mi;
            while (is_id_char(*p)) {
                if (ni + 1 < CPP_NAME_MAX) id[ni++] = *p;
                p++;
            }
            id[ni] = 0;

            /* In #if expressions, handle defined(X) / defined X directly */
            if (for_if && cz_b_strcmp(id, "defined") == 0) {
                const char *q = skip_ws(p);
                int has_p = 0;
                char tid[CPP_NAME_MAX];
                unsigned int ti = 0;
                if (*q == '(') { has_p = 1; q = skip_ws(q + 1); }
                while (is_id_char(*q)) {
                    if (ti + 1 < CPP_NAME_MAX) tid[ti++] = *q;
                    q++;
                }
                tid[ti] = 0;
                if (has_p) { q = skip_ws(q); if (*q == ')') q++; }
                append_ch(dst, &pos, maxn, mac_find(tid) >= 0 ? '1' : '0');
                p = q;
                continue;
            }
            if (cz_b_strcmp(id, "__LINE__") == 0) {
                append_udec(dst, &pos, maxn,
                            s_in_sp >= 0 ? s_in[s_in_sp].line_no : 0);
                continue;
            }
            if (cz_b_strcmp(id, "__FILE__") == 0) {
                append_ch(dst, &pos, maxn, '"');
                if (s_in_sp >= 0) {
                    append_str(dst, &pos, maxn, s_in[s_in_sp].fname);
                }
                append_ch(dst, &pos, maxn, '"');
                continue;
            }
            mi = mac_find(id);
            if (mi < 0 || mac_is_expanding(mi)) {
                append_str(dst, &pos, maxn, id);
                continue;
            }
            {
                signed char np = mac_get_nparams(mi);
                if (np < 0) {
                    char body[CPP_OUT_SZ];
                    char sub[CPP_OUT_SZ];
                    mac_get_body(mi, body, sizeof(body));
                    mac_set_expanding(mi, 1);
                    expand_text(body, sub, sizeof(sub), for_if);
                    mac_set_expanding(mi, 0);
                    append_str(dst, &pos, maxn, sub);
                } else {
                    const char *q = skip_ws(p);
                    if (*q != '(') {
                        append_str(dst, &pos, maxn, id);
                        continue;
                    }
                    q++;
                    {
                        char abuf[CPP_ARG_BUF];
                        char *args[CPP_MAX_PARAMS];
                        unsigned int apos = 0;
                        int na = 0, depth = 1, in_s = 0;
                        char tmp1[CPP_OUT_SZ], tmp2[CPP_OUT_SZ];

                        args[0] = abuf;
                        q = skip_ws(q);
                        if (*q == ')' && np == 0) {
                            q++;
                        } else {
                            while (*q && depth > 0) {
                                if (in_s) {
                                    if (*q == '\\' && q[1]) {
                                        if (apos + 1 < CPP_ARG_BUF) {
                                            abuf[apos++] = *q++;
                                        }
                                    } else if (*q == in_s) {
                                        in_s = 0;
                                    }
                                    if (apos + 1 < CPP_ARG_BUF) {
                                        abuf[apos++] = *q;
                                    }
                                    q++;
                                    continue;
                                }
                                if (*q == '"' || *q == '\'') {
                                    in_s = *q;
                                    if (apos + 1 < CPP_ARG_BUF) {
                                        abuf[apos++] = *q;
                                    }
                                    q++;
                                    continue;
                                }
                                if (*q == '(') depth++;
                                else if (*q == ')') {
                                    depth--;
                                    if (depth == 0) { q++; break; }
                                } else if (*q == ',' && depth == 1 &&
                                           na + 1 < CPP_MAX_PARAMS) {
                                    while (apos >
                                           (unsigned int)(args[na] - abuf) &&
                                           (abuf[apos - 1] == ' ' ||
                                            abuf[apos - 1] == '\t')) apos--;
                                    abuf[apos++] = 0;
                                    na++;
                                    q = skip_ws(q + 1);
                                    args[na] = abuf + apos;
                                    continue;
                                }
                                if (apos + 1 < CPP_ARG_BUF) abuf[apos++] = *q;
                                q++;
                            }
                            while (apos > (unsigned int)(args[na] - abuf) &&
                                   (abuf[apos - 1] == ' ' ||
                                    abuf[apos - 1] == '\t')) apos--;
                            abuf[apos] = 0;
                            na++;
                        }
                        while (na < np) args[na++] = "";
                        p = q;
                        mac_set_expanding(mi, 1);
                        subst_func_mac(mi, np, args, tmp1, sizeof(tmp1),
                                       for_if);
                        expand_text(tmp1, tmp2, sizeof(tmp2), for_if);
                        mac_set_expanding(mi, 0);
                        append_str(dst, &pos, maxn, tmp2);
                    }
                }
            }
            continue;
        }
        append_ch(dst, &pos, maxn, *p++);
    }
    dst[pos] = 0;
}

/* Full C89 #if constant expression evaluator */
static long if_cond(const char **pp);

static long if_primary(const char **pp)
{
    const char *p = skip_ws(*pp);
    long v = 0;

    if (*p == '(') {
        p++;
        v = if_cond(&p);
        p = skip_ws(p);
        if (*p == ')') p++;
        *pp = p;
        return v;
    }
    if (*p == '\'') {
        p++;
        if (*p == '\\' && p[1]) {
            p++;
            if (*p == 'n') v = 10;
            else if (*p == 'r') v = 13;
            else if (*p == 't') v = 9;
            else if (*p == '0') v = 0;
            else v = (unsigned char)*p;
            p++;
        } else if (*p) {
            v = (unsigned char)*p++;
        }
        if (*p == '\'') p++;
        *pp = p;
        return v;
    }
    if (*p >= '0' && *p <= '9') {
        unsigned long uv = 0;
        if (*p == '0' && (p[1] == 'x' || p[1] == 'X')) {
            p += 2;
            while ((*p >= '0' && *p <= '9') || (*p >= 'A' && *p <= 'F') ||
                   (*p >= 'a' && *p <= 'f')) {
                char c = cz_b_toupper(*p++);
                uv = (uv << 4) |
                     (unsigned long)(c <= '9' ? c - '0' : c - 'A' + 10);
            }
        } else if (*p == '0' && p[1] >= '0' && p[1] <= '7') {
            p++;
            while (*p >= '0' && *p <= '7') uv = (uv << 3) | (unsigned long)(*p++ - '0');
        } else {
            while (*p >= '0' && *p <= '9') {
                uv = uv * 10UL + (unsigned long)(*p++ - '0');
            }
        }
        while (*p == 'u' || *p == 'U' || *p == 'l' || *p == 'L') p++;
        *pp = p;
        return (long)uv;
    }
    if (is_id_start(*p)) {
        while (is_id_char(*p)) p++;
        *pp = p;
        return 0; /* Undefined identifiers evaluate to 0 in #if */
    }
    *pp = p;
    return 0;
}

static long if_unary(const char **pp)
{
    const char *p = skip_ws(*pp);
    if (*p == '!') { p++; *pp = p; return !if_unary(pp); }
    if (*p == '~') { p++; *pp = p; return ~if_unary(pp); }
    if (*p == '-') { p++; *pp = p; return -if_unary(pp); }
    if (*p == '+') { p++; *pp = p; return if_unary(pp); }
    return if_primary(pp);
}

static long if_mul(const char **pp)
{
    long v = if_unary(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        char op = *p;
        long r;
        if (op != '*' && op != '/' && op != '%') break;
        p++;
        r = if_unary(&p);
        *pp = p;
        if (op == '*') v *= r;
        else if (op == '/' && r != 0) v /= r;
        else if (op == '%' && r != 0) v %= r;
    }
    return v;
}

static long if_add(const char **pp)
{
    long v = if_mul(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        char op = *p;
        long r;
        if (op != '+' && op != '-') break;
        p++;
        r = if_mul(&p);
        *pp = p;
        v = (op == '+') ? (v + r) : (v - r);
    }
    return v;
}

static long if_shift(const char **pp)
{
    long v = if_add(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] == '<' && p[1] == '<') {
            p += 2; r = if_add(&p); *pp = p; v <<= (int)r;
        } else if (p[0] == '>' && p[1] == '>') {
            p += 2; r = if_add(&p); *pp = p; v >>= (int)r;
        } else break;
    }
    return v;
}

static long if_rel(const char **pp)
{
    long v = if_shift(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] == '<' && p[1] == '=') {
            p += 2; r = if_shift(&p); *pp = p; v = (v <= r);
        } else if (p[0] == '>' && p[1] == '=') {
            p += 2; r = if_shift(&p); *pp = p; v = (v >= r);
        } else if (p[0] == '<') {
            p++; r = if_shift(&p); *pp = p; v = (v < r);
        } else if (p[0] == '>') {
            p++; r = if_shift(&p); *pp = p; v = (v > r);
        } else break;
    }
    return v;
}

static long if_eq(const char **pp)
{
    long v = if_rel(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] == '=' && p[1] == '=') {
            p += 2; r = if_rel(&p); *pp = p; v = (v == r);
        } else if (p[0] == '!' && p[1] == '=') {
            p += 2; r = if_rel(&p); *pp = p; v = (v != r);
        } else break;
    }
    return v;
}

static long if_bit(const char **pp, char op)
{
    long v = (op == '&') ? if_eq(pp) :
             ((op == '^') ? if_bit(pp, '&') : if_bit(pp, '^'));
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (*p != op || p[1] == op) break;
        p++;
        r = (op == '&') ? if_eq(&p) :
            ((op == '^') ? if_bit(&p, '&') : if_bit(&p, '^'));
        *pp = p;
        if (op == '&') v &= r;
        else if (op == '^') v ^= r;
        else v |= r;
    }
    return v;
}

static long if_land(const char **pp)
{
    long v = if_bit(pp, '|');
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] != '&' || p[1] != '&') break;
        p += 2;
        r = if_bit(&p, '|');
        *pp = p;
        v = (v && r) ? 1 : 0;
    }
    return v;
}

static long if_lor(const char **pp)
{
    long v = if_land(pp);
    for (;;) {
        const char *p = skip_ws(*pp);
        long r;
        if (p[0] != '|' || p[1] != '|') break;
        p += 2;
        r = if_land(&p);
        *pp = p;
        v = (v || r) ? 1 : 0;
    }
    return v;
}

static long if_cond(const char **pp)
{
    long v = if_lor(pp);
    const char *p = skip_ws(*pp);
    if (*p == '?') {
        long t, e;
        p++;
        t = if_cond(&p);
        p = skip_ws(p);
        if (*p == ':') p++;
        e = if_cond(&p);
        *pp = p;
        return v ? t : e;
    }
    return v;
}

static long eval_if_expr(const char *expr)
{
    char exp[CPP_OUT_SZ];
    const char *p = exp;
    expand_text(expr, exp, sizeof(exp), 1);
    return if_cond(&p);
}

static void handle_directive(const char *p)
{
    char dir[20];
    unsigned int n = 0;

    p = skip_ws(p);
    while (is_id_char(*p)) {
        if (n + 1 < sizeof(dir)) dir[n++] = *p;
        p++;
    }
    dir[n] = 0;
    p = skip_ws(p);

    if (cz_b_strcmp(dir, "ifdef") == 0 || cz_b_strcmp(dir, "ifndef") == 0) {
        char id[CPP_NAME_MAX];
        unsigned int ni = 0;
        int par = is_active(), cond;
        while (is_id_char(*p)) {
            if (ni + 1 < CPP_NAME_MAX) id[ni++] = *p;
            p++;
        }
        id[ni] = 0;
        cond = (mac_find(id) >= 0);
        if (dir[2] == 'n') cond = !cond;
        if (s_if_sp < CPP_IF_DEPTH) {
            unsigned char st = (unsigned char)(par ? 1 : 0);
            if (par && cond) st |= (2 | 4);
            s_if_stk[s_if_sp++] = st;
        }
        return;
    }
    if (cz_b_strcmp(dir, "if") == 0) {
        int par = is_active();
        int cond = par ? (eval_if_expr(p) != 0) : 0;
        if (s_if_sp < CPP_IF_DEPTH) {
            unsigned char st = (unsigned char)(par ? 1 : 0);
            if (par && cond) st |= (2 | 4);
            s_if_stk[s_if_sp++] = st;
        }
        return;
    }
    if (cz_b_strcmp(dir, "elif") == 0) {
        if (s_if_sp > 0) {
            unsigned char st = s_if_stk[s_if_sp - 1];
            if ((st & 1) && !(st & 4) && eval_if_expr(p) != 0) {
                s_if_stk[s_if_sp - 1] = (unsigned char)(st | 2 | 4);
            } else {
                s_if_stk[s_if_sp - 1] = (unsigned char)(st & ~2);
            }
        }
        return;
    }
    if (cz_b_strcmp(dir, "else") == 0) {
        if (s_if_sp > 0) {
            unsigned char st = s_if_stk[s_if_sp - 1];
            if ((st & 1) && !(st & 4)) {
                s_if_stk[s_if_sp - 1] = (unsigned char)(st | 2 | 4);
            } else {
                s_if_stk[s_if_sp - 1] = (unsigned char)(st & ~2);
            }
        }
        return;
    }
    if (cz_b_strcmp(dir, "endif") == 0) {
        if (s_if_sp > 0) s_if_sp--;
        return;
    }
    if (!is_active()) return;

    if (cz_b_strcmp(dir, "define") == 0) {
        char name[CPP_NAME_MAX], pbuf[128], body[CPP_LINE_SZ];
        unsigned int ni = 0, pb = 0, bl;
        signed char np = -1;
        while (is_id_char(*p)) {
            if (ni + 1 < CPP_NAME_MAX) name[ni++] = *p;
            p++;
        }
        name[ni] = 0;
        if (!name[0]) return;
        if (*p == '(') {
            np = 0;
            p = skip_ws(p + 1);
            if (*p != ')') {
                for (;;) {
                    char pn[CPP_NAME_MAX];
                    unsigned int k = 0;
                    while (is_id_char(*p)) {
                        if (k + 1 < CPP_NAME_MAX) pn[k++] = *p;
                        p++;
                    }
                    pn[k] = 0;
                    if (k > 0 && np < CPP_MAX_PARAMS &&
                        pb + k + 1 < sizeof(pbuf)) {
                        unsigned int j;
                        for (j = 0; j <= k; j++) pbuf[pb++] = pn[j];
                        np++;
                    }
                    p = skip_ws(p);
                    if (*p == ',') { p = skip_ws(p + 1); continue; }
                    break;
                }
            }
            if (*p == ')') p++;
        }
        p = skip_ws(p);
        cz_b_strcpy(body, p, sizeof(body));
        bl = cz_b_strlen(body);
        while (bl > 0 && (body[bl - 1] == ' ' || body[bl - 1] == '\t')) {
            body[--bl] = 0;
        }
        mac_define(name, np, pbuf, pb, body);
        return;
    }
    if (cz_b_strcmp(dir, "undef") == 0) {
        char name[CPP_NAME_MAX];
        unsigned int ni = 0;
        while (is_id_char(*p)) {
            if (ni + 1 < CPP_NAME_MAX) name[ni++] = *p;
            p++;
        }
        name[ni] = 0;
        mac_undef(name);
        return;
    }
    if (cz_b_strcmp(dir, "include") == 0) {
        char inc[64];
        unsigned int ni = 0;
        int is_ang = 0;
        char endc = '"';
        if (*p == '<') { is_ang = 1; endc = '>'; p++; }
        else if (*p == '"') { p++; }
        else { cpp_err("bad #include"); return; }
        while (*p && *p != endc) {
            if (ni + 1 < sizeof(inc)) inc[ni++] = *p;
            p++;
        }
        inc[ni] = 0;
        if (open_include(inc, is_ang)) {
            emit_line_dir(1, s_in[s_in_sp].fname, 0);
        }
        return;
    }
    if (cz_b_strcmp(dir, "line") == 0) {
        unsigned int ln = 0;
        const char *q = p;
        while (*q >= '0' && *q <= '9') {
            ln = ln * 10 + (unsigned int)(*q - '0');
            q++;
        }
        q = skip_ws(q);
        if (s_in_sp >= 0) {
            if (ln > 0) s_in[s_in_sp].line_no = ln - 1;
            if (*q == '"') {
                unsigned int fn = 0;
                q++;
                while (*q && *q != '"') {
                    if (fn + 1 < 48) s_in[s_in_sp].fname[fn++] = *q;
                    q++;
                }
                s_in[s_in_sp].fname[fn] = 0;
            }
        }
        out_puts("#line ");
        out_puts(p);
        return;
    }
    if (cz_b_strcmp(dir, "asm") == 0 || cz_b_strcmp(dir, "endasm") == 0) {
        out_putc('#'); out_puts(dir);
    }
}

static void add_cli_define(const char *spec)
{
    char name[CPP_NAME_MAX];
    unsigned int i = 0;
    const char *val = "1";
    while (spec[i] && spec[i] != '=') {
        if (i + 1 < CPP_NAME_MAX) name[i] = spec[i];
        i++;
    }
    name[i < CPP_NAME_MAX ? i : CPP_NAME_MAX - 1] = 0;
    if (spec[i] == '=') val = spec + i + 1;
    if (name[0]) mac_define(name, -1, 0, 0, val);
}

static int has_unclosed_fn_mac(const char *s)
{
    const char *p = s;
    if (!s_has_fn_mac) return 0;
    {
        int has_lp = 0;
        const char *q = s;
        while (*q) {
            if (*q == '(') { has_lp = 1; break; }
            q++;
        }
        if (!has_lp) return 0;
    }
    while (*p) {
        if (*p == '"' || *p == '\'') {
            char q = *p++;
            while (*p && *p != q) {
                if (*p == '\\' && p[1]) p++;
                p++;
            }
            if (*p) p++;
            continue;
        }
        if (is_id_start(*p)) {
            char id[CPP_NAME_MAX];
            unsigned int ni = 0;
            int mi;
            while (is_id_char(*p)) {
                if (ni + 1 < CPP_NAME_MAX) id[ni++] = *p;
                p++;
            }
            id[ni] = 0;
            mi = mac_find(id);
            if (mi >= 0 && mac_get_nparams(mi) >= 0) {
                const char *q = skip_ws(p);
                if (*q == '(') {
                    int depth = 1, ins = 0;
                    q++;
                    while (*q && depth > 0) {
                        if (ins) {
                            if (*q == '\\' && q[1]) q++;
                            else if (*q == ins) ins = 0;
                        } else if (*q == '"' || *q == '\'') {
                            ins = *q;
                        } else if (*q == '(') {
                            depth++;
                        } else if (*q == ')') {
                            depth--;
                        }
                        q++;
                    }
                    if (depth > 0) return 1;
                }
            }
            continue;
        }
        p++;
    }
    return 0;
}

static unsigned char parse_u8_dec(const char *s)
{
    unsigned int v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10U + (unsigned int)(*s++ - '0');
        if (v > 255U) v = 255U;
    }
    return (unsigned char)v;
}

static void add_inc_dir(const char *d)
{
    if (s_inc_dir_cnt < CPP_MAX_IDIRS && d && d[0]) {
        cz_b_strcpy(s_inc_dirs[s_inc_dir_cnt], d, CPP_DIR_MAX);
        s_inc_dir_cnt++;
    }
}

static int run_sezcpp(int argc, char **argv)
{
    const char *in_p = 0, *out_p = 0;
    int z180 = 0, i;
    unsigned int k;

    s_mac_cnt = 0; s_pool_used = 0; s_in_sp = -1;
    s_if_sp = 0; s_in_block_cmt = 0; s_sync_line = 0; s_err_cnt = 0;
    s_inc_dir_cnt = 0; s_base_dir[0] = 0; s_cli_def_cnt = 0;
    s_mem_policy = CZ_MEM_AUTO; s_req_banks = 0; s_mem_map = 0;
    s_far_active = 0; s_far_pbnk = 1; s_far_poff = 0; s_far_pbnk_max = 1;
    for (k = 0; k < CPP_HASH_SZ; k++) s_mac_head[k] = 0xFFFFU;
    for (k = 0; k < 256; k++) s_mac_bloom[k] = 0;
    s_has_fn_mac = 0;

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-v") == 0 ||
                cz_b_stricmp(a, "--version") == 0) {
#ifdef __CPM__
                cz_con_puts("SEZCPP.COM ");
#else
                cz_con_puts("sezcpp ");
#endif
                cz_con_puts(SECZ80_VER_STR);
                cz_con_putc('\n');
                return 0;
            }
            if (cz_b_stricmp(a, "-mauto") == 0) {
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
                    cz_con_puts("SEZCPP: -MBANKS requires >= 2\n");
                    return 1;
                }
            } else if (cz_b_stricmp(a, "-mz180") == 0 ||
                       cz_b_stricmp(a, "-z180") == 0) {
                z180 = 1;
            } else if (cz_b_stricmp(a, "-mz80") == 0 ||
                       cz_b_stricmp(a, "-z80") == 0) {
                z180 = 0;
            } else if (cz_b_stricmp(a, "-o") == 0 && i + 1 < argc) {
                out_p = argv[++i];
            } else if (cz_b_stricmp(a, "-I") == 0 && i + 1 < argc) {
                add_inc_dir(argv[++i]);
            } else if (cz_b_stricmp(a, "-D") == 0 && i + 1 < argc) {
                if (s_cli_def_cnt < CPP_MAX_CDEFS) {
                    s_cli_defs[s_cli_def_cnt++] = argv[++i];
                }
            } else if ((a[1] == 'D' || a[1] == 'd') && a[2]) {
                if (s_cli_def_cnt < CPP_MAX_CDEFS) {
                    s_cli_defs[s_cli_def_cnt++] = a + 2;
                }
            } else if ((a[1] == 'I' || a[1] == 'i') && a[2]) {
                add_inc_dir(a + 2);
            }
        } else if (!in_p) in_p = a;
        else if (!out_p) out_p = a;
    }

    cz_far_probe(&s_far_info, s_req_banks);
    if (s_mem_map || (in_p && out_p)) {
        cz_far_print_probe("SEZCPP", &s_far_info, s_mem_policy,
                           CPP_TPA_MACS, CPP_FAR_MACS,
                           s_far_info.max_banks);
    }
    if (s_mem_map) {
        cz_far_host_free();
        return 0;
    }
    if (!in_p || !out_p) {
        cz_con_puts("Usage: SEZCPP [-MAUTO|-MFAR|-MTPA] [-MBANKS N] [-MMAP] "
                    "[-I dir] [-D S[=V]] [-Z180] IN.C OUT.I\n");
        cz_far_host_free();
        return 1;
    }
    if (s_mem_policy == CZ_MEM_FAR) {
        if (!s_far_info.safe_ok || s_far_info.max_banks < 2) {
            cz_con_puts("SEZCPP: -MFAR requires >=2 safe AppFar banks\n");
            cz_far_host_free();
            return 1;
        }
        if (!cpp_far_activate()) {
            cz_far_host_free();
            return 1;
        }
    }

    mac_define("__SECZ80__", -1, 0, 0, "1");
    mac_define("__CPM__", -1, 0, 0, "1");
    mac_define(z180 ? "__Z180__" : "__Z80__", -1, 0, 0, "1");
    for (k = 0; k < s_cli_def_cnt; k++) add_cli_define(s_cli_defs[k]);

    extract_dir(in_p, s_base_dir, CPP_DIR_MAX);
    if (!push_file(in_p)) {
#ifdef __CPM__
        static const char * const hal_a[4][2] = {
            { "HAL_CPM_.C", "HAL_CON.C" },
            { "HAL_CP_1.C", "HAL_KBD.C" },
            { "HAL_CP_2.C", "HAL_MEM.C" },
            { "HAL_CP_3.C", "HAL_STOR.C" }
        };
        const char *bn = inc_basename(in_p);
        unsigned int ai;
        int opened = 0;
        for (ai = 0; ai < 4 && !opened; ai++) {
            const char *alt = 0;
            if (cz_b_stricmp(bn, hal_a[ai][0]) == 0) alt = hal_a[ai][1];
            else if (cz_b_stricmp(bn, hal_a[ai][1]) == 0) alt = hal_a[ai][0];
            if (alt) {
                opened = s_base_dir[0] ? try_open_dir_file(s_base_dir, alt)
                                       : push_file(alt);
            }
        }
        if (!opened) {
#endif
        cz_con_puts("SEZCPP: cannot open input\n");
        cz_far_host_free();
        return 1;
#ifdef __CPM__
        }
#endif
    }
    if (!czf_open_w(&s_out, out_p)) {
        czf_close(&s_in[0].f, 0);
        cz_con_puts("SEZCPP: cannot create output\n");
        cz_far_host_free();
        return 1;
    }

    emit_line_dir(1, s_in[0].fname, 1);

    while (read_logical_line(s_line, sizeof(s_line))) {
        const char *p = skip_ws(s_line);
        if (*p == '#') {
            handle_directive(p + 1);
            out_putc('\n');
        } else if (is_active()) {
            unsigned int extra_nl = 0;
            while (has_unclosed_fn_mac(s_line)) {
                unsigned int clen = cz_b_strlen(s_line);
                if (clen + 4 >= sizeof(s_line)) break;
                s_line[clen] = ' ';
                if (!read_logical_line(s_line + clen + 1,
                                       sizeof(s_line) - clen - 1)) {
                    s_line[clen] = 0;
                    break;
                }
                extra_nl++;
            }
            expand_text(s_line, s_out_line, sizeof(s_out_line), 0);
            out_puts(s_out_line);
            out_putc('\n');
            while (extra_nl--) out_putc('\n');
        } else {
            out_putc('\n');
        }
        if (s_sync_line && s_in_sp >= 0) {
            s_sync_line = 0;
            emit_line_dir(s_in[s_in_sp].line_no + 1,
                          s_in[s_in_sp].fname, 1);
        }
    }

    while (s_in_sp >= 0) czf_close(&s_in[s_in_sp--].f, 0);
    if (!czf_close(&s_out, 0x1A)) {
        cz_con_puts("SEZCPP: write error (disk full?)\n");
        cz_far_host_free();
        return 1;
    }

    if (s_err_cnt > 0) {
        cz_con_puts("SEZCPP: preprocessing failed.\n");
        cz_far_host_free();
        return 1;
    }
    cz_con_puts("SEZCPP: OK -> ");
    cz_con_puts(out_p);
    cz_con_puts(" (");
    cz_con_udec(s_mac_cnt);
    cz_con_puts(" macros, ");
    if (s_far_active) {
        cz_con_puts("FarRAM ");
        cz_con_udec((unsigned int)s_far_pbnk_max + 1U);
        cz_con_puts(" banks)\n");
    } else {
        cz_con_puts("TPA)\n");
    }
    cz_far_host_free();
    return 0;
}

#ifdef __CPM__
static char s_cmd[130];
static char *s_av[20];
int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd, s_av, 20);
    int rc = run_sezcpp(ac, s_av);
    if (rc != 0) czf_erase("A:$$$.SUB");
    return rc;
}
#else
int main(int argc, char **argv)
{
    return run_sezcpp(argc - 1, argv + 1);
}
#endif
