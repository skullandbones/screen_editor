/*
 * cz80_defs.h - Core definitions for SECZ80 Phase 2 C Compiler (SEZCC1)
 * Targets Z80 (-mz80) and Z180 (-mz180) CP/M-80 RomWBW.
 */

#ifndef CZ80_DEFS_H
#define CZ80_DEFS_H

/* Compiler table limits (sized for CP/M-80 TPA < 0xD000) */
#ifdef __CPM__
#define MAX_IDENT       18
#define MAX_STR_LIT     96
#define MAX_SYMS        64
#define MAX_LOCALS      28
#define MAX_MACROS      28
#define MAX_MACRO_POOL  384
#define MAX_STR_POOL    640
#define MAX_STR_ENTS    40
#define MAX_STRUCTS     10
#define MAX_FIELDS      32
#define MAX_ENUMS       20
#define MAX_TYPEDEFS    16
#define MAX_GOTOS       8
#define MAX_CASES       20
#else
#define MAX_IDENT       24
#define MAX_STR_LIT     128
#define MAX_SYMS        160
#define MAX_LOCALS      48
#define MAX_MACROS      48
#define MAX_MACRO_POOL  1024
#define MAX_STR_POOL    1536
#define MAX_STR_ENTS    96
#define MAX_STRUCTS     16
#define MAX_FIELDS      64
#define MAX_ENUMS       48
#define MAX_TYPEDEFS    32
#define MAX_GOTOS       16
#define MAX_CASES       32
#endif
#define MAX_INC_DEPTH   3
#define MAX_IF_DEPTH    8
#define MAX_LOOP_DEPTH  8
#define MAX_PARAMS      8

/* Type encoding (16-bit packed descriptor)
 * bits 0..2  : base type (0..5)
 * bit  3     : unsigned flag
 * bits 4..6  : pointer depth (0..7)
 * bit  7     : array flag
 * bit  8     : const flag
 * bit  9     : volatile flag
 * bits 10..15: struct/union tag index (0..63)
 */
#define TY_VOID         0
#define TY_CHAR         1
#define TY_INT          2
#define TY_LONG         3
#define TY_STRUCT       4
#define TY_FUNCPTR      5
#define TY_BOOL         6
#define TY_BASE_MASK    0x0007
#define TY_UNSIGNED     0x0008
#define TY_PTR_SHIFT    4
#define TY_PTR_MASK     0x0070
#define TY_ARRAY        0x0080
#define TY_CONST        0x0100
#define TY_VOLATILE     0x0200
#define TY_TAG_SHIFT    10
#define TY_TAG_MASK     0xFC00

#define TY_UCHAR        (TY_CHAR | TY_UNSIGNED)
#define TY_UINT         (TY_INT  | TY_UNSIGNED)
#define TY_ULONG        (TY_LONG | TY_UNSIGNED)

/* Symbol storage classes */
#define SC_NONE         0
#define SC_GLOBAL       1
#define SC_FUNC         2
#define SC_LOCAL        3
#define SC_PARAM        4
#define SC_BUILTIN      5
#define SC_STATIC_LOC   6

/* Function / symbol attribute flags */
#define FN_FASTCALL     0x01
#define FN_NAKED        0x02
#define FN_STATIC       0x04
#define FN_EXTERN       0x08
#define FN_VARARG       0x10
#define FN_DECLARED     0x20
#define FN_DEFINED      0x40
#define FN_HAS_INIT     0x80

/* Runtime helper bitmask 1 (16-bit + core I/O) */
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
#define RT_CALL_HL      0x8000

/* Runtime helper bitmask 2 (32-bit long + I/O ports) */
#define RT2_LADD        0x0001
#define RT2_LSUB        0x0002
#define RT2_LMUL        0x0004
#define RT2_LUDIV       0x0008
#define RT2_LSDIV       0x0010
#define RT2_LSHL        0x0020
#define RT2_LLSR        0x0040
#define RT2_LASR        0x0080
#define RT2_LBIT        0x0100
#define RT2_LCMP        0x0200
#define RT2_LPROM       0x0400
#define RT2_LNEG        0x0800
#define RT2_PRINT_LONG  0x1000
#define RT2_PRINT_ULONG 0x2000
#define RT2_INP         0x4000
#define RT2_OUTP        0x8000

/* Token IDs */
#define TOK_EOF         0
#define TOK_IDENT       1
#define TOK_NUM         2
#define TOK_STR         3
/* Keywords */
#define TOK_BOOL        7
#define TOK_INLINE      8
#define TOK_RESTRICT    9
#define TOK_CHAR        10
#define TOK_INT         11
#define TOK_SHORT       12
#define TOK_LONG        13
#define TOK_UNSIGNED    14
#define TOK_SIGNED      15
#define TOK_VOID        16
#define TOK_CONST       17
#define TOK_VOLATILE    18
#define TOK_STATIC      19
#define TOK_EXTERN      20
#define TOK_STRUCT      21
#define TOK_UNION       22
#define TOK_ENUM        23
#define TOK_TYPEDEF     24
#define TOK_IF          25
#define TOK_ELSE        26
#define TOK_WHILE       27
#define TOK_FOR         28
#define TOK_DO          29
#define TOK_SWITCH      30
#define TOK_CASE        31
#define TOK_DEFAULT     32
#define TOK_GOTO        33
#define TOK_RETURN      34
#define TOK_BREAK       35
#define TOK_CONTINUE    36
#define TOK_SIZEOF      37
#define TOK_FASTCALL    38
#define TOK_NAKED       39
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
#define TOK_DOT         63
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
#define TOK_ARROW       90
#define TOK_ELLIPSIS    91

#ifndef CZ_IO_ONLY
/* Lvalue descriptor */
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
    unsigned char fn_flags;
    unsigned char p_long_mask;
    unsigned int  arr_len;
    long          init_val;
    int           init_str;
} Sym;

/* Local/parameter symbol entry */
typedef struct {
    char          name[MAX_IDENT];
    unsigned int  type;
    unsigned char sclass;
    int           offset;
    unsigned int  arr_len;
} LocalSym;

/* Struct / union definition */
typedef struct {
    char          name[MAX_IDENT];
    unsigned int  size;
    unsigned char is_union;
    unsigned char field_start;
    unsigned char field_count;
} StructDef;

/* Struct / union field entry */
typedef struct {
    char          name[MAX_IDENT];
    unsigned int  type;
    unsigned int  offset;
    unsigned int  arr_len;
} FieldDef;

/* Enum constant entry */
typedef struct {
    char          name[MAX_IDENT];
    int           val;
} EnumVal;

/* Typedef alias entry */
typedef struct {
    char          name[MAX_IDENT];
    unsigned int  type;
} TypedefEnt;

/* Per-function goto label */
typedef struct {
    char          name[MAX_IDENT];
    unsigned int  lbl_id;
} GotoLbl;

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
} StrEnt;
#endif /* !CZ_IO_ONLY */

#ifdef __CPM__
#define INC_DIR_MAX     32
#else
#define INC_DIR_MAX     256
#endif

#ifndef CZ_IO_ONLY
extern unsigned char g_cpu_z180;
extern unsigned char g_preserve_ccp;
extern unsigned char g_reloc_mode;
extern unsigned char g_c99_implicit;
extern const char   *g_cur_fn_name;
extern unsigned int  g_rt_used;
extern unsigned int  g_rt_used2;
extern unsigned char g_need_argv;
extern unsigned int  g_next_label;
#endif
extern unsigned int  g_err_count;
extern unsigned int  g_cur_line;
extern char          g_inc_dir[INC_DIR_MAX];

#ifndef CZ_IO_ONLY
extern Sym           g_syms[MAX_SYMS];
extern unsigned int  g_sym_count;
extern LocalSym      g_locals[MAX_LOCALS];
extern unsigned int  g_local_count;
extern int           g_local_bytes;
extern unsigned int  g_cur_ret_type;
extern unsigned int  g_cur_ret_lbl;
extern unsigned char g_cur_fn_flags;

extern StructDef     g_structs[MAX_STRUCTS];
extern unsigned int  g_struct_count;
extern FieldDef      g_fields[MAX_FIELDS];
extern unsigned int  g_field_count;
extern EnumVal       g_enums[MAX_ENUMS];
extern unsigned int  g_enum_count;
extern TypedefEnt    g_typedefs[MAX_TYPEDEFS];
extern unsigned int  g_typedef_count;

extern unsigned char g_tok;
extern long          g_tok_val;
extern unsigned char g_tok_is_long;
extern unsigned char g_tok_is_unsigned;
extern char          g_tok_str[MAX_STR_LIT];
extern unsigned int  g_tok_slen;
#endif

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
void io_info(const char *msg);
void io_abort_submit(void);

/* String helpers (cz80_io.c) */
int  cz_strcmp(const char *a, const char *b);
void cz_strcpy(char *dst, const char *src, unsigned int maxn);
unsigned int cz_strlen(const char *s);

#ifndef CZ_IO_ONLY
/* Lexer & Preprocessor (cz80_lex.c) */
void lex_init(void);
void lex_next(void);
void lex_unget(unsigned char tok, const char *str, long val);
int  lex_expect(unsigned char tok);
int  lex_match(unsigned char tok);

/* Type helpers & Emitter (cz80_emit.c) */
unsigned int ty_ptr_depth(unsigned int t);
unsigned int ty_deref(unsigned int t);
unsigned int ty_ptr_to(unsigned int t);
unsigned int ty_is_unsigned(unsigned int t);
unsigned int ty_is_char(unsigned int t);
unsigned int ty_is_long(unsigned int t);
unsigned int ty_is_struct(unsigned int t);
unsigned int ty_struct_tag(unsigned int t);
unsigned int ty_make_struct(unsigned int tag);
unsigned int ty_elem_size(unsigned int t);
unsigned int ty_size(unsigned int t);
unsigned int new_label(void);
int          parse_string_lit(void);
int          add_string_lit(const char *s);
void         emit_narrow_type(unsigned int dst_t, unsigned int src_t);

void emit_line(const char *s);
void emit_op(const char *s);
void emit_label(unsigned int id);
void emit_fn_label(const char *name);
void emit_global_label(const char *name);
void emit_jp(const char *cc, unsigned int lbl);
void emit_ld_hl_num(int val);
void emit_ld_dehl_long(long val);
void emit_widen_to_long(unsigned int src_t);
void emit_load_lval(LVal *lv);
void emit_store_lval(LVal *lv);
void emit_addr_lval(LVal *lv);
void emit_add_hl_const(unsigned int delta);
void emit_sign_ext_l(void);
void emit_zero_ext_l(void);
void emit_push_hl(void);
void emit_push_dehl(void);
void emit_pop_de(void);
void emit_ex_de_hl(void);
void emit_ld_hl_0(void);
void emit_ld_hl_1(void);
void emit_test_hl(unsigned int t);
void emit_header(void);
void emit_footer(void);

/* Symbol & aggregate helpers (cz80_stmt.c) */
Sym      *sym_find(const char *name);
Sym      *sym_add(const char *name, unsigned int type, unsigned char sc);
LocalSym *local_find(const char *name);
LocalSym *local_add(const char *name, unsigned int type, unsigned char sc,
                    int off, unsigned int arr_len);
int       enum_find(const char *name, int *out_val);
int       typedef_find(const char *name, unsigned int *out_type);
FieldDef *field_find(unsigned int tag, const char *name);
unsigned int parse_struct_or_union(int is_union);
void      parse_enum_spec(void);
void      register_builtins(void);

/* Expression parser & codegen (cz80_expr.c) */
unsigned int parse_expr(void);
unsigned int parse_assign(void);
long         parse_const_expr(void);
unsigned int parse_base_type(unsigned char *out_sc, unsigned char *out_fn);
unsigned int parse_ptr_stars(unsigned int t);
unsigned int parse_type_spec(unsigned char *out_sc);
int          is_type_token(unsigned char tok);

/* Statement & translation unit parser (cz80_stmt.c) */
void parse_translation_unit(void);
#endif /* !CZ_IO_ONLY */

#endif /* CZ80_DEFS_H */
