/* BFVM.C - Brainfuck virtual machine executing HI_Z80! for SECZ80. */

#include <stdio.h>

char tape[32];
int dp;
int ops;

int run_bf(char *code) {
    int ip;
    int depth;
    int c;
    dp = 0;
    ops = 0;
    ip = 0;
    while (code[ip]) {
        c = code[ip];
        ops++;
        if (c == '>') {
            dp++;
        } else if (c == '<') {
            dp--;
        } else if (c == '+') {
            tape[dp] = (tape[dp] + 1) & 0xFF;
        } else if (c == '-') {
            tape[dp] = (tape[dp] - 1) & 0xFF;
        } else if (c == '.') {
            putchar(tape[dp] & 0xFF);
        } else if (c == '[') {
            if ((tape[dp] & 0xFF) == 0) {
                depth = 1;
                while (depth > 0) {
                    ip++;
                    if (code[ip] == '[') depth++;
                    else if (code[ip] == ']') depth--;
                }
            }
        } else if (c == ']') {
            if ((tape[dp] & 0xFF) != 0) {
                depth = 1;
                while (depth > 0) {
                    ip--;
                    if (code[ip] == ']') depth++;
                    else if (code[ip] == '[') depth--;
                }
            }
        }
        ip++;
    }
    return ops;
}

int main(void) {
    int i;
    int n;
    for (i = 0; i < 32; i++) {
        tape[i] = 0;
    }
    /* Prints "HI_Z80!" (72,73,95,90,56,48,33) */
    n = run_bf(
        "++++++++[>+++++++++<-]>."
        "+."
        ">++++++++[>++++++++++++<-]>-."
        "-----."
        ">+++++++[>++++++++<-]>."
        "--------."
        ">+++[>+++++++++++<-]>."
    );
    putchar(10);
    puts("BFVM_OK");
    print_int(n);
    putchar(' ');
    print_int(dp);
    putchar(10);
    return 0;
}
