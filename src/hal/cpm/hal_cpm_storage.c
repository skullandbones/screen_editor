/*==============================================================================
 * HAL_CPM_STORAGE.C: CP/M Hardware Abstraction Layer - Storage & Sector I/O
 *
 * Purpose:
 *   Implements 128-byte sector file operations (open, make, close, read, write)
 *   for CP/M file systems using native BDOS calls, eliminating stdio fopen.
 *   Strictly adheres to docs/UI_UX_DESIGN.md.
 *
 * Part of SE.COM / CP/M C Semantic Equivalent Profile (SEC.COM)
 *============================================================================*/

#include <stdint.h>
#include <string.h>
#include <cpm.h>
#include "../../include/config.h"
#include "../../include/hal.h"
#include "../../include/file_io.h"

#ifndef __CPM__
int hal_storage_open(const char *path, void *handle)
{
    cpm_fcb_t *fcb = (cpm_fcb_t *)handle;
    if (!path || !handle) {
        return -1;
    }
    file_populate_fcb(path, fcb);
    return ((uint8_t)bdos(15, (int)fcb) == 0xFF) ? -1 : 0;
}

int hal_storage_make(const char *path, void *handle)
{
    cpm_fcb_t *fcb = (cpm_fcb_t *)handle;
    if (!path || !handle) {
        return -1;
    }
    file_populate_fcb(path, fcb);
    bdos(19, (int)fcb);
    return ((uint8_t)bdos(22, (int)fcb) == 0xFF) ? -1 : 0;
}

int hal_storage_close(void *handle)
{
    cpm_fcb_t *fcb = (cpm_fcb_t *)handle;
    if (!handle) {
        return -1;
    }
    bdos(16, (int)fcb);
    return 0;
}

int hal_storage_read_sec(void *handle, uint8_t *buf)
{
    cpm_fcb_t *fcb = (cpm_fcb_t *)handle;
    if (!handle || !buf) {
        return -1;
    }
    bdos(26, (int)buf);
    return (bdos(20, (int)fcb) == 0) ? 0 : 1;
}

int hal_storage_write_sec(void *handle, const uint8_t *buf)
{
    cpm_fcb_t *fcb = (cpm_fcb_t *)handle;
    if (!handle || !buf) {
        return -1;
    }
    bdos(26, (int)buf);
    return (bdos(21, (int)fcb) == 0) ? 0 : 1;
}
#endif

#ifdef __CPM__
extern cpm_fcb_t g_cpm_fcb;
extern char g_scratch_line_buf[];

static uint8_t s_cpm_orig_u;
static uint8_t s_cpm_res;
uint8_t g_cpm_probe_drv;

int hal_cpm_drive_exists(char drive)
{
    g_cpm_probe_drv = (uint8_t)(drive - 'A');
#ifdef __SECZ80__
#asm
    push ix
    push iy
    ld a, (_G_g_cpm_probe_drv)
    cp 16
    jr nc, cpm_drv_no
    ld b, a
    ld hl, (0001h)
    ld de, 0018h
    add hl, de
    push hl
    ld c, b
    ld e, 0
    call cpm_seldsk_jp
    ld a, h
    or l
    pop hl
    push af
    push hl
    ld c, 25
    call 0005h
    ld c, a
    ld e, 1
    pop hl
    call cpm_seldsk_jp
    pop af
    jr z, cpm_drv_no
    ld hl, 1
    jr cpm_drv_done
cpm_seldsk_jp:
    jp (hl)
cpm_drv_no:
    ld hl, 0
cpm_drv_done:
    pop iy
    pop ix
#endasm
#else
#asm
    push ix
    push iy
    ld a, (_g_cpm_probe_drv)
    cp 16
    jr nc, cpm_drv_no
    ld b, a
    ld hl, (0001h)
    ld de, 0018h
    add hl, de
    push hl
    ld c, b
    ld e, 0
    call cpm_seldsk_jp
    ld a, h
    or l
    pop hl
    push af
    push hl
    ld c, 25
    call 0005h
    ld c, a
    ld e, 1
    pop hl
    call cpm_seldsk_jp
    pop af
    jr z, cpm_drv_no
    ld hl, 1
    jr cpm_drv_done
cpm_seldsk_jp:
    jp (hl)
cpm_drv_no:
    ld hl, 0
cpm_drv_done:
    pop iy
    pop ix
#endasm
#endif
}

static void cpm_enter_du(char drive, uint8_t user, const char *name)
{
    file_populate_fcb(name, &g_cpm_fcb);
    g_cpm_fcb.drive = (uint8_t)(drive - 'A' + 1);
    s_cpm_orig_u = bdos(32, 0xFF);
    bdos(32, user);
}

static void cpm_leave_u(void)
{
    bdos(32, s_cpm_orig_u);
}

int hal_cpm_file_exists(char drive, uint8_t user, const char *name)
{
    cpm_enter_du(drive, user, name);
    s_cpm_res = bdos(15, (int)&g_cpm_fcb);
    if (s_cpm_res != 0xFF) {
        bdos(16, (int)&g_cpm_fcb);
    }
    cpm_leave_u();
    return (s_cpm_res != 0xFF) ? 1 : 0;
}

int hal_cpm_fcb_is_ro(void)
{
#asm
    push ix
    push iy
    ld de, 0080h
    ld c, 26
    call 0005h
    ld de, 005Ch
    ld c, 17
    call 0005h
    ld hl, 0
    cp 4
    jr nc, fcb_ro_done
    rrca
    rrca
    rrca
    add a, 89h
    ld l, a
    ld a, (hl)
    rlca
    and 1
    ld l, a
fcb_ro_done:
    pop iy
    pop ix
#endasm
}

int hal_cpm_file_delete(char drive, uint8_t user, const char *name)
{
    cpm_enter_du(drive, user, name);
    if (hal_cpm_fcb_is_ro()) {
        cpm_leave_u();
        return -1;
    }
    s_cpm_res = bdos(19, (int)&g_cpm_fcb);
    cpm_leave_u();
    return (s_cpm_res != 0xFF) ? 0 : -1;
}

int hal_cpm_file_rename(char drive, uint8_t user, const char *old_name,
                        const char *new_name)
{
    uint8_t *fcb = (uint8_t *)&g_cpm_fcb;
    memset(fcb, 0, 36);
    cpm_enter_du(drive, user, old_name);
    file_populate_fcb(new_name, (cpm_fcb_t *)(fcb + 16));
    fcb[16] = 0;
    s_cpm_res = bdos(23, (int)fcb);
    cpm_leave_u();
    return (s_cpm_res != 0xFF) ? 0 : -1;
}

int hal_cpm_file_copy(char drive, uint8_t user, const char *src_name,
                      const char *dst_name)
{
    cpm_fcb_t *dst_fcb = (cpm_fcb_t *)g_scratch_line_buf;

    file_populate_fcb(dst_name, dst_fcb);
    dst_fcb->drive = (uint8_t)(drive - 'A' + 1);
    cpm_enter_du(drive, user, src_name);

    if ((uint8_t)bdos(15, (int)&g_cpm_fcb) == 0xFF) {
        cpm_leave_u();
        return -1;
    }

    if ((uint8_t)bdos(22, (int)dst_fcb) == 0xFF) {
        bdos(16, (int)&g_cpm_fcb);
        cpm_leave_u();
        return -1;
    }

    bdos(26, DEFAULT_DMA);

    while (1) {
        s_cpm_res = bdos(20, (int)&g_cpm_fcb);
        if (s_cpm_res == 1) {
            break;
        }
        if (s_cpm_res != 0 || bdos(21, (int)dst_fcb) != 0) {
            bdos(16, (int)&g_cpm_fcb);
            bdos(16, (int)dst_fcb);
            bdos(19, (int)dst_fcb);
            cpm_leave_u();
            return -1;
        }
    }

    bdos(16, (int)&g_cpm_fcb);
    bdos(16, (int)dst_fcb);
    cpm_leave_u();
    return 0;
}
#endif
