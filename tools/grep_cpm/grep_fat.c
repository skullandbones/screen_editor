/*---------------------------------------------------------------------------/
/  grep_fat.c - Read-only RomWBW HBIOS FAT12/16/32 scanner (U2 SD / U4 CF)
/---------------------------------------------------------------------------*/

#include "grep_cpm.h"
#include "ffconf.h"
#include "ff.h"
#include "diskio.h"

extern void set_hbios_disk_unit(unsigned char unit);

/* Compact ASCII LFN helpers for FF_USE_LFN == 1 (avoids 1.95 MB ffunicode.c) */
WCHAR ff_oem2uni(WCHAR oem, WORD cp)
{
    (void)cp;
    return (oem < 0x80U) ? oem : (WCHAR)'?';
}

WCHAR ff_uni2oem(DWORD uni, WORD cp)
{
    (void)cp;
    return (uni < 0x80UL) ? (WCHAR)uni : (WCHAR)'?';
}

DWORD ff_wtoupper(DWORD uni)
{
    if (uni >= (DWORD)'a' && uni <= (DWORD)'z') {
        return uni - 32UL;
    }
    return uni;
}

static u8 s_hb_ok;
static u8 s_hb_unit;
static u8 s_hb_stat;

/* Probe RomWBW HBIOS disk readiness via DIOSTATUS (0x10) */
static u8 fat_hbios_ready(u8 unit)
{
    s_hb_unit = unit;
    s_hb_stat = 1;
#asm
    ld   a, (_s_hb_unit)
    ld   c, a
    ld   b, 10h          ; BF_DIOSTATUS
    call 0fff0h
    jr   nz, gf_dio_no
    xor  a
    ld   (_s_hb_stat), a
    jr   gf_dio_end
gf_dio_no:
    ld   a, 1
    ld   (_s_hb_stat), a
gf_dio_end:
#endasm
    return (s_hb_stat == 0);
}

static FATFS   s_fatfs;
static FIL     s_fil;
static DIR     s_dir;
static FILINFO s_fno;

static const char *fat_type_name(u8 ft)
{
    if (ft == FS_FAT12) return "FAT12";
    if (ft == FS_FAT16) return "FAT16";
    if (ft == FS_FAT32) return "FAT32";
    return "FAT";
}

u8 fat_probe_units(u8 only_unit)
{
    u8 u, lo, hi;
    u8 found = 0;

    lo = (only_unit <= 7) ? only_unit : 0;
    hi = (only_unit <= 7) ? only_unit : 7;

    for (u = lo; u <= hi; u++) {
        con_puts("U");
        con_put_u16(u);
        con_puts(": ");
        if (!fat_hbios_ready(u)) {
            con_putln("not ready");
            continue;
        }
        set_hbios_disk_unit(u);
        if (f_mount(&s_fatfs, "", 1) == FR_OK) {
            con_puts("FAT ready (");
            con_puts(fat_type_name(s_fatfs.fs_type));
            con_putln(")");
            f_mount(0, "", 0);
            found = 1;
        } else {
            con_putln("ready (no FAT filesystem)");
        }
    }
    return found;
}

static void join_fat_path(const char *dir, const char *name,
                          char *out, u16 maxsz)
{
    u16 i = 0;
    const char *p = dir;

    while (*p && i + 1 < maxsz) {
        out[i++] = *p++;
    }
    if (i > 0 && out[i - 1] != '/' && i + 1 < maxsz) {
        out[i++] = '/';
    }
    p = name;
    while (*p && i + 1 < maxsz) {
        out[i++] = *p++;
    }
    out[i] = 0;
}

static void format_fat_label(u8 unit, const char *path, char *out)
{
    u16 i = 0;
    out[i++] = 'U';
    out[i++] = (char)('0' + unit);
    out[i++] = ':';
    if (path[0] != '/') {
        out[i++] = '/';
    }
    str_copy(out + i, path, (u16)(GREP_PATH_MAX - i));
}

static void scan_fat_file(GrepOpts *o, u8 unit, const char *fpath)
{
    char label[GREP_PATH_MAX];
    UINT br;

    format_fat_label(unit, fpath, label);
    grep_stream_begin(o, label);
    if (grep_stream_done()) {
        grep_stream_end(o);
        return;
    }
    if (f_open(&s_fil, fpath, FA_READ) == FR_OK) {
        while (!grep_stream_done() && !o->aborted) {
            br = 0;
            if (f_read(&s_fil, g_work.fat.iobuf, sizeof(g_work.fat.iobuf),
                       &br) != FR_OK || br == 0) {
                break;
            }
            grep_stream_feed(o, g_work.fat.iobuf, (u16)br);
        }
        f_close(&s_fil);
    }
    grep_stream_end(o);
}

/* Scan FAT spec: U<0-7>:[dir/][pattern] */
u8 fat_scan_spec(GrepOpts *o, const char *spec)
{
    u8 unit = (u8)(spec[1] - '0');
    const char *rest = spec + 3;
    const char *slash = 0;
    const char *p;
    char start_dir[FAT_DIR_MAX];
    char pat[48];
    char full[GREP_PATH_MAX];
    u8 q_head = 0, q_tail = 0;
    u8 has_wild_pat = 0;
    FRESULT fr;

    if (!fat_hbios_ready(unit)) {
        con_puts("grep: HBIOS disk unit U");
        con_put_u16(unit);
        con_putln(": not ready");
        return 0;
    }
    set_hbios_disk_unit(unit);
    con_spin_tick();
    fr = f_mount(&s_fatfs, "", 1);
    if (fr != FR_OK) {
        con_puts("grep: cannot mount FAT on U");
        con_put_u16(unit);
        con_puts(": (FR=");
        con_put_u16((u16)fr);
        con_putln(")");
        return 0;
    }

    /* Split rest into directory prefix and filename/wildcard pattern */
    for (p = rest; *p; p++) {
        if (*p == '/' || *p == '\\') {
            slash = p;
        }
    }
    if (slash) {
        u16 dlen = (u16)(slash - rest);
        u16 i = 0;
        if (dlen == 0) {
            str_copy(start_dir, "/", FAT_DIR_MAX);
        } else {
            if (rest[0] != '/') {
                start_dir[i++] = '/';
            }
            while (i + 1 < FAT_DIR_MAX && (u16)(rest - (spec + 3)) < dlen) {
                char c = *rest++;
                start_dir[i++] = (c == '\\') ? '/' : c;
            }
            start_dir[i] = 0;
        }
        str_copy(pat, slash + 1, sizeof(pat));
    } else {
        str_copy(start_dir, "/", FAT_DIR_MAX);
        str_copy(pat, rest, sizeof(pat));
    }
    if (!pat[0]) {
        str_copy(pat, "*", sizeof(pat));
    }
    for (p = pat; *p; p++) {
        if (*p == '*' || *p == '?') {
            has_wild_pat = 1;
            break;
        }
    }

    /* Fast path: exact non-wildcard file (or directory when -r) */
    if (!has_wild_pat && !o->recursive) {
        join_fat_path(start_dir, pat, full, sizeof(full));
        if (f_stat(full, &s_fno) == FR_OK) {
            if (s_fno.fattrib & AM_DIR) {
                str_copy(start_dir, full, FAT_DIR_MAX);
                str_copy(pat, "*", sizeof(pat));
            } else {
                scan_fat_file(o, unit, full);
                f_mount(0, "", 0);
                return 1;
            }
        }
    }

    str_copy(g_work.fat.qdirs[q_tail++], start_dir, FAT_DIR_MAX);

    while (q_head < q_tail && !o->aborted) {
        char cur[FAT_DIR_MAX];
        str_copy(cur, g_work.fat.qdirs[q_head++], FAT_DIR_MAX);
        if (f_opendir(&s_dir, cur) != FR_OK) {
            continue;
        }
        while (!o->aborted) {
            if (con_check_abort()) {
                o->aborted = 1;
                break;
            }
            if (f_readdir(&s_dir, &s_fno) != FR_OK || s_fno.fname[0] == 0) {
                break;
            }
            con_spin_tick_div();
            if (s_fno.fname[0] == '.'
                && (s_fno.fname[1] == 0
                    || (s_fno.fname[1] == '.' && s_fno.fname[2] == 0))) {
                continue;
            }
            join_fat_path(cur, s_fno.fname, full, sizeof(full));
            if (s_fno.fattrib & AM_DIR) {
                if (o->recursive && q_tail < FAT_Q_MAX) {
                    str_copy(g_work.fat.qdirs[q_tail++], full, FAT_DIR_MAX);
                }
            } else if (wild_match(pat, s_fno.fname)) {
                scan_fat_file(o, unit, full);
            }
        }
        f_closedir(&s_dir);
    }

    f_mount(0, "", 0);
    s_hb_ok = 1;
    return s_hb_ok;
}
