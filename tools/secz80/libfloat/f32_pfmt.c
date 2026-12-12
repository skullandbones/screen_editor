/* f32_pfmt.c - Opt-in %f hook for printf/fprintf/sprintf/snprintf */
#include <float32.h>

extern void (*__cz_ffmt)(unsigned long, int, int, int, void (*)(int));

static unsigned long f32_to_ul(f32_t a)
{
    int exp;
    unsigned long m;

    exp = (int)((a >> 23) & 0xFFUL) - 127;
    if (exp < 0) return 0UL;
    if (exp >= 31) return 0x7FFFFFFFUL;
    m = (a & 0x007FFFFFUL) | 0x00800000UL;
    if (exp >= 23) return m << (exp - 23);
    return m >> (23 - exp);
}

static f32_t f32_from_ul(unsigned long v)
{
    int exp;

    if (v == 0UL) return 0UL;
    exp = 150;
    while (v >= 0x01000000UL) {
        v >>= 1;
        exp++;
    }
    while (v < 0x00800000UL) {
        v <<= 1;
        exp--;
    }
    return ((unsigned long)exp << 23) | (v & 0x007FFFFFUL);
}

static void f32_fmt_hook(unsigned long val, int prec, int width,
                         int flags, void (*emit)(int))
{
    char buf[24];
    char digs[12];
    int n, nd, i, neg, pad, total;
    char sgn;
    unsigned long ip;
    f32_t a, ten, rnd, frac;

    if (prec < 0) prec = 6;
    if (prec > 9) prec = 9;

    neg = 0;
    if ((val & 0x80000000UL) != 0UL && (val & 0x7FFFFFFFUL) != 0UL) {
        neg = 1;
    }
    a = f32_abs(val);

    ten = f32_from_int(10);
    rnd = F32_HALF;
    for (i = 0; i < prec; i++) {
        rnd = f32_div(rnd, ten);
    }
    a = f32_add(a, rnd);

    ip = f32_to_ul(a);
    nd = 0;
    if (ip == 0UL) {
        digs[nd++] = '0';
    } else {
        unsigned long t = ip;
        while (t > 0UL && nd < 11) {
            digs[nd++] = (char)('0' + (int)(t % 10UL));
            t /= 10UL;
        }
    }

    n = 0;
    for (i = nd - 1; i >= 0; i--) {
        buf[n++] = digs[i];
    }

    if (prec > 0) {
        buf[n++] = '.';
        frac = f32_sub(a, f32_from_ul(ip));
        for (i = 0; i < prec; i++) {
            int d;
            frac = f32_mul(frac, ten);
            d = f32_to_int(frac);
            if (d < 0) d = 0;
            if (d > 9) d = 9;
            buf[n++] = (char)('0' + d);
            frac = f32_sub(frac, f32_from_int(d));
        }
    }

    sgn = 0;
    if (neg) sgn = '-';
    else if (flags & 0x20) sgn = '+';
    else if (flags & 0x40) sgn = ' ';

    total = n + (sgn ? 1 : 0);
    pad = (width > total) ? (width - total) : 0;

    if (flags & 0x01) {
        if (sgn) emit(sgn);
        for (i = 0; i < n; i++) emit(buf[i]);
        for (i = 0; i < pad; i++) emit(' ');
    } else if (flags & 0x02) {
        if (sgn) emit(sgn);
        for (i = 0; i < pad; i++) emit('0');
        for (i = 0; i < n; i++) emit(buf[i]);
    } else {
        for (i = 0; i < pad; i++) emit(' ');
        if (sgn) emit(sgn);
        for (i = 0; i < n; i++) emit(buf[i]);
    }
}

void printf_float_on(void)
{
    __cz_ffmt = f32_fmt_hook;
}
