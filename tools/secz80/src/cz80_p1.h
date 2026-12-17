/*
 * cz80_p1.h - Front-End Definitions for SEZP1 (Pass 1 C89/C99-Lite Parser)
 * Emits compact streaming binary IR (cz80_ir.h) consumed by SEZCG.
 */

#ifndef CZ80_P1_H
#define CZ80_P1_H

#define CZ_NO_OBJ_TYPES
#include "cz80_obj.h"
#include "cz80_far.h"
#include "cz80_ir.h"

#ifdef __SECZ80__
#define P1_FAST   __fastcall
#define P1_CALLEE __callee
#elif defined(__CPM__)
#define P1_FAST   __z88dk_fastcall
#define P1_CALLEE
#else
#define P1_FAST
#define P1_CALLEE
#endif

/* Table limits: compact TPA defaults with automatic Far-RAM spillover */
#ifdef __CPM__
#define MAX_IDENT       32
#define MAX_STR_LIT     80
#define MAX_SYMS        4
#define FAR_MAX_SYMS    1024
#define MAX_LOCALS      36
#define MAX_MACROS      32
#define NAME_POOL_SZ    32
#define LNAME_POOL_SZ   224
#define MAX_STR_CAT     160
#define MAX_STRUCTS     2
#define FAR_MAX_STRUCTS 64
#define MAX_FIELDS      2
#define FAR_MAX_FIELDS  512
#define MAX_ENUMS       2
#define FAR_MAX_ENUMS   256
#define MAX_TYPEDEFS    2
#define FAR_MAX_TYPEDEFS 128
#define MAX_GOTOS       4
#define MAX_CASES       66
#define MAX_PARAMS      12
#define INC_DIR_MAX     16
#define MAX_INC_DEPTH   1
#define CUR_FILE_MAX    16
#else
#define MAX_IDENT       40
#define MAX_STR_LIT     256
#define MAX_SYMS        64
#define FAR_MAX_SYMS    1024
#define MAX_LOCALS      128
#define MAX_MACROS      128
#define NAME_POOL_SZ    1024
#define LNAME_POOL_SZ   4096
#define MAX_STR_CAT     1024
#define MAX_STRUCTS     16
#define FAR_MAX_STRUCTS 64
#define MAX_FIELDS      16
#define FAR_MAX_FIELDS  512
#define MAX_ENUMS       8
#define FAR_MAX_ENUMS   256
#define MAX_TYPEDEFS    8
#define FAR_MAX_TYPEDEFS 128
#define MAX_GOTOS       32
#define MAX_CASES       128
#define MAX_PARAMS      16
#define INC_DIR_MAX     256
#define MAX_INC_DEPTH   4
#define CUR_FILE_MAX    32
#endif

#define MAX_IF_DEPTH    8
#define MAX_LOOP_DEPTH  8

/* Type encoding (16-bit packed descriptor)
 * bits 0..2  : base type (0..6)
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
#define TY_FLOAT        7
#define TY_BASE_MASK    0x0007
#define TY_UNSIGNED     0x0008
#define TY_PTR_SHIFT    4
#define TY_PTR_MASK     0x0070
#define TY_ARRAY        0x0080
#define TY_CONST        0x0100
#define TY_VOLATILE     0x0200
#define TY_TAG_SHIFT    10
#define TY_TAG_MASK     0x7C00
#define TY_FAR          0x8000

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
#define SC_REG          7

/* Function / symbol attribute flags */
#define FN_FASTCALL     0x01
#define FN_NAKED        0x02
#define FN_STATIC       0x04
#define FN_EXTERN       0x08
#define FN_VARARG       0x10
#define FN_DECLARED     0x20
#define FN_DEFINED      0x40
#define FN_HAS_INIT     0x80
#define FN_CALLEE       0x80 /* SC_FUNC only */
#define SYM_DATA_EMIT   0x01 /* SC_GLOBAL only */
#define NP_BANKED       0x80 /* Sym.nparams top bit: __banked fn */
#define NP_MASK         0x7F

/* Token IDs */
#define TOK_EOF         0
#define TOK_IDENT       1
#define TOK_NUM         2
#define TOK_STR         3
#define TOK_FNUM        4
#define TOK_FLOAT       5
#define TOK_DOUBLE      6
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
#define TOK_FASTCALL    64
#define TOK_NAKED       65
#define TOK_CALLEE      66
#define TOK_REGISTER    67
#define TOK_BANKED      68
#define TOK_FAR         69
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

/* Local variable diagnostic flags */
#define LF_INIT         0x01
#define LF_READ         0x02
#define LF_PARAM        0x04

#ifdef P1_NEED_PARSE
/* Local/parameter symbol entry */
typedef struct {
    const char   *name;
    unsigned int  type;
    unsigned char sclass;
    unsigned char lflags;
    int           offset;
    unsigned int  arr_len;
    unsigned int  arr_dim2;
} LocalSym;

/* Lvalue descriptor */
#define LV_NONE         0
#define LV_GLOBAL       1
#define LV_LOCAL        2
#define LV_INDIRECT     3
#define LV_FAR          4

typedef struct {
    unsigned char kind;
    unsigned int  type;
    int           offset;
    unsigned int  arr_dim2;
    unsigned int  sizeof_ov;
    unsigned char bit_off;
    unsigned char bit_width;
    LocalSym     *loc;
    int           sym_idx;
} LVal;

/* Global/function symbol entry (binary-identical in TPA & Far RAM) */
typedef struct {
    unsigned short name_off;
    unsigned short type;
    unsigned char  sclass;
    unsigned char  nparams;
    unsigned char  fn_flags;
    unsigned char  nlen;
    unsigned short aux1;     /* p_long_mask (FUNC) or arr_len (GLOBAL) */
    unsigned short aux2;     /* p_flt_mask  (FUNC) or arr_dim2 (GLOBAL) */
    unsigned short next_h;   /* hash bucket chain (0xFFFF = end) */
} Sym;

/* Struct / union field entry (binary-identical in TPA & Far RAM) */
typedef struct {
    unsigned short name_off;
    unsigned short type;
    unsigned short offset;
    unsigned short arr_len;
    unsigned short arr_dim2;
    unsigned short next_fld;
    unsigned char  bit_off;
    unsigned char  bit_width;
    unsigned char  nlen;
} FieldDef;

/* Struct / union definition (binary-identical in TPA & Far RAM) */
typedef struct {
    unsigned short name_off;
    unsigned short size;
    unsigned short fhead;
    unsigned char  is_union;
    unsigned char  nlen;
} StructDef;

/* Enum constant entry (binary-identical in TPA & Far RAM) */
typedef struct {
    unsigned short name_off;
    short          val;
} EnumVal;

/* Typedef alias entry (binary-identical in TPA & Far RAM) */
typedef struct {
    unsigned short name_off;
    unsigned short type;
    unsigned short arr_len;
    unsigned short arr_dim2;
} TypedefEnt;
#endif /* P1_NEED_PARSE */

#ifdef P1_NEED_STMT
/* Per-function goto label */
typedef struct {
    const char   *name;
    unsigned int  lbl_id;
} GotoLbl;
#endif

#ifdef P1_NEED_LEX
/* Macro entry (strings stored in Far-capable name pool) */
typedef struct {
    unsigned short name_off;
    unsigned short val_off;
    unsigned char  active;
} Macro;
#endif

/* Global compiler state */
#ifdef P1_NEED_IO
extern unsigned char g_cpu_z180;
extern unsigned char g_preserve_ccp;
extern unsigned char g_reloc_mode;
extern unsigned char g_werror;
extern unsigned char g_syntax_only;
extern unsigned int  g_err_count;
extern unsigned int  g_cur_line;
extern unsigned int  g_cur_col;
extern unsigned int  g_tok_col;
extern const char   *g_diag_path;
extern char          g_inc_dir[INC_DIR_MAX];
#endif
#if defined(P1_NEED_IO) || defined(P1_NEED_EXPR_H)
extern unsigned char g_c99_implicit;
extern unsigned char g_expr_cflag;
extern unsigned int  g_next_label;
#endif
extern unsigned char g_warn_all;
extern unsigned char g_debug_info;
extern unsigned char g_decl_banked;
extern unsigned char g_no_emit;
extern char          g_cur_fn_name[MAX_IDENT];
extern unsigned int  g_tok_line;
extern char          g_cur_file[CUR_FILE_MAX];

#ifdef P1_NEED_PARSE
extern CzFarInfo     g_p1_far;
extern unsigned char g_p1_mem_policy;
extern unsigned char g_p1_far_active;
extern unsigned int  g_tbl_cnt[5];
#define g_sym_count     g_tbl_cnt[0]
#define g_field_count   g_tbl_cnt[1]
#define g_typedef_count g_tbl_cnt[2]
#define g_enum_count    g_tbl_cnt[3]
#define g_struct_count  g_tbl_cnt[4]
extern LocalSym      g_locals[MAX_LOCALS];
extern unsigned int  g_local_count;
extern int           g_local_bytes;
extern unsigned int  g_cur_ret_type;
extern unsigned int  g_cur_ret_lbl;
extern unsigned char g_cur_fn_flags;
#endif

extern unsigned char g_tok;
#if defined(P1_NEED_LEX) || defined(P1_NEED_EXPR_H)
extern long          g_tok_val;
extern unsigned char g_tok_is_long;
extern unsigned char g_tok_is_unsigned;
#endif
extern char          g_tok_str[MAX_STR_LIT];
extern unsigned int  g_tok_slen;

#ifdef P1_NEED_IO
/* I/O & IR writer (czp1_io.c) */
int  p1_open_in(const char *path);
void p1_close_in(void);
int  p1_getc(void);
int  p1_push_include(const char *name);
int  p1_open_ir(const char *path, unsigned int flags);
int  p1_close_ir(void);
void p1_open_diag(const char *path);
void p1_close_diag(void);
void p1_info(const char *msg) P1_FAST;
void p1_abort_submit(void);
void cz_con_udec(unsigned int v) CZ_FAST;
#endif
void p1_err_msg(const char *msg) P1_FAST;
#if defined(P1_NEED_IO) || defined(P1_NEED_EXPR_H)
void p1_err_sym(const char *msg, const char *sym) P1_CALLEE;
void p1_warn_msg(const char *msg) P1_FAST;
#endif
void p1_warn_sym(const char *msg, const char *sym) P1_CALLEE;

/* Low-level IR record emitters (honor g_no_emit for Pass 1 ops) */
void ir_u8(unsigned char v) P1_FAST;
void ir_u16(unsigned int v) P1_FAST;
void ir_str(const char *s) P1_FAST;
void ir_lbl(unsigned int lbl) P1_FAST;
void ir_jmp(unsigned int lbl) P1_FAST;
void ir_c16(unsigned int v) P1_FAST;
void ir_e8(unsigned char op, unsigned char a) P1_CALLEE;
void ir_e16(unsigned char op, unsigned int a) P1_CALLEE;
void ir_e88(unsigned char op, unsigned char a, unsigned char b) P1_CALLEE;
void ir_e816(unsigned char op, unsigned char a, unsigned int b) P1_CALLEE;
void ir_estr(unsigned char op, const char *s) P1_CALLEE;
#if defined(P1_NEED_IO) || defined(P1_NEED_EXPR_H)
void ir_u32(unsigned long v);
void ir_c32_u16(unsigned int v) P1_FAST;
void ir_binop(unsigned int bop_ty) P1_FAST;
#endif
#ifdef P1_NEED_EXPR_H
void ir_scale16(unsigned int sz) P1_FAST;
void ir_push16(void);
void ir_push32(void);
#endif

#define ir_widen32(u)             ir_e8(IR_WIDEN32, (unsigned char)(u))
#define ir_add_c(v)               ir_e16(IR_ADD_CONST, (v))
#define ir_adj_sp(d)              ir_e16(IR_ADJ_SP, (unsigned int)(d))
#define ir_emit_op(op)            ir_u8((op))
#define ir_emit_u8(op, a)         ir_e8((op), (a))
#define ir_emit_u16(op, a)        ir_e16((op), (a))
#define ir_emit_u32(op, a)        do { ir_u8((op)); ir_u32((a)); } while (0)
#define ir_emit_u8_u16(op, a, b)  ir_e816((op), (a), (b))
#define ir_emit_u8_u8(op, a, b)   ir_e88((op), (a), (b))
#define ir_emit_str(op, s)        ir_estr((op), (s))
#define ir_emit_u8_str(op, a, s)  do { ir_e8((op), (a)); \
                                       ir_str((s)); } while (0)
#define ir_emit_bf(op, ty, o, w)  do { ir_e88((op), (ty), (o)); \
                                       ir_u8((w)); } while (0)
#define ir_emit_asm_line(line)    ir_estr(IR_ASM_LINE, (line))

/* Unconditional Pass 2 (.DATA/.BSS/visibility/strings) emitters */
void ir_raw_u8(unsigned char v) P1_FAST;
void ir_raw_u16(unsigned int v) P1_FAST;
#if defined(P1_NEED_IO) || defined(P1_NEED_EXPR_H)
void ir_raw_bytes(const unsigned char *buf, unsigned int n);
#endif
void ir_builtin_ref(const char *name) P1_FAST;
#ifdef P1_NEED_DATA_IR
void ir_raw_str(const char *s) P1_FAST;
void ir_data_begin(const char *name) P1_FAST;
void ir_data_bytes(const unsigned char *buf, unsigned int n) P1_CALLEE;
void ir_data_zero(unsigned int count) P1_FAST;
void ir_data_sym(unsigned char kind, unsigned int id_or_off, const char *s)
     P1_CALLEE;
void ir_data_end(void);
void ir_bss_def(const char *name, unsigned int size);
void ir_sym_vis(unsigned char is_pub, unsigned char is_fn, const char *s);
#endif

/* Lexer & mini-preprocessor (czp1_lex.c) */
#ifdef P1_NEED_IO
void          lex_init(void);
#endif
void          lex_next(void);
void          lex_unget(unsigned char tok, const char *str, long val);
int           lex_expect(unsigned int tok) P1_FAST;
int           lex_match(unsigned int tok) P1_FAST;

unsigned short p1_str_add(const char *s) P1_FAST;
const char    *p1_str_get(unsigned short off) P1_FAST;
#ifdef P1_NEED_PARSE
/* Type & string pool helpers (czp1_expr.c / czp1_stmt.c) */
unsigned int ty_ptr_to(unsigned int t) P1_FAST;
unsigned int ty_deref(unsigned int t) P1_FAST;
unsigned int ty_is_char(unsigned int t) P1_FAST;
unsigned int ty_is_float(unsigned int t) P1_FAST;
unsigned int ty_is_32(unsigned int t) P1_FAST;
unsigned int ty_is_struct(unsigned int t) P1_FAST;
unsigned int ty_struct_tag(unsigned int t) P1_FAST;
unsigned int ty_make_struct(unsigned int tag) P1_FAST;
unsigned int ty_elem_size(unsigned int t) P1_FAST;
unsigned int ty_size(unsigned int t) P1_FAST;
unsigned int ty_arr_bytes(unsigned int t, unsigned int d1, unsigned int d2)
             P1_CALLEE;
unsigned char ty_to_ir(unsigned int t) P1_FAST;
void         ir_test_jp(unsigned int t, unsigned char cc, unsigned int lbl)
             P1_CALLEE;
unsigned int new_label(void);
#if defined(P1_NEED_IO) || defined(P1_NEED_EXPR_H)
void         str_pool_reset(void);
#endif
int          parse_string_lit(unsigned int *out_len) P1_FAST;
#ifdef P1_NEED_EXPR_H
unsigned int ty_is_long(unsigned int t) P1_FAST;
unsigned int ty_is_far_ptr(unsigned int t) P1_FAST;
unsigned int ty_ptr_depth(unsigned int t) P1_FAST;
unsigned int ty_is_unsigned(unsigned int t) P1_FAST;
int          add_string_lit(const char *s) P1_FAST;
#endif

/* Symbol & aggregate helpers (czp1_stmt.c) */
int         sym_find_idx(const char *name) P1_FAST;
int         sym_add_idx(const char *name, unsigned int type, unsigned char sc)
            P1_CALLEE;
Sym        *sym_load(int idx) P1_FAST;
void        sym_save(int idx) P1_FAST;
const char *sym_name(int idx) P1_FAST;
unsigned int struct_size(unsigned int tag) P1_FAST;
LocalSym   *local_find(const char *name) P1_FAST;
LocalSym   *local_add(const char *name, unsigned int type, unsigned char sc,
                      int off, unsigned int arr_len, unsigned int arr_dim2)
            P1_CALLEE;
int         enum_find(const char *name, int *out_val);
TypedefEnt *typedef_find(const char *name) P1_FAST;
FieldDef   *field_find(unsigned int tag, const char *name);
unsigned int parse_struct_or_union(int is_union) P1_FAST;
void        parse_enum_spec(void);
#ifdef P1_NEED_MAIN
char       *p1_cmd_buf(void);
void        name_pool_reset(void);
int         p1_far_activate(void);
void        register_builtins(void);
void        parse_translation_unit(void);
void        emit_ir_footer(void);
#endif

/* Expression parser & constant evaluator (czp1_expr.c) */
unsigned int parse_expr(void);
unsigned int parse_assign(void);
long         parse_const_expr(void);
unsigned int parse_base_type(unsigned char *out_sc, unsigned char *out_fn,
                             unsigned int *out_d1, unsigned int *out_d2)
             P1_CALLEE;
unsigned int parse_ptr_stars(unsigned int t, unsigned int *d1,
                             unsigned int *d2) P1_CALLEE;
unsigned int parse_brack_const(void);
void         skip_paren_params(void);
int          is_type_token(unsigned int tok) P1_FAST;
void         ir_convert_val(unsigned int dst_t, unsigned int src_t) P1_CALLEE;
void         parse_struct_copy(unsigned int dst_t) P1_FAST;
void         warn_implicit_conv(unsigned int dst_t, unsigned int src_t)
             P1_CALLEE;
#ifdef P1_NEED_EXPR_H
unsigned int eval_sizeof(void);
unsigned int parse_type_spec(unsigned char *out_sc, unsigned int *out_d1,
                             unsigned int *out_d2);
void         ir_load_lval(LVal *lv) P1_FAST;
void         ir_store_lval(LVal *lv) P1_FAST;
void         ir_addr_lval(LVal *lv) P1_FAST;
void         ir_narrow_type(unsigned int dst_t, unsigned int src_t) P1_CALLEE;
#endif
#endif /* P1_NEED_PARSE */

#endif /* CZ80_P1_H */
