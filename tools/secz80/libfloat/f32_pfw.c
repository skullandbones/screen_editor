/* f32_pfw.c - Demand-linked printf_float wrapper (-lfloat) */
#include <stdio.h>
#include <stdarg.h>

int printf_float(const char *fmt, ...)
{
    va_list ap;
    int r;

    printf_float_on();
    va_start(ap, fmt);
    r = vprintf(fmt, ap);
    va_end(ap);
    return r;
}
