/* ROMAN.C - Roman numeral encoder and decoder round-trip for SECZ80. */

#include <stdio.h>

int r_vals[13];
char *r_syms[13];
char r_buf[24];

int init_rom(void) {
    r_vals[0]  = 1000; r_syms[0]  = "M";
    r_vals[1]  = 900;  r_syms[1]  = "CM";
    r_vals[2]  = 500;  r_syms[2]  = "D";
    r_vals[3]  = 400;  r_syms[3]  = "CD";
    r_vals[4]  = 100;  r_syms[4]  = "C";
    r_vals[5]  = 90;   r_syms[5]  = "XC";
    r_vals[6]  = 50;   r_syms[6]  = "L";
    r_vals[7]  = 40;   r_syms[7]  = "XL";
    r_vals[8]  = 10;   r_syms[8]  = "X";
    r_vals[9]  = 9;    r_syms[9]  = "IX";
    r_vals[10] = 5;    r_syms[10] = "V";
    r_vals[11] = 4;    r_syms[11] = "IV";
    r_vals[12] = 1;    r_syms[12] = "I";
    return 0;
}

int to_roman(int n, char *out) {
    int i;
    int o;
    char *s;
    o = 0;
    for (i = 0; i < 13; i++) {
        while (n >= r_vals[i]) {
            s = r_syms[i];
            while (*s) {
                out[o++] = *s++;
            }
            n -= r_vals[i];
        }
    }
    out[o] = 0;
    return o;
}

int r_digit(int c) {
    return (c == 'M') ? 1000 :
           (c == 'D') ? 500 :
           (c == 'C') ? 100 :
           (c == 'L') ? 50 :
           (c == 'X') ? 10 :
           (c == 'V') ? 5 :
           (c == 'I') ? 1 : 0;
}

int from_roman(char *s) {
    int total;
    int v1;
    int v2;
    total = 0;
    while (*s) {
        v1 = r_digit(*s);
        v2 = r_digit(*(s + 1));
        if (v1 < v2) {
            total += v2 - v1;
            s += 2;
        } else {
            total += v1;
            s++;
        }
    }
    return total;
}

int main(void) {
    int a;
    int b;
    int c;
    init_rom();
    to_roman(1984, r_buf);
    puts(r_buf);
    a = from_roman(r_buf);
    to_roman(2026, r_buf);
    puts(r_buf);
    b = from_roman(r_buf);
    to_roman(3999, r_buf);
    puts(r_buf);
    c = from_roman(r_buf);
    puts("ROMAN_OK");
    print_int(a);
    putchar(' ');
    print_int(b);
    putchar(' ');
    print_int(c);
    putchar(10);
    return 0;
}
