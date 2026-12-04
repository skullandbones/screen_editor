/* f32_add.c - IEEE-754 single-precision add and subtract */
#include <float32.h>

f32_t f32_add(f32_t a, f32_t b)
{
    unsigned long sa, sb, ma, mb, mr, t;
    int ea, eb, diff, ti;

    if ((a & 0x7FFFFFFFUL) == 0UL) return b;
    if ((b & 0x7FFFFFFFUL) == 0UL) return a;

    sa = a & 0x80000000UL;
    sb = b & 0x80000000UL;
    ea = (int)((a >> 23) & 0xFFUL);
    eb = (int)((b >> 23) & 0xFFUL);
    ma = (a & 0x007FFFFFUL) | 0x00800000UL;
    mb = (b & 0x007FFFFFUL) | 0x00800000UL;

    if (ea < eb || (ea == eb && ma < mb)) {
        t = sa; sa = sb; sb = t;
        ti = ea; ea = eb; eb = ti;
        t = ma; ma = mb; mb = t;
    }

    diff = ea - eb;
    if (diff > 27) return a;

    ma <<= 3;
    mb <<= 3;
    if (diff > 0) mb >>= diff;

    if (sa == sb) mr = ma + mb;
    else mr = ma - mb;

    if (mr == 0UL) return 0UL;

    while (mr >= 0x08000000UL) {
        mr >>= 1;
        ea++;
    }
    while (mr < 0x04000000UL) {
        mr <<= 1;
        ea--;
    }

    mr += 4UL;
    if (mr >= 0x08000000UL) {
        mr >>= 1;
        ea++;
    }
    mr >>= 3;

    if (ea <= 0) return 0UL;
    if (ea >= 255) return sa | 0x7F800000UL;
    return sa | ((unsigned long)ea << 23) | (mr & 0x007FFFFFUL);
}

f32_t f32_sub(f32_t a, f32_t b)
{
    return f32_add(a, b ^ 0x80000000UL);
}
