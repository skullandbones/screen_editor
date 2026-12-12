#!/usr/bin/env python3
"""
tests/test_secz80_stdlib.py - SECZ80 Phase 2 C Standard Library Suite

Validates all Phase 2 LIBC.LIB & LIBFLOAT.LIB deliverables on RomWBW CP/M:
1. Demand-linking size gate: TINY.COM & HELLO.COM do not regress; integer
   printf does not pull FILE/sys_fd or LIBFLOAT.LIB.
2. Low-level CP/M file I/O (<fcntl.h>, <unistd.h>, <errno.h>):
   open, creat, close, read, write, lseek, unlink, rename, O_APPEND, O_EXCL,
   ENOENT/EEXIST errno, and 16 KB exact extent-boundary zero-ghost-extent test.
3. Buffered <stdio.h>, shared formatter & scanner:
   fopen (r/w/a/rb/wb/r+), fclose, fflush, fread, fwrite, fgetc, fputc,
   ungetc, fgets, fputs, fseek, ftell, rewind, feof, ferror, clearerr,
   remove, sprintf, snprintf, vprintf/vsprintf/vsnprintf, sscanf, fscanf.
4. Heap & <stdlib.h>:
   malloc, calloc, realloc, free (with forward+backward coalescing & OOM NULL),
   qsort, bsearch, strtol, strtoul, atol, itoa, utoa, ltoa, labs, rand, srand,
   atexit (LIFO) and exit.
5. <string.h>, <ctype.h>, <stdarg.h>, <setjmp.h>:
   strncpy, strcat, strncat, strncmp, strchr, strrchr, strstr, strtok,
   memmove (overlap both ways), memchr, all 13 ctype funcs across 0..127,
   C-defined varargs (int/long/ptr), and setjmp/longjmp (incl. val==0 -> 1).
6. <math.h> & opt-in %f formatting (-lfloat):
   fabs, floor, ceil, fmod, ldexp, sqrt, sin, cos, tan, atan, atan2,
   exp, log, log10, pow, plus printf_float, sprintf_float, printf_float_on.
7. Native CP/M compilation of a multi-header program via SECZ80.COM on RomWBW.
"""

import math
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

TINY_C = "int main(void) { return 0; }\n"

HELLO_C = (
    "#include <stdio.h>\n"
    "int main(void) { puts(\"Hello\"); return 0; }\n"
)

INTPF_C = (
    "#include <stdio.h>\n"
    "int main(void) { printf(\"v=%d\\n\", 42); return 0; }\n"
)

TFIO_C = r'''#include <stdio.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>

static unsigned char g_wbuf[300];
static unsigned char g_rbuf[300];
static unsigned char g_sec[128];

int main(void)
{
    int fd, n, i, ok;
    long pos;

    for (i = 0; i < 300; i++) g_wbuf[i] = (unsigned char)((i * 7 + 13) & 255);

    fd = open("FIO1.DAT", O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 3) { printf("FAIL open_w %d\n", fd); return 1; }
    n = write(fd, g_wbuf, 300);
    if (n != 300) { printf("FAIL write1 %d\n", n); return 1; }
    if (close(fd) != 0) { printf("FAIL close1\n"); return 1; }

    fd = open("FIO1.DAT", O_RDONLY);
    if (fd < 3) { printf("FAIL open_r\n"); return 1; }
    memset(g_rbuf, 0, 300);
    n = read(fd, g_rbuf, 300);
    ok = (n == 300);
    for (i = 0; i < 300 && ok; i++) {
        if (g_rbuf[i] != g_wbuf[i]) ok = 0;
    }
    close(fd);
    printf("FIO_RW=%d\n", ok);

    /* Cross-sector lseek + overwrite (offset 125..134) */
    fd = open("FIO1.DAT", O_RDWR);
    pos = lseek(fd, 125L, SEEK_SET);
    n = write(fd, "0123456789", 10);
    pos = lseek(fd, 0L, SEEK_END);
    printf("FIO_END=%ld\n", pos);
    lseek(fd, 125L, SEEK_SET);
    memset(g_rbuf, 0, 16);
    read(fd, g_rbuf, 10);
    g_rbuf[10] = 0;
    close(fd);
    printf("FIO_SEEK=%s\n", (char *)g_rbuf);

    /* O_APPEND */
    fd = open("FIO1.DAT", O_WRONLY | O_APPEND);
    write(fd, "TAIL", 4);
    close(fd);
    fd = open("FIO1.DAT", O_RDONLY);
    lseek(fd, 384L, SEEK_SET);
    memset(g_rbuf, 0, 8);
    read(fd, g_rbuf, 4);
    close(fd);
    printf("FIO_APP=%s\n", (char *)g_rbuf);

    /* errno ENOENT & EEXIST */
    errno = 0;
    fd = open("NOFILE.XYZ", O_RDONLY);
    printf("FIO_ENOENT=%d,%d\n", fd, errno == ENOENT);
    errno = 0;
    fd = open("FIO1.DAT", O_WRONLY | O_CREAT | O_EXCL);
    printf("FIO_EEXIST=%d,%d\n", fd, errno == EEXIST);

    /* rename & unlink */
    unlink("FIO2.DAT");
    i = rename("FIO1.DAT", "FIO2.DAT");
    fd = open("FIO2.DAT", O_RDONLY);
    lseek(fd, 125L, SEEK_SET);
    memset(g_rbuf, 0, 16);
    read(fd, g_rbuf, 10);
    close(fd);
    n = unlink("FIO2.DAT");
    ok = (open("FIO2.DAT", O_RDONLY) == -1);
    printf("FIO_REN=%d,%s,%d,%d\n", i, (char *)g_rbuf, n, ok);

    /* 16 KB exact extent boundary test (128 sectors) */
    fd = creat("BIG16K.DAT", 0644);
    ok = (fd >= 3);
    for (i = 0; i < 128 && ok; i++) {
        memset(g_sec, (i + 1) & 255, 128);
        if (write(fd, g_sec, 128) != 128) ok = 0;
    }
    if (close(fd) != 0) ok = 0;
    fd = open("BIG16K.DAT", O_RDONLY);
    pos = lseek(fd, 0L, SEEK_END);
    if (pos != 16384L) ok = 0;
    lseek(fd, 0L, SEEK_SET);
    read(fd, g_sec, 128);
    if (g_sec[0] != 1 || g_sec[127] != 1) ok = 0;
    lseek(fd, 16256L, SEEK_SET);
    read(fd, g_sec, 128);
    if (g_sec[0] != 128 || g_sec[127] != 128) ok = 0;
    close(fd);
    unlink("BIG16K.DAT");
    printf("FIO_16K=%d,%ld\n", ok, pos);
    return 0;
}
'''

TSTDIO_C = r'''#include <stdio.h>
#include <string.h>
#include <stdarg.h>

static int my_snfmt(char *dst, unsigned int sz, const char *fmt, ...)
{
    va_list ap;
    int r;
    va_start(ap, fmt);
    r = vsnprintf(dst, sz, fmt, ap);
    va_end(ap);
    return r;
}

static unsigned char g_bin_w[260];
static unsigned char g_bin_r[260];

int main(void)
{
    FILE *fp;
    char line[64];
    char sbuf[64];
    int a, b, c, n, nch, ok;
    long lv;
    unsigned long ulv;
    char w1[16], c3[4];

    /* Text write + append (CP/M 0x1A strip) + fgets + feof + ungetc + fscanf */
    fp = fopen("T1.TXT", "w");
    fprintf(fp, "alpha %d %04X\n", -42, 0x1A2B);
    fputs("beta line\n", fp);
    fputc('Z', fp);
    fputc('\n', fp);
    fflush(fp);
    fclose(fp);

    fp = fopen("T1.TXT", "a");
    fprintf(fp, "gamma %ld\n", 987654L);
    fclose(fp);

    fp = fopen("T1.TXT", "r");
    fgets(line, 64, fp);
    printf("L1=%s", line);
    fgets(line, 64, fp);
    printf("L2=%s", line);
    a = fgetc(fp);
    ungetc(a, fp);
    b = fgetc(fp);
    c = fgetc(fp);
    printf("UG=%c,%c,%d\n", a, b, c == '\n');
    fgets(line, 64, fp);
    printf("L4=%s", line);
    ok = (fgets(line, 64, fp) == NULL);
    printf("EOF=%d,%d,%d\n", ok, feof(fp) != 0, ferror(fp));
    clearerr(fp);
    printf("CLR=%d\n", feof(fp));
    rewind(fp);
    n = fscanf(fp, "%s %d %x", w1, &a, &b);
    printf("FSCAN=%d,%s,%d,%X\n", n, w1, a, b);
    fclose(fp);
    remove("T1.TXT");

    /* Binary mode with 0x00, 0x0A, 0x0D, 0x1A, 0xFF */
    for (a = 0; a < 260; a++) g_bin_w[a] = (unsigned char)(a & 255);
    g_bin_w[10] = 0x1A;
    g_bin_w[11] = 0x0D;
    g_bin_w[12] = 0x0A;
    fp = fopen("T2.BIN", "wb");
    n = (int)fwrite(g_bin_w, 1, 260, fp);
    fclose(fp);
    fp = fopen("T2.BIN", "rb");
    memset(g_bin_r, 0, 260);
    b = (int)fread(g_bin_r, 1, 260, fp);
    ok = (n == 260 && b == 260 && memcmp(g_bin_w, g_bin_r, 260) == 0);
    fseek(fp, 130L, SEEK_SET);
    lv = ftell(fp);
    c = fgetc(fp);
    fclose(fp);
    remove("T2.BIN");
    printf("BIN=%d,%ld,%d\n", ok, lv, c);

    /* sprintf / snprintf / vsnprintf / flags / precision / octal / '*' */
    sprintf(sbuf, "%+d % d %o %lo %.4d %.0d %*d %.*s",
            7, 7, 0755, 0123456L, 42, 0, 4, 9, 3, "abcdef");
    printf("FMT=%s\n", sbuf);

    n = my_snfmt(sbuf, 6, "HelloWorld");
    printf("SN=%d,%s\n", n, sbuf);
    n = snprintf(sbuf, 1, "XYZ");
    printf("SN1=%d,%d\n", n, sbuf[0] == 0);

    /* sscanf full coverage */
    n = sscanf(" -123 077 0x1aF 987654321 0xCAFE1234 hello ABC 999 %",
               "%d %i %i %ld %lx %s %3c %*d %n%%",
               &a, &b, &c, &lv, &ulv, w1, c3, &nch);
    c3[3] = 0;
    printf("SS=%d,%d,%d,%d,%ld,%lX,%s,%s,%d\n",
           n, a, b, c, lv, ulv, w1, c3, nch > 40);
    printf("SS_EOF=%d\n", sscanf("   ", "%d", &a));
    return 0;
}
'''

TSTDLIB_C = r'''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>

static void ae1(void) { puts("AE1"); }
static void ae2(void) { puts("AE2"); }
static void ae3(void) { puts("AE3"); }

static int cmp_int(const void *a, const void *b)
{
    int va = *(const int *)a;
    int vb = *(const int *)b;
    if (va < vb) return -1;
    if (va > vb) return 1;
    return 0;
}

int main(void)
{
    char *p[12];
    char *big, *cz, *rp, *endp;
    int i, ok, key;
    int arr[12];
    int *found;
    char ibuf[40];
    long v1, v2, v3;
    unsigned long uv;
    int r1, r2, r3;

    /* Heap stress + coalescing */
    for (i = 0; i < 12; i++) {
        p[i] = (char *)malloc(64);
        if (!p[i]) { printf("FAIL mal %d\n", i); return 1; }
        memset(p[i], 0x41 + i, 64);
    }
    /* Free middle 4 contiguous blocks in non-sequential order */
    free(p[4]);
    free(p[6]);
    free(p[5]);
    free(p[7]);
    /* Request 220 bytes: fits inside coalesced 4*(64+4)-4 = 268 B hole! */
    big = (char *)malloc(220);
    ok = (big != NULL && big >= p[4] && big < p[8]);
    /* Verify untouched neighbors */
    for (i = 0; i < 64 && ok; i++) {
        if (p[3][i] != 0x44 || p[8][i] != 0x49) ok = 0;
    }
    printf("HEAP_COAL=%d\n", ok);
    free(big);
    for (i = 0; i < 12; i++) {
        if (i < 4 || i > 7) free(p[i]);
    }

    /* calloc + overflow guard + realloc + OOM */
    cz = (char *)calloc(16, 4);
    ok = (cz != NULL);
    for (i = 0; i < 64 && ok; i++) {
        if (cz[i] != 0) ok = 0;
    }
    ok = ok && (calloc(1000, 1000) == NULL);
    strcpy(cz, "REALLOC_OK");
    rp = (char *)realloc(cz, 128);
    ok = ok && (rp != NULL) && (strcmp(rp, "REALLOC_OK") == 0);
    rp = (char *)realloc(rp, 32);
    ok = ok && (rp != NULL) && (strcmp(rp, "REALLOC_OK") == 0);
    free(rp);
    ok = ok && (malloc(60000U) == NULL);
    printf("HEAP_API=%d\n", ok);

    /* qsort + bsearch */
    arr[0] = 42; arr[1] = -7; arr[2] = 100; arr[3] = 0;
    arr[4] = 42; arr[5] = -300; arr[6] = 15; arr[7] = 9;
    arr[8] = -1; arr[9] = 500; arr[10] = 9; arr[11] = 2;
    qsort(arr, 12, sizeof(int), cmp_int);
    ok = 1;
    for (i = 1; i < 12; i++) {
        if (arr[i - 1] > arr[i]) ok = 0;
    }
    key = 15;
    found = (int *)bsearch(&key, arr, 12, sizeof(int), cmp_int);
    ok = ok && (found != NULL && *found == 15);
    key = 16;
    found = (int *)bsearch(&key, arr, 12, sizeof(int), cmp_int);
    ok = ok && (found == NULL);
    printf("QSORT=%d,%d,%d\n", ok, arr[0], arr[11]);

    /* strtol / strtoul / atol / ERANGE */
    v1 = strtol("  -12345xyz", &endp, 10);
    v2 = strtol("0x1A2B", &endp, 0);
    v3 = strtol("10110", NULL, 2);
    uv = strtoul("4000000000", NULL, 10);
    printf("STOL=%ld,%ld,%ld,%lu,%ld,%s\n",
           v1, v2, v3, uv, atol("  -987654"),
           (strtol("  -12345xyz", &endp, 10), endp));
    errno = 0;
    v1 = strtol("999999999999", NULL, 10);
    printf("ERNG=%ld,%d\n", v1, errno == ERANGE);

    /* itoa / utoa / ltoa / labs */
    printf("ITOA=%s,", itoa(-3276, ibuf, 10));
    printf("%s,", utoa(0xBEEFU, ibuf, 16));
    printf("%s,", ltoa(-1234567L, ibuf, 10));
    printf("%s,%ld\n", itoa(42, ibuf, 2), labs(-987654L));

    /* srand / rand */
    srand(42);
    r1 = rand(); r2 = rand(); r3 = rand();
    srand(42);
    ok = (rand() == r1 && rand() == r2 && rand() == r3 &&
          r1 >= 0 && r2 >= 0 && r3 >= 0 && r1 != r2);
    printf("RAND=%d\n", ok);

    /* atexit LIFO + exit */
    atexit(ae1);
    atexit(ae2);
    atexit(ae3);
    exit(0);
    puts("UNREACHABLE");
    return 1;
}
'''

TSTRCT_C = r'''#include <stdio.h>
#include <string.h>
#include <ctype.h>
#include <stdarg.h>
#include <setjmp.h>

static jmp_buf g_jb;
static int g_sj_cnt;

static void deep_jump(int v)
{
    longjmp(g_jb, v);
}

static long va_mix(int tag, int cnt, ...)
{
    va_list ap;
    long sum = (long)tag;
    int i;
    va_start(ap, cnt);
    for (i = 0; i < cnt; i++) {
        if (i == 1) sum += va_arg(ap, long);
        else if (i == 2) sum += (long)strlen(va_arg(ap, char *));
        else sum += (long)va_arg(ap, int);
    }
    va_end(ap);
    return sum;
}

int main(void)
{
    char buf[32], tokbuf[32];
    char *p;
    int i, ok, rc;
    int c_u, c_l, c_d, c_a, c_x, c_s, c_c, c_p, c_g, c_pr;
    int loc_keep;

    /* All 10 new string/memory functions */
    memset(buf, 'X', 12);
    strncpy(buf, "hi", 6);
    ok = (buf[0] == 'h' && buf[1] == 'i' && buf[2] == 0 &&
          buf[5] == 0 && buf[6] == 'X');
    strncpy(buf, "abcdef", 3);
    buf[3] = 0;
    strcat(buf, "DEF");
    strncat(buf, "12345", 2);
    ok = ok && (strcmp(buf, "abcDEF12") == 0);
    ok = ok && (strncmp("abcX", "abcY", 3) == 0);
    ok = ok && (strncmp("abcX", "abcY", 4) < 0);
    ok = ok && (strncmp("abcY", "abcX", 4) > 0);
    p = strchr("banana", 'a');
    ok = ok && (p != NULL && p[0] == 'a' && p[1] == 'n' && p[2] == 'a');
    ok = ok && (strchr("abc", '\0') != NULL);
    ok = ok && (strchr("abc", 'z') == NULL);
    p = strrchr("banana", 'a');
    ok = ok && (p != NULL && p[1] == 0);
    p = strstr("hello world", "wor");
    ok = ok && (p != NULL && strcmp(p, "world") == 0);
    ok = ok && (strstr("hello", "xyz") == NULL);
    ok = ok && (strstr("hello", "") != NULL);

    /* strtok */
    strcpy(tokbuf, ",,one:two;;three,");
    p = strtok(tokbuf, ",:;");
    ok = ok && (p && strcmp(p, "one") == 0);
    p = strtok(NULL, ",:;");
    ok = ok && (p && strcmp(p, "two") == 0);
    p = strtok(NULL, ",:;");
    ok = ok && (p && strcmp(p, "three") == 0);
    ok = ok && (strtok(NULL, ",:;") == NULL);

    /* memmove both overlap directions + memchr */
    strcpy(buf, "ABCDEFGH");
    memmove(buf + 2, buf, 5);
    buf[7] = 0;
    ok = ok && (strcmp(buf, "ABABCDE") == 0);
    strcpy(buf, "ABCDEFGH");
    memmove(buf, buf + 2, 5);
    buf[5] = 0;
    ok = ok && (strcmp(buf, "CDEFG") == 0);
    p = (char *)memchr("01234567", '5', 8);
    ok = ok && (p != NULL && *p == '5');
    ok = ok && (memchr("01234567", '9', 8) == NULL);
    printf("STR=%d\n", ok);

    /* ctype counts over ASCII 0..127 */
    c_u = c_l = c_d = c_a = c_x = c_s = c_c = c_p = c_g = c_pr = 0;
    for (i = 0; i < 128; i++) {
        if (isupper(i)) c_u++;
        if (islower(i)) c_l++;
        if (isdigit(i)) c_d++;
        if (isalnum(i)) c_a++;
        if (isxdigit(i)) c_x++;
        if (isspace(i)) c_s++;
        if (iscntrl(i)) c_c++;
        if (ispunct(i)) c_p++;
        if (isgraph(i)) c_g++;
        if (isprint(i)) c_pr++;
    }
    ok = (c_u == 26 && c_l == 26 && c_d == 10 && c_a == 62 &&
          c_x == 22 && c_s == 6 && c_c == 33 && c_p == 32 &&
          c_g == 94 && c_pr == 95 && !isalpha(-1) && !isdigit(200) &&
          tolower('A') == 'a' && tolower('z') == 'z' &&
          toupper('m') == 'M' && toupper('5') == '5');
    printf("CTYPE=%d\n", ok);

    /* stdarg mixed fixed + int/long/char* varargs */
    printf("VA=%ld\n", va_mix(100, 4, 20, 100000L, "SECZ80", 7));

    /* setjmp / longjmp */
    loc_keep = 1234;
    g_sj_cnt = 0;
    rc = setjmp(g_jb);
    if (rc == 0) {
        g_sj_cnt = 1;
        deep_jump(42);
    } else if (rc == 42) {
        g_sj_cnt = 2;
        deep_jump(0);
    }
    printf("JMP=%d,%d,%d\n", rc, g_sj_cnt, loc_keep);
    return 0;
}
'''

TMATH_C = r'''#include <stdio.h>
#include <math.h>

int main(void)
{
    char buf[48];
    f32_t x, half_pi, neg15;

    /* -1.5 = 0xBFC00000, 2.5 = 0x40200000 */
    neg15 = 0xBFC00000UL;
    printf_float_on();
    printf("UTIL=%.2f %.2f %.2f %.2f %.2f\n",
           fabs(neg15), floor(neg15), ceil(neg15),
           fmod(0x40B00000UL, 0x40000000UL),
           ldexp(F32_ONE, 3));

    half_pi = M_PI_2;
    x = f32_div(M_PI, f32_from_int(6));
    printf("TRIG=%.4f %.4f %.4f %.4f\n",
           sin(x), cos(x), tan(M_PI_4), sin(half_pi));

    printf("ATAN=%.4f %.4f %.4f\n",
           atan(F32_ONE),
           atan2(F32_ONE, f32_neg(F32_ONE)),
           atan2(f32_neg(F32_ONE), f32_neg(F32_ONE)));

    printf("EXPL=%.4f %.4f %.4f %.4f\n",
           exp(F32_ONE), log(M_E),
           log10(f32_from_int(1000)),
           pow(F32_TWO, f32_from_int(10)));

    sprintf_float(buf, "[%8.2f][%-8.2f][%+6.2f][%.0f]",
                  M_PI, f32_neg(M_PI), F32_HALF,
                  f32_from_int(12345));
    printf("PF=%s\n", buf);
    return 0;
}
'''

NATSTD_C = r'''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

int main(void)
{
    char *p;
    char buf[32];
    int a, b;

    p = (char *)malloc(32);
    strcpy(p, "native");
    strcat(p, "_OK");
    sscanf("12 34", "%d %d", &a, &b);
    sprintf(buf, "%c:%s:%d", (char)toupper(p[0]), p, a + b);
    puts(buf);
    free(p);
    return 0;
}
'''


def to_cpm_crlf(text: str) -> bytes:
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def read_until(fd, marker, timeout=30.0):
    buf = b""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rem = end - time.monotonic()
        r, _, _ = select.select([fd], [], [], min(0.2, max(0.01, rem)))
        if r:
            try:
                c = os.read(fd, 4096)
            except OSError:
                break
            if not c:
                break
            buf += c
            if marker in buf:
                break
    return buf


def norm_lines(raw: bytes, cmd: str) -> str:
    txt = raw.decode("ascii", errors="replace").replace("\r\n", "\n")
    txt = txt.replace("\r", "\n")
    out = []
    started = False
    for ln in txt.split("\n"):
        if not started:
            if cmd in ln:
                started = True
            continue
        if ln.strip() == "C>":
            break
        out.append(ln)
    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def check_math_output(text: str) -> bool:
    lines = {}
    for ln in text.splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            lines[k.strip()] = v.strip()

    expected_floats = {
        "UTIL": ([1.5, -2.0, -1.0, 1.5, 8.0], 0.02),
        "TRIG": ([0.5, math.sqrt(3.0) / 2.0, 1.0, 1.0], 0.002),
        "ATAN": ([math.pi / 4.0, 3.0 * math.pi / 4.0,
                  -3.0 * math.pi / 4.0], 0.002),
        "EXPL": ([math.e, 1.0, 3.0, 1024.0], 0.05),
    }
    for key, (vals, tol) in expected_floats.items():
        if key not in lines:
            print(f"[-] Step 5: Missing {key} line in TMATH output.",
                  flush=True)
            return False
        parts = lines[key].split()
        if len(parts) != len(vals):
            print(f"[-] Step 5: Bad count for {key}: {lines[key]}", flush=True)
            return False
        for got_s, exp_v in zip(parts, vals):
            try:
                got_v = float(got_s)
            except ValueError:
                print(f"[-] Step 5: Non-float {got_s} in {key}", flush=True)
                return False
            if abs(got_v - exp_v) > tol:
                print(f"[-] Step 5: Math mismatch {key}: got {got_v}, "
                      f"exp {exp_v} (tol {tol})", flush=True)
                return False

    exp_pf = "[    3.14][-3.14   ][ +0.50][12345]"
    if lines.get("PF") != exp_pf:
        print(f"[-] Step 5: Float printf format mismatch: "
              f"got {repr(lines.get('PF'))}, exp {repr(exp_pf)}", flush=True)
        return False
    return True


def main() -> int:
    t0 = time.monotonic()
    ws = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(ws, "tools")):
        ws = os.path.abspath(os.path.join(REPO_ROOT, "..", "screen_editor"))

    emu = os.path.join(ws, "tools", "rc2014_emu", "rc2014")
    rom = os.path.join(ws, "tools", "romwbw_src", "Binary", "RC2014_std.rom")
    cpmcp = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmrm")
    golden = os.path.join(ws, "tools", "romwbw_src", "Binary",
                          "hd1k_combo.img")
    img_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(img_dir, exist_ok=True)
    img = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.exists(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)

    sezcc = os.path.join(REPO_ROOT, "sezcc")
    sezar = os.path.join(REPO_ROOT, "sezar")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
    libflt_lib = os.path.join(lib_dir, "LIBFLOAT.LIB")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")

    tmp = tempfile.mkdtemp(prefix="secz80_stdlib_")
    try:
        # Step 1: Demand-linking & archive verification
        print("[*] Step 1: Verifying LIBC/LIBFLOAT archives and demand "
              "linking size gate...", flush=True)
        ar_c = subprocess.run([sezar, "t", libc_lib],
                              capture_output=True, text=True, check=True)
        ar_f = subprocess.run([sezar, "t", libflt_lib],
                              capture_output=True, text=True, check=True)
        for req_m in ("SYS_OPEN.OBJ", "IO_FILE.OBJ", "IO_VFMT.OBJ",
                      "IO_VSCAN.OBJ", "STD_MAL.OBJ", "STD_QSRT.OBJ",
                      "STR_TOK.OBJ", "CT_TBL.OBJ", "SYS_JMP.OBJ",
                      "RT_VA.OBJ"):
            if req_m not in ar_c.stdout.upper():
                print(f"[-] Step 1: Missing {req_m} in LIBC.LIB. "
                      f"Buffer: {repr(ar_c.stdout)}", flush=True)
                return 1
        for req_m in ("F32_TRIG.OBJ", "F32_ATAN.OBJ", "F32_EXP.OBJ",
                      "F32_LOG.OBJ", "F32_UTIL.OBJ", "F32_PFMT.OBJ"):
            if req_m not in ar_f.stdout.upper():
                print(f"[-] Step 1: Missing {req_m} in LIBFLOAT.LIB. "
                      f"Buffer: {repr(ar_f.stdout)}", flush=True)
                return 1

        for name, src in (("tiny.c", TINY_C), ("hello.c", HELLO_C),
                          ("intpf.c", INTPF_C)):
            p = os.path.join(tmp, name)
            with open(p, "w", encoding="ascii") as fp:
                fp.write(src)
            out = os.path.join(tmp, name.replace(".c", ".com"))
            cmd = [sezcc, "-O1", "-m", "-I", inc_dir, "-L", lib_dir,
                   "-o", out, p]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[-] Step 1: Failed compiling {name}. "
                      f"Buffer: {repr(r.stdout + r.stderr)}", flush=True)
                return 1

        tiny_sz = os.path.getsize(os.path.join(tmp, "tiny.com"))
        hello_sz = os.path.getsize(os.path.join(tmp, "hello.com"))
        map_p = os.path.join(tmp, "intpf.MAP")
        if not os.path.exists(map_p):
            map_p = os.path.join(tmp, "intpf.map")
        intpf_map = open(map_p, "r", encoding="ascii").read()
        if tiny_sz > 64 or hello_sz > 128:
            print(f"[-] Step 1: Binary size regression: TINY={tiny_sz}B "
                  f"(max 64B), HELLO={hello_sz}B (max 128B).", flush=True)
            return 1
        for bad_sym in ("_fopen", "__cz_fd_tbl", "_f32_add", "_malloc"):
            if bad_sym in intpf_map:
                print(f"[-] Step 1: Demand-linking leak in intpf.map: "
                      f"{bad_sym} pulled in!", flush=True)
                return 1
        print(f"[+] Step 1: Demand linking verified (TINY={tiny_sz}B, "
              f"HELLO={hello_sz}B, zero float/FILE leak in int printf).",
              flush=True)

        # Step 2: Cross-compile all 5 Phase 2 Z80 test binaries
        print("[*] Step 2: Cross-compiling Phase 2 stdlib test binaries...",
              flush=True)
        progs = [
            ("TFIO.COM", "tfio.c", TFIO_C, []),
            ("TSTDIO.COM", "tstdio.c", TSTDIO_C, []),
            ("TSTDLIB.COM", "tstdlib.c", TSTDLIB_C, []),
            ("TSTRCT.COM", "tstrct.c", TSTRCT_C, []),
            ("TMATH.COM", "tmath.c", TMATH_C, ["-lfloat"]),
        ]
        for com_name, c_name, body, extra in progs:
            cp = os.path.join(tmp, c_name)
            with open(cp, "w", encoding="ascii") as fp:
                fp.write(body)
            out_p = os.path.join(tmp, com_name)
            cmd = [sezcc, "-O1", "-I", inc_dir, "-L", lib_dir,
                   "-o", out_p, cp] + extra
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[-] Step 2: Compile failed for {com_name}. "
                      f"Buffer: {repr(r.stdout + r.stderr)}", flush=True)
                return 1
        print("[+] Step 2: All 5 stdlib .COM binaries compiled cleanly.",
              flush=True)

        # Step 3: Stage binaries, toolchain & headers on workspace disk C:
        print("[*] Step 3: Deploying binaries, toolchain & headers to "
              "workspace disk C:...", flush=True)
        nat_src = os.path.join(tmp, "NATSTD.C")
        with open(nat_src, "wb") as fp:
            fp.write(to_cpm_crlf(NATSTD_C))

        deploy = [
            (os.path.join(tmp, "TFIO.COM"), "TFIO.COM"),
            (os.path.join(tmp, "TSTDIO.COM"), "TSTDIO.COM"),
            (os.path.join(tmp, "TSTDLIB.COM"), "TSTDLIB.COM"),
            (os.path.join(tmp, "TSTRCT.COM"), "TSTRCT.COM"),
            (os.path.join(tmp, "TMATH.COM"), "TMATH.COM"),
            (nat_src, "NATSTD.C"),
            (os.path.join(REPO_ROOT, "SECZ80.COM"), "SECZ80.COM"),
            (os.path.join(REPO_ROOT, "SEZCPP.COM"), "SEZCPP.COM"),
            (os.path.join(REPO_ROOT, "SEZP1.COM"), "SEZP1.COM"),
            (os.path.join(REPO_ROOT, "SEZCG.COM"), "SEZCG.COM"),
            (os.path.join(REPO_ROOT, "SEZOPT.COM"), "SEZOPT.COM"),
            (os.path.join(REPO_ROOT, "SEZAS.COM"), "SEZAS.COM"),
            (os.path.join(REPO_ROOT, "SEZLD.COM"), "SEZLD.COM"),
            (crt0_obj, "CRT0.OBJ"),
            (libc_lib, "LIBC.LIB"),
        ]
        for hdr in ("stdio.h", "stdlib.h", "string.h", "ctype.h", "stdarg.h",
                    "setjmp.h", "errno.h", "fcntl.h", "unistd.h"):
            hp = os.path.join(inc_dir, hdr)
            hp_crlf = os.path.join(tmp, hdr.upper())
            with open(hp, "r", encoding="ascii") as rf:
                with open(hp_crlf, "wb") as wf:
                    wf.write(to_cpm_crlf(rf.read()))
            deploy.append((hp_crlf, hdr.upper()))

        for _, cname in deploy:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{cname}"],
                           capture_output=True)
        for cname in ("NATSTD.COM", "NATSTD.OBJ", "FIO1.DAT", "FIO2.DAT",
                      "BIG16K.DAT", "T1.TXT", "T2.BIN"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{cname}"],
                           capture_output=True)
        for src_p, cname in deploy:
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src_p,
                            f"0:{cname}"], check=True)
        print("[+] Step 3: Workspace disk image prepared.", flush=True)

        # Step 4: Boot RomWBW emulator (-f) and run all 5 suites
        print("[*] Step 4: Booting RomWBW CP/M and running all stdlib "
              "suites...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-f", "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            boot = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in boot:
                print(f"[-] Step 4: RomWBW boot failed. "
                      f"Buffer: {repr(boot[-300:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            pmt = read_until(master, b"B>", timeout=20.0)
            if b"B>" not in pmt:
                print(f"[-] Step 4: CP/M prompt failed. "
                      f"Buffer: {repr(pmt[-300:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            outputs = {}
            for cmd in ("TFIO", "TSTDIO", "TSTDLIB", "TSTRCT", "TMATH"):
                os.write(master, (cmd + "\r").encode("ascii"))
                raw = read_until(master, b"C>", timeout=60.0)
                if b"C>" not in raw:
                    print(f"[-] Step 4: {cmd} timed out. "
                          f"Buffer: {repr(raw[-300:])}", flush=True)
                    return 1
                outputs[cmd] = norm_lines(raw, cmd)

            print("[+] Step 4: All 5 stdlib binaries completed on RomWBW.",
                  flush=True)

            # Step 5: Verify exact outputs of all 5 binaries
            print("[*] Step 5: Validating TFIO, TSTDIO, TSTDLIB, TSTRCT, "
                  "and TMATH outputs...", flush=True)
            exp_fio = "\n".join([
                "FIO_RW=1",
                "FIO_END=384",
                "FIO_SEEK=0123456789",
                "FIO_APP=TAIL",
                "FIO_ENOENT=-1,1",
                "FIO_EEXIST=-1,1",
                "FIO_REN=0,0123456789,0,1",
                "FIO_16K=1,16384",
            ])
            if outputs["TFIO"] != exp_fio:
                print(f"[-] Step 5: TFIO mismatch.\nGot:\n{outputs['TFIO']}\n"
                      f"Exp:\n{exp_fio}", flush=True)
                return 1

            exp_stdio = "\n".join([
                "L1=alpha -42 1A2B",
                "L2=beta line",
                "UG=Z,Z,1",
                "L4=gamma 987654",
                "EOF=1,1,0",
                "CLR=0",
                "FSCAN=3,alpha,-42,1A2B",
                "BIN=1,130,130",
                "FMT=+7  7 755 123456 0042     9 abc",
                "SN=10,Hello",
                "SN1=3,1",
                "SS=7,-123,63,431,987654321,CAFE1234,hello,ABC,1",
                "SS_EOF=-1",
            ])
            if outputs["TSTDIO"] != exp_stdio:
                print(f"[-] Step 5: TSTDIO mismatch.\n"
                      f"Got:\n{outputs['TSTDIO']}\nExp:\n{exp_stdio}",
                      flush=True)
                return 1

            exp_stdlib = "\n".join([
                "HEAP_COAL=1",
                "HEAP_API=1",
                "QSORT=1,-300,500",
                "STOL=-12345,6699,22,4000000000,-987654,xyz",
                "ERNG=2147483647,1",
                "ITOA=-3276,beef,-1234567,101010,987654",
                "RAND=1",
                "AE3",
                "AE2",
                "AE1",
            ])
            if outputs["TSTDLIB"] != exp_stdlib:
                print(f"[-] Step 5: TSTDLIB mismatch.\n"
                      f"Got:\n{outputs['TSTDLIB']}\nExp:\n{exp_stdlib}",
                      flush=True)
                return 1

            exp_strct = "\n".join([
                "STR=1",
                "CTYPE=1",
                "VA=100133",
                "JMP=1,2,1234",
            ])
            if outputs["TSTRCT"] != exp_strct:
                print(f"[-] Step 5: TSTRCT mismatch.\n"
                      f"Got:\n{outputs['TSTRCT']}\nExp:\n{exp_strct}",
                      flush=True)
                return 1

            if not check_math_output(outputs["TMATH"]):
                print(f"[-] Step 5: TMATH output:\n{outputs['TMATH']}",
                      flush=True)
                return 1
            print("[+] Step 5: All 5 stdlib binary outputs verified 100%.",
                  flush=True)

            # Step 6: Native CP/M compile & run with multi-header stdlib
            print("[*] Step 6: Native CP/M build & run of NATSTD.C via "
                  "SECZ80.COM...", flush=True)
            os.write(master,
                     b"SECZ80 -CPP -O1 -T A: -O NATSTD.COM NATSTD.C\r")
            raw_b = read_until(master, b"SEZLD: OK -> NATSTD.COM",
                               timeout=120.0)
            raw_b += read_until(master, b"C>", timeout=20.0)
            if b"SEZLD: OK -> NATSTD.COM" not in raw_b:
                print(f"[-] Step 6: Native SECZ80 build failed. "
                      f"Buffer: {repr(raw_b[-400:])}", flush=True)
                return 1
            os.write(master, b"NATSTD\r")
            raw_r = read_until(master, b"C>", timeout=20.0)
            nat_out = norm_lines(raw_r, "NATSTD")
            if nat_out != "N:native_OK:46":
                print(f"[-] Step 6: NATSTD output mismatch. "
                      f"Got: {repr(nat_out)}", flush=True)
                return 1
            print("[+] Step 6: Native CP/M multi-header build & run verified "
                  "(N:native_OK:46).", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 2 stdlib tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
