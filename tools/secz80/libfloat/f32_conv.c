/* f32_conv.c - Hand-tuned Z80 int <-> IEEE-754 f32_t, neg, abs */
#include <float32.h>

__naked f32_t f32_from_int(int v)
{
#asm
	LD	HL, 2
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	LD	A, H
	OR	L
	JR	NZ, _fi2f_nz
	LD	DE, 0
	RET
_fi2f_nz:
	LD	C, 0
	BIT	7, H
	JR	Z, _fi2f_pos
	LD	C, 080H
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
_fi2f_pos:
	LD	A, H
	OR	A
	JR	NZ, _fi2f_16
	LD	A, L
	LD	B, 134
	OR	A
	JP	M, _fi2f_p8
_fi2f_l8:
	DEC	B
	ADD	A, A
	JP	P, _fi2f_l8
_fi2f_p8:
	LD	E, A
	LD	HL, 0
	JR	_fi2f_pk
_fi2f_16:
	LD	B, 142
	BIT	7, H
	JR	NZ, _fi2f_p16
_fi2f_l16:
	ADD	HL, HL
	DEC	B
	BIT	7, H
	JR	Z, _fi2f_l16
_fi2f_p16:
	LD	E, H
	LD	H, L
	LD	L, 0
_fi2f_pk:
	SLA	E
	SRL	B
	RR	E
	LD	A, B
	OR	C
	LD	D, A
	RET
#endasm
}

__naked int f32_to_int(f32_t a)
{
#asm
	LD	HL, 2
	ADD	HL, SP
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	H, B
	LD	L, C
	LD	A, D
	AND	080H
	LD	C, A
	SLA	E
	RL	D
	SCF
	RR	E
	LD	A, D
	SUB	127
	JR	C, _ff2i_z
	CP	16
	JR	NC, _ff2i_big
	CP	8
	JR	NC, _ff2i_mid
	LD	B, A
	LD	A, 7
	SUB	B
	LD	L, E
	LD	H, 0
	JR	Z, _ff2i_sgn
	LD	B, A
_ff2i_s1:
	SRL	L
	DJNZ	_ff2i_s1
	JR	_ff2i_sgn
_ff2i_mid:
	LD	L, H
	LD	H, E
	LD	B, A
	LD	A, 15
	SUB	B
	JR	Z, _ff2i_sgn
	LD	B, A
_ff2i_s2:
	SRL	H
	RR	L
	DJNZ	_ff2i_s2
	JR	_ff2i_sgn
_ff2i_big:
	CP	31
	JR	NC, _ff2i_z
	SUB	15
	LD	B, A
_ff2i_s3:
	SLA	L
	RL	H
	RL	E
	DJNZ	_ff2i_s3
	LD	L, H
	LD	H, E
_ff2i_sgn:
	BIT	7, C
	RET	Z
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
	RET
_ff2i_z:
	LD	HL, 0
	RET
#endasm
}

__naked f32_t f32_neg(f32_t a)
{
#asm
	LD	HL, 2
	ADD	HL, SP
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	A, D
	AND	07FH
	OR	E
	OR	B
	OR	C
	JR	Z, _fneg_z
	LD	A, D
	XOR	080H
	LD	D, A
	LD	H, B
	LD	L, C
	RET
_fneg_z:
	LD	DE, 0
	LD	H, D
	LD	L, E
	RET
#endasm
}

__naked f32_t f32_abs(f32_t a)
{
#asm
	LD	HL, 2
	ADD	HL, SP
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	A, (HL)
	AND	07FH
	LD	D, A
	LD	H, B
	LD	L, C
	RET
#endasm
}

__naked f32_t fabs(f32_t a)
{
#asm
	JP	_f32_abs
#endasm
}
