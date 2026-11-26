/*==============================================================================
 * ANOMALY_CHECKER.C: Z80 Assembler Dialect Converter - Anomaly Detector
 *
 * Purpose:
 *   Validates assembly lines against the detected dominant dialect.
 *   Identifies mixed-dialect inconsistencies (conflicting directives,
 *   incompatible radixes, alien mnemonics, and mismatched local labels)
 *   and constructs proposed fix lines.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <stdio.h>
#include <string.h>
#include <ctype.h>
#include "asmconv.h"

/* Helper to check if char is valid hex digit */
static int is_hex_digit(char c)
{
    return (c >= '0' && c <= '9') ||
           (c >= 'A' && c <= 'F') ||
           (c >= 'a' && c <= 'f');
}

/* Safe string copy helper */
static void safe_copy_token(char *dst, const char *src, size_t max_len)
{
    size_t i = 0;
    if (!dst || max_len == 0) return;
    if (src) {
        while (src[i] && i + 1 < max_len) {
            dst[i] = src[i];
            i++;
        }
    }
    dst[i] = '\0';
}

/* Convert 0xABCD, $ABCD, or #ABCD to 0ABCDH / 12H */
static void hex_to_trailing_h(const char *in, char *out, size_t max_len)
{
    const char *p = in;
    size_t out_idx = 0;

    if (!in || !out || max_len < 4) return;

    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
        p += 2;
    } else if (*p == '$' || *p == '#') {
        p++;
    }

    /* If first hex char is letter A-F, prepend '0' for M80/DRI */
    if (toupper((unsigned char)*p) >= 'A' &&
        toupper((unsigned char)*p) <= 'F') {
        if (out_idx + 1 < max_len) out[out_idx++] = '0';
    }

    while (is_hex_digit(*p) && out_idx + 2 < max_len) {
        out[out_idx++] = (char)toupper((unsigned char)*p++);
    }
    if (out_idx + 1 < max_len) out[out_idx++] = 'H';
    out[out_idx] = '\0';
}

/* Convert 0ABCDH or 12H to 0xABCD */
static void hex_to_prefix_0x(const char *in, char *out, size_t max_len)
{
    const char *p = in;
    size_t out_idx = 0;
    size_t hex_len = 0;
    const char *hex_start;

    if (!in || !out || max_len < 5) return;

    if (out_idx + 2 < max_len) {
        out[out_idx++] = '0';
        out[out_idx++] = 'x';
    }

    hex_start = p;
    while (is_hex_digit(*p)) {
        p++;
        hex_len++;
    }

    /* Strip leading '0' if followed by letter A-F e.g. 0ABCDH -> ABCD */
    if (hex_len > 1 && *hex_start == '0' &&
        toupper((unsigned char)hex_start[1]) >= 'A' &&
        toupper((unsigned char)hex_start[1]) <= 'F') {
        hex_start++;
        hex_len--;
    }

    while (hex_len > 0 && out_idx + 1 < max_len) {
        out[out_idx++] = (char)toupper((unsigned char)*hex_start++);
        hex_len--;
    }
    out[out_idx] = '\0';
}

/* Convert 0b1010 or %1010 to 1010B */
static void bin_to_trailing_b(const char *in, char *out, size_t max_len)
{
    const char *p = in;
    size_t out_idx = 0;

    if (!in || !out || max_len < 4) return;

    if (p[0] == '0' && (p[1] == 'b' || p[1] == 'B')) {
        p += 2;
    } else if (*p == '%') {
        p++;
    }

    while ((*p == '0' || *p == '1') && out_idx + 2 < max_len) {
        out[out_idx++] = *p++;
    }
    if (out_idx + 1 < max_len) out[out_idx++] = 'B';
    out[out_idx] = '\0';
}

/* Convert 1010B to 0b1010 */
static void bin_to_prefix_0b(const char *in, char *out, size_t max_len)
{
    const char *p = in;
    size_t out_idx = 0;

    if (!in || !out || max_len < 5) return;

    if (out_idx + 2 < max_len) {
        out[out_idx++] = '0';
        out[out_idx++] = 'b';
    }

    while ((*p == '0' || *p == '1') && out_idx + 1 < max_len) {
        out[out_idx++] = *p++;
    }
    out[out_idx] = '\0';
}

/* Rebuild line with replaced token */
static void build_fixed_line(const asm_line_parts_t *parts,
                             const char *new_mnem,
                             const char *new_ops,
                             char *out, size_t max_len)
{
    size_t idx = 0;
    const char *mnem = new_mnem ? new_mnem : parts->mnemonic;
    const char *ops = new_ops ? new_ops : parts->operands;

    if (!parts || !out || max_len < 2) return;
    out[0] = '\0';

    if (parts->has_label) {
        size_t l = strlen(parts->label);
        if (idx + l < max_len) {
            memcpy(out + idx, parts->label, l);
            idx += l;
        }
    }

    if (parts->has_mnemonic || mnem[0] != '\0') {
        if (idx < 8) {
            while (idx < 8 && idx + 1 < max_len) out[idx++] = ' ';
        } else if (idx + 1 < max_len) {
            out[idx++] = ' ';
        }
        size_t l = strlen(mnem);
        if (idx + l < max_len) {
            memcpy(out + idx, mnem, l);
            idx += l;
        }
    }

    int use_ops = new_ops ? (new_ops[0] != '\0') : parts->has_operands;
    if (use_ops && ops && ops[0] != '\0') {
        if (idx < 16) {
            while (idx < 16 && idx + 1 < max_len) out[idx++] = ' ';
        } else if (idx + 1 < max_len) {
            out[idx++] = ' ';
        }
        size_t l = strlen(ops);
        if (idx + l < max_len) {
            memcpy(out + idx, ops, l);
            idx += l;
        }
    }

    if (parts->has_comment) {
        if (idx < 32) {
            while (idx < 32 && idx + 1 < max_len) out[idx++] = ' ';
        } else if (idx + 1 < max_len) {
            out[idx++] = ' ';
        }
        size_t l = strlen(parts->comment);
        if (idx + l < max_len) {
            memcpy(out + idx, parts->comment, l);
            idx += l;
        }
    }

    out[idx] = '\0';
}

/* Check line for anomalies against dominant dialect */
void asm_check_line_anomalies(uint16_t row, const asm_line_parts_t *parts,
                             uint8_t dominant, asm_detection_result_t *res)
{
    asm_anomaly_t *anom;
    const char *line_fixed_m = NULL;
    char converted_ops[ASM_LINE_MAX];

    if (!parts || !res) return;
    if (dominant == DIALECT_NEUTRAL || dominant == DIALECT_UNKNOWN) return;

    /* 1. Directive Anomalies */
    if (parts->has_mnemonic) {
        const char *m = parts->mnemonic;

        if (dominant == DIALECT_M80 || dominant == DIALECT_DRI8080) {
            const char *fixed_m = NULL;
            const char *fixed_ops = NULL;
            uint8_t tok = TOK_NONE;

            if (strcmp(m, "DEFB") == 0) {
                fixed_m = "DB"; tok = TOK_DIR_DEFB;
            } else if (strcmp(m, "DEFW") == 0) {
                fixed_m = "DW"; tok = TOK_DIR_DEFW;
            } else if (strcmp(m, "DEFS") == 0) {
                fixed_m = "DS"; tok = TOK_DIR_DEFS;
            } else if (strcmp(m, "BYTE") == 0) {
                fixed_m = "DB"; tok = TOK_DIR_BYTE;
            } else if (strcmp(m, "WORD") == 0) {
                fixed_m = "DW"; tok = TOK_DIR_WORD;
            } else if (strcasecmp(m, "SECTION") == 0) {
                if (parts->has_operands &&
                    (strncasecmp(parts->operands, "data", 4) == 0 ||
                     strncasecmp(parts->operands, "bss", 3) == 0)) {
                    fixed_m = "DSEG";
                } else {
                    fixed_m = "CSEG";
                }
                fixed_ops = "";
                tok = TOK_DIR_SECTION;
            }

            if (fixed_m != NULL && res->anomaly_count < MAX_ANOMALIES) {
                anom = &res->anomalies[res->anomaly_count++];
                anom->row = row;
                anom->col = parts->mnem_col;
                anom->anomaly_type = ANOMALY_DIRECTIVE;
                anom->found_token = tok;
                anom->expected_fam = dominant;
                line_fixed_m = fixed_m;
                safe_copy_token(anom->token_str, m, sizeof(anom->token_str));
                build_fixed_line(parts, fixed_m, fixed_ops, anom->proposed_fix,
                                 sizeof(anom->proposed_fix));
            }
        } else if (dominant == DIALECT_Z88DK) {
            const char *fixed_m = NULL;
            const char *fixed_ops = NULL;
            uint8_t tok = TOK_NONE;

            if (strcmp(m, "DB") == 0) {
                fixed_m = "DEFB"; tok = TOK_DIR_DB;
            } else if (strcmp(m, "DW") == 0) {
                fixed_m = "DEFW"; tok = TOK_DIR_DW;
            } else if (strcmp(m, "DS") == 0) {
                fixed_m = "DEFS"; tok = TOK_DIR_DS;
            } else if (strcmp(m, "BYTE") == 0) {
                fixed_m = "DEFB"; tok = TOK_DIR_BYTE;
            } else if (strcmp(m, "WORD") == 0) {
                fixed_m = "DEFW"; tok = TOK_DIR_WORD;
            } else if (strcasecmp(m, "CSEG") == 0) {
                fixed_m = "SECTION"; fixed_ops = "code"; tok = TOK_DIR_CSEG;
            } else if (strcasecmp(m, "DSEG") == 0) {
                fixed_m = "SECTION"; fixed_ops = "data"; tok = TOK_DIR_DSEG;
            }

            if (fixed_m != NULL && res->anomaly_count < MAX_ANOMALIES) {
                anom = &res->anomalies[res->anomaly_count++];
                anom->row = row;
                anom->col = parts->mnem_col;
                anom->anomaly_type = ANOMALY_DIRECTIVE;
                anom->found_token = tok;
                anom->expected_fam = dominant;
                line_fixed_m = fixed_m;
                safe_copy_token(anom->token_str, m, sizeof(anom->token_str));
                build_fixed_line(parts, fixed_m, fixed_ops, anom->proposed_fix,
                                 sizeof(anom->proposed_fix));
            }
        } else if (dominant == DIALECT_SJASMPLUS) {
            const char *fixed_m = NULL;
            const char *fixed_ops = NULL;
            uint8_t tok = TOK_NONE;

            if (strcmp(m, "DEFB") == 0) {
                fixed_m = "DB"; tok = TOK_DIR_DEFB;
            } else if (strcmp(m, "DEFW") == 0) {
                fixed_m = "DW"; tok = TOK_DIR_DEFW;
            } else if (strcmp(m, "DEFS") == 0) {
                fixed_m = "DS"; tok = TOK_DIR_DEFS;
            } else if (strcmp(m, "BYTE") == 0) {
                fixed_m = "DB"; tok = TOK_DIR_BYTE;
            } else if (strcmp(m, "WORD") == 0) {
                fixed_m = "DW"; tok = TOK_DIR_WORD;
            } else if (strcasecmp(m, "CSEG") == 0) {
                fixed_m = "SECTION"; fixed_ops = "code"; tok = TOK_DIR_CSEG;
            } else if (strcasecmp(m, "DSEG") == 0) {
                fixed_m = "SECTION"; fixed_ops = "data"; tok = TOK_DIR_DSEG;
            }

            if (fixed_m != NULL && res->anomaly_count < MAX_ANOMALIES) {
                anom = &res->anomalies[res->anomaly_count++];
                anom->row = row;
                anom->col = parts->mnem_col;
                anom->anomaly_type = ANOMALY_DIRECTIVE;
                anom->found_token = tok;
                anom->expected_fam = dominant;
                line_fixed_m = fixed_m;
                safe_copy_token(anom->token_str, m, sizeof(anom->token_str));
                build_fixed_line(parts, fixed_m, fixed_ops, anom->proposed_fix,
                                 sizeof(anom->proposed_fix));
            }
        }
    }

    /* 2. Radix Anomalies in Operands */
    if (parts->has_operands) {
        const char *p = parts->operands;
        char q = 0;
        size_t c_idx = 0;
        int found_radix = 0;

        converted_ops[0] = '\0';

        while (*p && c_idx + 1 < sizeof(converted_ops)) {
            if (q != 0) {
                if (*p == q) q = 0;
                converted_ops[c_idx++] = *p++;
                continue;
            }
            if (*p == '"' || *p == '\'') {
                q = *p;
                converted_ops[c_idx++] = *p++;
                continue;
            }

            /* In M80 / DRI: 0xNN, $NN, #NN, 0bNN, %NN are anomalies */
            if (dominant == DIALECT_M80 || dominant == DIALECT_DRI8080) {
                if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X') &&
                    is_hex_digit(p[2])) {
                    char temp[32], fixed_tok[32];
                    size_t ti = 0;
                    while ((p[ti] == '0' || p[ti] == 'x' || p[ti] == 'X' ||
                            is_hex_digit(p[ti])) && ti + 1 < sizeof(temp)) {
                        temp[ti] = p[ti];
                        ti++;
                    }
                    temp[ti] = '\0';
                    hex_to_trailing_h(temp, fixed_tok, sizeof(fixed_tok));
                    if (!found_radix && res->anomaly_count < MAX_ANOMALIES) {
                        found_radix = 1;
                        anom = &res->anomalies[res->anomaly_count++];
                        anom->row = row;
                        anom->col = (uint8_t)(parts->op_col +
                                              (p - parts->operands));
                        anom->anomaly_type = ANOMALY_RADIX;
                        anom->found_token = TOK_RADIX_PREFIX_0X;
                        anom->expected_fam = dominant;
                        safe_copy_token(anom->token_str, temp,
                                        sizeof(anom->token_str));
                    }
                    p += ti;
                    for (ti = 0; fixed_tok[ti] &&
                                 c_idx + 1 < sizeof(converted_ops); ti++) {
                        converted_ops[c_idx++] = fixed_tok[ti];
                    }
                    continue;
                }
                if (p[0] == '0' && (p[1] == 'b' || p[1] == 'B') &&
                    (p[2] == '0' || p[2] == '1')) {
                    char temp[32], fixed_tok[32];
                    size_t ti = 0;
                    while ((p[ti] == '0' || p[ti] == 'b' || p[ti] == 'B' ||
                            p[ti] == '0' || p[ti] == '1') &&
                           ti + 1 < sizeof(temp)) {
                        temp[ti] = p[ti];
                        ti++;
                    }
                    temp[ti] = '\0';
                    bin_to_trailing_b(temp, fixed_tok, sizeof(fixed_tok));
                    if (!found_radix && res->anomaly_count < MAX_ANOMALIES) {
                        found_radix = 1;
                        anom = &res->anomalies[res->anomaly_count++];
                        anom->row = row;
                        anom->col = (uint8_t)(parts->op_col +
                                              (p - parts->operands));
                        anom->anomaly_type = ANOMALY_RADIX;
                        anom->found_token = TOK_RADIX_PREFIX_0B;
                        anom->expected_fam = dominant;
                        safe_copy_token(anom->token_str, temp,
                                        sizeof(anom->token_str));
                    }
                    p += ti;
                    for (ti = 0; fixed_tok[ti] &&
                                 c_idx + 1 < sizeof(converted_ops); ti++) {
                        converted_ops[c_idx++] = fixed_tok[ti];
                    }
                    continue;
                }
            } else if (dominant == DIALECT_Z88DK ||
                       dominant == DIALECT_SJASMPLUS) {
                /* In z88dk and sjasmplus: trailing H/B are anomalies */
                if (isdigit((unsigned char)*p)) {
                    const char *start = p;
                    int all_bin = 1;
                    while (is_hex_digit(*p)) {
                        if (*p != '0' && *p != '1') all_bin = 0;
                        p++;
                    }
                    if ((*p == 'H' || *p == 'h') &&
                        !isalnum((unsigned char)p[1])) {
                        char temp[32], fixed_tok[32];
                        size_t ti = 0;
                        const char *tp = start;
                        while (tp <= p && ti + 1 < sizeof(temp)) {
                            temp[ti++] = *tp++;
                        }
                        temp[ti] = '\0';
                        hex_to_prefix_0x(temp, fixed_tok, sizeof(fixed_tok));
                        if (!found_radix &&
                            res->anomaly_count < MAX_ANOMALIES) {
                            found_radix = 1;
                            anom = &res->anomalies[res->anomaly_count++];
                            anom->row = row;
                            anom->col = (uint8_t)(parts->op_col +
                                                  (start - parts->operands));
                            anom->anomaly_type = ANOMALY_RADIX;
                            anom->found_token = TOK_RADIX_TRAIL_H;
                            anom->expected_fam = dominant;
                            safe_copy_token(anom->token_str, temp,
                                            sizeof(anom->token_str));
                        }
                        p++; /* skip 'H' */
                        for (ti = 0; fixed_tok[ti] &&
                                     c_idx + 1 < sizeof(converted_ops); ti++) {
                            converted_ops[c_idx++] = fixed_tok[ti];
                        }
                        continue;
                    }
                    if (all_bin && (p - start > 0) &&
                        (*p == 'B' || *p == 'b') &&
                        !isalnum((unsigned char)p[1])) {
                        char temp[32], fixed_tok[32];
                        size_t ti = 0;
                        const char *tp = start;
                        while (tp <= p && ti + 1 < sizeof(temp)) {
                            temp[ti++] = *tp++;
                        }
                        temp[ti] = '\0';
                        bin_to_prefix_0b(temp, fixed_tok, sizeof(fixed_tok));
                        if (!found_radix &&
                            res->anomaly_count < MAX_ANOMALIES) {
                            found_radix = 1;
                            anom = &res->anomalies[res->anomaly_count++];
                            anom->row = row;
                            anom->col = (uint8_t)(parts->op_col +
                                                  (start - parts->operands));
                            anom->anomaly_type = ANOMALY_RADIX;
                            anom->found_token = TOK_RADIX_TRAIL_B;
                            anom->expected_fam = dominant;
                            safe_copy_token(anom->token_str, temp,
                                            sizeof(anom->token_str));
                        }
                        p++; /* skip 'B' */
                        for (ti = 0; fixed_tok[ti] &&
                                     c_idx + 1 < sizeof(converted_ops); ti++) {
                            converted_ops[c_idx++] = fixed_tok[ti];
                        }
                        continue;
                    }
                    /* Not trailing H or B: copy original characters */
                    p = start;
                }
            }

            converted_ops[c_idx++] = *p++;
        }
        converted_ops[c_idx] = '\0';

        if (found_radix && res->anomaly_count > 0) {
            anom = &res->anomalies[res->anomaly_count - 1];
            build_fixed_line(parts, line_fixed_m, converted_ops,
                             anom->proposed_fix, sizeof(anom->proposed_fix));
            /* Also update any prior directive anomaly on the same line */
            if (line_fixed_m != NULL && res->anomaly_count >= 2) {
                asm_anomaly_t *prev = &res->anomalies[res->anomaly_count - 2];
                if (prev->row == row &&
                    prev->anomaly_type == ANOMALY_DIRECTIVE) {
                    safe_copy_token(prev->proposed_fix, anom->proposed_fix,
                                    sizeof(prev->proposed_fix));
                }
            }
        }
    }
}
