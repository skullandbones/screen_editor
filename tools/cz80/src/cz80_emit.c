/*
 * cz80_emit.c - Z80/Z180 Code Emitter, CRT0 & On-Demand Runtime for CZCC1
 * Emits Zilog mnemonics compatible with z88dk-z80asm and Z80ASM.PRL.
 */

#include "cz80_defs.h"

static char         s_str_pool[MAX_STR_POOL];
static unsigned int s_str_used = 0;
static StrEnt       s_str_ents[MAX_STR_ENTS];
static unsigned int s_str_count = 0;

unsigned int ty_ptr_depth(unsigned int t)
{
    return (t & TY_PTR_MASK) >> TY_PTR_SHIFT;
}

unsigned int ty_ptr_to(unsigned int t)
{
    unsigned int d = ty_ptr_depth(t);
    if (d < 15) {
        d++;
    }
    return (t & ~(TY_PTR_MASK | TY_ARRAY)) | (d << TY_PTR_SHIFT);
}

unsigned int ty_deref(unsigned int t)
{
    unsigned int d = ty_ptr_depth(t);
    if (d == 0) {
        return t & ~TY_ARRAY;
    }
    d--;
    return (t & ~(TY_PTR_MASK | TY_ARRAY)) | (d << TY_PTR_SHIFT);
}

unsigned int ty_is_unsigned(unsigned int t)
{
    if (ty_ptr_depth(t) > 0) {
        return 1;
    }
    return (t & TY_UNSIGNED) != 0;
}

unsigned int ty_is_char(unsigned int t)
{
    if (ty_ptr_depth(t) > 0) {
        return 0;
    }
    return (t & TY_BASE_MASK) == TY_CHAR;
}

unsigned int ty_size(unsigned int t)
{
    if (ty_ptr_depth(t) > 0) {
        return 2;
    }
    if ((t & TY_BASE_MASK) == TY_CHAR) {
        return 1;
    }
    if ((t & TY_BASE_MASK) == TY_VOID) {
        return 0;
    }
    return 2;
}

unsigned int ty_elem_size(unsigned int t)
{
    if (ty_ptr_depth(t) == 0) {
        return 1;
    }
    return ty_size(ty_deref(t));
}

unsigned int new_label(void)
{
    return ++g_next_label;
}

int add_string_lit(const char *s, unsigned int len)
{
    unsigned int i;
    unsigned int j;
    StrEnt *e;

    /* Deduplicate identical string literals */
    for (i = 0; i < s_str_count; i++) {
        if (s_str_ents[i].len == len) {
            unsigned int off = s_str_ents[i].pool_off;
            unsigned char same = 1;
            for (j = 0; j < len; j++) {
                if (s_str_pool[off + j] != s[j]) {
                    same = 0;
                    break;
                }
            }
            if (same) {
                return (int)i;
            }
        }
    }
    if (s_str_count >= MAX_STR_ENTS ||
        s_str_used + len + 1 > MAX_STR_POOL) {
        io_err_msg("string literal pool full");
        return 0;
    }
    e = &s_str_ents[s_str_count];
    e->pool_off = s_str_used;
    e->len = len;
    e->label_id = new_label();
    for (j = 0; j < len; j++) {
        s_str_pool[s_str_used++] = s[j];
    }
    s_str_pool[s_str_used++] = 0;
    return (int)(s_str_count++);
}

void emit_line(const char *s)
{
    io_puts(s);
    io_putc('\n');
}

void emit_label(unsigned int id)
{
    io_puts("_L");
    io_put_udec(id);
    io_puts(":\n");
}

void emit_fn_label(const char *name)
{
    io_putc('_');
    io_puts(name);
    io_puts(":\n");
}

void emit_global_label(const char *name)
{
    io_puts("_G_");
    io_puts(name);
    io_puts(":\n");
}

void emit_jp(const char *cc, unsigned int lbl)
{
    io_puts("        JP      ");
    if (cc && cc[0]) {
        io_puts(cc);
        io_puts(", ");
    }
    io_puts("_L");
    io_put_udec(lbl);
    io_putc('\n');
}

void emit_ld_hl_num(int val)
{
    io_puts("        LD      HL, ");
    io_put_hex4((unsigned int)val & 0xFFFF);
    io_putc('\n');
}

void emit_sign_ext_l(void)
{
    emit_line("        LD      A, L");
    emit_line("        RLCA");
    emit_line("        SBC     A, A");
    emit_line("        LD      H, A");
}

void emit_zero_ext_l(void)
{
    emit_line("        LD      H, 0");
}

static void emit_ix_disp(int off)
{
    io_puts("(IX");
    if (off >= 0) {
        io_putc('+');
        io_put_dec(off);
    } else {
        io_put_dec(off);
    }
    io_putc(')');
}

static void emit_local_addr_hl(int off)
{
    emit_line("        PUSH    IX");
    emit_line("        POP     HL");
    if (off != 0) {
        io_puts("        LD      DE, ");
        io_put_hex4((unsigned int)off & 0xFFFF);
        io_putc('\n');
        emit_line("        ADD     HL, DE");
    }
}

void emit_addr_lval(LVal *lv)
{
    if (lv->kind == LV_GLOBAL) {
        io_puts("        LD      HL, _G_");
        io_puts(lv->name);
        io_putc('\n');
    } else if (lv->kind == LV_LOCAL) {
        emit_local_addr_hl(lv->offset);
    }
    /* LV_INDIRECT: address is already in HL */
}

void emit_load_lval(LVal *lv)
{
    unsigned int is_ch = ty_is_char(lv->type);
    unsigned int is_u = ty_is_unsigned(lv->type);

    if (lv->kind == LV_GLOBAL) {
        if (is_ch) {
            io_puts("        LD      A, (_G_");
            io_puts(lv->name);
            io_puts(")\n");
            emit_line("        LD      L, A");
            if (is_u) {
                emit_zero_ext_l();
            } else {
                emit_sign_ext_l();
            }
        } else {
            io_puts("        LD      HL, (_G_");
            io_puts(lv->name);
            io_puts(")\n");
        }
        return;
    }

    if (lv->kind == LV_LOCAL) {
        if (lv->offset >= -126 && lv->offset <= 125) {
            if (is_ch) {
                io_puts("        LD      L, ");
                emit_ix_disp(lv->offset);
                io_putc('\n');
                if (is_u) {
                    emit_zero_ext_l();
                } else {
                    emit_sign_ext_l();
                }
            } else {
                io_puts("        LD      L, ");
                emit_ix_disp(lv->offset);
                io_putc('\n');
                io_puts("        LD      H, ");
                emit_ix_disp(lv->offset + 1);
                io_putc('\n');
            }
        } else {
            emit_local_addr_hl(lv->offset);
            if (is_ch) {
                emit_line("        LD      L, (HL)");
                if (is_u) {
                    emit_zero_ext_l();
                } else {
                    emit_sign_ext_l();
                }
            } else {
                emit_line("        LD      E, (HL)");
                emit_line("        INC     HL");
                emit_line("        LD      D, (HL)");
                emit_line("        EX      DE, HL");
            }
        }
        return;
    }

    /* LV_INDIRECT: address in HL */
    if (is_ch) {
        emit_line("        LD      L, (HL)");
        if (is_u) {
            emit_zero_ext_l();
        } else {
            emit_sign_ext_l();
        }
    } else {
        emit_line("        LD      E, (HL)");
        emit_line("        INC     HL");
        emit_line("        LD      D, (HL)");
        emit_line("        EX      DE, HL");
    }
}

void emit_store_lval(LVal *lv)
{
    /* Value in HL; for LV_INDIRECT, target address is on stack (POP DE) */
    unsigned int is_ch = ty_is_char(lv->type);

    if (lv->kind == LV_GLOBAL) {
        if (is_ch) {
            emit_line("        LD      A, L");
            io_puts("        LD      (_G_");
            io_puts(lv->name);
            io_puts("), A\n");
        } else {
            io_puts("        LD      (_G_");
            io_puts(lv->name);
            io_puts("), HL\n");
        }
        return;
    }

    if (lv->kind == LV_LOCAL) {
        if (lv->offset >= -126 && lv->offset <= 125) {
            if (is_ch) {
                io_puts("        LD      ");
                emit_ix_disp(lv->offset);
                io_puts(", L\n");
            } else {
                io_puts("        LD      ");
                emit_ix_disp(lv->offset);
                io_puts(", L\n");
                io_puts("        LD      ");
                emit_ix_disp(lv->offset + 1);
                io_puts(", H\n");
            }
        } else {
            emit_line("        PUSH    HL");
            emit_local_addr_hl(lv->offset);
            emit_line("        EX      DE, HL");
            emit_line("        POP     HL");
            if (is_ch) {
                emit_line("        LD      A, L");
                emit_line("        LD      (DE), A");
            } else {
                emit_line("        LD      A, L");
                emit_line("        LD      (DE), A");
                emit_line("        INC     DE");
                emit_line("        LD      A, H");
                emit_line("        LD      (DE), A");
            }
        }
        return;
    }

    /* LV_INDIRECT: target address popped from stack into DE, value in HL */
    emit_line("        POP     DE");
    if (is_ch) {
        emit_line("        LD      A, L");
        emit_line("        LD      (DE), A");
    } else {
        emit_line("        LD      A, L");
        emit_line("        LD      (DE), A");
        emit_line("        INC     DE");
        emit_line("        LD      A, H");
        emit_line("        LD      (DE), A");
    }
}

void emit_header(void)
{
    s_str_used = 0;
    s_str_count = 0;
    emit_line("; Generated by CZ80 Phase 1 C Compiler (CZCC1)");
    if (g_cpu_z180) {
        emit_line("; Target: Z180 CP/M-80 RomWBW (-mz180)");
    } else {
        emit_line("; Target: Z80 CP/M-80 RomWBW (-mz80)");
    }
    emit_line("        ORG     0100H");
    emit_line("_CZ_START:");
    emit_line("        LD      (_CZ_SAVED_SP), SP");
    if (g_preserve_ccp) {
        emit_line("        LD      SP, 0D000H");
    } else {
        emit_line("        LD      HL, (0006H)");
        emit_line("        LD      SP, HL");
    }
    emit_line("        CALL    _main");
    if (g_preserve_ccp) {
        emit_line("        LD      SP, (_CZ_SAVED_SP)");
        emit_line("        RET");
    } else {
        emit_line("        JP      0000H");
    }
}

static void emit_rt_mul16(void)
{
    emit_line("__cz_mul16:");
    if (g_cpu_z180) {
        emit_line("        LD      B, E");
        emit_line("        LD      C, L");
        emit_line("        DB      0EDH, 04CH");
        emit_line("        PUSH    BC");
        emit_line("        LD      B, D");
        emit_line("        LD      C, L");
        emit_line("        DB      0EDH, 04CH");
        emit_line("        LD      A, C");
        emit_line("        LD      B, E");
        emit_line("        LD      C, H");
        emit_line("        DB      0EDH, 04CH");
        emit_line("        ADD     A, C");
        emit_line("        POP     HL");
        emit_line("        ADD     A, H");
        emit_line("        LD      H, A");
        emit_line("        RET");
    } else {
        emit_line("        LD      B, H");
        emit_line("        LD      C, L");
        emit_line("        LD      HL, 0");
        emit_line("        LD      A, 16");
        emit_line("__cz_mul_lp:");
        emit_line("        ADD     HL, HL");
        emit_line("        RL      C");
        emit_line("        RL      B");
        emit_line("        JR      NC, __cz_mul_nc");
        emit_line("        ADD     HL, DE");
        emit_line("__cz_mul_nc:");
        emit_line("        DEC     A");
        emit_line("        JR      NZ, __cz_mul_lp");
        emit_line("        RET");
    }
}

static void emit_rt_udiv16(void)
{
    emit_line("__cz_udiv16:");
    emit_line("        LD      B, H");
    emit_line("        LD      C, L");
    emit_line("        LD      A, B");
    emit_line("        OR      C");
    emit_line("        JR      NZ, __cz_ud_ok");
    emit_line("        LD      HL, 0");
    emit_line("        LD      DE, 0");
    emit_line("        RET");
    emit_line("__cz_ud_ok:");
    emit_line("        LD      HL, 0");
    emit_line("        LD      A, 16");
    emit_line("__cz_ud_lp:");
    emit_line("        SLA     E");
    emit_line("        RL      D");
    emit_line("        ADC     HL, HL");
    emit_line("        JR      C, __cz_ud_sub");
    emit_line("        SBC     HL, BC");
    emit_line("        JR      NC, __cz_ud_ge");
    emit_line("        ADD     HL, BC");
    emit_line("        JR      __cz_ud_nx");
    emit_line("__cz_ud_sub:");
    emit_line("        OR      A");
    emit_line("        SBC     HL, BC");
    emit_line("__cz_ud_ge:");
    emit_line("        INC     E");
    emit_line("__cz_ud_nx:");
    emit_line("        DEC     A");
    emit_line("        JR      NZ, __cz_ud_lp");
    emit_line("        EX      DE, HL");
    emit_line("        RET");
}

static void emit_rt_sdiv16(void)
{
    emit_line("__cz_sdiv16:");
    emit_line("        LD      A, D");
    emit_line("        XOR     H");
    emit_line("        PUSH    AF");
    emit_line("        LD      A, D");
    emit_line("        PUSH    AF");
    emit_line("        BIT     7, D");
    emit_line("        JR      Z, __cz_sd_p1");
    emit_line("        XOR     A");
    emit_line("        SUB     E");
    emit_line("        LD      E, A");
    emit_line("        SBC     A, A");
    emit_line("        SUB     D");
    emit_line("        LD      D, A");
    emit_line("__cz_sd_p1:");
    emit_line("        BIT     7, H");
    emit_line("        JR      Z, __cz_sd_p2");
    emit_line("        XOR     A");
    emit_line("        SUB     L");
    emit_line("        LD      L, A");
    emit_line("        SBC     A, A");
    emit_line("        SUB     H");
    emit_line("        LD      H, A");
    emit_line("__cz_sd_p2:");
    emit_line("        CALL    __cz_udiv16");
    emit_line("        POP     AF");
    emit_line("        BIT     7, A");
    emit_line("        JR      Z, __cz_sd_rp");
    emit_line("        XOR     A");
    emit_line("        SUB     E");
    emit_line("        LD      E, A");
    emit_line("        SBC     A, A");
    emit_line("        SUB     D");
    emit_line("        LD      D, A");
    emit_line("__cz_sd_rp:");
    emit_line("        POP     AF");
    emit_line("        BIT     7, A");
    emit_line("        RET     Z");
    emit_line("        XOR     A");
    emit_line("        SUB     L");
    emit_line("        LD      L, A");
    emit_line("        SBC     A, A");
    emit_line("        SUB     H");
    emit_line("        LD      H, A");
    emit_line("        RET");
}

static void emit_rt_shifts(void)
{
    if (g_rt_used & RT_SHL16) {
        emit_line("__cz_shl16:");
        emit_line("        EX      DE, HL");
        emit_line("        LD      A, E");
        emit_line("        AND     0FH");
        emit_line("        RET     Z");
        emit_line("        LD      B, A");
        emit_line("__cz_shl_lp:");
        emit_line("        ADD     HL, HL");
        emit_line("        DJNZ    __cz_shl_lp");
        emit_line("        RET");
    }
    if (g_rt_used & RT_LSR16) {
        emit_line("__cz_lsr16:");
        emit_line("        EX      DE, HL");
        emit_line("        LD      A, E");
        emit_line("        AND     0FH");
        emit_line("        RET     Z");
        emit_line("        LD      B, A");
        emit_line("__cz_lsr_lp:");
        emit_line("        SRL     H");
        emit_line("        RR      L");
        emit_line("        DJNZ    __cz_lsr_lp");
        emit_line("        RET");
    }
    if (g_rt_used & RT_ASR16) {
        emit_line("__cz_asr16:");
        emit_line("        EX      DE, HL");
        emit_line("        LD      A, E");
        emit_line("        AND     0FH");
        emit_line("        RET     Z");
        emit_line("        LD      B, A");
        emit_line("__cz_asr_lp:");
        emit_line("        SRA     H");
        emit_line("        RR      L");
        emit_line("        DJNZ    __cz_asr_lp");
        emit_line("        RET");
    }
}

static void emit_rt_cmps(void)
{
    if (g_rt_used & RT_UCMP) {
        emit_line("__cz_ucmp:");
        emit_line("        LD      A, D");
        emit_line("        CP      H");
        emit_line("        RET     NZ");
        emit_line("        LD      A, E");
        emit_line("        CP      L");
        emit_line("        RET");
    }
    if (g_rt_used & RT_SCMP) {
        emit_line("__cz_scmp:");
        emit_line("        LD      A, D");
        emit_line("        XOR     80H");
        emit_line("        LD      B, A");
        emit_line("        LD      A, H");
        emit_line("        XOR     80H");
        emit_line("        LD      C, A");
        emit_line("        LD      A, B");
        emit_line("        CP      C");
        emit_line("        RET     NZ");
        emit_line("        LD      A, E");
        emit_line("        CP      L");
        emit_line("        RET");
    }
}

static void emit_rt_builtins(void)
{
    if (g_rt_used & (RT_PUTS | RT_PRINT_INT | RT_PRINT_UINT | RT_PRINT_HEX)) {
        g_rt_used |= RT_PUTCHAR;
    }
    if (g_rt_used & (RT_PRINT_INT | RT_PRINT_UINT)) {
        g_rt_used |= RT_UDIV16;
    }
    if (g_rt_used & RT_PUTCHAR) {
        emit_line("_putchar:");
        emit_line("        POP     DE");
        emit_line("        POP     HL");
        emit_line("        PUSH    HL");
        emit_line("        PUSH    DE");
        emit_line("__cz_putc_hl:");
        emit_line("        PUSH    HL");
        emit_line("        LD      A, L");
        emit_line("        CP      0AH");
        emit_line("        JR      NZ, __cz_pc_raw");
        emit_line("        LD      C, 2");
        emit_line("        LD      E, 0DH");
        emit_line("        CALL    0005H");
        emit_line("        POP     HL");
        emit_line("        PUSH    HL");
        emit_line("        LD      A, L");
        emit_line("__cz_pc_raw:");
        emit_line("        LD      E, A");
        emit_line("        LD      C, 2");
        emit_line("        CALL    0005H");
        emit_line("        POP     HL");
        emit_line("        RET");
    }
    if (g_rt_used & RT_PUTS) {
        emit_line("_puts:");
        emit_line("        POP     DE");
        emit_line("        POP     HL");
        emit_line("        PUSH    HL");
        emit_line("        PUSH    DE");
        emit_line("__cz_puts_lp:");
        emit_line("        LD      A, (HL)");
        emit_line("        OR      A");
        emit_line("        JR      Z, __cz_puts_nl");
        emit_line("        PUSH    HL");
        emit_line("        LD      L, A");
        emit_line("        LD      H, 0");
        emit_line("        CALL    __cz_putc_hl");
        emit_line("        POP     HL");
        emit_line("        INC     HL");
        emit_line("        JR      __cz_puts_lp");
        emit_line("__cz_puts_nl:");
        emit_line("        LD      HL, 000AH");
        emit_line("        CALL    __cz_putc_hl");
        emit_line("        LD      HL, 0");
        emit_line("        RET");
    }
    if (g_rt_used & RT_GETCHAR) {
        emit_line("_getchar:");
        emit_line("        LD      C, 1");
        emit_line("        CALL    0005H");
        emit_line("        LD      L, A");
        emit_line("        LD      H, 0");
        emit_line("        RET");
    }
    if (g_rt_used & RT_BDOS) {
        /* bdos(int fn, int de) -> arg0 at SP+4, arg1 at SP+2 */
        emit_line("_bdos:");
        emit_line("        PUSH    IX");
        emit_line("        LD      IX, 0");
        emit_line("        ADD     IX, SP");
        emit_line("        LD      C, (IX+6)");
        emit_line("        LD      E, (IX+4)");
        emit_line("        LD      D, (IX+5)");
        emit_line("        CALL    0005H");
        emit_line("        POP     IX");
        emit_line("        RET");
    }
    if (g_rt_used & RT_PRINT_INT) {
        emit_line("_print_int:");
        emit_line("        POP     DE");
        emit_line("        POP     HL");
        emit_line("        PUSH    HL");
        emit_line("        PUSH    DE");
        emit_line("        BIT     7, H");
        emit_line("        JR      Z, __cz_pu_hl");
        emit_line("        PUSH    HL");
        emit_line("        LD      HL, 002DH");
        emit_line("        CALL    __cz_putc_hl");
        emit_line("        POP     HL");
        emit_line("        XOR     A");
        emit_line("        SUB     L");
        emit_line("        LD      L, A");
        emit_line("        SBC     A, A");
        emit_line("        SUB     H");
        emit_line("        LD      H, A");
        emit_line("        JR      __cz_pu_hl");
    }
    if (g_rt_used & (RT_PRINT_INT | RT_PRINT_UINT)) {
        emit_line("_print_uint:");
        emit_line("        POP     DE");
        emit_line("        POP     HL");
        emit_line("        PUSH    HL");
        emit_line("        PUSH    DE");
        emit_line("__cz_pu_hl:");
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_line("        JR      NZ, __cz_pu_nz");
        emit_line("        LD      HL, 0030H");
        emit_line("        JP      __cz_putc_hl");
        emit_line("__cz_pu_nz:");
        emit_line("        LD      B, 0");
        emit_line("__cz_pu_lp:");
        emit_line("        LD      A, H");
        emit_line("        OR      L");
        emit_line("        JR      Z, __cz_pu_out");
        emit_line("        PUSH    BC");
        emit_line("        EX      DE, HL");
        emit_line("        LD      HL, 10");
        emit_line("        CALL    __cz_udiv16");
        emit_line("        POP     BC");
        emit_line("        LD      A, E");
        emit_line("        ADD     A, 30H");
        emit_line("        PUSH    AF");
        emit_line("        INC     B");
        emit_line("        JR      __cz_pu_lp");
        emit_line("__cz_pu_out:");
        emit_line("        POP     AF");
        emit_line("        PUSH    BC");
        emit_line("        LD      L, A");
        emit_line("        LD      H, 0");
        emit_line("        CALL    __cz_putc_hl");
        emit_line("        POP     BC");
        emit_line("        DJNZ    __cz_pu_out");
        emit_line("        RET");
    }
    if (g_rt_used & RT_PRINT_HEX) {
        emit_line("_print_hex:");
        emit_line("        POP     DE");
        emit_line("        POP     HL");
        emit_line("        PUSH    HL");
        emit_line("        PUSH    DE");
        emit_line("        LD      A, H");
        emit_line("        CALL    __cz_ph_b");
        emit_line("        LD      A, L");
        emit_line("__cz_ph_b:");
        emit_line("        PUSH    AF");
        emit_line("        RRCA");
        emit_line("        RRCA");
        emit_line("        RRCA");
        emit_line("        RRCA");
        emit_line("        CALL    __cz_ph_n");
        emit_line("        POP     AF");
        emit_line("__cz_ph_n:");
        emit_line("        AND     0FH");
        emit_line("        ADD     A, 30H");
        emit_line("        CP      3AH");
        emit_line("        JR      C, __cz_ph_ok");
        emit_line("        ADD     A, 7");
        emit_line("__cz_ph_ok:");
        emit_line("        PUSH    HL");
        emit_line("        LD      L, A");
        emit_line("        LD      H, 0");
        emit_line("        CALL    __cz_putc_hl");
        emit_line("        POP     HL");
        emit_line("        RET");
    }
}

static void emit_string_pool(void)
{
    unsigned int i;
    unsigned int j;

    if (s_str_count == 0) {
        return;
    }
    emit_line("; --- String Literal Pool ---");
    for (i = 0; i < s_str_count; i++) {
        StrEnt *e = &s_str_ents[i];
        io_puts("_S");
        io_put_udec(i);
        io_puts(":\n");
        for (j = 0; j < e->len; j++) {
            unsigned char ch = (unsigned char)s_str_pool[e->pool_off + j];
            if ((j & 7) == 0) {
                if (j > 0) {
                    io_putc('\n');
                }
                io_puts("        DB      ");
            } else {
                io_puts(", ");
            }
            io_put_udec((unsigned int)ch);
        }
        if (e->len == 0) {
            io_puts("        DB      0\n");
        } else {
            io_puts("\n        DB      0\n");
        }
    }
}

static void emit_globals(void)
{
    unsigned int i;

    emit_line("; --- Global Data & BSS ---");
    emit_line("_CZ_SAVED_SP:");
    emit_line("        DW      0");
    for (i = 0; i < g_sym_count; i++) {
        Sym *s = &g_syms[i];
        if (s->sclass != SC_GLOBAL || !s->defined) {
            continue;
        }
        emit_global_label(s->name);
        if (s->arr_len > 0) {
            unsigned int bytes = s->arr_len * ty_elem_size(s->type);
            io_puts("        DS      ");
            io_put_udec(bytes);
            io_puts(", 0\n");
        } else if (s->init_str >= 0) {
            io_puts("        DW      _S");
            io_put_udec((unsigned int)s->init_str);
            io_putc('\n');
        } else if (ty_is_char(s->type)) {
            io_puts("        DB      ");
            io_put_udec((unsigned int)(s->init_val & 0xFF));
            io_putc('\n');
        } else {
            io_puts("        DW      ");
            io_put_hex4((unsigned int)s->init_val & 0xFFFF);
            io_putc('\n');
        }
    }
}

void emit_footer(void)
{
    emit_rt_builtins();
    if (g_rt_used & RT_SDIV16) {
        g_rt_used |= RT_UDIV16;
    }
    if (g_rt_used & RT_MUL16) {
        emit_rt_mul16();
    }
    if (g_rt_used & RT_UDIV16) {
        emit_rt_udiv16();
    }
    if (g_rt_used & RT_SDIV16) {
        emit_rt_sdiv16();
    }
    emit_rt_shifts();
    emit_rt_cmps();
    emit_string_pool();
    emit_globals();
}
