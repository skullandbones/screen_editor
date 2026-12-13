/*
 * hbios.h - RomWBW HBIOS Native Hardware & Far-RAM API for CZ80
 */
#ifndef _CZ80_HBIOS_H
#define _CZ80_HBIOS_H

int           hb_present(void);
unsigned int  hb_ver(void);
unsigned int  hb_meminfo(void);
unsigned int  hb_cpuinfo(void);
unsigned int  hb_curbank(void);
unsigned int  hb_appbanks(void);
unsigned long hb_timer(void);
unsigned int  hb_peek(unsigned int bank, unsigned int addr);
void          hb_poke(unsigned int bank, unsigned int addr, unsigned int val);
void          hb_bnkcpy(unsigned int dst_bnk, unsigned int dst,
                        unsigned int src_bnk, unsigned int src,
                        unsigned int len);
unsigned long hb_far_size(void);
void          hb_far_to(void __far *dst, const void *src, unsigned int len);
void          hb_far_from(void *dst, const void __far *src, unsigned int len);

#define HB_FAR_PTR(addr) ((void __far *)(unsigned long)(addr))

#define HB_VER_MAJ(v)    (((v) >> 12) & 0x0F)
#define HB_VER_MIN(v)    (((v) >> 8) & 0x0F)
#define HB_VER_UPD(v)    (((v) >> 4) & 0x0F)
#define HB_VER_PAT(v)    ((v) & 0x0F)
#define HB_ROM_BANKS(m)  (((m) >> 8) & 0xFF)
#define HB_RAM_BANKS(m)  ((m) & 0xFF)
#define HB_APP_FIRST(a)  (((a) >> 8) & 0xFF)
#define HB_APP_COUNT(a)  ((a) & 0xFF)

#endif
