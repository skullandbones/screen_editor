/*==============================================================================
 * Z80ASM.H: In-Editor 2-Pass Zilog Z80 Assembler Plugin for Linux SE (.so)
 *
 * Shared data structures, symbol table, error diagnostics, configuration, and
 * encoder/expression interfaces for plugins/z80asm.so.
 *============================================================================*/

#ifndef Z80ASM_H
#define Z80ASM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "se_plugin_abi.h"

#define Z80_MAX_SYMBOLS     4096
#define Z80_HASH_BUCKETS    512
#define Z80_MAX_ERRORS      128
#define Z80_SYM_NAME_MAX    48
#define Z80_ERR_MSG_MAX     96
#define Z80_LINE_MAX        1024
#define Z80_COM_ORIGIN      0x0100u
#define Z80_MAX_IMAGE       65536u
#define Z80_PATH_MAX        1024
#define Z80_MAX_COND_DEPTH  16
#define Z80_MAX_INC_DEPTH   16

typedef struct {
    char     name[Z80_SYM_NAME_MAX];
    uint16_t value;
    int      defined;
    int      is_equ;
    uint16_t def_line;
    int      next;
} z80_sym_t;

typedef struct {
    uint16_t line_no;   /* 1-based line number */
    char     msg[Z80_ERR_MSG_MAX];
} z80_err_t;

typedef struct {
    int case_sensitive;
    int prompt_output;
    int emit_lst;
    int emit_sym;
} z80_cfg_t;

typedef struct {
    /* Configuration */
    z80_cfg_t cfg;

    /* Assembly pass state */
    int      pass;          /* 1 or 2 */
    uint16_t cur_line;      /* 1-based current source line */
    uint32_t pc;            /* Current location counter */
    uint32_t origin;        /* First emitted origin (default 0x0100) */
    uint32_t min_addr;      /* Lowest emitted address */
    uint32_t max_addr;      /* Highest emitted address + 1 */
    int      has_emitted;   /* Non-zero once any byte is emitted */
    int      org_set;       /* Non-zero once ORG seen */
    int      end_seen;      /* Non-zero once END seen */

    /* Conditional assembly & INCLUDE state */
    int      cond_sp;
    uint8_t  cond_active[Z80_MAX_COND_DEPTH];
    uint8_t  cond_parent[Z80_MAX_COND_DEPTH];
    uint8_t  cond_else[Z80_MAX_COND_DEPTH];
    int      inc_depth;
    char     base_dir[Z80_PATH_MAX];

    /* Optional Pass 2 listing stream */
    void    *lst_fp;
    uint32_t line_start_pc;
    uint8_t  line_bytes[8];
    int      line_byte_cnt;

    /* Output binary image (indexed by address - Z80_COM_ORIGIN) */
    uint8_t  image[Z80_MAX_IMAGE];
    uint32_t image_len;

    /* Symbol table */
    z80_sym_t syms[Z80_MAX_SYMBOLS];
    int       sym_count;
    int       buckets[Z80_HASH_BUCKETS];

    /* Diagnostics */
    z80_err_t errors[Z80_MAX_ERRORS];
    int       err_count;
    int       total_lines;
} z80asm_ctx_t;

/*----------------------------------------------------------------------------
 * Expression & Symbol Table Helpers (z80asm_expr.c)
 *--------------------------------------------------------------------------*/
void z80_ctx_init(z80asm_ctx_t *ctx, const z80_cfg_t *cfg);
void z80_add_error(z80asm_ctx_t *ctx, uint16_t line_no, const char *fmt, ...);

int  z80_sym_find(const z80asm_ctx_t *ctx, const char *name);
int  z80_sym_define(z80asm_ctx_t *ctx, const char *name, uint16_t val,
                    int is_equ, uint16_t line_no);

const char *z80_skip_ws(const char *p);
int  z80_is_ident_start(char c);
int  z80_is_ident_char(char c);
void z80_str_upper(char *dst, const char *src, size_t max_len);
int  z80_strcasecmp_local(const char *a, const char *b);

/* Evaluate 16-bit expression. Returns 1 on success, 0 on syntax error.
 * Sets *unresolved = 1 if an undefined symbol was encountered during Pass 1. */
int  z80_eval_expr(z80asm_ctx_t *ctx, const char **pp, int32_t *out_val,
                   int *unresolved);

/* Evaluate entire trimmed string as expression. */
int  z80_eval_str(z80asm_ctx_t *ctx, const char *s, int32_t *out_val,
                  int *unresolved);

/*----------------------------------------------------------------------------
 * Instruction Encoder & Two-Pass Driver (z80asm_enc.c)
 *--------------------------------------------------------------------------*/
void z80_emit_byte(z80asm_ctx_t *ctx, uint8_t b);
void z80_emit_word(z80asm_ctx_t *ctx, uint16_t w);
void z80_assemble_line(z80asm_ctx_t *ctx, const char *line);
int  z80_assemble_host(z80asm_ctx_t *ctx, const se_host_api_t *host);
int  z80_write_sym_file(const z80asm_ctx_t *ctx, const char *path);
int  z80_write_lst_file(z80asm_ctx_t *ctx, const se_host_api_t *host,
                        const char *path);

#endif /* Z80ASM_H */
