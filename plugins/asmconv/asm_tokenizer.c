/*==============================================================================
 * ASM_TOKENIZER.C: Z80 Assembler Dialect Converter - Line Lexical Parser
 *
 * Purpose:
 *   Splits Z80 assembly source lines into label, mnemonic/directive, operands,
 *   and comment fields. Accurately preserves string literals ("...", '...')
 *   and treats embedded semicolons within strings as literal characters.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include <ctype.h>
#include "asmconv.h"

void asm_parse_line(const char *src, asm_line_parts_t *parts)
{
    const char *p;
    size_t idx;
    char quote_char = 0;

    if (!parts) return;
    memset(parts, 0, sizeof(asm_line_parts_t));
    if (!src) return;

    p = src;

    /* Check for leading whole-line comment */
    while (*p == ' ' || *p == '\t') p++;
    if (*p == ';') {
        parts->has_comment = 1;
        parts->comm_col = (uint8_t)(p - src);
        strncpy(parts->comment, p, sizeof(parts->comment) - 1);
        return;
    }
    if (*p == '\0' || *p == '\r' || *p == '\n') {
        return;
    }

    /* 1. Parse Label: non-whitespace at beginning of line */
    p = src;
    if (*p != ' ' && *p != '\t' && *p != ';') {
        parts->label_col = 0;
        idx = 0;
        while (*p && *p != ' ' && *p != '\t' && *p != ';') {
            if (idx + 1 < sizeof(parts->label)) {
                parts->label[idx++] = *p;
            }
            if (*p == ':') {
                p++;
                break;
            }
            p++;
        }
        parts->label[idx] = '\0';
        parts->has_label = (idx > 0) ? 1 : 0;
    }

    /* 2. Skip whitespace to Mnemonic / Directive */
    while (*p == ' ' || *p == '\t') p++;

    if (*p == ';') {
        parts->has_comment = 1;
        parts->comm_col = (uint8_t)(p - src);
        strncpy(parts->comment, p, sizeof(parts->comment) - 1);
        return;
    }

    if (*p != '\0' && *p != '\r' && *p != '\n') {
        parts->mnem_col = (uint8_t)(p - src);
        idx = 0;
        if (*p == '=') {
            parts->mnemonic[0] = '=';
            parts->mnemonic[1] = '\0';
            parts->has_mnemonic = 1;
            p++;
        } else {
            while (*p && *p != ' ' && *p != '\t' && *p != ';') {
                if (idx + 1 < sizeof(parts->mnemonic)) {
                    parts->mnemonic[idx++] = (char)toupper((unsigned char)*p);
                }
                p++;
            }
            parts->mnemonic[idx] = '\0';
            parts->has_mnemonic = (idx > 0) ? 1 : 0;
        }
    }

    /* 3. Skip whitespace to Operands */
    while (*p == ' ' || *p == '\t') p++;

    if (*p == ';') {
        parts->has_comment = 1;
        parts->comm_col = (uint8_t)(p - src);
        strncpy(parts->comment, p, sizeof(parts->comment) - 1);
        return;
    }

    /* 4. Parse Operands with string quote protection */
    if (*p != '\0' && *p != '\r' && *p != '\n') {
        parts->op_col = (uint8_t)(p - src);
        idx = 0;
        quote_char = 0;

        while (*p && *p != '\r' && *p != '\n') {
            if (quote_char != 0) {
                if (*p == quote_char) {
                    quote_char = 0;
                }
            } else {
                if (*p == '"' || *p == '\'') {
                    quote_char = *p;
                } else if (*p == ';') {
                    /* Comment start */
                    break;
                }
            }

            if (idx + 1 < sizeof(parts->operands)) {
                parts->operands[idx++] = *p;
            }
            p++;
        }

        /* Trim trailing whitespace from operands */
        while (idx > 0 && (parts->operands[idx - 1] == ' ' ||
                           parts->operands[idx - 1] == '\t')) {
            idx--;
        }
        parts->operands[idx] = '\0';
        parts->has_operands = (idx > 0) ? 1 : 0;
    }

    /* 5. Trailing Comment */
    while (*p == ' ' || *p == '\t') p++;
    if (*p == ';') {
        parts->has_comment = 1;
        parts->comm_col = (uint8_t)(p - src);
        strncpy(parts->comment, p, sizeof(parts->comment) - 1);
    }
}
