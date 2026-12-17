/*
 * cz80_far.c - RomWBW HBIOS Far-RAM Auto-Detection, Telemetry & Safe Block I/O
 * Compiles under Linux gcc (-std=c89), z88dk sccz80 (+cpm), and native SECZ80.
 */

#include "cz80_obj.h"
#include "cz80_far.h"

#ifdef __CPM__

/* Non-static globals for uniform _sym addressing in both sccz80 and SECZ80 */
unsigned char g_czf_b;
unsigned char g_czf_c;
unsigned char g_czf_d;
unsigned char g_czf_e;
unsigned int  g_czf_hl;
unsigned int  g_czf_de;
unsigned char g_czf_ra;
unsigned int  g_czf_rhl;
unsigned int  g_czf_rde;
unsigned int  g_czf_rbc;

static void hb_call_sys(void)
{
#ifdef __SECZ80__
#asm
	PUSH	IX
	PUSH	IY
	LD	A, (_G_g_czf_b)
	LD	B, A
	LD	A, (_G_g_czf_c)
	LD	C, A
	RST	08H
	LD	(_G_g_czf_ra), A
	LD	(_G_g_czf_rhl), HL
	LD	(_G_g_czf_rde), DE
	LD	(_G_g_czf_rbc), BC
	POP	IY
	POP	IX
#endasm
#else
#asm
	PUSH	IX
	PUSH	IY
	LD	A, (_g_czf_b)
	LD	B, A
	LD	A, (_g_czf_c)
	LD	C, A
	RST	08H
	LD	(_g_czf_ra), A
	LD	(_g_czf_rhl), HL
	LD	(_g_czf_rde), DE
	LD	(_g_czf_rbc), BC
	POP	IY
	POP	IX
#endasm
#endif
}

static void hb_do_bnkcpy(void)
{
#ifdef __SECZ80__
#asm
	PUSH	IX
	PUSH	IY
	LD	A, (_G_g_czf_d)
	LD	D, A
	LD	A, (_G_g_czf_e)
	LD	E, A
	LD	HL, (_G_g_czf_hl)
	LD	B, 0F4H
	RST	08H
	LD	HL, (_G_g_czf_rhl)
	LD	DE, (_G_g_czf_de)
	LD	B, 0F5H
	RST	08H
	POP	IY
	POP	IX
#endasm
#else
#asm
	PUSH	IX
	PUSH	IY
	LD	A, (_g_czf_d)
	LD	D, A
	LD	A, (_g_czf_e)
	LD	E, A
	LD	HL, (_g_czf_hl)
	LD	B, 0F4H
	RST	08H
	LD	HL, (_g_czf_rhl)
	LD	DE, (_g_czf_de)
	LD	B, 0F5H
	RST	08H
	POP	IY
	POP	IX
#endasm
#endif
}

static void put_hex2(unsigned char v)
{
    const char *hx = "0123456789ABCDEF";
    cz_con_putc(hx[(v >> 4) & 0x0F]);
    cz_con_putc(hx[v & 0x0F]);
}

static unsigned char hb_sys(unsigned char b, unsigned char c)
{
    g_czf_b = b;
    g_czf_c = c;
    hb_call_sys();
    return g_czf_ra;
}

void cz_far_probe(CzFarInfo *out, unsigned char req_cap)
{
    unsigned char *p = (unsigned char *)out;
    unsigned int i, last_app;

    for (i = 0; i < sizeof(CzFarInfo); i++) p[i] = 0;
    out->bios_bank = 0x80;
    out->tpa_bank = 0x8E;

    /* 1. Verify RomWBW HBIOS presence via SYSGET 0xF8/0x00 */
    if (hb_sys(0xF8, 0x00) != 0) return;
    out->hbios_ok = 1;

    /* 2. Query MEMINFO (SYSGET 0xF8/0xF1): D=ROM banks, E=RAM banks */
    if (hb_sys(0xF8, 0xF1) == 0) {
        out->rom_banks = (unsigned char)((g_czf_rde >> 8) & 0xFF);
        out->ram_banks = (unsigned char)(g_czf_rde & 0xFF);
    }

    /* 3. Query BIOS bank ID (SYSGET 0xF8/0xF2): D=BIOS bank */
    if (hb_sys(0xF8, 0xF2) == 0) {
        unsigned char bb = (unsigned char)((g_czf_rde >> 8) & 0xFF);
        if (bb != 0) out->bios_bank = bb;
    }

    /* 4. Query current TPA bank ID (CURBNK 0xF3): C=TPA bank */
    hb_sys(0xF3, 0x00);
    out->tpa_bank = (unsigned char)(g_czf_rbc & 0xFF);

    /* 5. Query Application Far RAM banks (SYSGET 0xF8/0xF5): H=first, L=cnt */
    if (hb_sys(0xF8, 0xF5) != 0) return;
    out->app_first = (unsigned char)((g_czf_rhl >> 8) & 0xFF);
    out->app_count = (unsigned char)(g_czf_rhl & 0xFF);
    if (out->app_first == 0xFF || out->app_count == 0) {
        out->app_count = 0;
        return;
    }

    /* 6. Strict bounds guard: strictly above BIOS/MD0 and strictly below TPA */
    last_app = (unsigned int)out->app_first + (unsigned int)out->app_count - 1;
    if (out->app_first <= out->bios_bank || last_app >= out->tpa_bank) {
        out->app_count = 0;
        return;
    }

    out->safe_ok = 1;
    out->max_banks = out->app_count;
    if (out->max_banks > CZ_FAR_MAX_BNKS) out->max_banks = CZ_FAR_MAX_BNKS;
    if (req_cap > 0 && req_cap < out->max_banks) out->max_banks = req_cap;
}

static int cz_far_xfer(const CzFarInfo *info, unsigned char bank_idx,
                       unsigned int far_off, unsigned int buf_addr,
                       unsigned int len, unsigned char is_wr)
{
    unsigned char phys;
    if (!info || !info->safe_ok || len == 0) return 0;
    if (bank_idx >= info->max_banks || bank_idx >= info->app_count) return 0;
    if (far_off >= CZ_FAR_BANK_SZ || len > CZ_FAR_BANK_SZ - far_off) return 0;
    phys = (unsigned char)(info->app_first + bank_idx);
    if (phys <= info->bios_bank || phys >= info->tpa_bank) return 0;
    if (is_wr) {
        g_czf_d = phys;
        g_czf_e = info->tpa_bank;
        g_czf_rhl = buf_addr;
        g_czf_de = far_off;
    } else {
        g_czf_d = info->tpa_bank;
        g_czf_e = phys;
        g_czf_rhl = far_off;
        g_czf_de = buf_addr;
    }
    g_czf_hl = len;
    hb_do_bnkcpy();
    return 1;
}

int cz_far_rw(const CzFarInfo *info, unsigned char bank_idx,
              unsigned int far_off, void *buf, unsigned int len,
              unsigned char is_wr)
{
    return cz_far_xfer(info, bank_idx, far_off, (unsigned int)buf, len, is_wr);
}

int cz_far_write(const CzFarInfo *info, unsigned char bank_idx,
                 unsigned int far_off, const void *src, unsigned int len)
{
    return cz_far_xfer(info, bank_idx, far_off, (unsigned int)src, len, 1);
}

int cz_far_read(const CzFarInfo *info, unsigned char bank_idx,
                unsigned int far_off, void *dst, unsigned int len)
{
    return cz_far_xfer(info, bank_idx, far_off, (unsigned int)dst, len, 0);
}

void cz_far_host_free(void)
{
}

#else /* Linux Host simulation backed by 32KB heap banks */

#include <stdlib.h>
#include <string.h>

static unsigned char *s_host_bnks[CZ_FAR_MAX_BNKS];

static void put_hex2(unsigned char v)
{
    const char *hx = "0123456789ABCDEF";
    cz_con_putc(hx[(v >> 4) & 0x0F]);
    cz_con_putc(hx[v & 0x0F]);
}

void cz_far_probe(CzFarInfo *out, unsigned char req_cap)
{
    out->hbios_ok = 1;
    out->rom_banks = 16;
    out->ram_banks = 16;
    out->bios_bank = 0x80;
    out->tpa_bank = 0x8E;
    out->app_first = 0x89;
    out->app_count = 5;
    out->safe_ok = 1;
    out->max_banks = 5;
    if (req_cap > 0 && req_cap < out->max_banks) out->max_banks = req_cap;
}

int cz_far_write(const CzFarInfo *info, unsigned char bank_idx,
                 unsigned int far_off, const void *src, unsigned int len)
{
    if (!info || !info->safe_ok || len == 0) return 0;
    if (bank_idx >= info->max_banks || bank_idx >= CZ_FAR_MAX_BNKS) return 0;
    if (far_off >= CZ_FAR_BANK_SZ || len > CZ_FAR_BANK_SZ - far_off) return 0;
    if (!s_host_bnks[bank_idx]) {
        s_host_bnks[bank_idx] = (unsigned char *)calloc(CZ_FAR_BANK_SZ, 1);
        if (!s_host_bnks[bank_idx]) return 0;
    }
    memcpy(s_host_bnks[bank_idx] + far_off, src, len);
    return 1;
}

int cz_far_read(const CzFarInfo *info, unsigned char bank_idx,
                unsigned int far_off, void *dst, unsigned int len)
{
    if (!info || !info->safe_ok || len == 0) return 0;
    if (bank_idx >= info->max_banks || bank_idx >= CZ_FAR_MAX_BNKS) return 0;
    if (far_off >= CZ_FAR_BANK_SZ || len > CZ_FAR_BANK_SZ - far_off) return 0;
    if (!s_host_bnks[bank_idx]) {
        memset(dst, 0, len);
        return 1;
    }
    memcpy(dst, s_host_bnks[bank_idx] + far_off, len);
    return 1;
}

int cz_far_rw(const CzFarInfo *info, unsigned char bank_idx,
              unsigned int far_off, void *buf, unsigned int len,
              unsigned char is_wr)
{
    return is_wr ? cz_far_write(info, bank_idx, far_off, buf, len)
                 : cz_far_read(info, bank_idx, far_off, buf, len);
}

void cz_far_host_free(void)
{
    int i;
    for (i = 0; i < CZ_FAR_MAX_BNKS; i++) {
        if (s_host_bnks[i]) {
            free(s_host_bnks[i]);
            s_host_bnks[i] = 0;
        }
    }
}

#endif /* __CPM__ */

static void put_hex2h(unsigned char v) CZ_FAST
{
    put_hex2(v);
    cz_con_putc('h');
}

static void put_nx32k(unsigned char n) CZ_FAST
{
    cz_con_udec(n);
    cz_con_puts("x32K=");
    cz_con_udec((unsigned int)n * 32U);
    cz_con_putc('K');
}

static void put_tag(const char *tool, const char *msg)
{
    cz_con_puts(tool);
    cz_con_puts(": ");
    cz_con_puts(msg);
}

void cz_far_print_probe(const char *tool, const CzFarInfo *info,
                        unsigned char policy, unsigned int tpa_cap,
                        unsigned int far_cap, unsigned char plan_banks)
{
    static const char * const pnames[3] = { "AUTO", "FAR", "TPA" };
    put_tag(tool, "Mem probe: HBIOS=");
    cz_con_puts(info->hbios_ok ? "yes" : "no");
    if (info->hbios_ok) {
        cz_con_puts(" TotalRAM=");
        cz_con_udec((unsigned int)info->ram_banks * 32U);
        cz_con_puts("K (");
        cz_con_udec(info->ram_banks);
        cz_con_puts("x32K) BIOS=");
        put_hex2h(info->bios_bank);
        cz_con_puts(" TPA=");
        put_hex2h(info->tpa_bank);
    }
    cz_con_putc('\n');

    put_tag(tool, "Safe AppFar: ");
    if (info->safe_ok) {
        put_hex2h(info->app_first);
        cz_con_puts("..");
        put_hex2h((unsigned char)(info->app_first + info->app_count - 1));
        cz_con_puts(" (");
        put_nx32k(info->app_count);
        cz_con_puts("; MD0 <");
        put_hex2h(info->app_first);
        cz_con_puts(" protected)\n");
    } else {
        cz_con_puts("none (TPA-only fallback)\n");
    }

    put_tag(tool, "Mem policy=");
    cz_con_puts(pnames[policy <= 2 ? policy : 0]);
    cz_con_puts(" TPA_cap=");
    cz_con_udec(tpa_cap);
    if (policy != CZ_MEM_TPA && info->safe_ok && plan_banks >= 2) {
        cz_con_puts(" Far_cap=");
        cz_con_udec(far_cap);
        cz_con_puts(" (cap ");
        put_nx32k(plan_banks);
        cz_con_puts(")\n");
    } else {
        cz_con_puts(" Far=off\n");
    }
}

void cz_far_print_activate(const char *tool, const CzFarInfo *info,
                           unsigned char desc_bnks, unsigned char name_bnks)
{
    unsigned char d_first = info->app_first;
    unsigned char n_first = (unsigned char)(info->app_first + desc_bnks);
    unsigned char n_last =
        (unsigned char)(n_first + (name_bnks ? name_bnks - 1 : 0));
    put_tag(tool, "Activating Far RAM [");
    put_hex2h(d_first);
    cz_con_puts("=Desc ");
    cz_con_udec((unsigned int)desc_bnks * 32U);
    cz_con_puts("K, ");
    put_hex2h(n_first);
    cz_con_puts("..");
    put_hex2h(n_last);
    cz_con_puts("=Names ");
    cz_con_udec((unsigned int)name_bnks * 32U);
    cz_con_puts("K] (MD0 untouched)\n");
}
