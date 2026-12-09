/* BASE64.C - Base64 encoder and decoder round-trip for SECZ80. */

#include <stdio.h>

char b64_enc[32];
char b64_dec[32];

int b64_val(int c) {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

int b64_encode(char *in, int len, char *out) {
    char *tbl;
    int i;
    int o;
    int b0;
    int b1;
    int b2;
    tbl = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
          "abcdefghijklmnopqrstuvwxyz"
          "0123456789+/";
    i = 0;
    o = 0;
    while (i < len) {
        b0 = in[i++] & 0xFF;
        b1 = (i < len) ? (in[i++] & 0xFF) : -1;
        b2 = (i < len) ? (in[i++] & 0xFF) : -1;
        out[o++] = tbl[b0 >> 2];
        if (b1 < 0) {
            out[o++] = tbl[(b0 & 3) << 4];
            out[o++] = '=';
            out[o++] = '=';
        } else {
            out[o++] = tbl[((b0 & 3) << 4) | (b1 >> 4)];
            if (b2 < 0) {
                out[o++] = tbl[(b1 & 15) << 2];
                out[o++] = '=';
            } else {
                out[o++] = tbl[((b1 & 15) << 2) | (b2 >> 6)];
                out[o++] = tbl[b2 & 63];
            }
        }
    }
    out[o] = 0;
    return o;
}

int b64_decode(char *in, char *out) {
    int i;
    int o;
    int v0;
    int v1;
    int v2;
    int v3;
    i = 0;
    o = 0;
    while (in[i]) {
        v0 = b64_val(in[i]);
        v1 = b64_val(in[i + 1]);
        v2 = b64_val(in[i + 2]);
        v3 = b64_val(in[i + 3]);
        out[o++] = ((v0 << 2) | (v1 >> 4)) & 0xFF;
        if (v2 >= 0) out[o++] = (((v1 & 15) << 4) | (v2 >> 2)) & 0xFF;
        if (v3 >= 0) out[o++] = (((v2 & 3) << 6) | v3) & 0xFF;
        i += 4;
    }
    out[o] = 0;
    return o;
}

int main(void) {
    char *src;
    int elen;
    int dlen;
    src = "Z80_CPM_SE!";
    elen = b64_encode(src, 11, b64_enc);
    dlen = b64_decode(b64_enc, b64_dec);
    puts("B64_OK");
    puts(b64_enc);
    puts(b64_dec);
    print_int(elen);
    putchar(' ');
    print_int(dlen);
    putchar(10);
    return 0;
}
