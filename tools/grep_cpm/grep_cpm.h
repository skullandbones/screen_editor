/*---------------------------------------------------------------------------/
/  grep_cpm.h - Shared interfaces for GREP.COM (CP/M, FAT U2/U4, CP/NET)
/---------------------------------------------------------------------------*/

#ifndef GREP_CPM_H
#define GREP_CPM_H

typedef unsigned char  u8;
typedef unsigned short u16;
typedef unsigned long  u32;

#define GREP_LINE_MAX    256
#define GREP_PAT_MAX     96
#define GREP_PATH_MAX    96
#define GREP_CMD_MAX     128
#define GREP_HIST_MAX    16
#define GREP_PAGER_ROWS  22

/* Special key codes returned by con_getkey() */
#define KEY_NONE   0x00
#define KEY_BS     0x08
#define KEY_ENTER  0x0D
#define KEY_ESC    0x1B
#define KEY_CTRL_A 0x01
#define KEY_CTRL_B 0x02
#define KEY_CTRL_C 0x03
#define KEY_CTRL_D 0x04
#define KEY_CTRL_E 0x05
#define KEY_CTRL_F 0x06
#define KEY_CTRL_K 0x0B
#define KEY_CTRL_N 0x0E
#define KEY_CTRL_P 0x10
#define KEY_CTRL_U 0x15
#define KEY_UP     0x81
#define KEY_DOWN   0x82
#define KEY_RIGHT  0x83
#define KEY_LEFT   0x84
#define KEY_HOME   0x85
#define KEY_END    0x86
#define KEY_DEL    0x87

typedef struct {
    char pat[GREP_PAT_MAX];
    u8   fixed;          /* -F: fixed string search */
    u8   icase;          /* -i: case-insensitive */
    u8   linenum;        /* -n: print 1-based line numbers */
    u8   invert;         /* -v: invert match */
    u8   count_only;     /* -c: print per-file match count */
    u8   files_only;     /* -l: print matching filenames only */
    u8   recursive;      /* -r: recurse subdirectories (FAT / CP/NET) */
    u8   quiet;          /* -q: suppress match output */
    u8   text_all;       /* -a: scan binary files too */
    u8   align;          /* -T: pad <file>:<line>: to col 24 / 8-col tab */
    u8   force_hdr;      /* 0=auto, 1=always (-H), 2=never (-h) */
    u8   show_hdr;       /* Computed per command (multi-file vs single) */
    u8   net_unit;       /* HBIOS Char Unit for CP/NET (1..7, default 1) */
    u16  drv_mask;       /* Bitmask of CP/M drives A..P (-d); 0=unset */
    u16  usr_mask;       /* Bitmask of CP/M users 0..15 (-u); 0=unset */
    u16  total_matches;  /* Total matching lines across command */
    u16  files_scanned;  /* Files scanned in command */
    u16  files_matched;  /* Files with >= 1 match */
    u8   aborted;        /* Set to 1 on ESC/Ctrl+C or pager 'q' */
} GrepOpts;

#define CPM_MAX_FILES    256
#define FAT_Q_MAX        24
#define FAT_DIR_MAX      64
#define NET_MAX_FILES    96
#define NET_Q_MAX        16
#define NET_PATH_MAX     48

typedef union {
    u8 cpm_dirs[CPM_MAX_FILES][11];
    struct {
        char qdirs[FAT_Q_MAX][FAT_DIR_MAX];
        u8   iobuf[512];
    } fat;
    struct {
        u8   nf[NET_MAX_FILES][11];
        char nq[NET_Q_MAX][NET_PATH_MAX];
    } net;
} GrepWorkUnion;

extern GrepWorkUnion g_work;

/* Console / BDOS I/O & Pager (grep_io.c) */
extern u8 g_pager_enabled;
extern u8 g_pager_line;
extern u8 g_aborted;
extern char g_hist[GREP_HIST_MAX][GREP_CMD_MAX];
extern u8 g_hist_count;

u8   bdos_raw(u8 fn, u16 de);
void hist_add(const char *line);
void con_putc(char c);
void con_puts(const char *s);
void con_putln(const char *s);
void con_put_u16(u16 v);
u8   con_put_u32(u32 v);
void con_pager_reset(void);
void con_spin_begin(void);
void con_spin_tick(void);
void con_spin_tick_div(void);
void con_spin_clear(void);
void con_spin_end(void);
u8   con_check_abort(void);
u8   con_getkey(void);
u8   con_readline(const char *prompt, char *buf, u8 maxlen);

/* Compact string helpers (grep_io.c) */
u16  str_len(const char *s);
char ch_upper(char c);
char ch_lower(char c);
u8   str_ieq(const char *a, const char *b);
void str_copy(char *dst, const char *src, u16 maxsz);
u8   wild_match(const char *pat, const char *str);

/* Pattern & streaming line scanner (grep_match.c) */
u8   grep_is_bin_ext(const char *name);
u8   grep_match_line(const GrepOpts *o, const char *line, u16 len);
void grep_stream_begin(GrepOpts *o, const char *label);
void grep_stream_feed(GrepOpts *o, const u8 *buf, u16 len);
u8   grep_stream_done(void);
void grep_stream_end(GrepOpts *o);

/* CP/M BDOS backend (grep_bdos.c) */
u8   cpm_get_cur_drive(void);
u8   cpm_get_cur_user(void);
void cpm_set_drive(u8 drv);
void cpm_set_user(u8 usr);
u8   cpm_drive_exists(u8 drv);
void cpm_list_drives(void);
u8   cpm_scan_spec(GrepOpts *o, const char *spec);

/* RomWBW HBIOS FAT U2/U4 backend (grep_fat.c) */
u8   fat_probe_units(u8 only_unit);
u8   fat_scan_spec(GrepOpts *o, const char *spec);

/* Clean-room CP/NET 1.2 HBIOS Serial backend (grep_net.c) */
u8   net_probe_unit(u8 unit);
u8   net_scan_spec(GrepOpts *o, const char *spec);

#endif /* GREP_CPM_H */
