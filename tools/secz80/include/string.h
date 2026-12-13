/*
 * string.h - Hand-tuned Z80 string & memory routines for SECZ80 LIBC.LIB
 */
#ifndef _CZ80_STRING_H
#define _CZ80_STRING_H

#ifndef NULL
#define NULL ((void *)0)
#endif

unsigned int __fastcall strlen(const char *s);
__callee char *strcpy(char *dst, const char *src);
__callee char *strncpy(char *dst, const char *src, unsigned int n);
__callee char *strcat(char *dst, const char *src);
char *strncat(char *dst, const char *src, unsigned int n);
__callee int   strcmp(const char *a, const char *b);
int   strncmp(const char *a, const char *b, unsigned int n);
__callee char *strchr(const char *s, int ch);
char *strrchr(const char *s, int ch);
char *strstr(const char *hay, const char *ndl);
char *strtok(char *s, const char *delim);
__callee void *memcpy(void *dst, const void *src, unsigned int n);
void *memmove(void *dst, const void *src, unsigned int n);
__callee void *memset(void *dst, int ch, unsigned int n);
__callee int   memcmp(const void *a, const void *b, unsigned int n);
void *memchr(const void *s, int ch, unsigned int n);

#endif
