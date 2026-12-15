/*
 * f32demo.c - SECZ80 IEEE-754 Single-Precision Float Sample (-LFLOAT)
 *
 * Build on CP/M:
 *   SECZ80 -O2 -CPP -LFLOAT -T A: -O F32DEMO.COM F32DEMO.C
 */
#include <stdio.h>
#include <math.h>

int main(void)
{
    float pi = 3.1415927f;
    float e  = 2.7182818f;
    float r  = sqrt(2.0f);
    float s  = sin(pi / 6.0f);
    float p  = pi * e;

    printf("F32 sqrt(2)=%ld sin(pi/6)=%ld pi*e=%ld\n",
           (long)(r * 10000.0f + 0.5f),
           (long)(s * 10000.0f + 0.5f),
           (long)(p * 10000.0f + 0.5f));
    return 0;
}
