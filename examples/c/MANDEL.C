/* MANDEL.C - 16-bit fixed-point ASCII Mandelbrot (SCALE=32) for SECZ80. */

#include <stdio.h>

#define SCALE 32
#define MAXIT 10

int max_iter;
int total_iter;

int m_iter(int cr, int ci) {
    int zr;
    int zi;
    int zr2;
    int zi2;
    int t;
    int it;
    zr = 0;
    zi = 0;
    it = 0;
    while (it < max_iter) {
        zr2 = (zr * zr) / SCALE;
        zi2 = (zi * zi) / SCALE;
        if (zr2 + zi2 > 4 * SCALE) break;
        t = zr2 - zi2 + cr;
        zi = (2 * zr * zi) / SCALE + ci;
        zr = t;
        it++;
    }
    return it;
}

int main(void) {
    char *pal;
    int py;
    int px;
    int cr;
    int ci;
    int it;
    pal = " .:-=+*#%@!";
    max_iter = MAXIT;
    total_iter = 0;
    for (py = 0; py < 8; py++) {
        ci = -36 + py * 10;
        for (px = 0; px < 16; px++) {
            cr = -66 + px * 6;
            it = m_iter(cr, ci);
            total_iter = total_iter + it;
            putchar(pal[it]);
        }
        putchar(10);
    }
    puts("MANDEL_OK");
    print_int(max_iter);
    putchar(' ');
    print_int(total_iter);
    putchar(10);
    return 0;
}
