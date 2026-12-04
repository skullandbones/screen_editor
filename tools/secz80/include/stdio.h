/*
 * stdio.h - Console I/O Declarations for CZ80 Phase 2
 */

#ifndef CZ80_STDIO_H
#define CZ80_STDIO_H

int  putchar(int c);
int  puts(const char *s);
int  getchar(void);
int  printf(const char *fmt, ...);
void print_int(int v);
void print_uint(unsigned int v);
void print_hex(unsigned int v);
void print_long(long v);
void print_ulong(unsigned long v);

#endif
