/*
 * czld_main.c - Multi-Module Relocating Linker for CZ01/SEZAR (SEZLD/SEZLD.COM)
 * Links .OBJ modules and .LIB archives with dead-code stripping.
 * Outputs CP/M .COM, CP/M 3 / SE.COM .PRL (-prl), and optional .MAP (-m).
 */

#include "cz80_obj.h"
#include "cz80_far.h"
#include "cz80_ver.h"

#define LD_GSYM_HASH   64U
#define LD_FAR_GSYMS   1024U
#define ST_FAR_CHKS    1024U
#ifdef __CPM__
#ifdef __SECZ80__
#define LD_FAST        __fastcall
#else
#define LD_FAST        __z88dk_fastcall
#endif
#define LD_MAX_CODE    12288
#define LD_TPA_GSYMS   64U
#define LD_MAX_MSYMS   256
#define LD_MAX_ARSYMS  48
#define LD_MAX_INPUTS  32
#define LD_MAX_ARCH    128
#define ST_TPA_CHKS    64U
#define ST_MAX_MODS    64
#define LD_RSP_SZ      512U
#else
#define LD_FAST
#define LD_MAX_CODE    131072
#define LD_MAX_DATA    32768
#define LD_TPA_GSYMS   4096U
#define LD_MAX_MSYMS   2048
#define LD_MAX_ARSYMS  1024
#define LD_MAX_RELS    32768
#define LD_MAX_CHUNKS  2048
#define LD_MAX_INPUTS  64
#define LD_MAX_ARCH    256
#define ST_TPA_CHKS    2048U
#define ST_MAX_MODS    256
#define LD_RSP_SZ      4096U
#endif

typedef struct {
    unsigned char sec;
    unsigned char flags;
    unsigned int  val;       /* gsym idx (GLOBAL/EXTERN) or sec off (LOCAL) */
} LdMSym;

typedef struct {
    char           name[CZ_SYM_NAME_MAX];
    unsigned short val;       /* section offset during load; final addr later */
    unsigned short next_h;    /* hash bucket chain (0xFFFF = end) */
    unsigned char  sec;
    unsigned char  defined;
    unsigned char  referenced;
    unsigned char  pad;
} GSym;

#ifndef __CPM__
typedef struct {
    unsigned char info;      /* b0..1:sec, b2..3:type, b4:glob, b5..7:lsec */
    unsigned int  off;       /* offset in combined CODE or DATA */
    unsigned int  target;    /* gsym idx OR local section offset */
} LdRel;

#define LR_SEC(r)   ((r)->info & 3)
#define LR_TYPE(r)  (((r)->info >> 2) & 3)
#define LR_GLOB(r)  (((r)->info >> 4) & 1)
#define LR_LSEC(r)  (((r)->info >> 5) & 7)
#define LR_MKINFO(s, t, g, ls) \
    ((unsigned char)(((s) & 3) | (((t) & 3) << 2) | \
                     (((g) & 1) << 4) | (((ls) & 7) << 5)))
#define LR_CLR_TYPE(r) ((r)->info &= (unsigned char)~0x0CU)

typedef struct {
    unsigned int  orig_off;
    unsigned int  old_off;
    unsigned int  size;
    unsigned int  new_off;
    unsigned int  bank_off;
    unsigned char live;
    unsigned char gc_ok;
    unsigned char banked;
    unsigned char bank_id;
} LdChunk;
#endif

typedef struct {
    unsigned short orig_off;
    unsigned short size;
    unsigned short new_off;
    unsigned char  flags;     /* b0: live, b1: gc_ok */
    unsigned char  pad;
} StChunk;

typedef struct {
    unsigned char in_idx;    /* input idx, or 0xFF for auto LIBFLOAT */
    unsigned char mem_idx;   /* 0xFF if explicit .OBJ, else archive member */
    unsigned int  cbase;
    unsigned int  dbase;
    unsigned int  bbase;
    unsigned int  code_sz;
    unsigned int  data_sz;
    unsigned int  chk_start;
    unsigned int  chk_cnt;
} StMod;

#ifndef __CPM__
typedef struct {
    LdRel         rels[LD_MAX_RELS];
    LdChunk       chunks[LD_MAX_CHUNKS];
} LdRamMeta;
#endif

typedef struct {
    StChunk       chks[ST_TPA_CHKS];
    StMod         mods[ST_MAX_MODS];
} LdStMeta;

static unsigned char s_code[LD_MAX_CODE];
#ifndef __CPM__
static unsigned char s_data[LD_MAX_DATA];
#endif
static GSym           s_gsyms[LD_TPA_GSYMS];
static unsigned short s_gsym_head[LD_GSYM_HASH];
static GSym           s_cur_gsym;
static GSym           s_cur_gsym2;
static StChunk        s_cur_chk;
static CzFarInfo      s_ld_far;
static unsigned char  s_ld_mem_policy = CZ_MEM_AUTO;
static unsigned char  s_ld_far_active = 0;
static unsigned char  s_ld_req_banks = 0;
static unsigned char  s_ld_mem_map = 0;
static char           s_rsp_buf[LD_RSP_SZ];
static unsigned int   s_rsp_used = 0;
#ifndef __CPM__
static union {
    LdRamMeta     ram;
    LdStMeta      st;
} s_meta_u;
#define s_rels    s_meta_u.ram.rels
#define s_chunks  s_meta_u.ram.chunks
#define s_st_chks s_meta_u.st.chks
#define s_st_mods s_meta_u.st.mods
static unsigned char s_arch_pulled[LD_MAX_ARCH];
#else
static LdStMeta      s_st_meta;
#define s_st_chks s_st_meta.chks
#define s_st_mods s_st_meta.mods
#endif
static unsigned int  s_st_chk_cnt = 0;
static unsigned int  s_st_mod_cnt = 0;
static unsigned char s_st_chk_ovf = 0;
static unsigned char s_force_stream = 0;
#define ST_PRL_BMP_MAX 4096U
static unsigned char s_st_prl_bmp[ST_PRL_BMP_MAX];
static unsigned int  s_st_pcaps = 0;
static unsigned int  s_st_pvec_off[2];
static unsigned int  s_st_pvec_val[2];

/* Non-overlapping lifetime overlays keep SEZLD.COM CCP headroom ample */
static union {
    LdMSym        msyms[LD_MAX_MSYMS];
    CzObjSym      ar_syms[LD_MAX_ARSYMS];
#ifndef __CPM__
    unsigned char prl_bmp[(LD_MAX_CODE + LD_MAX_DATA + 7) / 8];
#endif
} s_sym_u;
#define s_msyms   s_sym_u.msyms
#define s_ar_syms s_sym_u.ar_syms
#ifndef __CPM__
#define s_prl_bmp s_sym_u.prl_bmp
#endif

static unsigned int  s_code_sz = 0;
static unsigned int  s_data_sz = 0;
static unsigned int  s_bss_sz = 0;
static unsigned int  s_gsym_cnt = 0;
static unsigned int  s_mod_cnt = 0;
static unsigned int  s_org = 0x0100;
static unsigned char s_emit_prl = 0;
static unsigned char s_emit_ovl = 0;
static unsigned char s_emit_map = 0;
static unsigned char s_emit_dbg = 0;
static unsigned char s_gc_sections = 1;
static unsigned int  s_gc_bytes = 0;
static unsigned int  s_gc_cnt = 0;
static unsigned int  s_err_cnt = 0;
static unsigned char s_has_caps_ov = 0;
static unsigned int  s_prl_caps = 0x0001;
#ifndef __CPM__
static unsigned int  s_rel_cnt = 0;
static unsigned int  s_chk_cnt = 0;
static unsigned char s_has_dbg = 0;
static unsigned char s_has_banked = 0;
static unsigned char s_chk_ovf = 0;
static unsigned int  s_bnk_cfg_off = 0;
static unsigned int  s_bnk_cnt = 0;
static unsigned int  s_in_cbase[LD_MAX_INPUTS];
#endif

static unsigned int rd_u16(const unsigned char *p) LD_FAST
{
    return (unsigned int)p[0] | ((unsigned int)p[1] << 8);
}

static void wr_u16(unsigned char *p, unsigned int v)
{
    p[0] = (unsigned char)(v & 0xFF);
    p[1] = (unsigned char)((v >> 8) & 0xFF);
}

static unsigned int gsym_hash(const char *s) LD_FAST
{
    unsigned int h = 0;
    while (*s) h = ((h << 2) + h) ^ (unsigned char)*s++;
    return h & (LD_GSYM_HASH - 1U);
}

static int ld_far_activate(void)
{
    if (s_ld_far_active) return 1;
    if (s_ld_mem_policy == CZ_MEM_TPA) return 0;
    if (!s_ld_far.safe_ok || s_ld_far.max_banks < 2) return 0;
    cz_far_print_activate("SEZLD", &s_ld_far, 1, 1);
    if (s_gsym_cnt > 0) {
        cz_far_write(&s_ld_far, 0, 0, s_gsyms,
                     s_gsym_cnt * (unsigned int)sizeof(GSym));
    }
    if (s_st_chk_cnt > 0) {
        cz_far_write(&s_ld_far, 1, 0, s_st_chks,
                     s_st_chk_cnt * (unsigned int)sizeof(StChunk));
    }
    s_ld_far_active = 1;
    return 1;
}

static GSym *gsym_load(unsigned int idx) LD_FAST
{
    if (!s_ld_far_active) return &s_gsyms[idx];
    cz_far_read(&s_ld_far, 0, idx * (unsigned int)sizeof(GSym),
                &s_cur_gsym, (unsigned int)sizeof(GSym));
    return &s_cur_gsym;
}

static GSym *gsym_load2(unsigned int idx) LD_FAST
{
    if (!s_ld_far_active) return &s_gsyms[idx];
    cz_far_read(&s_ld_far, 0, idx * (unsigned int)sizeof(GSym),
                &s_cur_gsym2, (unsigned int)sizeof(GSym));
    return &s_cur_gsym2;
}

static void gsym_save(unsigned int idx) LD_FAST
{
    if (s_ld_far_active) {
        cz_far_write(&s_ld_far, 0, idx * (unsigned int)sizeof(GSym),
                     &s_cur_gsym, (unsigned int)sizeof(GSym));
    }
}

static void gsym_mark_ref(unsigned int idx) LD_FAST
{
    GSym *g = gsym_load(idx);
    if (!g->referenced) {
        g->referenced = 1;
        gsym_save(idx);
    }
}

static StChunk *st_chk_load(unsigned int idx) LD_FAST
{
    if (!s_ld_far_active) return &s_st_chks[idx];
    cz_far_read(&s_ld_far, 1, idx * (unsigned int)sizeof(StChunk),
                &s_cur_chk, (unsigned int)sizeof(StChunk));
    return &s_cur_chk;
}

static void st_chk_save(unsigned int idx) LD_FAST
{
    if (s_ld_far_active) {
        cz_far_write(&s_ld_far, 1, idx * (unsigned int)sizeof(StChunk),
                     &s_cur_chk, (unsigned int)sizeof(StChunk));
    }
}

static int gsym_find(const char *name)
{
    unsigned int i = s_gsym_head[gsym_hash(name)];
    while (i != 0xFFFFU) {
        GSym *gs = gsym_load(i);
        if (cz_b_strcmp(gs->name, name) == 0) return (int)i;
        i = gs->next_h;
    }
    return -1;
}

static int gsym_get(const char *name)
{
    int idx = gsym_find(name);
    unsigned int h;
    GSym *gs;
    if (idx >= 0) return idx;
    if (!s_ld_far_active && s_gsym_cnt >= LD_TPA_GSYMS) {
        if (!ld_far_activate()) {
            cz_con_puts("SEZLD: global symbol table full\n");
            s_err_cnt++;
            return 0;
        }
    }
    if (s_gsym_cnt >= (s_ld_far_active ? LD_FAR_GSYMS : LD_TPA_GSYMS)) {
        cz_con_puts("SEZLD: global symbol table full\n");
        s_err_cnt++;
        return 0;
    }
    h = gsym_hash(name);
    idx = (int)s_gsym_cnt++;
    gs = s_ld_far_active ? &s_cur_gsym : &s_gsyms[idx];
    cz_b_strcpy(gs->name, name, CZ_SYM_NAME_MAX);
    gs->sec = CZ_SEC_UNDEF;
    gs->defined = 0;
    gs->referenced = 0;
    gs->val = 0;
    gs->next_h = s_gsym_head[h];
    gs->pad = 0;
    gsym_save((unsigned int)idx);
    s_gsym_head[h] = (unsigned short)idx;
    return idx;
}

static int skip_n(CzFile *f, unsigned int n)
{
#ifdef __CPM__
    unsigned int av;
    if (!f->open || f->eof) return (n == 0);
    if (n == 0) return 1;
    av = (f->pos < 128) ? (unsigned int)(128 - f->pos) : 0;
    if (n <= av) {
        f->pos = (unsigned char)(f->pos + n);
        return 1;
    }
    n -= av;
    f->rec += (n >> 7);
    f->pos = 128;
    n &= 127;
    if (n > 0) {
        if (czf_getc(f) < 0) return 0;
        f->pos = (unsigned char)n;
    }
    return 1;
#else
    if (!f->open || !f->fp) return 0;
    if (n == 0) return 1;
    return fseek(f->fp, (long)n, SEEK_CUR) == 0 ? 1 : 0;
#endif
}

static int read_obj_hdr(CzFile *f, CzObjHdr *oh)
{
    unsigned char h[CZ_OBJ_HDR_SZ];
    if (!czf_read(f, h, CZ_OBJ_HDR_SZ)) return 0;
    if (h[0] != CZ_OBJ_MAGIC0 || h[1] != CZ_OBJ_MAGIC1 ||
        h[2] != CZ_OBJ_MAGIC2 || h[3] != CZ_OBJ_MAGIC3) {
        return 0;
    }
    oh->flags   = rd_u16(h + 4);
    oh->code_sz = rd_u16(h + 6);
    oh->data_sz = rd_u16(h + 8);
    oh->bss_sz  = rd_u16(h + 10);
    oh->sym_cnt = rd_u16(h + 12);
    oh->rel_cnt = rd_u16(h + 14);
    return 1;
}

static void bind_one_sym(unsigned int idx, const char *name,
                         unsigned char sec, unsigned char flg,
                         unsigned int val, unsigned int cbase,
                         unsigned int dbase, unsigned int bbase)
{
    LdMSym *lm = &s_msyms[idx];
    lm->sec = sec;
    lm->flags = flg;
    if (flg == CZ_SYM_GLOBAL) {
        int gi = gsym_get(name);
        GSym *gs = gsym_load((unsigned int)gi);
        lm->val = (unsigned int)gi;
        if (gs->defined) {
            cz_con_puts("SEZLD: duplicate symbol: ");
            cz_con_puts(name);
            cz_con_putc('\n');
            s_err_cnt++;
        } else {
            gs->defined = 1;
            gs->sec = sec;
            if (sec == CZ_SEC_CODE) gs->val = (unsigned short)(cbase + val);
            else if (sec == CZ_SEC_DATA) gs->val = (unsigned short)(dbase + val);
            else if (sec == CZ_SEC_BSS) gs->val = (unsigned short)(bbase + val);
            else gs->val = (unsigned short)val;
            gsym_save((unsigned int)gi);
        }
    } else if (flg == CZ_SYM_EXTERN) {
        int gi = gsym_get(name);
        gsym_mark_ref((unsigned int)gi);
        lm->val = (unsigned int)gi;
    } else {
        lm->val = val;
    }
}

static int read_obj_syms_direct(CzFile *f, unsigned int cnt,
                                unsigned int cbase, unsigned int dbase,
                                unsigned int bbase)
{
    unsigned int i, j;
    unsigned char sb[CZ_OBJ_SYM_SZ];
    char nm[CZ_SYM_NAME_MAX];
    if (cnt > LD_MAX_MSYMS) {
        cz_con_puts("SEZLD: module symbol table too large\n");
        s_err_cnt++;
        return 0;
    }
    for (i = 0; i < cnt; i++) {
        if (!czf_read(f, sb, CZ_OBJ_SYM_SZ)) return 0;
        for (j = 0; j < CZ_SYM_NAME_MAX; j++) nm[j] = (char)sb[j];
        nm[CZ_SYM_NAME_MAX - 1] = 0;
        bind_one_sym(i, nm, sb[CZ_SYM_NAME_MAX], sb[CZ_SYM_NAME_MAX + 1],
                     rd_u16(sb + CZ_SYM_NAME_MAX + 2), cbase, dbase, bbase);
    }
    return 1;
}

static int read_ar_syms(CzFile *f, unsigned int cnt)
{
    unsigned int i, j;
    unsigned char sb[CZ_OBJ_SYM_SZ];
    if (cnt > LD_MAX_ARSYMS) {
        cz_con_puts("SEZLD: archive symbol table too large\n");
        s_err_cnt++;
        return 0;
    }
    for (i = 0; i < cnt; i++) {
        CzObjSym *as = &s_ar_syms[i];
        if (!czf_read(f, sb, CZ_OBJ_SYM_SZ)) return 0;
        for (j = 0; j < CZ_SYM_NAME_MAX; j++) as->name[j] = (char)sb[j];
        as->name[CZ_SYM_NAME_MAX - 1] = 0;
        as->sec   = sb[CZ_SYM_NAME_MAX];
        as->flags = sb[CZ_SYM_NAME_MAX + 1];
        as->val   = rd_u16(sb + CZ_SYM_NAME_MAX + 2);
    }
    return 1;
}

#ifndef __CPM__
static int commit_obj_stream(CzFile *f, const CzObjHdr *oh)
{
    unsigned int cbase = s_code_sz;
    unsigned int dbase = s_data_sz;
    unsigned int bbase = s_bss_sz;
    unsigned int i;

    /* Load relocations and bind immediately to global or local section */
    for (i = 0; i < oh->rel_cnt; i++) {
        unsigned char rb[CZ_OBJ_REL_SZ];
        unsigned char rsec, rtype;
        unsigned int roff, rsym;
        LdMSym *ms;
        LdRel *lr;

        if (!czf_read(f, rb, CZ_OBJ_REL_SZ)) return 0;
        if (s_rel_cnt >= LD_MAX_RELS) {
            cz_con_puts("SEZLD: reloc table full\n");
            s_err_cnt++;
            return 0;
        }
        rsec = rb[0]; rtype = rb[1];
        roff = rd_u16(rb + 2);
        rsym = rd_u16(rb + 4);
        if (rsym >= oh->sym_cnt) continue;
        ms = &s_msyms[rsym];

        lr = &s_rels[s_rel_cnt++];
        lr->off = (rsec == CZ_SEC_CODE ? cbase : dbase) + roff;
        if (ms->flags == CZ_SYM_GLOBAL || ms->flags == CZ_SYM_EXTERN) {
            gsym_mark_ref(ms->val);
            lr->info = LR_MKINFO(rsec, rtype, 1, 0);
            lr->target = ms->val;
        } else {
            lr->info = LR_MKINFO(rsec, rtype, 0, ms->sec);
            if (ms->sec == CZ_SEC_CODE) lr->target = cbase + ms->val;
            else if (ms->sec == CZ_SEC_DATA) lr->target = dbase + ms->val;
            else if (ms->sec == CZ_SEC_BSS) lr->target = bbase + ms->val;
            else lr->target = ms->val;
        }
    }

    /* Record CODE/BANK sub-section chunks for section-level GC & banking */
    if (oh->flags & CZ_FLG_GC) {
        unsigned int nchk = 0, cur = cbase;
        if (!czf_read_u16(f, &nchk)) return 0;
        for (i = 0; i < nchk; i++) {
            unsigned int cw = 0, csz;
            unsigned char bnk;
            if (!czf_read_u16(f, &cw)) return 0;
            bnk = (unsigned char)((cw & 0x8000U) ? 1 : 0);
            csz = cw & 0x7FFFU;
            if (csz == 0) continue;
            if (bnk) s_has_banked = 1;
            if (s_chk_cnt < LD_MAX_CHUNKS) {
                LdChunk *ck = &s_chunks[s_chk_cnt++];
                ck->orig_off = cur;
                ck->old_off = cur;
                ck->size = csz;
                ck->new_off = cur;
                ck->bank_off = 0;
                ck->live = 1;
                ck->gc_ok = 1;
                ck->banked = bnk;
                ck->bank_id = 0;
            } else {
                s_chk_ovf = 1;
            }
            cur += csz;
        }
    } else if (oh->code_sz > 0) {
        if (s_chk_cnt < LD_MAX_CHUNKS) {
            LdChunk *ck = &s_chunks[s_chk_cnt++];
            ck->orig_off = cbase;
            ck->old_off = cbase;
            ck->size = oh->code_sz;
            ck->new_off = cbase;
            ck->bank_off = 0;
            ck->live = 1;
            ck->gc_ok = 0;
            ck->banked = 0;
            ck->bank_id = 0;
        } else {
            s_chk_ovf = 1;
        }
    }
    if (oh->flags & CZ_FLG_DBG) {
        unsigned int dlen = 0;
        s_has_dbg = 1;
        if (!czf_read_u16(f, &dlen) || !skip_n(f, dlen)) return 0;
    }

    s_code_sz += oh->code_sz;
    s_data_sz += oh->data_sz;
    s_bss_sz  += oh->bss_sz;
    s_mod_cnt++;
    return 1;
}

static int load_obj_stream(CzFile *f, const CzObjHdr *oh)
{
    if (s_code_sz + oh->code_sz > LD_MAX_CODE ||
        s_data_sz + oh->data_sz > LD_MAX_DATA) {
        cz_con_puts("SEZLD: image buffer overflow\n");
        s_err_cnt++;
        return 0;
    }
    if (!czf_read(f, s_code + s_code_sz, oh->code_sz)) return 0;
    if (!czf_read(f, s_data + s_data_sz, oh->data_sz)) return 0;
    if (!read_obj_syms_direct(f, oh->sym_cnt, s_code_sz,
                              s_data_sz, s_bss_sz)) return 0;
    return commit_obj_stream(f, oh);
}

#endif

static int has_unresolved(void)
{
    unsigned int i;
    for (i = 0; i < s_gsym_cnt; i++) {
        GSym *gs = gsym_load(i);
        if (gs->referenced && !gs->defined) {
            if (cz_b_strcmp(gs->name, "__code_end") == 0 ||
                cz_b_strcmp(gs->name, "__data_end") == 0 ||
                cz_b_strcmp(gs->name, "__bss_start") == 0 ||
                cz_b_strcmp(gs->name, "__bss_end") == 0 ||
                cz_b_strcmp(gs->name, "__bss_size") == 0) {
                continue;
            }
            return 1;
        }
    }
    return 0;
}

#ifndef __CPM__
static int load_obj_file(const char *path)
{
    CzFile f;
    CzObjHdr oh;
    int ok;

    if (!czf_open_r(&f, path)) {
        cz_con_puts("SEZLD: cannot open: ");
        cz_con_puts(path);
        cz_con_putc('\n');
        s_err_cnt++;
        return 0;
    }
    if (!read_obj_hdr(&f, &oh)) {
        czf_close(&f, 0);
        return 0;
    }
    ok = load_obj_stream(&f, &oh);
    czf_close(&f, 0);
    return ok;
}

static int archive_pass(const char *path, int *pulled_any)
{
    CzFile f;
    unsigned char hdr[CZ_AR_HDR_SZ];
    unsigned int mod_cnt, i;

    if (!has_unresolved()) return 1;
    if (!czf_open_r(&f, path)) return 0;
    if (!czf_read(&f, hdr, CZ_AR_HDR_SZ) ||
        hdr[0] != CZ_AR_MAGIC0 || hdr[1] != CZ_AR_MAGIC1 ||
        hdr[2] != CZ_AR_MAGIC2 || hdr[3] != CZ_AR_MAGIC3) {
        czf_close(&f, 0);
        return 0;
    }
    mod_cnt = rd_u16(hdr + 4);
    if (mod_cnt > LD_MAX_ARCH) mod_cnt = LD_MAX_ARCH;

    for (i = 0; i < mod_cnt; i++) {
        unsigned char mhdr[CZ_AR_MEM_SZ];
        unsigned int msz;
        CzObjHdr oh;
        int needed = 0, fits;
        unsigned int j;

        if (!czf_read(&f, mhdr, CZ_AR_MEM_SZ)) break;
        msz = rd_u16(mhdr + 16);
        if (s_arch_pulled[i]) {
            if (!skip_n(&f, msz)) break;
            continue;
        }
        if (!read_obj_hdr(&f, &oh)) break;
        fits = (s_code_sz + oh.code_sz <= LD_MAX_CODE &&
                s_data_sz + oh.data_sz <= LD_MAX_DATA);
        if (fits) {
            if (!czf_read(&f, s_code + s_code_sz, oh.code_sz)) break;
            if (!czf_read(&f, s_data + s_data_sz, oh.data_sz)) break;
        } else {
            if (!skip_n(&f, oh.code_sz) || !skip_n(&f, oh.data_sz)) break;
        }
        if (!read_ar_syms(&f, oh.sym_cnt)) break;

        for (j = 0; j < oh.sym_cnt; j++) {
            CzObjSym *as = &s_ar_syms[j];
            if (as->flags == CZ_SYM_GLOBAL) {
                int gi = gsym_find(as->name);
                if (gi >= 0) {
                    GSym *gs = gsym_load((unsigned int)gi);
                    if (!gs->defined && gs->referenced) {
                        needed = 1;
                        break;
                    }
                }
            }
        }
        if (needed) {
            if (!fits) {
                cz_con_puts("SEZLD: image buffer overflow\n");
                s_err_cnt++;
                czf_close(&f, 0);
                return 0;
            }
            /* Convert s_ar_syms (24B) -> s_msyms (4B) forward in-place */
            for (j = 0; j < oh.sym_cnt; j++) {
                char nm[CZ_SYM_NAME_MAX];
                unsigned char sec = s_ar_syms[j].sec;
                unsigned char flg = s_ar_syms[j].flags;
                unsigned int val = s_ar_syms[j].val;
                cz_b_strcpy(nm, s_ar_syms[j].name, sizeof(nm));
                bind_one_sym(j, nm, sec, flg, val,
                             s_code_sz, s_data_sz, s_bss_sz);
            }
            if (!commit_obj_stream(&f, &oh)) {
                czf_close(&f, 0);
                return 0;
            }
            s_arch_pulled[i] = 1;
            *pulled_any = 1;
            if (!has_unresolved()) break;
        } else {
            if (!skip_n(&f, oh.rel_cnt * CZ_OBJ_REL_SZ)) break;
            if (oh.flags & CZ_FLG_GC) {
                unsigned int nchk = 0;
                if (!czf_read_u16(&f, &nchk)) break;
                if (!skip_n(&f, nchk * 2)) break;
            }
            if (oh.flags & CZ_FLG_DBG) {
                unsigned int dlen = 0;
                if (!czf_read_u16(&f, &dlen)) break;
                if (!skip_n(&f, dlen)) break;
            }
        }
    }
    czf_close(&f, 0);
    return 1;
}

#endif

static int is_archive_file(const char *path)
{
    CzFile f;
    unsigned char m[4];
    int r = 0;
    if (czf_open_r(&f, path)) {
        if (czf_read(&f, m, 4) && m[0] == CZ_AR_MAGIC0 &&
            m[1] == CZ_AR_MAGIC1 && m[2] == CZ_AR_MAGIC2 &&
            m[3] == CZ_AR_MAGIC3) {
            r = 1;
        }
        czf_close(&f, 0);
    }
    return r;
}

static void define_linker_sym(const char *name, unsigned char sec,
                              unsigned int val)
{
    int gi = gsym_find(name);
    if (gi >= 0) {
        GSym *gs = gsym_load((unsigned int)gi);
        if (!gs->defined) {
            gs->defined = 1;
            gs->sec = sec;
            gs->val = (unsigned short)val;
            gsym_save((unsigned int)gi);
        }
    }
}

#ifndef __CPM__
static void mark_prl_bit(unsigned int img_byte_off)
{
    unsigned int bi = img_byte_off >> 3;
    unsigned int bit = 7 - (img_byte_off & 7);
    if (bi < sizeof(s_prl_bmp)) {
        s_prl_bmp[bi] |= (unsigned char)(1 << bit);
    }
}

static int resolve_and_patch(void)
{
    unsigned int code_org = s_org;
    unsigned int data_org = code_org + s_code_sz;
    unsigned int bss_org  = data_org + s_data_sz;
    unsigned int i;

    define_linker_sym("__code_end", CZ_SEC_DATA, 0);
    define_linker_sym("__data_end", CZ_SEC_BSS, 0);
    define_linker_sym("__bss_start", CZ_SEC_BSS, 0);
    define_linker_sym("__bss_end", CZ_SEC_BSS, s_bss_sz);
    define_linker_sym("__bss_size", CZ_SEC_ABS, s_bss_sz);

    /* Finalize all global symbol addresses */
    for (i = 0; i < s_gsym_cnt; i++) {
        GSym *gs = gsym_load(i);
        if (!gs->defined) {
            if (gs->referenced) {
                cz_con_puts("SEZLD: undefined symbol: ");
                cz_con_puts(gs->name);
                cz_con_putc('\n');
                s_err_cnt++;
            }
            continue;
        }
        if (gs->sec == CZ_SEC_CODE) gs->val = (unsigned short)(gs->val + code_org);
        else if (gs->sec == CZ_SEC_DATA) gs->val = (unsigned short)(gs->val + data_org);
        else if (gs->sec == CZ_SEC_BSS) gs->val = (unsigned short)(gs->val + bss_org);
        gsym_save(i);
    }
    if (s_err_cnt > 0) return 0;

    for (i = 0; i < sizeof(s_prl_bmp); i++) s_prl_bmp[i] = 0;

    {
        LdRel *lr = s_rels;
        for (i = 0; i < s_rel_cnt; i++, lr++) {
            unsigned int addr = 0;
            unsigned char rsec = LR_SEC(lr);
            unsigned char rtype = LR_TYPE(lr);
            unsigned char tsec;
            unsigned char *buf = (rsec == CZ_SEC_CODE) ? s_code : s_data;
            unsigned int img_off = (rsec == CZ_SEC_CODE) ?
                                   lr->off : (s_code_sz + lr->off);

            if (LR_GLOB(lr)) {
                GSym *gs = gsym_load(lr->target);
                addr = gs->val;
                tsec = gs->sec;
            } else {
                tsec = LR_LSEC(lr);
                if (tsec == CZ_SEC_CODE) addr = code_org + lr->target;
                else if (tsec == CZ_SEC_DATA) addr = data_org + lr->target;
                else if (tsec == CZ_SEC_BSS) addr = bss_org + lr->target;
                else addr = lr->target;
            }

            if (rtype == CZ_REL_ABS16) {
                unsigned int addend = rd_u16(buf + lr->off);
                wr_u16(buf + lr->off, addr + addend);
                if (s_emit_prl && tsec != CZ_SEC_ABS) {
                    mark_prl_bit(img_off + 1);
                }
            } else if (rtype == CZ_REL_LO8) {
                buf[lr->off] = (unsigned char)((addr + buf[lr->off]) & 0xFF);
            } else if (rtype == CZ_REL_HI8) {
                buf[lr->off] = (unsigned char)(((addr + buf[lr->off]) >> 8) & 0xFF);
                if (s_emit_prl && tsec != CZ_SEC_ABS) mark_prl_bit(img_off);
            }
        }
    }
    return 1;
}

static int find_chunk(unsigned int off)
{
    unsigned int i;
    for (i = 0; i < s_chk_cnt; i++) {
        if (off >= s_chunks[i].old_off &&
            off < s_chunks[i].old_off + s_chunks[i].size) {
            return (int)i;
        }
    }
    return -1;
}

static void gc_code_sections(void)
{
    unsigned int i, nc = 0, nr = 0, nlive = 0;
    int any_gc = 0, any_dead = 0, changed, gi;

    if (!s_gc_sections || s_chk_ovf || s_chk_cnt < 2) return;
    for (i = 0; i < s_chk_cnt; i++) {
        if (s_chunks[i].gc_ok) any_gc = 1;
        s_chunks[i].live = s_chunks[i].gc_ok ? 0 : 1;
    }
    if (!any_gc) return;

    /* Root 1: entry point chunk at offset 0 (CRT0 or PRL entry) */
    s_chunks[0].live = 1;

    /* Root 2: entry symbols if defined in CODE */
    {
        static const char * const roots[7] = {
            "_CZ_START", "_main", "_SE_ENTRY", "_se_main",
            "_se_about", "_se_config", "___cz_bnkcall"
        };
        unsigned int ri, rlim = s_has_banked ? 7 : 6;
        for (ri = 0; ri < rlim; ri++) {
            gi = gsym_find(roots[ri]);
            if (gi >= 0) {
                GSym *gs = gsym_load((unsigned int)gi);
                if (gs->defined && gs->sec == CZ_SEC_CODE) {
                    int c = find_chunk(gs->val);
                    if (c >= 0) s_chunks[c].live = 1;
                }
            }
        }
    }

    /* Fixed-point reachability from live CODE chunks and all DATA relocs */
    do {
        LdRel *lr = s_rels;
        changed = 0;
        for (i = 0; i < s_rel_cnt; i++, lr++) {
            int tc = -1;
            if (LR_SEC(lr) == CZ_SEC_CODE) {
                int sc = find_chunk(lr->off);
                if (sc < 0 || !s_chunks[sc].live) continue;
            }
            if (LR_GLOB(lr)) {
                GSym *gs = gsym_load(lr->target);
                if (gs->defined && gs->sec == CZ_SEC_CODE) {
                    tc = find_chunk(gs->val);
                }
            } else if (LR_LSEC(lr) == CZ_SEC_CODE) {
                tc = find_chunk(lr->target);
            }
            if (tc >= 0 && !s_chunks[tc].live) {
                s_chunks[tc].live = 1;
                changed = 1;
            }
        }
    } while (changed);

    for (i = 0; i < s_chk_cnt; i++) {
        if (!s_chunks[i].live) any_dead = 1;
    }
    if (!any_dead) return;

    /* Compact live CODE chunks in-place */
    for (i = 0; i < s_chk_cnt; i++) {
        LdChunk *ck = &s_chunks[i];
        if (ck->live) {
            unsigned int j;
            ck->new_off = nc;
            if (nc != ck->old_off) {
                for (j = 0; j < ck->size; j++) {
                    s_code[nc + j] = s_code[ck->old_off + j];
                }
            }
            nc += ck->size;
        } else {
            ck->new_off = 0xFFFFU;
            s_gc_bytes += ck->size;
            s_gc_cnt++;
        }
    }

    /* Remap global symbols and drop stripped CODE definitions */
    for (i = 0; i < s_gsym_cnt; i++) {
        GSym *gs = gsym_load(i);
        gs->referenced = 0;
        if (gs->defined && gs->sec == CZ_SEC_CODE) {
            int c = find_chunk(gs->val);
            if (c >= 0 && s_chunks[c].live) {
                gs->val = (unsigned short)(s_chunks[c].new_off +
                                           (gs->val - s_chunks[c].old_off));
            } else {
                gs->defined = 0;
                gs->sec = CZ_SEC_UNDEF;
                gs->val = 0;
            }
        }
        gsym_save(i);
    }

    /* Compact and remap relocations, re-marking live global references */
    {
        LdRel *src = s_rels, *dst = s_rels;
        for (i = 0; i < s_rel_cnt; i++, src++) {
            unsigned int roff = src->off;
            unsigned int rtgt = src->target;
            if (LR_SEC(src) == CZ_SEC_CODE) {
                int sc = find_chunk(roff);
                if (sc < 0 || !s_chunks[sc].live) continue;
                roff = s_chunks[sc].new_off + (roff - s_chunks[sc].old_off);
            }
            if (LR_GLOB(src)) {
                gsym_mark_ref(rtgt);
            } else if (LR_LSEC(src) == CZ_SEC_CODE) {
                int tc = find_chunk(rtgt);
                if (tc >= 0 && s_chunks[tc].live) {
                    rtgt = s_chunks[tc].new_off +
                           (rtgt - s_chunks[tc].old_off);
                }
            }
            dst->info = src->info;
            dst->off = roff;
            dst->target = rtgt;
            dst++;
            nr++;
        }
    }
    s_rel_cnt = nr;
    s_code_sz = nc;

    /* Compact chunk table itself so a subsequent GC pass stays exact */
    for (i = 0; i < s_chk_cnt; i++) {
        if (s_chunks[i].live) {
            LdChunk *src = &s_chunks[i];
            LdChunk *dst = &s_chunks[nlive++];
            dst->orig_off = src->orig_off;
            dst->old_off = src->new_off;
            dst->size = src->size;
            dst->new_off = src->new_off;
            dst->bank_off = src->bank_off;
            dst->live = 1;
            dst->gc_ok = src->gc_ok;
            dst->banked = src->banked;
            dst->bank_id = src->bank_id;
        }
    }
    s_chk_cnt = nlive;
}

#endif

static void make_out_ext(const char *out_path, const char *ext,
                         char *dst, unsigned int maxn)
{
    unsigned int i, dot = 0;
    unsigned char has_dot = 0;
    for (i = 0; out_path[i] && i + 5 < maxn; i++) {
        dst[i] = out_path[i];
        if (out_path[i] == '.') { dot = i; has_dot = 1; }
        else if (out_path[i] == '/' || out_path[i] == '\\' ||
                 out_path[i] == ':') has_dot = 0;
    }
    if (has_dot) i = dot;
    cz_b_strcpy(dst + i, ext, maxn - i);
}

#ifndef __CPM__
static void fill_fcb_name11(const char *path, unsigned char *dst11)
{
    char base[24];
    unsigned int i, p = 0;
    cz_b_basename(path, base, sizeof(base));
    for (i = 0; i < 11; i++) dst11[i] = ' ';
    for (i = 0; i < 8 && base[p] && base[p] != '.'; i++, p++) {
        dst11[i] = (unsigned char)cz_b_toupper(base[p]);
    }
    while (base[p] && base[p] != '.') p++;
    if (base[p] == '.') {
        p++;
        for (i = 8; i < 11 && base[p]; i++, p++) {
            dst11[i] = (unsigned char)cz_b_toupper(base[p]);
        }
    }
}

static int pack_banked_sections(const char *out_path)
{
    unsigned int i, nc0 = 0, nstubs = 0, b_id = 1, b_off = 0, b;
    unsigned int total_b0, data_org, bss_org, nr = 0;
    int gi_bc;
    char bpath[96];
    CzFile bf;

    if (!s_has_banked) return 1;
    gi_bc = gsym_find("___cz_bnkcall");
    if (gi_bc < 0 || !gsym_load((unsigned int)gi_bc)->defined) {
        cz_con_puts("SEZLD: missing ___cz_bnkcall runtime\n");
        return 0;
    }

    /* Assign Bank 0 compacted offsets and Far RAM bank IDs / offsets */
    for (i = 0; i < s_chk_cnt; i++) {
        LdChunk *ck = &s_chunks[i];
        if (ck->banked) {
            if (b_off > 0 && b_off + ck->size > 0x7E00U) {
                b_id++;
                b_off = 0;
            }
            if (b_id > 15) {
                cz_con_puts("SEZLD: too many Far RAM banks (>15)\n");
                return 0;
            }
            ck->bank_id = (unsigned char)b_id;
            ck->bank_off = b_off;
            b_off += ck->size;
            nstubs++;
        } else {
            ck->new_off = nc0;
            nc0 += ck->size;
        }
    }
    if (nstubs == 0) { s_has_banked = 0; return 1; }
    s_bnk_cnt = b_id;
    total_b0 = nc0 + nstubs * 14;
    if (total_b0 > LD_MAX_CODE) {
        cz_con_puts("SEZLD: Bank 0 overflow\n");
        return 0;
    }
    {
        unsigned int soff = nc0;
        LdChunk *ck = s_chunks;
        for (i = 0; i < s_chk_cnt; i++, ck++) {
            if (ck->banked) { ck->new_off = soff; soff += 14; }
        }
    }

    /* Populate ___cz_bnk_cfg (1B nbanks + 11B CP/M FCB name) in DATA */
    make_out_ext(out_path, ".BNK", bpath, sizeof(bpath));
    s_data[s_bnk_cfg_off] = (unsigned char)s_bnk_cnt;
    fill_fcb_name11(bpath, s_data + s_bnk_cfg_off + 1);

    /* Remap CODE global symbols: Bank 0 -> new_off, Banked -> stub_off */
    for (i = 0; i < s_gsym_cnt; i++) {
        GSym *gs = gsym_load(i);
        if (gs->defined && gs->sec == CZ_SEC_CODE) {
            int c = find_chunk(gs->val);
            if (c >= 0) {
                LdChunk *ck = &s_chunks[c];
                gs->val = (unsigned short)(ck->banked ? ck->new_off
                                           : ck->new_off + (gs->val - ck->old_off));
                gsym_save(i);
            }
        }
    }

    /* Patch relocations inside banked chunks before writing <PROG>.BNK */
    data_org = s_org + total_b0;
    bss_org = data_org + s_data_sz;
    {
        LdRel *lr = s_rels;
        for (i = 0; i < s_rel_cnt; i++, lr++) {
            int sc;
            LdChunk *sck;
            if (LR_SEC(lr) != CZ_SEC_CODE) continue;
            sc = find_chunk(lr->off);
            if (sc < 0) continue;
            sck = &s_chunks[sc];
            if (sck->banked) {
                unsigned int addr = 0;
                unsigned char rtype = LR_TYPE(lr);
                if (LR_GLOB(lr)) {
                    GSym *gs = gsym_load(lr->target);
                    if (gs->sec == CZ_SEC_CODE) addr = s_org + gs->val;
                    else if (gs->sec == CZ_SEC_DATA) addr = data_org + gs->val;
                    else if (gs->sec == CZ_SEC_BSS) addr = bss_org + gs->val;
                    else addr = gs->val;
                } else {
                    unsigned char lsec = LR_LSEC(lr);
                    if (lsec == CZ_SEC_CODE) {
                        int tc = find_chunk(lr->target);
                        if (tc >= 0) {
                            LdChunk *tck = &s_chunks[tc];
                            if (tc == sc) {
                                addr = 0x0100U + sck->bank_off +
                                       (lr->target - sck->old_off);
                            } else if (tck->banked) {
                                addr = s_org + tck->new_off;
                            } else {
                                addr = s_org + tck->new_off +
                                       (lr->target - tck->old_off);
                            }
                        }
                    } else if (lsec == CZ_SEC_DATA) {
                        addr = data_org + lr->target;
                    } else if (lsec == CZ_SEC_BSS) {
                        addr = bss_org + lr->target;
                    } else {
                        addr = lr->target;
                    }
                }
                if (rtype == CZ_REL_ABS16) {
                    wr_u16(s_code + lr->off, addr + rd_u16(s_code + lr->off));
                } else if (rtype == CZ_REL_LO8) {
                    s_code[lr->off] =
                        (unsigned char)((addr + s_code[lr->off]) & 0xFF);
                } else if (rtype == CZ_REL_HI8) {
                    s_code[lr->off] =
                        (unsigned char)(((addr + s_code[lr->off]) >> 8) & 0xFF);
                }
                LR_CLR_TYPE(lr);
            }
        }
    }

    /* Write <PROG>.BNK multi-bank image */
    if (!czf_open_w(&bf, bpath)) {
        cz_con_puts("SEZLD: cannot create .BNK file\n");
        return 0;
    }
    czf_putc(&bf, 'C'); czf_putc(&bf, 'Z');
    czf_putc(&bf, 'B'); czf_putc(&bf, 'K');
    czf_write_u16(&bf, s_bnk_cnt);
    czf_write_u16(&bf, 0);
    for (b = 1; b <= s_bnk_cnt; b++) {
        unsigned int bsz = 0;
        LdChunk *ck = s_chunks;
        for (i = 0; i < s_chk_cnt; i++, ck++) {
            if (ck->banked && ck->bank_id == b) bsz += ck->size;
        }
        czf_write_u16(&bf, 0x0100U);
        czf_write_u16(&bf, bsz);
        ck = s_chunks;
        for (i = 0; i < s_chk_cnt; i++, ck++) {
            if (ck->banked && ck->bank_id == b) {
                czf_write(&bf, s_code + ck->old_off, ck->size);
            }
        }
    }
    if (!czf_close(&bf, 0)) {
        cz_con_puts("SEZLD: .BNK write error\n");
        return 0;
    }

    /* Compact Bank 0 code and remap Bank 0 relocations */
    {
        LdChunk *ck = s_chunks;
        for (i = 0; i < s_chk_cnt; i++, ck++) {
            if (!ck->banked && ck->new_off != ck->old_off) {
                unsigned char *d = s_code + ck->new_off;
                unsigned char *s = s_code + ck->old_off;
                unsigned int j = ck->size;
                while (j--) *d++ = *s++;
            }
        }
    }
    {
        LdRel *src = s_rels, *dst = s_rels;
        for (i = 0; i < s_rel_cnt; i++, src++) {
            unsigned int roff = src->off, rtgt = src->target;
            if (LR_TYPE(src) == 0) continue;
            if (LR_SEC(src) == CZ_SEC_CODE) {
                int sc = find_chunk(roff);
                if (sc >= 0) {
                    LdChunk *sck = &s_chunks[sc];
                    roff = sck->new_off + (roff - sck->old_off);
                }
            }
            if (!LR_GLOB(src) && LR_LSEC(src) == CZ_SEC_CODE) {
                int tc = find_chunk(rtgt);
                if (tc >= 0) {
                    LdChunk *tck = &s_chunks[tc];
                    rtgt = tck->banked ? tck->new_off
                                       : tck->new_off + (rtgt - tck->old_off);
                }
            }
            dst->info = src->info;
            dst->off = roff;
            dst->target = rtgt;
            dst++;
            nr++;
        }
    }
    s_rel_cnt = nr;

    /* Append 14-byte Bank-0 call stubs: PUSH IX/LD A,b/LD IX,a/CALL/POP/RET */
    {
        LdChunk *ck = s_chunks;
        for (i = 0; i < s_chk_cnt; i++, ck++) {
            if (ck->banked) {
                unsigned char *sp = s_code + ck->new_off;
                unsigned int ea = 0x0100U + ck->bank_off;
                sp[0] = 0xDD; sp[1] = 0xE5;
                sp[2] = 0x3E; sp[3] = ck->bank_id;
                sp[4] = 0xDD; sp[5] = 0x21;
                sp[6] = (unsigned char)(ea & 0xFF);
                sp[7] = (unsigned char)((ea >> 8) & 0xFF);
                sp[8] = 0xCD; sp[9] = 0; sp[10] = 0;
                sp[11] = 0xDD; sp[12] = 0xE1;
                sp[13] = 0xC9;
                if (s_rel_cnt < LD_MAX_RELS) {
                    LdRel *lr = &s_rels[s_rel_cnt++];
                    lr->info = LR_MKINFO(CZ_SEC_CODE, CZ_REL_ABS16, 1, 0);
                    lr->off = ck->new_off + 9;
                    lr->target = (unsigned int)gi_bc;
                }
            } else {
                ck->old_off = ck->new_off;
            }
        }
    }
    s_code_sz = total_b0;
    return 1;
}

#endif

static void map_puts(CzFile *f, const char *s)
{
    while (*s) czf_putc(f, (unsigned char)*s++);
}

static void map_hex4(CzFile *f, unsigned int v)
{
    static const char hx[] = "0123456789ABCDEF";
    czf_putc(f, (unsigned char)hx[(v >> 12) & 0x0F]);
    czf_putc(f, (unsigned char)hx[(v >> 8) & 0x0F]);
    czf_putc(f, (unsigned char)hx[(v >> 4) & 0x0F]);
    czf_putc(f, (unsigned char)hx[v & 0x0F]);
}

static void map_udec_pad(CzFile *f, unsigned int v, unsigned int w)
{
    char nb[8];
    unsigned int n = 0, k;
    if (v == 0) nb[n++] = '0';
    while (v > 0) { nb[n++] = (char)('0' + (v % 10)); v /= 10; }
    for (k = n; k < w; k++) czf_putc(f, ' ');
    while (n > 0) czf_putc(f, (unsigned char)nb[--n]);
}

static void map_sec_row(CzFile *f, const char *name, unsigned int org,
                        unsigned int sz)
{
    map_puts(f, "; ");
    map_puts(f, name);
    map_puts(f, "  ");
    map_hex4(f, org);
    map_puts(f, "  ");
    map_hex4(f, sz);
    map_puts(f, " (");
    map_udec_pad(f, sz, 0);
    map_puts(f, " B)\r\n");
}

static void write_map_file(const char *out_path)
{
    static const char * const sec_nm[5] = {
        "UNDF", "CODE", "DATA", "BSS ", "ABS "
    };
    char mpath[96];
    CzFile f;
    unsigned int i, j, cnt = 0;
    unsigned int code_end = s_org + s_code_sz;
    unsigned int data_end = code_end + s_data_sz;
    unsigned int bss_end  = data_end + s_bss_sz;

    make_out_ext(out_path, ".MAP", mpath, sizeof(mpath));
    if (!czf_open_w(&f, mpath)) return;

    /* Section summary header */
    map_puts(&f, "; SECZ80 Linker Map\r\n");
    map_puts(&f, "; SEC   ORG   SIZE\r\n");
    map_sec_row(&f, "CODE", s_org, s_code_sz);
    map_sec_row(&f, "DATA", code_end, s_data_sz);
    map_sec_row(&f, "BSS ", data_end, s_bss_sz);
    map_sec_row(&f, "TOT ", s_org, s_code_sz + s_data_sz + s_bss_sz);
    if (s_gc_cnt > 0) {
        map_puts(&f, "; GC    ");
        map_udec_pad(&f, s_gc_bytes, 0);
        map_puts(&f, " B stripped (");
        map_udec_pad(&f, s_gc_cnt, 0);
        map_puts(&f, " sections)\r\n");
    }
    map_puts(&f, "; ADDR SEC   SIZE SYMBOL\r\n");

    /* Collect and insertion-sort defined symbols by (val, sec) */
    {
        unsigned short *map_ord = (unsigned short *)(void *)s_code;
        for (i = 0; i < s_gsym_cnt; i++) {
            GSym *gi = gsym_load(i);
            unsigned int iv = gi->val;
            unsigned char isec = gi->sec;
            if (!gi->defined) continue;
            j = cnt++;
            while (j > 0) {
                unsigned int pi = map_ord[j - 1];
                GSym *gp = gsym_load2(pi);
                if (gp->val < iv || (gp->val == iv && gp->sec <= isec)) break;
                map_ord[j] = (unsigned short)pi;
                j--;
            }
            map_ord[j] = (unsigned short)i;
        }

        for (i = 0; i < cnt; i++) {
            GSym *gs = gsym_load(map_ord[i]);
            unsigned int ssz = 0, sec_top = 0;
            if (gs->sec == CZ_SEC_CODE) sec_top = code_end;
            else if (gs->sec == CZ_SEC_DATA) sec_top = data_end;
            else if (gs->sec == CZ_SEC_BSS) sec_top = bss_end;
            if (sec_top >= gs->val) {
                unsigned int nxt = sec_top;
                for (j = i + 1; j < cnt; j++) {
                    GSym *ns = gsym_load2(map_ord[j]);
                    if (ns->sec == gs->sec && ns->val > gs->val) {
                        nxt = ns->val;
                        break;
                    }
                }
                ssz = nxt - gs->val;
            }
            map_hex4(&f, gs->val);
            czf_putc(&f, ' ');
            map_puts(&f, sec_nm[(gs->sec <= 4) ? gs->sec : 0]);
            czf_putc(&f, ' ');
            map_udec_pad(&f, ssz, 5);
            czf_putc(&f, ' ');
            map_puts(&f, gs->name);
            czf_putc(&f, '\r');
            czf_putc(&f, '\n');
        }
    }
    if (!czf_close(&f, 0x1A)) {
        cz_con_puts("SEZLD: map write error (disk full?)\n");
    }
}

#ifndef __CPM__
static void map_dec_signed(CzFile *f, int v)
{
    if (v < 0) {
        czf_putc(f, '-');
        map_udec_pad(f, (unsigned int)(-v), 0);
    } else {
        map_udec_pad(f, (unsigned int)v, 0);
    }
}

static int find_chunk_orig(unsigned int orig)
{
    unsigned int i;
    LdChunk *ck = s_chunks;
    for (i = 0; i < s_chk_cnt; i++, ck++) {
        if (orig >= ck->orig_off && orig < ck->orig_off + ck->size) {
            return (int)i;
        }
    }
    return -1;
}

static const char *find_fn_sym_at(unsigned int addr)
{
    unsigned int i;
    for (i = 0; i < s_gsym_cnt; i++) {
        GSym *gs = gsym_load(i);
        if (gs->defined && gs->sec == CZ_SEC_CODE &&
            s_org + gs->val == addr) {
            return gs->name;
        }
    }
    return "_fn";
}

/* Stream .OBJ CZ_FLG_DBG trailers into <STEM>.DBG (uses ZERO extra BSS) */
static void write_dbg_file(const char *out_path, const char **inputs,
                           const unsigned char *is_lib, int n_in)
{
    static const char * const tnm[9] = {
        "S8", "U8", "BL", "S16", "U16", "S32", "U32", "VD", "F32"
    };
    char dpath[96];
    CzFile df;
    int m;

    if (!s_has_dbg && !s_emit_dbg) return;
    make_out_ext(out_path, ".DBG", dpath, sizeof(dpath));
    if (!czf_open_w(&df, dpath)) return;
    map_puts(&df, "; SECZ80 Debug Info\r\n");

    for (m = 0; m < n_in; m++) {
        CzFile inf;
        CzObjHdr oh;
        unsigned int dlen = 0, rem;
        if (is_lib[m]) continue;
        if (!czf_open_r(&inf, inputs[m])) continue;
        if (!read_obj_hdr(&inf, &oh) || !(oh.flags & CZ_FLG_DBG) ||
            !skip_n(&inf, oh.code_sz) || !skip_n(&inf, oh.data_sz) ||
            !skip_n(&inf, oh.sym_cnt * CZ_OBJ_SYM_SZ) ||
            !skip_n(&inf, oh.rel_cnt * CZ_OBJ_REL_SZ)) {
            czf_close(&inf, 0);
            continue;
        }
        if (oh.flags & CZ_FLG_GC) {
            unsigned int nchk = 0;
            if (!czf_read_u16(&inf, &nchk) || !skip_n(&inf, nchk * 2)) {
                czf_close(&inf, 0);
                continue;
            }
        }
        if (!czf_read_u16(&inf, &dlen)) { czf_close(&inf, 0); continue; }
        rem = dlen;
        while (rem > 0) {
            int tag = czf_getc(&inf);
            if (tag < 0) break;
            rem--;
            if (tag == 0x01 && rem >= 1) {
                int fl = czf_getc(&inf);
                unsigned int k;
                if (fl < 0 || (unsigned int)fl >= rem) break;
                rem -= 1 + (unsigned int)fl;
                map_puts(&df, "F ");
                for (k = 0; k < (unsigned int)fl; k++) {
                    int ch = czf_getc(&inf);
                    if (ch >= 0) czf_putc(&df, (unsigned char)ch);
                }
                map_puts(&df, "\r\n");
            } else if (tag == 0x02 && rem >= 4) {
                unsigned int pc = 0, ln = 0;
                int ci;
                if (!czf_read_u16(&inf, &pc) || !czf_read_u16(&inf, &ln)) break;
                rem -= 4;
                ci = find_chunk_orig(s_in_cbase[m] + pc);
                if (ci >= 0) {
                    LdChunk *ck = &s_chunks[ci];
                    unsigned int base = ck->banked ? (0x0100U + ck->bank_off)
                                                   : (s_org + ck->old_off);
                    unsigned int addr = base +
                        ((s_in_cbase[m] + pc) - ck->orig_off);
                    map_puts(&df, "L ");
                    map_hex4(&df, addr);
                    czf_putc(&df, ' ');
                    map_udec_pad(&df, ln, 0);
                    map_puts(&df, "\r\n");
                }
            } else if (tag == 0x03 && rem >= 7) {
                unsigned int fpc = 0, uo = 0;
                int ty, lk, vl;
                char vn[24];
                unsigned int k;
                int ci;
                if (!czf_read_u16(&inf, &fpc)) break;
                ty = czf_getc(&inf);
                lk = czf_getc(&inf);
                if (!czf_read_u16(&inf, &uo)) break;
                vl = czf_getc(&inf);
                if (ty < 0 || lk < 0 || vl < 0 ||
                    (unsigned int)vl + 7 > rem) break;
                rem -= 7 + (unsigned int)vl;
                for (k = 0; k < (unsigned int)vl; k++) {
                    int ch = czf_getc(&inf);
                    if (k + 1 < sizeof(vn)) vn[k] = (char)ch;
                }
                vn[(vl < (int)sizeof(vn) - 1) ? vl : (int)sizeof(vn) - 1] = 0;
                ci = find_chunk_orig(s_in_cbase[m] + fpc);
                if (ci >= 0) {
                    LdChunk *ck = &s_chunks[ci];
                    unsigned int sa = ck->banked ? (0x0100U + ck->bank_off)
                                                 : (s_org + ck->old_off);
                    unsigned int ea = sa + ck->size;
                    unsigned int sym_a = s_org +
                        (ck->banked ? ck->new_off : ck->old_off);
                    map_puts(&df, "V ");
                    map_puts(&df, find_fn_sym_at(sym_a));
                    czf_putc(&df, ' '); map_hex4(&df, sa);
                    czf_putc(&df, ' '); map_hex4(&df, ea);
                    czf_putc(&df, ' '); map_puts(&df, vn);
                    czf_putc(&df, ' '); map_puts(&df, tnm[(ty < 9) ? ty : 3]);
                    czf_putc(&df, ' ');
                    if (lk == 1) map_puts(&df, "BC");
                    else if (lk == 2) map_puts(&df, "IY");
                    else map_dec_signed(&df, (int)(short)uo);
                    map_puts(&df, "\r\n");
                }
            } else {
                break;
            }
        }
        czf_close(&inf, 0);
    }
    czf_close(&df, 0x1A);
}

static int write_image(const char *out_path)
{
    CzFile f;
    unsigned int prog_sz = s_code_sz + s_data_sz;

    if (!czf_open_w(&f, out_path)) {
        cz_con_puts("SEZLD: cannot create output\n");
        return 0;
    }
    if (s_emit_prl || s_emit_ovl) {
        unsigned char hdr[256];
        char bname[16];
        unsigned int i, bmp_sz = (prog_sz + 7) / 8;
        unsigned int caps = s_prl_caps;
        unsigned char vmaj = 1, vmin = 0, vpat = 0;
        int gm = gsym_find("_G_se_plugin_meta");

        if (gm >= 0) {
            GSym *gg = gsym_load((unsigned int)gm);
            if (gg->defined && gg->sec == CZ_SEC_DATA) {
                unsigned int doff = gg->val - (s_org + s_code_sz);
                if (doff + 8 <= s_data_sz) {
                    if (!s_has_caps_ov) caps = rd_u16(s_data + doff);
                    vmaj = s_data[doff + 2];
                    vmin = s_data[doff + 4];
                    vpat = s_data[doff + 6];
                }
            }
        }
        if ((caps & 0x00C0U) == 0) {
            if (prog_sz > 16384U) caps |= 0x00C0U;
            else if (prog_sz > 8192U) caps |= 0x0080U;
            else if (prog_sz > 4096U) caps |= 0x0040U;
        }
        /* Wire optional se_about/se_config vectors & stub unused jump slots */
        {
            static const char * const vn[2] = {
                "___se_about_vec", "___se_config_vec"
            };
            static const char * const fn[2] = {
                "_se_about", "_se_config"
            };
            unsigned int k;
            for (k = 0; k < 2; k++) {
                int gv = gsym_find(vn[k]);
                int gf = gsym_find(fn[k]);
                if (gv >= 0 && gf >= 0) {
                    GSym *gsv = gsym_load((unsigned int)gv);
                    GSym *gsf = gsym_load2((unsigned int)gf);
                    if (gsv->defined && gsf->defined &&
                        gsv->sec == CZ_SEC_DATA) {
                        unsigned int doff = gsv->val - (s_org + s_code_sz);
                        if (doff + 2 <= s_data_sz) {
                            wr_u16(s_data + doff, gsf->val);
                            if (s_emit_prl) mark_prl_bit(s_code_sz + doff + 1);
                        }
                    }
                }
            }
            if (s_code_sz >= 9) {
                if (!(caps & 0x0010U) && s_code[3] == 0xC3) {
                    s_code[3] = 0x37; s_code[4] = 0xC9; s_code[5] = 0x00;
                    if (s_emit_prl) s_prl_bmp[0] &= (unsigned char)~0x04U;
                }
                if (!(caps & 0x0020U) && s_code[6] == 0xC3) {
                    s_code[6] = 0x37; s_code[7] = 0xC9; s_code[8] = 0x00;
                    if (s_emit_prl) s_prl_bmp[1] &= (unsigned char)~0x80U;
                }
            }
        }

        for (i = 0; i < 256; i++) hdr[i] = 0;
        wr_u16(hdr + 0x01, prog_sz);
        wr_u16(hdr + 0x04, s_bss_sz);
        wr_u16(hdr + 0x07, s_emit_ovl ? s_org : 0);
        cz_b_basename(out_path, bname, sizeof(bname));
        for (i = 0; i < 15 && bname[i] && bname[i] != '.'; i++) {
            hdr[0x0C + i] = (unsigned char)cz_b_toupper(bname[i]);
        }
        wr_u16(hdr + 0x1C, caps);
        wr_u16(hdr + 0x1E, 0x0117);
        hdr[0x20] = vmaj; hdr[0x21] = vmin; hdr[0x22] = vpat;
        hdr[0x23] = 0x01;
        cz_b_strcpy((char *)(hdr + 0x24), "2026-12-13", 12);
        czf_write(&f, hdr, 256);
        czf_write(&f, s_code, s_code_sz);
        czf_write(&f, s_data, s_data_sz);
        if (s_emit_prl) czf_write(&f, s_prl_bmp, bmp_sz);
    } else {
        czf_write(&f, s_code, s_code_sz);
        czf_write(&f, s_data, s_data_sz);
    }
    if (!czf_close(&f, 0)) {
        cz_con_puts("SEZLD: write error (disk full?)\n");
        return 0;
    }
    if (s_emit_map) write_map_file(out_path);
    return 1;
}

#endif

static void make_sibling_lib(const char *ref_p, const char *name,
                             char *out, unsigned int maxn)
{
    unsigned int i = 0, last_sep = 0;
    unsigned char has_sep = 0;

    if (ref_p) {
        while (ref_p[i] && i + 16 < maxn) {
            out[i] = ref_p[i];
            if (ref_p[i] == '/' || ref_p[i] == '\\' || ref_p[i] == ':') {
                last_sep = i + 1;
                has_sep = 1;
            }
            i++;
        }
    }
    i = has_sep ? last_sep : 0;
    cz_b_strcpy(out + i, name, maxn - i);
}

static unsigned int parse_hex_arg(const char *s)
{
    unsigned int v = 0;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;
    while (*s) {
        char c = cz_b_toupper(*s++);
        if (c >= '0' && c <= '9') v = (v << 4) | (unsigned int)(c - '0');
        else if (c >= 'A' && c <= 'F') v = (v << 4) | (unsigned int)(c - 'A' + 10);
        else break;
    }
    return v;
}

/* ---------- 2-Pass Streaming .COM Linker (supports >48 KB on CP/M) ---------- */
#ifdef __CPM__
#define ST_WIN_MAX 12288U
#else
#define ST_WIN_MAX 4096U
#endif

static int read_obj_syms_lookup(CzFile *f, unsigned int cnt)
{
    unsigned int i, j;
    unsigned char sb[CZ_OBJ_SYM_SZ];
    char nm[CZ_SYM_NAME_MAX];
    if (cnt > LD_MAX_MSYMS) {
        cz_con_puts("SEZLD: module symbol table too large\n");
        s_err_cnt++;
        return 0;
    }
    for (i = 0; i < cnt; i++) {
        unsigned char sec, flg;
        unsigned int val;
        if (!czf_read(f, sb, CZ_OBJ_SYM_SZ)) return 0;
        for (j = 0; j < CZ_SYM_NAME_MAX; j++) nm[j] = (char)sb[j];
        nm[CZ_SYM_NAME_MAX - 1] = 0;
        sec = sb[CZ_SYM_NAME_MAX];
        flg = sb[CZ_SYM_NAME_MAX + 1];
        val = rd_u16(sb + CZ_SYM_NAME_MAX + 2);
        s_msyms[i].sec = sec;
        s_msyms[i].flags = flg;
        if (flg == CZ_SYM_GLOBAL || flg == CZ_SYM_EXTERN) {
            int gi = gsym_find(nm);
            s_msyms[i].val = (gi >= 0) ? (unsigned int)gi : 0xFFFFU;
        } else {
            s_msyms[i].val = val;
        }
    }
    return 1;
}

static int st_chk_add(unsigned int orig_off, unsigned int size,
                      unsigned char flags)
{
    StChunk *ck;
    unsigned int idx;
    if (!s_ld_far_active && s_st_chk_cnt >= ST_TPA_CHKS) {
        if (!ld_far_activate()) {
            s_st_chk_ovf = 1;
            return 0;
        }
    }
    if (s_st_chk_cnt >= (s_ld_far_active ? ST_FAR_CHKS : ST_TPA_CHKS)) {
        s_st_chk_ovf = 1;
        return 0;
    }
    idx = s_st_chk_cnt++;
    ck = s_ld_far_active ? &s_cur_chk : &s_st_chks[idx];
    ck->orig_off = (unsigned short)orig_off;
    ck->size = (unsigned short)size;
    ck->new_off = (unsigned short)orig_off;
    ck->flags = flags;
    ck->pad = 0;
    st_chk_save(idx);
    return 1;
}

static int st_find_chunk(unsigned int off)
{
    unsigned int lo = 0, hi = s_st_chk_cnt;
    while (lo < hi) {
        unsigned int mid = (lo + hi) >> 1;
        StChunk *ck = st_chk_load(mid);
        if (off < ck->orig_off) hi = mid;
        else if (off >= ck->orig_off + ck->size) lo = mid + 1;
        else return (int)mid;
    }
    return -1;
}

static int st_mod_has(unsigned char in_idx, unsigned char mem_idx)
{
    unsigned int i;
    for (i = 0; i < s_st_mod_cnt; i++) {
        if (s_st_mods[i].in_idx == in_idx &&
            s_st_mods[i].mem_idx == mem_idx) return 1;
    }
    return 0;
}

static int st_open_mod(CzFile *f, const char *path, unsigned char mem_idx,
                       CzObjHdr *oh)
{
    if (!czf_open_r(f, path)) return 0;
    if (mem_idx != 0xFF) {
        unsigned char hdr[CZ_AR_HDR_SZ];
        unsigned char mhdr[CZ_AR_MEM_SZ];
        unsigned int i;
        if (!czf_read(f, hdr, CZ_AR_HDR_SZ)) { czf_close(f, 0); return 0; }
        for (i = 0; i < (unsigned int)mem_idx; i++) {
            if (!czf_read(f, mhdr, CZ_AR_MEM_SZ) ||
                !skip_n(f, rd_u16(mhdr + 16))) {
                czf_close(f, 0);
                return 0;
            }
        }
        if (!czf_read(f, mhdr, CZ_AR_MEM_SZ)) { czf_close(f, 0); return 0; }
    }
    if (!read_obj_hdr(f, oh)) { czf_close(f, 0); return 0; }
    return 1;
}

static int st_scan_obj(const char *path, unsigned char in_idx)
{
    CzFile f;
    CzObjHdr oh;
    StMod *m;
    unsigned int cbase = s_code_sz, dbase = s_data_sz, bbase = s_bss_sz;
    unsigned int i;

    if (s_st_mod_cnt >= ST_MAX_MODS) {
        cz_con_puts("SEZLD: too many modules\n");
        return 0;
    }
    if (!czf_open_r(&f, path)) {
        cz_con_puts("SEZLD: cannot open: ");
        cz_con_puts(path);
        cz_con_putc('\n');
        return 0;
    }
    if (!read_obj_hdr(&f, &oh) ||
        !skip_n(&f, oh.code_sz) || !skip_n(&f, oh.data_sz) ||
        !read_obj_syms_direct(&f, oh.sym_cnt, cbase, dbase, bbase)) {
        czf_close(&f, 0);
        return 0;
    }
    for (i = 0; i < oh.rel_cnt; i++) {
        unsigned char rb[CZ_OBJ_REL_SZ];
        unsigned int rsym;
        if (!czf_read(&f, rb, CZ_OBJ_REL_SZ)) { czf_close(&f, 0); return 0; }
        rsym = rd_u16(rb + 4);
        if (rsym < oh.sym_cnt &&
            (s_msyms[rsym].flags == CZ_SYM_GLOBAL ||
             s_msyms[rsym].flags == CZ_SYM_EXTERN)) {
            gsym_mark_ref(s_msyms[rsym].val);
        }
    }
    m = &s_st_mods[s_st_mod_cnt++];
    m->in_idx = in_idx;
    m->mem_idx = 0xFF;
    m->cbase = cbase;
    m->dbase = dbase;
    m->bbase = bbase;
    m->code_sz = oh.code_sz;
    m->data_sz = oh.data_sz;
    m->chk_start = s_st_chk_cnt;
    if (oh.flags & CZ_FLG_GC) {
        unsigned int nchk = 0, cur = cbase;
        if (!czf_read_u16(&f, &nchk)) { czf_close(&f, 0); return 0; }
        for (i = 0; i < nchk; i++) {
            unsigned int cw = 0, csz;
            if (!czf_read_u16(&f, &cw)) { czf_close(&f, 0); return 0; }
#ifdef __CPM__
            if (cw & 0x8000U) {
                cz_con_puts("SEZLD.COM: __banked requires host sezld\n");
                czf_close(&f, 0);
                return 0;
            }
#endif
            csz = cw & 0x7FFFU;
            if (csz == 0) continue;
            st_chk_add(cur, csz, 3);
            cur += csz;
        }
    } else if (oh.code_sz > 0) {
        st_chk_add(cbase, oh.code_sz, 1);
    }
    m->chk_cnt = s_st_chk_cnt - m->chk_start;
    czf_close(&f, 0);
    s_code_sz += oh.code_sz;
    s_data_sz += oh.data_sz;
    s_bss_sz += oh.bss_sz;
    s_mod_cnt++;
    return 1;
}

static int st_gc_sections(const char **inputs, unsigned int n_exp)
{
    unsigned int i, mi, nc = 0;
    int any_gc = 0, any_dead = 0, changed;

    if (!s_gc_sections || s_st_chk_ovf || s_st_chk_cnt < 2) return 1;
    for (i = 0; i < s_st_chk_cnt; i++) {
        StChunk *ck = st_chk_load(i);
        if (ck->flags & 2) {
            any_gc = 1;
            ck->flags &= (unsigned char)~1U;
        } else {
            ck->flags |= 1U;
        }
        st_chk_save(i);
    }
    if (!any_gc) return 1;

    {
        StChunk *c0 = st_chk_load(0);
        c0->flags |= 1U;
        st_chk_save(0);
    }
    {
        static const char * const roots[6] = {
            "_CZ_START", "_main", "_SE_ENTRY", "_se_main",
            "_se_about", "_se_config"
        };
        for (i = 0; i < 6; i++) {
            int gi = gsym_find(roots[i]);
            if (gi >= 0) {
                GSym *gs = gsym_load((unsigned int)gi);
                if (gs->defined && gs->sec == CZ_SEC_CODE) {
                    int c = st_find_chunk(gs->val);
                    if (c >= 0) {
                        StChunk *ck = st_chk_load((unsigned int)c);
                        ck->flags |= 1U;
                        st_chk_save((unsigned int)c);
                    }
                }
            }
        }
    }

    do {
        changed = 0;
        for (mi = 0; mi < n_exp; mi++) {
            StMod *m = &s_st_mods[mi];
            CzFile f;
            CzObjHdr oh;
            if (!st_open_mod(&f, inputs[m->in_idx], 0xFF, &oh)) return 0;
            if (!skip_n(&f, oh.code_sz) || !skip_n(&f, oh.data_sz) ||
                !read_obj_syms_lookup(&f, oh.sym_cnt)) {
                czf_close(&f, 0);
                return 0;
            }
            for (i = 0; i < oh.rel_cnt; i++) {
                unsigned char rb[CZ_OBJ_REL_SZ];
                unsigned char rsec;
                unsigned int roff, rsym;
                int tc = -1;
                LdMSym *ms;
                if (!czf_read(&f, rb, CZ_OBJ_REL_SZ)) {
                    czf_close(&f, 0);
                    return 0;
                }
                rsec = rb[0];
                roff = rd_u16(rb + 2);
                rsym = rd_u16(rb + 4);
                if (rsym >= oh.sym_cnt) continue;
                if (rsec == CZ_SEC_CODE) {
                    int sc = st_find_chunk(m->cbase + roff);
                    if (sc < 0 || !(st_chk_load((unsigned int)sc)->flags & 1U)) {
                        continue;
                    }
                }
                ms = &s_msyms[rsym];
                if (ms->flags == CZ_SYM_GLOBAL || ms->flags == CZ_SYM_EXTERN) {
                    if (ms->val < s_gsym_cnt) {
                        GSym *gs = gsym_load(ms->val);
                        if (gs->defined && gs->sec == CZ_SEC_CODE) {
                            tc = st_find_chunk(gs->val);
                        }
                    }
                } else if (ms->sec == CZ_SEC_CODE) {
                    tc = st_find_chunk(m->cbase + ms->val);
                }
                if (tc >= 0) {
                    StChunk *tk = st_chk_load((unsigned int)tc);
                    if (!(tk->flags & 1U)) {
                        tk->flags |= 1U;
                        st_chk_save((unsigned int)tc);
                        changed = 1;
                    }
                }
            }
            czf_close(&f, 0);
        }
    } while (changed);

    for (i = 0; i < s_st_chk_cnt; i++) {
        if (!(st_chk_load(i)->flags & 1U)) any_dead = 1;
    }
    if (!any_dead) return 1;

    for (i = 0; i < s_st_chk_cnt; i++) {
        StChunk *ck = st_chk_load(i);
        if (ck->flags & 1U) {
            ck->new_off = (unsigned short)nc;
            nc += ck->size;
        } else {
            ck->new_off = 0xFFFFU;
            s_gc_bytes += ck->size;
            s_gc_cnt++;
        }
        st_chk_save(i);
    }
    for (i = 0; i < s_gsym_cnt; i++) {
        GSym *gs = gsym_load(i);
        gs->referenced = 0;
        if (gs->defined && gs->sec == CZ_SEC_CODE) {
            int c = st_find_chunk(gs->val);
            if (c >= 0) {
                StChunk *ck = st_chk_load((unsigned int)c);
                if (ck->flags & 1U) {
                    gs->val = (unsigned short)(ck->new_off +
                                               (gs->val - ck->orig_off));
                } else {
                    gs->defined = 0;
                    gs->sec = CZ_SEC_UNDEF;
                    gs->val = 0;
                }
            } else {
                gs->defined = 0;
                gs->sec = CZ_SEC_UNDEF;
                gs->val = 0;
            }
        }
        gsym_save(i);
    }
    /* Re-mark global references strictly from live chunks + DATA */
    for (mi = 0; mi < n_exp; mi++) {
        StMod *m = &s_st_mods[mi];
        CzFile f;
        CzObjHdr oh;
        if (!st_open_mod(&f, inputs[m->in_idx], 0xFF, &oh)) return 0;
        if (!skip_n(&f, oh.code_sz) || !skip_n(&f, oh.data_sz) ||
            !read_obj_syms_lookup(&f, oh.sym_cnt)) {
            czf_close(&f, 0);
            return 0;
        }
        for (i = 0; i < oh.rel_cnt; i++) {
            unsigned char rb[CZ_OBJ_REL_SZ];
            unsigned int roff, rsym;
            LdMSym *ms;
            if (!czf_read(&f, rb, CZ_OBJ_REL_SZ)) { czf_close(&f, 0); return 0; }
            roff = rd_u16(rb + 2);
            rsym = rd_u16(rb + 4);
            if (rsym >= oh.sym_cnt) continue;
            if (rb[0] == CZ_SEC_CODE) {
                int sc = st_find_chunk(m->cbase + roff);
                if (sc < 0 || !(st_chk_load((unsigned int)sc)->flags & 1U)) {
                    continue;
                }
            }
            ms = &s_msyms[rsym];
            if ((ms->flags == CZ_SYM_GLOBAL || ms->flags == CZ_SYM_EXTERN) &&
                ms->val < s_gsym_cnt) {
                gsym_mark_ref(ms->val);
            }
        }
        czf_close(&f, 0);
    }
    s_code_sz = nc;
    return 1;
}

static int st_archive_pass(const char *path, unsigned char in_idx,
                           int *pulled_any)
{
    CzFile f;
    unsigned char hdr[CZ_AR_HDR_SZ];
    unsigned int mod_cnt, i;

    if (!has_unresolved()) return 1;
    if (!czf_open_r(&f, path)) return 0;
    if (!czf_read(&f, hdr, CZ_AR_HDR_SZ) ||
        hdr[0] != CZ_AR_MAGIC0 || hdr[1] != CZ_AR_MAGIC1 ||
        hdr[2] != CZ_AR_MAGIC2 || hdr[3] != CZ_AR_MAGIC3) {
        czf_close(&f, 0);
        return 0;
    }
    mod_cnt = rd_u16(hdr + 4);
    if (mod_cnt > LD_MAX_ARCH) mod_cnt = LD_MAX_ARCH;

    for (i = 0; i < mod_cnt; i++) {
        unsigned char mhdr[CZ_AR_MEM_SZ];
        unsigned int msz, j;
        CzObjHdr oh;
        int needed = 0;

        if (!czf_read(&f, mhdr, CZ_AR_MEM_SZ)) break;
        msz = rd_u16(mhdr + 16);
        if (st_mod_has(in_idx, (unsigned char)i)) {
            if (!skip_n(&f, msz)) break;
            continue;
        }
        if (!read_obj_hdr(&f, &oh) ||
            !skip_n(&f, oh.code_sz) || !skip_n(&f, oh.data_sz) ||
            !read_ar_syms(&f, oh.sym_cnt)) break;

        for (j = 0; j < oh.sym_cnt; j++) {
            CzObjSym *as = &s_ar_syms[j];
            if (as->flags == CZ_SYM_GLOBAL) {
                int gi = gsym_find(as->name);
                if (gi >= 0) {
                    GSym *gs = gsym_load((unsigned int)gi);
                    if (!gs->defined && gs->referenced) {
                        needed = 1;
                        break;
                    }
                }
            }
        }
        if (needed) {
            StMod *m;
            if (s_st_mod_cnt >= ST_MAX_MODS) {
                cz_con_puts("SEZLD: too many modules\n");
                czf_close(&f, 0);
                return 0;
            }
            for (j = 0; j < oh.sym_cnt; j++) {
                char nm[CZ_SYM_NAME_MAX];
                unsigned char sec = s_ar_syms[j].sec;
                unsigned char flg = s_ar_syms[j].flags;
                unsigned int val = s_ar_syms[j].val;
                cz_b_strcpy(nm, s_ar_syms[j].name, sizeof(nm));
                bind_one_sym(j, nm, sec, flg, val,
                             s_code_sz, s_data_sz, s_bss_sz);
            }
            for (j = 0; j < oh.rel_cnt; j++) {
                unsigned char rb[CZ_OBJ_REL_SZ];
                unsigned int rsym;
                if (!czf_read(&f, rb, CZ_OBJ_REL_SZ)) {
                    czf_close(&f, 0);
                    return 0;
                }
                rsym = rd_u16(rb + 4);
                if (rsym < oh.sym_cnt &&
                    (s_msyms[rsym].flags == CZ_SYM_GLOBAL ||
                     s_msyms[rsym].flags == CZ_SYM_EXTERN)) {
                    gsym_mark_ref(s_msyms[rsym].val);
                }
            }
            m = &s_st_mods[s_st_mod_cnt++];
            m->in_idx = in_idx;
            m->mem_idx = (unsigned char)i;
            m->cbase = s_code_sz;
            m->dbase = s_data_sz;
            m->bbase = s_bss_sz;
            m->code_sz = oh.code_sz;
            m->data_sz = oh.data_sz;
            m->chk_start = 0;
            m->chk_cnt = 0;
            s_code_sz += oh.code_sz;
            s_data_sz += oh.data_sz;
            s_bss_sz += oh.bss_sz;
            s_mod_cnt++;
            *pulled_any = 1;
        } else {
            if (!skip_n(&f, oh.rel_cnt * CZ_OBJ_REL_SZ)) break;
        }
        if (oh.flags & CZ_FLG_GC) {
            unsigned int nchk = 0;
            if (!czf_read_u16(&f, &nchk) || !skip_n(&f, nchk * 2)) break;
        }
        if (oh.flags & CZ_FLG_DBG) {
            unsigned int dlen = 0;
            if (!czf_read_u16(&f, &dlen) || !skip_n(&f, dlen)) break;
        }
        if (needed && !has_unresolved()) break;
    }
    czf_close(&f, 0);
    return 1;
}

static unsigned int st_rel_addr(const StMod *m, const LdMSym *ms,
                                unsigned int code_org, unsigned int data_org,
                                unsigned int bss_org)
{
    if (ms->flags == CZ_SYM_GLOBAL || ms->flags == CZ_SYM_EXTERN) {
        return (ms->val < s_gsym_cnt) ? gsym_load(ms->val)->val : 0;
    }
    if (ms->sec == CZ_SEC_CODE) {
        unsigned int raw = m->cbase + ms->val;
        if (m->chk_cnt > 0 && s_gc_cnt > 0) {
            int c = st_find_chunk(raw);
            if (c >= 0) {
                StChunk *ck = st_chk_load((unsigned int)c);
                if (ck->flags & 1U) {
                    raw = ck->new_off + (raw - ck->orig_off);
                }
            }
        }
        return code_org + raw;
    }
    if (ms->sec == CZ_SEC_DATA) return data_org + m->dbase + ms->val;
    if (ms->sec == CZ_SEC_BSS) return bss_org + m->bbase + ms->val;
    return ms->val;
}

static void st_mark_prl(unsigned int off)
{
    unsigned int idx = off >> 3;
    if (idx < ST_PRL_BMP_MAX) {
        s_st_prl_bmp[idx] |= (unsigned char)(0x80U >> (off & 7));
    }
}

static void st_apply_rel(const StMod *m, unsigned char want_sec,
                         unsigned char rtype, unsigned int roff,
                         unsigned int loff, const LdMSym *ms,
                         unsigned int code_org, unsigned int data_org,
                         unsigned int bss_org)
{
    unsigned int addr = st_rel_addr(m, ms, code_org, data_org, bss_org);
    unsigned char tsec;
    unsigned int img_off;
    int alive = 1;

    if (ms->flags == CZ_SYM_GLOBAL || ms->flags == CZ_SYM_EXTERN) {
        tsec = (ms->val < s_gsym_cnt) ? gsym_load(ms->val)->sec : CZ_SEC_ABS;
    } else {
        tsec = ms->sec;
    }
    if (want_sec == CZ_SEC_CODE) {
        unsigned int raw = m->cbase + roff;
        img_off = raw;
        if (m->chk_cnt > 0 && s_gc_cnt > 0) {
            int c = st_find_chunk(raw);
            if (c < 0) {
                alive = 0;
            } else {
                StChunk *ck = st_chk_load((unsigned int)c);
                if (!(ck->flags & 1U)) alive = 0;
                else img_off = ck->new_off + (raw - ck->orig_off);
            }
        }
    } else {
        img_off = s_code_sz + m->dbase + roff;
    }
    if (rtype == CZ_REL_ABS16) {
        wr_u16(s_code + loff, addr + rd_u16(s_code + loff));
        if (s_emit_prl && alive && tsec != CZ_SEC_ABS) {
            st_mark_prl(img_off + 1);
        }
    } else if (rtype == CZ_REL_LO8) {
        s_code[loff] = (unsigned char)((addr + s_code[loff]) & 0xFF);
    } else if (rtype == CZ_REL_HI8) {
        s_code[loff] = (unsigned char)(((addr + s_code[loff]) >> 8) & 0xFF);
        if (s_emit_prl && alive && tsec != CZ_SEC_ABS) {
            st_mark_prl(img_off);
        }
    }
}

static int st_read_data_bytes(const char **inputs, const char *fpath,
                              unsigned int doff, unsigned char *dst,
                              unsigned int n)
{
    unsigned int mi;
    for (mi = 0; mi < s_st_mod_cnt; mi++) {
        StMod *m = &s_st_mods[mi];
        if (doff >= m->dbase && doff + n <= m->dbase + m->data_sz) {
            const char *mp = (m->in_idx == 0xFF) ? fpath : inputs[m->in_idx];
            CzFile f;
            CzObjHdr oh;
            if (!st_open_mod(&f, mp, m->mem_idx, &oh)) return 0;
            if (!skip_n(&f, oh.code_sz) ||
                !skip_n(&f, doff - m->dbase) ||
                !czf_read(&f, dst, n)) {
                czf_close(&f, 0);
                return 0;
            }
            czf_close(&f, 0);
            return 1;
        }
    }
    return 0;
}

static int st_write_window(CzFile *out_f, const StMod *m,
                           unsigned char want_sec, unsigned int win_off,
                           unsigned int win_len)
{
    if (s_emit_prl || s_emit_ovl) {
        if (want_sec == CZ_SEC_CODE && m == &s_st_mods[0] &&
            win_off == 0 && win_len >= 9) {
            if (!(s_st_pcaps & 0x0010U) && s_code[3] == 0xC3) {
                s_code[3] = 0x37; s_code[4] = 0xC9; s_code[5] = 0x00;
                if (s_emit_prl) s_st_prl_bmp[0] &= (unsigned char)~0x04U;
            }
            if (!(s_st_pcaps & 0x0020U) && s_code[6] == 0xC3) {
                s_code[6] = 0x37; s_code[7] = 0xC9; s_code[8] = 0x00;
                if (s_emit_prl) s_st_prl_bmp[1] &= (unsigned char)~0x80U;
            }
        } else if (want_sec == CZ_SEC_DATA) {
            unsigned int k, dlo = m->dbase + win_off, dhi = dlo + win_len;
            for (k = 0; k < 2; k++) {
                if (s_st_pvec_off[k] != 0xFFFFU &&
                    s_st_pvec_off[k] >= dlo &&
                    s_st_pvec_off[k] + 2 <= dhi) {
                    wr_u16(s_code + (s_st_pvec_off[k] - dlo),
                           s_st_pvec_val[k]);
                    if (s_emit_prl) {
                        st_mark_prl(s_code_sz + s_st_pvec_off[k] + 1);
                    }
                }
            }
        }
    }
    if (want_sec != CZ_SEC_CODE || m->chk_cnt == 0 || s_gc_cnt == 0) {
        if (!czf_write(out_f, s_code, win_len)) {
            cz_con_puts("SEZLD: write error (disk full?)\n");
            return 0;
        }
        return 1;
    }
    {
        unsigned int k;
        unsigned int w_end = win_off + win_len;
        for (k = 0; k < m->chk_cnt; k++) {
            StChunk *ck = st_chk_load(m->chk_start + k);
            unsigned int cs, ce, lo, hi;
            if (!(ck->flags & 1U)) continue;
            cs = ck->orig_off - m->cbase;
            ce = cs + ck->size;
            if (ce <= win_off || cs >= w_end) continue;
            lo = (cs > win_off) ? cs : win_off;
            hi = (ce < w_end) ? ce : w_end;
            if (!czf_write(out_f, s_code + (lo - win_off), hi - lo)) {
                cz_con_puts("SEZLD: write error (disk full?)\n");
                return 0;
            }
        }
    }
    return 1;
}

static int st_emit_mod_sec(CzFile *out_f, const StMod *m, const char *path,
                           unsigned char want_sec, unsigned int code_org,
                           unsigned int data_org, unsigned int bss_org)
{
    unsigned int sec_sz = (want_sec == CZ_SEC_CODE) ? m->code_sz : m->data_sz;
    CzFile f;
    CzObjHdr oh;
    unsigned int i;

    if (sec_sz == 0) return 1;

    /* Fast single-pass path when module section fits inside ST_WIN_MAX */
    if (sec_sz <= ST_WIN_MAX) {
        if (!st_open_mod(&f, path, m->mem_idx, &oh)) return 0;
        if (want_sec == CZ_SEC_CODE) {
            if (!czf_read(&f, s_code, oh.code_sz) ||
                !skip_n(&f, oh.data_sz)) { czf_close(&f, 0); return 0; }
        } else {
            if (!skip_n(&f, oh.code_sz) ||
                !czf_read(&f, s_code, oh.data_sz)) { czf_close(&f, 0); return 0; }
        }
        if (!read_obj_syms_lookup(&f, oh.sym_cnt)) {
            czf_close(&f, 0);
            return 0;
        }
        for (i = 0; i < oh.rel_cnt; i++) {
            unsigned char rb[CZ_OBJ_REL_SZ];
            unsigned int roff, rsym;
            if (!czf_read(&f, rb, CZ_OBJ_REL_SZ)) { czf_close(&f, 0); return 0; }
            if (rb[0] != want_sec) continue;
            roff = rd_u16(rb + 2);
            rsym = rd_u16(rb + 4);
            if (rsym >= oh.sym_cnt || roff >= sec_sz) continue;
            if (rb[1] == CZ_REL_ABS16 && roff + 1 >= sec_sz) continue;
            st_apply_rel(m, want_sec, rb[1], roff, roff, &s_msyms[rsym],
                         code_org, data_org, bss_org);
        }
        czf_close(&f, 0);
        return st_write_window(out_f, m, want_sec, 0, sec_sz);
    }

    /* Multi-window path for large modules (> 6 KB) with 1-byte overlap carry */
    if (!st_open_mod(&f, path, m->mem_idx, &oh)) return 0;
    if (!skip_n(&f, oh.code_sz) || !skip_n(&f, oh.data_sz) ||
        !read_obj_syms_lookup(&f, oh.sym_cnt)) {
        czf_close(&f, 0);
        return 0;
    }
    czf_close(&f, 0);

    {
        unsigned int win_off = 0, step = ST_WIN_MAX - 2U;
        unsigned char has_carry = 0, carry_b = 0;

        while (win_off < sec_sz) {
            unsigned int rem = sec_sz - win_off;
            unsigned int win_len = (rem > step) ? step : rem;
            unsigned int extra = (win_off + win_len < sec_sz) ? 1U : 0U;
            unsigned int read_off = win_off + (has_carry ? 1U : 0U);
            unsigned int read_len = win_len + extra - (has_carry ? 1U : 0U);
            unsigned int after_sec;

            if (!st_open_mod(&f, path, m->mem_idx, &oh)) return 0;
            if (want_sec == CZ_SEC_DATA && !skip_n(&f, oh.code_sz)) {
                czf_close(&f, 0);
                return 0;
            }
            if (!skip_n(&f, read_off)) { czf_close(&f, 0); return 0; }
            if (has_carry) s_code[0] = carry_b;
            if (read_len > 0 && !czf_read(&f, s_code + (has_carry ? 1U : 0U),
                                          read_len)) {
                czf_close(&f, 0);
                return 0;
            }
            after_sec = sec_sz - (read_off + read_len);
            if (!skip_n(&f, after_sec)) { czf_close(&f, 0); return 0; }
            if (want_sec == CZ_SEC_CODE && !skip_n(&f, oh.data_sz)) {
                czf_close(&f, 0);
                return 0;
            }
            if (!skip_n(&f, oh.sym_cnt * CZ_OBJ_SYM_SZ)) {
                czf_close(&f, 0);
                return 0;
            }
            for (i = 0; i < oh.rel_cnt; i++) {
                unsigned char rb[CZ_OBJ_REL_SZ];
                unsigned int roff, rsym;
                if (!czf_read(&f, rb, CZ_OBJ_REL_SZ)) {
                    czf_close(&f, 0);
                    return 0;
                }
                if (rb[0] != want_sec) continue;
                roff = rd_u16(rb + 2);
                if (roff < win_off || roff >= win_off + win_len) continue;
                rsym = rd_u16(rb + 4);
                if (rsym >= oh.sym_cnt) continue;
                st_apply_rel(m, want_sec, rb[1], roff, roff - win_off,
                             &s_msyms[rsym], code_org, data_org, bss_org);
            }
            czf_close(&f, 0);
            if (!st_write_window(out_f, m, want_sec, win_off, win_len)) {
                return 0;
            }
            if (extra) {
                carry_b = s_code[win_len];
                has_carry = 1;
            }
            win_off += win_len;
        }
    }
    return 1;
}

static int run_stream_com(const char *out_p, const char **inputs,
                          const unsigned char *is_lib, int n_in)
{
    int i;
    unsigned int mi, code_org, data_org, bss_org, n_exp;
    char fpath[160];
    CzFile out_f;

    s_st_chk_cnt = 0;
    s_st_mod_cnt = 0;
    s_st_chk_ovf = 0;
    fpath[0] = 0;

    for (i = 0; i < n_in; i++) {
        if (!is_lib[i]) {
            if (!st_scan_obj(inputs[i], (unsigned char)i)) return 1;
        }
    }
    n_exp = s_st_mod_cnt;
    if (!st_gc_sections(inputs, n_exp)) return 1;

    for (i = 0; i < n_in; i++) {
        int pulled;
        if (!is_lib[i]) continue;
        do {
            pulled = 0;
            if (!st_archive_pass(inputs[i], (unsigned char)i, &pulled)) {
                return 1;
            }
        } while (pulled);
    }
    if (has_unresolved()) {
        const char *libc_p = 0;
        int libc_i = -1;
        for (i = n_in - 1; i >= 0; i--) {
            if (is_lib[i]) { libc_p = inputs[i]; libc_i = i; break; }
        }
        make_sibling_lib(libc_p, "LIBFLOAT.LIB", fpath, sizeof(fpath));
        if (is_archive_file(fpath)) {
            int pulled, any_flt = 0;
            do {
                pulled = 0;
                if (!st_archive_pass(fpath, 0xFF, &pulled)) return 1;
                if (pulled) any_flt = 1;
            } while (pulled);
            if (any_flt && libc_p && has_unresolved()) {
                do {
                    pulled = 0;
                    if (!st_archive_pass(libc_p, (unsigned char)libc_i,
                                         &pulled)) return 1;
                } while (pulled);
            }
        }
    }

    code_org = s_org;
    data_org = code_org + s_code_sz;
    bss_org = data_org + s_data_sz;
    define_linker_sym("__code_end", CZ_SEC_DATA, 0);
    define_linker_sym("__data_end", CZ_SEC_BSS, 0);
    define_linker_sym("__bss_start", CZ_SEC_BSS, 0);
    define_linker_sym("__bss_end", CZ_SEC_BSS, s_bss_sz);
    define_linker_sym("__bss_size", CZ_SEC_ABS, s_bss_sz);
    for (mi = 0; mi < s_gsym_cnt; mi++) {
        GSym *gs = gsym_load(mi);
        if (!gs->defined) {
            if (gs->referenced) {
                cz_con_puts("SEZLD: undefined symbol: ");
                cz_con_puts(gs->name);
                cz_con_putc('\n');
                s_err_cnt++;
            }
            continue;
        }
        if (gs->sec == CZ_SEC_CODE) {
            gs->val = (unsigned short)(gs->val + code_org);
        } else if (gs->sec == CZ_SEC_DATA) {
            gs->val = (unsigned short)(gs->val + data_org);
        } else if (gs->sec == CZ_SEC_BSS) {
            gs->val = (unsigned short)(gs->val + bss_org);
        }
        gsym_save(mi);
    }
    if (s_err_cnt > 0) return 1;

    if (!czf_open_w(&out_f, out_p)) {
        cz_con_puts("SEZLD: cannot create output\n");
        return 1;
    }
    if (s_emit_prl || s_emit_ovl) {
        unsigned char hdr[256];
        char bname[16];
        unsigned int prog_sz = s_code_sz + s_data_sz;
        unsigned int bmp_sz = (prog_sz + 7) / 8;
        unsigned int caps = s_prl_caps, k;
        unsigned char vmaj = 1, vmin = 0, vpat = 0;
        int gm = gsym_find("_G_se_plugin_meta");
        static const char * const vn[2] = {
            "___se_about_vec", "___se_config_vec"
        };
        static const char * const fn[2] = { "_se_about", "_se_config" };

        if (s_emit_prl && bmp_sz > ST_PRL_BMP_MAX) {
            cz_con_puts("SEZLD: PRL exceeds 32KB\n");
            czf_close(&out_f, 0);
            return 1;
        }
        if (s_emit_prl) {
            for (k = 0; k < bmp_sz; k++) s_st_prl_bmp[k] = 0;
        }
        if (gm >= 0) {
            GSym *gg = gsym_load((unsigned int)gm);
            if (gg->defined && gg->sec == CZ_SEC_DATA) {
                unsigned int doff = gg->val - data_org;
                unsigned char mb[8];
                if (doff + 8 <= s_data_sz &&
                    st_read_data_bytes(inputs, fpath, doff, mb, 8)) {
                    if (!s_has_caps_ov) caps = rd_u16(mb);
                    vmaj = mb[2]; vmin = mb[4]; vpat = mb[6];
                }
            }
        }
        if ((caps & 0x00C0U) == 0) {
            if (prog_sz > 16384U) caps |= 0x00C0U;
            else if (prog_sz > 8192U) caps |= 0x0080U;
            else if (prog_sz > 4096U) caps |= 0x0040U;
        }
        s_st_pcaps = caps;
        for (k = 0; k < 2; k++) {
            int gv = gsym_find(vn[k]);
            int gf = gsym_find(fn[k]);
            s_st_pvec_off[k] = 0xFFFFU;
            s_st_pvec_val[k] = 0;
            if (gv >= 0 && gf >= 0) {
                GSym *gsv = gsym_load((unsigned int)gv);
                GSym *gsf = gsym_load2((unsigned int)gf);
                if (gsv->defined && gsf->defined && gsv->sec == CZ_SEC_DATA) {
                    unsigned int doff = gsv->val - data_org;
                    if (doff + 2 <= s_data_sz) {
                        s_st_pvec_off[k] = doff;
                        s_st_pvec_val[k] = gsf->val;
                    }
                }
            }
        }
        for (k = 0; k < 256; k++) hdr[k] = 0;
        wr_u16(hdr + 0x01, prog_sz);
        wr_u16(hdr + 0x04, s_bss_sz);
        wr_u16(hdr + 0x07, s_emit_ovl ? s_org : 0);
        cz_b_basename(out_p, bname, sizeof(bname));
        for (k = 0; k < 15 && bname[k] && bname[k] != '.'; k++) {
            hdr[0x0C + k] = (unsigned char)cz_b_toupper(bname[k]);
        }
        wr_u16(hdr + 0x1C, caps);
        wr_u16(hdr + 0x1E, 0x0117);
        hdr[0x20] = vmaj; hdr[0x21] = vmin; hdr[0x22] = vpat;
        hdr[0x23] = 0x01;
        cz_b_strcpy((char *)(hdr + 0x24), "2026-12-13", 12);
        if (!czf_write(&out_f, hdr, 256)) {
            czf_close(&out_f, 0);
            return 1;
        }
    }
    for (mi = 0; mi < s_st_mod_cnt; mi++) {
        StMod *m = &s_st_mods[mi];
        const char *mp = (m->in_idx == 0xFF) ? fpath : inputs[m->in_idx];
        if (!st_emit_mod_sec(&out_f, m, mp, CZ_SEC_CODE,
                             code_org, data_org, bss_org)) {
            czf_close(&out_f, 0);
            return 1;
        }
    }
    for (mi = 0; mi < s_st_mod_cnt; mi++) {
        StMod *m = &s_st_mods[mi];
        const char *mp = (m->in_idx == 0xFF) ? fpath : inputs[m->in_idx];
        if (!st_emit_mod_sec(&out_f, m, mp, CZ_SEC_DATA,
                             code_org, data_org, bss_org)) {
            czf_close(&out_f, 0);
            return 1;
        }
    }
    if (s_emit_prl) {
        unsigned int bmp_sz = (s_code_sz + s_data_sz + 7) / 8;
        if (!czf_write(&out_f, s_st_prl_bmp, bmp_sz)) {
            czf_close(&out_f, 0);
            return 1;
        }
    }
    if (!czf_close(&out_f, 0)) {
        cz_con_puts("SEZLD: write error (disk full?)\n");
        return 1;
    }
    if (s_emit_map) write_map_file(out_p);

    cz_con_puts("SEZLD: OK -> ");
    cz_con_puts(out_p);
    cz_con_puts(" (");
    cz_con_udec(s_mod_cnt);
    cz_con_puts(" mods, C:");
    cz_con_udec(s_code_sz);
    cz_con_puts(" D:");
    cz_con_udec(s_data_sz);
    cz_con_puts(" B:");
    cz_con_udec(s_bss_sz);
    cz_con_puts(")\n");
    return 0;
}

#ifndef __CPM__
static int should_stream_com(const char **inputs, const unsigned char *is_lib,
                             int n_in)
{
    int i;
    unsigned long sum_c = 0, sum_d = 0, sum_r = 0;
    if (s_force_stream) return 1;
    if (s_emit_prl || s_emit_ovl || s_emit_dbg) return 0;
    for (i = 0; i < n_in; i++) {
        CzFile f;
        CzObjHdr oh;
        if (is_lib[i]) continue;
        if (!czf_open_r(&f, inputs[i])) continue;
        if (read_obj_hdr(&f, &oh)) {
            if (oh.flags & CZ_FLG_DBG) { czf_close(&f, 0); return 0; }
            sum_c += oh.code_sz;
            sum_d += oh.data_sz;
            sum_r += oh.rel_cnt;
        }
        czf_close(&f, 0);
    }
    return (sum_c + 1536UL > (unsigned long)LD_MAX_CODE ||
            sum_d + 512UL > (unsigned long)LD_MAX_DATA ||
            sum_r + 160UL > (unsigned long)LD_MAX_RELS);
}
#endif

static unsigned char ld_parse_u8(const char *s)
{
    unsigned int v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10U + (unsigned int)(*s++ - '0');
        if (v > 255U) v = 255U;
    }
    return (unsigned char)v;
}

static int ld_load_rsp(const char *path, const char **out_av, int *out_ac,
                       int max_av)
{
    CzFile f;
    int ch;
    int in_tok = 0, in_cmt = 0;
    unsigned int tok_start = 0;

    if (!czf_open_r(&f, path)) {
        cz_con_puts("SEZLD: cannot open response file: ");
        cz_con_puts(path);
        cz_con_putc('\n');
        return 0;
    }
    while ((ch = czf_getc(&f)) >= 0 && ch != 0x1A) {
        if (ch == '\r') continue;
        if (in_cmt) {
            if (ch == '\n') in_cmt = 0;
            continue;
        }
        if (!in_tok && (ch == ';' || ch == '#')) {
            in_cmt = 1;
            continue;
        }
        if (ch == ' ' || ch == '\t' || ch == '\n') {
            if (in_tok) {
                if (s_rsp_used < LD_RSP_SZ) s_rsp_buf[s_rsp_used++] = 0;
                if (*out_ac < max_av) {
                    out_av[(*out_ac)++] = &s_rsp_buf[tok_start];
                }
                in_tok = 0;
            }
            continue;
        }
        if (!in_tok) {
            tok_start = s_rsp_used;
            in_tok = 1;
        }
        if (s_rsp_used + 1U < LD_RSP_SZ) {
            s_rsp_buf[s_rsp_used++] = (char)ch;
        }
    }
    if (in_tok) {
        if (s_rsp_used < LD_RSP_SZ) s_rsp_buf[s_rsp_used++] = 0;
        if (*out_ac < max_av) out_av[(*out_ac)++] = &s_rsp_buf[tok_start];
    }
    czf_close(&f, 0);
    return 1;
}

static int run_czld(int argc, char **argv)
{
    const char *exp_av[LD_MAX_INPUTS + 20];
    const char *inputs[LD_MAX_INPUTS];
    unsigned char is_lib[LD_MAX_INPUTS];
    int exp_ac = 0, n_in = 0, i, rc = 0;
    unsigned int hi;
    const char *out_p = 0;
    unsigned char has_org = 0;

    s_code_sz = 0; s_data_sz = 0; s_bss_sz = 0;
    s_gsym_cnt = 0; s_mod_cnt = 0; s_st_chk_cnt = 0; s_st_mod_cnt = 0;
    s_org = 0x0100; s_emit_prl = 0; s_emit_ovl = 0; s_emit_map = 0;
    s_emit_dbg = 0; s_gc_sections = 1; s_gc_bytes = 0; s_gc_cnt = 0;
    s_err_cnt = 0; s_force_stream = 0;
    s_has_caps_ov = 0; s_prl_caps = 0x0001;
    s_ld_mem_policy = CZ_MEM_AUTO; s_ld_far_active = 0;
    s_ld_req_banks = 0; s_ld_mem_map = 0; s_rsp_used = 0;
    for (hi = 0; hi < LD_GSYM_HASH; hi++) s_gsym_head[hi] = 0xFFFFU;
#ifndef __CPM__
    s_rel_cnt = 0; s_chk_cnt = 0; s_has_dbg = 0; s_has_banked = 0;
    s_chk_ovf = 0; s_bnk_cfg_off = 0; s_bnk_cnt = 0;
#endif

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '@' && a[1]) {
            if (!ld_load_rsp(a + 1, exp_av, &exp_ac, LD_MAX_INPUTS + 20)) {
                return 1;
            }
        } else if (exp_ac < LD_MAX_INPUTS + 20) {
            exp_av[exp_ac++] = a;
        }
    }

    for (i = 0; i < exp_ac; i++) {
        const char *a = exp_av[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-v") == 0 ||
                cz_b_stricmp(a, "--version") == 0) {
#ifdef __CPM__
                cz_con_puts("SEZLD.COM ");
#else
                cz_con_puts("sezld ");
#endif
                cz_con_puts(SECZ80_VER_STR);
                cz_con_putc('\n');
                return 0;
            }
            if (cz_b_stricmp(a, "-o") == 0 && i + 1 < exp_ac) {
                out_p = exp_av[++i];
            } else if (cz_b_stricmp(a, "-mauto") == 0) {
                s_ld_mem_policy = CZ_MEM_AUTO;
            } else if (cz_b_stricmp(a, "-mfar") == 0) {
                s_ld_mem_policy = CZ_MEM_FAR;
            } else if (cz_b_stricmp(a, "-mtpa") == 0) {
                s_ld_mem_policy = CZ_MEM_TPA;
            } else if (cz_b_stricmp(a, "-mmap") == 0) {
                s_ld_mem_map = 1;
            } else if (cz_b_stricmp(a, "-mbanks") == 0 && i + 1 < exp_ac) {
                s_ld_req_banks = ld_parse_u8(exp_av[++i]);
                if (s_ld_req_banks < 2) {
                    cz_con_puts("SEZLD: -MBANKS >= 2\n");
                    return 1;
                }
            } else if (cz_b_stricmp(a, "-prl") == 0 ||
                       cz_b_stricmp(a, "-mprl") == 0) {
                s_emit_prl = 1; s_emit_ovl = 0;
            } else if (cz_b_stricmp(a, "-ovl") == 0 ||
                       cz_b_stricmp(a, "-movl") == 0) {
                s_emit_ovl = 1; s_emit_prl = 0;
            } else if (cz_b_stricmp(a, "-org") == 0 && i + 1 < exp_ac) {
                s_org = parse_hex_arg(exp_av[++i]);
                has_org = 1;
            } else if (cz_b_stricmp(a, "-caps") == 0 && i + 1 < exp_ac) {
                s_prl_caps = parse_hex_arg(exp_av[++i]);
                s_has_caps_ov = 1;
            } else if (cz_b_stricmp(a, "-m") == 0) {
                s_emit_map = 1;
            } else if (cz_b_stricmp(a, "-g") == 0) {
                s_emit_dbg = 1;
            } else if (cz_b_stricmp(a, "-stream") == 0) {
                s_force_stream = 1;
            } else if (cz_b_stricmp(a, "--gc-sections") == 0 ||
                       cz_b_stricmp(a, "-gc") == 0) {
                s_gc_sections = 1;
            } else if (cz_b_stricmp(a, "--no-gc-sections") == 0 ||
                       cz_b_stricmp(a, "-nogc") == 0) {
                s_gc_sections = 0;
            }
        } else if (n_in < LD_MAX_INPUTS) {
            inputs[n_in++] = a;
        }
    }

    cz_far_probe(&s_ld_far, s_ld_req_banks);
    if (s_ld_mem_map || n_in > 0) {
        unsigned char pb = (s_ld_far.max_banks >= 2) ? 2 : 0;
        cz_far_print_probe("SEZLD", &s_ld_far, s_ld_mem_policy,
                           LD_TPA_GSYMS, LD_FAR_GSYMS, pb);
    }
    if (s_ld_mem_map) {
        cz_far_host_free();
        return 0;
    }
    if (n_in == 0) {
        cz_con_puts("Usage: SEZLD [-MAUTO|-MFAR|-MTPA] [-m] [-o OUT] "
                    "[@LIST] M1.OBJ ... [LIBC.LIB]\n");
        cz_far_host_free();
        return 1;
    }
    if (s_ld_mem_policy == CZ_MEM_FAR) {
        if (!ld_far_activate()) {
            cz_con_puts("SEZLD: -MFAR needs >=2 banks\n");
            cz_far_host_free();
            return 1;
        }
    }
    if (s_emit_ovl && !has_org) s_org = 0xBA00;
    if (!out_p) {
        out_p = s_emit_prl ? "OUT.PRL" : (s_emit_ovl ? "OUT.OVL" : "OUT.COM");
    }

    for (i = 0; i < n_in; i++) {
        is_lib[i] = (unsigned char)is_archive_file(inputs[i]);
    }
#ifdef __CPM__
    if (s_emit_dbg) {
        cz_con_puts("SEZLD.COM: -g requires host sezld\n");
        cz_far_host_free();
        return 1;
    }
    rc = run_stream_com(out_p, inputs, is_lib, n_in);
    cz_far_host_free();
    return rc;
#else
    if (should_stream_com(inputs, is_lib, n_in)) {
        rc = run_stream_com(out_p, inputs, is_lib, n_in);
        cz_far_host_free();
        return rc;
    }

    /* First load all explicit .OBJ files */
    for (i = 0; i < n_in; i++) {
        s_in_cbase[i] = s_code_sz;
        if (!is_lib[i]) {
            if (!load_obj_file(inputs[i])) return 1;
        }
    }

    /* Strip unreferenced user functions BEFORE pulling library archives */
    gc_code_sections();

    /* If any live banked chunks remain, request hb_bnk runtime & reserve cfg */
    if (s_has_banked) {
        unsigned int k, has_b = 0;
        for (k = 0; k < s_chk_cnt; k++) {
            if (s_chunks[k].banked) { has_b = 1; break; }
        }
        if (has_b) {
            int gi_bc = gsym_get("___cz_bnkcall");
            int gi_cfg = gsym_get("___cz_bnk_cfg");
            GSym *gc;
            gsym_mark_ref((unsigned int)gi_bc);
            s_bnk_cfg_off = s_data_sz;
            if (s_data_sz + 12 <= LD_MAX_DATA) {
                for (k = 0; k < 12; k++) s_data[s_data_sz++] = 0;
            }
            gc = gsym_load((unsigned int)gi_cfg);
            gc->defined = 1;
            gc->sec = CZ_SEC_DATA;
            gc->val = (unsigned short)s_bnk_cfg_off;
            gsym_save((unsigned int)gi_cfg);
        } else {
            s_has_banked = 0;
        }
    }

    /* Iteratively pull required modules from each .LIB archive */
    for (i = 0; i < n_in; i++) {
        unsigned int k;
        int pulled;
        if (!is_lib[i]) continue;
        for (k = 0; k < LD_MAX_ARCH; k++) s_arch_pulled[k] = 0;
        do {
            pulled = 0;
            if (!archive_pass(inputs[i], &pulled)) return 1;
        } while (pulled);
    }

    /* Auto-link LIBFLOAT.LIB whenever float/math symbols remain unresolved */
    if (has_unresolved()) {
        char fpath[160];
        const char *libc_p = 0;
        for (i = n_in - 1; i >= 0; i--) {
            if (is_lib[i]) { libc_p = inputs[i]; break; }
        }
        make_sibling_lib(libc_p, "LIBFLOAT.LIB", fpath, sizeof(fpath));
        if (is_archive_file(fpath)) {
            unsigned int k;
            int pulled, any_flt = 0;
            for (k = 0; k < LD_MAX_ARCH; k++) s_arch_pulled[k] = 0;
            do {
                pulled = 0;
                if (!archive_pass(fpath, &pulled)) return 1;
                if (pulled) any_flt = 1;
            } while (pulled);
            if (any_flt && libc_p && has_unresolved()) {
                for (k = 0; k < LD_MAX_ARCH; k++) s_arch_pulled[k] = 0;
                do {
                    pulled = 0;
                    if (!archive_pass(libc_p, &pulled)) return 1;
                } while (pulled);
            }
        }
    }

    /* Second GC pass strips unused sibling functions from pulled .LIB mods */
    gc_code_sections();

    /* Extract __banked chunks to <PROG>.BNK and emit Bank-0 call stubs */
    if (!pack_banked_sections(out_p)) return 1;

    /* Emit <PROG>.DBG BEFORE resolve_and_patch zeroes s_prl_bmp/s_chunks */
    write_dbg_file(out_p, inputs, is_lib, n_in);

    if (!resolve_and_patch()) return 1;
    if (!write_image(out_p)) return 1;

    cz_con_puts("SEZLD: OK -> ");
    cz_con_puts(out_p);
    cz_con_puts(" (");
    cz_con_udec(s_mod_cnt);
    cz_con_puts(" mods, C:");
    cz_con_udec(s_code_sz);
    cz_con_puts(" D:");
    cz_con_udec(s_data_sz);
    cz_con_puts(" B:");
    cz_con_udec(s_bss_sz);
    cz_con_puts(")\n");
    cz_far_host_free();
    return 0;
#endif
}

#ifdef __CPM__
static char s_cmd[130];
static char *s_av[16];
int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd, s_av, 16);
    int rc = run_czld(ac, s_av);
    if (rc != 0) czf_erase("A:$$$.SUB");
    return rc;
}
#else
int main(int argc, char **argv)
{
    return run_czld(argc - 1, argv + 1);
}
#endif
