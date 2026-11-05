/*==============================================================================
 * FILE_IO.H: High-Level Document File I/O, FCB Definitions & Directory API
 *
 * Purpose:
 *   Defines CP/M File Control Block (FCB) field offsets, file transfer
 *   batch counters, and high-level file load/save/export function signatures.
 *   C semantic equivalent header mirroring src/include/file_io.inc.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#ifndef SE_FILE_IO_H
#define SE_FILE_IO_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "config.h"

#ifdef __cplusplus
extern "C" {
#endif

/* CP/M File Control Block (FCB) Layout */
typedef struct {
    uint8_t  drive;             /* 0=default, 1=A:, 2=B:, ... */
    char     name[8];           /* File name padded with spaces */
    char     ext[3];            /* File extension padded with spaces */
    uint8_t  extent;            /* Current extent number */
    uint8_t  s1;                /* Reserved */
    uint8_t  s2;                /* Reserved / Extent high byte */
    uint8_t  record_count;      /* Record count in current extent */
    uint8_t  allocation[16];    /* Allocation block map */
    uint8_t  current_record;    /* Current record within extent */
    uint8_t  random_r0;         /* Random record byte 0 (low) */
    uint8_t  random_r1;         /* Random record byte 1 (mid) */
    uint8_t  random_r2;         /* Random record byte 2 (high) */
} cpm_fcb_t;

/* Global Document Filename State */
#ifdef __CPM__
extern char     g_current_filename[32];
#else
extern char     g_current_filename[256];
#endif
extern uint8_t  g_file_format;
extern uint8_t  g_is_loading_file;
#ifdef __CPM__
extern uint8_t   g_cpm_dma_buf[128];
extern cpm_fcb_t g_cpm_fcb;
extern cpm_fcb_t g_cpm_work_fcb;
extern cpm_fcb_t g_far_save_fcb;
extern uint8_t   g_doc_drive;
extern uint8_t   g_doc_user;
extern uint8_t   g_doc_is_fat;
extern uint8_t   g_doc_fat_unit;
extern char      g_doc_fat_path[32];
extern uint8_t   g_target_user;
const char *cpm_parse_prefix(const char *path, uint8_t *out_drv,
                             uint8_t *out_usr);
const char *cpm_parse_fat_path(const char *path, uint8_t *out_unit);
void cpm_format_doc_filename(const cpm_fcb_t *fcb, uint8_t user);
void cpm_format_fat_filename(uint8_t unit, const char *path);
#endif

/* File I/O Subsystem Function Entry Points */
int  file_load(const char *filename);
int  file_insert(const char *filename);
int  file_save(const char *filename, uint8_t format);
int  file_save_block(const char *filename,
                     uint16_t start_row, uint16_t end_row,
                     uint8_t format);
void file_populate_fcb(const char *path, cpm_fcb_t *fcb);
int  file_check_hibernated(const char *path);
#ifndef __CPM__
void resolve_linux_path(const char *raw, char *out_path, size_t max_len,
                        uint16_t *out_line);
#endif

#ifdef __cplusplus
}
#endif

#endif /* SE_FILE_IO_H */
