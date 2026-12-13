/*
 * czld_main.c - Multi-Module Relocating Linker for CZ01/SEZAR (SEZLD/SEZLD.COM)
 * Links .OBJ modules and .LIB archives with dead-code stripping.
 * Outputs CP/M .COM, CP/M 3 / SE.COM .PRL (-prl), and optional .MAP (-m).
 */

#include "cz80_obj.h"

#ifdef __CPM__
#define LD_FAST        __z88dk_fastcall
#define LD_MAX_CODE    14336
#define LD_MAX_DATA    2560
#define LD_MAX_GSYMS   256
#define LD_MAX_MSYMS   256
#define LD_MAX_RELS    640
#define LD_MAX_CHUNKS  96
#define LD_MAX_INPUTS  12
#define LD_MAX_ARCH    128
#else
#define LD_FAST
#define LD_MAX_CODE    32768
#define LD_MAX_DATA    16384
#define LD_MAX_GSYMS   1024
#define LD_MAX_MSYMS   512
#define LD_MAX_RELS    4096
#define LD_MAX_CHUNKS  512
#define LD_MAX_INPUTS  64
#define LD_MAX_ARCH    256
#endif

typedef struct {
    char          name[CZ_SYM_NAME_MAX];
    unsigned char sec;
    unsigned char defined;
    unsigned char referenced;
    unsigned int  val;       /* section offset during load; final addr later */
} GSym;

typedef struct {
    unsigned char sec;       /* target section (CODE/DATA) */
    unsigned char type;      /* REL_ABS16/LO8/HI8 */
    unsigned char is_global; /* 1=gsym idx, 0=local sec+val */
    unsigned char loc_sec;
    unsigned int  off;       /* offset in combined CODE or DATA */
    unsigned int  target;    /* gsym idx OR local section offset */
} LdRel;

typedef struct {
    unsigned int  old_off;
    unsigned int  size;
    unsigned int  new_off;
    unsigned char live;
    unsigned char gc_ok;
} LdChunk;

static unsigned char s_code[LD_MAX_CODE];
static unsigned char s_data[LD_MAX_DATA];
static GSym          s_gsyms[LD_MAX_GSYMS];
static LdRel         s_rels[LD_MAX_RELS];
static unsigned char s_arch_pulled[LD_MAX_ARCH];

/* Non-overlapping lifetime overlays keep SEZLD.COM CCP headroom ample */
static union {
    CzObjSym     msyms[LD_MAX_MSYMS];
    unsigned int map_ord[LD_MAX_GSYMS];
} s_sym_u;
#define s_msyms   s_sym_u.msyms
#define s_map_ord s_sym_u.map_ord

static union {
    LdChunk       chunks[LD_MAX_CHUNKS];
    unsigned char prl_bmp[(LD_MAX_CODE + LD_MAX_DATA + 7) / 8];
} s_gc_u;
#define s_chunks  s_gc_u.chunks
#define s_prl_bmp s_gc_u.prl_bmp

static unsigned int  s_code_sz = 0;
static unsigned int  s_data_sz = 0;
static unsigned int  s_bss_sz = 0;
static unsigned int  s_gsym_cnt = 0;
static unsigned int  s_rel_cnt = 0;
static unsigned int  s_chk_cnt = 0;
static unsigned int  s_mod_cnt = 0;
static unsigned int  s_org = 0x0100;
static unsigned char s_emit_prl = 0;
static unsigned char s_emit_map = 0;
static unsigned char s_gc_sections = 1;
static unsigned char s_chk_ovf = 0;
static unsigned int  s_gc_bytes = 0;
static unsigned int  s_gc_cnt = 0;
static unsigned int  s_prl_caps = 0x0001;
static unsigned int  s_err_cnt = 0;

static unsigned int rd_u16(const unsigned char *p) LD_FAST
{
    return (unsigned int)p[0] | ((unsigned int)p[1] << 8);
}

static void wr_u16(unsigned char *p, unsigned int v)
{
    p[0] = (unsigned char)(v & 0xFF);
    p[1] = (unsigned char)((v >> 8) & 0xFF);
}

static int gsym_find(const char *name)
{
    unsigned int i;
    for (i = 0; i < s_gsym_cnt; i++) {
        if (cz_b_strcmp(s_gsyms[i].name, name) == 0) return (int)i;
    }
    return -1;
}

static int gsym_get(const char *name)
{
    int idx = gsym_find(name);
    if (idx >= 0) return idx;
    if (s_gsym_cnt >= LD_MAX_GSYMS) {
        cz_con_puts("SEZLD: global symbol table full\n");
        s_err_cnt++;
        return 0;
    }
    idx = (int)s_gsym_cnt++;
    cz_b_strcpy(s_gsyms[idx].name, name, CZ_SYM_NAME_MAX);
    s_gsyms[idx].sec = CZ_SEC_UNDEF;
    s_gsyms[idx].defined = 0;
    s_gsyms[idx].referenced = 0;
    s_gsyms[idx].val = 0;
    return idx;
}

static int skip_n(CzFile *f, unsigned int n)
{
    unsigned char tmp[64];
    while (n > 0) {
        unsigned int c = (n > 64) ? 64 : n;
        if (!czf_read(f, tmp, c)) return 0;
        n -= c;
    }
    return 1;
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

static int read_obj_syms(CzFile *f, unsigned int cnt)
{
    unsigned int i, j;
    unsigned char sb[CZ_OBJ_SYM_SZ];
    if (cnt > LD_MAX_MSYMS) {
        cz_con_puts("SEZLD: module symbol table too large\n");
        s_err_cnt++;
        return 0;
    }
    for (i = 0; i < cnt; i++) {
        if (!czf_read(f, sb, CZ_OBJ_SYM_SZ)) return 0;
        for (j = 0; j < CZ_SYM_NAME_MAX; j++) s_msyms[i].name[j] = (char)sb[j];
        s_msyms[i].name[CZ_SYM_NAME_MAX - 1] = 0;
        s_msyms[i].sec   = sb[CZ_SYM_NAME_MAX];
        s_msyms[i].flags = sb[CZ_SYM_NAME_MAX + 1];
        s_msyms[i].val   = rd_u16(sb + CZ_SYM_NAME_MAX + 2);
    }
    return 1;
}

static int commit_obj_stream(CzFile *f, const CzObjHdr *oh)
{
    unsigned int cbase = s_code_sz;
    unsigned int dbase = s_data_sz;
    unsigned int bbase = s_bss_sz;
    unsigned int i;

    /* Register globals & externs */
    for (i = 0; i < oh->sym_cnt; i++) {
        CzObjSym *ms = &s_msyms[i];
        if (ms->flags == CZ_SYM_GLOBAL) {
            int gi = gsym_get(ms->name);
            if (s_gsyms[gi].defined) {
                cz_con_puts("SEZLD: duplicate symbol: ");
                cz_con_puts(ms->name);
                cz_con_putc('\n');
                s_err_cnt++;
            } else {
                s_gsyms[gi].defined = 1;
                s_gsyms[gi].sec = ms->sec;
                if (ms->sec == CZ_SEC_CODE) s_gsyms[gi].val = cbase + ms->val;
                else if (ms->sec == CZ_SEC_DATA) s_gsyms[gi].val = dbase + ms->val;
                else if (ms->sec == CZ_SEC_BSS) s_gsyms[gi].val = bbase + ms->val;
                else s_gsyms[gi].val = ms->val;
            }
        } else if (ms->flags == CZ_SYM_EXTERN) {
            int gi = gsym_get(ms->name);
            s_gsyms[gi].referenced = 1;
        }
    }

    /* Load relocations and bind immediately to global or local section */
    for (i = 0; i < oh->rel_cnt; i++) {
        unsigned char rb[CZ_OBJ_REL_SZ];
        unsigned char rsec, rtype;
        unsigned int roff, rsym;
        CzObjSym *ms;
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
        lr->sec = rsec;
        lr->type = rtype;
        lr->off = (rsec == CZ_SEC_CODE ? cbase : dbase) + roff;
        if (ms->flags == CZ_SYM_GLOBAL || ms->flags == CZ_SYM_EXTERN) {
            int gi = gsym_get(ms->name);
            s_gsyms[gi].referenced = 1;
            lr->is_global = 1;
            lr->loc_sec = 0;
            lr->target = (unsigned int)gi;
        } else {
            lr->is_global = 0;
            lr->loc_sec = ms->sec;
            if (ms->sec == CZ_SEC_CODE) lr->target = cbase + ms->val;
            else if (ms->sec == CZ_SEC_DATA) lr->target = dbase + ms->val;
            else if (ms->sec == CZ_SEC_BSS) lr->target = bbase + ms->val;
            else lr->target = ms->val;
        }
    }

    /* Record CODE sub-section chunks for section-level GC */
    if (oh->flags & CZ_FLG_GC) {
        unsigned int nchk = 0, cur = cbase;
        if (!czf_read_u16(f, &nchk)) return 0;
        for (i = 0; i < nchk; i++) {
            unsigned int csz = 0;
            if (!czf_read_u16(f, &csz)) return 0;
            if (csz == 0) continue;
            if (s_chk_cnt < LD_MAX_CHUNKS) {
                LdChunk *ck = &s_chunks[s_chk_cnt++];
                ck->old_off = cur;
                ck->size = csz;
                ck->new_off = 0;
                ck->live = 0;
                ck->gc_ok = 1;
            } else {
                s_chk_ovf = 1;
            }
            cur += csz;
        }
    } else if (oh->code_sz > 0) {
        if (s_chk_cnt < LD_MAX_CHUNKS) {
            LdChunk *ck = &s_chunks[s_chk_cnt++];
            ck->old_off = cbase;
            ck->size = oh->code_sz;
            ck->new_off = 0;
            ck->live = 1;
            ck->gc_ok = 0;
        } else {
            s_chk_ovf = 1;
        }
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
    if (!read_obj_syms(f, oh->sym_cnt)) return 0;
    return commit_obj_stream(f, oh);
}

static int has_unresolved(void)
{
    unsigned int i;
    for (i = 0; i < s_gsym_cnt; i++) {
        if (s_gsyms[i].referenced && !s_gsyms[i].defined) {
            if (cz_b_strcmp(s_gsyms[i].name, "__code_end") == 0 ||
                cz_b_strcmp(s_gsyms[i].name, "__data_end") == 0 ||
                cz_b_strcmp(s_gsyms[i].name, "__bss_start") == 0 ||
                cz_b_strcmp(s_gsyms[i].name, "__bss_end") == 0 ||
                cz_b_strcmp(s_gsyms[i].name, "__bss_size") == 0) {
                continue;
            }
            return 1;
        }
    }
    return 0;
}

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
            if (!skip_n(&f, oh.code_sz + oh.data_sz)) break;
        }
        if (!read_obj_syms(&f, oh.sym_cnt)) break;

        for (j = 0; j < oh.sym_cnt; j++) {
            if (s_msyms[j].flags == CZ_SYM_GLOBAL) {
                int gi = gsym_find(s_msyms[j].name);
                if (gi >= 0 && !s_gsyms[gi].defined &&
                    s_gsyms[gi].referenced) {
                    needed = 1;
                    break;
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
        }
    }
    czf_close(&f, 0);
    return 1;
}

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
    if (gi >= 0 && !s_gsyms[gi].defined) {
        s_gsyms[gi].defined = 1;
        s_gsyms[gi].sec = sec;
        s_gsyms[gi].val = val;
    }
}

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
        if (!s_gsyms[i].defined) {
            if (s_gsyms[i].referenced) {
                cz_con_puts("SEZLD: undefined symbol: ");
                cz_con_puts(s_gsyms[i].name);
                cz_con_putc('\n');
                s_err_cnt++;
            }
            continue;
        }
        if (s_gsyms[i].sec == CZ_SEC_CODE) s_gsyms[i].val += code_org;
        else if (s_gsyms[i].sec == CZ_SEC_DATA) s_gsyms[i].val += data_org;
        else if (s_gsyms[i].sec == CZ_SEC_BSS) s_gsyms[i].val += bss_org;
    }
    if (s_err_cnt > 0) return 0;

    for (i = 0; i < sizeof(s_prl_bmp); i++) s_prl_bmp[i] = 0;

    for (i = 0; i < s_rel_cnt; i++) {
        LdRel *lr = &s_rels[i];
        unsigned int addr = 0;
        unsigned char tsec;
        unsigned char *buf = (lr->sec == CZ_SEC_CODE) ? s_code : s_data;
        unsigned int img_off = (lr->sec == CZ_SEC_CODE) ?
                               lr->off : (s_code_sz + lr->off);

        if (lr->is_global) {
            addr = s_gsyms[lr->target].val;
            tsec = s_gsyms[lr->target].sec;
        } else {
            tsec = lr->loc_sec;
            if (tsec == CZ_SEC_CODE) addr = code_org + lr->target;
            else if (tsec == CZ_SEC_DATA) addr = data_org + lr->target;
            else if (tsec == CZ_SEC_BSS) addr = bss_org + lr->target;
            else addr = lr->target;
        }

        if (lr->type == CZ_REL_ABS16) {
            unsigned int addend = rd_u16(buf + lr->off);
            wr_u16(buf + lr->off, addr + addend);
            if (s_emit_prl && tsec != CZ_SEC_ABS) {
                mark_prl_bit(img_off + 1);
            }
        } else if (lr->type == CZ_REL_LO8) {
            buf[lr->off] = (unsigned char)((addr + buf[lr->off]) & 0xFF);
        } else if (lr->type == CZ_REL_HI8) {
            buf[lr->off] = (unsigned char)(((addr + buf[lr->off]) >> 8) & 0xFF);
            if (s_emit_prl && tsec != CZ_SEC_ABS) mark_prl_bit(img_off);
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

    /* Root 2: _CZ_START and _main if defined in CODE */
    gi = gsym_find("_CZ_START");
    if (gi >= 0 && s_gsyms[gi].defined && s_gsyms[gi].sec == CZ_SEC_CODE) {
        int c = find_chunk(s_gsyms[gi].val);
        if (c >= 0) s_chunks[c].live = 1;
    }
    gi = gsym_find("_main");
    if (gi >= 0 && s_gsyms[gi].defined && s_gsyms[gi].sec == CZ_SEC_CODE) {
        int c = find_chunk(s_gsyms[gi].val);
        if (c >= 0) s_chunks[c].live = 1;
    }

    /* Fixed-point reachability from live CODE chunks and all DATA relocs */
    do {
        changed = 0;
        for (i = 0; i < s_rel_cnt; i++) {
            LdRel *lr = &s_rels[i];
            int tc = -1;
            if (lr->sec == CZ_SEC_CODE) {
                int sc = find_chunk(lr->off);
                if (sc < 0 || !s_chunks[sc].live) continue;
            }
            if (lr->is_global) {
                GSym *gs = &s_gsyms[lr->target];
                if (gs->defined && gs->sec == CZ_SEC_CODE) {
                    tc = find_chunk(gs->val);
                }
            } else if (lr->loc_sec == CZ_SEC_CODE) {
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
        s_gsyms[i].referenced = 0;
        if (s_gsyms[i].defined && s_gsyms[i].sec == CZ_SEC_CODE) {
            int c = find_chunk(s_gsyms[i].val);
            if (c >= 0 && s_chunks[c].live) {
                s_gsyms[i].val = s_chunks[c].new_off +
                                 (s_gsyms[i].val - s_chunks[c].old_off);
            } else {
                s_gsyms[i].defined = 0;
                s_gsyms[i].sec = CZ_SEC_UNDEF;
                s_gsyms[i].val = 0;
            }
        }
    }

    /* Compact and remap relocations, re-marking live global references */
    for (i = 0; i < s_rel_cnt; i++) {
        LdRel *src = &s_rels[i];
        LdRel *dst;
        unsigned int roff = src->off;
        unsigned int rtgt = src->target;
        if (src->sec == CZ_SEC_CODE) {
            int sc = find_chunk(roff);
            if (sc < 0 || !s_chunks[sc].live) continue;
            roff = s_chunks[sc].new_off + (roff - s_chunks[sc].old_off);
        }
        if (src->is_global) {
            s_gsyms[rtgt].referenced = 1;
        } else if (src->loc_sec == CZ_SEC_CODE) {
            int tc = find_chunk(rtgt);
            if (tc >= 0 && s_chunks[tc].live) {
                rtgt = s_chunks[tc].new_off + (rtgt - s_chunks[tc].old_off);
            }
        }
        dst = &s_rels[nr++];
        dst->sec = src->sec;
        dst->type = src->type;
        dst->is_global = src->is_global;
        dst->loc_sec = src->loc_sec;
        dst->off = roff;
        dst->target = rtgt;
    }
    s_rel_cnt = nr;
    s_code_sz = nc;

    /* Compact chunk table itself so a subsequent GC pass stays exact */
    for (i = 0; i < s_chk_cnt; i++) {
        if (s_chunks[i].live) {
            LdChunk *src = &s_chunks[i];
            LdChunk *dst = &s_chunks[nlive++];
            dst->old_off = src->new_off;
            dst->size = src->size;
            dst->new_off = src->new_off;
            dst->live = 1;
            dst->gc_ok = src->gc_ok;
        }
    }
    s_chk_cnt = nlive;
}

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
    unsigned int i, j, dot = 0, cnt = 0;
    unsigned int code_end = s_org + s_code_sz;
    unsigned int data_end = code_end + s_data_sz;
    unsigned int bss_end  = data_end + s_bss_sz;
    unsigned char has_dot = 0;

    for (i = 0; out_path[i] && i + 5 < sizeof(mpath); i++) {
        mpath[i] = out_path[i];
        if (out_path[i] == '.') { dot = i; has_dot = 1; }
        else if (out_path[i] == '/' || out_path[i] == '\\' ||
                 out_path[i] == ':') has_dot = 0;
    }
    if (has_dot) i = dot;
    cz_b_strcpy(mpath + i, ".MAP", sizeof(mpath) - i);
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
    for (i = 0; i < s_gsym_cnt; i++) {
        if (!s_gsyms[i].defined) continue;
        j = cnt++;
        while (j > 0) {
            unsigned int pi = s_map_ord[j - 1];
            if (s_gsyms[pi].val < s_gsyms[i].val ||
                (s_gsyms[pi].val == s_gsyms[i].val &&
                 s_gsyms[pi].sec <= s_gsyms[i].sec)) break;
            s_map_ord[j] = pi;
            j--;
        }
        s_map_ord[j] = i;
    }

    for (i = 0; i < cnt; i++) {
        GSym *gs = &s_gsyms[s_map_ord[i]];
        unsigned int ssz = 0, sec_top = 0;
        if (gs->sec == CZ_SEC_CODE) sec_top = code_end;
        else if (gs->sec == CZ_SEC_DATA) sec_top = data_end;
        else if (gs->sec == CZ_SEC_BSS) sec_top = bss_end;
        if (sec_top >= gs->val) {
            unsigned int nxt = sec_top;
            for (j = i + 1; j < cnt; j++) {
                GSym *ns = &s_gsyms[s_map_ord[j]];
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
    if (!czf_close(&f, 0x1A)) {
        cz_con_puts("SEZLD: map write error (disk full?)\n");
    }
}

static int write_image(const char *out_path)
{
    CzFile f;
    unsigned int prog_sz = s_code_sz + s_data_sz;

    if (!czf_open_w(&f, out_path)) {
        cz_con_puts("SEZLD: cannot create output\n");
        return 0;
    }
    if (s_emit_prl) {
        unsigned char hdr[256];
        char bname[16];
        unsigned int i, bmp_sz = (prog_sz + 7) / 8;

        for (i = 0; i < 256; i++) hdr[i] = 0;
        wr_u16(hdr + 0x01, prog_sz);
        wr_u16(hdr + 0x04, s_bss_sz);
        cz_b_basename(out_path, bname, sizeof(bname));
        for (i = 0; i < 15 && bname[i] && bname[i] != '.'; i++) {
            hdr[0x0C + i] = (unsigned char)cz_b_toupper(bname[i]);
        }
        wr_u16(hdr + 0x1C, s_prl_caps);
        wr_u16(hdr + 0x1E, 0x0117);
        czf_write(&f, hdr, 256);
        czf_write(&f, s_code, s_code_sz);
        czf_write(&f, s_data, s_data_sz);
        czf_write(&f, s_prl_bmp, bmp_sz);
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

static int run_czld(int argc, char **argv)
{
    const char *inputs[LD_MAX_INPUTS];
    unsigned char is_lib[LD_MAX_INPUTS];
    int n_in = 0, i;
    const char *out_p = 0;

    s_code_sz = 0; s_data_sz = 0; s_bss_sz = 0;
    s_gsym_cnt = 0; s_rel_cnt = 0; s_chk_cnt = 0; s_mod_cnt = 0;
    s_org = 0x0100; s_emit_prl = 0; s_emit_map = 0;
    s_gc_sections = 1; s_chk_ovf = 0; s_gc_bytes = 0; s_gc_cnt = 0;
    s_prl_caps = 0x0001; s_err_cnt = 0;

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-o") == 0 && i + 1 < argc) {
                out_p = argv[++i];
            } else if (cz_b_stricmp(a, "-prl") == 0) {
                s_emit_prl = 1;
            } else if (cz_b_stricmp(a, "-m") == 0) {
                s_emit_map = 1;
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
    if (n_in == 0) {
        cz_con_puts("Usage: SEZLD [-prl] [-m] [-gc|-nogc] [-o OUT.COM] "
                    "M1.OBJ ... [LIBC.LIB]\n");
        return 1;
    }
    if (!out_p) out_p = s_emit_prl ? "OUT.PRL" : "OUT.COM";

    /* First load all explicit .OBJ files */
    for (i = 0; i < n_in; i++) {
        is_lib[i] = (unsigned char)is_archive_file(inputs[i]);
        if (!is_lib[i]) {
            if (!load_obj_file(inputs[i])) return 1;
        }
    }

    /* Strip unreferenced user functions BEFORE pulling library archives */
    gc_code_sections();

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
    return 0;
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
