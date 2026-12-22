/*---------------------------------------------------------------------------/
/  grep_bdos.c - CP/M 2.2/3.0 BDOS multi-drive and multi-user file scanner
/---------------------------------------------------------------------------*/

#include "grep_cpm.h"

static u8 s_dma[128];
static u8 s_fcb[36];
static u8 s_probe_drv;
static u8 s_probe_ok;

u8 cpm_get_cur_drive(void)
{
    return (u8)(bdos_raw(25, 0) & 0x0F);
}

u8 cpm_get_cur_user(void)
{
    return (u8)(bdos_raw(32, 0x00FF) & 0x0F);
}

void cpm_set_drive(u8 drv)
{
    bdos_raw(14, (u16)(drv & 0x0F));
}

void cpm_set_user(u8 usr)
{
    bdos_raw(32, (u16)(usr & 0x0F));
}

/* Safely probe CP/M BIOS SELDSK (WBOOT + 18H) without triggering BDOS
 * "Select" warm-boot errors; always restores current active BIOS disk. */
u8 cpm_drive_exists(u8 drv)
{
    if (drv > 15) {
        return 0;
    }
    s_probe_drv = drv;
    s_probe_ok = 0;
#asm
    ld   a, (_s_probe_drv)
    ld   b, a
    ld   hl, (0001h)       ; WBOOT (BIOS + 03H)
    ld   de, 0018h         ; Offset to BIOS SELDSK (+1BH)
    add  hl, de
    push hl                ; Save SELDSK vector
    ld   c, b
    ld   e, 0
    call gbd_call_hl       ; HL = DPH ptr or 0000H if unmounted
    ld   a, h
    or   l
    pop  hl                ; Restore SELDSK vector
    push af                ; Save Z result
    push hl
    ld   c, 25             ; BDOS Get Current Disk
    call 0005h
    ld   c, a
    ld   e, 1              ; Previously logged disk
    pop  hl
    call gbd_call_hl       ; Restore original BIOS disk
    pop  af
    jr   z, gbd_drv_no
    ld   a, 1
    ld   (_s_probe_ok), a
    jr   gbd_drv_done
gbd_call_hl:
    jp   (hl)
gbd_drv_no:
    xor  a
    ld   (_s_probe_ok), a
gbd_drv_done:
#endasm
    return s_probe_ok;
}

void cpm_list_drives(void)
{
    u8 d;
    u8 cur_d = cpm_get_cur_drive();
    u8 cur_u = cpm_get_cur_user();

    con_puts("Mounted CP/M drives:");
    for (d = 0; d < 16; d++) {
        if (cpm_drive_exists(d)) {
            con_putc(' ');
            con_putc((char)('A' + d));
            con_putc(':');
        }
    }
    con_puts("  (current: ");
    con_putc((char)('A' + cur_d));
    con_put_u16(cur_u);
    con_putln(":)");
}

static void build_fcb11(const char *pat, u8 *out11)
{
    u8 i = 0;
    const char *p = pat;

    for (i = 0; i < 11; i++) {
        out11[i] = ' ';
    }
    i = 0;
    while (*p && *p != '.' && i < 8) {
        if (*p == '*') {
            while (i < 8) {
                out11[i++] = '?';
            }
            while (*p && *p != '.') {
                p++;
            }
            break;
        }
        out11[i++] = (u8)ch_upper(*p++);
    }
    while (*p && *p != '.') {
        p++;
    }
    if (*p == '.') {
        p++;
        i = 0;
        while (*p && i < 3) {
            if (*p == '*') {
                while (i < 3) {
                    out11[8 + i++] = '?';
                }
                break;
            }
            out11[8 + i++] = (u8)ch_upper(*p++);
        }
    } else {
        /* If pattern had trailing '*' without dot (e.g. "*"), match all ext */
        if (pat[0] == '*' && pat[1] == 0) {
            out11[8] = '?';
            out11[9] = '?';
            out11[10] = '?';
        }
    }
}

static void fcb11_to_str(const u8 *f11, char *out)
{
    u8 i, j = 0;
    for (i = 0; i < 8; i++) {
        u8 c = (u8)(f11[i] & 0x7F);
        if (c != ' ') {
            out[j++] = (char)c;
        }
    }
    if ((f11[8] & 0x7F) != ' ') {
        out[j++] = '.';
        for (i = 8; i < 11; i++) {
            u8 c = (u8)(f11[i] & 0x7F);
            if (c != ' ') {
                out[j++] = (char)c;
            }
        }
    }
    out[j] = 0;
}

static u8 name_in_list(const u8 *n11, u16 count)
{
    u16 i;
    u8 j;
    for (i = 0; i < count; i++) {
        for (j = 0; j < 11; j++) {
            if (g_work.cpm_dirs[i][j] != (u8)(n11[j] & 0x7F)) {
                break;
            }
        }
        if (j == 11) {
            return 1;
        }
    }
    return 0;
}

static void format_cpm_label(u8 drv, u8 usr, u8 show_du,
                             const u8 *f11, char *label)
{
    u8 p = 0;
    if (show_du) {
        label[p++] = (char)('A' + drv);
        if (usr >= 10) {
            label[p++] = '1';
            label[p++] = (char)('0' + (usr - 10));
        } else {
            label[p++] = (char)('0' + usr);
        }
        label[p++] = ':';
    }
    fcb11_to_str(f11, label + p);
}

static u8 scan_drive_user(GrepOpts *o, u8 drv, u8 usr,
                          const u8 *pat11, u8 show_du)
{
    u16 count = 0;
    u16 idx;
    u8 i, res;
    char label[24];

    cpm_set_drive(drv);
    cpm_set_user(usr);
    con_spin_tick();
    bdos_raw(26, (u16)s_dma);

    for (i = 0; i < 36; i++) {
        s_fcb[i] = 0;
    }
    for (i = 0; i < 11; i++) {
        s_fcb[1 + i] = pat11[i];
    }

    res = bdos_raw(17, (u16)s_fcb);
    while (res <= 3 && count < CPM_MAX_FILES) {
        u8 *ent = s_dma + ((u16)res * 32U);
        con_spin_tick_div();
        if (!name_in_list(ent + 1, count)) {
            for (i = 0; i < 11; i++) {
                g_work.cpm_dirs[count][i] = (u8)(ent[1 + i] & 0x7F);
            }
            count++;
        }
        res = bdos_raw(18, (u16)s_fcb);
    }

    for (idx = 0; idx < count && !o->aborted; idx++) {
        format_cpm_label(drv, usr, show_du, g_work.cpm_dirs[idx], label);
        grep_stream_begin(o, label);
        if (grep_stream_done()) {
            grep_stream_end(o);
            continue;
        }
        for (i = 0; i < 36; i++) {
            s_fcb[i] = 0;
        }
        for (i = 0; i < 11; i++) {
            s_fcb[1 + i] = g_work.cpm_dirs[idx][i];
        }
        if (bdos_raw(15, (u16)s_fcb) <= 3) {
            bdos_raw(26, (u16)s_dma);
            while (!grep_stream_done() && !o->aborted) {
                if (bdos_raw(20, (u16)s_fcb) != 0) {
                    break;
                }
                grep_stream_feed(o, s_dma, 128);
            }
            bdos_raw(16, (u16)s_fcb);
        }
        grep_stream_end(o);
    }
    return 1;
}

static u8 parse_u8_inline(const char **pp, u8 *out)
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

/* Scan CP/M target spec: [DU:]<filepat> combined with -d / -u masks */
u8 cpm_scan_spec(GrepOpts *o, const char *spec)
{
    u8 saved_d = cpm_get_cur_drive();
    u8 saved_u = cpm_get_cur_user();
    u16 dmask = o->drv_mask;
    u16 umask = o->usr_mask;
    const char *colon = 0;
    const char *fpat = spec;
    const char *p;
    u8 pat11[11];
    u8 d, u;
    u8 show_du = 0;
    u8 multi_d = 0;
    u8 multi_u = 0;

    for (p = spec; *p; p++) {
        if (*p == ':') {
            colon = p;
            break;
        }
    }
    if (colon) {
        u16 sp_d = 0;
        u16 sp_u = 0;
        p = spec;
        if (ch_upper(*p) >= 'A' && ch_upper(*p) <= 'P') {
            u8 d1 = (u8)(ch_upper(*p++) - 'A');
            if (*p == '-' && ch_upper(p[1]) >= 'A' && ch_upper(p[1]) <= 'P') {
                u8 d2 = (u8)(ch_upper(p[1]) - 'A');
                p += 2;
                if (d2 < d1) {
                    u8 t = d1; d1 = d2; d2 = t;
                }
                for (d = d1; d <= d2; d++) {
                    sp_d |= (u16)(1U << d);
                }
            } else {
                sp_d = (u16)(1U << d1);
            }
        }
        if (p < colon && *p >= '0' && *p <= '9') {
            u8 u1 = 0, u2 = 0;
            if (parse_u8_inline(&p, &u1) && u1 <= 15) {
                if (*p == '-' && parse_u8_inline(&(++p), &u2) && u2 <= 15) {
                    if (u2 < u1) {
                        u8 t = u1; u1 = u2; u2 = t;
                    }
                    for (u = u1; u <= u2; u++) {
                        sp_u |= (u16)(1U << u);
                    }
                } else {
                    sp_u = (u16)(1U << u1);
                }
            }
        }
        if (sp_d) {
            dmask = sp_d;
        }
        if (sp_u) {
            umask = sp_u;
        }
        fpat = colon + 1;
        if (!*fpat) {
            fpat = "*.*";
        }
        show_du = 1;
    }

    if (dmask == 0) {
        dmask = (u16)(1U << saved_d);
    }
    if (umask == 0) {
        umask = (u16)(1U << saved_u);
    }

    /* Count bits to decide whether to prefix D<U>: on output */
    for (d = 0; d < 16; d++) {
        if (dmask & (u16)(1U << d)) multi_d++;
        if (umask & (u16)(1U << d)) multi_u++;
    }
    if (multi_d > 1 || multi_u > 1 || dmask != (u16)(1U << saved_d)
        || umask != (u16)(1U << saved_u)) {
        show_du = 1;
        if (o->force_hdr == 0) {
            o->show_hdr = 1;
        }
    }

    build_fcb11(fpat, pat11);

    for (d = 0; d < 16 && !o->aborted; d++) {
        if (!(dmask & (u16)(1U << d))) {
            continue;
        }
        if (!cpm_drive_exists(d)) {
            if (multi_d == 1) {
                con_puts("grep: CP/M drive ");
                con_putc((char)('A' + d));
                con_putln(": not mounted");
            }
            continue;
        }
        for (u = 0; u < 16 && !o->aborted; u++) {
            if (!(umask & (u16)(1U << u))) {
                continue;
            }
            scan_drive_user(o, d, u, pat11, show_du);
        }
    }

    cpm_set_drive(saved_d);
    cpm_set_user(saved_u);
    return 1;
}
