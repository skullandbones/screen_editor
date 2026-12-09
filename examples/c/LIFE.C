/* LIFE.C - Conway's Game of Life (12x6 toroidal grid) for SECZ80. */

#include <stdio.h>

#define W 12
#define H 6
#define SZ 72

char cur[72];
char nxt[72];
int gen;
int alive;

int wrap_x(int x) {
    if (x < 0) return W - 1;
    if (x >= W) return 0;
    return x;
}

int wrap_y(int y) {
    if (y < 0) return H - 1;
    if (y >= H) return 0;
    return y;
}

int count_nb(int x, int y) {
    int dx;
    int dy;
    int nx;
    int ny;
    int c;
    c = 0;
    for (dy = -1; dy <= 1; dy++) {
        for (dx = -1; dx <= 1; dx++) {
            if (dx != 0 || dy != 0) {
                nx = wrap_x(x + dx);
                ny = wrap_y(y + dy);
                if (cur[ny * W + nx]) {
                    c++;
                }
            }
        }
    }
    return c;
}

int step(void) {
    int x;
    int y;
    int idx;
    int nb;
    int a;
    a = 0;
    for (y = 0; y < H; y++) {
        for (x = 0; x < W; x++) {
            idx = y * W + x;
            nb = count_nb(x, y);
            if (cur[idx]) {
                if (nb == 2 || nb == 3) {
                    nxt[idx] = 1;
                    a++;
                } else {
                    nxt[idx] = 0;
                }
            } else {
                if (nb == 3) {
                    nxt[idx] = 1;
                    a++;
                } else {
                    nxt[idx] = 0;
                }
            }
        }
    }
    for (idx = 0; idx < SZ; idx++) {
        cur[idx] = nxt[idx];
    }
    gen++;
    alive = a;
    return a;
}

int main(void) {
    int i;
    int y;
    int x;
    int hash;
    for (i = 0; i < SZ; i++) {
        cur[i] = 0;
    }
    /* Glider at (1,0) */
    cur[0 * W + 2] = 1;
    cur[1 * W + 3] = 1;
    cur[2 * W + 1] = 1;
    cur[2 * W + 2] = 1;
    cur[2 * W + 3] = 1;
    /* Blinker at (8,2) */
    cur[2 * W + 8] = 1;
    cur[2 * W + 9] = 1;
    cur[2 * W + 10] = 1;

    gen = 0;
    alive = 8;
    for (i = 0; i < 4; i++) {
        step();
    }

    hash = 0;
    for (y = 0; y < H; y++) {
        for (x = 0; x < W; x++) {
            if (cur[y * W + x]) {
                putchar('#');
                hash = hash + (y * W + x + 1);
            } else {
                putchar('.');
            }
        }
        putchar(10);
    }
    puts("LIFE_OK");
    print_int(gen);
    putchar(' ');
    print_int(alive);
    putchar(' ');
    print_int(hash);
    putchar(10);
    return 0;
}
