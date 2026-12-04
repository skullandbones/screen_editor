/* f32_div.c - IEEE-754 single-precision divide (25-step restoring) */
#include <float32.h>

f32_t f32_div(f32_t a, f32_t b)
{
    unsigned long sr, ma, mb, q, rem;
    int ea, eb, er, i;

    sr = (a ^ b) & 0x80000000UL;
    ea = (int)((a >> 23) & 0xFFUL);
    eb = (int)((b >> 23) & 0xFFUL);
    if (eb == 0) return sr | 0x7F800000UL;
    if (ea == 0) return 0UL;

    ma = (a & 0x007FFFFFUL) | 0x00800000UL;
    mb = (b & 0x007FFFFFUL) | 0x00800000UL;
    er = ea - eb + 127;

    if (ma < mb) {
        ma <<= 1;
        er--;
    }

    q = 0UL;
    rem = ma;
    for (i = 0; i < 25; i++) {
        q <<= 1;
        if (rem >= mb) {
            rem -= mb;
            q |= 1UL;
        }
        rem <<= 1;
    }

    q = (q + 1UL) >> 1;
    if (q >= 0x01000000UL) {
        q >>= 1;
        er++;
    }

    if (er <= 0) return 0UL;
    if (er >= 255) return sr | 0x7F800000UL;
    return sr | ((unsigned long)er << 23) | (q & 0x007FFFFFUL);
}
