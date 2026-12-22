/*---------------------------------------------------------------------------/
/  grep_net.c - Clean-room DRI CP/NET 1.2 scanner over RomWBW HBIOS Char Unit
/---------------------------------------------------------------------------*/

#include "grep_cpm.h"

/* CP/NET 1.2 framing constants */
#define CPN_SOH 0x01
#define CPN_STX 0x02
#define CPN_ETX 0x03
#define CPN_EOT 0x04
#define CPN_ENQ 0x05
#define CPN_ACK 0x06
#define CPN_NAK 0x15

/* CP/NET 1.2 + cpnet_server.py extension function codes */
#define FNC_SELDSK      14
#define FNC_OPEN        15
#define FNC_CLOSE       16
#define FNC_SFIRST      17
#define FNC_SNEXT       18
#define FNC_READSEQ     20
#define FNC_LOGIN       64
#define FNC_LOGOFF      65
#define FNC_EXT_PROBE   0x80
#define FNC_EXT_CHDIR   0x81
#define FNC_EXT_GETCWD  0x82
#define FNC_EXT_LISTDIR 0x83

static u8  s_unit = 1;
static u8  s_pkt[260];
static u16 s_rx_len;
static u8  s_fcb[36];

/* Low-level HBIOS Char Unit & Timer bindings via CALL 0FFF0H */
static u8  s_cio_arg;
static u8  s_cio_ret;
static u8  s_cio_cnt;
static u8  s_res_net;

static u8 net_is_ndos_resident(void)
{
    s_res_net = 0;
#asm
    ld   c, 12             ; BDOS Return Version Number
    ld   de, 0
    call 0005h
    bit  1, h              ; Bit 1 of H = CP/NET NDOS resident
    jr   z, gn_no_res
    ld   a, 1
    ld   (_s_res_net), a
gn_no_res:
#endasm
    return s_res_net;
}

static u8 hbios_cio_count(void)
{
    s_cio_cnt = 0;
#asm
    ld   b, 0f8h           ; BF_SYSGET
    ld   c, 00h            ; SYSGET_CIOCNT
    call 0fff0h
    or   a
    jr   nz, gn_cio_fail
    ld   a, e
    ld   (_s_cio_cnt), a
gn_cio_fail:
#endasm
    return s_cio_cnt;
}

static u8 hbios_tick_lo(void)
{
#asm
    ld   b, 0f8h           ; BF_SYSGET
    ld   c, 0d0h           ; SYSGET_TIMER (50Hz in DE:HL)
    call 0fff0h
    ld   a, l
    ld   (_s_cio_ret), a
#endasm
    return s_cio_ret;
}

static u8 hbios_cio_ist(void)
{
#asm
    ld   a, (_s_unit)
    ld   c, a
    ld   b, 02h            ; BF_CIOIST
    call 0fff0h
    ld   (_s_cio_ret), a
#endasm
    return s_cio_ret;
}

static u8 hbios_cio_in(void)
{
#asm
    ld   a, (_s_unit)
    ld   c, a
    ld   b, 00h            ; BF_CIOIN
    call 0fff0h
    ld   a, e
    ld   (_s_cio_ret), a
#endasm
    return s_cio_ret;
}

static u8 hbios_cio_ost(void)
{
#asm
    ld   a, (_s_unit)
    ld   c, a
    ld   b, 03h            ; BF_CIOOST
    call 0fff0h
    ld   (_s_cio_ret), a
#endasm
    return s_cio_ret;
}

static void hbios_cio_out(u8 ch)
{
    s_cio_arg = ch;
#asm
    ld   a, (_s_cio_arg)
    ld   e, a
    ld   a, (_s_unit)
    ld   c, a
    ld   b, 01h            ; BF_CIOOUT
    call 0fff0h
#endasm
}

static u8 ser_write_byte(u8 b)
{
    u8 t0 = hbios_tick_lo();
    u16 spin = 6000;

    while (spin--) {
        if (hbios_cio_ost() != 0) {
            hbios_cio_out(b);
            return 1;
        }
        if ((u8)(hbios_tick_lo() - t0) >= 75) {
            return 0;
        }
        if (con_check_abort()) {
            return 0;
        }
    }
    return 0;
}

static u8 ser_read_byte(u8 *out)
{
    u8 t0 = hbios_tick_lo();
    u16 spin = 12000;

    while (spin--) {
        if (hbios_cio_ist() != 0) {
            *out = hbios_cio_in();
            return 1;
        }
        if ((u8)(hbios_tick_lo() - t0) >= 75) {
            return 0;
        }
        if (con_check_abort()) {
            return 0;
        }
    }
    return 0;
}

static u8 ser_wait_ack(u8 *out)
{
    u8 b;
    for (;;) {
        if (!ser_read_byte(&b)) {
            return 0;
        }
        if (b != 0xFF) {
            *out = b;
            return 1;
        }
    }
}

static void ser_drain(void)
{
    u16 n = 256;
    while (n-- && hbios_cio_ist() != 0) {
        hbios_cio_in();
    }
}

static u8 send_cpn_pkt(u8 fnc, u8 tx_len)
{
    u8 tries = 4;
    u8 ack, sum, i;

    while (tries--) {
        con_spin_tick();
        if (!ser_write_byte(CPN_ENQ)) return 0;
        if (!ser_wait_ack(&ack) || ack != CPN_ACK) continue;

        /* Header: SOH FMT(00) DID(00) SID(FF) FNC SIZ(len-1) HCS */
        sum = 0;
        if (!ser_write_byte(CPN_SOH)) return 0;
        sum = (u8)(sum + CPN_SOH);
        if (!ser_write_byte(0x00)) return 0;
        if (!ser_write_byte(0x00)) return 0;
        if (!ser_write_byte(0xFF)) return 0;
        sum = (u8)(sum + 0xFF);
        if (!ser_write_byte(fnc)) return 0;
        sum = (u8)(sum + fnc);
        if (!ser_write_byte((u8)(tx_len - 1))) return 0;
        sum = (u8)(sum + (u8)(tx_len - 1));
        if (!ser_write_byte((u8)(0 - sum))) return 0;

        if (!ser_wait_ack(&ack) || ack != CPN_ACK) continue;

        /* Body: STX payload[tx_len] ETX CKS EOT */
        sum = CPN_STX;
        if (!ser_write_byte(CPN_STX)) return 0;
        for (i = 0; i < tx_len; i++) {
            u8 b = s_pkt[i];
            if (!ser_write_byte(b)) return 0;
            sum = (u8)(sum + b);
        }
        if (!ser_write_byte(CPN_ETX)) return 0;
        sum = (u8)(sum + CPN_ETX);
        if (!ser_write_byte((u8)(0 - sum))) return 0;
        if (!ser_write_byte(CPN_EOT)) return 0;

        if (!ser_wait_ack(&ack) || ack != CPN_ACK) continue;
        return 1;
    }
    return 0;
}

static u8 recv_cpn_pkt(void)
{
    u8 tries = 4;
    u8 b, sum, siz;
    u16 i, plen;

    while (tries--) {
        do {
            if (!ser_read_byte(&b)) return 0;
        } while (b != CPN_ENQ);
        if (!ser_write_byte(CPN_ACK)) return 0;

        /* 7-byte header */
        sum = 0;
        if (!ser_read_byte(&b) || b != CPN_SOH) {
            ser_write_byte(CPN_NAK);
            continue;
        }
        sum = (u8)(sum + b);
        for (i = 0; i < 4; i++) {
            if (!ser_read_byte(&b)) return 0;
            sum = (u8)(sum + b);
        }
        if (!ser_read_byte(&siz)) return 0;
        sum = (u8)(sum + siz);
        if (!ser_read_byte(&b)) return 0;
        sum = (u8)(sum + b);
        if (sum != 0) {
            ser_write_byte(CPN_NAK);
            continue;
        }
        if (!ser_write_byte(CPN_ACK)) return 0;

        plen = (u16)siz + 1U;
        if (!ser_read_byte(&b) || b != CPN_STX) {
            ser_write_byte(CPN_NAK);
            continue;
        }
        sum = CPN_STX;
        for (i = 0; i < plen; i++) {
            if (!ser_read_byte(&b)) return 0;
            if (i < sizeof(s_pkt)) {
                s_pkt[i] = b;
            }
            sum = (u8)(sum + b);
        }
        if (!ser_read_byte(&b) || b != CPN_ETX) {
            ser_write_byte(CPN_NAK);
            continue;
        }
        sum = (u8)(sum + CPN_ETX);
        if (!ser_read_byte(&b)) return 0;
        sum = (u8)(sum + b);
        if (!ser_read_byte(&b)) return 0; /* EOT */
        if (sum != 0) {
            ser_write_byte(CPN_NAK);
            continue;
        }
        if (!ser_write_byte(CPN_ACK)) return 0;
        s_rx_len = plen;
        return 1;
    }
    return 0;
}

static u8 cpnet_rpc(u8 fnc, u8 tx_len)
{
    if (!send_cpn_pkt(fnc, tx_len)) {
        return 0;
    }
    return recv_cpn_pkt();
}

static u8 net_guard_unit(u8 unit)
{
    u8 cnt;
    if (net_is_ndos_resident()) {
        con_putln("grep: resident CP/NET NDOS active; scan drive letter "
                  "(e.g. J:*.*)");
        return 0;
    }
    cnt = hbios_cio_count();
    if (unit < 1 || unit >= cnt) {
        con_puts("grep: HBIOS Char Unit ");
        con_put_u16(unit);
        con_puts(" unavailable (CIOCNT=");
        con_put_u16(cnt);
        con_putln(")");
        return 0;
    }
    s_unit = unit;
    ser_drain();
    return 1;
}

static u8 net_login(u8 disk)
{
    static const char pw[] = "PASSWORD";
    u8 i;
    for (i = 0; i < 8; i++) {
        s_pkt[i] = (u8)pw[i];
    }
    if (!cpnet_rpc(FNC_LOGIN, 8) || s_pkt[0] != 0) {
        return 0;
    }
    s_pkt[0] = disk;
    if (!cpnet_rpc(FNC_SELDSK, 1) || s_pkt[0] != 0) {
        return 0;
    }
    return 1;
}

static void net_logoff(void)
{
    s_pkt[0] = 0;
    cpnet_rpc(FNC_LOGOFF, 1);
}

static u8 net_chdir(const char *path)
{
    u8 n = (u8)str_len(path);
    u8 i;
    if (n > 62) {
        n = 62;
    }
    for (i = 0; i < n; i++) {
        s_pkt[i] = (u8)path[i];
    }
    s_pkt[n] = 0;
    return (cpnet_rpc(FNC_EXT_CHDIR, (u8)(n + 1)) && s_pkt[0] == 0);
}

static u8 net_chdir_path(const char *relpath)
{
    char seg[16];
    const char *p = relpath;
    u8 n;

    if (!net_chdir("/")) {
        return 0;
    }
    while (*p == '/') {
        p++;
    }
    while (*p) {
        n = 0;
        while (*p && *p != '/' && n + 1 < sizeof(seg)) {
            seg[n++] = ch_upper(*p++);
        }
        seg[n] = 0;
        while (*p == '/') {
            p++;
        }
        if (n > 0 && !net_chdir(seg)) {
            return 0;
        }
    }
    return 1;
}

u8 net_probe_unit(u8 unit)
{
    u8 ext = 0;
    if (!net_guard_unit(unit)) {
        return 0;
    }
    if (!net_login(0)) {
        con_puts("CP/NET Unit ");
        con_put_u16(unit);
        con_putln(": no response / login failed");
        return 0;
    }
    s_pkt[0] = 0;
    if (cpnet_rpc(FNC_EXT_PROBE, 1) && s_pkt[0] == 0) {
        ext = 1;
    }
    con_puts("CP/NET Unit ");
    con_put_u16(unit);
    con_puts(": online");
    con_putln(ext ? " (subdirs supported)" : " (flat CP/NET 1.2)");
    net_logoff();
    return 1;
}

static void net_fcb11_to_str(const u8 *f11, char *out)
{
    u8 i, j = 0;
    for (i = 0; i < 8; i++) {
        u8 c = (u8)(f11[i] & 0x7F);
        if (c != ' ') out[j++] = (char)c;
    }
    if ((f11[8] & 0x7F) != ' ') {
        out[j++] = '.';
        for (i = 8; i < 11; i++) {
            u8 c = (u8)(f11[i] & 0x7F);
            if (c != ' ') out[j++] = (char)c;
        }
    }
    out[j] = 0;
}

static void build_net_fcb11(const char *pat, u8 *out11)
{
    u8 i;
    const char *p = pat;
    for (i = 0; i < 11; i++) {
        out11[i] = ' ';
    }
    i = 0;
    while (*p && *p != '.' && i < 8) {
        if (*p == '*') {
            while (i < 8) out11[i++] = '?';
            while (*p && *p != '.') p++;
            break;
        }
        out11[i++] = (u8)ch_upper(*p++);
    }
    while (*p && *p != '.') p++;
    if (*p == '.') {
        p++;
        i = 0;
        while (*p && i < 3) {
            if (*p == '*') {
                while (i < 3) out11[8 + i++] = '?';
                break;
            }
            out11[8 + i++] = (u8)ch_upper(*p++);
        }
    } else if (pat[0] == '*' && pat[1] == 0) {
        out11[8] = '?';
        out11[9] = '?';
        out11[10] = '?';
    }
}

static void scan_net_curdir(GrepOpts *o, u8 disk, const char *dir_rel,
                            const u8 *pat11)
{
    u8 count = 0;
    u8 i, idx;
    char fname[16];
    char label[GREP_PATH_MAX];

    /* FNC_SFIRST: [disk(1), user(1), fcb(36)] */
    s_pkt[0] = disk;
    s_pkt[1] = 0;
    for (i = 0; i < 36; i++) s_pkt[2 + i] = 0;
    for (i = 0; i < 11; i++) s_pkt[3 + i] = pat11[i];

    if (cpnet_rpc(FNC_SFIRST, 38) && s_pkt[0] == 0) {
        while (count < NET_MAX_FILES && !o->aborted) {
            for (i = 0; i < 11; i++) {
                g_work.net.nf[count][i] = (u8)(s_pkt[2 + i] & 0x7F);
            }
            count++;
            s_pkt[0] = 0;
            if (!cpnet_rpc(FNC_SNEXT, 1) || s_pkt[0] != 0) {
                break;
            }
        }
    }

    for (idx = 0; idx < count && !o->aborted; idx++) {
        u8 lp = 0;
        net_fcb11_to_str(g_work.net.nf[idx], fname);
        str_copy(label, "NET:", sizeof(label));
        lp = (u8)str_len(label);
        if (dir_rel[0] && !(dir_rel[0] == '/' && dir_rel[1] == 0)) {
            str_copy(label + lp, dir_rel, (u16)(sizeof(label) - lp));
            lp = (u8)str_len(label);
            if (lp > 0 && label[lp - 1] != '/' && lp + 1 < sizeof(label)) {
                label[lp++] = '/';
                label[lp] = 0;
            }
        }
        str_copy(label + lp, fname, (u16)(sizeof(label) - lp));

        grep_stream_begin(o, label);
        if (grep_stream_done()) {
            grep_stream_end(o);
            continue;
        }

        /* Open remote file: FNC_OPEN [user(1), fcb(36)] */
        for (i = 0; i < 36; i++) s_fcb[i] = 0;
        for (i = 0; i < 11; i++) s_fcb[1 + i] = g_work.net.nf[idx][i];
        s_pkt[0] = 0;
        for (i = 0; i < 36; i++) s_pkt[1 + i] = s_fcb[i];

        if (cpnet_rpc(FNC_OPEN, 37) && s_pkt[0] == 0) {
            for (i = 0; i < 36; i++) s_fcb[i] = s_pkt[1 + i];
            while (!grep_stream_done() && !o->aborted) {
                s_pkt[0] = 0;
                for (i = 0; i < 36; i++) s_pkt[1 + i] = s_fcb[i];
                if (!cpnet_rpc(FNC_READSEQ, 37) || s_pkt[0] != 0) {
                    break;
                }
                for (i = 0; i < 36; i++) s_fcb[i] = s_pkt[1 + i];
                grep_stream_feed(o, s_pkt + 37, 128);
            }
            s_pkt[0] = 0;
            for (i = 0; i < 36; i++) s_pkt[1 + i] = s_fcb[i];
            cpnet_rpc(FNC_CLOSE, 37);
        }
        grep_stream_end(o);
    }
}

/* Scan CP/NET spec: NET[0..15]:[/subdir/][pattern] */
u8 net_scan_spec(GrepOpts *o, const char *spec)
{
    const char *p = spec + 3;
    u8 disk = 0;
    const char *rest;
    const char *slash = 0;
    char start_dir[NET_PATH_MAX];
    char pat[24];
    u8 pat11[11];
    u8 ext_ok = 0;
    u8 q_head = 0, q_tail = 0;

    if (*p >= '0' && *p <= '9') {
        disk = (u8)(*p++ - '0');
        if (*p >= '0' && *p <= '9') {
            disk = (u8)(disk * 10U + (u8)(*p++ - '0'));
        }
        if (disk > 15) disk = 0;
    }
    rest = (*p == ':') ? (p + 1) : p;

    for (p = rest; *p; p++) {
        if (*p == '/' || *p == '\\') slash = p;
    }
    if (slash) {
        u16 dlen = (u16)(slash - rest);
        u16 i = 0;
        if (dlen == 0) {
            str_copy(start_dir, "/", NET_PATH_MAX);
        } else {
            if (rest[0] != '/') start_dir[i++] = '/';
            while (i + 1 < NET_PATH_MAX && dlen--) {
                char c = *rest++;
                start_dir[i++] = (c == '\\') ? '/' : c;
            }
            start_dir[i] = 0;
        }
        str_copy(pat, slash + 1, sizeof(pat));
    } else {
        str_copy(start_dir, "/", NET_PATH_MAX);
        str_copy(pat, rest, sizeof(pat));
    }
    if (!pat[0]) {
        str_copy(pat, "*.*", sizeof(pat));
    }
    build_net_fcb11(pat, pat11);

    if (!net_guard_unit(o->net_unit)) {
        return 0;
    }
    if (!net_login(disk)) {
        con_puts("grep: CP/NET server unreachable on Unit ");
        con_put_u16(o->net_unit);
        con_putc('\n');
        return 0;
    }

    s_pkt[0] = 0;
    if (cpnet_rpc(FNC_EXT_PROBE, 1) && s_pkt[0] == 0) {
        ext_ok = 1;
    }

    str_copy(g_work.net.nq[q_tail++], start_dir, NET_PATH_MAX);

    while (q_head < q_tail && !o->aborted) {
        char cur[NET_PATH_MAX];
        str_copy(cur, g_work.net.nq[q_head++], NET_PATH_MAX);
        if (ext_ok) {
            if (!net_chdir_path(cur)) {
                con_puts("grep: CP/NET path not found: ");
                con_putln(cur);
                continue;
            }
        }
        scan_net_curdir(o, disk, cur, pat11);

        if (o->recursive && ext_ok && !o->aborted) {
            u8 start_idx = 0;
            while (q_tail < NET_Q_MAX && !o->aborted) {
                u8 cnt, k;
                s_pkt[0] = start_idx;
                if (!cpnet_rpc(FNC_EXT_LISTDIR, 1) || s_pkt[0] != 0) {
                    break;
                }
                cnt = s_pkt[1];
                if (cnt == 0) {
                    break;
                }
                for (k = 0; k < cnt && q_tail < NET_Q_MAX; k++) {
                    char dname[16];
                    char nextp[NET_PATH_MAX];
                    u16 lp;
                    net_fcb11_to_str(s_pkt + 2 + ((u16)k * 11U), dname);
                    if (cur[0] == '/' && cur[1] == 0) {
                        nextp[0] = '/';
                        str_copy(nextp + 1, dname, NET_PATH_MAX - 1);
                    } else {
                        str_copy(nextp, cur, NET_PATH_MAX);
                        lp = str_len(nextp);
                        if (lp + 1 < NET_PATH_MAX) {
                            nextp[lp++] = '/';
                            str_copy(nextp + lp, dname,
                                     (u16)(NET_PATH_MAX - lp));
                        }
                    }
                    str_copy(g_work.net.nq[q_tail++], nextp, NET_PATH_MAX);
                }
                if (cnt < 16) {
                    break;
                }
                start_idx = (u8)(start_idx + cnt);
            }
        }
    }

    if (ext_ok) {
        net_chdir("/");
    }
    net_logoff();
    return 1;
}
