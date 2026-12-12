/*
 * math.h - IEEE-754 Single-Precision Math Library for SECZ80 (-lfloat)
 * Functions operate on f32_t (IEEE-754 single precision, <float32.h>).
 */
#ifndef _CZ80_MATH_H
#define _CZ80_MATH_H

#include <float32.h>

#define M_PI     0x40490FDBUL  /* 3.14159265 */
#define M_PI_2   0x3FC90FDBUL  /* 1.57079633 */
#define M_PI_4   0x3F490FDBUL  /* 0.78539816 */
#define M_2PI    0x40C90FDBUL  /* 6.28318531 */
#define M_1_PI   0x3EA2F983UL  /* 0.31830989 */
#define M_2_PI   0x3F22F983UL  /* 0.63661977 */
#define M_E      0x402DF854UL  /* 2.71828183 */
#define M_LN2    0x3F317218UL  /* 0.69314718 */
#define M_LN10   0x40135D8EUL  /* 2.30258509 */
#define M_LOG2E  0x3FB8AA3BUL  /* 1.44269504 */
#define M_LOG10E 0x3EDE5BD9UL  /* 0.43429448 */
#define M_SQRT2  0x3FB504F3UL  /* 1.41421356 */

f32_t f32_floor(f32_t x);
f32_t f32_ceil(f32_t x);
f32_t f32_fmod(f32_t x, f32_t y);
f32_t f32_ldexp(f32_t x, int n);
f32_t f32_sin(f32_t x);
f32_t f32_cos(f32_t x);
f32_t f32_tan(f32_t x);
f32_t f32_atan(f32_t x);
f32_t f32_atan2(f32_t y, f32_t x);
f32_t f32_exp(f32_t x);
f32_t f32_log(f32_t x);
f32_t f32_log10(f32_t x);
f32_t f32_pow(f32_t x, f32_t y);

#define fabs(x)      f32_abs(x)
#define sqrt(x)      f32_sqrt(x)
#define floor(x)     f32_floor(x)
#define ceil(x)      f32_ceil(x)
#define fmod(x, y)   f32_fmod((x), (y))
#define ldexp(x, n)  f32_ldexp((x), (n))
#define sin(x)       f32_sin(x)
#define cos(x)       f32_cos(x)
#define tan(x)       f32_tan(x)
#define atan(x)      f32_atan(x)
#define atan2(y, x)  f32_atan2((y), (x))
#define exp(x)       f32_exp(x)
#define log(x)       f32_log(x)
#define log10(x)     f32_log10(x)
#define pow(x, y)    f32_pow((x), (y))

#endif
