/*==============================================================================
 * HAL_CPM_KEYBOARD.C: CP/M HAL - Keyboard & VT100 Decoder
 *
 * Purpose:
 *   Implements BDOS console status polling, direct console character read,
 *   and ANSI/VT100 escape sequence decoding (arrow keys, Home/End, PgUp/PgDn).
 *   Strictly adheres to docs/UI_UX_DESIGN.md.
 *
 * Part of SE.COM / CP/M C Semantic Equivalent Profile (SEC.COM)
 *============================================================================*/

#include <cpm.h>
#include <stdint.h>
#include "../../include/config.h"
#include "../../include/hal.h"

int bios_const(void)
{
#asm
    push ix
    push iy
    push bc
    push de
    ld hl,(0x0001)
    inc hl
    inc hl
    inc hl
    call bios_call_hl_const
    pop de
    pop bc
    pop iy
    pop ix
    ld l,a
    ld h,0
    ret
bios_call_hl_const:
    jp (hl)
#endasm
}

int bios_conin(void)
{
#asm
    push ix
    push iy
    push bc
    push de
    ld hl,(0x0001)
    ld de,6
    add hl,de
    call bios_call_hl_conin
    pop de
    pop bc
    pop iy
    pop ix
    ld l,a
    ld h,0
    ret
bios_call_hl_conin:
    jp (hl)
#endasm
}

int hal_console_check_key(void)
{
    return (bios_const() != 0);
}

static int cpm_read_byte_timeout(uint16_t max_loops)
{
    while (max_loops--) {
        if (bios_const()) {
            return (int)(uint8_t)bios_conin();
        }
    }
    return -1;
}

static uint8_t s_gk_c;
static int     s_gk_b;
static uint8_t s_gk_pfx;
static uint8_t s_gk_mod;
static uint8_t s_gk_in_mod;
static const uint8_t s_arrow_off[4] = { 0, 1, 3, 2 };

int hal_console_getkey(void)
{
    s_gk_c = (uint8_t)bios_conin();

    /* Handle ESC and ANSI Escape Sequences */
    if (s_gk_c == 27) {
        s_gk_b = cpm_read_byte_timeout(10000);
        if (s_gk_b < 0) {
            return KEY_ESC;
        }

        /* CSI sequence: \033[... */
        if (s_gk_b == '[') {
            s_gk_b = cpm_read_byte_timeout(20000);
            s_gk_pfx = 0;
            s_gk_mod = 0;
            s_gk_in_mod = 0;

            if (s_gk_b < 0) {
                return 0; /* Incomplete sequence: discard cleanly */
            }

            /* Parse parameter bytes: 0-9 and ; */
            while (s_gk_b >= 0 && (s_gk_b == ';' ||
                   (s_gk_b >= '0' && s_gk_b <= '9'))) {
                if (s_gk_b == ';') {
                    s_gk_in_mod = 1;
                } else if (!s_gk_in_mod) {
                    s_gk_pfx = (uint8_t)(s_gk_pfx * 10 + (s_gk_b - '0'));
                } else {
                    s_gk_mod = (uint8_t)(s_gk_mod * 10 + (s_gk_b - '0'));
                }
                s_gk_b = cpm_read_byte_timeout(20000);
            }

            /* Drain any intermediate or private CSI bytes (0x20..0x3F) */
            while (s_gk_b >= 0x20 && s_gk_b <= 0x3F) {
                s_gk_b = cpm_read_byte_timeout(20000);
            }

            if (s_gk_b < 0) {
                return 0;
            }

            /* Terminal character dispatch */
            if (s_gk_b >= 'a' && s_gk_b <= 'd') {
                return KEY_UP + 9 + s_arrow_off[s_gk_b - 'a'];
            }
            if (s_gk_b >= 'A' && s_gk_b <= 'D') {
                return KEY_UP + s_arrow_off[s_gk_b - 'A'] +
                       ((s_gk_mod == 2) ? 9 : 0);
            }
            if (s_gk_b == 'H') return (s_gk_mod == 5) ? KEY_CTRL_T : KEY_HOME;
            if (s_gk_b == 'F') return (s_gk_mod == 5) ? KEY_CTRL_G : KEY_END;
            if (s_gk_b == 'I') return KEY_PGUP;
            if (s_gk_b == 'G') return KEY_PGDN;
            if (s_gk_b == 'L' || s_gk_b == '@') return KEY_INS;

            if (s_gk_b == '~') {
                if (s_gk_mod == 5 && (s_gk_pfx == 1 || s_gk_pfx == 7)) {
                    return KEY_CTRL_T;
                }
                if (s_gk_mod == 5 && (s_gk_pfx == 4 || s_gk_pfx == 8)) {
                    return KEY_CTRL_G;
                }
                if (s_gk_pfx == 1 || s_gk_pfx == 7) return KEY_HOME;
                if (s_gk_pfx == 4 || s_gk_pfx == 8) return KEY_END;
                if (s_gk_pfx == 2) return KEY_INS;
                if (s_gk_pfx == 3) return KEY_DEL;
                if (s_gk_pfx == 5) return KEY_PGUP;
                if (s_gk_pfx == 6) return KEY_PGDN;
                return 0;
            }

            if (s_gk_b == '^') {
                if (s_gk_pfx == 7) return KEY_CTRL_T;
                if (s_gk_pfx == 8) return KEY_CTRL_G;
                return 0;
            }

            /* Discard any trailing CSI bytes */
            while (cpm_read_byte_timeout(1000) >= 0);
            return 0;
        } else if (s_gk_b == 'O') {
            /* SS3 sequence: \033O... */
            s_gk_b = cpm_read_byte_timeout(20000);
            if (s_gk_b >= 'A' && s_gk_b <= 'D') {
                return KEY_UP + s_arrow_off[s_gk_b - 'A'];
            }
            if (s_gk_b == 'H') return KEY_HOME;
            if (s_gk_b == 'F') return KEY_END;
            return 0;
        } else if (s_gk_b == '<' || s_gk_b == 't' || s_gk_b == 'T') {
            return KEY_CTRL_T;
        } else if (s_gk_b == '>' || s_gk_b == 'b' || s_gk_b == 'B') {
            return KEY_CTRL_G;
        }

        /* Discard any trailing escape bytes */
        while (cpm_read_byte_timeout(1000) >= 0);
        return 0;
    }

    /* Translate Enter */
    if (s_gk_c == 10 || s_gk_c == 13) {
        return KEY_ENTER;
    }

    /* Translate Backspace and Rubout/Delete */
    if (s_gk_c == 8) {
        return KEY_BACKSPACE;
    }
    if (s_gk_c == 127) {
        return KEY_DEL;
    }

    return (int)s_gk_c;
}
