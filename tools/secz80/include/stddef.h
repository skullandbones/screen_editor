/*
 * stddef.h - C99 Standard Definitions for SECZ80
 */

#ifndef _CZ80_STDDEF_H
#define _CZ80_STDDEF_H

typedef unsigned int size_t;
typedef int          ptrdiff_t;

#ifndef NULL
#define NULL ((void *)0)
#endif

#define offsetof(st, m) ((size_t)&(((st *)0)->m))

#endif
