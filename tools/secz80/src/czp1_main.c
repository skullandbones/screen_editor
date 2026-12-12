/*
 * czp1_main.c - Entry point & CLI driver for SEZP1 (Pass 1 C Front-End)
 * Usage: SEZP1 [-Z180] [-T] [-C] [-C99|-W0..2] [-I dir] in.c [out.ir]
 */

#include "cz80_p1.h"

unsigned char g_cpu_z180 = 0;
unsigned char g_preserve_ccp = 1;
unsigned char g_reloc_mode = 1;
unsigned char g_c99_implicit = 1;
unsigned char g_no_emit = 0;
unsigned int  g_next_label = 0;
unsigned int  g_err_count = 0;
unsigned int  g_cur_line = 1;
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

    if (!p1_open_in(in_path)) {
        p1_info("SEZP1: cannot open input file\n");
        return 1;
    }
    if (!p1_open_ir(out_path, flags)) {
        p1_close_in();
        p1_info("SEZP1: cannot create output file\n");
        return 1;
    }

    register_builtins();
    lex_init();
    parse_translation_unit();
    emit_ir_footer();

    p1_close_in();
    if (!p1_close_ir()) {
        p1_info("SEZP1: write error (disk full?)\n");
        return 1;
    }
    if (g_err_count > 0) {
        p1_info("SEZP1: compilation failed.\n");
        return 1;
    }
    p1_info("SEZP1: OK -> ");
    p1_info(out_path);
    p1_info("\n");
    return 0;
}

#ifdef __CPM__

static char s_cmd_buf[130];
static char *s_argv[12];

int main(void)
{
    int argc, i, rc;
    const char *in_path = 0;
    const char *out_path = 0;
    char auto_out[20];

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
            if (cz_b_stricmp(a, "-Z180") == 0 ||
                cz_b_stricmp(a, "-MZ180") == 0) g_cpu_z180 = 1;
            else if (cz_b_stricmp(a, "-Z80") == 0 ||
                     cz_b_stricmp(a, "-MZ80") == 0) g_cpu_z180 = 0;
            else if (cz_b_stricmp(a, "-T") == 0) g_preserve_ccp = 0;
            else if (cz_b_stricmp(a, "-C") == 0) g_reloc_mode = 1;
            else if (cz_b_stricmp(a, "-C99") == 0) g_c99_implicit = 2;
            else if ((a[1] == 'W' || a[1] == 'w') &&
                     a[2] >= '0' && a[2] <= '2' && !a[3]) {
                g_c99_implicit = (unsigned char)(a[2] - '0');
            } else if (cz_b_stricmp(a, "-I") == 0 && i + 1 < argc) {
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
        make_default_out(in_path, auto_out, sizeof(auto_out));
        out_path = auto_out;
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
