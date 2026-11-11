/*==============================================================================
 * MARKDOWN.H: Shared Object Markdown Viewer Subsystem Header
 *
 * Purpose:
 *   Structures, definitions, and function declarations for the native Linux
 *   shared object (.so) Markdown viewer plugin.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#ifndef SE_PLUGIN_MARKDOWN_H
#define SE_PLUGIN_MARKDOWN_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "se_plugin_abi.h"

/* Terminal Navigation Key Codes */
#ifndef KEY_UP
#define KEY_UP          256
#define KEY_DOWN        257
#define KEY_LEFT        258
#define KEY_RIGHT       259
#define KEY_HOME        260
#define KEY_END         261
#define KEY_PGUP        262
#define KEY_PGDN        263
#endif

#ifndef KEY_CTRL_A
#define KEY_CTRL_A      1
#define KEY_CTRL_E      5
#define KEY_CTRL_G      7
#define KEY_CTRL_K      11
#define KEY_ENTER       13
#define KEY_CTRL_P      16
#define KEY_CTRL_Q      17
#define KEY_CTRL_S      19
#define KEY_CTRL_T      20
#define KEY_CTRL_U      21
#define KEY_CTRL_V      22
#define KEY_CTRL_X      24
#define KEY_ESC         27
#endif

/* Markdown Block Line Classifications */
typedef enum {
    MD_LINE_NORMAL = 0,
    MD_LINE_H1,
    MD_LINE_H2,
    MD_LINE_H3,
    MD_LINE_H4,
    MD_LINE_HRULE,
    MD_LINE_BLOCKQUOTE,
    MD_LINE_BULLET,
    MD_LINE_NUMBERED,
    MD_LINE_CODE_FENCE,
    MD_LINE_CODE,
    MD_LINE_TABLE_DELIM,
    MD_LINE_TABLE_ROW
} md_line_type_t;

/* Parsed Line Descriptor */
typedef struct {
    md_line_type_t type;
    size_t         prefix_len;
    const char    *content;
    size_t         content_len;
} md_line_info_t;

/* Markdown Viewer Runtime State */
typedef struct {
    const se_host_api_t *host;
    uint8_t              rows;
    uint8_t              cols;
    uint8_t              viewport_rows;
    uint16_t             top_visible_row;
    uint16_t             total_lines;
    uint8_t              view_left_col;
    char                 filename[64];
} md_viewer_state_t;

/* Function Declarations */
int  md_parse_line(const char *raw, size_t len, int in_fence,
                   md_line_info_t *out);
int  md_is_code_fence(const char *raw, size_t len);
void md_render_viewport(md_viewer_state_t *st);
void md_render_status_bar(md_viewer_state_t *st);
void md_show_help(md_viewer_state_t *st);
void md_show_about(md_viewer_state_t *st);
void md_export_rendered(md_viewer_state_t *st);

#endif /* SE_PLUGIN_MARKDOWN_H */
