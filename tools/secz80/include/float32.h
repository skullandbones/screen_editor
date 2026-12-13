/*
 * float32.h - Software IEEE-754 Single-Precision Library (-lfloat)
 * Linked strictly on demand via LIBFLOAT.LIB (self-compiled by SECZ80).
 */
#ifndef _CZ80_FLOAT32_H
#define _CZ80_FLOAT32_H

typedef unsigned long f32_t;

#define F32_ZERO    0x00000000UL
#define F32_HALF    0x3F000000UL
#define F32_ONE     0x3F800000UL
#define F32_TWO     0x40000000UL
#define F32_PI      0x40490FDBUL
#define F32_PI_2    0x3FC90FDBUL
#define F32_PI_4    0x3F490FDBUL
#define F32_2_PI    0x3F22F983UL
#define F32_E       0x402DF854UL
#define F32_LN2     0x3F317218UL
#define F32_LN10    0x40135D8EUL
#define F32_LOG2E   0x3FB8AA3BUL
#define F32_LOG10E  0x3EDE5BD9UL
#define F32_SQRT2   0x3FB504F3UL

f32_t         f32_from_int(int v);
f32_t         f32_from_uint(unsigned int v);
f32_t         f32_from_long(long v);
f32_t         f32_from_ulong(unsigned long v);
int           f32_to_int(f32_t a);
unsigned int  f32_to_uint(f32_t a);
long          f32_to_long(f32_t a);
unsigned long f32_to_ulong(f32_t a);
f32_t         f32_neg(f32_t a);
f32_t         f32_abs(f32_t a);
f32_t         f32_add(f32_t a, f32_t b);
f32_t         f32_sub(f32_t a, f32_t b);
f32_t         f32_mul(f32_t a, f32_t b);
f32_t         f32_mul_z180(f32_t a, f32_t b);
f32_t         f32_div(f32_t a, f32_t b);
int           f32_cmp(f32_t a, f32_t b);
f32_t         f32_sqrt(f32_t a);
f32_t         f32_floor(f32_t x);
f32_t         f32_ceil(f32_t x);
f32_t         f32_fmod(f32_t x, f32_t y);
f32_t         f32_ldexp(f32_t x, int n);
f32_t         f32_sin(f32_t x);
f32_t         f32_cos(f32_t x);
f32_t         f32_tan(f32_t x);
f32_t         f32_atan(f32_t x);
f32_t         f32_atan2(f32_t y, f32_t x);
f32_t         f32_exp(f32_t x);
f32_t         f32_log(f32_t x);
f32_t         f32_log10(f32_t x);
f32_t         f32_pow(f32_t x, f32_t y);
void          f32_print(f32_t a, int frac_digits);

#endif
