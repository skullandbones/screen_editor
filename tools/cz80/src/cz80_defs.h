/*
 * cz80_defs.h - Core definitions for CZ80 Phase 1 C Compiler (CZCC1)
 * Targets Z80 (-mz80) and Z180 (-mz180) CP/M-80 RomWBW.
 */

#ifndef CZ80_DEFS_H
#define CZ80_DEFS_H

/* Compiler table limits (sized for CP/M-80 TPA < 0xD000) */
#define MAX_IDENT       24
#define MAX_STR_LIT     128
#define MAX_SYMS        160
#define MAX_LOCALS      48
#define MAX_MACROS      48
#define MAX_MACRO_POOL  1024
#define MAX_STR_POOL    1536
#define MAX_STR_ENTS    96
#define MAX_INC_DEPTH   3
#define MAX_IF_DEPTH    8
#define MAX_LOOP_DEPTH  8
#define MAX_PARAMS      8
#define IN_BUF_SIZE     256
#define OUT_BUF_SIZE    512

/* Type encoding (16-bit packed descriptor)
 * bits 0..2: base type
 * bit  3   : unsigned flag
 * bits 4..7: pointer depth (0..15)
 * bit  8   : array flag
 * bit  9   : const flag
 */
#define TY_VOID         0
#define TY_CHAR         1
#define TY_INT          2
#define TY_BASE_MASK    0x0007
#define TY_UNSIGNED     0x0008
#define TY_PTR_SHIFT    4
#define TY_PTR_MASK     0x00F0
#define TY_ARRAY        0x0100
#define TY_CONST        0x0200

#define TY_UCHAR        (TY_CHAR | TY_UNSIGNED)
#define TY_UINT         (TY_INT  | TY_UNSIGNED)

/* Symbol storage classes */
#define SC_NONE         0
#define SC_GLOBAL       1
#define SC_FUNC         2
#define SC_LOCAL        3
#define SC_PARAM        4
#define SC_BUILTIN      5

/* Runtime helper bitmask flags (emit only referenced helpers) */
#define RT_MUL16        0x0001
#define RT_SDIV16       0x0002
#define RT_UDIV16       0x0004
#define RT_SHL16        0x0008
#define RT_ASR16        0x0010
#define RT_LSR16        0x0020
#define RT_SCMP         0x0040
#define RT_UCMP         0x0080
#define RT_PUTCHAR      0x0100
#define RT_PUTS         0x0200
#define RT_GETCHAR      0x0400
#define RT_BDOS         0x0800
#define RT_PRINT_INT    0x1000
#define RT_PRINT_UINT   0x2000
#define RT_PRINT_HEX    0x4000

/* Token IDs */
#define TOK_EOF         0
#define TOK_IDENT       1
#define TOK_NUM         2
#define TOK_STR         3
/* Keywords */
#define TOK_CHAR        10
#define TOK_INT         11
#define TOK_SHORT       12
#define TOK_UNSIGNED    13
#define TOK_SIGNED      14
#define TOK_VOID        15
#define TOK_CONST       16
#define TOK_STATIC      17
#define TOK_EXTERN      18
#define TOK_IF          19
#define TOK_ELSE        20
#define TOK_WHILE       21
#define TOK_FOR         22
#define TOK_DO          23
#define TOK_RETURN      24
#define TOK_BREAK       25
#define TOK_CONTINUE    26
#define TOK_SIZEOF      27
/* Single-char punctuation & operators */
#define TOK_LPAREN      40
#define TOK_RPAREN      41
#define TOK_LBRACE      42
#define TOK_RBRACE      43
#define TOK_LBRACK      44
#define TOK_RBRACK      45
#define TOK_SEMI        46
#define TOK_COMMA       47
#define TOK_PLUS        48
#define TOK_MINUS       49
#define TOK_STAR        50
#define TOK_SLASH       51
#define TOK_PERCENT     52
#define TOK_AMP         53
#define TOK_PIPE        54
#define TOK_CARET       55
#define TOK_TILDE       56
#define TOK_BANG        57
#define TOK_ASSIGN      58
#define TOK_LT          59
#define TOK_GT          60
#define TOK_QUEST       61
#define TOK_COLON       62
/* Multi-char operators */
#define TOK_EQ          70
#define TOK_NE          71
#define TOK_LE          72
#define TOK_GE          73
#define TOK_SHL         74
#define TOK_SHR         75
#define TOK_LAND        76
#define TOK_LOR         77
#define TOK_INC         78
#define TOK_DEC         79
#define TOK_PLUSEQ      80
#define TOK_MINUSEQ     81
#define TOK_STAREQ      82
#define TOK_SLASHEQ     83
#define TOK_MODEQ       84
#define TOK_ANDEQ       85
#define TOK_OREQ        86
#define TOK_XOREQ       87
#define TOK_SHLEQ       88
#define TOK_SHREQ       89

/* Lvalue descriptor for assignments & address-of */
typedef struct {
    unsigned char kind;     /* 0=none, 1=global, 2=local/param, 3=indirect */
    unsigned int  type;
    int           offset;   /* IX offset for local/param */
    char          name[MAX_IDENT];
} LVal;

#define LV_NONE         0
#define LV_GLOBAL       1
#define LV_LOCAL        2
#define LV_INDIRECT     3

/* Global/function symbol entry */
typedef struct {
    char          name[MAX_IDENT];
    unsigned int  type;
    unsigned char sclass;
    unsigned char nparams;
    unsigned int  arr_len;
    unsigned char defined;
    unsigned char has_init;
    int           init_val;
    int           init_str; /* >=0 if initialized to string pool index */
} Sym;

/* Local/parameter symbol entry */
typedef struct {
    char          name[MAX_IDENT];
    unsigned int  type;
    unsigned char sclass;
    int           offset;   /* IX displacement (positive=param, neg=local) */
    unsigned int  arr_len;
} LocalSym;

/* Macro entry */
typedef struct {
    char          name[MAX_IDENT];
    unsigned int  pool_off;
    unsigned char active;
} Macro;

/* String literal table entry */
typedef struct {
    unsigned int  pool_off;
    unsigned int  len;
    unsigned int  label_id;
} StrEnt;

/* Global compiler state */
#ifdef __CPM__
#define INC_DIR_MAX     32
#else
#define INC_DIR_MAX     256
#endif

extern unsigned char g_cpu_z180;
extern unsigned char g_preserve_ccp;
extern unsigned char g_emit_comments;
extern unsigned int  g_rt_used;
extern unsigned int  g_next_label;
extern unsigned int  g_err_count;
extern unsigned int  g_cur_line;
extern char          g_inc_dir[INC_DIR_MAX];

extern Sym           g_syms[MAX_SYMS];
extern unsigned int  g_sym_count;
extern LocalSym      g_locals[MAX_LOCALS];
extern unsigned int  g_local_count;
extern int           g_local_bytes;
extern unsigned int  g_cur_ret_type;
extern unsigned int  g_cur_ret_lbl;
extern unsigned char g_cur_has_frame;
extern unsigned char g_cur_nparams;

extern unsigned int  g_loop_brk[MAX_LOOP_DEPTH];
extern unsigned int  g_loop_cnt[MAX_LOOP_DEPTH];
extern unsigned char g_loop_sp;

extern unsigned char g_tok;
extern int           g_tok_val;
extern char          g_tok_str[MAX_STR_LIT];
extern unsigned int  g_tok_slen;

/* I/O layer (cz80_io.c) */
int  io_open_in(const char *path);
void io_close_in(void);
int  io_getc(void);
int  io_push_include(const char *name);
int  io_open_out(const char *path);
void io_close_out(void);
void io_putc(char c);
void io_puts(const char *s);
void io_put_dec(int v);
void io_put_udec(unsigned int v);
void io_put_hex4(unsigned int v);
void io_err_msg(const char *msg);
void io_err_sym(const char *msg, const char *sym);
void io_info(const char *msg);

/* String helpers (cz80_io.c) */
int  cz_strcmp(const char *a, const char *b);
void cz_strcpy(char *dst, const char *src, unsigned int maxn);
unsigned int cz_strlen(const char *s);

/* Lexer & Preprocessor (cz80_lex.c) */
void lex_init(void);
void lex_next(void);
int  lex_expect(unsigned char tok, const char *msg);
int  lex_match(unsigned char tok);

/* Type helpers & Emitter (cz80_emit.c) */
unsigned int ty_ptr_depth(unsigned int t);
unsigned int ty_deref(unsigned int t);
unsigned int ty_ptr_to(unsigned int t);
unsigned int ty_is_unsigned(unsigned int t);
unsigned int ty_is_char(unsigned int t);
unsigned int ty_elem_size(unsigned int t);
unsigned int ty_size(unsigned int t);
unsigned int new_label(void);
int          add_string_lit(const char *s, unsigned int len);

void emit_line(const char *s);
void emit_label(unsigned int id);
void emit_fn_label(const char *name);
void emit_global_label(const char *name);
void emit_jp(const char *cc, unsigned int lbl);
void emit_ld_hl_num(int val);
void emit_load_lval(LVal *lv);
void emit_store_lval(LVal *lv);
void emit_addr_lval(LVal *lv);
void emit_sign_ext_l(void);
void emit_zero_ext_l(void);
void emit_prologue(void);
void emit_header(void);
void emit_footer(void);

/* Symbol helpers (cz80_stmt.c) */
Sym      *sym_find(const char *name);
Sym      *sym_add(const char *name, unsigned int type, unsigned char sc);
LocalSym *local_find(const char *name);
LocalSym *local_add(const char *name, unsigned int type, unsigned char sc,
                    int off, unsigned int arr_len);
void      register_builtins(void);

/* Expression parser & codegen (cz80_expr.c) */
unsigned int parse_expr(void);
unsigned int parse_assign(void);
int          parse_const_expr(void);
unsigned int parse_base_type(unsigned char *out_sc);
unsigned int parse_type_spec(unsigned char *out_sc);
int          is_type_token(unsigned char tok);

/* Statement & translation unit parser (cz80_stmt.c) */
void parse_translation_unit(void);

#endif /* CZ80_DEFS_H */
