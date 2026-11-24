/*==============================================================================
 * DIALECT_CONV.C: Z80 Assembler Dialect Converter - Line Conversion Engine
 *
 * Purpose:
 *   Converts an assembly source line from a source dialect into a target
 *   dialect (e.g. z88dk to M80 or M80 to z88dk). Translates storage directives,
 *   equates, radix formats, and local labels while preserving string literals
 *   and trailing comments.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <stdio.h>
#include <string.h>
#include <ctype.h>
#include "asmconv.h"

/* Helper to check if char is valid hex digit */
static int is_hex_char_conv(char c)
{
    return (c >= '0' && c <= '9') ||
           (c >= 'A' && c <= 'F') ||
           (c >= 'a' && c <= 'f');
}

/* Convert 0xABCD, $ABCD, or #ABCD to 0ABCDH / 12H */
static void conv_hex_to_h(const char *in, char *out, size_t max_len)
{
    const char *p = in;
    size_t out_idx = 0;

    if (!in || !out || max_len < 4) return;

    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
        p += 2;
    } else if (*p == '$' || *p == '#') {
        p++;
    }

    if (toupper((unsigned char)*p) >= 'A' &&
        toupper((unsigned char)*p) <= 'F') {
        if (out_idx + 1 < max_len) out[out_idx++] = '0';
    }

    while (is_hex_char_conv(*p) && out_idx + 2 < max_len) {
        out[out_idx++] = (char)toupper((unsigned char)*p++);
    }
    if (out_idx + 1 < max_len) out[out_idx++] = 'H';
    out[out_idx] = '\0';
}

/* Convert 0ABCDH or 12H to 0xABCD */
static void conv_hex_to_0x(const char *in, char *out, size_t max_len)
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
    while (is_hex_char_conv(*p)) {
        p++;
        hex_len++;
    }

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
static void conv_bin_to_b(const char *in, char *out, size_t max_len)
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
static void conv_bin_to_0b(const char *in, char *out, size_t max_len)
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

/* Translate operands from source dialect radix to target dialect radix */
static void conv_translate_operands(const char *src_ops, char *dst_ops,
                                    size_t max_len, uint8_t dst_dialect)
{
    const char *p = src_ops;
    size_t d_idx = 0;
    char q = 0;

    if (!src_ops || !dst_ops || max_len < 2) return;
    dst_ops[0] = '\0';

    while (*p && d_idx + 1 < max_len) {
        if (q != 0) {
            if (*p == q) q = 0;
            dst_ops[d_idx++] = *p++;
            continue;
        }
        if (*p == '"' || *p == '\'') {
            q = *p;
            dst_ops[d_idx++] = *p++;
            continue;
        }

        if (dst_dialect == DIALECT_M80 || dst_dialect == DIALECT_DRI8080) {
            /* Prefix 0x, $, # to trailing H */
            if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X') &&
                is_hex_char_conv(p[2])) {
                char temp[32], tok[32];
                size_t ti = 0;
                while ((p[ti] == '0' || p[ti] == 'x' || p[ti] == 'X' ||
                        is_hex_char_conv(p[ti])) && ti + 1 < sizeof(temp)) {
                    temp[ti] = p[ti];
                    ti++;
                }
                temp[ti] = '\0';
                conv_hex_to_h(temp, tok, sizeof(tok));
                p += ti;
                for (ti = 0; tok[ti] && d_idx + 1 < max_len; ti++) {
                    dst_ops[d_idx++] = tok[ti];
                }
                continue;
            }
            if ((*p == '$' || *p == '#') && is_hex_char_conv(p[1])) {
                char temp[32], tok[32];
                size_t ti = 0;
                while ((*p == '$' || *p == '#' || is_hex_char_conv(*p)) &&
                       ti + 1 < sizeof(temp)) {
                    temp[ti++] = *p++;
                }
                temp[ti] = '\0';
                conv_hex_to_h(temp, tok, sizeof(tok));
                for (ti = 0; tok[ti] && d_idx + 1 < max_len; ti++) {
                    dst_ops[d_idx++] = tok[ti];
                }
                continue;
            }
            /* Prefix 0b, % to trailing B */
            if (p[0] == '0' && (p[1] == 'b' || p[1] == 'B') &&
                (p[2] == '0' || p[2] == '1')) {
                char temp[32], tok[32];
                size_t ti = 0;
                while ((p[ti] == '0' || p[ti] == 'b' || p[ti] == 'B' ||
                        p[ti] == '0' || p[ti] == '1') &&
                       ti + 1 < sizeof(temp)) {
                    temp[ti] = p[ti];
                    ti++;
                }
                temp[ti] = '\0';
                conv_bin_to_b(temp, tok, sizeof(tok));
                p += ti;
                for (ti = 0; tok[ti] && d_idx + 1 < max_len; ti++) {
                    dst_ops[d_idx++] = tok[ti];
                }
                continue;
            }
            if (*p == '%' && (p[1] == '0' || p[1] == '1')) {
                char temp[32], tok[32];
                size_t ti = 0;
                while ((*p == '%' || *p == '0' || *p == '1') &&
                       ti + 1 < sizeof(temp)) {
                    temp[ti++] = *p++;
                }
                temp[ti] = '\0';
                conv_bin_to_b(temp, tok, sizeof(tok));
                for (ti = 0; tok[ti] && d_idx + 1 < max_len; ti++) {
                    dst_ops[d_idx++] = tok[ti];
                }
                continue;
            }
        } else if (dst_dialect == DIALECT_Z88DK ||
                   dst_dialect == DIALECT_SJASMPLUS) {
            /* Trailing H to prefix 0x */
            if (isdigit((unsigned char)*p)) {
                const char *start = p;
                int all_bin = 1;
                while (is_hex_char_conv(*p)) {
                    if (*p != '0' && *p != '1') all_bin = 0;
                    p++;
                }
                if ((*p == 'H' || *p == 'h') &&
                    !isalnum((unsigned char)p[1])) {
                    char temp[32], tok[32];
                    size_t ti = 0;
                    const char *tp = start;
                    while (tp <= p && ti + 1 < sizeof(temp)) {
                        temp[ti++] = *tp++;
                    }
                    temp[ti] = '\0';
                    conv_hex_to_0x(temp, tok, sizeof(tok));
                    p++; /* skip 'H' */
                    for (ti = 0; tok[ti] && d_idx + 1 < max_len; ti++) {
                        dst_ops[d_idx++] = tok[ti];
                    }
                    continue;
                }
                if (all_bin && (p - start > 0) &&
                    (*p == 'B' || *p == 'b') &&
                    !isalnum((unsigned char)p[1])) {
                    char temp[32], tok[32];
                    size_t ti = 0;
                    const char *tp = start;
                    while (tp <= p && ti + 1 < sizeof(temp)) {
                        temp[ti++] = *tp++;
                    }
                    temp[ti] = '\0';
                    conv_bin_to_0b(temp, tok, sizeof(tok));
                    p++; /* skip 'B' */
                    for (ti = 0; tok[ti] && d_idx + 1 < max_len; ti++) {
                        dst_ops[d_idx++] = tok[ti];
                    }
                    continue;
                }
                p = start;
            }
        }

        dst_ops[d_idx++] = *p++;
    }
    dst_ops[d_idx] = '\0';
}

void asm_convert_line(const char *src, char *dst, size_t dst_max,
                      uint8_t src_dialect, uint8_t dst_dialect)
{
    asm_line_parts_t parts;
    char new_label[48];
    const char *new_mnem = NULL;
    char new_ops[ASM_LINE_MAX];
    size_t idx = 0;

    (void)src_dialect;

    if (!src || !dst || dst_max < 2) return;
    dst[0] = '\0';
    new_ops[0] = '\0';

    asm_parse_line(src, &parts);

    /* Comment-only line: preserve exactly */
    if (!parts.has_label && !parts.has_mnemonic && !parts.has_operands) {
        strncpy(dst, src, dst_max - 1);
        dst[dst_max - 1] = '\0';
        return;
    }

    /* 1. Label Translation */
    new_label[0] = '\0';
    if (parts.has_label) {
        strncpy(new_label, parts.label, sizeof(new_label) - 1);
        new_label[sizeof(new_label) - 1] = '\0';

        if (dst_dialect == DIALECT_M80 && new_label[0] == '.') {
            new_label[0] = '?';
        } else if (dst_dialect == DIALECT_Z88DK && new_label[0] == '?') {
            new_label[0] = '.';
        }
    }

    /* 2. Directive Translation */
    if (parts.has_mnemonic) {
        new_mnem = parts.mnemonic;

        if (dst_dialect == DIALECT_M80 || dst_dialect == DIALECT_DRI8080) {
            if (strcasecmp(parts.mnemonic, "SECTION") == 0) {
                if (parts.has_operands &&
                    (strncasecmp(parts.operands, "data", 4) == 0 ||
                     strncasecmp(parts.operands, "bss", 3) == 0)) {
                    new_mnem = "DSEG";
                } else {
                    new_mnem = "CSEG";
                }
                parts.has_operands = 0;
            } else if (strcmp(parts.mnemonic, "DEFB") == 0 ||
                strcmp(parts.mnemonic, "BYTE") == 0) {
                new_mnem = "DB";
            } else if (strcmp(parts.mnemonic, "DEFW") == 0 ||
                       strcmp(parts.mnemonic, "WORD") == 0) {
                new_mnem = "DW";
            } else if (strcmp(parts.mnemonic, "DEFS") == 0) {
                new_mnem = "DS";
            } else if (strcmp(parts.mnemonic, "DEFC") == 0 ||
                       strcmp(parts.mnemonic, "=") == 0) {
                new_mnem = "EQU";
            }
            if (strcmp(new_mnem, "EQU") == 0) {
                size_t l = strlen(new_label);
                if (l > 0 && new_label[l - 1] == ':') {
                    new_label[l - 1] = '\0';
                }
            }
        } else if (dst_dialect == DIALECT_Z88DK) {
            if (strcasecmp(parts.mnemonic, "CSEG") == 0) {
                new_mnem = "SECTION";
                snprintf(new_ops, sizeof(new_ops), "code");
            } else if (strcasecmp(parts.mnemonic, "DSEG") == 0) {
                new_mnem = "SECTION";
                snprintf(new_ops, sizeof(new_ops), "data");
            } else if (strcmp(parts.mnemonic, "DB") == 0 ||
                strcmp(parts.mnemonic, "BYTE") == 0) {
                new_mnem = "DEFB";
            } else if (strcmp(parts.mnemonic, "DW") == 0 ||
                       strcmp(parts.mnemonic, "WORD") == 0) {
                new_mnem = "DEFW";
            } else if (strcmp(parts.mnemonic, "DS") == 0) {
                new_mnem = "DEFS";
            } else if (strcmp(parts.mnemonic, "=") == 0) {
                new_mnem = "EQU";
            }
        } else if (dst_dialect == DIALECT_SJASMPLUS) {
            if (strcasecmp(parts.mnemonic, "CSEG") == 0) {
                new_mnem = "SECTION";
                snprintf(new_ops, sizeof(new_ops), "code");
            } else if (strcasecmp(parts.mnemonic, "DSEG") == 0) {
                new_mnem = "SECTION";
                snprintf(new_ops, sizeof(new_ops), "data");
            } else if (strcmp(parts.mnemonic, "DEFB") == 0 ||
                strcmp(parts.mnemonic, "BYTE") == 0) {
                new_mnem = "DB";
            } else if (strcmp(parts.mnemonic, "DEFW") == 0 ||
                       strcmp(parts.mnemonic, "WORD") == 0) {
                new_mnem = "DW";
            } else if (strcmp(parts.mnemonic, "DEFS") == 0) {
                new_mnem = "DS";
            } else if (strcmp(parts.mnemonic, "DEFC") == 0) {
                new_mnem = "EQU";
            }
        }
    }

    /* 3. Operands Translation */
    if (new_ops[0] == '\0' && parts.has_operands) {
        conv_translate_operands(parts.operands, new_ops, sizeof(new_ops),
                                dst_dialect);
    }

    /* 4. Construct Destination Line with standard columns */
    if (new_label[0] != '\0') {
        size_t l = strlen(new_label);
        if (idx + l < dst_max) {
            memcpy(dst + idx, new_label, l);
            idx += l;
        }
    }

    if (new_mnem && new_mnem[0] != '\0') {
        if (idx < 8) {
            while (idx < 8 && idx + 1 < dst_max) dst[idx++] = ' ';
        } else if (idx + 1 < dst_max) {
            dst[idx++] = ' ';
        }
        size_t l = strlen(new_mnem);
        if (idx + l < dst_max) {
            memcpy(dst + idx, new_mnem, l);
            idx += l;
        }
    }

    if (new_ops[0] != '\0') {
        if (idx < 16) {
            while (idx < 16 && idx + 1 < dst_max) dst[idx++] = ' ';
        } else if (idx + 1 < dst_max) {
            dst[idx++] = ' ';
        }
        size_t l = strlen(new_ops);
        if (idx + l < dst_max) {
            memcpy(dst + idx, new_ops, l);
            idx += l;
        }
    }

    if (parts.has_comment) {
        if (idx < 32) {
            while (idx < 32 && idx + 1 < dst_max) dst[idx++] = ' ';
        } else if (idx + 1 < dst_max) {
            dst[idx++] = ' ';
        }
        size_t l = strlen(parts.comment);
        if (idx + l < dst_max) {
            memcpy(dst + idx, parts.comment, l);
            idx += l;
        }
    }

    dst[idx] = '\0';
}
