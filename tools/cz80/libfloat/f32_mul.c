/* f32_mul.c - IEEE-754 single-precision multiply (12x12 split product) */
#include <float32.h>

f32_t f32_mul(f32_t a, f32_t b)
{
    unsigned long sr, ma, mb, ah, al, bh, bl, p0, p1, p2, mid, mr;
    int ea, eb, er;

    sr = (a ^ b) & 0x80000000UL;
    ea = (int)((a >> 23) & 0xFFUL);
    eb = (int)((b >> 23) & 0xFFUL);
    if (ea == 0 || eb == 0) return 0UL;

    ma = (a & 0x007FFFFFUL) | 0x00800000UL;
    mb = (b & 0x007FFFFFUL) | 0x00800000UL;

    ah = ma >> 12;
    al = ma & 0x0FFFUL;
    bh = mb >> 12;
    bl = mb & 0x0FFFUL;

    p0 = al * bl;
    p1 = al * bh + ah * bl;
    p2 = ah * bh;

    mid = p1 + (p0 >> 12);
    mr = (p2 << 3) + (mid >> 9);
    er = ea + eb - 127;

    if (mr >= 0x04000000UL) {
        mr >>= 1;
        er++;
    }
    mr = (mr + 2UL) >> 2;
    if (mr >= 0x01000000UL) {
        mr >>= 1;
        er++;
    }

    if (er <= 0) return 0UL;
    if (er >= 255) return sr | 0x7F800000UL;
    return sr | ((unsigned long)er << 23) | (mr & 0x007FFFFFUL);
}
