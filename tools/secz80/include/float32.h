/*
 * float32.h - Software IEEE-754 Single-Precision Library (-lfloat)
 * Linked strictly on demand via LIBFLOAT.LIB (self-compiled by CZ80).
 */
#ifndef _CZ80_FLOAT32_H
#define _CZ80_FLOAT32_H

typedef unsigned long f32_t;

#define F32_ZERO  0x00000000UL
#define F32_HALF  0x3F000000UL
#define F32_ONE   0x3F800000UL
#define F32_TWO   0x40000000UL
#define F32_PI    0x40490FDBUL

f32_t f32_from_int(int v);
int   f32_to_int(f32_t a);
f32_t f32_neg(f32_t a);
f32_t f32_abs(f32_t a);
f32_t f32_add(f32_t a, f32_t b);
f32_t f32_sub(f32_t a, f32_t b);
f32_t f32_mul(f32_t a, f32_t b);
f32_t f32_div(f32_t a, f32_t b);
int   f32_cmp(f32_t a, f32_t b);
f32_t f32_sqrt(f32_t a);
void  f32_print(f32_t a, int frac_digits);

#endif
