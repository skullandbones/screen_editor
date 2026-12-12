/* f32_exp.c - Range-reduced exp(x) for IEEE-754 single precision */
#include <float32.h>

#define EXP_MAX  0x42B17218UL  /*  88.7228 */
#define EXP_MIN  0xC2AEAC50UL  /* -87.3365 */
#define E_C2     0x3F000000UL  /* 1/2   */
#define E_C3     0x3E2AAAABUL  /* 1/6   */
#define E_C4     0x3D2AAAABUL  /* 1/24  */
#define E_C5     0x3C088889UL  /* 1/120 */
#define E_C6     0x3AB60B61UL  /* 1/720 */

f32_t f32_exp(f32_t x)
{
    f32_t kf, r, p;
    int k;

    if ((x & 0x7FFFFFFFUL) == 0UL) return F32_ONE;
    if (f32_cmp(x, EXP_MAX) > 0) return 0x7F800000UL;
    if (f32_cmp(x, EXP_MIN) < 0) return 0UL;

    kf = f32_floor(f32_add(f32_mul(x, F32_LOG2E), F32_HALF));
    k = f32_to_int(kf);
    r = f32_sub(x, f32_mul(kf, F32_LN2));

    p = f32_add(f32_mul(E_C6, r), E_C5);
    p = f32_add(f32_mul(p, r), E_C4);
    p = f32_add(f32_mul(p, r), E_C3);
    p = f32_add(f32_mul(p, r), E_C2);
    p = f32_add(f32_mul(p, r), F32_ONE);
    p = f32_add(f32_mul(p, r), F32_ONE);
    return f32_ldexp(p, k);
}

__naked f32_t exp(f32_t x)
{
#asm
	JP	_f32_exp
#endasm
}
