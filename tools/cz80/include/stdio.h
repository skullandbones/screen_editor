/*
 * stdio.h - Minimal Console I/O Declarations for CZ80 Phase 1
 */

#ifndef CZ80_STDIO_H
#define CZ80_STDIO_H

int  putchar(int c);
int  puts(const char *s);
int  getchar(void);
void print_int(int v);
void print_uint(unsigned int v);
void print_hex(unsigned int v);

#endif
