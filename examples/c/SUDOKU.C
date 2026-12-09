/* SUDOKU.C - 4x4 Shidoku recursive backtracking solver for SECZ80. */

#include <stdio.h>

char board[16];
int tries;

int can_put(int pos, int d) {
    int r;
    int c;
    int br;
    int bc;
    int i;
    int j;
    r = pos >> 2;
    c = pos & 3;
    for (i = 0; i < 4; i++) {
        if (board[r * 4 + i] == d) return 0;
        if (board[i * 4 + c] == d) return 0;
    }
    br = r & 2;
    bc = c & 2;
    for (i = 0; i < 2; i++) {
        for (j = 0; j < 2; j++) {
            if (board[(br + i) * 4 + (bc + j)] == d) return 0;
        }
    }
    return 1;
}

int solve(int pos) {
    int d;
    if (pos == 16) return 1;
    if (board[pos] != 0) return solve(pos + 1);
    for (d = 1; d <= 4; d++) {
        tries++;
        if (can_put(pos, d)) {
            board[pos] = d;
            if (solve(pos + 1)) return 1;
            board[pos] = 0;
        }
    }
    return 0;
}

int main(void) {
    int i;
    int ok;
    int h;
    for (i = 0; i < 16; i++) board[i] = 0;
    /* Unique 4x4 puzzle:
       1 . . 4
       . . 1 .
       . 4 . .
       2 . . 3 */
    board[0]  = 1; board[3]  = 4;
    board[6]  = 1;
    board[9]  = 4;
    board[12] = 2; board[15] = 3;
    tries = 0;
    ok = solve(0);
    h = 0;
    for (i = 0; i < 16; i++) {
        putchar('0' + board[i]);
        if ((i & 3) == 3) putchar(10);
        h = (h * 5 + board[i]) & 0x7FFF;
    }
    puts("SUDOKU_OK");
    print_int(ok);
    putchar(' ');
    print_int(tries);
    putchar(' ');
    print_hex(h);
    putchar(10);
    return 0;
}
