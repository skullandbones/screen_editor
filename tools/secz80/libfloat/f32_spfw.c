/* f32_spfw.c - Demand-linked sprintf_float wrapper (-lfloat) */
#include <stdio.h>
#include <stdarg.h>

int sprintf_float(char *dst, const char *fmt, ...)
{
    va_list ap;
    int r;

    printf_float_on();
    va_start(ap, fmt);
    r = vsprintf(dst, fmt, ap);
    va_end(ap);
    return r;
}
