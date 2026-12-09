/* INLASM.C - Inline #asm..#endasm Z80 assembly demo for SECZ80.PRL. */

#include <stdio.h>

int asm_val;

int fast_rot_add(void) {
#asm
    LD HL, 01234H
    ADD HL, HL
    LD (_asm_val), HL
#endasm
    return asm_val;
}

int main(void) {
    int r;
    asm_val = 0;
    r = fast_rot_add();
    puts("INLASM_OK");
    print_hex(r);
    putchar(' ');
    print_hex(asm_val);
    putchar(10);
    return 0;
}
