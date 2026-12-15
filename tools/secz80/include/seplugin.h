/*
 * seplugin.h - SE.COM Native C Plugin SDK Header (CP/M 8.3 safe)
 */
#ifndef _SE_PLUGIN_H
#define _SE_PLUGIN_H

/* SE.COM Plugin Capability Flags (PLUGIN_ABI.md) */
#define SE_CAP_TPA        0x0001
#define SE_CAP_FAR        0x0002
#define SE_CAP_DOC_MUTATE 0x0004
#define SE_CAP_MODAL_UI   0x0008
#define SE_CAP_HAS_ABOUT  0x0010
#define SE_CAP_HAS_CONFIG 0x0020
#define SE_CAP_SIZE_4K    0x0000
#define SE_CAP_SIZE_8K    0x0040
#define SE_CAP_SIZE_16K   0x0080
#define SE_CAP_SIZE_32K   0x00C0

/* Return codes for se_main() */
#define SE_RET_OK         0  /* Clean exit, document unmodified */
#define SE_RET_LINE_DIRTY 1  /* Active line modified in place */
#define SE_RET_DOC_DIRTY  2  /* Document lines modified via commit_line */
#define SE_RET_DOC_LOADED 3  /* New document loaded / cursor moved */

/* Declare plugin metadata stamped into 256-byte .PRL/.OVL header by SEZLD */
#define SE_PLUGIN_META(caps, maj, min, pat) \
    const unsigned int se_plugin_meta[4] = { (caps), (maj), (min), (pat) }

/* Host Editor API wrappers (Common RAM safe for both Far RAM & TPA plugins) */
unsigned int se_cols(void);
unsigned int se_rows(void);
unsigned int se_cur_row(void);
unsigned int se_total_lines(void);
char        *se_active_line(void);
unsigned int se_active_len(void);
void __fastcall se_set_active_len(unsigned int len);
void __fastcall se_putc(int c);
void __fastcall se_puts(const char *s);
int          se_get_key(void);
void         se_locate(unsigned int row, unsigned int col);
void __fastcall se_set_status(const char *msg);
int          se_checkout_line(unsigned int row, char *common_buf);
int          se_commit_line(unsigned int row, const char *common_buf,
                            unsigned int len);

/* Entry point implemented by the plugin */
int se_main(void);

#endif
