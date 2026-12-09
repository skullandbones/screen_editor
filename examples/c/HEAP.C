/* HEAP.C - Binary min-heap priority queue and HeapSort for SECZ80. */

#include <stdio.h>

int hp[16];
int hsz;
int sifts;

int h_push(int v) {
    int i;
    int p;
    int t;
    i = hsz++;
    hp[i] = v;
    while (i > 0) {
        p = (i - 1) >> 1;
        if (hp[p] <= hp[i]) break;
        t = hp[p];
        hp[p] = hp[i];
        hp[i] = t;
        i = p;
        sifts++;
    }
    return 0;
}

int sift_dn(int i) {
    int l;
    int r;
    int sm;
    int t;
    while (1) {
        l = (i << 1) + 1;
        r = l + 1;
        sm = i;
        if (l < hsz && hp[l] < hp[sm]) sm = l;
        if (r < hsz && hp[r] < hp[sm]) sm = r;
        if (sm == i) break;
        t = hp[i];
        hp[i] = hp[sm];
        hp[sm] = t;
        i = sm;
        sifts++;
    }
    return 0;
}

int h_pop(void) {
    int top;
    top = hp[0];
    hsz--;
    if (hsz > 0) {
        hp[0] = hp[hsz];
        sift_dn(0);
    }
    return top;
}

int main(void) {
    int i;
    int v;
    int prev;
    int sorted;
    int sum;
    hsz = 0;
    sifts = 0;
    h_push(47); h_push(12); h_push(88); h_push(5);
    h_push(31); h_push(99); h_push(19); h_push(64);
    h_push(2);  h_push(53); h_push(27); h_push(75);
    prev = -1;
    sorted = 1;
    sum = 0;
    for (i = 0; i < 12; i++) {
        v = h_pop();
        if (v < prev) sorted = 0;
        prev = v;
        sum = sum + v * (i + 1);
    }
    puts("HEAP_OK");
    print_int(sorted);
    putchar(' ');
    print_int(prev);
    putchar(' ');
    print_int(sifts);
    putchar(' ');
    print_int(sum);
    putchar(10);
    return 0;
}
