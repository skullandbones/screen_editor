/* TICTAC.C - Minimax Tic-Tac-Toe AI solver for SECZ80. */

#include <stdio.h>

char ttt[9];
int nodes;

int winner(void) {
    int i;
    for (i = 0; i < 3; i++) {
        if (ttt[i * 3] && ttt[i * 3] == ttt[i * 3 + 1]
            && ttt[i * 3] == ttt[i * 3 + 2]) return ttt[i * 3];
        if (ttt[i] && ttt[i] == ttt[i + 3]
            && ttt[i] == ttt[i + 6]) return ttt[i];
    }
    if (ttt[0] && ttt[0] == ttt[4] && ttt[0] == ttt[8]) return ttt[0];
    if (ttt[2] && ttt[2] == ttt[4] && ttt[2] == ttt[6]) return ttt[2];
    return 0;
}

int minimax(int turn) {
    int w;
    int i;
    int best;
    int sc;
    int moved;
    nodes++;
    w = winner();
    if (w == 1) return 10;
    if (w == 2) return -10;
    best = (turn == 1) ? -99 : 99;
    moved = 0;
    for (i = 0; i < 9; i++) {
        if (ttt[i] == 0) {
            moved = 1;
            ttt[i] = turn;
            sc = minimax(turn == 1 ? 2 : 1);
            ttt[i] = 0;
            if (turn == 1) {
                if (sc > best) best = sc;
            } else {
                if (sc < best) best = sc;
            }
        }
    }
    return moved ? best : 0;
}

int main(void) {
    int i;
    int best_mv;
    int best_sc;
    int sc;
    for (i = 0; i < 9; i++) ttt[i] = 0;
    /* X=1 at (0,0) and (2,2), O=2 at (0,2) and (1,0): X to move! */
    ttt[0] = 1;
    ttt[2] = 2;
    ttt[3] = 2;
    ttt[8] = 1;
    nodes = 0;
    best_mv = -1;
    best_sc = -99;
    for (i = 0; i < 9; i++) {
        if (ttt[i] == 0) {
            ttt[i] = 1;
            sc = minimax(2);
            ttt[i] = 0;
            if (sc > best_sc) {
                best_sc = sc;
                best_mv = i;
            }
        }
    }
    puts("TTT_OK");
    print_int(best_mv);
    putchar(' ');
    print_int(best_sc);
    putchar(' ');
    print_int(nodes);
    putchar(10);
    return 0;
}
