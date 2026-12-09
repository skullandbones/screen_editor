/* SIEVE.C - Sieve of Eratosthenes primes <= 200 and twin primes. */

#include <stdio.h>

#define LIMIT 200

char comp[201];
int pcount;
int twins;

int mark(int p) {
    int m;
    m = p * p;
    while (m <= LIMIT) {
        comp[m] = 1;
        m += p;
    }
    return 0;
}

int main(void) {
    int i;
    int prev;
    for (i = 0; i <= LIMIT; i++) {
        comp[i] = 0;
    }
    for (i = 2; i * i <= LIMIT; i++) {
        if (!comp[i]) {
            mark(i);
        }
    }
    pcount = 0;
    twins = 0;
    prev = 0;
    for (i = 2; i <= LIMIT; i++) {
        if (comp[i]) {
            continue;
        }
        pcount++;
        if (i - prev == 2) {
            twins++;
        }
        prev = i;
    }
    puts("SIEVE_OK");
    print_int(pcount);
    putchar(' ');
    print_int(twins);
    putchar(' ');
    print_int(prev);
    putchar(10);
    return 0;
}
