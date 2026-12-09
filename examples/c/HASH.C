/* HASH.C - Open-addressed linear-probing hash table for SECZ80. */

#include <stdio.h>

#define HCAP 16

char *ht_keys[16];
int ht_vals[16];
int ht_used[16];
int collisions;

int str_eq(char *a, char *b) {
    while (*a && *b) {
        if (*a != *b) return 0;
        a++;
        b++;
    }
    return (*a == *b) ? 1 : 0;
}

int djb2(char *s) {
    unsigned int h;
    h = 5381;
    while (*s) {
        h = ((h << 5) + h) ^ (*s & 0xFF);
        s++;
    }
    return h & (HCAP - 1);
}

int ht_put(char *k, int v) {
    int idx;
    idx = djb2(k);
    while (ht_used[idx]) {
        if (str_eq(ht_keys[idx], k)) {
            ht_vals[idx] = v;
            return idx;
        }
        collisions++;
        idx = (idx + 1) & (HCAP - 1);
    }
    ht_used[idx] = 1;
    ht_keys[idx] = k;
    ht_vals[idx] = v;
    return idx;
}

int ht_get(char *k) {
    int idx;
    int n;
    idx = djb2(k);
    for (n = 0; n < HCAP; n++) {
        if (!ht_used[idx]) return -1;
        if (str_eq(ht_keys[idx], k)) return ht_vals[idx];
        idx = (idx + 1) & (HCAP - 1);
    }
    return -1;
}

int main(void) {
    int i;
    int s;
    for (i = 0; i < HCAP; i++) ht_used[i] = 0;
    collisions = 0;
    ht_put("Z80", 80);
    ht_put("CPM", 22);
    ht_put("SE", 100);
    ht_put("RC2014", 2014);
    ht_put("BIOS", 300);
    ht_put("BDOS", 5);
    ht_put("CCP", 208);
    ht_put("PRL", 32);
    ht_put("SE", 101); /* overwrite existing key */
    s = ht_get("Z80") + ht_get("SE") + ht_get("RC2014")
        + ht_get("PRL") + ht_get("MISSING");
    puts("HASH_OK");
    print_int(s);
    putchar(' ');
    print_int(collisions);
    putchar(' ');
    print_int(ht_get("BDOS"));
    putchar(10);
    return 0;
}
