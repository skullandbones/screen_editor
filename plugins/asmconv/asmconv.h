/*==============================================================================
 * ASMCONV.H: Z80 Assembler Dialect Converter Plugin - Core Definitions
 *
 * Purpose:
 *   Data types, dialect constants, anomaly records, and function prototypes
 *   for the SE.COM Assembler Dialect Converter subsystem (ASMCONV.PRL and
 *   asmconv.so).
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#ifndef SE_PLUGIN_ASMCONV_H
#define SE_PLUGIN_ASMCONV_H

#include <stdint.h>
#include <stddef.h>
#include "se_plugin_abi.h"

/* Supported Dialect Identifiers */
#define DIALECT_UNKNOWN     0
#define DIALECT_M80         1   /* Microsoft M80 / SLR (Z80) */
#define DIALECT_Z88DK       2   /* z88dk-z80asm */
#define DIALECT_SJASMPLUS   3   /* sjasmplus / Pasmo (ZX Next) */
#define DIALECT_DRI8080     4   /* DRI MAC / RMAC (Intel 8080) */
#define DIALECT_NEUTRAL     5   /* Generic Zilog Z80 (Neutral) */
#define DIALECT_COUNT       6

/* Anomaly Types */
#define ANOMALY_NONE        0
#define ANOMALY_DIRECTIVE   1   /* e.g., DEFB in M80, BYTE in z88dk */
#define ANOMALY_RADIX       2   /* e.g., 0xNN in M80, NNH in z88dk */
#define ANOMALY_MNEMONIC    3   /* e.g., Intel MOV in Z80, LD in 8080 */
#define ANOMALY_LABEL       4   /* e.g., .local in M80, ?local in z88dk */

/* Token Identifiers */
#define TOK_NONE            0
#define TOK_DIR_DB          1   /* DB */
#define TOK_DIR_DW          2   /* DW */
#define TOK_DIR_DS          3   /* DS */
#define TOK_DIR_DEFB        4   /* DEFB */
#define TOK_DIR_DEFW        5   /* DEFW */
#define TOK_DIR_DEFS        6   /* DEFS */
#define TOK_DIR_DEFC        7   /* DEFC */
#define TOK_DIR_BYTE        8   /* BYTE */
#define TOK_DIR_WORD        9   /* WORD */
#define TOK_DIR_TEXT        10  /* TEXT */
#define TOK_DIR_EQU         11  /* EQU */
#define TOK_DIR_ASSIGN      12  /* = in col >= 8 */
#define TOK_RADIX_TRAIL_H   13  /* 0NNH / 12H */
#define TOK_RADIX_PREFIX_0X 14  /* 0xNN */
#define TOK_RADIX_PREFIX_DOL 15 /* $NN */
#define TOK_RADIX_PREFIX_HASH 16 /* #NN */
#define TOK_RADIX_TRAIL_B   17  /* 1010B */
#define TOK_RADIX_PREFIX_0B 18  /* 0b1010 */
#define TOK_RADIX_PREFIX_PCT 19 /* %1010 */
#define TOK_MNEM_INTEL      20  /* Intel 8080 opcode (MOV, LXI, MVI, etc.) */
#define TOK_MNEM_ZILOG      21  /* Zilog Z80 opcode (LD, CP, JR, etc.) */
#define TOK_LABEL_DOT       22  /* .local label */
#define TOK_LABEL_DOLLAR    23  /* ?local / $$local label */
#define TOK_DIR_CSEG        24  /* CSEG */
#define TOK_DIR_DSEG        25  /* DSEG */
#define TOK_DIR_SECTION     26  /* SECTION */

/* Key Code Constants */
#ifndef KEY_ENTER
#define KEY_ENTER           13
#endif
#ifndef KEY_ESC
#define KEY_ESC             27
#endif
#ifndef KEY_UP
#define KEY_UP              256
#define KEY_DOWN            257
#define KEY_LEFT            258
#define KEY_RIGHT           259
#endif

/* Maximum Limits */
#define ASM_LINE_MAX        256
#define MAX_ANOMALIES       64

/* Structured Representation of a Split Assembly Line */
typedef struct {
    char    label[48];
    char    mnemonic[16];
    char    operands[160];
    char    comment[160];
    uint8_t has_label;
    uint8_t has_mnemonic;
    uint8_t has_operands;
    uint8_t has_comment;
    uint8_t label_col;
    uint8_t mnem_col;
    uint8_t op_col;
    uint8_t comm_col;
} asm_line_parts_t;

/* Dialect Anomaly Record */
typedef struct {
    uint16_t row;              /* 0-based document row */
    uint8_t  col;              /* 0-based column offset in line */
    uint8_t  anomaly_type;     /* ANOMALY_DIRECTIVE, etc. */
    uint8_t  found_token;      /* TOK_* identifier */
    uint8_t  expected_fam;     /* DIALECT_* dominant family */
    char     token_str[16];    /* Exact offending token text */
    char     proposed_fix[ASM_LINE_MAX]; /* Full proposed fixed line */
} asm_anomaly_t;

/* Dialect Auto-Detection & Anomaly Scan Result */
typedef struct {
    uint8_t       dominant_dialect;
    uint8_t       confidence_pct;   /* 0..100% */
    uint16_t      total_scanned_lines;
    uint16_t      anomaly_count;
    int32_t       scores[DIALECT_COUNT];
    asm_anomaly_t anomalies[MAX_ANOMALIES];
} asm_detection_result_t;

/* Tokenizer & Line Splitter */
void asm_parse_line(const char *src, asm_line_parts_t *parts);

/* Heuristic Scoring Routines */
void asm_scan_line_scores(const asm_line_parts_t *parts, int32_t *scores);
void asm_score_tokens(const char *line, int32_t *scores);
const char *asm_dialect_name(uint8_t dialect);

/* Detection & Anomaly Scanner */
void asm_detect_init(asm_detection_result_t *res);
void asm_detect_calc_dominant(asm_detection_result_t *res);
void asm_check_line_anomalies(uint16_t row, const asm_line_parts_t *parts,
                             uint8_t dominant, asm_detection_result_t *res);

/* Line Harmonization & Conversion Engine */
void asm_convert_line(const char *src, char *dst, size_t dst_max,
                      uint8_t src_dialect, uint8_t dst_dialect);

#endif /* SE_PLUGIN_ASMCONV_H */
