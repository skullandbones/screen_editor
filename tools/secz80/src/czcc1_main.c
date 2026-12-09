/*
 * czcc1_main.c - Entry point & CLI driver for SEZCC1 (Phase 2)
 * Usage: SEZCC1 [-mz80|-mz180] [-t] [-I dir] input.c [output.asm]
 */

#include "cz80_defs.h"

unsigned char g_cpu_z180 = 0;
unsigned char g_preserve_ccp = 1;
unsigned char g_reloc_mode = 0;
unsigned char g_c99_implicit = 1;
unsigned int  g_rt_used = 0;
unsigned int  g_rt_used2 = 0;
unsigned char g_need_argv = 0;
unsigned int  g_next_label = 0;
unsigned int  g_err_count = 0;
unsigned int  g_cur_line = 1;
char          g_inc_dir[INC_DIR_MAX];

static void make_default_out(const char *in_path, char *out_path,
                             unsigned int maxn)
{
    unsigned int i = 0;
    unsigned int dot = 0;
    unsigned char has_dot = 0;

    while (in_path[i] && i + 5 < maxn) {
        out_path[i] = in_path[i];
        if (in_path[i] == '.') {
            dot = i;
            has_dot = 1;
        } else if (in_path[i] == '/' || in_path[i] == '\\' ||
                   in_path[i] == ':') {
            has_dot = 0;
        }
        i++;
    }
    if (has_dot) {
        i = dot;
    }
    out_path[i++] = '.';
    out_path[i++] = 'A';
    out_path[i++] = 'S';
    out_path[i++] = 'M';
    out_path[i] = 0;
}

static int run_compiler(const char *in_path, const char *out_path)
{
    g_rt_used = 0;
    g_rt_used2 = 0;
    g_need_argv = 0;
    g_next_label = 0;
    g_err_count = 0;
    g_sym_count = 0;
    g_local_count = 0;
    g_local_bytes = 0;
    g_struct_count = 0;
    g_field_count = 0;
    g_enum_count = 0;
    g_typedef_count = 0;

    if (!io_open_in(in_path)) {
        io_info("SEZCC1: cannot open input file\n");
        return 1;
    }
    if (!io_open_out(out_path)) {
        io_close_in();
        io_info("SEZCC1: cannot create output file\n");
        return 1;
    }

    register_builtins();
    emit_header();
    lex_init();
    parse_translation_unit();
    emit_footer();

    io_close_in();
    if (!io_close_out()) {
        io_info("SEZCC1: write error (disk full?)\n");
        return 1;
    }

    if (g_err_count > 0) {
        io_info("SEZCC1: compilation failed.\n");
        return 1;
    }
    io_info("SEZCC1: OK -> ");
    io_info(out_path);
    io_info("\n");
    return 0;
}

#ifdef __CPM__

static char s_cmd_buf[130];
static char *s_argv[12];

static int parse_cpm_cmdline(void)
{
    unsigned char *tail = (unsigned char *)0x0080;
    unsigned int len = tail[0];
    unsigned int i;
    int argc = 0;
    char *p;

    if (len > 127) len = 127;
    for (i = 0; i < len; i++) {
        s_cmd_buf[i] = (char)tail[1 + i];
    }
    s_cmd_buf[len] = 0;

    p = s_cmd_buf;
    while (*p && argc < 12) {
        while (*p == ' ' || *p == '\t') p++;
        if (!*p) break;
        s_argv[argc++] = p;
        while (*p && *p != ' ' && *p != '\t') p++;
        if (*p) *p++ = 0;
    }
    return argc;
}

int main(void)
{
    int argc;
    int i;
    int rc;
    const char *in_path = 0;
    const char *out_path = 0;
    char auto_out[20];

    g_inc_dir[0] = 0;
    argc = parse_cpm_cmdline();
    if (argc == 0) {
        io_info("Usage: SEZCC1 [-Z180] [-T] [-I DRV:] FILE.C [OUT.ASM]\n");
        io_abort_submit();
        return 1;
    }
    for (i = 0; i < argc; i++) {
        const char *a = s_argv[i];
        if (a[0] == '-') {
            if (cz_strcmp(a, "-Z180") == 0 || cz_strcmp(a, "-MZ180") == 0) {
                g_cpu_z180 = 1;
            } else if (cz_strcmp(a, "-Z80") == 0 ||
                       cz_strcmp(a, "-MZ80") == 0) {
                g_cpu_z180 = 0;
            } else if (cz_strcmp(a, "-T") == 0) {
                g_preserve_ccp = 0;
            } else if (cz_strcmp(a, "-C") == 0 || cz_strcmp(a, "-c") == 0) {
                g_reloc_mode = 1;
            } else if (cz_strcmp(a, "-C99") == 0) {
                g_c99_implicit = 2;
            } else if (a[1] == 'W' && a[2] >= '0' && a[2] <= '2' && !a[3]) {
                g_c99_implicit = (unsigned char)(a[2] - '0');
            } else if (cz_strcmp(a, "-I") == 0 && i + 1 < argc) {
                cz_strcpy(g_inc_dir, s_argv[++i], sizeof(g_inc_dir));
            }
        } else if (!in_path) {
            in_path = a;
        } else if (!out_path) {
            out_path = a;
        }
    }
    if (!in_path) {
        io_info("SEZCC1: missing input file\n");
        io_abort_submit();
        return 1;
    }
    if (!out_path) {
        make_default_out(in_path, auto_out, sizeof(auto_out));
        out_path = auto_out;
    }
    rc = run_compiler(in_path, out_path);
    if (rc != 0) {
        io_abort_submit();
    }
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
            if (cz_strcmp(a, "-mz180") == 0 || cz_strcmp(a, "-z180") == 0) {
                g_cpu_z180 = 1;
            } else if (cz_strcmp(a, "-mz80") == 0 ||
                       cz_strcmp(a, "-z80") == 0) {
                g_cpu_z180 = 0;
            } else if (cz_strcmp(a, "-t") == 0) {
                g_preserve_ccp = 0;
            } else if (cz_strcmp(a, "-c") == 0 || cz_strcmp(a, "-C") == 0) {
                g_reloc_mode = 1;
            } else if (cz_strcmp(a, "-std=c99") == 0 ||
                       cz_strcmp(a, "-c99") == 0 ||
                       cz_strcmp(a, "-Werror=implicit") == 0) {
                g_c99_implicit = 2;
            } else if (cz_strcmp(a, "-Wimplicit") == 0) {
                g_c99_implicit = 1;
            } else if (cz_strcmp(a, "-Wno-implicit") == 0) {
                g_c99_implicit = 0;
            } else if (cz_strcmp(a, "-o") == 0 && i + 1 < argc) {
                out_path = argv[++i];
            } else if (cz_strcmp(a, "-I") == 0 && i + 1 < argc) {
                cz_strcpy(g_inc_dir, argv[++i], sizeof(g_inc_dir));
            }
        } else if (!in_path) {
            in_path = a;
        } else if (!out_path) {
            out_path = a;
        }
    }
    if (!in_path) {
        io_info("Usage: sezcc1 [-mz80|-mz180] [-t] [-I dir] "
                "[-o out.asm] in.c\n");
        return 1;
    }
    if (!out_path) {
        make_default_out(in_path, auto_out, sizeof(auto_out));
        out_path = auto_out;
    }
    return run_compiler(in_path, out_path);
}

#endif /* __CPM__ */
