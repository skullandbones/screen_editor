/* f32_prt.c - Formatted decimal output for IEEE-754 f32_t */
#include <stdio.h>
#include <float32.h>

void f32_print(f32_t a, int frac_digits)
{
    f32_t ten, rnd, frac;
    int ip, d, i;

    if ((a & 0x80000000UL) != 0UL && (a & 0x7FFFFFFFUL) != 0UL) {
        putchar('-');
        a = f32_abs(a);
    }
    ten = f32_from_int(10);
    rnd = F32_HALF;
    for (i = 0; i < frac_digits; i++) {
        rnd = f32_div(rnd, ten);
    }
    a = f32_add(a, rnd);
    ip = f32_to_int(a);
    print_int(ip);
    if (frac_digits <= 0) return;
    putchar('.');
    frac = f32_sub(a, f32_from_int(ip));
    for (i = 0; i < frac_digits; i++) {
        frac = f32_mul(frac, ten);
        d = f32_to_int(frac);
        if (d < 0) d = 0;
        if (d > 9) d = 9;
        putchar('0' + d);
        frac = f32_sub(frac, f32_from_int(d));
    }
}
