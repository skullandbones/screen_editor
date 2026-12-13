/*
 * cz80_obj.h - CZ01 Relocatable Object, Archive & Portable Binary I/O
 * Shared by SEZAS, SEZLD, SEZAR, and SECZ80 driver (Linux Host + CP/M-80).
 */

#ifndef CZ80_OBJ_H
#define CZ80_OBJ_H

#define CZ_OBJ_MAGIC0   'C'
#define CZ_OBJ_MAGIC1   'Z'
#define CZ_OBJ_MAGIC2   '0'
#define CZ_OBJ_MAGIC3   '1'

#define CZ_AR_MAGIC0    'C'
#define CZ_AR_MAGIC1    'Z'
#define CZ_AR_MAGIC2    'A'
#define CZ_AR_MAGIC3    'R'

#define CZ_OBJ_HDR_SZ   16
#define CZ_OBJ_SYM_SZ   30
#define CZ_OBJ_REL_SZ   6
#define CZ_AR_HDR_SZ    8
#define CZ_AR_MEM_SZ    18

#define CZ_SYM_NAME_MAX 26

/* Object header flags */
#define CZ_FLG_Z180     0x0001
#define CZ_FLG_CCP      0x0002
#define CZ_FLG_REL      0x0004
#define CZ_FLG_GC       0x0008
#define CZ_FLG_DBG      0x0010

/* Section IDs */
#define CZ_SEC_UNDEF    0
#define CZ_SEC_CODE     1
#define CZ_SEC_DATA     2
#define CZ_SEC_BSS      3
#define CZ_SEC_ABS      4

/* Symbol flags */
#define CZ_SYM_LOCAL    0
#define CZ_SYM_GLOBAL   1
#define CZ_SYM_EXTERN   2

/* Relocation types (addend stored in-place in section payload) */
#define CZ_REL_ABS16    1
#define CZ_REL_LO8      2
#define CZ_REL_HI8      3

#ifndef CZ_NO_OBJ_TYPES
typedef struct {
    unsigned int flags;
    unsigned int code_sz;
    unsigned int data_sz;
    unsigned int bss_sz;
    unsigned int sym_cnt;
    unsigned int rel_cnt;
} CzObjHdr;

typedef struct {
    char          name[CZ_SYM_NAME_MAX];
    unsigned char sec;
    unsigned char flags;
    unsigned int  val;
} CzObjSym;

typedef struct {
    unsigned char sec;
    unsigned char type;
    unsigned int  off;
    unsigned int  sym;
} CzObjRel;
#endif

#ifndef CZ_NO_FILE_IO
/* Portable binary/text file handle (BDOS FCB on __CPM__, stdio on host) */
#ifdef __CPM__
typedef struct {
    unsigned char fcb[36];
    unsigned char sec[128];
    unsigned char pos;
    unsigned char eof;
    unsigned char open;
    unsigned char is_out;
    unsigned char err;
    unsigned int  rec;
} CzFile;
#else
#include <stdio.h>
typedef struct {
    FILE         *fp;
    unsigned char open;
    unsigned char is_out;
    unsigned char err;
} CzFile;
#endif
#endif /* !CZ_NO_FILE_IO */

#ifdef __SECZ80__
#define CZ_FAST   __fastcall
#define CZ_CALLEE __callee
#elif defined(__CPM__)
#define CZ_FAST   __z88dk_fastcall
#define CZ_CALLEE
#else
#define CZ_FAST
#define CZ_CALLEE
#endif

#ifndef CZ_NO_FILE_IO
/* Portable I/O & string helpers (cz80_bio.c) */
int  czf_open_r(CzFile *f, const char *path) CZ_CALLEE;
int  czf_open_w(CzFile *f, const char *path) CZ_CALLEE;
int  czf_getc(CzFile *f) CZ_FAST;
int  czf_read(CzFile *f, unsigned char *buf, unsigned int n) CZ_CALLEE;
int  czf_putc(CzFile *f, unsigned char b) CZ_CALLEE;
int  czf_write(CzFile *f, const unsigned char *buf, unsigned int n) CZ_CALLEE;
int  czf_write_u16(CzFile *f, unsigned int v) CZ_CALLEE;
int  czf_read_u16(CzFile *f, unsigned int *out) CZ_CALLEE;
int  czf_close(CzFile *f, unsigned char pad_byte) CZ_CALLEE;
int  czf_erase(const char *path) CZ_FAST;

void cz_con_putc(char c) CZ_FAST;
void cz_con_puts(const char *s) CZ_FAST;
void cz_con_udec(unsigned int v) CZ_FAST;
void cz_con_hex4(unsigned int v) CZ_FAST;
#endif /* !CZ_NO_FILE_IO */

int          cz_b_strcmp(const char *a, const char *b) CZ_CALLEE;
int          cz_b_stricmp(const char *a, const char *b) CZ_CALLEE;
void         cz_b_strcpy(char *dst, const char *src, unsigned int maxn)
             CZ_CALLEE;
unsigned int cz_b_strlen(const char *s) CZ_FAST;
char         cz_b_toupper(char c) CZ_FAST;
void         cz_b_basename(const char *path, char *out, unsigned int maxn)
             CZ_CALLEE;

#ifdef __CPM__
int cz_cpm_cmdline(char *buf, char **argv, int max_args);
#endif

#endif /* CZ80_OBJ_H */
