/*
 * string.h - Hand-tuned Z80 string & memory routines for CZ80 LIBC.LIB
 */
#ifndef _CZ80_STRING_H
#define _CZ80_STRING_H

unsigned int strlen(const char *s);
char *strcpy(char *dst, const char *src);
int strcmp(const char *a, const char *b);
void *memcpy(void *dst, const void *src, unsigned int n);
void *memset(void *dst, int ch, unsigned int n);
int memcmp(const void *a, const void *b, unsigned int n);

#endif
