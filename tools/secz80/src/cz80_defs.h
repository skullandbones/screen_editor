/*
 * cz80_defs.h - Portable I/O & string declarations for SEZOPT (cz80_io.c)
 * Dual-target: Linux host (sezopt) and native CP/M-80 (SEZOPT.COM).
 */

#ifndef CZ80_DEFS_H
#define CZ80_DEFS_H

#define MAX_INC_DEPTH   3

#ifdef __CPM__
#define INC_DIR_MAX     32
#else
#define INC_DIR_MAX     256
#endif

extern unsigned int  g_err_count;
extern unsigned int  g_cur_line;
extern char          g_inc_dir[INC_DIR_MAX];

/* I/O layer (cz80_io.c) */
int  io_open_in(const char *path);
void io_close_in(void);
int  io_getc(void);
int  io_push_include(const char *name);
int  io_open_out(const char *path);
int  io_close_out(void);
void io_putc(char c);
void io_puts(const char *s);
void io_put_dec(int v);
void io_put_udec(unsigned int v);
void io_put_hex4(unsigned int v);
void io_err_msg(const char *msg);
void io_err_sym(const char *msg, const char *sym);
void io_warn_sym(const char *msg, const char *sym);
#ifdef __SECZ80__
#define CZ_IO_FAST __fastcall
#elif defined(__CPM__)
#define CZ_IO_FAST __z88dk_fastcall
#else
#define CZ_IO_FAST
#endif

void io_info(const char *msg);
void io_abort_submit(void);
void cz_con_putc(char c) CZ_IO_FAST;
void cz_con_puts(const char *s) CZ_IO_FAST;
void cz_con_udec(unsigned int v) CZ_IO_FAST;

/* String helpers (cz80_io.c) */
int  cz_strcmp(const char *a, const char *b);
void cz_strcpy(char *dst, const char *src, unsigned int maxn);
unsigned int cz_strlen(const char *s);

#endif /* CZ80_DEFS_H */
