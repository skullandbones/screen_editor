/* FORTH.C - Mini Forth stack virtual machine with loops for SECZ80. */

#include <stdio.h>

#define OP_HALT 0
#define OP_PUSH 1
#define OP_DUP  2
#define OP_SWAP 3
#define OP_OVER 4
#define OP_ADD  5
#define OP_SUB  6
#define OP_MUL  7
#define OP_JZ   8
#define OP_JMP  9

int prog[32];
int vm_stk[16];
int vm_sp;
int vm_steps;

int run_vm(void) {
    int ip;
    int op;
    int a;
    int b;
    ip = 0;
    vm_sp = 0;
    vm_steps = 0;
    while (1) {
        op = prog[ip++];
        vm_steps++;
        if (op == OP_HALT) break;
        else if (op == OP_PUSH) {
            vm_stk[vm_sp++] = prog[ip++];
        } else if (op == OP_DUP) {
            vm_stk[vm_sp] = vm_stk[vm_sp - 1];
            vm_sp++;
        } else if (op == OP_SWAP) {
            a = vm_stk[vm_sp - 1];
            vm_stk[vm_sp - 1] = vm_stk[vm_sp - 2];
            vm_stk[vm_sp - 2] = a;
        } else if (op == OP_OVER) {
            vm_stk[vm_sp] = vm_stk[vm_sp - 2];
            vm_sp++;
        } else if (op == OP_ADD) {
            b = vm_stk[--vm_sp];
            a = vm_stk[--vm_sp];
            vm_stk[vm_sp++] = a + b;
        } else if (op == OP_SUB) {
            b = vm_stk[--vm_sp];
            a = vm_stk[--vm_sp];
            vm_stk[vm_sp++] = a - b;
        } else if (op == OP_MUL) {
            b = vm_stk[--vm_sp];
            a = vm_stk[--vm_sp];
            vm_stk[vm_sp++] = a * b;
        } else if (op == OP_JZ) {
            a = prog[ip++];
            b = vm_stk[--vm_sp];
            if (b == 0) ip = a;
        } else if (op == OP_JMP) {
            ip = prog[ip];
        }
    }
    return vm_stk[vm_sp - 1];
}

int main(void) {
    int res;
    /* Compute 6! = 720: stack starts [acc=1, n=6] */
    prog[0]  = OP_PUSH; prog[1]  = 1;     /* acc = 1 */
    prog[2]  = OP_PUSH; prog[3]  = 6;     /* n = 6 */
    /* loop @4: DUP, JZ 19 */
    prog[4]  = OP_DUP;
    prog[5]  = OP_JZ;   prog[6]  = 19;
    /* SWAP, OVER, MUL, SWAP, PUSH 1, SUB, JMP 4 */
    prog[7]  = OP_SWAP;
    prog[8]  = OP_OVER;
    prog[9]  = OP_MUL;
    prog[10] = OP_SWAP;
    prog[11] = OP_PUSH; prog[12] = 1;
    prog[13] = OP_SUB;
    prog[14] = OP_JMP;  prog[15] = 4;
    prog[16] = OP_HALT; prog[17] = 0; prog[18] = 0;
    /* done @19: [acc, 0] -> SWAP -> top is acc */
    prog[19] = OP_SWAP;
    prog[20] = OP_HALT;
    res = run_vm();
    puts("FORTH_OK");
    print_int(res);
    putchar(' ');
    print_int(vm_steps);
    putchar(10);
    return 0;
}
