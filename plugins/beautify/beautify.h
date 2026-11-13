/*==============================================================================
 * BEAUTIFY.H: Shared Object Z80 Assembly Beautifier Subsystem Header
 *
 * Purpose:
 *   Declarations for the native Linux shared object (.so) BEAUTIFY plugin:
 *   column constants and the assembly line parser / column aligner.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#ifndef SE_PLUGIN_BEAUTIFY_H
#define SE_PLUGIN_BEAUTIFY_H

#include <stdint.h>
#include <stddef.h>
#include "se_plugin_abi.h"

/* Standard Assembly Column Alignment Positions */
#define BF_COL_LABEL_POS    0   /* Column 0: Labels */
#define BF_COL_OPCODE_POS   8   /* Column 8: Instructions & Directives */
#define BF_COL_OPERAND_POS  16  /* Column 16: Operands */
#define BF_COL_COMMENT_POS  32  /* Column 32: Trailing comments */

void bf_parse_asm_line(const char *src,
                       char *label, size_t label_max,
                       char *mnemonic, size_t mnem_max,
                       char *operands, size_t op_max,
                       char *comment, size_t comm_max);

void bf_align_columns(char *dest, size_t max_len,
                      const char *label,
                      const char *mnemonic,
                      const char *operands,
                      const char *comment);

#endif /* SE_PLUGIN_BEAUTIFY_H */
