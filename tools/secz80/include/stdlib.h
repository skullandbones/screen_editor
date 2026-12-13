/*
 * stdlib.h - Heap, Process Control, Search/Sort & Conversions for SECZ80
 */
#ifndef _CZ80_STDLIB_H
#define _CZ80_STDLIB_H

#ifndef NULL
#define NULL ((void *)0)
#endif

#define EXIT_SUCCESS 0
#define EXIT_FAILURE 1
#define RAND_MAX     32767

/* Numeric conversions */
int  __fastcall abs(int x);
long __fastcall labs(long x);
int  __fastcall atoi(const char *s);
long __fastcall atol(const char *s);
long strtol(const char *s, char **endptr, int base);
unsigned long strtoul(const char *s, char **endptr, int base);
char *itoa(int val, char *buf, int radix);
char *utoa(unsigned int val, char *buf, int radix);
char *ltoa(long val, char *buf, int radix);

/* Dynamic memory allocator */
void *sbrk(int incr);
void *malloc(unsigned int size);
void *calloc(unsigned int nmemb, unsigned int size);
void *realloc(void *ptr, unsigned int size);
void  free(void *ptr);

/* Process control */
void exit(int status);
int  atexit(void (*func)(void));
void abort(void);

/* Searching and sorting */
void  qsort(void *base, unsigned int nmemb, unsigned int size,
            int (*cmp)(const void *, const void *));
void *bsearch(const void *key, const void *base, unsigned int nmemb,
              unsigned int size, int (*cmp)(const void *, const void *));

/* Pseudo-random numbers */
int  rand(void);
void srand(unsigned int seed);

#ifdef __CPM__
#ifdef __SECZ80__
#ifndef bdos
__callee int _bdos_c(int func, int de);
#define bdos(f, d) _bdos_c((f), (d))
#endif
#else
int  bdos(int func, int de);
#endif
#endif

#endif
