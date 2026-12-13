/*
 * stdio.h - Buffered Standard I/O, Formatter & Scanner for SECZ80 LIBC.LIB
 */

#ifndef CZ80_STDIO_H
#define CZ80_STDIO_H

#ifndef _CZ80_VA_LIST_T
#define _CZ80_VA_LIST_T
typedef char *va_list;
#endif

#ifndef NULL
#define NULL ((void *)0)
#endif

#ifndef EOF
#define EOF  (-1)
#endif

#ifndef SEEK_SET
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2
#endif

#define BUFSIZ       128
#define FOPEN_MAX    8
#define FILENAME_MAX 16

typedef struct _cz_file FILE;

extern FILE *stdin;
extern FILE *stdout;
extern FILE *stderr;

/* Console & legacy helpers */
int  putchar(int c);
int  puts(const char *s);
int  getchar(void);
void print_int(int v);
void print_uint(unsigned int v);
void print_hex(unsigned int v);
void print_long(long v);
void print_ulong(unsigned long v);

/* Buffered FILE streams */
FILE *fopen(const char *path, const char *mode);
int   fclose(FILE *fp);
int   fflush(FILE *fp);
unsigned int fread(void *ptr, unsigned int size, unsigned int nmemb,
                   FILE *fp);
unsigned int fwrite(const void *ptr, unsigned int size, unsigned int nmemb,
                    FILE *fp);
int   fgetc(FILE *fp);
int   fputc(int c, FILE *fp);
int   ungetc(int c, FILE *fp);
char *fgets(char *s, int n, FILE *fp);
int   fputs(const char *s, FILE *fp);
int   fseek(FILE *fp, long offset, int whence);
long  ftell(FILE *fp);
void  rewind(FILE *fp);
int   feof(FILE *fp);
int   ferror(FILE *fp);
void  clearerr(FILE *fp);
int   remove(const char *path);
int   rename(const char *oldpath, const char *newpath);

#define getc(fp)    fgetc(fp)
#define putc(c, fp) fputc((c), (fp))

/* Formatted output */
int  printf(const char *fmt, ...);
int  fprintf(FILE *fp, const char *fmt, ...);
int  sprintf(char *dst, const char *fmt, ...);
int  snprintf(char *dst, unsigned int size, const char *fmt, ...);
int  vprintf(const char *fmt, va_list ap);
int  vfprintf(FILE *fp, const char *fmt, va_list ap);
int  vsprintf(char *dst, const char *fmt, va_list ap);
int  vsnprintf(char *dst, unsigned int size, const char *fmt, va_list ap);

/* Opt-in float %f formatting (requires -lfloat) */
void printf_float_on(void);
int  printf_float(const char *fmt, ...);
int  sprintf_float(char *dst, const char *fmt, ...);
int  fprintf_float(FILE *fp, const char *fmt, ...);

/* Formatted input */
int  sscanf(const char *str, const char *fmt, ...);
int  fscanf(FILE *fp, const char *fmt, ...);

#endif
