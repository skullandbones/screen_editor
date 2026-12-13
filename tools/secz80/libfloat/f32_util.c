/* f32_util.c - floor, ceil, fmod, ldexp for IEEE-754 single precision */
#include <float32.h>

f32_t f32_floor(f32_t x)
{
    int exp;
    unsigned long fmask, trunc;

    if ((x & 0x7FFFFFFFUL) == 0UL) return 0UL;
    exp = (int)((x >> 23) & 0xFFUL) - 127;
    if (exp >= 23) return x;
    if (exp < 0) {
        if (x & 0x80000000UL) return 0xBF800000UL;
        return 0UL;
    }
    fmask = (1UL << (23 - exp)) - 1UL;
    trunc = x & ~fmask;
    if ((x & 0x80000000UL) && ((x & fmask) != 0UL)) {
        return f32_sub(trunc, F32_ONE);
    }
    return trunc;
}

f32_t f32_ceil(f32_t x)
{
    return f32_neg(f32_floor(f32_neg(x)));
}

f32_t f32_fmod(f32_t x, f32_t y)
{
    f32_t q, tq;

    if ((y & 0x7FFFFFFFUL) == 0UL) return 0UL;
    q = f32_div(x, y);
    if (q & 0x80000000UL) tq = f32_ceil(q);
    else tq = f32_floor(q);
    return f32_sub(x, f32_mul(tq, y));
}

f32_t f32_ldexp(f32_t x, int n)
{
    int exp;
    unsigned long s;

    if ((x & 0x7FFFFFFFUL) == 0UL) return 0UL;
    s = x & 0x80000000UL;
    exp = (int)((x >> 23) & 0xFFUL) + n;
    if (exp <= 0) return 0UL;
    if (exp >= 255) return s | 0x7F800000UL;
    return s | ((unsigned long)exp << 23) | (x & 0x007FFFFFUL);
}

__naked f32_t floor(f32_t x)
{
#asm
	JP	_f32_floor
#endasm
}

__naked f32_t ceil(f32_t x)
{
#asm
	JP	_f32_ceil
#endasm
}

__naked f32_t fmod(f32_t x, f32_t y)
{
#asm
	JP	_f32_fmod
#endasm
}

__naked f32_t ldexp(f32_t x, int n)
{
#asm
	JP	_f32_ldexp
#endasm
}
