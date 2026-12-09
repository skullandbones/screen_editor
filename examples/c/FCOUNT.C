/* FCOUNT.C - CP/M BDOS file line and byte counter reading SIEVE.C. */

#include <stdio.h>
#include <cpm.h>

char fcb[36];
char dma[128];

int main(void) {
    char *fn;
    int i;
    int lines;
    int bytes;
    int done;
    int ch;
    for (i = 0; i < 36; i++) fcb[i] = 0;
    fn = "SIEVE   C  ";
    for (i = 0; i < 11; i++) fcb[i + 1] = fn[i];
    if ((bdos(15, fcb) & 0xFF) == 0xFF) {
        puts("FCOUNT_ERR");
        return 1;
    }
    bdos(26, dma);
    lines = 0;
    bytes = 0;
    done = 0;
    while (!done) {
        if ((bdos(20, fcb) & 0xFF) != 0) break;
        for (i = 0; i < 128; i++) {
            ch = dma[i] & 0xFF;
            if (ch == 26) {
                done = 1;
                break;
            }
            bytes++;
            if (ch == 10) lines++;
        }
    }
    bdos(16, fcb);
    puts("FCOUNT_OK");
    print_int(lines);
    putchar(' ');
    print_int(bytes);
    putchar(10);
    return 0;
}
