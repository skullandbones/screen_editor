/*==============================================================================
 * DIALECT_SCANNER.C: Z80 Assembler Dialect Converter - Dialect Fingerprinting
 *
 * Purpose:
 *   Analyzes assembly lines and token streams to detect the dominant assembler
 *   dialect (M80, z88dk, sjasmplus, DRI MAC 8080, or Generic Zilog). Computes
 *   heuristic profile scores and confidence metrics.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include <ctype.h>
#include "asmconv.h"

const char *asm_dialect_name(uint8_t dialect)
{
    switch (dialect) {
    case DIALECT_M80:
        return "Microsoft M80 / SLR";
    case DIALECT_Z88DK:
        return "z88dk-z80asm";
    case DIALECT_SJASMPLUS:
        return "sjasmplus / Pasmo";
    case DIALECT_DRI8080:
        return "DRI MAC / RMAC (8080)";
    case DIALECT_NEUTRAL:
        return "Generic Zilog Z80 (Neutral)";
    default:
        return "Unknown Dialect";
    }
}

void asm_detect_init(asm_detection_result_t *res)
{
    if (!res) return;
    memset(res, 0, sizeof(asm_detection_result_t));
    res->dominant_dialect = DIALECT_NEUTRAL;
    res->confidence_pct = 100;
}

/* Helper to check if char is valid hex digit */
static int is_hex_char(char c)
{
    return (c >= '0' && c <= '9') ||
           (c >= 'A' && c <= 'F') ||
           (c >= 'a' && c <= 'f');
}

/* Check operand string for radix patterns outside quoted literals */
static void scan_operands_radix(const char *ops, int32_t *scores)
{
    const char *p = ops;
    char q = 0;

    if (!ops || !scores) return;

    while (*p) {
        if (q != 0) {
            if (*p == q) q = 0;
            p++;
            continue;
        }
        if (*p == '"' || *p == '\'') {
            q = *p++;
            continue;
        }

        /* 0xNN hex prefix (z88dk / sjasmplus) */
        if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X') &&
            is_hex_char(p[2])) {
            scores[DIALECT_Z88DK] += 8;
            scores[DIALECT_SJASMPLUS] += 8;
            p += 2;
            while (is_hex_char(*p)) p++;
            continue;
        }

        /* 0bNN binary prefix (z88dk / sjasmplus) */
        if (p[0] == '0' && (p[1] == 'b' || p[1] == 'B') &&
            (p[2] == '0' || p[2] == '1')) {
            scores[DIALECT_Z88DK] += 8;
            scores[DIALECT_SJASMPLUS] += 8;
            p += 2;
            while (*p == '0' || *p == '1') p++;
            continue;
        }

        /* $NN hex prefix (z88dk / sjasmplus) */
        if (*p == '$' && is_hex_char(p[1])) {
            scores[DIALECT_Z88DK] += 8;
            scores[DIALECT_SJASMPLUS] += 5;
            p++;
            while (is_hex_char(*p)) p++;
            continue;
        }

        /* #NN hex prefix (sjasmplus) */
        if (*p == '#' && is_hex_char(p[1])) {
            scores[DIALECT_SJASMPLUS] += 10;
            p++;
            while (is_hex_char(*p)) p++;
            continue;
        }

        /* %NN binary prefix (z88dk / sjasmplus) */
        if (*p == '%' && (p[1] == '0' || p[1] == '1')) {
            scores[DIALECT_Z88DK] += 8;
            scores[DIALECT_SJASMPLUS] += 8;
            p++;
            while (*p == '0' || *p == '1') p++;
            continue;
        }

        /* Number starting with digit: check for trailing H or B */
        if (isdigit((unsigned char)*p)) {
            const char *start = p;
            int all_bin = 1;
            while (is_hex_char(*p)) {
                if (*p != '0' && *p != '1') all_bin = 0;
                p++;
            }
            if ((*p == 'H' || *p == 'h') && !isalnum((unsigned char)p[1])) {
                scores[DIALECT_M80] += 8;
                scores[DIALECT_DRI8080] += 8;
                p++;
                continue;
            }
            if (all_bin && (p - start > 0) &&
                (*p == 'B' || *p == 'b') && !isalnum((unsigned char)p[1])) {
                scores[DIALECT_M80] += 8;
                scores[DIALECT_DRI8080] += 8;
                p++;
                continue;
            }
            continue;
        }

        p++;
    }
}

void asm_scan_line_scores(const asm_line_parts_t *parts, int32_t *scores)
{
    if (!parts || !scores) return;

    /* 1. Label Analysis */
    if (parts->has_label) {
        if (parts->label[0] == '.') {
            scores[DIALECT_Z88DK] += 5;
            scores[DIALECT_SJASMPLUS] += 5;
        } else if (parts->label[0] == '?' ||
                   (parts->label[0] == '$' && parts->label[1] == '$')) {
            scores[DIALECT_M80] += 5;
            scores[DIALECT_DRI8080] += 5;
        }
    }

    /* 2. Directive / Mnemonic Analysis */
    if (parts->has_mnemonic) {
        const char *m = parts->mnemonic;

        /* Storage Directives */
        if (strcmp(m, "DB") == 0 || strcmp(m, "DW") == 0 ||
            strcmp(m, "DS") == 0) {
            scores[DIALECT_M80] += 10;
            scores[DIALECT_DRI8080] += 10;
            scores[DIALECT_SJASMPLUS] += 5;
        } else if (strcmp(m, "DEFB") == 0 || strcmp(m, "DEFW") == 0 ||
                   strcmp(m, "DEFS") == 0) {
            scores[DIALECT_Z88DK] += 10;
            scores[DIALECT_SJASMPLUS] += 5;
        } else if (strcmp(m, "BYTE") == 0 || strcmp(m, "WORD") == 0 ||
                   strcmp(m, "TEXT") == 0) {
            scores[DIALECT_SJASMPLUS] += 10;
        } else if (strcmp(m, "DEFC") == 0) {
            scores[DIALECT_Z88DK] += 10;
        } else if (strcmp(m, "=") == 0) {
            scores[DIALECT_SJASMPLUS] += 10;
        } else if (strcmp(m, "CSEG") == 0 || strcmp(m, "DSEG") == 0 ||
                   strcmp(m, "ASEG") == 0) {
            scores[DIALECT_M80] += 10;
            scores[DIALECT_DRI8080] += 10;
        } else if (strcmp(m, "SECTION") == 0) {
            scores[DIALECT_Z88DK] += 10;
            scores[DIALECT_SJASMPLUS] += 5;
        }

        /* Distinctive Intel 8080 Mnemonics */
        if (strcmp(m, "MOV") == 0 || strcmp(m, "MVI") == 0 ||
            strcmp(m, "LXI") == 0 || strcmp(m, "LDA") == 0 ||
            strcmp(m, "STA") == 0 || strcmp(m, "LHLD") == 0 ||
            strcmp(m, "SHLD") == 0 || strcmp(m, "XCHG") == 0 ||
            strcmp(m, "INX") == 0 || strcmp(m, "DCX") == 0 ||
            strcmp(m, "DAD") == 0 || strcmp(m, "INR") == 0 ||
            strcmp(m, "DCR") == 0 || strcmp(m, "JMP") == 0 ||
            strcmp(m, "JNZ") == 0 || strcmp(m, "JZ") == 0 ||
            strcmp(m, "JNC") == 0 || strcmp(m, "JC") == 0) {
            scores[DIALECT_DRI8080] += 15;
            scores[DIALECT_M80] -= 20;
            scores[DIALECT_Z88DK] -= 20;
            scores[DIALECT_SJASMPLUS] -= 20;
        }

        /* Distinctive Zilog Z80 Mnemonics */
        if (strcmp(m, "LD") == 0 || strcmp(m, "JR") == 0 ||
            strcmp(m, "DJNZ") == 0 || strcmp(m, "EXX") == 0 ||
            strcmp(m, "LDIR") == 0 || strcmp(m, "LDDR") == 0 ||
            strcmp(m, "CPIR") == 0 || strcmp(m, "CPDR") == 0 ||
            strcmp(m, "BIT") == 0 || strcmp(m, "RES") == 0 ||
            strcmp(m, "SET") == 0 || strcmp(m, "SLA") == 0 ||
            strcmp(m, "SRA") == 0 || strcmp(m, "SRL") == 0 ||
            strcmp(m, "NEG") == 0) {
            scores[DIALECT_M80] += 5;
            scores[DIALECT_Z88DK] += 5;
            scores[DIALECT_SJASMPLUS] += 5;
            scores[DIALECT_DRI8080] -= 20;
        }
    }

    /* 3. Operand Radix Analysis */
    if (parts->has_operands) {
        scan_operands_radix(parts->operands, scores);
    }
}

void asm_score_tokens(const char *line, int32_t *scores)
{
    asm_line_parts_t parts;
    asm_parse_line(line, &parts);
    asm_scan_line_scores(&parts, scores);
}

void asm_detect_calc_dominant(asm_detection_result_t *res)
{
    int i;
    int32_t max_score = 0;
    int32_t sum_positive = 0;
    uint8_t dominant = DIALECT_NEUTRAL;

    if (!res) return;

    for (i = 1; i < DIALECT_COUNT; i++) {
        if (res->scores[i] > 0) {
            sum_positive += res->scores[i];
            if (res->scores[i] > max_score) {
                max_score = res->scores[i];
                dominant = (uint8_t)i;
            }
        }
    }

    if (max_score <= 0 || sum_positive <= 0) {
        res->dominant_dialect = DIALECT_NEUTRAL;
        res->confidence_pct = 0;
    } else {
        res->dominant_dialect = dominant;
        res->confidence_pct = (uint8_t)((max_score * 100) / sum_positive);
        if (res->confidence_pct > 100) res->confidence_pct = 100;
    }
}
