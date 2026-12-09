/* CRC16.C - CRC-16 CCITT and RC4 stream cipher round-trip for SECZ80. */

#include <stdio.h>

char rc4_s[64];
char msg[16];
char enc[16];
char dec[16];

int crc16_buf(char *buf, int len) {
    unsigned int crc;
    int i;
    int b;
    int ch;
    crc = 0xFFFF;
    for (i = 0; i < len; i++) {
        ch = buf[i] & 0xFF;
        crc = crc ^ (ch << 8);
        for (b = 0; b < 8; b++) {
            if (crc & 0x8000) {
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF;
            } else {
                crc = (crc << 1) & 0xFFFF;
            }
        }
    }
    return crc;
}

int rc4_init(char *key, int klen) {
    int i;
    int j;
    int t;
    for (i = 0; i < 64; i++) {
        rc4_s[i] = i;
    }
    j = 0;
    for (i = 0; i < 64; i++) {
        j = (j + (rc4_s[i] & 0x3F) + (key[i % klen] & 0xFF)) & 0x3F;
        t = rc4_s[i];
        rc4_s[i] = rc4_s[j];
        rc4_s[j] = t;
    }
    return 0;
}

int rc4_crypt(char *src, char *dst, int len) {
    int i;
    int j;
    int k;
    int t;
    int ks;
    i = 0;
    j = 0;
    for (k = 0; k < len; k++) {
        i = (i + 1) & 0x3F;
        j = (j + (rc4_s[i] & 0x3F)) & 0x3F;
        t = rc4_s[i];
        rc4_s[i] = rc4_s[j];
        rc4_s[j] = t;
        ks = rc4_s[((rc4_s[i] & 0x3F) + (rc4_s[j] & 0x3F)) & 0x3F] & 0x3F;
        dst[k] = (src[k] ^ ks) & 0xFF;
    }
    return 0;
}

int main(void) {
    char *plain;
    char *key;
    int i;
    int c_orig;
    int c_enc;
    int c_dec;
    int match;
    plain = "Z80_RC2014_ROCKS";
    key = "SECOM";
    for (i = 0; i < 16; i++) {
        msg[i] = plain[i];
    }
    c_orig = crc16_buf(msg, 16);
    rc4_init(key, 5);
    rc4_crypt(msg, enc, 16);
    c_enc = crc16_buf(enc, 16);
    rc4_init(key, 5);
    rc4_crypt(enc, dec, 16);
    c_dec = crc16_buf(dec, 16);
    match = 1;
    for (i = 0; i < 16; i++) {
        if (dec[i] != msg[i]) match = 0;
    }
    puts("CRC16_OK");
    print_hex(c_orig);
    putchar(' ');
    print_hex(c_enc);
    putchar(' ');
    print_hex(c_dec);
    putchar(' ');
    print_int(match);
    putchar(10);
    return 0;
}
