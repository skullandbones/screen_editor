/*
 * cz80_ir.h - Compact Streaming Binary IR Format for SEZP1 -> SEZCG
 * Shared between SEZP1 (front-end) and SEZCG (Z80/Z180 code generator).
 */

#ifndef CZ80_IR_H
#define CZ80_IR_H

#define IR_MAGIC0       'C'
#define IR_MAGIC1       'Z'
#define IR_MAGIC2       'I'
#define IR_MAGIC3       'R'

/* Module header flags */
#define IR_FLG_Z180     0x0001
#define IR_FLG_CCP      0x0002
#define IR_FLG_RELOC    0x0004
#define IR_FLG_DBG      0x0008

/* Compact scalar type tag for IR instructions */
#define IR_T_S8         0
#define IR_T_U8         1
#define IR_T_BOOL       2
#define IR_T_S16        3
#define IR_T_U16        4
#define IR_T_S32        5
#define IR_T_U32        6
#define IR_T_VOID       7
#define IR_T_F32        8

/* Jump condition codes */
#define IR_CC_NONE      0
#define IR_CC_Z         1
#define IR_CC_NZ        2
#define IR_CC_C         3
#define IR_CC_NC        4

/* Unary operations */
#define IR_UOP_NEG      0
#define IR_UOP_NOT      1
#define IR_UOP_LNOT     2

/* Binary operations (LHS on stack, RHS in HL/DE:HL) */
#define IR_BOP_ADD      0
#define IR_BOP_SUB      1
#define IR_BOP_MUL      2
#define IR_BOP_DIV      3
#define IR_BOP_MOD      4
#define IR_BOP_SHL      5
#define IR_BOP_SHR      6
#define IR_BOP_AND      7
#define IR_BOP_OR       8
#define IR_BOP_XOR      9
#define IR_BOP_EQ       10
#define IR_BOP_NE       11
#define IR_BOP_LT       12
#define IR_BOP_LE       13
#define IR_BOP_GT       14
#define IR_BOP_GE       15

/* Function flags carried in IR_FUNC_BEGIN / IR_FUNC_END */
#define IR_FN_FASTCALL  0x01
#define IR_FN_NAKED     0x02
#define IR_FN_CALLEE    0x04
#define IR_FN_BANKED    0x08
#define IR_FN_VARARG    0x10

/* IR_DECL_LOC flags */
#define IR_DL_INIT      0x01
#define IR_DL_REG       0x02

/* IR_CALL call_fl flags */
#define IR_CF_VARARG    0x01
#define IR_CF_CALLEE    0x02
#define IR_CF_FASTCALL  0x04

/* Symbol relocation kinds in IR_DATA_SYM */
#define IR_DSYM_STR     0   /* DW _S<id> */
#define IR_DSYM_GLOB    1   /* DW _G_<name> [+ off] */
#define IR_DSYM_FUNC    2   /* DW _<name> */

/* Binary IR opcodes */
#define IR_EOF          0x00

/* Pass 1 (CODE section) opcodes */
#define IR_FUNC_BEGIN   0x01 /* str name, u8 fnf, u8 np, u8 main, u8 rty, u8 pb */
#define IR_FUNC_END     0x02 /* u16 ret_lbl, u8 fnf, u8 main, u8 rty, u8 pb */
#define IR_LABEL        0x03 /* u16 lbl */
#define IR_JP           0x04 /* u8 cc, u16 lbl */
#define IR_ADJ_SP       0x05 /* s16 delta */
#define IR_ASM_LINE     0x06 /* str line */
#define IR_SWITCH       0x07 /* u16 def, u16 end, u16 n, n*(s16 v, u16 l) */
#define IR_DBG_FILE     0x08 /* str filename */
#define IR_DBG_LINE     0x09 /* u16 line */
#define IR_DBG_VAR      0x0A /* str name, u8 ty, s16 off */
#define IR_SYNC_SP      0x0B /* s16 off (sync SP to IX + off at goto label) */

#define IR_CONST16      0x10 /* u16 val */
#define IR_CONST32      0x11 /* u32 val */
#define IR_STR_ADDR     0x12 /* u16 str_id */
#define IR_FN_ADDR      0x13 /* str name */
#define IR_ADDR_GLOB    0x14 /* str name */
#define IR_ADDR_LOC     0x15 /* s16 off */
#define IR_DECL_LOC     0x16 /* u8 dl_flags, u8 ty, s16 off */
#define IR_REG_PARAM    0x17 /* u8 ty, s16 off */

#define IR_LOAD_GLOB    0x18 /* u8 ty, str name */
#define IR_STORE_GLOB   0x19 /* u8 ty, str name */
#define IR_LOAD_LOC     0x1A /* u8 ty, s16 off */
#define IR_STORE_LOC    0x1B /* u8 ty, s16 off */
#define IR_LOAD_IND     0x1C /* u8 ty */
#define IR_STORE_IND    0x1D /* u8 ty */
#define IR_BF_LOAD      0x1E /* u8 ty, u8 boff, u8 bwid */
#define IR_BF_STORE     0x1F /* u8 ty, u8 boff, u8 bwid */

#define IR_PUSH16       0x20 /* (none) */
#define IR_PUSH32       0x21 /* (none) */
#define IR_POP16_DE     0x22 /* (none) */
#define IR_POP32        0x23 /* (none) POP HL; POP DE */
#define IR_POP_BC       0x24 /* u8 count */
#define IR_EX_DE_HL     0x25 /* (none) */
#define IR_POST_IND16   0x26 /* (none) EX DE,HL/POP BC/PUSH DE/PUSH BC/EX */
#define IR_POST_IND32   0x27 /* (none) 32-bit indirect post-incdec helper */

#define IR_ADD_CONST    0x28 /* u16 delta */
#define IR_SUB_CONST    0x29 /* u16 delta */
#define IR_SCALE16      0x2A /* u16 sz, u8 in_de */
#define IR_PTR_DIFF     0x2B /* u16 esz */
#define IR_WIDEN32      0x2C /* u8 is_unsigned */
#define IR_PROM_STK32   0x2D /* u8 is_unsigned */
#define IR_NARROW       0x2E /* u8 dst_ty, u8 src_ty */
#define IR_TEST         0x2F /* u8 is_long */

#define IR_UNARY        0x30 /* u8 uop, u8 ty */
#define IR_BINOP        0x31 /* u8 bop, u8 ty */
#define IR_CALL         0x32 /* str name, u16 clean_b, u8 rty, u8 call_fl */
#define IR_CALL_IND     0x33 /* u16 arg_b, u8 rty */
#define IR_ZERO_LOC     0x34 /* s16 off, u16 bytes (zero local aggregate) */
#define IR_CONV_FLT     0x35 /* u8 kind (0..11: int/long <-> f32 & stk) */
#define IR_FLT_FMT      0x36 /* (none): install printf %f formatter hook */
#define IR_CONST_F32    0x37 /* str ascii: decimal float literal -> DE:HL */
#define IR_LOAD_FAR     0x38 /* u8 ty: DE:HL far ptr -> HL / DE:HL */
#define IR_STORE_FAR    0x39 /* u8 ty: stack far ptr, val -> Far RAM */
#define IR_STRUCT_COPY  0x3A /* u16 bytes: copy [HL] -> [stack top] */
#define IR_PUSH_STRUCT  0x3B /* u16 bytes: SP -= sz; LDIR [HL] -> [SP] */
#define IR_SRET_ADDR    0x3C /* u16 off: HL = IX - off (sret temp slot) */

/* Pass 2 (PUBLIC/EXTERN, DATA, BSS) opcodes */
#define IR_SYM_VIS      0x40 /* u8 is_pub, u8 is_fn, str name */
#define IR_STR_DEF      0x41 /* u16 id, u16 len, len raw bytes */
#define IR_DATA_BEGIN   0x42 /* str name */
#define IR_DATA_BYTES   0x43 /* u16 len, len raw bytes */
#define IR_DATA_ZERO    0x44 /* u16 count */
#define IR_DATA_SYM     0x45 /* u8 kind, u16 id_or_off, str name */
#define IR_DATA_END     0x46 /* (none) */
#define IR_BSS_DEF      0x47 /* str name, u16 size */
#define IR_BUILTIN_REF  0x48 /* str name (mark builtin helper extern) */
#define IR_DATA_F32     0x49 /* u8 neg, str ascii: static f32 literal */
#define IR_DATA_I2F     0x4A /* s32 val: static int-to-f32 initializer */

#endif /* CZ80_IR_H */
