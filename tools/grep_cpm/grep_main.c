/*---------------------------------------------------------------------------/
/  grep_main.c - CLI parser, target dispatcher & GIT -I style interactive REPL
/---------------------------------------------------------------------------*/

#include "grep_cpm.h"
#include "grep_version.h"

#define MAX_ARGS 24

static u8  s_net_unit = 1;
static u8  s_repl_align = 1;
static u8  s_orig_drv;
static u8  s_orig_usr;
static char s_cmdline[GREP_CMD_MAX];
static char s_workbuf[GREP_CMD_MAX];
static char *s_argv[MAX_ARGS];

static void print_version(void)
{
    con_puts("GREP.COM ");
    con_putln(GREP_VER_STR);
}

static void print_usage(u8 is_repl)
{
    con_putln("Usage: GREP [opts] <pattern> [targets...]  (or GREP / GREP -I)");
    con_putln("Options:");
    con_putln("  -i  Case-insensitive (auto on CCP CLI)   -S  Case-sensitive");
    con_putln("  -F  Fixed string (no regex)              -n  Line numbers");
    con_putln("  -v  Invert match   -c  Count only        -l  Filenames only");
    con_putln("  -r  Recursive (FAT & CP/NET subdirs)     -a  Scan binaries");
    con_putln("  -H/-h Force/hide filename header         -q  Quiet");
    con_putln("  -T  Align text to col 24 (8-col tab fallback; default in REPL)");
    con_putln("  -d <A,C|A-D|ALL>  CP/M drives            -u <0,1|0-15|ALL> Users");
    con_putln("  -unit <1-7>       CP/NET HBIOS Char Unit (default 1)");
    con_putln("  -I  Interactive mode   -V  Version       --help  This help");
    con_putln("Targets:");
    con_putln("  CP/M  : *.ASM  C:*.C  C0:*.TXT  A0-15:*.DOC  (default *.*)");
    con_putln("  FAT   : U2:/*.TXT  U4:/DOCS/*.MD  (HBIOS U0..U7, -r subdirs)");
    con_putln("  CP/NET: NET:*.ASM  NET:/SUB/*.C   (HBIOS CIO, -r subdirs)");
    if (is_repl) {
        con_putln("REPL Commands:");
        con_putln("  drives | fat [0-7] | net [1-7] | cd <DU> | unit [1-7]");
        con_putln("  history | !N | !! | pager [on|off] | align [on|off] | help | quit");
    }
}

/* Split command string into argv[] respecting quotes and escapes */
static u8 tokenize(char *line, char **argv, u8 maxa)
{
    u8 argc = 0;
    char *r = line;
    char *w = line;
    char quote;

    while (*r && argc < maxa) {
        while (*r == ' ' || *r == '\t') {
            r++;
        }
        if (!*r) {
            break;
        }
        argv[argc++] = w;
        quote = 0;
        while (*r) {
            if (quote) {
                if (*r == '\\' && r[1] == quote) {
                    *w++ = r[1];
                    r += 2;
                } else if (*r == quote) {
                    quote = 0;
                    r++;
                } else {
                    *w++ = *r++;
                }
            } else {
                if (*r == ' ' || *r == '\t') {
                    r++;
                    break;
                }
                if (*r == '"' || *r == '\'') {
                    quote = *r++;
                } else {
                    *w++ = *r++;
                }
            }
        }
        *w++ = 0;
    }
    return argc;
}

static u16 parse_drive_list(const char *s)
{
    u16 mask = 0;
    char c1, c2;
    u8 d1, d2, d;

    if (str_ieq(s, "ALL") || (s[0] == '*' && s[1] == 0)) {
        return 0xFFFF;
    }
    while (*s) {
        if (*s == ',' || *s == ':' || *s == ' ') {
            s++;
            continue;
        }
        c1 = ch_upper(*s++);
        if (c1 < 'A' || c1 > 'P') {
            return 0;
        }
        d1 = (u8)(c1 - 'A');
        if (*s == ':') {
            s++;
        }
        if (*s == '-' && s[1]) {
            s++;
            c2 = ch_upper(*s++);
            if (c2 < 'A' || c2 > 'P') {
                return 0;
            }
            d2 = (u8)(c2 - 'A');
            if (*s == ':') {
                s++;
            }
            if (d2 < d1) {
                d = d1;
                d1 = d2;
                d2 = d;
            }
            for (d = d1; d <= d2; d++) {
                mask |= (u16)(1U << d);
            }
        } else {
            mask |= (u16)(1U << d1);
        }
    }
    return mask;
}

static u8 parse_u8_num(const char **pp, u8 *out)
{
    const char *p = *pp;
    u16 v = 0;
    if (*p < '0' || *p > '9') {
        return 0;
    }
    while (*p >= '0' && *p <= '9') {
        v = (u16)(v * 10U + (u16)(*p - '0'));
        if (v > 255) {
            return 0;
        }
        p++;
    }
    *out = (u8)v;
    *pp = p;
    return 1;
}

static u16 parse_user_list(const char *s)
{
    u16 mask = 0;
    u8 u1, u2, u;

    if (str_ieq(s, "ALL") || (s[0] == '*' && s[1] == 0)) {
        return 0xFFFF;
    }
    while (*s) {
        if (*s == ',' || *s == ' ') {
            s++;
            continue;
        }
        if (!parse_u8_num(&s, &u1) || u1 > 15) {
            return 0;
        }
        if (*s == '-') {
            s++;
            if (!parse_u8_num(&s, &u2) || u2 > 15) {
                return 0;
            }
            if (u2 < u1) {
                u = u1;
                u1 = u2;
                u2 = u;
            }
            for (u = u1; u <= u2; u++) {
                mask |= (u16)(1U << u);
            }
        } else {
            mask |= (u16)(1U << u1);
        }
    }
    return mask;
}

static u8 is_fat_spec(const char *s)
{
    return (ch_upper(s[0]) == 'U'
            && s[1] >= '0' && s[1] <= '7'
            && s[2] == ':');
}

static u8 is_net_spec(const char *s)
{
    const char *p;
    if (ch_upper(s[0]) != 'N' || ch_upper(s[1]) != 'E'
        || ch_upper(s[2]) != 'T') {
        return 0;
    }
    p = s + 3;
    if (*p == ':') {
        return 1;
    }
    if (*p >= '0' && *p <= '9') {
        p++;
        if (*p >= '0' && *p <= '9') {
            p++;
        }
        return (*p == ':');
    }
    return 0;
}

static u8 has_wild(const char *s)
{
    while (*s) {
        if (*s == '*' || *s == '?') {
            return 1;
        }
        s++;
    }
    return 0;
}

static void init_opts(GrepOpts *o, u8 from_ccp)
{
    o->pat[0] = 0;
    o->fixed = 0;
    o->icase = from_ccp ? 1 : 0;
    o->linenum = from_ccp ? 0 : s_repl_align;
    o->invert = 0;
    o->count_only = 0;
    o->files_only = 0;
    o->recursive = 0;
    o->quiet = 0;
    o->text_all = 0;
    o->align = from_ccp ? 0 : s_repl_align;
    o->force_hdr = 0;
    o->show_hdr = 0;
    o->net_unit = s_net_unit;
    o->drv_mask = 0;
    o->usr_mask = 0;
    o->total_matches = 0;
    o->files_scanned = 0;
    o->files_matched = 0;
    o->aborted = 0;
}

static void exec_grep_args(u8 argc, char **argv, u8 from_ccp)
{
    static GrepOpts o;
    u8 i = 0;
    u8 pat_set = 0;
    u8 end_opts = 0;
    u8 ntargets = 0;
    char *targets[MAX_ARGS];
    const char *a;
    u8 j;

    init_opts(&o, from_ccp);
    g_aborted = 0;
    con_pager_reset();

    /* Allow optional leading "grep" in REPL lines */
    if (!from_ccp && argc > 0 && str_ieq(argv[0], "grep")) {
        i = 1;
    }

    for (; i < argc; i++) {
        a = argv[i];
        if (!end_opts && a[0] == '-' && a[1] != 0) {
            if (a[1] == '-' && a[2] == 0) {
                end_opts = 1;
                continue;
            }
            if (str_ieq(a, "--help") || str_ieq(a, "-?")) {
                print_usage(!from_ccp);
                return;
            }
            if (str_ieq(a, "--version")
                || (!from_ccp && a[1] == 'V' && a[2] == 0)) {
                print_version();
                return;
            }
            if (str_ieq(a, "-d")) {
                if (i + 1 >= argc) {
                    con_putln("grep: -d requires drive list (e.g. A,C or ALL)");
                    return;
                }
                o.drv_mask |= parse_drive_list(argv[++i]);
                if (o.drv_mask == 0) {
                    con_putln("grep: invalid drive list");
                    return;
                }
                continue;
            }
            if (str_ieq(a, "-u")) {
                if (i + 1 >= argc) {
                    con_putln("grep: -u requires user list (e.g. 0-3 or ALL)");
                    return;
                }
                o.usr_mask |= parse_user_list(argv[++i]);
                if (o.usr_mask == 0) {
                    con_putln("grep: invalid user list");
                    return;
                }
                continue;
            }
            if (str_ieq(a, "-unit")) {
                const char *up;
                u8 uval;
                if (i + 1 >= argc) {
                    con_putln("grep: -unit requires 1..7");
                    return;
                }
                up = argv[++i];
                if (!parse_u8_num(&up, &uval) || *up || uval < 1 || uval > 7) {
                    con_putln("grep: invalid HBIOS Char Unit (1..7)");
                    return;
                }
                o.net_unit = uval;
                continue;
            }
            /* Parse single or bundled short flags */
            for (j = 1; a[j]; j++) {
                char f = a[j];
                if (f == 'i' || (from_ccp && f == 'I')) {
                    o.icase = 1;
                } else if (f == 'S' || (f == 's' && !from_ccp)) {
                    o.icase = 0;
                } else if (f == 'F' || f == 'f') {
                    o.fixed = 1;
                } else if (f == 'n' || f == 'N') {
                    o.linenum = 1;
                } else if (f == 'v' || (from_ccp && f == 'V')) {
                    o.invert = 1;
                } else if (f == 'c' || f == 'C') {
                    o.count_only = 1;
                } else if (f == 'l' || f == 'L') {
                    o.files_only = 1;
                } else if (f == 'r' || f == 'R') {
                    o.recursive = 1;
                } else if (f == 'q' || f == 'Q') {
                    o.quiet = 1;
                } else if (f == 'a' || f == 'A') {
                    o.text_all = 1;
                } else if (f == 'T' || f == 't') {
                    o.align = 1;
                } else if (f == 'H') {
                    o.force_hdr = 1;
                } else if (f == 'h') {
                    o.force_hdr = 2;
                } else if (f == 'e' || f == 'E') {
                    if (a[j + 1]) {
                        str_copy(o.pat, &a[j + 1], GREP_PAT_MAX);
                        pat_set = 1;
                        break;
                    }
                    if (i + 1 >= argc) {
                        con_putln("grep: -e requires pattern");
                        return;
                    }
                    str_copy(o.pat, argv[++i], GREP_PAT_MAX);
                    pat_set = 1;
                    break;
                } else {
                    con_puts("grep: unknown option -");
                    con_putc(f);
                    con_putc('\n');
                    return;
                }
            }
            continue;
        }
        if (!pat_set) {
            str_copy(o.pat, a, GREP_PAT_MAX);
            pat_set = 1;
        } else if (ntargets < MAX_ARGS) {
            targets[ntargets++] = argv[i];
        }
    }

    if (!pat_set) {
        con_putln("grep: missing pattern (type 'help' for usage)");
        return;
    }
    if (ntargets == 0) {
        targets[0] = "*.*";
        ntargets = 1;
    }

    /* Decide filename prefix display */
    if (o.force_hdr == 1) {
        o.show_hdr = 1;
    } else if (o.force_hdr == 2) {
        o.show_hdr = 0;
    } else if ((!from_ccp && s_repl_align) || ntargets > 1 || o.drv_mask
               || o.usr_mask || o.recursive) {
        o.show_hdr = 1;
    } else if (has_wild(targets[0]) || is_fat_spec(targets[0])
               || is_net_spec(targets[0])) {
        o.show_hdr = 1;
    } else {
        o.show_hdr = 0;
    }

    con_spin_begin();
    for (i = 0; i < ntargets && !o.aborted; i++) {
        if (is_fat_spec(targets[i])) {
            fat_scan_spec(&o, targets[i]);
        } else if (is_net_spec(targets[i])) {
            net_scan_spec(&o, targets[i]);
        } else {
            cpm_scan_spec(&o, targets[i]);
        }
    }
    con_spin_end();

    if (o.aborted) {
        g_aborted = 0;
        con_putln("[Aborted]");
    } else if (o.quiet) {
        con_puts("[Matches: ");
        con_put_u16(o.total_matches);
        con_puts(" in ");
        con_put_u16(o.files_matched);
        con_puts("/");
        con_put_u16(o.files_scanned);
        con_putln(" files]");
    }
}

static void handle_cd(const char *arg)
{
    u8 drv = cpm_get_cur_drive();
    u8 usr = cpm_get_cur_user();
    const char *p = arg;
    u8 new_u;

    if (!arg || !*arg) {
        con_puts("Current: ");
        con_putc((char)('A' + drv));
        con_put_u16(usr);
        con_putln(":");
        return;
    }
    if (ch_upper(*p) >= 'A' && ch_upper(*p) <= 'P') {
        u8 nd = (u8)(ch_upper(*p) - 'A');
        p++;
        if (ch_upper(arg[0]) == 'U' && *p >= '0' && *p <= '9'
            && arg[str_len(arg) - 1] != ':') {
            /* "cd U3" -> user 3 on current drive */
            if (!parse_u8_num(&p, &new_u) || new_u > 15) {
                con_putln("Invalid user area (0..15)");
                return;
            }
            cpm_set_user(new_u);
            return;
        }
        if (!cpm_drive_exists(nd)) {
            con_puts("Drive ");
            con_putc((char)('A' + nd));
            con_putln(": not mounted");
            return;
        }
        drv = nd;
        if (*p >= '0' && *p <= '9') {
            if (!parse_u8_num(&p, &new_u) || new_u > 15) {
                con_putln("Invalid user area (0..15)");
                return;
            }
            usr = new_u;
        }
        cpm_set_drive(drv);
        cpm_set_user(usr);
        return;
    }
    if (parse_u8_num(&p, &new_u) && new_u <= 15) {
        cpm_set_user(new_u);
        return;
    }
    con_putln("Usage: cd <A:|C0:|0..15>");
}

static void run_interactive(void)
{
    char prompt[20];
    u8 argc;
    u8 i, uval;
    const char *p;

    g_pager_enabled = 1;
    print_version();
    con_putln("Interactive GREP (case-sensitive; arrows/history; 'help'; "
              "blank/ESC quits)");

    for (;;) {
        u8 d = cpm_get_cur_drive();
        u8 u = cpm_get_cur_user();
        u8 n = 0;

        str_copy(prompt, "grep [", sizeof(prompt));
        n = (u8)str_len(prompt);
        prompt[n++] = (char)('A' + d);
        if (u >= 10) {
            prompt[n++] = '1';
            prompt[n++] = (char)('0' + (u - 10));
        } else {
            prompt[n++] = (char)('0' + u);
        }
        prompt[n++] = ':';
        prompt[n++] = ']';
        prompt[n++] = '>';
        prompt[n++] = ' ';
        prompt[n] = 0;

        g_aborted = 0;
        if (!con_readline(prompt, s_cmdline, GREP_CMD_MAX)) {
            break;
        }
        /* Trim leading spaces */
        p = s_cmdline;
        while (*p == ' ' || *p == '\t') {
            p++;
        }
        if (!*p) {
            break;
        }
        /* History recall: !! or !N */
        if (p[0] == '!') {
            if (p[1] == '!' && p[2] == 0) {
                if (g_hist_count == 0) {
                    con_putln("History empty");
                    continue;
                }
                str_copy(s_cmdline, g_hist[g_hist_count - 1], GREP_CMD_MAX);
                con_putln(s_cmdline);
                p = s_cmdline;
            } else {
                const char *np = p + 1;
                if (!parse_u8_num(&np, &uval) || *np || uval < 1
                    || uval > g_hist_count) {
                    con_putln("Invalid history index");
                    continue;
                }
                str_copy(s_cmdline, g_hist[uval - 1], GREP_CMD_MAX);
                con_putln(s_cmdline);
                p = s_cmdline;
            }
        }
        hist_add(p);

        str_copy(s_workbuf, p, GREP_CMD_MAX);
        argc = tokenize(s_workbuf, s_argv, MAX_ARGS);
        if (argc == 0) {
            continue;
        }
        if (str_ieq(s_argv[0], "quit") || str_ieq(s_argv[0], "exit")) {
            break;
        }
        if (str_ieq(s_argv[0], "help") || str_ieq(s_argv[0], "?")) {
            con_pager_reset();
            print_usage(1);
            continue;
        }
        if (str_ieq(s_argv[0], "ver") || str_ieq(s_argv[0], "version")) {
            print_version();
            continue;
        }
        if (str_ieq(s_argv[0], "history")) {
            con_pager_reset();
            for (i = 0; i < g_hist_count; i++) {
                con_puts("  ");
                con_put_u16((u16)(i + 1));
                con_puts("  ");
                con_putln(g_hist[i]);
            }
            continue;
        }
        if (str_ieq(s_argv[0], "drives")) {
            con_pager_reset();
            cpm_list_drives();
            continue;
        }
        if (str_ieq(s_argv[0], "cd")) {
            handle_cd(argc > 1 ? s_argv[1] : "");
            continue;
        }
        if (str_ieq(s_argv[0], "pager")) {
            if (argc > 1 && str_ieq(s_argv[1], "on")) {
                g_pager_enabled = 1;
            } else if (argc > 1 && str_ieq(s_argv[1], "off")) {
                g_pager_enabled = 0;
            }
            con_puts("Pager: ");
            con_putln(g_pager_enabled ? "ON" : "OFF");
            continue;
        }
        if (str_ieq(s_argv[0], "align")) {
            if (argc > 1 && str_ieq(s_argv[1], "on")) {
                s_repl_align = 1;
            } else if (argc > 1 && str_ieq(s_argv[1], "off")) {
                s_repl_align = 0;
            }
            con_puts("Align (<file>:<line>: col 24): ");
            con_putln(s_repl_align ? "ON" : "OFF");
            continue;
        }
        if (str_ieq(s_argv[0], "unit")) {
            if (argc > 1) {
                const char *up = s_argv[1];
                if (!parse_u8_num(&up, &uval) || *up || uval < 1 || uval > 7) {
                    con_putln("Invalid HBIOS Char Unit (1..7)");
                    continue;
                }
                s_net_unit = uval;
            }
            con_puts("CP/NET HBIOS Char Unit: ");
            con_put_u16(s_net_unit);
            con_putc('\n');
            continue;
        }
        if (str_ieq(s_argv[0], "fat")) {
            con_pager_reset();
            if (argc > 1) {
                const char *fp = s_argv[1];
                if (ch_upper(*fp) == 'U') {
                    fp++;
                }
                if (parse_u8_num(&fp, &uval) && uval <= 7) {
                    fat_probe_units(uval);
                } else {
                    con_putln("Usage: fat [0..7]");
                }
            } else {
                fat_probe_units(0xFF);
            }
            continue;
        }
        if (str_ieq(s_argv[0], "net")) {
            con_pager_reset();
            if (argc > 1) {
                const char *np2 = s_argv[1];
                if (parse_u8_num(&np2, &uval) && !*np2
                    && uval >= 1 && uval <= 7) {
                    s_net_unit = uval;
                } else {
                    con_putln("Usage: net [1..7]");
                    continue;
                }
            }
            con_spin_begin();
            net_probe_unit(s_net_unit);
            con_spin_end();
            continue;
        }

        exec_grep_args(argc, s_argv, 0);
    }
}

int main(void)
{
    u8 raw_len;
    u8 i, argc;

    s_orig_drv = cpm_get_cur_drive();
    s_orig_usr = cpm_get_cur_user();

    /* Read CP/M 2.2 CCP command tail at 0080H */
    raw_len = *((u8 *)0x0080);
    if (raw_len > 127) {
        raw_len = 127;
    }
    for (i = 0; i < raw_len; i++) {
        s_cmdline[i] = ((char *)0x0081)[i];
    }
    s_cmdline[raw_len] = 0;

    str_copy(s_workbuf, s_cmdline, GREP_CMD_MAX);
    argc = tokenize(s_workbuf, s_argv, MAX_ARGS);

    if (argc == 0) {
        run_interactive();
    } else if (argc == 1 && (str_ieq(s_argv[0], "-I")
                             || str_ieq(s_argv[0], "--INTERACTIVE"))) {
        run_interactive();
    } else if (argc == 1 && (str_ieq(s_argv[0], "-V")
                             || str_ieq(s_argv[0], "--VERSION"))) {
        print_version();
    } else if (argc == 1 && (str_ieq(s_argv[0], "-H")
                             || str_ieq(s_argv[0], "--HELP")
                             || str_ieq(s_argv[0], "/?"))) {
        print_usage(0);
    } else {
        g_pager_enabled = 0;
        exec_grep_args(argc, s_argv, 1);
    }

    /* Always restore original CP/M drive and user area */
    cpm_set_drive(s_orig_drv);
    cpm_set_user(s_orig_usr);
    return 0;
}
