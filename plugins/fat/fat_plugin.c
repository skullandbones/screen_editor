/*---------------------------------------------------------------------------/
/  FATFS.PRL - FAT Filesystem Plugin for SE.COM (RomWBW CP/M)
/---------------------------------------------------------------------------*/

#include "fat_plugin.h"
#include "../ver_gen/ver_cpm_fatfs.h"

static FATFS     s_fs;
static FIL       s_fil;
static DIR       s_dir;
static FILINFO   s_fno;

static char          s_line_buf[256];
static char          s_read_chunk[256];
static FIL           s_vfs_stream_fil;
static unsigned char s_vfs_stream_open = 0;

/*---------------------------------------------------------------------------/
/ Terminal & VT100 Utility Routines
/---------------------------------------------------------------------------*/

static void host_print(const char *s) {
    while (*s) {
        host_putc(*s++);
    }
}

static void host_print_num(unsigned int n) {
    char buf[7];
    int i = 0;
    if (n == 0) {
        host_putc('0');
        return;
    }
    while (n > 0) {
        buf[i++] = (char)('0' + (n % 10));
        n /= 10;
    }
    while (i > 0) {
        host_putc(buf[--i]);
    }
}

static void vt_cursor(int row, int col) {
    host_print("\x1b[");
    host_print_num(row);
    host_putc(';');
    host_print_num(col);
    host_putc('H');
}

static const char s_border_48[] =
    "+------------------------------------------------+";
static const char s_empty_48[] =
    "|                                                |";

static void print_box_line(int row, int col, const char *s) {
    vt_cursor(row, col);
    host_print(s);
}

/* Non-blocking debounce poll (~35 ms at 7.37 MHz across Far trampoline) */
static unsigned char wait_esc_follow(void) {
    unsigned int i;
    for (i = 0; i < 400; i++) {
        if (host_check_key()) {
            return 1;
        }
    }
    return 0;
}

/* Read key with ESC/CSI/SS3 UART-jitter debounce & tail draining.
 * Returns 0x1B for standalone ESC, 0 for swallowed CSI/SS3 sequences.
 */
static int read_key_hygienic(void) {
    int key = (unsigned char)host_get_key();
    if (key == 0x1B && wait_esc_follow()) {
        unsigned char b = (unsigned char)host_get_key();
        unsigned char n;
        if (b == '[') {
            for (n = 0; n < 16; n++) {
                if (!wait_esc_follow()) {
                    break;
                }
                b = (unsigned char)host_get_key();
                if (b >= 0x40 && b <= 0x7E) {
                    break;
                }
            }
        } else if (b == 'O') {
            if (wait_esc_follow()) {
                (void)host_get_key();
            }
        }
        return 0;
    }
    return key;
}

/*---------------------------------------------------------------------------/
/ Action 1: About Screen (CAP_HAS_ABOUT)
/---------------------------------------------------------------------------*/

int fat_plugin_about(void) {
    int rows = (int)host_get_rows();
    int cols = (int)host_get_cols();
    int top_row = ((rows - 15) / 2) + 1;
    int left_col = ((cols - 50) / 2) + 1;
    int r = top_row;

    print_box_line(r++, left_col, s_border_48);
    print_box_line(r++, left_col,
        "|          FAT Filesystem Plugin v" SE_CPM_PLUG_VER_FATFS_STR
        "          |");
    print_box_line(r++, left_col,
        "|        Compatible with SE.COM >= v0.9.7        |");
    print_box_line(r++, left_col, s_border_48);
    print_box_line(r++, left_col,
        "| Features:                                      |");
    print_box_line(r++, left_col,
        "|  - FAT12 / FAT16 / FAT32 Filesystem Support    |");
    print_box_line(r++, left_col,
        "|  - Direct SD Card & CF Access via RomWBW HBIOS |");
    print_box_line(r++, left_col,
        "|  - MBR Partition Auto-Detection                |");
    print_box_line(r++, left_col,
        "|  - Seamless Editor Text Import and Export      |");
    print_box_line(r++, left_col, s_empty_48);
    print_box_line(r++, left_col,
        "| Engine: Elm-Chan FatFs R0.15 (1-Clause BSD)    |");
    print_box_line(r++, left_col,
        "| Driver: RomWBW HBIOS by Dean Jenkins           |");
    print_box_line(r++, left_col, s_border_48);
    print_box_line(r++, left_col,
        "|           Press any key to continue            |");
    print_box_line(r++, left_col, s_border_48);

    (void)read_key_hygienic();
    return PLUG_RET_CLEAN;
}

/*---------------------------------------------------------------------------/
/ Action 2: Configuration Screen (CAP_HAS_CONFIG)
/---------------------------------------------------------------------------*/

int fat_plugin_config(void) {
    int rows = (int)host_get_rows();
    int cols = (int)host_get_cols();
    int top_row = ((rows - 11) / 2) + 1;
    int left_col = ((cols - 50) / 2) + 1;

    while (1) {
        unsigned char cur_unit = get_hbios_disk_unit();
        int key;
        int r = top_row;

        print_box_line(r++, left_col, s_border_48);
        print_box_line(r++, left_col,
            "|           FAT Plugin Configuration             |");
        print_box_line(r++, left_col, s_border_48);
        vt_cursor(r++, left_col);
        host_print("| Current HBIOS Disk Unit: [ Unit ");
        host_print_num(cur_unit);
        host_print(" ]             |");
        print_box_line(r++, left_col, s_empty_48);
        print_box_line(r++, left_col,
            "|  [0] Unit 0 (Primary CF/IDE)  [1] Unit 1 (SD)  |");
        print_box_line(r++, left_col,
            "|  [2] Unit 2 (Secondary IDE)   [3] Unit 3 (Ext) |");
        print_box_line(r++, left_col,
            "|  [4] Unit 4 (RC2014 SD0)      [5..7] Extended  |");
        print_box_line(r++, left_col, s_empty_48);
        print_box_line(r++, left_col,
            "|     Select [0-7] to change    [ESC]=Cancel     |");
        print_box_line(r++, left_col, s_border_48);

        key = read_key_hygienic();
        if (key >= '0' && key <= '7') {
            set_hbios_disk_unit((unsigned char)(key - '0'));
        } else if (key == 0x1B) {
            break;
        }
    }
    return PLUG_RET_CLEAN;
}


/*---------------------------------------------------------------------------/
/ File Importer: Streams FAT file lines into SE.COM document
/---------------------------------------------------------------------------*/

static int vfs_load_file(FatVfsRequest *req) {
    FRESULT fr;
    UINT    br;
    unsigned int line_num = 0;
    unsigned int line_pos = 0;
    UINT i;

    fr = f_open(&s_fil, req->path, FA_READ);
    if (fr != FR_OK) {
        req->count = 0;
        req->status = (fr == FR_NO_FILE || fr == FR_NO_PATH) ?
                      VFS_STAT_NOT_FOUND : VFS_STAT_DISK_ERR;
        return (int)req->status;
    }

    /* Reset host editor buffer before streaming lines */
    host_clear_document();

    while (1) {
        fr = f_read(&s_fil, s_read_chunk, sizeof(s_read_chunk), &br);
        if (fr != FR_OK || br == 0) break;

        for (i = 0; i < br; i++) {
            char ch = s_read_chunk[i];
            if (ch == 0x1A) break; /* CP/M EOF marker */

            if (ch == '\r') {
                continue; /* Skip CR, handle on LF */
            } else if (ch == '\n') {
                /* Commit accumulated line */
                s_line_buf[line_pos] = '\0';
                host_commit_line(line_num++, s_line_buf, line_pos);
                line_pos = 0;
            } else {
                if (line_pos < sizeof(s_line_buf) - 1) {
                    s_line_buf[line_pos++] = ch;
                }
            }
        }
        if (i < br && s_read_chunk[i] == 0x1A) break;
    }

    /* Commit final line if file ended without trailing newline */
    if (line_pos > 0 || line_num == 0) {
        s_line_buf[line_pos] = '\0';
        host_commit_line(line_num++, s_line_buf, line_pos);
    }

    f_close(&s_fil);
    req->count = line_num;
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}



static int vfs_save_range(FatVfsRequest *req, unsigned int start,
                          unsigned int end) {
    FRESULT fr;
    UINT    bw;
    unsigned int total = host_get_total_lines();
    unsigned int i;
    unsigned int count = 0;

    fr = f_open(&s_fil, req->path, FA_CREATE_ALWAYS | FA_WRITE);
    if (fr != FR_OK) {
        req->count = 0;
        req->status = (fr == FR_WRITE_PROTECTED) ?
                      VFS_STAT_READ_ONLY : VFS_STAT_DISK_ERR;
        return (int)req->status;
    }

    if (total > 0) {
        if (start >= total) start = total - 1;
        if (end >= total) end = total - 1;
        if (start > end) start = end;

        for (i = start; i <= end; i++) {
            unsigned int len = host_checkout_line(i, s_line_buf);
            if (len > 0) {
                fr = f_write(&s_fil, s_line_buf, len, &bw);
                if (fr != FR_OK) break;
            }
            fr = f_write(&s_fil, "\r\n", 2, &bw);
            if (fr != FR_OK) break;
            count++;
        }
    }

    f_close(&s_fil);
    req->count = count;
    if (fr != FR_OK) {
        req->status = VFS_STAT_DISK_ERR;
        return VFS_STAT_DISK_ERR;
    }
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

/*---------------------------------------------------------------------------/
/ Action 0: Main Execution
/---------------------------------------------------------------------------*/

int fat_plugin_run(void) {
    /* Bug 2.1.35: Standalone modal file manager deprecated in favor of
     * native SE.COM Open File screen. Action 0 returns clean.
     */
    return PLUG_RET_CLEAN;
}

/*---------------------------------------------------------------------------/
/ Action 3: Headless VFS Dispatcher (CAP_HAS_VFS)
/---------------------------------------------------------------------------*/

/* Format entry into 13-byte SE.COM record (8 name + '.'/'/' + 3 ext + null) */
static void vfs_format_entry(char *dest, const char *fname,
                             unsigned char is_dir) {
    int i = 0;
    int j;
    const char *dot;

    for (j = 0; j < 12; j++) {
        dest[j] = ' ';
    }
    dest[12] = 0;

    if (is_dir) {
        dest[8] = '/';
        while (*fname && i < 8) {
            char c = *fname++;
            if (c >= 'a' && c <= 'z') c -= 32;
            dest[i++] = c;
        }
        return;
    }

    dest[8] = '.';
    dot = fname;
    while (*dot && *dot != '.') {
        dot++;
    }

    while (*fname && fname < dot && i < 8) {
        char c = *fname++;
        if (c >= 'a' && c <= 'z') c -= 32;
        dest[i++] = c;
    }

    if (*dot == '.') {
        dot++;
        i = 9;
        while (*dot && i < 12) {
            char c = *dot++;
            if (c >= 'a' && c <= 'z') c -= 32;
            dest[i++] = c;
        }
    }
}

static int vfs_list_dir(FatVfsRequest *req) {
    FRESULT fr;
    DIR dir;
    FILINFO fno;
    char *out_buf = (char *)req->buffer;
    unsigned int max_entries;
    unsigned int count = 0;
    const char *dir_path = req->path;

    if (!dir_path || !dir_path[0]) {
        dir_path = "/";
    }

    if (req->buffer_size == 0) {
        max_entries = 255;
    } else if (req->buffer_size > 255) {
        max_entries = req->buffer_size / 13;
        if (max_entries > 255) max_entries = 255;
    } else {
        max_entries = req->buffer_size;
    }

    fr = f_opendir(&dir, dir_path);
    if (fr != FR_OK) {
        req->count = 0;
        req->status = (fr == FR_NO_PATH || fr == FR_NO_FILE) ?
                      VFS_STAT_NOT_FOUND : VFS_STAT_DISK_ERR;
        return (int)req->status;
    }

    /* Synthesize ".." entry if listing a subdirectory */
    if (dir_path[0] != 0 && (dir_path[0] != '/' || dir_path[1] != 0)) {
        vfs_format_entry(out_buf + (count * 13), "..", 1);
        count++;
    }

    while (count < max_entries) {
        fr = f_readdir(&dir, &fno);
        if (fr != FR_OK || fno.fname[0] == 0) {
            break;
        }

        /* Skip "." current directory entry */
        if (fno.fname[0] == '.' && fno.fname[1] == 0) {
            continue;
        }

        /* Skip hidden and system files */
        if (fno.fattrib & (AM_HID | AM_SYS)) {
            continue;
        }

        vfs_format_entry(out_buf + (count * 13), fno.fname,
                         (fno.fattrib & AM_DIR) ? 1 : 0);
        if ((req->flags & VFS_FLAG_FILTER) && !(fno.fattrib & AM_DIR) &&
            req->start_line != 0) {
            const char *fcb = (const char *)req->start_line;
            const char *ent = out_buf + (count * 13);
            unsigned char k;
            unsigned char match = 1;
            for (k = 0; k < 8; k++) {
                if (fcb[k] != '?' && fcb[k] != ent[k]) {
                    match = 0;
                    break;
                }
            }
            if (match) {
                for (k = 0; k < 3; k++) {
                    if (fcb[8 + k] != '?' && fcb[8 + k] != ent[9 + k]) {
                        match = 0;
                        break;
                    }
                }
            }
            if (!match) {
                continue;
            }
        }
        count++;
    }

    f_closedir(&dir);
    req->count = count;
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

static int map_fresult(FRESULT fr) {
    if (fr == FR_OK) return VFS_STAT_OK;
    if (fr == FR_NO_FILE || fr == FR_NO_PATH) return VFS_STAT_NOT_FOUND;
    if (fr == FR_WRITE_PROTECTED || fr == FR_DENIED || fr == FR_EXIST)
        return VFS_STAT_READ_ONLY;
    return VFS_STAT_DISK_ERR;
}

static int vfs_open_stream(FatVfsRequest *req) {
    FRESULT fr;
    BYTE mode = FA_READ;
    int ret;
    if (s_vfs_stream_open) {
        f_close(&s_vfs_stream_fil);
        s_vfs_stream_open = 0;
    }
    if (req->flags & 1) {
        mode = FA_CREATE_ALWAYS | FA_WRITE;
    }
    fr = f_open(&s_vfs_stream_fil, req->path, mode);
    ret = map_fresult(fr);
    if (ret != VFS_STAT_OK) {
        req->status = (unsigned char)ret;
        return ret;
    }
    s_vfs_stream_open = 1;
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

static int vfs_read_chunk(FatVfsRequest *req) {
    FRESULT fr;
    UINT br = 0;
    if (!s_vfs_stream_open) {
        req->count = 0;
        req->status = VFS_STAT_DISK_ERR;
        return VFS_STAT_DISK_ERR;
    }
    fr = f_read(&s_vfs_stream_fil, req->buffer, req->buffer_size, &br);
    req->count = br;
    if (fr != FR_OK) {
        req->status = VFS_STAT_DISK_ERR;
        return VFS_STAT_DISK_ERR;
    }
    if (br == 0) {
        req->status = VFS_STAT_EOF;
        return VFS_STAT_EOF;
    }
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

static int vfs_write_chunk(FatVfsRequest *req) {
    FRESULT fr;
    UINT bw = 0;
    if (!s_vfs_stream_open) {
        req->count = 0;
        req->status = VFS_STAT_DISK_ERR;
        return VFS_STAT_DISK_ERR;
    }
    fr = f_write(&s_vfs_stream_fil, req->buffer, req->buffer_size, &bw);
    req->count = bw;
    if (fr != FR_OK) {
        req->status = VFS_STAT_DISK_ERR;
        return VFS_STAT_DISK_ERR;
    }
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

static int vfs_close_stream(FatVfsRequest *req) {
    if (s_vfs_stream_open) {
        f_close(&s_vfs_stream_fil);
        s_vfs_stream_open = 0;
    }
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

static int vfs_ensure_mounted(unsigned char unit) {
    if (unit != 0xFF) {
        if (unit > 7) {
            return VFS_STAT_INV_UNIT;
        }
        if (unit != get_hbios_disk_unit()) {
            s_fs.fs_type = 0;
        }
        set_hbios_disk_unit(unit);
    }
    if (s_fs.fs_type == 0) {
        FRESULT fr = f_mount(&s_fs, "", 1);
        if (fr != FR_OK) {
            return VFS_STAT_DISK_ERR;
        }
    }
    return VFS_STAT_OK;
}

/*---------------------------------------------------------------------------/
/ Pure Path & Directory Utility Handlers (VFS_CMD_UTIL_*, no mount required)
/---------------------------------------------------------------------------*/

static char util_upper(char c) {
    return (c >= 'a' && c <= 'z') ? (char)(c - 32) : c;
}

static const char *util_skip_sp(const char *s) {
    while (*s == ' ') s++;
    return s;
}

static unsigned char util_ends_slash(const char *s) {
    char last = 0;
    while (*s) {
        if (*s != ' ') last = *s;
        s++;
    }
    return (last == '/') ? 1 : 0;
}

static void util_set_root(char *cur) {
    cur[0] = '/';
    cur[1] = 0;
}

static void util_pop_dir(char *cur) {
    char *p = cur;
    if (!cur[0]) {
        util_set_root(cur);
        return;
    }
    if (!cur[1]) return;
    while (*p) p++;
    p--;
    if (*p == '/') p--;
    while (p > cur && *p != '/') p--;
    if (p == cur) {
        if (*p == '/') {
            cur[1] = 0;
        } else {
            util_set_root(cur);
        }
    } else {
        *p = 0;
    }
}

static void util_push_dir(const char *src, char *cur) {
    const char *p = util_skip_sp(src);
    char *d = cur;
    if (!*p) return;
    if (*p == '/') {
        util_set_root(cur);
        p++;
        if (!*p || *p == ' ') return;
    }
    while (*d) d++;
    if (d == cur || *(d - 1) != '/') *d++ = '/';
    while (*p && *p != ' ') {
        if (*p == '/') {
            if (!p[1] || p[1] == ' ') break;
            *d++ = '/';
        } else {
            *d++ = util_upper(*p);
        }
        p++;
    }
    *d = 0;
}

static unsigned char util_match_dir_entry(const char *inp, const char *buf,
                                          unsigned int count) {
    unsigned int i;
    const char *s = util_skip_sp(inp);
    for (i = 0; i < count; i++) {
        const char *ent = buf + (i * 13);
        const char *p = s;
        unsigned char k = 0;
        if (ent[8] != '/') continue;
        while (k < 8 && *p && *p != ' ' && *p != '/') {
            if (util_upper(*p) != ent[k]) break;
            p++;
            k++;
        }
        if (*p && *p != ' ' && *p != '/') continue;
        while (k < 8 && ent[k] == ' ') k++;
        if (k == 8) return 1;
    }
    return 0;
}

static int vfs_util_nav(FatVfsRequest *req) {
    const char *inp = (const char *)req->path;
    char *cur = (char *)req->buffer;
    const char *p = util_skip_sp(inp);

    if (!*p) {
        req->status = 1;
        return 1;
    }
    if (p[0] == '/' && (!p[1] || p[1] == ' ')) {
        util_set_root(cur);
        req->status = VFS_STAT_OK;
        return VFS_STAT_OK;
    }
    if (p[0] == '.') {
        if (!p[1] || p[1] == ' ' ||
            (p[1] == '/' && (!p[2] || p[2] == ' '))) {
            req->status = VFS_STAT_OK;
            return VFS_STAT_OK;
        }
        if (p[1] == '.' && (!p[2] || p[2] == ' ' ||
            (p[2] == '/' && (!p[3] || p[3] == ' ')))) {
            util_pop_dir(cur);
            req->status = VFS_STAT_OK;
            return VFS_STAT_OK;
        }
    }
    if (util_ends_slash(inp) ||
        util_match_dir_entry(inp, (const char *)req->start_line,
                             req->end_line)) {
        util_push_dir(inp, cur);
        req->status = VFS_STAT_OK;
        return VFS_STAT_OK;
    }
    req->status = 1;
    return 1;
}

static int vfs_util_build_rel(FatVfsRequest *req) {
    const char *p = util_skip_sp((const char *)req->path);
    const char *cur = (const char *)req->start_line;
    char *d = (char *)req->buffer;

    if (*p != '/') {
        while (*cur) *d++ = *cur++;
        if (d > (char *)req->buffer && *(d - 1) != '/') *d++ = '/';
    }
    while (*p && *p != ' ') {
        *d++ = util_upper(*p++);
    }
    *d = 0;
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

static int vfs_util_classify(FatVfsRequest *req) {
    const char *p = util_skip_sp((const char *)req->path);
    char *dst = (char *)req->buffer;
    char *cur = (char *)req->start_line;
    unsigned char unit = 0xFF;

    if (util_upper(*p) == 'U') {
        p++;
        if (*p == ':') {
            p++;
        } else if (*p >= '0' && *p <= '7' && p[1] == ':') {
            unit = (unsigned char)(*p - '0');
            p += 2;
        }
    }
    req->unit = unit;
    p = util_skip_sp(p);

    if (!*p || (p[0] == '/' && (!p[1] || p[1] == ' '))) {
        util_set_root(cur);
        req->count = 0;
        req->status = VFS_STAT_OK;
        return VFS_STAT_OK;
    }
    if (util_ends_slash(p)) {
        char *d = cur;
        if (*p != '/') *d++ = '/';
        while (*p && *p != ' ') *d++ = util_upper(*p++);
        *d = 0;
        if (d > cur + 1 && *(d - 1) == '/') *(d - 1) = 0;
        req->count = 1;
        req->status = VFS_STAT_OK;
        return VFS_STAT_OK;
    }
    if (*p != '/') *dst++ = '/';
    while ((unsigned char)*p > ' ') *dst++ = *p++;
    *dst = 0;
    req->count = 2;
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

static int vfs_util_dir_doc(FatVfsRequest *req) {
    const char *src = (const char *)req->path;
    char *cur = (char *)req->buffer;
    const char *last = src;
    const char *p = src;

    if (!src || !src[0]) {
        util_set_root(cur);
        req->status = VFS_STAT_OK;
        return VFS_STAT_OK;
    }
    while (*p) {
        if (*p == '/') last = p;
        p++;
    }
    if (last == src) {
        util_set_root(cur);
    } else {
        char *d = cur;
        p = src;
        while (p < last) *d++ = *p++;
        *d = 0;
    }
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

static int vfs_util_prefill(FatVfsRequest *req) {
    const char *src = (const char *)req->path;
    char *d = (char *)req->buffer;
    char *start = d;

    *d++ = 'U';
    if (req->unit != 0xFF) {
        *d++ = (char)('0' + req->unit);
    }
    *d++ = ':';
    while (*src) *d++ = *src++;
    *d = 0;
    req->count = (unsigned int)(d - start);
    req->status = VFS_STAT_OK;
    return VFS_STAT_OK;
}

int fat_vfs_dispatch(FatVfsRequest *req) {
    int ret;
    FRESULT fr;

    if (!req) return VFS_STAT_UNSUPPORTED;

    if (req->cmd < VFS_CMD_UTIL_NAV &&
        req->cmd != VFS_CMD_GET_DEF_UNIT &&
        req->cmd != VFS_CMD_SET_DEF_UNIT &&
        req->cmd != VFS_CMD_READ_CHUNK &&
        req->cmd != VFS_CMD_WRITE_CHUNK &&
        req->cmd != VFS_CMD_CLOSE_FILE) {
        ret = vfs_ensure_mounted(req->unit);
        if (ret != VFS_STAT_OK) {
            req->status = (unsigned char)ret;
            return ret;
        }
    }

    switch (req->cmd) {
    case VFS_CMD_PROBE_MOUNT:
        req->unit = get_hbios_disk_unit();
        req->status = VFS_STAT_OK;
        return VFS_STAT_OK;

    case VFS_CMD_LIST_DIR:
        return vfs_list_dir(req);

    case VFS_CMD_LOAD_FILE:
        return vfs_load_file(req);

    case VFS_CMD_SAVE_FILE:
        return vfs_save_range(req, 0, 0xFFFF);

    case VFS_CMD_SAVE_RANGE:
        return vfs_save_range(req, req->start_line, req->end_line);

    case VFS_CMD_OPEN_FILE:
        return vfs_open_stream(req);

    case VFS_CMD_READ_CHUNK:
        return vfs_read_chunk(req);

    case VFS_CMD_WRITE_CHUNK:
        return vfs_write_chunk(req);

    case VFS_CMD_CLOSE_FILE:
        return vfs_close_stream(req);

    case VFS_CMD_GET_DEF_UNIT:
        req->unit = get_hbios_disk_unit();
        req->status = VFS_STAT_OK;
        return VFS_STAT_OK;

    case VFS_CMD_SET_DEF_UNIT:
        if (req->unit <= 7) {
            set_hbios_disk_unit(req->unit);
            s_fs.fs_type = 0;
            req->status = VFS_STAT_OK;
            return VFS_STAT_OK;
        }
        req->status = VFS_STAT_INV_UNIT;
        return VFS_STAT_INV_UNIT;

    case VFS_CMD_DELETE_ENTRY:
        if (!req->path || !req->path[0]) {
            req->status = VFS_STAT_NOT_FOUND;
            return VFS_STAT_NOT_FOUND;
        }
        ret = map_fresult(f_unlink(req->path));
        req->status = (unsigned char)ret;
        return ret;

    case VFS_CMD_RENAME_ENTRY:
        if (!req->path || !req->buffer) {
            req->status = VFS_STAT_NOT_FOUND;
            return VFS_STAT_NOT_FOUND;
        }
        ret = map_fresult(f_rename(req->path, (const char *)req->buffer));
        req->status = (unsigned char)ret;
        return ret;

    case VFS_CMD_CREATE_DIR:
        if (!req->path || !req->path[0]) {
            req->status = VFS_STAT_NOT_FOUND;
            return VFS_STAT_NOT_FOUND;
        }
        ret = map_fresult(f_mkdir(req->path));
        req->status = (unsigned char)ret;
        return ret;

    case VFS_CMD_UTIL_NAV:
        return vfs_util_nav(req);

    case VFS_CMD_UTIL_BUILD_REL:
        return vfs_util_build_rel(req);

    case VFS_CMD_UTIL_CLASSIFY:
        return vfs_util_classify(req);

    case VFS_CMD_UTIL_DIR_DOC:
        return vfs_util_dir_doc(req);

    case VFS_CMD_UTIL_PREFILL:
        return vfs_util_prefill(req);

    default:
        req->status = VFS_STAT_UNSUPPORTED;
        return VFS_STAT_UNSUPPORTED;
    }
}
