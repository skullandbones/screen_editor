/*
 * czar_main.c - SEZAR Library Archiver for CZ01 Object Modules
 * Usage: SEZAR r LIB.LIB m1.obj m2.obj ...
 *        SEZAR t LIB.LIB
 *        SEZAR x LIB.LIB
 * Dual-target: Linux host (sezar) and native CP/M-80 (SEZAR.COM).
 */

#include "cz80_obj.h"
#include "cz80_ver.h"

#ifdef __CPM__
#define AR_BUF_SZ  512
#else
#define AR_BUF_SZ  4096
#endif

static unsigned char s_buf[AR_BUF_SZ];

static unsigned int rd_u16(const unsigned char *p)
{
    return (unsigned int)p[0] | ((unsigned int)p[1] << 8);
}

static int skip_bytes(CzFile *in, unsigned int n)
{
    while (n > 0) {
        unsigned int chunk = (n > AR_BUF_SZ) ? AR_BUF_SZ : n;
        if (!czf_read(in, s_buf, chunk)) return 0;
        n -= chunk;
    }
    return 1;
}

static unsigned int read_obj_exact_size(const char *path, CzObjHdr *oh)
{
    CzFile f;
    unsigned char h[CZ_OBJ_HDR_SZ];
    unsigned long sz;

    if (!czf_open_r(&f, path)) return 0;
    if (!czf_read(&f, h, CZ_OBJ_HDR_SZ)) {
        czf_close(&f, 0);
        return 0;
    }
    if (h[0] != CZ_OBJ_MAGIC0 || h[1] != CZ_OBJ_MAGIC1 ||
        h[2] != CZ_OBJ_MAGIC2 || h[3] != CZ_OBJ_MAGIC3) {
        czf_close(&f, 0);
        return 0;
    }
    oh->flags   = rd_u16(h + 4);
    oh->code_sz = rd_u16(h + 6);
    oh->data_sz = rd_u16(h + 8);
    oh->bss_sz  = rd_u16(h + 10);
    oh->sym_cnt = rd_u16(h + 12);
    oh->rel_cnt = rd_u16(h + 14);
    sz = (unsigned long)CZ_OBJ_HDR_SZ + oh->code_sz + oh->data_sz +
         (unsigned long)oh->sym_cnt * CZ_OBJ_SYM_SZ +
         (unsigned long)oh->rel_cnt * CZ_OBJ_REL_SZ;
    if (oh->flags & (CZ_FLG_GC | CZ_FLG_DBG)) {
        unsigned char nb[2];
        unsigned long skip = sz - (unsigned long)CZ_OBJ_HDR_SZ;
        if (skip > 65535UL || !skip_bytes(&f, (unsigned int)skip)) {
            czf_close(&f, 0);
            return 0;
        }
        if (oh->flags & CZ_FLG_GC) {
            unsigned int nchk;
            if (!czf_read(&f, nb, 2)) { czf_close(&f, 0); return 0; }
            nchk = rd_u16(nb);
            sz += 2UL + (unsigned long)nchk * 2UL;
            if ((oh->flags & CZ_FLG_DBG) && !skip_bytes(&f, nchk * 2)) {
                czf_close(&f, 0);
                return 0;
            }
        }
        if (oh->flags & CZ_FLG_DBG) {
            unsigned int dlen;
            if (!czf_read(&f, nb, 2)) { czf_close(&f, 0); return 0; }
            dlen = rd_u16(nb);
            sz += 2UL + (unsigned long)dlen;
        }
    }
    czf_close(&f, 0);
    if (sz > 65535UL) return 0;
    return (unsigned int)sz;
}

static int copy_bytes(CzFile *in, CzFile *out, unsigned int n)
{
    while (n > 0) {
        unsigned int chunk = (n > AR_BUF_SZ) ? AR_BUF_SZ : n;
        if (!czf_read(in, s_buf, chunk)) return 0;
        if (!czf_write(out, s_buf, chunk)) return 0;
        n -= chunk;
    }
    return 1;
}

static int cmd_create(const char *lib_path, int nmods, char **mods)
{
    CzFile out, in;
    int i;

    if (nmods <= 0) {
        cz_con_puts("SEZAR: no input modules\n");
        return 1;
    }
    if (!czf_open_w(&out, lib_path)) {
        cz_con_puts("SEZAR: cannot create archive\n");
        return 1;
    }
    czf_putc(&out, CZ_AR_MAGIC0);
    czf_putc(&out, CZ_AR_MAGIC1);
    czf_putc(&out, CZ_AR_MAGIC2);
    czf_putc(&out, CZ_AR_MAGIC3);
    czf_write_u16(&out, (unsigned int)nmods);
    czf_write_u16(&out, 0);

    for (i = 0; i < nmods; i++) {
        CzObjHdr oh;
        unsigned int sz = read_obj_exact_size(mods[i], &oh);
        char bname[16];
        unsigned char nb[16];
        unsigned int j;

        if (sz == 0) {
            cz_con_puts("SEZAR: invalid CZ01 object: ");
            cz_con_puts(mods[i]);
            cz_con_putc('\n');
            czf_close(&out, 0);
            return 1;
        }
        cz_b_basename(mods[i], bname, sizeof(bname));
        for (j = 0; j < 16; j++) nb[j] = 0;
        for (j = 0; j < 15 && bname[j]; j++) {
            nb[j] = (unsigned char)cz_b_toupper(bname[j]);
        }
        czf_write(&out, nb, 16);
        czf_write_u16(&out, sz);
        if (!czf_open_r(&in, mods[i])) {
            czf_close(&out, 0);
            return 1;
        }
        if (!copy_bytes(&in, &out, sz)) {
            czf_close(&in, 0);
            czf_close(&out, 0);
            return 1;
        }
        czf_close(&in, 0);
    }

    if (!czf_close(&out, 0)) {
        cz_con_puts("SEZAR: write error (disk full?)\n");
        return 1;
    }
    cz_con_puts("SEZAR: OK -> ");
    cz_con_puts(lib_path);
    cz_con_puts(" (");
    cz_con_udec((unsigned int)nmods);
    cz_con_puts(" modules)\n");
    return 0;
}

static int cmd_list_or_extract(const char *lib_path, int do_extract)
{
    CzFile in, out;
    unsigned char hdr[CZ_AR_HDR_SZ];
    unsigned int mod_cnt, i;

    if (!czf_open_r(&in, lib_path)) {
        cz_con_puts("SEZAR: cannot open archive\n");
        return 1;
    }
    if (!czf_read(&in, hdr, CZ_AR_HDR_SZ) ||
        hdr[0] != CZ_AR_MAGIC0 || hdr[1] != CZ_AR_MAGIC1 ||
        hdr[2] != CZ_AR_MAGIC2 || hdr[3] != CZ_AR_MAGIC3) {
        cz_con_puts("SEZAR: bad archive magic\n");
        czf_close(&in, 0);
        return 1;
    }
    mod_cnt = rd_u16(hdr + 4);
    for (i = 0; i < mod_cnt; i++) {
        unsigned char mhdr[CZ_AR_MEM_SZ];
        char name[17];
        unsigned int msz, j;

        if (!czf_read(&in, mhdr, CZ_AR_MEM_SZ)) break;
        for (j = 0; j < 16; j++) name[j] = (char)mhdr[j];
        name[16] = 0;
        msz = rd_u16(mhdr + 16);

        if (do_extract) {
            if (!czf_open_w(&out, name)) {
                cz_con_puts("SEZAR: extract open failed\n");
                czf_close(&in, 0);
                return 1;
            }
            copy_bytes(&in, &out, msz);
            if (!czf_close(&out, 0)) {
                cz_con_puts("SEZAR: write error (disk full?)\n");
                czf_close(&in, 0);
                return 1;
            }
            cz_con_puts("x ");
            cz_con_puts(name);
            cz_con_putc('\n');
        } else {
            cz_con_puts(name);
            cz_con_puts("  ");
            cz_con_udec(msz);
            cz_con_puts(" B\n");
            skip_bytes(&in, msz);
        }
    }
    czf_close(&in, 0);
    return 0;
}

static int run_czar(int argc, char **argv)
{
    char op;
    if (argc >= 1 && (cz_b_stricmp(argv[0], "-v") == 0 ||
                      cz_b_stricmp(argv[0], "--version") == 0)) {
#ifdef __CPM__
        cz_con_puts("SEZAR.COM ");
#else
        cz_con_puts("sezar ");
#endif
        cz_con_puts(SECZ80_VER_STR);
        cz_con_putc('\n');
        return 0;
    }
    if (argc < 2) {
        cz_con_puts("Usage: SEZAR r|t|x LIB.LIB [MOD1.OBJ ...]\n");
        return 1;
    }
    op = cz_b_toupper(argv[0][0]);
    if (op == 'R' || op == 'C') {
        return cmd_create(argv[1], argc - 2, argv + 2);
    }
    if (op == 'T') return cmd_list_or_extract(argv[1], 0);
    if (op == 'X') return cmd_list_or_extract(argv[1], 1);
    cz_con_puts("SEZAR: unknown command\n");
    return 1;
}

#ifdef __CPM__
static char s_cmd[130];
static char *s_av[20];
int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd, s_av, 20);
    return run_czar(ac, s_av);
}
#else
int main(int argc, char **argv)
{
    return run_czar(argc - 1, argv + 1);
}
#endif
