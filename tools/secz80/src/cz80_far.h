/*
 * cz80_far.h - RomWBW HBIOS Far-RAM Auto-Detection, Telemetry & Safe Block I/O
 * Dual-target: Linux host (malloc arena) and CP/M-80 RomWBW HBIOS (RST 08h).
 * Strictly preserves HBIOS (0x80), MD0: RAM drive (< app_first), and TPA.
 */

#ifndef CZ80_FAR_H
#define CZ80_FAR_H

#define CZ_MEM_AUTO     0
#define CZ_MEM_FAR      1
#define CZ_MEM_TPA      2

#define CZ_FAR_BANK_SZ  32768U
#define CZ_FAR_MAX_BNKS 16

typedef struct {
    unsigned char hbios_ok;
    unsigned char rom_banks;
    unsigned char ram_banks;
    unsigned char bios_bank;
    unsigned char tpa_bank;
    unsigned char app_first;
    unsigned char app_count;
    unsigned char safe_ok;
    unsigned char max_banks;
} CzFarInfo;

void cz_far_probe(CzFarInfo *out, unsigned char req_cap);
void cz_far_print_probe(const char *tool, const CzFarInfo *info,
                        unsigned char policy, unsigned int tpa_cap,
                        unsigned int far_cap, unsigned char plan_banks);
void cz_far_print_activate(const char *tool, const CzFarInfo *info,
                           unsigned char desc_bnks, unsigned char name_bnks);
int  cz_far_rw(const CzFarInfo *info, unsigned char bank_idx,
               unsigned int far_off, void *buf, unsigned int len,
               unsigned char is_wr);
int  cz_far_write(const CzFarInfo *info, unsigned char bank_idx,
                  unsigned int far_off, const void *src, unsigned int len);
int  cz_far_read(const CzFarInfo *info, unsigned char bank_idx,
                 unsigned int far_off, void *dst, unsigned int len);
void cz_far_host_free(void);

#endif /* CZ80_FAR_H */
