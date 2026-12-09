/* RPN.C - Reverse Polish Notation expression evaluator for SECZ80. */

#include <stdio.h>

int stk[16];
int sp;

int push_v(int v) {
    stk[sp] = v;
    sp++;
    return v;
}

int pop_v(void) {
    sp--;
    return stk[sp];
}

int eval_rpn(char *s) {
    int a;
    int b;
    int num;
    int ch;
    sp = 0;
    while (*s) {
        ch = *s;
        if (ch == ' ') {
            s++;
            continue;
        }
        if (ch >= '0' && ch <= '9') {
            num = 0;
            while (*s >= '0' && *s <= '9') {
                num = num * 10 + (*s - '0');
                s++;
            }
            push_v(num);
            continue;
        }
        b = pop_v();
        a = pop_v();
        if (ch == '+') push_v(a + b);
        else if (ch == '-') push_v(a - b);
        else if (ch == '*') push_v(a * b);
        else if (ch == '/') push_v(a / b);
        else if (ch == '%') push_v(a % b);
        else if (ch == '&') push_v(a & b);
        else if (ch == '|') push_v(a | b);
        else if (ch == '^') push_v(a ^ b);
        s++;
    }
    return pop_v();
}

int main(void) {
    int r1;
    int r2;
    int r3;
    r1 = eval_rpn("15 7 1 1 + - / 3 * 2 1 1 + + -");
    r2 = eval_rpn("100 25 + 7 * 13 / 10 %");
    r3 = eval_rpn("240 15 | 85 ^ 127 &");
    puts("RPN_OK");
    print_int(r1);
    putchar(' ');
    print_int(r2);
    putchar(' ');
    print_int(r3);
    putchar(10);
    return 0;
}
