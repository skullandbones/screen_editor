/*==============================================================================
 * SE_PLUGIN_ABI.H: 64-Bit System V C ABI Contract for Dynamic Shared Objects
 *
 * Purpose:
 *   Defines the binary interface between the SE host editor and external
 *   dynamic shared libraries (.so). Establishes plugin descriptor records,
 *   capability bitmasks, host API dispatch vector tables, and the exported
 *   entry point symbol contract.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#ifndef SE_PLUGIN_ABI_H
#define SE_PLUGIN_ABI_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Identification Constants */
#define SE_PLUGIN_MAGIC         0x4C504553  /* "SEPL" in Little-Endian */
#define SE_PLUGIN_ABI_VERSION   0x0117      /* Host functional ABI v1.17 */
#define SE_PLUGIN_ENTRY_SYM     "se_plugin_get_descriptor"
#define SE_PLUGIN_VER_SYM       "se_plugin_get_version"
#define SE_PLUGIN_VER_SECTION   ".se_version"
#define SE_PLUGIN_VER_META_SEC  ".se_version_meta"

/* Capability Bitflags */
#define SE_CAP_DOC_MUTATE       0x0004      /* Modifies document content */
#define SE_CAP_MODAL_UI         0x0008      /* Owns interactive modal UI */
#define SE_CAP_HAS_ABOUT        0x0010      /* Implements about() action */
#define SE_CAP_HAS_CONFIG       0x0020      /* Implements config() action */
#define SE_CAP_HAS_VFS          0x0100      /* Implements VFS dispatcher */

/* Execution Return Codes (execute) */
#define SE_PLUGIN_OK            0   /* Clean return; document unmodified */
#define SE_PLUGIN_LINE_MOD      1   /* Active line modified */
#define SE_PLUGIN_DOC_MOD       2   /* Full document modified */
#define SE_PLUGIN_ERR          -1   /* Plugin execution error */

/* Forward Declarations */
struct se_host_api;
typedef struct se_host_api se_host_api_t;

/* Host API Dispatch Table (Passed by pointer to plugin entry points) */
struct se_host_api {
    /* ABI Verification */
    uint32_t struct_size;                   /* sizeof(se_host_api_t) */
    uint16_t abi_version;                   /* SE_PLUGIN_ABI_VERSION */
    uint16_t reserved;                      /* Alignment padding */

    /* Document Buffer Manipulation */
    uint16_t (*fetch_line)(uint16_t row, char *dest, size_t max_len);
    int      (*store_line)(uint16_t row, const char *src);
    int      (*insert_line)(uint16_t row, const char *src);
    int      (*delete_line)(uint16_t row);
    void     (*clear_document)(void);
    uint16_t (*get_total_lines)(void);

    /* Direct Pointers to Active Line Workspace */
    char     *active_line_buf;
    uint16_t *active_line_len;
    uint16_t *cur_doc_row;
    uint16_t *cur_col;
    uint8_t  *doc_modified;

    /* Cursor & Geometry Control */
    void     (*get_cursor)(uint16_t *row, uint16_t *col);
    void     (*set_cursor)(uint16_t row, uint16_t col);
    void     (*get_geometry)(uint8_t *rows, uint8_t *cols);

    /* Console Input & Output */
    void     (*putc)(char c);
    void     (*print_str)(const char *str);
    int      (*get_key)(void);
    int      (*check_key)(void);
    void     (*locate)(uint8_t row, uint8_t col);
    void     (*hide_cursor)(void);
    void     (*show_cursor)(void);

    /* UI & Status Management */
    void     (*set_status_msg)(const char *msg);
    void     (*redraw_screen)(void);
    void     (*render_status_bar)(void);
    void     (*modal_alert)(const char *title, const char *msg1,
                            const char *msg2);
    int      (*modal_confirm)(const char *title, const char *msg,
                              const char *btn1, const char *btn2);

    /* Block Selection Bounds (0 = no block active, 1 = bounds retrieved) */
    int      (*get_block_bounds)(uint16_t *r1, uint16_t *c1,
                                 uint16_t *r2, uint16_t *c2);

    /* Document Metadata */
    const char *(*get_doc_filename)(void);

    /* Interactive Browser Dialogs */
    int      (*save_file_dialog)(char *dest, size_t max_len);
};

/* Plugin Descriptor Record */
typedef struct {
    uint32_t magic;                         /* SE_PLUGIN_MAGIC ("SEPL") */
    uint16_t abi_version;                   /* SE_PLUGIN_ABI_VERSION */
    uint16_t capabilities;                  /* Capability bitmask (SE_CAP_*) */
    char     name[16];                      /* Null-terminated name */
    char     description[48];               /* Short summary description */

    /* Entry Point Function Pointers */
    int (*execute)(const se_host_api_t *host, void *arg);
    int (*about)(const se_host_api_t *host, void *arg);
    int (*config)(const se_host_api_t *host, void *arg);
    int (*vfs_dispatch)(const se_host_api_t *host, void *arg);
} se_plugin_desc_t;

/* Plugin Export Function Types */
typedef const se_plugin_desc_t *(*se_plugin_get_desc_fn)(void);
typedef const char *(*se_plugin_get_ver_fn)(void);

/* Embed read-only ELF .se_version section & define se_plugin_get_version() */
#if defined(__GNUC__) || defined(__clang__)
#define SE_PLUGIN_DECLARE_VERSION(ver_str) \
    __attribute__((section(SE_PLUGIN_VER_SECTION), used)) \
    static const char se_plugin_elf_version_[] = (ver_str); \
    const char *se_plugin_get_version(void) { return se_plugin_elf_version_; }
#define SE_PLUGIN_DECLARE_VERSION_META(ver_str, meta_str) \
    SE_PLUGIN_DECLARE_VERSION(ver_str) \
    __attribute__((section(SE_PLUGIN_VER_META_SEC), used)) \
    static const char se_plugin_elf_ver_meta_[] = (meta_str);
#else
#define SE_PLUGIN_DECLARE_VERSION(ver_str) \
    const char *se_plugin_get_version(void) { return (ver_str); }
#define SE_PLUGIN_DECLARE_VERSION_META(ver_str, meta_str) \
    SE_PLUGIN_DECLARE_VERSION(ver_str)
#endif

#ifdef __cplusplus
}
#endif

#endif /* SE_PLUGIN_ABI_H */
