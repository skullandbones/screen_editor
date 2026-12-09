/*
 * limits.h - C99 Integer Type Limits for SECZ80 (8/16/32-bit Z80/Z180)
 */

#ifndef _CZ80_LIMITS_H
#define _CZ80_LIMITS_H

#define CHAR_BIT   8
#define SCHAR_MIN  (-128)
#define SCHAR_MAX  127
#define UCHAR_MAX  255
#define CHAR_MIN   (-128)
#define CHAR_MAX   127
#define SHRT_MIN   (-32767 - 1)
#define SHRT_MAX   32767
#define USHRT_MAX  65535U
#define INT_MIN    (-32767 - 1)
#define INT_MAX    32767
#define UINT_MAX   65535U
#define LONG_MIN   (-2147483647L - 1L)
#define LONG_MAX   2147483647L
#define ULONG_MAX  4294967295UL

#endif
