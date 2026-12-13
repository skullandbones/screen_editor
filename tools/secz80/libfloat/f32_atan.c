/* f32_atan.c - Range-reduced atan & atan2 for IEEE-754 single precision */
#include <float32.h>

#define TAN_PI8  0x3ED413CDUL  /* tan(pi/8)  */
#define TAN_3PI8 0x401A827AUL  /* tan(3pi/8) */
#define A_C3     0xBEAAAAABUL  /* -1/3  */
#define A_C5     0x3E4CCCCDUL  /*  1/5  */
#define A_C7     0xBE124925UL  /* -1/7  */
#define A_C9     0x3DE38E39UL  /*  1/9  */
#define A_C11    0xBDBA2E8CUL  /* -1/11 */
#define A_C13    0x3D9D89D9UL  /*  1/13 */

f32_t f32_atan(f32_t x)
{
    int neg;
    f32_t ax, z, z2, off, p, y;

    if ((x & 0x7FFFFFFFUL) == 0UL) return 0UL;
    neg = ((x & 0x80000000UL) != 0UL);
    ax = f32_abs(x);

    if (f32_cmp(ax, TAN_3PI8) > 0) {
        z = f32_neg(f32_div(F32_ONE, ax));
        off = F32_PI_2;
    } else if (f32_cmp(ax, TAN_PI8) > 0) {
        z = f32_div(f32_sub(ax, F32_ONE), f32_add(ax, F32_ONE));
        off = F32_PI_4;
    } else {
        z = ax;
        off = 0UL;
    }

    z2 = f32_mul(z, z);
    p = f32_add(f32_mul(A_C13, z2), A_C11);
    p = f32_add(f32_mul(p, z2), A_C9);
    p = f32_add(f32_mul(p, z2), A_C7);
    p = f32_add(f32_mul(p, z2), A_C5);
    p = f32_add(f32_mul(p, z2), A_C3);
    y = f32_add(off, f32_add(z, f32_mul(z, f32_mul(z2, p))));
    if (neg) y = f32_neg(y);
    return y;
}

f32_t f32_atan2(f32_t y, f32_t x)
{
    int xneg, yneg;
    f32_t a;

    if ((x & 0x7FFFFFFFUL) == 0UL) {
        if ((y & 0x7FFFFFFFUL) == 0UL) return 0UL;
        if (y & 0x80000000UL) return f32_neg(F32_PI_2);
        return F32_PI_2;
    }
    xneg = ((x & 0x80000000UL) != 0UL);
    yneg = ((y & 0x80000000UL) != 0UL);
    a = f32_atan(f32_div(y, x));
    if (!xneg) return a;
    if (yneg) return f32_sub(a, F32_PI);
    return f32_add(a, F32_PI);
}

__naked f32_t atan(f32_t x)
{
#asm
	JP	_f32_atan
#endasm
}

__naked f32_t atan2(f32_t y, f32_t x)
{
#asm
	JP	_f32_atan2
#endasm
}
