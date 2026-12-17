/*
 * czp1_main.c - Entry point & CLI driver for SEZP1 (Pass 1 C Front-End)
 * Usage: SEZP1 [-Z180] [-T] [-C] [-C99|-W0..2] [-I dir] in.c [out.ir]
 */

#define CZ_NO_FILE_IO
#define P1_NEED_IO
#define P1_NEED_PARSE
#define P1_NEED_MAIN
#include "cz80_p1.h"
#include "cz80_ver.h"

unsigned char g_cpu_z180 = 0;
unsigned char g_preserve_ccp = 1;
unsigned char g_reloc_mode = 1;
unsigned char g_c99_implicit = 1;
unsigned char g_warn_all = 0;
unsigned char g_werror = 0;
unsigned char g_syntax_only = 0;
unsigned char g_debug_info = 0;
unsigned char g_decl_banked = 0;
unsigned char g_no_emit = 0;
unsigned char g_expr_cflag = 0;
unsigned int  g_next_label = 0;
unsigned int  g_err_count = 0;
unsigned int  g_cur_line = 1;
unsigned int  g_cur_col = 1;
unsigned int  g_tok_line = 1;
unsigned int  g_tok_col = 1;
char          g_cur_file[CUR_FILE_MAX];
const char   *g_diag_path = 0;
char          g_inc_dir[INC_DIR_MAX];

static void make_default_out(const char *in_path, char *out_path,
                             unsigned int maxn)
{
    unsigned int i = 0, dot = 0;
    unsigned char has_dot = 0;

    while (in_path[i] && i + 4 < maxn) {
        out_path[i] = in_path[i];
        if (in_path[i] == '.') { dot = i; has_dot = 1; }
        else if (in_path[i] == '/' || in_path[i] == '\\' ||
                 in_path[i] == ':') {
            has_dot = 0;
        }
        i++;
    }
    if (has_dot) i = dot;
    out_path[i++] = '.';
    out_path[i++] = 'I';
    out_path[i++] = 'R';
    out_path[i] = 0;
}

static unsigned char s_req_banks = 0;
static unsigned char s_mem_map = 0;

static unsigned char p1_parse_u8(const char *s)
{
    unsigned int v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10U + (unsigned int)(*s++ - '0');
        if (v > 255U) v = 255U;
    }
    return (unsigned char)v;
}

static int run_p1(const char *in_path, const char *out_path)
{
    unsigned int flags = 0, ti;

    g_no_emit = 0;
    g_next_label = 0;
    g_err_count = 0;
    for (ti = 0; ti < 5; ti++) g_tbl_cnt[ti] = 0;
    g_local_count = 0;
    g_local_bytes = 0;
    name_pool_reset();
    str_pool_reset();

    if (g_p1_mem_policy == CZ_MEM_FAR) {
        if (!g_p1_far.safe_ok || g_p1_far.max_banks < 2) {
            p1_info("SEZP1: -MFAR needs >=2 banks\n");
            return 1;
        }
        if (!p1_far_activate()) return 1;
    }

    if (g_cpu_z180) flags |= IR_FLG_Z180;
    if (g_preserve_ccp) flags |= IR_FLG_CCP;
    if (g_reloc_mode) flags |= IR_FLG_RELOC;
    if (g_debug_info) flags |= IR_FLG_DBG;

    if (!p1_open_in(in_path)) {
        p1_info("SEZP1: bad in\n");
        return 1;
    }
    if (!p1_open_ir(out_path, flags)) {
        p1_close_in();
        p1_info("SEZP1: bad out\n");
        return 1;
    }
    p1_open_diag(g_diag_path);

    register_builtins();
    lex_init();
    parse_translation_unit();
    if (!g_syntax_only) emit_ir_footer();

    p1_close_diag();
    p1_close_in();
    if (!p1_close_ir()) {
        p1_info("SEZP1: write error (disk full?)\n");
        return 1;
    }
    if (g_err_count > 0) {
        p1_info("SEZP1: compilation failed.\n");
        return 1;
    }
    if (g_syntax_only) {
        p1_info("SEZP1: syntax OK\n");
        return 0;
    }
    p1_info("SEZP1: OK -> ");
    p1_info(out_path);
    p1_info(" (");
    cz_con_udec(g_sym_count);
    p1_info(g_p1_far_active ? " syms, FarRAM)\n" : " syms, TPA)\n");
    return 0;
}

typedef struct {
    const char    *name;
    unsigned char *dst;
    unsigned char  val;
} P1Flag;

static int run_p1_cli(int argc, char **argv)
{
    static const P1Flag ftab[] = {
        { "MAUTO", &g_p1_mem_policy, CZ_MEM_AUTO },
        { "MFAR",  &g_p1_mem_policy, CZ_MEM_FAR },
        { "MTPA",  &g_p1_mem_policy, CZ_MEM_TPA },
        { "MMAP",  &s_mem_map,       1 },
        { "Z180",  &g_cpu_z180,      1 },
        { "MZ180", &g_cpu_z180,      1 },
        { "Z80",   &g_cpu_z180,      0 },
        { "MZ80",  &g_cpu_z180,      0 },
        { "T",     &g_preserve_ccp,  0 },
        { "C",     &g_reloc_mode,    1 },
        { "C99",   &g_c99_implicit,  2 },
        { "WALL",  &g_warn_all,      1 },
        { "WERROR",&g_werror,        1 },
        { "G",     &g_debug_info,    1 },
        { "SYNTAX",&g_syntax_only,   1 },
        { "FSYNTAX-ONLY", &g_syntax_only, 1 },
#ifndef __CPM__
        { "STD=C99", &g_c99_implicit, 2 },
        { "WERROR=IMPLICIT", &g_c99_implicit, 2 },
        { "WIMPLICIT", &g_c99_implicit, 1 },
        { "WNO-IMPLICIT", &g_c99_implicit, 0 },
#endif
        { 0, 0, 0 }
    };
    int i, rc;
    const char *in_path = 0;
    const char *out_path = 0;
#ifdef __CPM__
    static char s_in_copy[20];
    static char s_auto_out[20];
    static char s_diag_copy[20];
#else
    static char s_auto_out[160];
#endif

    g_inc_dir[0] = 0;
    g_p1_mem_policy = CZ_MEM_AUTO;
    s_req_banks = 0;
    s_mem_map = 0;

    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            const char *f = a + 1;
            const P1Flag *ft;
            int hit = 0;
            if (cz_b_stricmp(f, "V") == 0 ||
                cz_b_stricmp(f, "-VERSION") == 0) {
#ifdef __CPM__
                p1_info("SEZP1.COM ");
#else
                p1_info("sezp1 ");
#endif
                p1_info(SECZ80_VER_STR);
                p1_info("\n");
                return 0;
            }
            for (ft = ftab; ft->name; ft++) {
                if (cz_b_stricmp(f, ft->name) == 0) {
                    *(ft->dst) = ft->val;
                    hit = 1;
                    break;
                }
            }
            if (hit) continue;
            if (cz_b_stricmp(f, "MBANKS") == 0 && i + 1 < argc) {
                s_req_banks = p1_parse_u8(argv[++i]);
                if (s_req_banks < 2) {
                    p1_info("SEZP1: -MBANKS >= 2\n");
                    return 1;
                }
            } else if (cz_b_stricmp(f, "FDIAG") == 0 && i + 1 < argc) {
                g_diag_path = argv[++i];
            } else if ((f[0] == 'W' || f[0] == 'w') &&
                       f[1] >= '0' && f[1] <= '2' && !f[2]) {
                g_c99_implicit = (unsigned char)(f[1] - '0');
            } else if (cz_b_stricmp(f, "O") == 0 && i + 1 < argc) {
                out_path = argv[++i];
            } else if (cz_b_stricmp(f, "I") == 0 && i + 1 < argc) {
                cz_b_strcpy(g_inc_dir, argv[++i], sizeof(g_inc_dir));
            }
        } else if (!in_path) {
            in_path = a;
        } else if (!out_path) {
            out_path = a;
        }
    }

    cz_far_probe(&g_p1_far, s_req_banks);
    if (s_mem_map || in_path) {
        unsigned char pb = (g_p1_far.max_banks >= 2) ? 2 : 0;
        cz_far_print_probe("SEZP1", &g_p1_far, g_p1_mem_policy,
                           MAX_SYMS, FAR_MAX_SYMS, pb);
    }
    if (s_mem_map) {
        cz_far_host_free();
        return 0;
    }
    if (!in_path) {
        p1_info("Usage: SEZP1 [-Z180] [-MAUTO|-MFAR|-MTPA] FILE.C [OUT.IR]\n");
        cz_far_host_free();
        return 1;
    }
    if (!out_path) {
        make_default_out(in_path, s_auto_out, sizeof(s_auto_out));
        out_path = s_auto_out;
    }
#ifdef __CPM__
    cz_b_strcpy(s_in_copy, in_path, sizeof(s_in_copy));
    in_path = s_in_copy;
    if (out_path != s_auto_out) {
        cz_b_strcpy(s_auto_out, out_path, sizeof(s_auto_out));
        out_path = s_auto_out;
    }
    if (g_diag_path) {
        cz_b_strcpy(s_diag_copy, g_diag_path, sizeof(s_diag_copy));
        g_diag_path = s_diag_copy;
    }
#endif
    rc = run_p1(in_path, out_path);
    cz_far_host_free();
    return rc;
}

#ifdef __CPM__

static char *s_argv[16];

int main(void)
{
    int argc = cz_cpm_cmdline(p1_cmd_buf(), s_argv, 16);
    int rc = run_p1_cli(argc, s_argv);
    if (rc != 0) p1_abort_submit();
    return rc;
}

#else /* Host Linux / POSIX */

int main(int argc, char **argv)
{
    return run_p1_cli(argc - 1, argv + 1);
}

#endif /* __CPM__ */
