/* QSORT.C - Pointer-based recursive QuickSort and binary search. */

#include <stdio.h>

int data[12];
int swaps;

int qsort_ptr(int *lo, int *hi) {
    int *i;
    int *j;
    int piv;
    int t;
    if (lo >= hi) return 0;
    piv = *(lo + ((hi - lo) >> 1));
    i = lo;
    j = hi;
    while (i <= j) {
        while (*i < piv) i++;
        while (*j > piv) j--;
        if (i <= j) {
            t = *i;
            *i = *j;
            *j = t;
            swaps++;
            i++;
            j--;
        }
    }
    if (lo < j) qsort_ptr(lo, j);
    if (i < hi) qsort_ptr(i, hi);
    return 0;
}

int bsearch_ptr(int *base, int n, int key) {
    int *lo;
    int *hi;
    int *mid;
    lo = base;
    hi = base + n - 1;
    while (lo <= hi) {
        mid = lo + ((hi - lo) >> 1);
        if (*mid == key) return mid - base;
        if (*mid < key) lo = mid + 1;
        else hi = mid - 1;
    }
    return -1;
}

int main(void) {
    int i;
    int sum;
    int idx;
    data[0] = 55;  data[1] = 12;  data[2] = 89;  data[3] = 3;
    data[4] = 44;  data[5] = 71;  data[6] = 19;  data[7] = 96;
    data[8] = 28;  data[9] = 63;  data[10] = 7;  data[11] = 37;
    swaps = 0;
    qsort_ptr(data, data + 11);
    sum = 0;
    for (i = 0; i < 12; i++) {
        sum = sum + data[i] * (i + 1);
    }
    idx = bsearch_ptr(data, 12, 63);
    puts("QSORT_OK");
    print_int(data[0]);
    putchar(' ');
    print_int(data[11]);
    putchar(' ');
    print_int(idx);
    putchar(' ');
    print_int(sum);
    putchar(10);
    return 0;
}
