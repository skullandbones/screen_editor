/* f32_trig.c - Range-reduced sin, cos, tan for IEEE-754 single precision */
#include <float32.h>

#define S_C3 0xBE2AAAABUL  /* -1/6 */
#define S_C5 0x3C088889UL  /*  1/120 */
#define S_C7 0xB9500D01UL  /* -1/5040 */
#define S_C9 0x3638EF1DUL  /*  1/362880 */

#define C_C2 0xBF000000UL  /* -1/2 */
#define C_C4 0x3D2AAAABUL  /*  1/24 */
#define C_C6 0xBAB60B61UL  /* -1/720 */
#define C_C8 0x37D00D01UL  /*  1/40320 */

static f32_t poly_sin(f32_t r)
{
    f32_t r2, p;

    r2 = f32_mul(r, r);
    p = f32_add(f32_mul(S_C9, r2), S_C7);
    p = f32_add(f32_mul(p, r2), S_C5);
    p = f32_add(f32_mul(p, r2), S_C3);
    return f32_add(r, f32_mul(r, f32_mul(r2, p)));
}

static f32_t poly_cos(f32_t r)
{
    f32_t r2, p;

    r2 = f32_mul(r, r);
    p = f32_add(f32_mul(C_C8, r2), C_C6);
    p = f32_add(f32_mul(p, r2), C_C4);
    p = f32_add(f32_mul(p, r2), C_C2);
    return f32_add(F32_ONE, f32_mul(r2, p));
}

static f32_t trig_core(f32_t x, int quad_off)
{
    f32_t kf, r, y;
    int k, q;

    kf = f32_floor(f32_add(f32_mul(x, F32_2_PI), F32_HALF));
    k = f32_to_int(kf);
    r = f32_sub(x, f32_mul(kf, F32_PI_2));
    q = (k + quad_off) & 3;
    if ((q & 1) == 0) y = poly_sin(r);
    else y = poly_cos(r);
    if (q & 2) y = f32_neg(y);
    return y;
}

f32_t f32_sin(f32_t x)
{
    return trig_core(x, 0);
}

f32_t f32_cos(f32_t x)
{
    return trig_core(x, 1);
}

f32_t f32_tan(f32_t x)
{
    f32_t s, c;

    s = trig_core(x, 0);
    c = trig_core(x, 1);
    return f32_div(s, c);
}

__naked f32_t sin(f32_t x)
{
#asm
	JP	_f32_sin
#endasm
}

__naked f32_t cos(f32_t x)
{
#asm
	JP	_f32_cos
#endasm
}

__naked f32_t tan(f32_t x)
{
#asm
	JP	_f32_tan
#endasm
}
