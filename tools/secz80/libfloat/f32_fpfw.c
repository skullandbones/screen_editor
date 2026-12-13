/* f32_fpfw.c - Demand-linked fprintf_float wrapper (-lfloat) */
#include <stdio.h>
#include <stdarg.h>

int fprintf_float(FILE *fp, const char *fmt, ...)
{
    va_list ap;
    int r;

    printf_float_on();
    va_start(ap, fmt);
    r = vfprintf(fp, fmt, ap);
    va_end(ap);
    return r;
}
