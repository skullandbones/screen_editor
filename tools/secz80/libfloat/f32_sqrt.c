/* f32_sqrt.c - IEEE-754 single-precision sqrt (Newton-Raphson) */
#include <float32.h>

f32_t f32_sqrt(f32_t a)
{
    int ea, er, i;
    f32_t x;

    if ((a & 0x7FFFFFFFUL) == 0UL || (a & 0x80000000UL) != 0UL) {
        return 0UL;
    }
    ea = (int)((a >> 23) & 0xFFUL);
    er = ((ea - 127) >> 1) + 127;
    x = ((unsigned long)er << 23) | ((a & 0x007FFFFFUL) >> 1);

    for (i = 0; i < 6; i++) {
        x = f32_mul(F32_HALF, f32_add(x, f32_div(a, x)));
    }
    return x;
}

__naked f32_t sqrt(f32_t a)
{
#asm
	JP	_f32_sqrt
#endasm
}
