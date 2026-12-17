/*
 * czprl_main.c - CP/M 3 PRL / OVL Plugin Packager (SEZPRL / SEZPRL.COM)
 * Packages 0100H and 0200H flat Z80 binaries into SE.COM ABI v1.1.7
 * .PRL / .OVL binaries with 256-byte header and relocation bitmap.
 * Dual-target: Linux host (sezprl) and native CP/M-80 (SEZPRL.COM).
 */

#define CZ_NO_OBJ_TYPES
#include "cz80_obj.h"
#include "cz80_ver.h"

#define PRL_MAX_SLOT    32768U
#define PRL_BM_MAX      4096U
#define PRL_ABI_DEF     0x0117U

#define CAP_TPA_EXEC    0x0001U
#define CAP_FAR_EXEC    0x0002U
#define CAP_DOC_MUTATE  0x0004U
#define CAP_MODAL_UI    0x0008U
#define CAP_HAS_ABOUT   0x0010U
#define CAP_HAS_CONFIG  0x0020U
#define CAP_SIZE_MASK   0x00C0U
#define CAP_SIZE_4K     0x0000U
#define CAP_SIZE_8K     0x0040U
#define CAP_SIZE_16K    0x0080U
#define CAP_SIZE_32K    0x00C0U
#define CAP_HAS_VFS     0x0100U

static unsigned char s_hdr[256];
static unsigned char s_bm[PRL_BM_MAX];
static unsigned char s_b1[128];
static unsigned char s_b2[128];
static CzFile        s_f1;
static CzFile        s_f2;
static CzFile        s_fo;
static CzFile        s_fc;
static char          s_line[96];

static char          s_name[16];
static char          s_out[64];
static char          s_ver_str[16];
static char          s_date_str[16];
static char          s_sha_str[12];
static unsigned char s_has_ver;
static unsigned char s_vmaj, s_vmin, s_vpat;
static unsigned int  s_caps;
static unsigned int  s_bss;
static unsigned int  s_load_addr;
static unsigned int  s_abi;
static unsigned char s_is_ovl;
static unsigned char s_has_caps;
static unsigned char s_size_cls; /* 0=4k, 1=8k, 2=16k, 3=32k */
static unsigned char s_tpa_flag; /* 0=unset, 1=set */

static void wr_u16(unsigned char *p, unsigned int v)
{
    p[0] = (unsigned char)(v & 0xFFU);
    p[1] = (unsigned char)((v >> 8) & 0xFFU);
}

static unsigned int parse_u16(const char *s, int is_hex)
{
    unsigned int v = 0;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
        is_hex = 1;
        s += 2;
    } else if (s[0] == '$') {
        is_hex = 1;
        s++;
    }
    while (*s) {
        char c = cz_b_toupper(*s++);
        if (c == 'H' && !*s) break;
        if (is_hex) {
            if (c >= '0' && c <= '9') v = (v << 4) | (unsigned int)(c - '0');
            else if (c >= 'A' && c <= 'F') {
                v = (v << 4) | (unsigned int)(c - 'A' + 10);
            } else break;
        } else {
            if (c >= '0' && c <= '9') v = v * 10U + (unsigned int)(c - '0');
            else break;
        }
    }
    return v;
}

static int parse_ver(const char *s, unsigned char *maj,
                     unsigned char *mn, unsigned char *pat)
{
    unsigned int vals[3];
    int k = 0;
    vals[0] = vals[1] = vals[2] = 0;
    while (*s && k < 3) {
        if (*s == '.') {
            k++;
            s++;
        } else if (*s >= '0' && *s <= '9') {
            vals[k] = vals[k] * 10U + (unsigned int)(*s++ - '0');
        } else {
            return 0;
        }
    }
    if (k != 2) return 0;
    *maj = (unsigned char)(vals[0] & 0xFFU);
    *mn  = (unsigned char)(vals[1] & 0xFFU);
    *pat = (unsigned char)(vals[2] & 0xFFU);
    return 1;
}

static int next_tok(const char **pp, char *dst, unsigned int maxn)
{
    const char *p = *pp;
    unsigned int n = 0;
    while (*p == ' ' || *p == '\t') p++;
    if (!*p || *p == ';' || *p == '#') {
        *pp = p;
        dst[0] = 0;
        return 0;
    }
    while (*p && *p != ' ' && *p != '\t' && *p != '\r' && *p != '\n') {
        if (n + 1 < maxn) dst[n++] = *p;
        p++;
    }
    dst[n] = 0;
    *pp = p;
    return 1;
}

static int read_cfg_line(CzFile *f, char *buf, unsigned int maxn)
{
    unsigned int n = 0;
    int c;
    for (;;) {
        c = czf_getc(f);
        if (c < 0 || c == 0x1A) {
            buf[n] = 0;
            return n > 0;
        }
        if (c == '\r') continue;
        if (c == '\n') {
            buf[n] = 0;
            return 1;
        }
        if (n + 1 < maxn) buf[n++] = (char)c;
    }
}

static int load_plg_cfg(const char *cfg_p, const char *want)
{
    char t0[20], t1[24], t2[12], t3[12];
    int found = 0;
    if (!czf_open_r(&s_fc, cfg_p)) {
        cz_con_puts("SEZPRL: cannot open cfg: ");
        cz_con_puts(cfg_p);
        cz_con_putc('\n');
        return 0;
    }
    while (read_cfg_line(&s_fc, s_line, sizeof(s_line))) {
        const char *p = s_line;
        if (!next_tok(&p, t0, sizeof(t0))) continue;
        if (cz_b_stricmp(t0, want) != 0) continue;
        if (!next_tok(&p, t1, sizeof(t1)) ||
            !next_tok(&p, t2, sizeof(t2)) ||
            !next_tok(&p, t3, sizeof(t3))) continue;
        cz_b_strcpy(s_name, t0, sizeof(s_name));
        if (!s_out[0]) cz_b_strcpy(s_out, t1, sizeof(s_out));
        if (!s_has_caps) {
            s_caps = parse_u16(t2, 1);
            s_has_caps = 1;
        }
        if (s_bss == 0) s_bss = parse_u16(t3, 0);
        found = 1;
        break;
    }
    czf_close(&s_fc, 0);
    if (!found) {
        cz_con_puts("SEZPRL: plugin not in cfg: ");
        cz_con_puts(want);
        cz_con_putc('\n');
    }
    return found;
}

static void load_plg_ver(const char *vf_p, const char *want)
{
    char t0[20], t1[16], t2[16], t3[12];
    char def_v[16], def_d[16], def_s[12];
    int has_def = 0;

    def_v[0] = def_d[0] = def_s[0] = 0;
    if (!czf_open_r(&s_fc, vf_p)) return;
    while (read_cfg_line(&s_fc, s_line, sizeof(s_line))) {
        const char *p = s_line;
        if (!next_tok(&p, t0, sizeof(t0))) continue;
        if (!next_tok(&p, t1, sizeof(t1))) continue;
        next_tok(&p, t2, sizeof(t2));
        next_tok(&p, t3, sizeof(t3));
        if (t0[0] == '*' && t0[1] == 0) {
            cz_b_strcpy(def_v, t1, sizeof(def_v));
            cz_b_strcpy(def_d, t2, sizeof(def_d));
            cz_b_strcpy(def_s, t3, sizeof(def_s));
            has_def = 1;
            continue;
        }
        if (cz_b_stricmp(t0, want) == 0) {
            if (parse_ver(t1, &s_vmaj, &s_vmin, &s_vpat)) {
                s_has_ver = 1;
                if (!s_date_str[0] && t2[0] && t2[0] != '-') {
                    cz_b_strcpy(s_date_str, t2, sizeof(s_date_str));
                }
                if (!s_sha_str[0] && t3[0] && t3[0] != '-') {
                    cz_b_strcpy(s_sha_str, t3, sizeof(s_sha_str));
                }
            }
            czf_close(&s_fc, 0);
            return;
        }
    }
    czf_close(&s_fc, 0);
    if (!s_has_ver && has_def && parse_ver(def_v, &s_vmaj, &s_vmin, &s_vpat)) {
        s_has_ver = 1;
        if (!s_date_str[0] && def_d[0] && def_d[0] != '-') {
            cz_b_strcpy(s_date_str, def_d, sizeof(s_date_str));
        }
        if (!s_sha_str[0] && def_s[0] && def_s[0] != '-') {
            cz_b_strcpy(s_sha_str, def_s, sizeof(s_sha_str));
        }
    }
}

/* Open input binary, detecting 8-byte ZPRL exact-length prefix if present */
static int open_bin_len(CzFile *f, const char *path,
                        unsigned int *out_len, int *out_zprl)
{
    unsigned char h[8];
    unsigned int n = 0;
    int c;

    *out_zprl = 0;
    if (!czf_open_r(f, path)) {
        cz_con_puts("SEZPRL: cannot open: ");
        cz_con_puts(path);
        cz_con_putc('\n');
        return 0;
    }
    while (n < 8) {
        c = czf_getc(f);
        if (c < 0) break;
        h[n++] = (unsigned char)c;
    }
    if (n == 8 && h[0] == 'Z' && h[1] == 'P' && h[2] == 'R' && h[3] == 'L' &&
        (unsigned char)(~h[4]) == h[6] && (unsigned char)(~h[5]) == h[7]) {
        *out_len = (unsigned int)h[4] | ((unsigned int)h[5] << 8);
        *out_zprl = 1;
        return 1;
    }
    /* Raw binary: count remaining bytes, then reopen at offset 0 */
    while (czf_getc(f) >= 0) {
        if (n < 0xFFFFU) n++;
    }
    czf_close(f, 0);
    *out_len = n;
    return czf_open_r(f, path);
}

static unsigned int slot_max_bytes(unsigned char cls)
{
    if (cls == 0) return 4096U;
    if (cls == 1) return 8192U;
    if (cls == 2) return 16384U;
    return 32768U;
}

static int run_sezprl(int argc, char **argv)
{
    const char *cfg_p = 0, *vf_p = 0;
    const char *in1 = 0, *in2 = 0;
    int i, z1 = 0, z2 = 0;
    unsigned int len1 = 0, len2 = 0, max_slot, bm_sz, pos, relocs = 0;
    unsigned char sz_bits;

    s_name[0] = s_out[0] = s_ver_str[0] = s_date_str[0] = s_sha_str[0] = 0;
    s_has_ver = 0; s_vmaj = 0; s_vmin = 0; s_vpat = 0;
    s_caps = 0; s_bss = 0; s_load_addr = 0; s_abi = PRL_ABI_DEF;
    s_is_ovl = 0; s_has_caps = 0; s_size_cls = 0; s_tpa_flag = 0;

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-V") == 0 ||
                cz_b_stricmp(a, "--VERSION") == 0) {
#ifdef __CPM__
                cz_con_puts("SEZPRL.COM ");
#else
                cz_con_puts("sezprl ");
#endif
                cz_con_puts(SECZ80_VER_STR);
                cz_con_putc('\n');
                return 0;
            }
            if (cz_b_stricmp(a, "-C") == 0 && i + 1 < argc) {
                cfg_p = argv[++i];
            } else if (cz_b_stricmp(a, "-VF") == 0 && i + 1 < argc) {
                vf_p = argv[++i];
            } else if (cz_b_stricmp(a, "-N") == 0 && i + 1 < argc) {
                cz_b_strcpy(s_name, argv[++i], sizeof(s_name));
            } else if (cz_b_stricmp(a, "-O") == 0 && i + 1 < argc) {
                cz_b_strcpy(s_out, argv[++i], sizeof(s_out));
            } else if (cz_b_stricmp(a, "-CAPS") == 0 && i + 1 < argc) {
                s_caps = parse_u16(argv[++i], 1);
                s_has_caps = 1;
            } else if (cz_b_stricmp(a, "-BSS") == 0 && i + 1 < argc) {
                s_bss = parse_u16(argv[++i], 0);
            } else if (cz_b_stricmp(a, "-LOAD") == 0 && i + 1 < argc) {
                s_load_addr = parse_u16(argv[++i], 1);
            } else if (cz_b_stricmp(a, "-ABI") == 0 && i + 1 < argc) {
                s_abi = parse_u16(argv[++i], 1);
            } else if (cz_b_stricmp(a, "-S") == 0 && i + 1 < argc) {
                const char *sz = argv[++i];
                if (cz_b_stricmp(sz, "8K") == 0) s_size_cls = 1;
                else if (cz_b_stricmp(sz, "16K") == 0) s_size_cls = 2;
                else if (cz_b_stricmp(sz, "32K") == 0) s_size_cls = 3;
                else s_size_cls = 0;
            } else if (cz_b_stricmp(a, "-OVL") == 0) s_is_ovl = 1;
            else if (cz_b_stricmp(a, "-TPA") == 0) {
                s_caps |= CAP_TPA_EXEC;
                s_tpa_flag = 1;
            } else if (cz_b_stricmp(a, "-FAR") == 0) s_caps |= CAP_FAR_EXEC;
            else if (cz_b_stricmp(a, "-MUT") == 0) s_caps |= CAP_DOC_MUTATE;
            else if (cz_b_stricmp(a, "-MOD") == 0) s_caps |= CAP_MODAL_UI;
            else if (cz_b_stricmp(a, "-ABT") == 0) s_caps |= CAP_HAS_ABOUT;
            else if (cz_b_stricmp(a, "-CFG") == 0) s_caps |= CAP_HAS_CONFIG;
            else if (cz_b_stricmp(a, "-VFS") == 0) s_caps |= CAP_HAS_VFS;
            else if (cz_b_stricmp(a, "-VER") == 0 && i + 1 < argc) {
                cz_b_strcpy(s_ver_str, argv[++i], sizeof(s_ver_str));
            } else if (cz_b_stricmp(a, "-DATE") == 0 && i + 1 < argc) {
                cz_b_strcpy(s_date_str, argv[++i], sizeof(s_date_str));
            } else if (cz_b_stricmp(a, "-SHA") == 0 && i + 1 < argc) {
                cz_b_strcpy(s_sha_str, argv[++i], sizeof(s_sha_str));
            }
        } else if (cfg_p && !s_name[0]) {
            cz_b_strcpy(s_name, a, sizeof(s_name));
        } else if (!in1) {
            in1 = a;
        } else if (!in2) {
            in2 = a;
        }
    }

    if (!in1 || (!cfg_p && (!s_name[0] || !s_out[0]))) {
        cz_con_puts("Usage: SEZPRL -C PLGCFG.CFG NAME B100.BIN B200.BIN\n");
        cz_con_puts("   or: SEZPRL -N NAME -O OUT.PRL [flags] B100 [B200]\n");
        return 1;
    }

    if (cfg_p) {
        if (!load_plg_cfg(cfg_p, s_name)) return 1;
    }

    if (s_ver_str[0]) {
        if (!parse_ver(s_ver_str, &s_vmaj, &s_vmin, &s_vpat)) {
            cz_con_puts("SEZPRL: bad -VER\n");
            return 1;
        }
        s_has_ver = 1;
    } else {
        load_plg_ver(vf_p ? vf_p : "PLGVER.CFG", s_name);
        if (!s_has_ver && !vf_p) load_plg_ver("PLGDEF.CFG", s_name);
    }

    if (s_has_caps) {
        sz_bits = (unsigned char)((s_caps & CAP_SIZE_MASK) >> 6);
        s_size_cls = sz_bits;
    } else {
        if (s_size_cls == 0 && !s_tpa_flag) s_caps |= CAP_TPA_EXEC;
        if (s_size_cls >= 2) s_caps |= CAP_FAR_EXEC;
        if (s_size_cls == 1 && !(s_caps & (CAP_TPA_EXEC | CAP_FAR_EXEC))) {
            s_caps |= CAP_FAR_EXEC;
        }
        s_caps = (s_caps & ~CAP_SIZE_MASK) |
                 ((unsigned int)s_size_cls << 6);
    }

    if (!open_bin_len(&s_f1, in1, &len1, &z1)) return 1;
    if (in2) {
        if (!open_bin_len(&s_f2, in2, &len2, &z2)) {
            czf_close(&s_f1, 0);
            return 1;
        }
        if (len1 != len2) {
            cz_con_puts("SEZPRL: image lengths differ\n");
            czf_close(&s_f1, 0);
            czf_close(&s_f2, 0);
            return 1;
        }
    }

    max_slot = slot_max_bytes(s_size_cls);
    if (len1 == 0 || len1 > max_slot) {
        cz_con_puts("SEZPRL: code size exceeds slot limit\n");
        czf_close(&s_f1, 0);
        if (in2) czf_close(&s_f2, 0);
        return 1;
    }

    bm_sz = s_is_ovl ? 0U : (unsigned int)((len1 + 7U) >> 3);
    for (i = 0; i < 256; i++) s_hdr[i] = 0;
    for (pos = 0; pos < bm_sz; pos++) s_bm[pos] = 0;

    wr_u16(s_hdr + 0x01, len1);
    wr_u16(s_hdr + 0x04, s_bss);
    wr_u16(s_hdr + 0x07, s_is_ovl ? s_load_addr : 0U);
    for (i = 0; i < 11 && s_name[i]; i++) {
        s_hdr[0x0C + i] = (unsigned char)cz_b_toupper(s_name[i]);
    }
    wr_u16(s_hdr + 0x1C, s_caps);
    wr_u16(s_hdr + 0x1E, s_abi);
    if (s_has_ver) {
        s_hdr[0x20] = s_vmaj;
        s_hdr[0x21] = s_vmin;
        s_hdr[0x22] = s_vpat;
        s_hdr[0x23] = 0x01;
        for (i = 0; i < 11 && s_date_str[i]; i++) {
            s_hdr[0x24 + i] = (unsigned char)s_date_str[i];
        }
        for (i = 0; i < 7 && s_sha_str[i]; i++) {
            s_hdr[0x30 + i] = (unsigned char)s_sha_str[i];
        }
    }

    if (!czf_open_w(&s_fo, s_out)) {
        cz_con_puts("SEZPRL: cannot create output\n");
        czf_close(&s_f1, 0);
        if (in2) czf_close(&s_f2, 0);
        return 1;
    }
    if (!czf_write(&s_fo, s_hdr, 256)) goto wr_err;

    pos = 0;
    while (pos < len1) {
        unsigned int chunk = len1 - pos;
        unsigned int k;
        if (chunk > sizeof(s_b1)) chunk = sizeof(s_b1);
        if (!czf_read(&s_f1, s_b1, chunk)) goto rd_err;
        if (in2 && !czf_read(&s_f2, s_b2, chunk)) goto rd_err;
        if (!czf_write(&s_fo, s_b1, chunk)) goto wr_err;
        if (in2 && !s_is_ovl) {
            for (k = 0; k < chunk; k++) {
                unsigned char diff =
                    (unsigned char)((s_b2[k] - s_b1[k]) & 0xFFU);
                if (diff == 1) {
                    unsigned int p = pos + k;
                    s_bm[p >> 3] |= (unsigned char)(0x80U >> (p & 7));
                    relocs++;
                }
            }
        }
        pos += chunk;
    }

    if (bm_sz > 0 && !czf_write(&s_fo, s_bm, bm_sz)) goto wr_err;
    czf_close(&s_f1, 0);
    if (in2) czf_close(&s_f2, 0);
    if (!czf_close(&s_fo, 0)) {
        cz_con_puts("SEZPRL: write error (disk full?)\n");
        return 1;
    }

    cz_con_puts("SEZPRL: OK -> ");
    cz_con_puts(s_out);
    cz_con_puts(" (");
    cz_con_udec(len1);
    cz_con_puts(" B, R:");
    cz_con_udec(relocs);
    cz_con_puts(")\n");
    return 0;

rd_err:
    cz_con_puts("SEZPRL: read error\n");
    czf_close(&s_f1, 0);
    if (in2) czf_close(&s_f2, 0);
    czf_close(&s_fo, 0);
    return 1;

wr_err:
    cz_con_puts("SEZPRL: write error (disk full?)\n");
    czf_close(&s_f1, 0);
    if (in2) czf_close(&s_f2, 0);
    czf_close(&s_fo, 0);
    return 1;
}

#ifdef __CPM__

static char  s_cmd_buf[130];
static char *s_av[20];

int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd_buf, s_av, 20);
    int rc = run_sezprl(ac, s_av);
    if (rc != 0) czf_erase("A:$$$.SUB");
    return rc;
}

#else

int main(int argc, char **argv)
{
    return run_sezprl(argc - 1, argv + 1);
}

#endif
