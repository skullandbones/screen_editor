/*
 * cz80_drv.c - Multi-Pass Compiler Driver (sezcc host / SECZ80.COM CP/M)
 * Pipeline: [SEZCPP] -> SEZP1 -> SEZCG -> [SEZOPT] -> SEZAS -> SEZLD
 * On CP/M-80, writes A:$$$.SUB in CCP reverse-record format and chains via
 * warm boot (with optional -T DRV: RomWBW RAM-disk temp routing).
 */

#include "cz80_obj.h"
#include "cz80_ver.h"

#ifdef __CPM__
#include <cpm.h>
#define DRV_MAX_IN   8
#define DRV_MAX_DEFS 6
#define DRV_MAX_CMDS 64
#define DRV_CMD_LEN  120
#else
#include <stdlib.h>
#define DRV_MAX_IN   32
#define DRV_MAX_DEFS 16
#define DRV_CMD_LEN  640
#endif

static int has_ext(const char *p, const char *ext)
{
    unsigned int lp = cz_b_strlen(p);
    unsigned int le = cz_b_strlen(ext);
    if (lp < le) return 0;
    return cz_b_stricmp(p + lp - le, ext) == 0;
}

static void swap_ext(const char *in_p, const char *new_ext,
                     char *out_p, unsigned int maxn)
{
    unsigned int i = 0, dot = 0;
    unsigned char has_dot = 0;
    while (in_p[i] && i + 6 < maxn) {
        out_p[i] = in_p[i];
        if (in_p[i] == '.') { dot = i; has_dot = 1; }
        else if (in_p[i] == '/' || in_p[i] == '\\' || in_p[i] == ':') {
            has_dot = 0;
        }
        i++;
    }
    if (has_dot) i = dot;
    cz_b_strcpy(out_p + i, new_ext, maxn - i);
}

static void cat_str(char *dst, const char *src, unsigned int maxn)
{
    unsigned int n = cz_b_strlen(dst);
    cz_b_strcpy(dst + n, src, maxn - n);
}

#ifdef __CPM__

static char s_cmds[DRV_MAX_CMDS][DRV_CMD_LEN];
static unsigned int s_ncmds = 0;
static char s_cmd_buf[130];
static char *s_av[20];

static void push_cmd(const char *cmd)
{
    if (s_ncmds < DRV_MAX_CMDS) {
        cz_b_strcpy(s_cmds[s_ncmds++], cmd, DRV_CMD_LEN);
    }
}

static void push_era(const char *path)
{
    char ecmd[40];
    ecmd[0] = 0;
    cat_str(ecmd, "ERA ", sizeof(ecmd));
    cat_str(ecmd, path, sizeof(ecmd));
    push_cmd(ecmd);
}

static void make_tmp_path(const char *tmp_drv, const char *src,
                          const char *ext, char *out, unsigned int maxn)
{
    char base[24], sw[24];
    cz_b_basename(src, base, sizeof(base));
    out[0] = 0;
    if (tmp_drv && tmp_drv[0]) {
        cat_str(out, tmp_drv, maxn);
        if (out[cz_b_strlen(out) - 1] != ':') cat_str(out, ":", maxn);
    }
    swap_ext(base, ext, sw, sizeof(sw));
    cat_str(out, sw, maxn);
}

static int write_submit_file(void)
{
    CzFile f;
    unsigned int i;

    if (!czf_open_w(&f, "A:$$$.SUB")) {
        cz_con_puts("SECZ80: cannot create A:$$$.SUB\n");
        return 0;
    }
    for (i = s_ncmds; i > 0; i--) {
        unsigned char rec[128];
        const char *c = s_cmds[i - 1];
        unsigned int len = cz_b_strlen(c);
        unsigned int j;
        if (len > 125) len = 125;
        for (j = 0; j < 128; j++) rec[j] = 0;
        rec[0] = (unsigned char)len;
        for (j = 0; j < len; j++) {
            rec[1 + j] = (unsigned char)cz_b_toupper(c[j]);
        }
        czf_write(&f, rec, 128);
    }
    if (!czf_close(&f, 0)) {
        cz_con_puts("SECZ80: write error on A:$$$.SUB\n");
        czf_erase("A:$$$.SUB");
        return 0;
    }
    return 1;
}

int main(void)
{
    int ac = cz_cpm_cmdline(s_cmd_buf, s_av, 20);
    const char *inputs[DRV_MAX_IN];
    const char *defs[DRV_MAX_DEFS];
    char objs[DRV_MAX_IN][28];
    const char *out_p = 0, *tmp_drv = 0, *inc_drv = 0, *diag_p = 0;
    const char *mem_pol = 0, *mem_bnks = 0;
    int n_in = 0, n_def = 0, n_obj = 0, i, d;
    int opt_lvl = 1, z180 = 0, only_c = 0, only_s = 0, only_e = 0;
    int use_cpp = 0, use_flt = 0, emit_prl = 0, emit_map = 0, dry_run = 0;
    int keep_tmp = 0, imp_mode = 1, mem_map = 0;
    int warn_all = 0, werror = 0, syntax_only = 0;
    char auto_out[32];

    for (i = 0; i < ac; i++) {
        const char *a = s_av[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-V") == 0 ||
                cz_b_stricmp(a, "--VERSION") == 0) {
                cz_con_puts("SECZ80.COM ");
                cz_con_puts(SECZ80_VER_STR);
                cz_con_putc('\n');
                return 0;
            }
            if (cz_b_stricmp(a, "-O0") == 0) opt_lvl = 0;
            else if (cz_b_stricmp(a, "-O1") == 0 ||
                     cz_b_stricmp(a, "-Os") == 0) opt_lvl = 1;
            else if (cz_b_stricmp(a, "-O2") == 0) opt_lvl = 2;
            else if (cz_b_stricmp(a, "-MZ180") == 0 ||
                     cz_b_stricmp(a, "-Z180") == 0) z180 = 1;
            else if (cz_b_stricmp(a, "-C") == 0) only_c = 1;
            else if (cz_b_stricmp(a, "-S") == 0) only_s = 1;
            else if (cz_b_stricmp(a, "-E") == 0) { only_e = 1; use_cpp = 1; }
            else if (cz_b_stricmp(a, "-CPP") == 0) use_cpp = 1;
            else if (cz_b_stricmp(a, "-LFLOAT") == 0) use_flt = 1;
            else if (cz_b_stricmp(a, "-PRL") == 0) emit_prl = 1;
            else if (cz_b_stricmp(a, "-MPRL") == 0) emit_prl = 2;
            else if (cz_b_stricmp(a, "-MOVL") == 0) emit_prl = 3;
            else if (cz_b_stricmp(a, "-M") == 0) emit_map |= 1;
            else if (cz_b_stricmp(a, "-G") == 0) emit_map |= 2;
            else if (cz_b_stricmp(a, "-K") == 0) keep_tmp = 1;
            else if (cz_b_stricmp(a, "-N") == 0) dry_run = 1;
            else if (cz_b_stricmp(a, "-MAUTO") == 0) mem_pol = "-MAUTO ";
            else if (cz_b_stricmp(a, "-MFAR") == 0) mem_pol = "-MFAR ";
            else if (cz_b_stricmp(a, "-MTPA") == 0) mem_pol = "-MTPA ";
            else if (cz_b_stricmp(a, "-MMAP") == 0) mem_map = 1;
            else if (cz_b_stricmp(a, "-MBANKS") == 0 && i + 1 < ac) {
                mem_bnks = s_av[++i];
            }
            else if (cz_b_stricmp(a, "-STD=C99") == 0 ||
                     cz_b_stricmp(a, "-C99") == 0 ||
                     cz_b_stricmp(a, "-WERROR=IMPLICIT") == 0 ||
                     cz_b_stricmp(a, "-WERR") == 0) imp_mode = 2;
            else if (cz_b_stricmp(a, "-WIMPLICIT") == 0 ||
                     cz_b_stricmp(a, "-WIMP") == 0) imp_mode = 1;
            else if (cz_b_stricmp(a, "-WNO-IMPLICIT") == 0 ||
                     cz_b_stricmp(a, "-WNOIMP") == 0) imp_mode = 0;
            else if (cz_b_stricmp(a, "-WALL") == 0) warn_all = 1;
            else if (cz_b_stricmp(a, "-WERROR") == 0) werror = 1;
            else if (cz_b_stricmp(a, "-FSYNTAX-ONLY") == 0 ||
                     cz_b_stricmp(a, "-SYNTAX") == 0) syntax_only = 1;
            else if (cz_b_stricmp(a, "-FDIAG") == 0 && i + 1 < ac) {
                diag_p = s_av[++i];
            } else if (cz_b_stricmp(a, "-O") == 0 && i + 1 < ac) {
                out_p = s_av[++i];
            } else if (cz_b_stricmp(a, "-T") == 0 && i + 1 < ac) {
                tmp_drv = s_av[++i];
            } else if (cz_b_stricmp(a, "-I") == 0 && i + 1 < ac) {
                inc_drv = s_av[++i];
            } else if (cz_b_stricmp(a, "-D") == 0 && i + 1 < ac) {
                use_cpp = 1;
                if (n_def < DRV_MAX_DEFS) defs[n_def++] = s_av[++i];
            } else if ((a[1] == 'D' || a[1] == 'd') && a[2]) {
                use_cpp = 1;
                if (n_def < DRV_MAX_DEFS) defs[n_def++] = a + 2;
            }
        } else if (n_in < DRV_MAX_IN) {
            inputs[n_in++] = a;
        }
    }
    if (mem_map && n_in == 0) {
        char cmd[DRV_CMD_LEN];
        s_ncmds = 0;
        cmd[0] = 0;
        cat_str(cmd, "SEZAS -MMAP", sizeof(cmd));
        if (mem_pol) {
            cat_str(cmd, " ", sizeof(cmd));
            cat_str(cmd, mem_pol, sizeof(cmd));
        }
        if (mem_bnks) {
            cat_str(cmd, " -MBANKS ", sizeof(cmd));
            cat_str(cmd, mem_bnks, sizeof(cmd));
        }
        push_cmd(cmd);
        if (dry_run) return 0;
        if (!write_submit_file()) return 1;
        bdos(0, 0);
        return 0;
    }
    if (n_in == 0) {
        cz_con_puts("Usage: SECZ80 [-O0|-O1] [-CPP] [-D S=V] [-LFLOAT] "
                    "[-MAUTO|-MFAR|-MTPA|-MMAP] [-T DRV:] [-O OUT] F1.C\n");
        return 1;
    }
    if (!out_p) {
        swap_ext(inputs[0],
                 emit_prl == 3 ? ".OVL" : (emit_prl ? ".PRL" : ".COM"),
                 auto_out, sizeof(auto_out));
        out_p = auto_out;
    }

    s_ncmds = 0;
    for (i = 0; i < n_in; i++) {
        if (has_ext(inputs[i], ".C")) {
            char si[32], sir[32], s0[32], s1[32], obj[28], cmd[DRV_CMD_LEN];
            const char *cc_in = inputs[i];

            if (use_cpp) {
                if (only_e) swap_ext(inputs[i], ".I", si, sizeof(si));
                else make_tmp_path(tmp_drv, inputs[i], ".I", si, sizeof(si));
                cmd[0] = 0;
                cat_str(cmd, "SEZCPP ", sizeof(cmd));
                if (z180) cat_str(cmd, "-Z180 ", sizeof(cmd));
                if (inc_drv) {
                    cat_str(cmd, "-I ", sizeof(cmd));
                    cat_str(cmd, inc_drv, sizeof(cmd));
                    cat_str(cmd, " ", sizeof(cmd));
                }
                for (d = 0; d < n_def; d++) {
                    cat_str(cmd, "-D ", sizeof(cmd));
                    cat_str(cmd, defs[d], sizeof(cmd));
                    cat_str(cmd, " ", sizeof(cmd));
                }
                cat_str(cmd, inputs[i], sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
                cat_str(cmd, si, sizeof(cmd));
                push_cmd(cmd);
                cc_in = si;
                if (only_e) continue;
            }

            make_tmp_path(tmp_drv, inputs[i], ".IR", sir, sizeof(sir));
            make_tmp_path(tmp_drv, inputs[i], ".S0", s0, sizeof(s0));
            if (only_s) swap_ext(inputs[i], ".ASM", s1, sizeof(s1));
            else make_tmp_path(tmp_drv, inputs[i], ".ASM", s1, sizeof(s1));
            swap_ext(inputs[i], ".OBJ", obj, sizeof(obj));

            cmd[0] = 0;
            cat_str(cmd, "SEZP1 -C ", sizeof(cmd));
            if (z180) cat_str(cmd, "-Z180 ", sizeof(cmd));
            if (imp_mode == 2) cat_str(cmd, "-C99 ", sizeof(cmd));
            else if (imp_mode == 0) cat_str(cmd, "-W0 ", sizeof(cmd));
            if (warn_all) cat_str(cmd, "-WALL ", sizeof(cmd));
            if (werror) cat_str(cmd, "-WERROR ", sizeof(cmd));
            if (emit_map & 2) cat_str(cmd, "-G ", sizeof(cmd));
            if (syntax_only) cat_str(cmd, "-FSYNTAX-ONLY ", sizeof(cmd));
            if (diag_p) {
                cat_str(cmd, "-FDIAG ", sizeof(cmd));
                cat_str(cmd, diag_p, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
            }
            if (inc_drv && !use_cpp) {
                cat_str(cmd, "-I ", sizeof(cmd));
                cat_str(cmd, inc_drv, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
            }
            cat_str(cmd, cc_in, sizeof(cmd));
            if (!syntax_only) {
                cat_str(cmd, " ", sizeof(cmd));
                cat_str(cmd, sir, sizeof(cmd));
            }
            push_cmd(cmd);
            if (use_cpp && !keep_tmp) push_era(si);
            if (syntax_only) continue;

            cmd[0] = 0;
            cat_str(cmd, "SEZCG -C ", sizeof(cmd));
            if (z180) cat_str(cmd, "-Z180 ", sizeof(cmd));
            cat_str(cmd, sir, sizeof(cmd));
            cat_str(cmd, " ", sizeof(cmd));
            cat_str(cmd, opt_lvl ? s0 : s1, sizeof(cmd));
            push_cmd(cmd);
            if (!keep_tmp) push_era(sir);

            if (opt_lvl) {
                cmd[0] = 0;
                cat_str(cmd, "SEZOPT ", sizeof(cmd));
                if (opt_lvl >= 2) cat_str(cmd, "-O2 ", sizeof(cmd));
                cat_str(cmd, s0, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
                cat_str(cmd, s1, sizeof(cmd));
                push_cmd(cmd);
                if (!keep_tmp) push_era(s0);
            }
            if (!only_s) {
                cmd[0] = 0;
                cat_str(cmd, "SEZAS ", sizeof(cmd));
                if (mem_pol) cat_str(cmd, mem_pol, sizeof(cmd));
                if (mem_bnks) {
                    cat_str(cmd, "-MBANKS ", sizeof(cmd));
                    cat_str(cmd, mem_bnks, sizeof(cmd));
                    cat_str(cmd, " ", sizeof(cmd));
                }
                cat_str(cmd, s1, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
                cat_str(cmd, obj, sizeof(cmd));
                push_cmd(cmd);
                if (!keep_tmp) push_era(s1);
                cz_b_strcpy(objs[n_obj++], obj, 28);
            }
        } else {
            cz_b_strcpy(objs[n_obj++], inputs[i], 28);
        }
    }

    if (!only_e && !only_s && !only_c && !syntax_only) {
        char cmd[DRV_CMD_LEN];
        cmd[0] = 0;
        cat_str(cmd, "SEZLD ", sizeof(cmd));
        if (emit_prl == 1) cat_str(cmd, "-PRL ", sizeof(cmd));
        else if (emit_prl == 2) cat_str(cmd, "-MPRL ", sizeof(cmd));
        else if (emit_prl == 3) cat_str(cmd, "-MOVL ", sizeof(cmd));
        if (emit_map & 1) cat_str(cmd, "-M ", sizeof(cmd));
        if (emit_map & 2) cat_str(cmd, "-G ", sizeof(cmd));
        cat_str(cmd, "-O ", sizeof(cmd));
        cat_str(cmd, out_p, sizeof(cmd));
        cat_str(cmd, emit_prl >= 2 ? " CRT0_PRL.OBJ" : " CRT0.OBJ",
                sizeof(cmd));
        for (i = 0; i < n_obj; i++) {
            cat_str(cmd, " ", sizeof(cmd));
            cat_str(cmd, objs[i], sizeof(cmd));
        }
        if (use_flt) cat_str(cmd, " LIBFLOAT.LIB", sizeof(cmd));
        cat_str(cmd, " LIBC.LIB", sizeof(cmd));
        push_cmd(cmd);
    }

    cz_con_puts("SECZ80: queued ");
    cz_con_udec(s_ncmds);
    cz_con_puts(" pass(es):\n");
    for (i = 0; i < (int)s_ncmds; i++) {
        cz_con_puts("  ");
        cz_con_puts(s_cmds[i]);
        cz_con_putc('\n');
    }
    if (dry_run) return 0;
    if (!write_submit_file()) return 1;
    bdos(0, 0);
    return 0;
}

#else /* Host Linux / POSIX driver */

static void get_bin_dir(const char *argv0, char *dir, unsigned int maxn)
{
    const char *last = 0, *p = argv0;
    unsigned int n;
    while (*p) {
        if (*p == '/') last = p;
        p++;
    }
    if (!last) { cz_b_strcpy(dir, "./", maxn); return; }
    n = (unsigned int)(last - argv0 + 1);
    if (n >= maxn) n = maxn - 1;
    for (p = argv0; n > 0; n--) *dir++ = *p++;
    *dir = 0;
}

static int run_sys(const char *cmd)
{
    return system(cmd) == 0;
}

int main(int argc, char **argv)
{
    const char *inputs[DRV_MAX_IN];
    const char *defs[DRV_MAX_DEFS];
    char objs[DRV_MAX_IN][160];
    char tmp_objs[DRV_MAX_IN][160];
    int n_in = 0, n_def = 0, n_obj = 0, n_tmp = 0, i, d;
    const char *out_p = 0, *inc_dir = 0, *lib_dir = 0, *diag_p = 0;
    const char *mem_pol = 0, *mem_bnks = 0;
    int opt_lvl = 1, z180 = 0, only_c = 0, only_s = 0, only_e = 0;
    int use_cpp = 1, use_flt = 0, emit_prl = 0, emit_map = 0, keep_tmp = 0;
    int imp_mode = 1, warn_all = 0, werror = 0, syntax_only = 0, mem_map = 0;
    char bin_dir[160], auto_out[160], cmd[DRV_CMD_LEN];

    get_bin_dir(argv[0], bin_dir, sizeof(bin_dir));
    for (i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-v") == 0 ||
                cz_b_stricmp(a, "--version") == 0) {
                cz_con_puts("sezcc ");
                cz_con_puts(SECZ80_VER_STR);
                cz_con_putc('\n');
                return 0;
            }
            if (cz_b_stricmp(a, "-O0") == 0) opt_lvl = 0;
            else if (cz_b_stricmp(a, "-O1") == 0 ||
                     cz_b_stricmp(a, "-Os") == 0) opt_lvl = 1;
            else if (cz_b_stricmp(a, "-O2") == 0) opt_lvl = 2;
            else if (cz_b_stricmp(a, "-mz180") == 0 ||
                     cz_b_stricmp(a, "-z180") == 0) z180 = 1;
            else if (cz_b_stricmp(a, "-mz80") == 0) z180 = 0;
            else if (cz_b_strcmp(a, "-c") == 0) only_c = 1;
            else if (cz_b_strcmp(a, "-S") == 0) only_s = 1;
            else if (cz_b_strcmp(a, "-E") == 0) only_e = 1;
            else if (cz_b_stricmp(a, "-nocpp") == 0) use_cpp = 0;
            else if (cz_b_stricmp(a, "-lfloat") == 0) use_flt = 1;
            else if (cz_b_stricmp(a, "-prl") == 0) emit_prl = 1;
            else if (cz_b_stricmp(a, "-mprl") == 0) emit_prl = 2;
            else if (cz_b_stricmp(a, "-movl") == 0) emit_prl = 3;
            else if (cz_b_strcmp(a, "-m") == 0) emit_map |= 1;
            else if (cz_b_strcmp(a, "-g") == 0) emit_map |= 2;
            else if (cz_b_strcmp(a, "-k") == 0) keep_tmp = 1;
            else if (cz_b_stricmp(a, "-mauto") == 0) mem_pol = "-mauto ";
            else if (cz_b_stricmp(a, "-mfar") == 0) mem_pol = "-mfar ";
            else if (cz_b_stricmp(a, "-mtpa") == 0) mem_pol = "-mtpa ";
            else if (cz_b_stricmp(a, "-mmap") == 0) mem_map = 1;
            else if (cz_b_stricmp(a, "-mbanks") == 0 && i + 1 < argc) {
                mem_bnks = argv[++i];
            }
            else if (cz_b_stricmp(a, "-std=c99") == 0 ||
                     cz_b_stricmp(a, "-c99") == 0 ||
                     cz_b_stricmp(a, "-Werror=implicit") == 0) imp_mode = 2;
            else if (cz_b_stricmp(a, "-Wimplicit") == 0) imp_mode = 1;
            else if (cz_b_stricmp(a, "-Wno-implicit") == 0) imp_mode = 0;
            else if (cz_b_stricmp(a, "-Wall") == 0) warn_all = 1;
            else if (cz_b_stricmp(a, "-Werror") == 0) werror = 1;
            else if (cz_b_stricmp(a, "-fsyntax-only") == 0) syntax_only = 1;
            else if (cz_b_stricmp(a, "-fdiag") == 0 && i + 1 < argc) {
                diag_p = argv[++i];
            } else if (cz_b_strcmp(a, "-o") == 0 && i + 1 < argc) {
                out_p = argv[++i];
            } else if (cz_b_strcmp(a, "-I") == 0 && i + 1 < argc) {
                inc_dir = argv[++i];
            } else if (cz_b_strcmp(a, "-L") == 0 && i + 1 < argc) {
                lib_dir = argv[++i];
            } else if (cz_b_strcmp(a, "-D") == 0 && i + 1 < argc) {
                if (n_def < DRV_MAX_DEFS) defs[n_def++] = argv[++i];
            } else if (a[1] == 'D' && a[2]) {
                if (n_def < DRV_MAX_DEFS) defs[n_def++] = a + 2;
            }
        } else if (n_in < DRV_MAX_IN) {
            inputs[n_in++] = a;
        }
    }
    if (mem_map && n_in == 0) {
        cmd[0] = 0;
        cat_str(cmd, bin_dir, sizeof(cmd));
        cat_str(cmd, "sezas -mmap ", sizeof(cmd));
        if (mem_pol) cat_str(cmd, mem_pol, sizeof(cmd));
        if (mem_bnks) {
            cat_str(cmd, "-mbanks ", sizeof(cmd));
            cat_str(cmd, mem_bnks, sizeof(cmd));
        }
        return run_sys(cmd) ? 0 : 1;
    }
    if (n_in == 0) {
        cz_con_puts("Usage: sezcc [-O0|-O1] [-mz180] [-E|-S|-c] [-D S=V] "
                    "[-mauto|-mfar|-mtpa|-mmap] [-I dir] [-o out] f.c\n");
        return 1;
    }
    if (!out_p) {
        swap_ext(inputs[0],
                 emit_prl == 3 ? ".ovl" : (emit_prl ? ".prl" : ".com"),
                 auto_out, sizeof(auto_out));
        out_p = auto_out;
    }

    for (i = 0; i < n_in; i++) {
        if (has_ext(inputs[i], ".c")) {
            char si[160], sir[160], s0[160], s1[160], obj[160];
            const char *cc_in = inputs[i];

            swap_ext(inputs[i], ".i", si, sizeof(si));
            swap_ext(inputs[i], ".ir", sir, sizeof(sir));
            swap_ext(inputs[i], ".s0", s0, sizeof(s0));
            swap_ext(inputs[i], ".asm", s1, sizeof(s1));
            swap_ext(inputs[i], ".obj", obj, sizeof(obj));
            if (only_e && out_p && n_in == 1) cz_b_strcpy(si, out_p, 160);
            if (only_s && out_p && n_in == 1) cz_b_strcpy(s1, out_p, 160);
            if (only_c && out_p && n_in == 1) cz_b_strcpy(obj, out_p, 160);

            if (use_cpp) {
                cmd[0] = 0;
                cat_str(cmd, bin_dir, sizeof(cmd));
                cat_str(cmd, "sezcpp ", sizeof(cmd));
                if (z180) cat_str(cmd, "-mz180 ", sizeof(cmd));
                if (inc_dir) {
                    cat_str(cmd, "-I ", sizeof(cmd));
                    cat_str(cmd, inc_dir, sizeof(cmd));
                    cat_str(cmd, " ", sizeof(cmd));
                }
                for (d = 0; d < n_def; d++) {
                    cat_str(cmd, "-D ", sizeof(cmd));
                    cat_str(cmd, defs[d], sizeof(cmd));
                    cat_str(cmd, " ", sizeof(cmd));
                }
                cat_str(cmd, "-o ", sizeof(cmd));
                cat_str(cmd, si, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
                cat_str(cmd, inputs[i], sizeof(cmd));
                if (!run_sys(cmd)) return 1;
                cc_in = si;
                if (only_e) continue;
            }

            cmd[0] = 0;
            cat_str(cmd, bin_dir, sizeof(cmd));
            cat_str(cmd, "sezp1 -c ", sizeof(cmd));
            if (z180) cat_str(cmd, "-mz180 ", sizeof(cmd));
            if (imp_mode == 2) cat_str(cmd, "-std=c99 ", sizeof(cmd));
            else if (imp_mode == 0) cat_str(cmd, "-Wno-implicit ", sizeof(cmd));
            if (warn_all) cat_str(cmd, "-Wall ", sizeof(cmd));
            if (werror) cat_str(cmd, "-Werror ", sizeof(cmd));
            if (emit_map & 2) cat_str(cmd, "-g ", sizeof(cmd));
            if (syntax_only) cat_str(cmd, "-fsyntax-only ", sizeof(cmd));
            if (diag_p) {
                cat_str(cmd, "-fdiag ", sizeof(cmd));
                cat_str(cmd, diag_p, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
            }
            if (inc_dir && !use_cpp) {
                cat_str(cmd, "-I ", sizeof(cmd));
                cat_str(cmd, inc_dir, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
            }
            if (!syntax_only) {
                cat_str(cmd, "-o ", sizeof(cmd));
                cat_str(cmd, sir, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
            }
            cat_str(cmd, cc_in, sizeof(cmd));
            if (!run_sys(cmd)) return 1;
            if (use_cpp && !keep_tmp) czf_erase(si);
            if (syntax_only) continue;

            cmd[0] = 0;
            cat_str(cmd, bin_dir, sizeof(cmd));
            cat_str(cmd, "sezcg -c ", sizeof(cmd));
            if (z180) cat_str(cmd, "-mz180 ", sizeof(cmd));
            cat_str(cmd, "-o ", sizeof(cmd));
            cat_str(cmd, opt_lvl ? s0 : s1, sizeof(cmd));
            cat_str(cmd, " ", sizeof(cmd));
            cat_str(cmd, sir, sizeof(cmd));
            if (!run_sys(cmd)) return 1;
            if (!keep_tmp) czf_erase(sir);

            if (opt_lvl) {
                cmd[0] = 0;
                cat_str(cmd, bin_dir, sizeof(cmd));
                cat_str(cmd, "sezopt ", sizeof(cmd));
                if (opt_lvl >= 2) cat_str(cmd, "-O2 ", sizeof(cmd));
                cat_str(cmd, s0, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
                cat_str(cmd, s1, sizeof(cmd));
                if (!run_sys(cmd)) return 1;
                if (!keep_tmp) czf_erase(s0);
            }
            if (!only_s) {
                cmd[0] = 0;
                cat_str(cmd, bin_dir, sizeof(cmd));
                cat_str(cmd, "sezas ", sizeof(cmd));
                if (mem_pol) cat_str(cmd, mem_pol, sizeof(cmd));
                if (mem_bnks) {
                    cat_str(cmd, "-mbanks ", sizeof(cmd));
                    cat_str(cmd, mem_bnks, sizeof(cmd));
                    cat_str(cmd, " ", sizeof(cmd));
                }
                cat_str(cmd, "-o ", sizeof(cmd));
                cat_str(cmd, obj, sizeof(cmd));
                cat_str(cmd, " ", sizeof(cmd));
                cat_str(cmd, s1, sizeof(cmd));
                if (!run_sys(cmd)) return 1;
                if (!keep_tmp) czf_erase(s1);
                cz_b_strcpy(objs[n_obj++], obj, 160);
                if (!only_c) cz_b_strcpy(tmp_objs[n_tmp++], obj, 160);
            }
        } else {
            cz_b_strcpy(objs[n_obj++], inputs[i], 160);
        }
    }

    if (!only_e && !only_s && !only_c && !syntax_only) {
        char ldir[160];
        if (lib_dir) {
            cz_b_strcpy(ldir, lib_dir, sizeof(ldir));
            if (ldir[cz_b_strlen(ldir) - 1] != '/') cat_str(ldir, "/", 160);
        } else {
            cz_b_strcpy(ldir, bin_dir, sizeof(ldir));
            cat_str(ldir, "tools/secz80/lib/", sizeof(ldir));
        }
        cmd[0] = 0;
        cat_str(cmd, bin_dir, sizeof(cmd));
        cat_str(cmd, "sezld ", sizeof(cmd));
        if (emit_prl == 1) cat_str(cmd, "-prl ", sizeof(cmd));
        else if (emit_prl == 2) cat_str(cmd, "-mprl ", sizeof(cmd));
        else if (emit_prl == 3) cat_str(cmd, "-movl ", sizeof(cmd));
        if (emit_map & 1) cat_str(cmd, "-m ", sizeof(cmd));
        if (emit_map & 2) cat_str(cmd, "-g ", sizeof(cmd));
        cat_str(cmd, "-o ", sizeof(cmd));
        cat_str(cmd, out_p, sizeof(cmd));
        cat_str(cmd, " ", sizeof(cmd));
        cat_str(cmd, ldir, sizeof(cmd));
        cat_str(cmd, emit_prl >= 2 ? "CRT0_PRL.OBJ" : "CRT0.OBJ",
                sizeof(cmd));
        for (i = 0; i < n_obj; i++) {
            cat_str(cmd, " ", sizeof(cmd));
            cat_str(cmd, objs[i], sizeof(cmd));
        }
        if (use_flt) {
            cat_str(cmd, " ", sizeof(cmd));
            cat_str(cmd, ldir, sizeof(cmd));
            cat_str(cmd, "LIBFLOAT.LIB", sizeof(cmd));
        }
        cat_str(cmd, " ", sizeof(cmd));
        cat_str(cmd, ldir, sizeof(cmd));
        cat_str(cmd, "LIBC.LIB", sizeof(cmd));
        if (!run_sys(cmd)) return 1;
        if (!keep_tmp) {
            for (i = 0; i < n_tmp; i++) czf_erase(tmp_objs[i]);
        }
    }
    return 0;
}
#endif
