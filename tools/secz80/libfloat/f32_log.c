/* f32_log.c - Range-reduced log, log10, pow for IEEE-754 single precision */
#include <float32.h>

#define SQRT_HALF 0x3F3504F3UL  /* 0.70710678 */
#define L_C3      0x3EAAAAABUL  /* 1/3 */
#define L_C5      0x3E4CCCCDUL  /* 1/5 */
#define L_C7      0x3E124925UL  /* 1/7 */
#define L_C9      0x3DE38E39UL  /* 1/9 */

f32_t f32_log(f32_t x)
{
    int e;
    f32_t m, u, u2, p, y;

    if ((x & 0x7FFFFFFFUL) == 0UL || (x & 0x80000000UL) != 0UL) {
        return 0xFF800000UL;
    }
    e = (int)((x >> 23) & 0xFFUL) - 127;
    m = 0x3F800000UL | (x & 0x007FFFFFUL);
    if (f32_cmp(m, F32_SQRT2) > 0) {
        m = f32_mul(m, F32_HALF);
        e++;
    }
    u = f32_div(f32_sub(m, F32_ONE), f32_add(m, F32_ONE));
    u2 = f32_mul(u, u);
    p = f32_add(f32_mul(L_C9, u2), L_C7);
    p = f32_add(f32_mul(p, u2), L_C5);
    p = f32_add(f32_mul(p, u2), L_C3);
    p = f32_add(f32_mul(p, u2), F32_ONE);
    y = f32_mul(F32_TWO, f32_mul(u, p));
    if (e != 0) {
        y = f32_add(y, f32_mul(f32_from_int(e), F32_LN2));
    }
    return y;
}

f32_t f32_log10(f32_t x)
{
    return f32_mul(f32_log(x), F32_LOG10E);
}

f32_t f32_pow(f32_t x, f32_t y)
{
    f32_t fy, res;
    int neg_res, yi;

    if ((y & 0x7FFFFFFFUL) == 0UL) return F32_ONE;
    if ((x & 0x7FFFFFFFUL) == 0UL) return 0UL;
    neg_res = 0;
    if (x & 0x80000000UL) {
        fy = f32_floor(y);
        if (f32_cmp(fy, y) != 0) return 0UL;
        yi = f32_to_int(fy);
        if (yi & 1) neg_res = 1;
        x = f32_abs(x);
    }
    res = f32_exp(f32_mul(y, f32_log(x)));
    if (neg_res) res = f32_neg(res);
    return res;
}

__naked f32_t log(f32_t x)
{
#asm
	JP	_f32_log
#endasm
}

__naked f32_t log10(f32_t x)
{
#asm
	JP	_f32_log10
#endasm
}

__naked f32_t pow(f32_t x, f32_t y)
{
#asm
	JP	_f32_pow
#endasm
}
