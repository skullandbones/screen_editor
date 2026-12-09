/* LZ77.C - Run-length encoder and decoder round-trip for SECZ80. */

#include <stdio.h>

char rle_out[48];
char rle_dec[48];

int rle_enc(char *in, char *out) {
    int i;
    int o;
    int run;
    int ch;
    i = 0;
    o = 0;
    while (in[i]) {
        ch = in[i];
        run = 1;
        while (in[i + run] == ch && run < 9) {
            run++;
        }
        out[o++] = '0' + run;
        out[o++] = ch;
        i += run;
    }
    out[o] = 0;
    return o;
}

int rle_unpack(char *in, char *out) {
    int i;
    int o;
    int n;
    int ch;
    i = 0;
    o = 0;
    while (in[i]) {
        n = in[i++] - '0';
        ch = in[i++];
        while (n > 0) {
            out[o++] = ch;
            n--;
        }
    }
    out[o] = 0;
    return o;
}

int main(void) {
    char *src;
    int elen;
    int dlen;
    int i;
    int ok;
    src = "AAABBBCCCCDDDDDDEEEEFFFFZ";
    elen = rle_enc(src, rle_out);
    dlen = rle_unpack(rle_out, rle_dec);
    ok = 1;
    for (i = 0; src[i] || rle_dec[i]; i++) {
        if (src[i] != rle_dec[i]) ok = 0;
    }
    puts("RLE_OK");
    puts(rle_out);
    print_int(elen);
    putchar(' ');
    print_int(dlen);
    putchar(' ');
    print_int(ok);
    putchar(10);
    return 0;
}
