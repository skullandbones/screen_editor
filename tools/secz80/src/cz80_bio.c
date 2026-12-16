/*
 * cz80_bio.c - Portable Binary/Text File & Console I/O (Host + CP/M-80)
 * Under __CPM__, uses raw BDOS FCB/DMA I/O (zero z88dk stdio bloat).
 */

#include "cz80_obj.h"

char cz_b_toupper(char c) CZ_FAST
{
    if (c >= 'a' && c <= 'z') return (char)(c - 32);
    return c;
}

#ifdef __SECZ80__
int cz_b_strcmp(const char *a, const char *b) CZ_CALLEE __naked
{
#asm
	POP	BC
	POP	DE
	POP	HL
	PUSH	BC
_cbsc_lp:
	LD	A, (DE)
	CP	(HL)
	JR	NZ, _cbsc_df
	OR	A
	JR	Z, _cbsc_eq
	INC	HL
	INC	DE
	JR	_cbsc_lp
_cbsc_eq:
	LD	HL, 0
	RET
_cbsc_df:
	LD	A, (HL)
	EX	DE, HL
	SUB	(HL)
	LD	L, A
	SBC	A, A
	LD	H, A
	RET
#endasm
}

int cz_b_stricmp(const char *a, const char *b) CZ_CALLEE __naked
{
#asm
	POP	BC
	POP	DE
	POP	HL
	PUSH	BC
_cbsi_lp:
	LD	A, (HL)
	CP	061H
	JR	C, _cbsi_1
	CP	07BH
	JR	NC, _cbsi_1
	SUB	020H
_cbsi_1:
	LD	B, A
	LD	A, (DE)
	CP	061H
	JR	C, _cbsi_2
	CP	07BH
	JR	NC, _cbsi_2
	SUB	020H
_cbsi_2:
	LD	C, A
	LD	A, B
	SUB	C
	JR	NZ, _cbsi_df
	OR	B
	JR	Z, _cbsi_eq
	INC	HL
	INC	DE
	JR	_cbsi_lp
_cbsi_eq:
	LD	HL, 0
	RET
_cbsi_df:
	LD	L, A
	SBC	A, A
	LD	H, A
	RET
#endasm
}
#else
int cz_b_strcmp(const char *a, const char *b) CZ_CALLEE
{
    while (*a && (*a == *b)) { a++; b++; }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}

int cz_b_stricmp(const char *a, const char *b) CZ_CALLEE
{
    while (*a) {
        unsigned char ca = (unsigned char)*a;
        unsigned char cb = (unsigned char)*b;
        if (ca != cb) {
            if (ca >= 'a' && ca <= 'z') ca -= 32;
            if (cb >= 'a' && cb <= 'z') cb -= 32;
            if (ca != cb) return (int)ca - (int)cb;
        }
        a++;
        b++;
    }
    return -(int)(unsigned char)*b;
}
#endif

void cz_b_strcpy(char *dst, const char *src, unsigned int maxn) CZ_CALLEE
{
    unsigned int i = 0;
    if (maxn == 0) return;
    while (i + 1 < maxn && src[i]) {
        dst[i] = src[i];
        i++;
    }
    dst[i] = 0;
}

unsigned int cz_b_strlen(const char *s) CZ_FAST
{
    unsigned int n = 0;
    while (s[n]) n++;
    return n;
}

void cz_b_basename(const char *path, char *out, unsigned int maxn) CZ_CALLEE
{
    const char *p = path;
    const char *s = path;
    while (*s) {
        if (*s == '/' || *s == '\\' || *s == ':') p = s + 1;
        s++;
    }
    cz_b_strcpy(out, p, maxn);
}

#ifdef __CPM__

#include <cpm.h>

static void build_fcb(unsigned char *fcb, const char *path)
{
    unsigned int i;
    const char *p = path;
    const char *s = path;
    char c;

    for (i = 0; i < 36; i++) fcb[i] = 0;
    for (i = 1; i <= 11; i++) fcb[i] = ' ';
    while (*s) {
        if (*s == '/' || *s == '\\') p = s + 1;
        s++;
    }
    if (p[0] && p[1] == ':') {
        c = cz_b_toupper(p[0]);
        if (c >= 'A' && c <= 'P') fcb[0] = (unsigned char)(c - 'A' + 1);
        p += 2;
    }
    i = 1;
    while (*p && *p != '.' && i <= 8) {
        fcb[i++] = (unsigned char)cz_b_toupper(*p++);
    }
    while (*p && *p != '.') p++;
    if (*p == '.') {
        p++;
        i = 9;
        while (*p && i <= 11) {
            fcb[i++] = (unsigned char)cz_b_toupper(*p++);
        }
    }
}

int czf_open_r(CzFile *f, const char *path) CZ_CALLEE
{
    f->err = 0;
    build_fcb(f->fcb, path);
    if ((bdos(15, (unsigned int)f->fcb) & 0xFF) == 0xFF) {
        f->open = 0;
        return 0;
    }
    f->pos = 128;
    f->eof = 0;
    f->open = 1;
    f->is_out = 0;
    f->rec = 0;
    return 1;
}

int czf_open_w(CzFile *f, const char *path) CZ_CALLEE
{
    f->err = 0;
    build_fcb(f->fcb, path);
    bdos(19, (unsigned int)f->fcb);
    if ((bdos(22, (unsigned int)f->fcb) & 0xFF) == 0xFF) {
        f->open = 0;
        return 0;
    }
    f->pos = 0;
    f->eof = 0;
    f->open = 1;
    f->is_out = 1;
    f->rec = 0;
    return 1;
}

int czf_getc(CzFile *f) CZ_FAST
{
    if (!f->open || f->eof) return -1;
    if (f->pos >= 128) {
        f->fcb[33] = (unsigned char)(f->rec & 0xFF);
        f->fcb[34] = (unsigned char)((f->rec >> 8) & 0xFF);
        f->fcb[35] = 0;
        bdos(26, (unsigned int)f->sec);
        if ((bdos(33, (unsigned int)f->fcb) & 0xFF) != 0) {
            f->eof = 1;
            return -1;
        }
        f->rec++;
        f->pos = 0;
    }
    return (int)f->sec[f->pos++];
}

int czf_read(CzFile *f, unsigned char *buf, unsigned int n) CZ_CALLEE
{
    unsigned int i;
    int c;
    for (i = 0; i < n; i++) {
        c = czf_getc(f);
        if (c < 0) return 0;
        buf[i] = (unsigned char)c;
    }
    return 1;
}

static int cpm_flush(CzFile *f)
{
    if (f->err) {
        f->pos = 0;
        return 0;
    }
    f->fcb[33] = (unsigned char)(f->rec & 0xFF);
    f->fcb[34] = (unsigned char)((f->rec >> 8) & 0xFF);
    f->fcb[35] = 0;
    bdos(26, (unsigned int)f->sec);
    if ((bdos(34, (unsigned int)f->fcb) & 0xFF) != 0) {
        f->err = 1;
        f->pos = 0;
        return 0;
    }
    f->rec++;
    f->pos = 0;
    return 1;
}

int czf_putc(CzFile *f, unsigned char b) CZ_CALLEE
{
    if (!f->open || !f->is_out || f->err) return 0;
    f->sec[f->pos++] = b;
    if (f->pos >= 128) return cpm_flush(f);
    return 1;
}

int czf_write(CzFile *f, const unsigned char *buf, unsigned int n) CZ_CALLEE
{
    unsigned int i;
    for (i = 0; i < n; i++) {
        if (!czf_putc(f, buf[i])) return 0;
    }
    return 1;
}

int czf_close(CzFile *f, unsigned char pad_byte) CZ_CALLEE
{
    if (!f->open) return !f->err;
    if (f->is_out && !f->err && f->pos > 0) {
        while (f->pos < 128) f->sec[f->pos++] = pad_byte;
        cpm_flush(f);
    }
    if ((bdos(16, (unsigned int)f->fcb) & 0xFF) == 0xFF) {
        if (f->is_out) f->err = 1;
    }
    f->open = 0;
    return !f->err;
}

int czf_erase(const char *path) CZ_FAST
{
    unsigned char fcb[36];
    build_fcb(fcb, path);
    bdos(19, (unsigned int)fcb);
    return 1;
}

void cz_con_putc(char c) CZ_FAST
{
    if (c == '\n') bdos(2, '\r');
    bdos(2, (unsigned int)(unsigned char)c);
}

int cz_cpm_cmdline(char *buf, char **argv, int max_args)
{
    unsigned char *tail = (unsigned char *)0x0080;
    unsigned int len = tail[0];
    unsigned int i;
    int argc = 0;
    char *p;

    if (len > 127) len = 127;
    for (i = 0; i < len; i++) buf[i] = (char)tail[1 + i];
    buf[len] = 0;
    p = buf;
    while (*p && argc < max_args) {
        while (*p == ' ' || *p == '\t') p++;
        if (!*p) break;
        argv[argc++] = p;
        while (*p && *p != ' ' && *p != '\t') p++;
        if (*p) *p++ = 0;
    }
    return argc;
}

#else /* Host Linux / POSIX */

#include <stdio.h>

int czf_open_r(CzFile *f, const char *path) CZ_CALLEE
{
    f->fp = fopen(path, "rb");
    f->open = (f->fp != NULL) ? 1 : 0;
    f->is_out = 0;
    f->err = 0;
    return f->open;
}

int czf_open_w(CzFile *f, const char *path) CZ_CALLEE
{
    f->fp = fopen(path, "wb");
    f->open = (f->fp != NULL) ? 1 : 0;
    f->is_out = 1;
    f->err = 0;
    return f->open;
}

int czf_getc(CzFile *f) CZ_FAST
{
    if (!f->open || !f->fp) return -1;
    return fgetc(f->fp);
}

int czf_read(CzFile *f, unsigned char *buf, unsigned int n) CZ_CALLEE
{
    if (!f->open || !f->fp) return 0;
    if (n == 0) return 1;
    return fread(buf, 1, n, f->fp) == n ? 1 : 0;
}

int czf_putc(CzFile *f, unsigned char b) CZ_CALLEE
{
    if (!f->open || !f->fp || f->err) return 0;
    if (fputc(b, f->fp) == EOF) {
        f->err = 1;
        return 0;
    }
    return 1;
}

int czf_write(CzFile *f, const unsigned char *buf, unsigned int n) CZ_CALLEE
{
    if (!f->open || !f->fp || f->err) return 0;
    if (n == 0) return 1;
    if (fwrite(buf, 1, n, f->fp) != n) {
        f->err = 1;
        return 0;
    }
    return 1;
}

int czf_close(CzFile *f, unsigned char pad_byte) CZ_CALLEE
{
    (void)pad_byte;
    if (f->open && f->fp) {
        if (f->is_out && fflush(f->fp) != 0) f->err = 1;
        if (fclose(f->fp) != 0 && f->is_out) f->err = 1;
        f->fp = NULL;
    }
    f->open = 0;
    return !f->err;
}

int czf_erase(const char *path) CZ_FAST
{
    return remove(path) == 0 ? 1 : 0;
}

void cz_con_putc(char c) CZ_FAST
{
    fputc((unsigned char)c, stdout);
}

#endif /* __CPM__ */

int czf_write_u16(CzFile *f, unsigned int v) CZ_CALLEE
{
    unsigned char b[2];
    b[0] = (unsigned char)(v & 0xFF);
    b[1] = (unsigned char)((v >> 8) & 0xFF);
    return czf_write(f, b, 2);
}

int czf_read_u16(CzFile *f, unsigned int *out) CZ_CALLEE
{
    unsigned char b[2];
    if (!czf_read(f, b, 2)) return 0;
    *out = (unsigned int)b[0] | ((unsigned int)b[1] << 8);
    return 1;
}

void cz_con_puts(const char *s) CZ_FAST
{
    while (*s) cz_con_putc(*s++);
}

void cz_con_udec(unsigned int v) CZ_FAST
{
    char buf[8];
    unsigned int n = 0;
    if (v == 0) { cz_con_putc('0'); return; }
    while (v > 0) {
        buf[n++] = (char)('0' + (v % 10));
        v /= 10;
    }
    while (n > 0) cz_con_putc(buf[--n]);
}

void cz_con_hex4(unsigned int v) CZ_FAST
{
    static const char hx[] = "0123456789ABCDEF";
    cz_con_putc(hx[(v >> 12) & 0x0F]);
    cz_con_putc(hx[(v >> 8) & 0x0F]);
    cz_con_putc(hx[(v >> 4) & 0x0F]);
    cz_con_putc(hx[v & 0x0F]);
}
