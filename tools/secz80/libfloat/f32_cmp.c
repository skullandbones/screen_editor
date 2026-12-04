/* f32_cmp.c - IEEE-754 single-precision comparison (-1, 0, +1) */
#include <float32.h>

int f32_cmp(f32_t a, f32_t b)
{
    unsigned long ma, mb;
    int sa, sb;

    ma = a & 0x7FFFFFFFUL;
    mb = b & 0x7FFFFFFFUL;
    if (ma == 0UL && mb == 0UL) return 0;

    sa = (a & 0x80000000UL) ? 1 : 0;
    sb = (b & 0x80000000UL) ? 1 : 0;
    if (sa != sb) return sa ? -1 : 1;
    if (ma == mb) return 0;
    if (sa) return (ma > mb) ? -1 : 1;
    return (ma < mb) ? -1 : 1;
}
