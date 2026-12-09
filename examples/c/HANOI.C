/* HANOI.C - Recursive Towers of Hanoi solver (5 disks) for SECZ80. */

#include <stdio.h>

int moves;
int mhash;
int peg_cnt[3];

int move_disk(int n, int frm, int to, int aux) {
    if (n == 0) return 0;
    move_disk(n - 1, frm, aux, to);
    peg_cnt[frm]--;
    peg_cnt[to]++;
    moves++;
    mhash = (mhash * 7 + n * 16 + frm * 4 + to) & 0x7FFF;
    move_disk(n - 1, aux, to, frm);
    return 0;
}

int main(void) {
    moves = 0;
    mhash = 1;
    peg_cnt[0] = 5;
    peg_cnt[1] = 0;
    peg_cnt[2] = 0;
    move_disk(5, 0, 2, 1);
    puts("HANOI_OK");
    print_int(moves);
    putchar(' ');
    print_int(peg_cnt[0]);
    putchar(' ');
    print_int(peg_cnt[2]);
    putchar(' ');
    print_hex(mhash);
    putchar(10);
    return 0;
}
