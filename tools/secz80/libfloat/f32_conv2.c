/* f32_conv2.c - Unsigned/32-bit int <-> IEEE-754 single-precision */
#include <float32.h>

f32_t f32_from_ulong(unsigned long v)
{
    int exp;
    unsigned long rbit;

    if (v == 0UL) return 0UL;
    exp = 150;
    while (v >= 0x01000000UL) {
        rbit = v & 1UL;
        v = (v >> 1) + rbit;
        exp++;
        if (v >= 0x01000000UL) {
            v >>= 1;
            exp++;
        }
    }
    while (v < 0x00800000UL) {
        v <<= 1;
        exp--;
    }
    return ((unsigned long)exp << 23) | (v & 0x007FFFFFUL);
}

f32_t f32_from_uint(unsigned int v)
{
    return f32_from_ulong((unsigned long)v);
}

f32_t f32_from_long(long v)
{
    unsigned long s, m;

    if (v == 0L) return 0UL;
    if (v < 0L) {
        s = 0x80000000UL;
        m = (unsigned long)(-v);
    } else {
        s = 0UL;
        m = (unsigned long)v;
    }
    return s | f32_from_ulong(m);
}

unsigned long f32_to_ulong(f32_t a)
{
    int exp;
    unsigned long m;

    if (a & 0x80000000UL) return 0UL;
    exp = (int)((a >> 23) & 0xFFUL) - 127;
    if (exp < 0) return 0UL;
    if (exp >= 32) return 0xFFFFFFFFUL;
    m = (a & 0x007FFFFFUL) | 0x00800000UL;
    if (exp >= 23) return m << (exp - 23);
    return m >> (23 - exp);
}

unsigned int f32_to_uint(f32_t a)
{
    return (unsigned int)f32_to_ulong(a);
}

long f32_to_long(f32_t a)
{
    int exp;
    unsigned long m;

    exp = (int)((a >> 23) & 0xFFUL) - 127;
    if (exp < 0) return 0L;
    if (exp >= 31) {
        if (a & 0x80000000UL) return -2147483647L - 1L;
        return 2147483647L;
    }
    m = (a & 0x007FFFFFUL) | 0x00800000UL;
    if (exp >= 23) m <<= (exp - 23);
    else m >>= (23 - exp);
    if (a & 0x80000000UL) return -(long)m;
    return (long)m;
}
