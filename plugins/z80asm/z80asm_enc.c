/*==============================================================================
 * Z80ASM_ENC.C: Zilog Z80 Instruction Encoder, Directives & Two-Pass Driver
 *
 * Implements full standard Zilog Z80 instruction encoding (base, CB, DD, ED,
 * FD, DDCB, FDCB), core directives (ORG, EQU/=, DB/DEFB/DEFM, DW/DEFW,
 * DS/DEFS, END), and the 2-pass host-buffer assembler loop.
 *============================================================================*/

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "z80asm.h"

/*----------------------------------------------------------------------------
 * Byte/Word Emission & COM Image Management
 *--------------------------------------------------------------------------*/
void z80_emit_byte(z80asm_ctx_t *ctx, uint8_t b)
{
    if (ctx->pass == 2) {
        if (ctx->lst_fp && ctx->line_byte_cnt < 8) {
            ctx->line_bytes[ctx->line_byte_cnt++] = b;
        }
        if (ctx->pc < Z80_COM_ORIGIN) {
            z80_add_error(ctx, ctx->cur_line,
                          "Emit address %04XH below COM origin 0100H",
                          (unsigned)(ctx->pc & 0xFFFFu));
        } else {
            uint32_t off = ctx->pc - Z80_COM_ORIGIN;
            if (off >= Z80_MAX_IMAGE) {
                z80_add_error(ctx, ctx->cur_line,
                              "Output image exceeds 64KB limit");
            } else {
                ctx->image[off] = b;
                if (off + 1 > ctx->image_len) {
                    ctx->image_len = off + 1;
                }
                if (!ctx->has_emitted || ctx->pc < ctx->min_addr) {
                    ctx->min_addr = ctx->pc;
                }
                if (ctx->pc + 1 > ctx->max_addr) {
                    ctx->max_addr = ctx->pc + 1;
                }
                ctx->has_emitted = 1;
            }
        }
    }
    ctx->pc = (ctx->pc + 1) & 0x1FFFFu;
}

void z80_emit_word(z80asm_ctx_t *ctx, uint16_t w)
{
    z80_emit_byte(ctx, (uint8_t)(w & 0xFFu));
    z80_emit_byte(ctx, (uint8_t)((w >> 8) & 0xFFu));
}

/*----------------------------------------------------------------------------
 * Operand Classification Helpers
 *--------------------------------------------------------------------------*/
typedef enum {
    OP_NONE = 0,
    OP_REG8,        /* B=0, C=1, D=2, E=3, H=4, L=5, A=7 */
    OP_REG16,       /* BC=0, DE=1, HL=2, SP=3, AF=4, IX=5, IY=6, AF'=7 */
    OP_REG_I,       /* I */
    OP_REG_R,       /* R */
    OP_IND_HL,      /* (HL) */
    OP_IND_BC,      /* (BC) */
    OP_IND_DE,      /* (DE) */
    OP_IND_SP,      /* (SP) */
    OP_IND_C,       /* (C) */
    OP_IND_IX,      /* (IX+d) */
    OP_IND_IY,      /* (IY+d) */
    OP_IND_EXPR,    /* (nn) or (n) */
    OP_EXPR         /* nn, n, or condition code */
} op_kind_t;

typedef struct {
    op_kind_t kind;
    int       reg;          /* register index */
    int32_t   val;          /* expression value or index displacement */
    int       unresolved;
    char      raw[256];
} z80_op_t;

static void trim_copy(char *dst, size_t max_len, const char *src, size_t len)
{
    while (len > 0 && (*src == ' ' || *src == '\t' ||
                       *src == '\r' || *src == '\n')) {
        src++;
        len--;
    }
    while (len > 0 && (src[len - 1] == ' ' || src[len - 1] == '\t' ||
                       src[len - 1] == '\r' || src[len - 1] == '\n')) {
        len--;
    }
    if (len >= max_len) {
        len = max_len - 1;
    }
    memcpy(dst, src, len);
    dst[len] = '\0';
}

/* Strip comment (';') outside single/double quotes */
static void strip_comment(char *dst, size_t max_len, const char *src)
{
    size_t i = 0;
    char quote = 0;
    while (*src && i + 1 < max_len) {
        char c = *src++;
        if (c == '\r' || c == '\n') {
            break;
        }
        if (quote) {
            if (c == '\\' && *src) {
                dst[i++] = c;
                if (i + 1 < max_len) {
                    dst[i++] = *src++;
                }
                continue;
            }
            if (c == quote) {
                quote = 0;
            }
            dst[i++] = c;
        } else {
            if (c == ';') {
                break;
            }
            if (c == '"' || c == '\'') {
                quote = c;
            }
            dst[i++] = c;
        }
    }
    dst[i] = '\0';
}

/* Split comma-separated operands outside quotes/parens. Returns count. */
static int split_operands(const char *s, char out[][256], int max_ops)
{
    int count = 0;
    const char *p = z80_skip_ws(s);
    const char *start;
    int depth;
    char quote;

    if (*p == '\0') {
        return 0;
    }
    while (*p && count < max_ops) {
        start = p;
        depth = 0;
        quote = 0;
        while (*p) {
            char c = *p;
            if (quote) {
                if (c == '\\' && p[1]) {
                    p += 2;
                    continue;
                }
                if (c == quote) {
                    quote = 0;
                }
            } else {
                if (c == '"' || c == '\'') {
                    quote = c;
                } else if (c == '(') {
                    depth++;
                } else if (c == ')') {
                    if (depth > 0) depth--;
                } else if (c == ',' && depth == 0) {
                    break;
                }
            }
            p++;
        }
        trim_copy(out[count], 256, start, (size_t)(p - start));
        count++;
        if (*p == ',') {
            p++;
            p = z80_skip_ws(p);
        } else {
            break;
        }
    }
    return count;
}

/* Returns 1 if s is wholly enclosed in a matching pair of outer parens */
static int is_outer_paren(const char *s)
{
    size_t len = strlen(s);
    size_t i;
    int depth = 0;
    char quote = 0;

    if (len < 2 || s[0] != '(' || s[len - 1] != ')') {
        return 0;
    }
    for (i = 0; i < len; i++) {
        char c = s[i];
        if (quote) {
            if (c == '\\' && i + 1 < len) {
                i++;
                continue;
            }
            if (c == quote) quote = 0;
        } else {
            if (c == '"' || c == '\'') {
                quote = c;
            } else if (c == '(') {
                depth++;
            } else if (c == ')') {
                depth--;
                if (depth == 0 && i < len - 1) {
                    return 0;
                }
            }
        }
    }
    return depth == 0;
}

static int parse_cond(const char *s)
{
    if (z80_strcasecmp_local(s, "NZ") == 0) return 0;
    if (z80_strcasecmp_local(s, "Z") == 0)  return 1;
    if (z80_strcasecmp_local(s, "NC") == 0) return 2;
    if (z80_strcasecmp_local(s, "C") == 0)  return 3;
    if (z80_strcasecmp_local(s, "PO") == 0) return 4;
    if (z80_strcasecmp_local(s, "PE") == 0) return 5;
    if (z80_strcasecmp_local(s, "P") == 0)  return 6;
    if (z80_strcasecmp_local(s, "M") == 0)  return 7;
    return -1;
}

static int parse_operand(z80asm_ctx_t *ctx, const char *s, z80_op_t *op)
{
    char up[32];

    memset(op, 0, sizeof(*op));
    snprintf(op->raw, sizeof(op->raw), "%s", s);

    if (is_outer_paren(s)) {
        char inner[256];
        const char *ip;
        trim_copy(inner, sizeof(inner), s + 1, strlen(s) - 2);
        if (z80_strcasecmp_local(inner, "HL") == 0) {
            op->kind = OP_IND_HL;
            op->reg = 6;
            return 1;
        }
        if (z80_strcasecmp_local(inner, "BC") == 0) {
            op->kind = OP_IND_BC;
            return 1;
        }
        if (z80_strcasecmp_local(inner, "DE") == 0) {
            op->kind = OP_IND_DE;
            return 1;
        }
        if (z80_strcasecmp_local(inner, "SP") == 0) {
            op->kind = OP_IND_SP;
            return 1;
        }
        if (z80_strcasecmp_local(inner, "C") == 0) {
            op->kind = OP_IND_C;
            return 1;
        }

        /* Check (IX), (IX+d), (IX-d), (IY), (IY+d), (IY-d) */
        if ((toupper((unsigned char)inner[0]) == 'I') &&
            (toupper((unsigned char)inner[1]) == 'X' ||
             toupper((unsigned char)inner[1]) == 'Y')) {
            char c2 = inner[2];
            if (c2 == '\0' || c2 == '+' || c2 == '-' ||
                c2 == ' ' || c2 == '\t') {
                op->kind = (toupper((unsigned char)inner[1]) == 'X')
                           ? OP_IND_IX : OP_IND_IY;
                ip = z80_skip_ws(inner + 2);
                if (*ip == '\0') {
                    op->val = 0;
                    return 1;
                }
                if (*ip != '+' && *ip != '-') {
                    return 0;
                }
                if (!z80_eval_str(ctx, ip, &op->val, &op->unresolved)) {
                    return 0;
                }
                if (ctx->pass == 2 && !op->unresolved &&
                    (op->val < -128 || op->val > 127)) {
                    z80_add_error(ctx, ctx->cur_line,
                                  "Index displacement out of range (%d)",
                                  (int)op->val);
                }
                return 1;
            }
        }

        op->kind = OP_IND_EXPR;
        if (!z80_eval_str(ctx, inner, &op->val, &op->unresolved)) {
            return 0;
        }
        return 1;
    }

    z80_str_upper(up, s, sizeof(up));
    if (strcmp(up, "B") == 0)   { op->kind = OP_REG8;  op->reg = 0; return 1; }
    if (strcmp(up, "C") == 0)   { op->kind = OP_REG8;  op->reg = 1; return 1; }
    if (strcmp(up, "D") == 0)   { op->kind = OP_REG8;  op->reg = 2; return 1; }
    if (strcmp(up, "E") == 0)   { op->kind = OP_REG8;  op->reg = 3; return 1; }
    if (strcmp(up, "H") == 0)   { op->kind = OP_REG8;  op->reg = 4; return 1; }
    if (strcmp(up, "L") == 0)   { op->kind = OP_REG8;  op->reg = 5; return 1; }
    if (strcmp(up, "A") == 0)   { op->kind = OP_REG8;  op->reg = 7; return 1; }
    if (strcmp(up, "I") == 0)   { op->kind = OP_REG_I; return 1; }
    if (strcmp(up, "R") == 0)   { op->kind = OP_REG_R; return 1; }
    if (strcmp(up, "BC") == 0)  { op->kind = OP_REG16; op->reg = 0; return 1; }
    if (strcmp(up, "DE") == 0)  { op->kind = OP_REG16; op->reg = 1; return 1; }
    if (strcmp(up, "HL") == 0)  { op->kind = OP_REG16; op->reg = 2; return 1; }
    if (strcmp(up, "SP") == 0)  { op->kind = OP_REG16; op->reg = 3; return 1; }
    if (strcmp(up, "AF") == 0)  { op->kind = OP_REG16; op->reg = 4; return 1; }
    if (strcmp(up, "IX") == 0)  { op->kind = OP_REG16; op->reg = 5; return 1; }
    if (strcmp(up, "IY") == 0)  { op->kind = OP_REG16; op->reg = 6; return 1; }
    if (strcmp(up, "AF'") == 0) { op->kind = OP_REG16; op->reg = 7; return 1; }

    op->kind = OP_EXPR;
    if (!z80_eval_str(ctx, s, &op->val, &op->unresolved)) {
        return 0;
    }
    return 1;
}

static int is_reg8_or_hl(const z80_op_t *op)
{
    return op->kind == OP_REG8 || op->kind == OP_IND_HL;
}

static int is_idx(const z80_op_t *op)
{
    return op->kind == OP_IND_IX || op->kind == OP_IND_IY;
}

static uint8_t idx_prefix(const z80_op_t *op)
{
    return (op->kind == OP_IND_IX) ? 0xDDu : 0xFDu;
}

/*----------------------------------------------------------------------------
 * Implied 0-Operand Instruction Table
 *--------------------------------------------------------------------------*/
typedef struct {
    const char *mnem;
    uint8_t     prefix; /* 0 = none, 0xED = ED prefix */
    uint8_t     opcode;
} implied_op_t;

static const implied_op_t k_implied_ops[] = {
    { "NOP",  0x00, 0x00 }, { "RLCA", 0x00, 0x07 }, { "RRCA", 0x00, 0x0F },
    { "RLA",  0x00, 0x17 }, { "RRA",  0x00, 0x1F }, { "DAA",  0x00, 0x27 },
    { "CPL",  0x00, 0x2F }, { "SCF",  0x00, 0x37 }, { "CCF",  0x00, 0x3F },
    { "HALT", 0x00, 0x76 }, { "EXX",  0x00, 0xD9 }, { "DI",   0x00, 0xF3 },
    { "EI",   0x00, 0xFB }, { "NEG",  0xED, 0x44 }, { "RETN", 0xED, 0x45 },
    { "RETI", 0xED, 0x4D }, { "RRD",  0xED, 0x67 }, { "RLD",  0xED, 0x6F },
    { "LDI",  0xED, 0xA0 }, { "CPI",  0xED, 0xA1 }, { "INI",  0xED, 0xA2 },
    { "OUTI", 0xED, 0xA3 }, { "LDD",  0xED, 0xA8 }, { "CPD",  0xED, 0xA9 },
    { "IND",  0xED, 0xAA }, { "OUTD", 0xED, 0xAB }, { "LDIR", 0xED, 0xB0 },
    { "CPIR", 0xED, 0xB1 }, { "INIR", 0xED, 0xB2 }, { "OTIR", 0xED, 0xB3 },
    { "LDDR", 0xED, 0xB8 }, { "CPDR", 0xED, 0xB9 }, { "INDR", 0xED, 0xBA },
    { "OTDR", 0xED, 0xBB }, { NULL,   0x00, 0x00 }
};

/*----------------------------------------------------------------------------
 * Instruction Encoders by Group
 *--------------------------------------------------------------------------*/
static void enc_ld(z80asm_ctx_t *ctx, char ops[][256], int nops)
{
    z80_op_t d, s;
    if (nops != 2 || !parse_operand(ctx, ops[0], &d) ||
        !parse_operand(ctx, ops[1], &s)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid operands for LD");
        return;
    }

    /* LD r/(HL), r'/(HL) */
    if (is_reg8_or_hl(&d) && is_reg8_or_hl(&s)) {
        if (d.kind == OP_IND_HL && s.kind == OP_IND_HL) {
            z80_add_error(ctx, ctx->cur_line, "LD (HL),(HL) is invalid");
            return;
        }
        z80_emit_byte(ctx, (uint8_t)(0x40u | (d.reg << 3) | s.reg));
        return;
    }
    /* LD r, (IX+d)/(IY+d) */
    if (d.kind == OP_REG8 && is_idx(&s)) {
        z80_emit_byte(ctx, idx_prefix(&s));
        z80_emit_byte(ctx, (uint8_t)(0x46u | (d.reg << 3)));
        z80_emit_byte(ctx, (uint8_t)(s.val & 0xFF));
        return;
    }
    /* LD (IX+d)/(IY+d), r */
    if (is_idx(&d) && s.kind == OP_REG8) {
        z80_emit_byte(ctx, idx_prefix(&d));
        z80_emit_byte(ctx, (uint8_t)(0x70u | s.reg));
        z80_emit_byte(ctx, (uint8_t)(d.val & 0xFF));
        return;
    }
    /* LD r/(HL), n */
    if (is_reg8_or_hl(&d) && s.kind == OP_EXPR) {
        z80_emit_byte(ctx, (uint8_t)(0x06u | (d.reg << 3)));
        z80_emit_byte(ctx, (uint8_t)(s.val & 0xFF));
        return;
    }
    /* LD (IX+d)/(IY+d), n */
    if (is_idx(&d) && s.kind == OP_EXPR) {
        z80_emit_byte(ctx, idx_prefix(&d));
        z80_emit_byte(ctx, 0x36u);
        z80_emit_byte(ctx, (uint8_t)(d.val & 0xFF));
        z80_emit_byte(ctx, (uint8_t)(s.val & 0xFF));
        return;
    }
    /* LD A, (BC)/(DE)/(nn)/I/R */
    if (d.kind == OP_REG8 && d.reg == 7) {
        if (s.kind == OP_IND_BC) { z80_emit_byte(ctx, 0x0Au); return; }
        if (s.kind == OP_IND_DE) { z80_emit_byte(ctx, 0x1Au); return; }
        if (s.kind == OP_IND_EXPR) {
            z80_emit_byte(ctx, 0x3Au);
            z80_emit_word(ctx, (uint16_t)s.val);
            return;
        }
        if (s.kind == OP_REG_I) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, 0x57u);
            return;
        }
        if (s.kind == OP_REG_R) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, 0x5Fu);
            return;
        }
    }
    /* LD (BC)/(DE)/(nn)/I/R, A */
    if (s.kind == OP_REG8 && s.reg == 7) {
        if (d.kind == OP_IND_BC) { z80_emit_byte(ctx, 0x02u); return; }
        if (d.kind == OP_IND_DE) { z80_emit_byte(ctx, 0x12u); return; }
        if (d.kind == OP_IND_EXPR) {
            z80_emit_byte(ctx, 0x32u);
            z80_emit_word(ctx, (uint16_t)d.val);
            return;
        }
        if (d.kind == OP_REG_I) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, 0x47u);
            return;
        }
        if (d.kind == OP_REG_R) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, 0x4Fu);
            return;
        }
    }
    /* LD dd/IX/IY, nn */
    if (d.kind == OP_REG16 && s.kind == OP_EXPR) {
        if (d.reg <= 3) {
            z80_emit_byte(ctx, (uint8_t)(0x01u | (d.reg << 4)));
            z80_emit_word(ctx, (uint16_t)s.val);
            return;
        }
        if (d.reg == 5 || d.reg == 6) {
            z80_emit_byte(ctx, (d.reg == 5) ? 0xDDu : 0xFDu);
            z80_emit_byte(ctx, 0x21u);
            z80_emit_word(ctx, (uint16_t)s.val);
            return;
        }
    }
    /* LD dd/IX/IY, (nn) */
    if (d.kind == OP_REG16 && s.kind == OP_IND_EXPR) {
        if (d.reg == 2) {
            z80_emit_byte(ctx, 0x2Au);
            z80_emit_word(ctx, (uint16_t)s.val);
            return;
        }
        if (d.reg == 5 || d.reg == 6) {
            z80_emit_byte(ctx, (d.reg == 5) ? 0xDDu : 0xFDu);
            z80_emit_byte(ctx, 0x2Au);
            z80_emit_word(ctx, (uint16_t)s.val);
            return;
        }
        if (d.reg == 0 || d.reg == 1 || d.reg == 3) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, (uint8_t)(0x4Bu | (d.reg << 4)));
            z80_emit_word(ctx, (uint16_t)s.val);
            return;
        }
    }
    /* LD (nn), dd/IX/IY */
    if (d.kind == OP_IND_EXPR && s.kind == OP_REG16) {
        if (s.reg == 2) {
            z80_emit_byte(ctx, 0x22u);
            z80_emit_word(ctx, (uint16_t)d.val);
            return;
        }
        if (s.reg == 5 || s.reg == 6) {
            z80_emit_byte(ctx, (s.reg == 5) ? 0xDDu : 0xFDu);
            z80_emit_byte(ctx, 0x22u);
            z80_emit_word(ctx, (uint16_t)d.val);
            return;
        }
        if (s.reg == 0 || s.reg == 1 || s.reg == 3) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, (uint8_t)(0x43u | (s.reg << 4)));
            z80_emit_word(ctx, (uint16_t)d.val);
            return;
        }
    }
    /* LD SP, HL/IX/IY */
    if (d.kind == OP_REG16 && d.reg == 3 && s.kind == OP_REG16) {
        if (s.reg == 2) { z80_emit_byte(ctx, 0xF9u); return; }
        if (s.reg == 5 || s.reg == 6) {
            z80_emit_byte(ctx, (s.reg == 5) ? 0xDDu : 0xFDu);
            z80_emit_byte(ctx, 0xF9u);
            return;
        }
    }
    z80_add_error(ctx, ctx->cur_line, "Unsupported LD operand combination");
}

static void enc_alu8(z80asm_ctx_t *ctx, int alu_op, const z80_op_t *src)
{
    if (is_reg8_or_hl(src)) {
        z80_emit_byte(ctx, (uint8_t)(0x80u | (alu_op << 3) | src->reg));
    } else if (is_idx(src)) {
        z80_emit_byte(ctx, idx_prefix(src));
        z80_emit_byte(ctx, (uint8_t)(0x86u | (alu_op << 3)));
        z80_emit_byte(ctx, (uint8_t)(src->val & 0xFF));
    } else if (src->kind == OP_EXPR) {
        z80_emit_byte(ctx, (uint8_t)(0xC6u | (alu_op << 3)));
        z80_emit_byte(ctx, (uint8_t)(src->val & 0xFF));
    } else {
        z80_add_error(ctx, ctx->cur_line, "Invalid 8-bit ALU operand");
    }
}

static void enc_alu(z80asm_ctx_t *ctx, int alu_op, char ops[][256], int nops)
{
    z80_op_t a, b;

    if (nops == 1) {
        if (!parse_operand(ctx, ops[0], &a)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid ALU operand");
            return;
        }
        enc_alu8(ctx, alu_op, &a);
        return;
    }
    if (nops != 2 || !parse_operand(ctx, ops[0], &a) ||
        !parse_operand(ctx, ops[1], &b)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid ALU operands");
        return;
    }
    if (a.kind == OP_REG8 && a.reg == 7) {
        enc_alu8(ctx, alu_op, &b);
        return;
    }
    /* 16-bit ADD HL/IX/IY, rr and ADC/SBC HL, rr */
    if (a.kind == OP_REG16 && b.kind == OP_REG16) {
        int rr = -1;
        if (b.reg == 0 || b.reg == 1 || b.reg == 3) {
            rr = b.reg;
        } else if (b.reg == a.reg) {
            rr = 2;
        }
        if (alu_op == 0 && rr >= 0) {
            if (a.reg == 2) {
                z80_emit_byte(ctx, (uint8_t)(0x09u | (rr << 4)));
                return;
            }
            if (a.reg == 5 || a.reg == 6) {
                z80_emit_byte(ctx, (a.reg == 5) ? 0xDDu : 0xFDu);
                z80_emit_byte(ctx, (uint8_t)(0x09u | (rr << 4)));
                return;
            }
        }
        if (a.reg == 2 && rr >= 0 && (alu_op == 1 || alu_op == 3)) {
            uint8_t base = (alu_op == 1) ? 0x4Au : 0x42u;
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, (uint8_t)(base | (rr << 4)));
            return;
        }
    }
    z80_add_error(ctx, ctx->cur_line, "Invalid ALU operand combination");
}

static void enc_inc_dec(z80asm_ctx_t *ctx, int is_dec, char ops[][256],
                        int nops)
{
    z80_op_t a;
    if (nops != 1 || !parse_operand(ctx, ops[0], &a)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid INC/DEC operand");
        return;
    }
    if (is_reg8_or_hl(&a)) {
        z80_emit_byte(ctx, (uint8_t)((is_dec ? 0x05u : 0x04u) | (a.reg << 3)));
    } else if (is_idx(&a)) {
        z80_emit_byte(ctx, idx_prefix(&a));
        z80_emit_byte(ctx, is_dec ? 0x35u : 0x34u);
        z80_emit_byte(ctx, (uint8_t)(a.val & 0xFF));
    } else if (a.kind == OP_REG16 && a.reg <= 3) {
        z80_emit_byte(ctx, (uint8_t)((is_dec ? 0x0Bu : 0x03u) | (a.reg << 4)));
    } else if (a.kind == OP_REG16 && (a.reg == 5 || a.reg == 6)) {
        z80_emit_byte(ctx, (a.reg == 5) ? 0xDDu : 0xFDu);
        z80_emit_byte(ctx, is_dec ? 0x2Bu : 0x23u);
    } else {
        z80_add_error(ctx, ctx->cur_line, "Unsupported INC/DEC operand");
    }
}

static void enc_push_pop(z80asm_ctx_t *ctx, int is_pop, char ops[][256],
                         int nops)
{
    z80_op_t a;
    if (nops != 1 || !parse_operand(ctx, ops[0], &a) || a.kind != OP_REG16) {
        z80_add_error(ctx, ctx->cur_line, "Invalid PUSH/POP operand");
        return;
    }
    if (a.reg == 0 || a.reg == 1 || a.reg == 2) {
        z80_emit_byte(ctx, (uint8_t)((is_pop ? 0xC1u : 0xC5u) | (a.reg << 4)));
    } else if (a.reg == 4) {
        z80_emit_byte(ctx, is_pop ? 0xF1u : 0xF5u);
    } else if (a.reg == 5 || a.reg == 6) {
        z80_emit_byte(ctx, (a.reg == 5) ? 0xDDu : 0xFDu);
        z80_emit_byte(ctx, is_pop ? 0xE1u : 0xE5u);
    } else {
        z80_add_error(ctx, ctx->cur_line, "Unsupported PUSH/POP register");
    }
}

static void enc_ex(z80asm_ctx_t *ctx, char ops[][256], int nops)
{
    z80_op_t a, b;
    if (nops != 2 || !parse_operand(ctx, ops[0], &a) ||
        !parse_operand(ctx, ops[1], &b)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid EX operands");
        return;
    }
    if (a.kind == OP_REG16 && a.reg == 1 && b.kind == OP_REG16 && b.reg == 2) {
        z80_emit_byte(ctx, 0xEBu);
        return;
    }
    if (a.kind == OP_REG16 && a.reg == 4 && b.kind == OP_REG16 && b.reg == 7) {
        z80_emit_byte(ctx, 0x08u);
        return;
    }
    if (a.kind == OP_IND_SP && b.kind == OP_REG16) {
        if (b.reg == 2) { z80_emit_byte(ctx, 0xE3u); return; }
        if (b.reg == 5 || b.reg == 6) {
            z80_emit_byte(ctx, (b.reg == 5) ? 0xDDu : 0xFDu);
            z80_emit_byte(ctx, 0xE3u);
            return;
        }
    }
    z80_add_error(ctx, ctx->cur_line, "Unsupported EX operands");
}

static void enc_rot(z80asm_ctx_t *ctx, int rot_op, char ops[][256], int nops)
{
    z80_op_t a;
    if (nops != 1 || !parse_operand(ctx, ops[0], &a)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid rotate/shift operand");
        return;
    }
    if (is_reg8_or_hl(&a)) {
        z80_emit_byte(ctx, 0xCBu);
        z80_emit_byte(ctx, (uint8_t)((rot_op << 3) | a.reg));
    } else if (is_idx(&a)) {
        z80_emit_byte(ctx, idx_prefix(&a));
        z80_emit_byte(ctx, 0xCBu);
        z80_emit_byte(ctx, (uint8_t)(a.val & 0xFF));
        z80_emit_byte(ctx, (uint8_t)((rot_op << 3) | 6));
    } else {
        z80_add_error(ctx, ctx->cur_line, "Unsupported rotate/shift operand");
    }
}

static void enc_bitop(z80asm_ctx_t *ctx, uint8_t base, char ops[][256],
                      int nops)
{
    int32_t bit = 0;
    int unres = 0;
    z80_op_t dst;

    if (nops != 2 || !z80_eval_str(ctx, ops[0], &bit, &unres) ||
        !parse_operand(ctx, ops[1], &dst)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid BIT/RES/SET operands");
        return;
    }
    if (ctx->pass == 2 && !unres && (bit < 0 || bit > 7)) {
        z80_add_error(ctx, ctx->cur_line, "Bit index out of range (%d)",
                      (int)bit);
    }
    if (is_reg8_or_hl(&dst)) {
        z80_emit_byte(ctx, 0xCBu);
        z80_emit_byte(ctx, (uint8_t)(base | ((bit & 7) << 3) | dst.reg));
    } else if (is_idx(&dst)) {
        z80_emit_byte(ctx, idx_prefix(&dst));
        z80_emit_byte(ctx, 0xCBu);
        z80_emit_byte(ctx, (uint8_t)(dst.val & 0xFF));
        z80_emit_byte(ctx, (uint8_t)(base | ((bit & 7) << 3) | 6));
    } else {
        z80_add_error(ctx, ctx->cur_line, "Unsupported BIT/RES/SET target");
    }
}

static void enc_jp(z80asm_ctx_t *ctx, char ops[][256], int nops)
{
    int32_t target = 0;
    int unres = 0;

    if (nops == 1) {
        if (z80_strcasecmp_local(ops[0], "(HL)") == 0) {
            z80_emit_byte(ctx, 0xE9u);
            return;
        }
        if (z80_strcasecmp_local(ops[0], "(IX)") == 0) {
            z80_emit_byte(ctx, 0xDDu);
            z80_emit_byte(ctx, 0xE9u);
            return;
        }
        if (z80_strcasecmp_local(ops[0], "(IY)") == 0) {
            z80_emit_byte(ctx, 0xFDu);
            z80_emit_byte(ctx, 0xE9u);
            return;
        }
        if (!z80_eval_str(ctx, ops[0], &target, &unres)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid JP target");
            return;
        }
        z80_emit_byte(ctx, 0xC3u);
        z80_emit_word(ctx, (uint16_t)target);
        return;
    }
    if (nops == 2) {
        int cc = parse_cond(ops[0]);
        if (cc < 0 || !z80_eval_str(ctx, ops[1], &target, &unres)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid conditional JP");
            return;
        }
        z80_emit_byte(ctx, (uint8_t)(0xC2u | (cc << 3)));
        z80_emit_word(ctx, (uint16_t)target);
        return;
    }
    z80_add_error(ctx, ctx->cur_line, "Invalid JP operand count");
}

static void enc_jr_djnz(z80asm_ctx_t *ctx, int is_djnz, char ops[][256],
                        int nops)
{
    int cc = -1;
    const char *expr_s = NULL;
    int32_t target = 0;
    int unres = 0;
    int32_t rel = 0;

    if (is_djnz) {
        if (nops != 1) {
            z80_add_error(ctx, ctx->cur_line, "DJNZ expects 1 operand");
            return;
        }
        expr_s = ops[0];
    } else if (nops == 1) {
        expr_s = ops[0];
    } else if (nops == 2) {
        cc = parse_cond(ops[0]);
        if (cc < 0 || cc > 3) {
            z80_add_error(ctx, ctx->cur_line, "Invalid JR condition '%s'",
                          ops[0]);
            return;
        }
        expr_s = ops[1];
    } else {
        z80_add_error(ctx, ctx->cur_line, "Invalid JR operand count");
        return;
    }

    if (!z80_eval_str(ctx, expr_s, &target, &unres)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid relative jump target");
        return;
    }
    if (ctx->pass == 2 && !unres) {
        rel = (target & 0xFFFF) - (int32_t)((ctx->pc + 2) & 0xFFFFu);
        if (rel < -128 || rel > 127) {
            z80_add_error(ctx, ctx->cur_line,
                          "Relative jump out of range (%+d)", (int)rel);
        }
    }
    if (is_djnz) {
        z80_emit_byte(ctx, 0x10u);
    } else if (cc < 0) {
        z80_emit_byte(ctx, 0x18u);
    } else {
        z80_emit_byte(ctx, (uint8_t)(0x20u | (cc << 3)));
    }
    z80_emit_byte(ctx, (uint8_t)(rel & 0xFF));
}

static void enc_call(z80asm_ctx_t *ctx, char ops[][256], int nops)
{
    int32_t target = 0;
    int unres = 0;

    if (nops == 1) {
        if (!z80_eval_str(ctx, ops[0], &target, &unres)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid CALL target");
            return;
        }
        z80_emit_byte(ctx, 0xCDu);
        z80_emit_word(ctx, (uint16_t)target);
    } else if (nops == 2) {
        int cc = parse_cond(ops[0]);
        if (cc < 0 || !z80_eval_str(ctx, ops[1], &target, &unres)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid conditional CALL");
            return;
        }
        z80_emit_byte(ctx, (uint8_t)(0xC4u | (cc << 3)));
        z80_emit_word(ctx, (uint16_t)target);
    } else {
        z80_add_error(ctx, ctx->cur_line, "Invalid CALL operand count");
    }
}

static void enc_ret(z80asm_ctx_t *ctx, char ops[][256], int nops)
{
    if (nops == 0) {
        z80_emit_byte(ctx, 0xC9u);
    } else if (nops == 1) {
        int cc = parse_cond(ops[0]);
        if (cc < 0) {
            z80_add_error(ctx, ctx->cur_line, "Invalid RET condition");
            return;
        }
        z80_emit_byte(ctx, (uint8_t)(0xC0u | (cc << 3)));
    } else {
        z80_add_error(ctx, ctx->cur_line, "Invalid RET operand count");
    }
}

static void enc_in_out(z80asm_ctx_t *ctx, int is_out, char ops[][256], int nops)
{
    z80_op_t a, b;

    if (!is_out && nops == 1 && z80_strcasecmp_local(ops[0], "(C)") == 0) {
        z80_emit_byte(ctx, 0xEDu);
        z80_emit_byte(ctx, 0x70u);
        return;
    }
    if (nops != 2) {
        z80_add_error(ctx, ctx->cur_line, "Invalid IN/OUT operand count");
        return;
    }
    if (!is_out && z80_strcasecmp_local(ops[0], "F") == 0 &&
        z80_strcasecmp_local(ops[1], "(C)") == 0) {
        z80_emit_byte(ctx, 0xEDu);
        z80_emit_byte(ctx, 0x70u);
        return;
    }
    if (!parse_operand(ctx, ops[0], &a) || !parse_operand(ctx, ops[1], &b)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid IN/OUT operands");
        return;
    }
    if (!is_out) {
        if (a.kind == OP_REG8 && a.reg == 7 && b.kind == OP_IND_EXPR) {
            z80_emit_byte(ctx, 0xDBu);
            z80_emit_byte(ctx, (uint8_t)(b.val & 0xFF));
            return;
        }
        if (a.kind == OP_REG8 && b.kind == OP_IND_C) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, (uint8_t)(0x40u | (a.reg << 3)));
            return;
        }
    } else {
        if (a.kind == OP_IND_EXPR && b.kind == OP_REG8 && b.reg == 7) {
            z80_emit_byte(ctx, 0xD3u);
            z80_emit_byte(ctx, (uint8_t)(a.val & 0xFF));
            return;
        }
        if (a.kind == OP_IND_C && b.kind == OP_REG8) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, (uint8_t)(0x41u | (b.reg << 3)));
            return;
        }
        if (a.kind == OP_IND_C && b.kind == OP_EXPR && b.val == 0) {
            z80_emit_byte(ctx, 0xEDu);
            z80_emit_byte(ctx, 0x71u);
            return;
        }
    }
    z80_add_error(ctx, ctx->cur_line, "Unsupported IN/OUT operands");
}

/*----------------------------------------------------------------------------
 * Directives: ORG, EQU, DB/DEFB/DEFM, DW/DEFW, DS/DEFS, END
 *--------------------------------------------------------------------------*/
static void dir_db(z80asm_ctx_t *ctx, const char *args)
{
    const char *p = z80_skip_ws(args);
    if (*p == '\0') {
        z80_add_error(ctx, ctx->cur_line, "DB expects at least one item");
        return;
    }
    while (*p) {
        p = z80_skip_ws(p);
        if (*p == '"' || (*p == '\'' && p[1] && p[2] != '\'')) {
            char q = *p++;
            while (*p && *p != q) {
                unsigned char ch = (unsigned char)*p++;
                if (ch == '\\' && *p) {
                    char esc = *p++;
                    if (esc == 'n') ch = '\n';
                    else if (esc == 'r') ch = '\r';
                    else if (esc == 't') ch = '\t';
                    else if (esc == '0') ch = '\0';
                    else ch = (unsigned char)esc;
                }
                z80_emit_byte(ctx, ch);
            }
            if (*p != q) {
                z80_add_error(ctx, ctx->cur_line, "Unterminated string in DB");
                return;
            }
            p++;
        } else {
            int32_t v = 0;
            int unres = 0;
            if (!z80_eval_expr(ctx, &p, &v, &unres)) {
                z80_add_error(ctx, ctx->cur_line, "Invalid expression in DB");
                return;
            }
            z80_emit_byte(ctx, (uint8_t)(v & 0xFF));
        }
        p = z80_skip_ws(p);
        if (*p == ',') {
            p++;
        } else if (*p != '\0') {
            z80_add_error(ctx, ctx->cur_line, "Expected ',' in DB list");
            return;
        }
    }
}

static void dir_dw(z80asm_ctx_t *ctx, char ops[][256], int nops)
{
    int i;
    if (nops == 0) {
        z80_add_error(ctx, ctx->cur_line, "DW expects at least one word");
        return;
    }
    for (i = 0; i < nops; i++) {
        int32_t v = 0;
        int unres = 0;
        if (!z80_eval_str(ctx, ops[i], &v, &unres)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid expression in DW");
            return;
        }
        z80_emit_word(ctx, (uint16_t)(v & 0xFFFF));
    }
}

static void dir_ds(z80asm_ctx_t *ctx, char ops[][256], int nops)
{
    int32_t cnt = 0;
    int32_t fill = 0;
    int unres = 0;
    int32_t i;

    if (nops < 1 || nops > 2) {
        z80_add_error(ctx, ctx->cur_line, "DS expects count[, fill]");
        return;
    }
    if (!z80_eval_str(ctx, ops[0], &cnt, &unres)) {
        z80_add_error(ctx, ctx->cur_line, "Invalid DS count expression");
        return;
    }
    if (unres && ctx->pass == 1) {
        z80_add_error(ctx, ctx->cur_line,
                      "DS count must be resolved in Pass 1");
        return;
    }
    if (cnt < 0 || cnt > 65535) {
        z80_add_error(ctx, ctx->cur_line, "DS count out of range (%d)",
                      (int)cnt);
        return;
    }
    if (nops == 2) {
        if (!z80_eval_str(ctx, ops[1], &fill, &unres)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid DS fill expression");
            return;
        }
    }
    for (i = 0; i < cnt; i++) {
        z80_emit_byte(ctx, (uint8_t)(fill & 0xFF));
    }
}

/*----------------------------------------------------------------------------
 * Single-Line Assembler Dispatch
 *--------------------------------------------------------------------------*/
static int is_keyword_or_mnem(const char *tok)
{
    char up[32];
    int i;
    static const char *const k_words[] = {
        "ORG", "EQU", "DB", "DEFB", "DEFM", "DW", "DEFW", "DS", "DEFS", "END",
        "INCLUDE", "IF", "IFDEF", "IFNDEF", "ELSE", "ENDIF",
        "LD", "PUSH", "POP", "EX", "ADD", "ADC", "SUB", "SBC", "AND", "XOR",
        "OR", "CP", "INC", "DEC", "RLC", "RRC", "RL", "RR", "SLA", "SRA",
        "SRL", "BIT", "RES", "SET", "JP", "JR", "DJNZ", "CALL", "RET", "RST",
        "IM", "IN", "OUT", NULL
    };

    z80_str_upper(up, tok, sizeof(up));
    for (i = 0; k_words[i]; i++) {
        if (strcmp(up, k_words[i]) == 0) return 1;
    }
    for (i = 0; k_implied_ops[i].mnem; i++) {
        if (strcmp(up, k_implied_ops[i].mnem) == 0) return 1;
    }
    return 0;
}

static const char *read_token(const char *p, char *buf, size_t max_len)
{
    size_t n = 0;
    p = z80_skip_ws(p);
    while (*p && !isspace((unsigned char)*p) && *p != ':' && *p != ',' &&
           *p != '=') {
        if (n + 1 < max_len) {
            buf[n++] = *p;
        }
        p++;
    }
    buf[n] = '\0';
    return p;
}

static int cond_is_active(const z80asm_ctx_t *ctx)
{
    if (ctx->cond_sp == 0) {
        return 1;
    }
    return ctx->cond_active[ctx->cond_sp - 1] != 0;
}

static void write_lst_line(z80asm_ctx_t *ctx, const char *raw_line);

static void dir_include(z80asm_ctx_t *ctx, const char *args)
{
    const char *p = z80_skip_ws(args);
    char fname[256];
    char fullpath[Z80_PATH_MAX];
    char line_buf[Z80_LINE_MAX];
    char quote = 0;
    size_t n = 0;
    FILE *fp;
    uint16_t saved_line;

    if (ctx->inc_depth >= Z80_MAX_INC_DEPTH) {
        z80_add_error(ctx, ctx->cur_line, "INCLUDE nesting too deep");
        return;
    }
    if (*p == '"' || *p == '\'') {
        quote = *p++;
    }
    while (*p && n + 1 < sizeof(fname)) {
        if (quote && *p == quote) {
            p++;
            break;
        }
        if (!quote && isspace((unsigned char)*p)) {
            break;
        }
        fname[n++] = *p++;
    }
    fname[n] = '\0';
    if (fname[0] == '\0') {
        z80_add_error(ctx, ctx->cur_line, "Missing INCLUDE filename");
        return;
    }
    if (fname[0] == '/' || ctx->base_dir[0] == '\0') {
        snprintf(fullpath, sizeof(fullpath), "%s", fname);
    } else {
        snprintf(fullpath, sizeof(fullpath), "%.750s/%s",
                 ctx->base_dir, fname);
    }
    fp = fopen(fullpath, "r");
    if (!fp) {
        z80_add_error(ctx, ctx->cur_line,
                      "Cannot open INCLUDE '%s'", fname);
        return;
    }
    ctx->inc_depth++;
    saved_line = ctx->cur_line;
    while (fgets(line_buf, sizeof(line_buf), fp)) {
        size_t ln = strlen(line_buf);
        while (ln > 0 && (line_buf[ln - 1] == '\n' ||
                          line_buf[ln - 1] == '\r')) {
            line_buf[--ln] = '\0';
        }
        z80_assemble_line(ctx, line_buf);
        if (ctx->lst_fp) {
            write_lst_line(ctx, line_buf);
        }
        if (ctx->end_seen) {
            break;
        }
    }
    ctx->cur_line = saved_line;
    ctx->inc_depth--;
    fclose(fp);
}

static void write_lst_line(z80asm_ctx_t *ctx, const char *raw_line)
{
    FILE *fp = (FILE *)ctx->lst_fp;
    int i;
    if (!fp) {
        return;
    }
    if (ctx->line_byte_cnt > 0) {
        fprintf(fp, "%04X: ", (unsigned)(ctx->line_start_pc & 0xFFFFu));
        for (i = 0; i < 4; i++) {
            if (i < ctx->line_byte_cnt) {
                fprintf(fp, "%02X ", ctx->line_bytes[i]);
            } else {
                fprintf(fp, "   ");
            }
        }
    } else {
        fprintf(fp, "                  ");
    }
    fprintf(fp, "%s\n", raw_line);
}

static int handle_cond_directive(z80asm_ctx_t *ctx, const char *mnem,
                                 const char *args)
{
    int parent_act = cond_is_active(ctx);

    if (strcmp(mnem, "IF") == 0 || strcmp(mnem, "IFDEF") == 0 ||
        strcmp(mnem, "IFNDEF") == 0) {
        int val_true = 0;
        if (ctx->cond_sp >= Z80_MAX_COND_DEPTH) {
            z80_add_error(ctx, ctx->cur_line, "IF nesting too deep");
            return 1;
        }
        if (parent_act) {
            if (strcmp(mnem, "IF") == 0) {
                int32_t v = 0;
                int unres = 0;
                if (!z80_eval_str(ctx, args, &v, &unres)) {
                    z80_add_error(ctx, ctx->cur_line,
                                  "Invalid IF expression");
                }
                val_true = (v != 0);
            } else {
                char sym[Z80_SYM_NAME_MAX];
                int found;
                read_token(args, sym, sizeof(sym));
                found = (sym[0] != '\0' && z80_sym_find(ctx, sym) >= 0);
                val_true = (strcmp(mnem, "IFDEF") == 0) ? found : !found;
            }
        }
        ctx->cond_parent[ctx->cond_sp] = (uint8_t)parent_act;
        ctx->cond_active[ctx->cond_sp] = (uint8_t)(parent_act && val_true);
        ctx->cond_else[ctx->cond_sp] = 0;
        ctx->cond_sp++;
        return 1;
    }
    if (strcmp(mnem, "ELSE") == 0) {
        int top;
        if (ctx->cond_sp == 0) {
            z80_add_error(ctx, ctx->cur_line, "ELSE without matching IF");
            return 1;
        }
        top = ctx->cond_sp - 1;
        if (ctx->cond_else[top]) {
            z80_add_error(ctx, ctx->cur_line, "Duplicate ELSE in IF block");
            return 1;
        }
        ctx->cond_else[top] = 1;
        ctx->cond_active[top] = (uint8_t)(ctx->cond_parent[top] &&
                                          !ctx->cond_active[top]);
        return 1;
    }
    if (strcmp(mnem, "ENDIF") == 0) {
        if (ctx->cond_sp == 0) {
            z80_add_error(ctx, ctx->cur_line, "ENDIF without matching IF");
            return 1;
        }
        ctx->cond_sp--;
        return 1;
    }
    return 0;
}

void z80_assemble_line(z80asm_ctx_t *ctx, const char *raw_line)
{
    char clean[Z80_LINE_MAX];
    char tok1[Z80_SYM_NAME_MAX];
    char tok2[Z80_SYM_NAME_MAX];
    char mnem[32];
    char ops[32][256];
    const char *p;
    const char *after1;
    char label[Z80_SYM_NAME_MAX];
    int has_label = 0;
    int nops;
    int i;

    if (ctx->end_seen) {
        return;
    }
    ctx->line_start_pc = ctx->pc;
    ctx->line_byte_cnt = 0;

    strip_comment(clean, sizeof(clean), raw_line);
    p = z80_skip_ws(clean);
    if (*p == '\0') {
        return;
    }

    /* Check conditional directives before skipping inactive blocks */
    after1 = read_token(p, tok1, sizeof(tok1));
    z80_str_upper(mnem, tok1, sizeof(mnem));
    if (handle_cond_directive(ctx, mnem, after1)) {
        return;
    }
    if (!cond_is_active(ctx)) {
        return;
    }

    label[0] = '\0';
    if (*after1 == ':') {
        /* Explicit label: */
        snprintf(label, sizeof(label), "%s", tok1);
        has_label = 1;
        p = z80_skip_ws(after1 + 1);
    } else {
        /* Check "LABEL EQU expr" or "LABEL = expr" or column-0 label */
        const char *q = z80_skip_ws(after1);
        if (*q == '=') {
            int32_t v = 0;
            int unres = 0;
            if (!z80_eval_str(ctx, q + 1, &v, &unres)) {
                z80_add_error(ctx, ctx->cur_line, "Invalid '=' expression");
                return;
            }
            if (!unres) {
                z80_sym_define(ctx, tok1, (uint16_t)v, 1, ctx->cur_line);
            }
            return;
        }
        if (*q != '\0') {
            const char *after2 = read_token(q, tok2, sizeof(tok2));
            if (z80_strcasecmp_local(tok2, "EQU") == 0) {
                int32_t v = 0;
                int unres = 0;
                if (!z80_eval_str(ctx, after2, &v, &unres)) {
                    z80_add_error(ctx, ctx->cur_line,
                                  "Invalid EQU expression");
                    return;
                }
                if (!unres) {
                    z80_sym_define(ctx, tok1, (uint16_t)v, 1, ctx->cur_line);
                }
                return;
            }
        }
        /* Uncoloned label if starts at col 0 and is not a mnemonic */
        if (p == clean && !is_keyword_or_mnem(tok1) &&
            z80_is_ident_start(tok1[0])) {
            snprintf(label, sizeof(label), "%s", tok1);
            has_label = 1;
            p = z80_skip_ws(after1);
        }
    }

    if (has_label) {
        /* Check if followed by EQU */
        const char *q = z80_skip_ws(p);
        if (*q != '\0') {
            const char *after2 = read_token(q, tok2, sizeof(tok2));
            if (z80_strcasecmp_local(tok2, "EQU") == 0) {
                int32_t v = 0;
                int unres = 0;
                if (!z80_eval_str(ctx, after2, &v, &unres)) {
                    z80_add_error(ctx, ctx->cur_line,
                                  "Invalid EQU expression");
                    return;
                }
                if (!unres) {
                    z80_sym_define(ctx, label, (uint16_t)v, 1, ctx->cur_line);
                }
                return;
            }
        }
        z80_sym_define(ctx, label, (uint16_t)(ctx->pc & 0xFFFFu), 0,
                       ctx->cur_line);
    }

    p = z80_skip_ws(p);
    if (*p == '\0') {
        return;
    }

    p = read_token(p, tok1, sizeof(tok1));
    z80_str_upper(mnem, tok1, sizeof(mnem));
    p = z80_skip_ws(p);

    /* Directives */
    if (strcmp(mnem, "INCLUDE") == 0) {
        dir_include(ctx, p);
        return;
    }
    if (strcmp(mnem, "ORG") == 0) {
        int32_t v = 0;
        int unres = 0;
        if (!z80_eval_str(ctx, p, &v, &unres) || unres) {
            z80_add_error(ctx, ctx->cur_line, "Invalid ORG expression");
            return;
        }
        if (v < (int32_t)Z80_COM_ORIGIN || v > 0xFFFF) {
            z80_add_error(ctx, ctx->cur_line,
                          "ORG %04XH below CP/M COM origin 0100H",
                          (unsigned)(v & 0xFFFF));
            return;
        }
        if (!ctx->org_set && !ctx->has_emitted) {
            ctx->origin = (uint32_t)v;
            ctx->org_set = 1;
        }
        ctx->pc = (uint32_t)v;
        return;
    }
    if (strcmp(mnem, "END") == 0) {
        ctx->end_seen = 1;
        return;
    }
    if (strcmp(mnem, "DB") == 0 || strcmp(mnem, "DEFB") == 0 ||
        strcmp(mnem, "DEFM") == 0) {
        dir_db(ctx, p);
        return;
    }

    nops = split_operands(p, ops, 32);

    if (strcmp(mnem, "DW") == 0 || strcmp(mnem, "DEFW") == 0) {
        dir_dw(ctx, ops, nops);
        return;
    }
    if (strcmp(mnem, "DS") == 0 || strcmp(mnem, "DEFS") == 0) {
        dir_ds(ctx, ops, nops);
        return;
    }

    /* Implied 0-operand instructions */
    for (i = 0; k_implied_ops[i].mnem; i++) {
        if (strcmp(mnem, k_implied_ops[i].mnem) == 0) {
            if (nops != 0) {
                z80_add_error(ctx, ctx->cur_line,
                              "%s takes no operands", mnem);
                return;
            }
            if (k_implied_ops[i].prefix) {
                z80_emit_byte(ctx, k_implied_ops[i].prefix);
            }
            z80_emit_byte(ctx, k_implied_ops[i].opcode);
            return;
        }
    }

    if (strcmp(mnem, "LD") == 0)   { enc_ld(ctx, ops, nops); return; }
    if (strcmp(mnem, "ADD") == 0)  { enc_alu(ctx, 0, ops, nops); return; }
    if (strcmp(mnem, "ADC") == 0)  { enc_alu(ctx, 1, ops, nops); return; }
    if (strcmp(mnem, "SUB") == 0)  { enc_alu(ctx, 2, ops, nops); return; }
    if (strcmp(mnem, "SBC") == 0)  { enc_alu(ctx, 3, ops, nops); return; }
    if (strcmp(mnem, "AND") == 0)  { enc_alu(ctx, 4, ops, nops); return; }
    if (strcmp(mnem, "XOR") == 0)  { enc_alu(ctx, 5, ops, nops); return; }
    if (strcmp(mnem, "OR") == 0)   { enc_alu(ctx, 6, ops, nops); return; }
    if (strcmp(mnem, "CP") == 0)   { enc_alu(ctx, 7, ops, nops); return; }
    if (strcmp(mnem, "INC") == 0)  { enc_inc_dec(ctx, 0, ops, nops); return; }
    if (strcmp(mnem, "DEC") == 0)  { enc_inc_dec(ctx, 1, ops, nops); return; }
    if (strcmp(mnem, "PUSH") == 0) { enc_push_pop(ctx, 0, ops, nops); return; }
    if (strcmp(mnem, "POP") == 0)  { enc_push_pop(ctx, 1, ops, nops); return; }
    if (strcmp(mnem, "EX") == 0)   { enc_ex(ctx, ops, nops); return; }
    if (strcmp(mnem, "RLC") == 0)  { enc_rot(ctx, 0, ops, nops); return; }
    if (strcmp(mnem, "RRC") == 0)  { enc_rot(ctx, 1, ops, nops); return; }
    if (strcmp(mnem, "RL") == 0)   { enc_rot(ctx, 2, ops, nops); return; }
    if (strcmp(mnem, "RR") == 0)   { enc_rot(ctx, 3, ops, nops); return; }
    if (strcmp(mnem, "SLA") == 0)  { enc_rot(ctx, 4, ops, nops); return; }
    if (strcmp(mnem, "SRA") == 0)  { enc_rot(ctx, 5, ops, nops); return; }
    if (strcmp(mnem, "SRL") == 0)  { enc_rot(ctx, 7, ops, nops); return; }
    if (strcmp(mnem, "BIT") == 0)  { enc_bitop(ctx, 0x40u, ops, nops); return; }
    if (strcmp(mnem, "RES") == 0)  { enc_bitop(ctx, 0x80u, ops, nops); return; }
    if (strcmp(mnem, "SET") == 0)  { enc_bitop(ctx, 0xC0u, ops, nops); return; }
    if (strcmp(mnem, "JP") == 0)   { enc_jp(ctx, ops, nops); return; }
    if (strcmp(mnem, "JR") == 0)   { enc_jr_djnz(ctx, 0, ops, nops); return; }
    if (strcmp(mnem, "DJNZ") == 0) { enc_jr_djnz(ctx, 1, ops, nops); return; }
    if (strcmp(mnem, "CALL") == 0) { enc_call(ctx, ops, nops); return; }
    if (strcmp(mnem, "RET") == 0)  { enc_ret(ctx, ops, nops); return; }
    if (strcmp(mnem, "IN") == 0)   { enc_in_out(ctx, 0, ops, nops); return; }
    if (strcmp(mnem, "OUT") == 0)  { enc_in_out(ctx, 1, ops, nops); return; }

    if (strcmp(mnem, "RST") == 0) {
        int32_t v = 0;
        int unres = 0;
        if (nops != 1 || !z80_eval_str(ctx, ops[0], &v, &unres)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid RST operand");
            return;
        }
        if (ctx->pass == 2 && !unres && ((v & ~0x38) != 0)) {
            z80_add_error(ctx, ctx->cur_line,
                          "RST vector must be 00H..38H step 8");
            return;
        }
        z80_emit_byte(ctx, (uint8_t)(0xC7u | (v & 0x38)));
        return;
    }

    if (strcmp(mnem, "IM") == 0) {
        int32_t v = 0;
        int unres = 0;
        if (nops != 1 || !z80_eval_str(ctx, ops[0], &v, &unres)) {
            z80_add_error(ctx, ctx->cur_line, "Invalid IM operand");
            return;
        }
        z80_emit_byte(ctx, 0xEDu);
        if (v == 0)      z80_emit_byte(ctx, 0x46u);
        else if (v == 1) z80_emit_byte(ctx, 0x56u);
        else if (v == 2) z80_emit_byte(ctx, 0x5Eu);
        else {
            z80_add_error(ctx, ctx->cur_line, "IM mode must be 0, 1, or 2");
            z80_emit_byte(ctx, 0x46u);
        }
        return;
    }

    z80_add_error(ctx, ctx->cur_line, "Unknown instruction '%s'", mnem);
}

/*----------------------------------------------------------------------------
 * Two-Pass Host Buffer Driver
 *--------------------------------------------------------------------------*/
int z80_assemble_host(z80asm_ctx_t *ctx, const se_host_api_t *host)
{
    uint16_t total = host->get_total_lines ? host->get_total_lines() : 0;
    uint16_t row;
    char line_buf[Z80_LINE_MAX];
    int pass;

    ctx->total_lines = (int)total;
    for (pass = 1; pass <= 2; pass++) {
        ctx->pass = pass;
        ctx->pc = Z80_COM_ORIGIN;
        ctx->origin = Z80_COM_ORIGIN;
        ctx->org_set = 0;
        ctx->end_seen = 0;
        ctx->cond_sp = 0;
        ctx->inc_depth = 0;
        if (pass == 2) {
            ctx->image_len = 0;
            ctx->has_emitted = 0;
            ctx->min_addr = 0x10000u;
            ctx->max_addr = Z80_COM_ORIGIN;
        }
        for (row = 0; row < total; row++) {
            line_buf[0] = '\0';
            host->fetch_line(row, line_buf, sizeof(line_buf));
            ctx->cur_line = (uint16_t)(row + 1);
            z80_assemble_line(ctx, line_buf);
            if (ctx->end_seen) {
                break;
            }
        }
        if (ctx->cond_sp > 0) {
            z80_add_error(ctx, (uint16_t)(total > 0 ? total : 1),
                          "Unclosed IF block (%d open)", ctx->cond_sp);
        }
        if (pass == 1 && ctx->err_count > 0) {
            break;
        }
    }
    return ctx->err_count == 0 ? 1 : 0;
}

static int cmp_sym_ptr(const void *a, const void *b)
{
    const z80_sym_t *sa = *(const z80_sym_t *const *)a;
    const z80_sym_t *sb = *(const z80_sym_t *const *)b;
    return z80_strcasecmp_local(sa->name, sb->name);
}

int z80_write_sym_file(const z80asm_ctx_t *ctx, const char *path)
{
    FILE *fp;
    const z80_sym_t *ptrs[Z80_MAX_SYMBOLS];
    int n = 0;
    int i;

    fp = fopen(path, "w");
    if (!fp) {
        return 0;
    }
    for (i = 0; i < ctx->sym_count; i++) {
        if (ctx->syms[i].defined) {
            ptrs[n++] = &ctx->syms[i];
        }
    }
    if (n > 1) {
        qsort(ptrs, (size_t)n, sizeof(ptrs[0]), cmp_sym_ptr);
    }
    for (i = 0; i < n; i++) {
        fprintf(fp, "%-20s = %04XH\n", ptrs[i]->name,
                (unsigned)ptrs[i]->value);
    }
    return fclose(fp) == 0 ? 1 : 0;
}

int z80_write_lst_file(z80asm_ctx_t *ctx, const se_host_api_t *host,
                       const char *path)
{
    FILE *fp;
    uint16_t total = host->get_total_lines ? host->get_total_lines() : 0;
    uint16_t row;
    char line_buf[Z80_LINE_MAX];

    fp = fopen(path, "w");
    if (!fp) {
        return 0;
    }
    ctx->lst_fp = fp;
    ctx->pass = 2;
    ctx->pc = Z80_COM_ORIGIN;
    ctx->origin = Z80_COM_ORIGIN;
    ctx->org_set = 0;
    ctx->end_seen = 0;
    ctx->cond_sp = 0;
    ctx->inc_depth = 0;
    for (row = 0; row < total; row++) {
        line_buf[0] = '\0';
        host->fetch_line(row, line_buf, sizeof(line_buf));
        ctx->cur_line = (uint16_t)(row + 1);
        z80_assemble_line(ctx, line_buf);
        write_lst_line(ctx, line_buf);
        if (ctx->end_seen) {
            break;
        }
    }
    ctx->lst_fp = NULL;
    return fclose(fp) == 0 ? 1 : 0;
}
