/*
 * stdint.h - C99 Fixed-Width Integer Types for SECZ80 (Z80/Z180, ILP16/LP32)
 */

#ifndef _CZ80_STDINT_H
#define _CZ80_STDINT_H

typedef signed char    int8_t;
typedef unsigned char  uint8_t;
typedef int            int16_t;
typedef unsigned int   uint16_t;
typedef long           int32_t;
typedef unsigned long  uint32_t;
typedef int            intptr_t;
typedef unsigned int   uintptr_t;

#define INT8_MIN       (-128)
#define INT8_MAX       127
#define UINT8_MAX      255
#define INT16_MIN      (-32767 - 1)
#define INT16_MAX      32767
#define UINT16_MAX     65535U
#define INT32_MIN      (-2147483647L - 1L)
#define INT32_MAX      2147483647L
#define UINT32_MAX     4294967295UL
#define INTPTR_MIN     INT16_MIN
#define INTPTR_MAX     INT16_MAX
#define UINTPTR_MAX    UINT16_MAX

#endif
