/* f32_conv.c - IEEE-754 int <-> f32_t conversions, neg, abs */
#include <float32.h>

f32_t f32_from_int(int v)
{
    unsigned long s, m;
    int exp;

    if (v == 0) return 0UL;
    if (v < 0) {
        s = 0x80000000UL;
        m = (unsigned long)(-(long)v);
    } else {
        s = 0UL;
        m = (unsigned long)v;
    }
    exp = 150;
    while (m < 0x00800000UL) {
        m <<= 1;
        exp--;
    }
    return s | ((unsigned long)exp << 23) | (m & 0x007FFFFFUL);
}

int f32_to_int(f32_t a)
{
    int exp;
    unsigned long m;

    exp = (int)((a >> 23) & 0xFFUL) - 127;
    if (exp < 0) return 0;
    m = (a & 0x007FFFFFUL) | 0x00800000UL;
    if (exp >= 23) m <<= (exp - 23);
    else m >>= (23 - exp);
    if (a & 0x80000000UL) return -(int)m;
    return (int)m;
}

f32_t f32_neg(f32_t a)
{
    if ((a & 0x7FFFFFFFUL) == 0UL) return 0UL;
    return a ^ 0x80000000UL;
}

f32_t f32_abs(f32_t a)
{
    return a & 0x7FFFFFFFUL;
}

__naked f32_t fabs(f32_t a)
{
#asm
	JP	_f32_abs
#endasm
}
