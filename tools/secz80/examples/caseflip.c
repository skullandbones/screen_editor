/*
 * caseflip.c - SE.COM Native C Plugin Showcase (-mprl)
 *
 * Inverts ASCII letter case on the active line in SE.COM and reports the
 * flipped character count on the status bar.
 *
 * Build on CP/M:
 *   SECZ80 -O2 -CPP -MPRL -T A: -O CASEFLIP.PRL CASEFLIP.C
 */
#include <seplugin.h>

SE_PLUGIN_META(SE_CAP_TPA | SE_CAP_DOC_MUTATE |
               SE_CAP_HAS_ABOUT | SE_CAP_SIZE_4K, 1, 0, 0);

static void fmt_u16(char *dst, unsigned int v)
{
    char tmp[6];
    int n = 0;
    if (v == 0) {
        dst[0] = '0';
        dst[1] = 0;
        return;
    }
    while (v > 0 && n < 5) {
        tmp[n++] = (char)('0' + (v % 10));
        v /= 10;
    }
    while (n > 0) {
        *dst++ = tmp[--n];
    }
    *dst = 0;
}

static void build_msg(char *dst, unsigned int flipped)
{
    char num[8];
    const char *p;
    for (p = "CASEFLIP: "; *p; p++) *dst++ = *p;
    fmt_u16(num, flipped);
    for (p = num; *p; p++) *dst++ = *p;
    for (p = " chars inverted"; *p; p++) *dst++ = *p;
    *dst = 0;
}

int se_main(void)
{
    char *s = se_active_line();
    unsigned int len = se_active_len();
    unsigned int i, flipped = 0;
    char msg[40];

    for (i = 0; i < len && s[i]; i++) {
        if (s[i] >= 'a' && s[i] <= 'z') {
            s[i] = (char)(s[i] - 32);
            flipped++;
        } else if (s[i] >= 'A' && s[i] <= 'Z') {
            s[i] = (char)(s[i] + 32);
            flipped++;
        }
    }

    build_msg(msg, flipped);
    se_set_status(msg);
    return flipped > 0 ? SE_RET_LINE_DIRTY : SE_RET_OK;
}

int se_about(void)
{
    se_set_status("CASEFLIP v1.0.0 - C -mprl Plugin");
    return SE_RET_OK;
}

int se_config(void)
{
    return SE_RET_OK;
}
