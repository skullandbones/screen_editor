/*
 * setjmp.h - Non-Local Jumps (SP, IX, IY, BC, PC) for SECZ80 LIBC.LIB
 */
#ifndef _CZ80_SETJMP_H
#define _CZ80_SETJMP_H

typedef unsigned int jmp_buf[5];

int  setjmp(jmp_buf env);
void longjmp(jmp_buf env, int val);

#endif
