/*==============================================================================
 * ASM_PARSER.C: BEAUTIFY Plugin - Assembly Tokenizer & Column Aligner
 *
 * Purpose:
 *   Tokenizes Z80 assembly source lines into label, mnemonic, operands and
 *   comment fields, then rebuilds each line with standard column alignment
 *   (labels col 0, opcodes col 8, operands col 16, comments col 32).
 *   Behavior is preserved from the former built-in src/core/beautify.c.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <string.h>
#include <ctype.h>
#include "beautify.h"

void bf_parse_asm_line(const char *src,
                       char *label, size_t label_max,
                       char *mnemonic, size_t mnem_max,
                       char *operands, size_t op_max,
                       char *comment, size_t comm_max)
{
    const char *p = src;

    if (label && label_max > 0) label[0] = '\0';
    if (mnemonic && mnem_max > 0) mnemonic[0] = '\0';
    if (operands && op_max > 0) operands[0] = '\0';
    if (comment && comm_max > 0) comment[0] = '\0';

    if (!src) return;

    /* Check for leading whole-line comment */
    while (*p == ' ' || *p == '\t') p++;
    if (*p == ';') {
        if (comment) {
            strncpy(comment, p, comm_max - 1);
            comment[comm_max - 1] = '\0';
        }
        return;
    }

    p = src;
    /* 1. Parse Label (if starting at column 0 and not whitespace) */
    if (*p != ' ' && *p != '\t' && *p != ';' && *p != '\0') {
        size_t idx = 0;
        while (*p && *p != ' ' && *p != '\t' && *p != ';') {
            if (label && idx + 1 < label_max) {
                label[idx++] = *p;
            }
            if (*p == ':') {
                p++;
                break;
            }
            p++;
        }
        if (label && idx < label_max) label[idx] = '\0';
    }

    /* 2. Skip whitespace to Mnemonic */
    while (*p == ' ' || *p == '\t') p++;

    /* Check for comment before mnemonic */
    if (*p == ';') {
        if (comment) {
            strncpy(comment, p, comm_max - 1);
            comment[comm_max - 1] = '\0';
        }
        return;
    }

    /* Parse Mnemonic */
    if (*p) {
        size_t idx = 0;
        while (*p && *p != ' ' && *p != '\t' && *p != ';') {
            if (mnemonic && idx + 1 < mnem_max) {
                mnemonic[idx++] = (char)toupper((unsigned char)*p);
            }
            p++;
        }
        if (mnemonic && idx < mnem_max) mnemonic[idx] = '\0';
    }

    /* 3. Skip whitespace to Operands */
    while (*p == ' ' || *p == '\t') p++;

    /* Parse Operands */
    if (*p && *p != ';') {
        size_t idx = 0;
        while (*p && *p != ';') {
            if (operands && idx + 1 < op_max) {
                operands[idx++] = *p;
            }
            p++;
        }
        /* Trim trailing spaces from operands */
        while (idx > 0 && (operands[idx - 1] == ' ' ||
                           operands[idx - 1] == '\t')) {
            idx--;
        }
        if (operands && idx < op_max) operands[idx] = '\0';
    }

    /* 4. Parse Comment */
    while (*p == ' ' || *p == '\t') p++;
    if (*p == ';') {
        if (comment) {
            strncpy(comment, p, comm_max - 1);
            comment[comm_max - 1] = '\0';
        }
    }
}

void bf_align_columns(char *dest, size_t max_len,
                      const char *label,
                      const char *mnemonic,
                      const char *operands,
                      const char *comment)
{
    size_t col = 0;
    dest[0] = '\0';

    /* If it's a standalone comment, output as-is */
    if ((!label || !*label) && (!mnemonic || !*mnemonic) &&
        (!operands || !*operands) && comment && *comment) {
        strncpy(dest, comment, max_len - 1);
        dest[max_len - 1] = '\0';
        return;
    }

    /* Output Label */
    if (label && *label) {
        size_t l_len = strlen(label);
        if (l_len < max_len) {
            strcat(dest, label);
            col += l_len;
        }
    }

    /* Pad to Opcode column */
    if (mnemonic && *mnemonic) {
        while (col < BF_COL_OPCODE_POS && col + 1 < max_len) {
            dest[col++] = '\t';
            dest[col] = '\0';
            break;
        }
        strcat(dest, mnemonic);
        col = strlen(dest);
    }

    /* Pad to Operands column */
    if (operands && *operands) {
        while (col < BF_COL_OPERAND_POS && col + 1 < max_len) {
            dest[col++] = '\t';
            dest[col] = '\0';
            break;
        }
        strcat(dest, operands);
        col = strlen(dest);
    }

    /* Pad to Comment column */
    if (comment && *comment) {
        if (col > 0) {
            dest[col++] = '\t';
            dest[col] = '\0';
        }
        strncat(dest, comment, max_len - col - 1);
    }
}

