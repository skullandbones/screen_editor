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

static int run_p1(const char *in_path, const char *out_path)
{
    unsigned int flags = 0;

    g_no_emit = 0;
    g_next_label = 0;
    g_err_count = 0;
    g_sym_count = 0;
    g_local_count = 0;
    g_local_bytes = 0;
    g_struct_count = 0;
    g_field_count = 0;
    g_enum_count = 0;
    g_typedef_count = 0;
    name_pool_reset();
    str_pool_reset();

    if (g_cpu_z180) flags |= IR_FLG_Z180;
    if (g_preserve_ccp) flags |= IR_FLG_CCP;
    if (g_reloc_mode) flags |= IR_FLG_RELOC;
    if (g_debug_info) flags |= IR_FLG_DBG;

    if (!p1_open_in(in_path)) {
        p1_info("SEZP1: cannot open input file\n");
        return 1;
    }
    if (!p1_open_ir(out_path, flags)) {
        p1_close_in();
        p1_info("SEZP1: cannot create output file\n");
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
    p1_info("\n");
    return 0;
}

#ifdef __CPM__

static char s_cmd_buf[130];
static char *s_argv[12];
static char s_auto_out[20];

int main(void)
{
    int argc, i, rc;
    const char *in_path = 0;
    const char *out_path = 0;

    g_inc_dir[0] = 0;
    argc = cz_cpm_cmdline(s_cmd_buf, s_argv, 12);
    if (argc == 0) {
        p1_info("Usage: SEZP1 [-Z180] [-C] [-I DRV:] FILE.C [OUT.IR]\n");
        p1_abort_submit();
        return 1;
    }
    for (i = 0; i < argc; i++) {
        const char *a = s_argv[i];
        if (a[0] == '-') {
            const char *f = a + 1;
            if (cz_b_stricmp(a, "-V") == 0 ||
                cz_b_stricmp(a, "--VERSION") == 0) {
                p1_info("SEZP1.COM ");
                p1_info(SECZ80_VER_STR);
                p1_info("\n");
                return 0;
            }
            if (*f == 'M' || *f == 'm') f++;
            if (cz_b_stricmp(f, "Z180") == 0) g_cpu_z180 = 1;
            else if (cz_b_stricmp(f, "Z80") == 0) g_cpu_z180 = 0;
            else if (cz_b_stricmp(f, "T") == 0) g_preserve_ccp = 0;
            else if (cz_b_stricmp(f, "C") == 0) g_reloc_mode = 1;
            else if (cz_b_stricmp(f, "C99") == 0) g_c99_implicit = 2;
            else if (cz_b_stricmp(f, "WALL") == 0) g_warn_all = 1;
            else if (cz_b_stricmp(f, "WERROR") == 0) g_werror = 1;
            else if (cz_b_stricmp(f, "G") == 0) g_debug_info = 1;
            else if (cz_b_stricmp(f, "FSYNTAX-ONLY") == 0 ||
                     cz_b_stricmp(f, "SYNTAX") == 0) g_syntax_only = 1;
            else if (cz_b_stricmp(f, "FDIAG") == 0 && i + 1 < argc) {
                g_diag_path = s_argv[++i];
            } else if ((f[0] == 'W' || f[0] == 'w') &&
                       f[1] >= '0' && f[1] <= '2' && !f[2]) {
                g_c99_implicit = (unsigned char)(f[1] - '0');
            } else if (cz_b_stricmp(f, "I") == 0 && i + 1 < argc) {
                cz_b_strcpy(g_inc_dir, s_argv[++i], sizeof(g_inc_dir));
            }
        } else if (!in_path) {
            in_path = a;
        } else if (!out_path) {
            out_path = a;
        }
    }
    if (!in_path) {
        p1_info("SEZP1: missing input file\n");
        p1_abort_submit();
        return 1;
    }
    if (!out_path) {
        make_default_out(in_path, s_auto_out, sizeof(s_auto_out));
        out_path = s_auto_out;
    }
    rc = run_p1(in_path, out_path);
    if (rc != 0) p1_abort_submit();
    return rc;
}

#else /* Host Linux / POSIX */

int main(int argc, char **argv)
{
    int i;
    const char *in_path = 0;
    const char *out_path = 0;
    char auto_out[160];

    g_inc_dir[0] = 0;
    for (i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (a[0] == '-') {
            if (cz_b_stricmp(a, "-v") == 0 ||
                cz_b_stricmp(a, "--version") == 0) {
                p1_info("sezp1 ");
                p1_info(SECZ80_VER_STR);
                p1_info("\n");
                return 0;
            }
            if (cz_b_stricmp(a, "-mz180") == 0 ||
                cz_b_stricmp(a, "-z180") == 0) g_cpu_z180 = 1;
            else if (cz_b_stricmp(a, "-mz80") == 0 ||
                     cz_b_stricmp(a, "-z80") == 0) g_cpu_z180 = 0;
            else if (cz_b_stricmp(a, "-t") == 0) g_preserve_ccp = 0;
            else if (cz_b_stricmp(a, "-c") == 0) g_reloc_mode = 1;
            else if (cz_b_stricmp(a, "-std=c99") == 0 ||
                     cz_b_stricmp(a, "-c99") == 0 ||
                     cz_b_stricmp(a, "-Werror=implicit") == 0) {
                g_c99_implicit = 2;
            } else if (cz_b_stricmp(a, "-Wimplicit") == 0) {
                g_c99_implicit = 1;
            } else if (cz_b_stricmp(a, "-Wno-implicit") == 0) {
                g_c99_implicit = 0;
            } else if (cz_b_stricmp(a, "-Wall") == 0) {
                g_warn_all = 1;
            } else if (cz_b_stricmp(a, "-g") == 0) {
                g_debug_info = 1;
            } else if (cz_b_stricmp(a, "-Werror") == 0) {
                g_werror = 1;
            } else if (cz_b_stricmp(a, "-fsyntax-only") == 0) {
                g_syntax_only = 1;
            } else if (cz_b_stricmp(a, "-fdiag") == 0 && i + 1 < argc) {
                g_diag_path = argv[++i];
            } else if (cz_b_strcmp(a, "-o") == 0 && i + 1 < argc) {
                out_path = argv[++i];
            } else if (cz_b_strcmp(a, "-I") == 0 && i + 1 < argc) {
                cz_b_strcpy(g_inc_dir, argv[++i], sizeof(g_inc_dir));
            }
        } else if (!in_path) {
            in_path = a;
        } else if (!out_path) {
            out_path = a;
        }
    }
    if (!in_path) {
        p1_info("Usage: sezp1 [-mz80|-mz180] [-c] [-I dir] [-o out.ir] in.c\n");
        return 1;
    }
    if (!out_path) {
        make_default_out(in_path, auto_out, sizeof(auto_out));
        out_path = auto_out;
    }
    return run_p1(in_path, out_path);
}

#endif /* __CPM__ */
