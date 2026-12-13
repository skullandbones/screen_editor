/* f32_cmp.c - Hand-tuned Z80 IEEE-754 single-precision compare (-1, 0, +1) */
#include <float32.h>

__naked int f32_cmp(f32_t a, f32_t b)
{
#asm
	LD	HL, 5
	ADD	HL, SP
	LD	D, H
	LD	E, L
	INC	DE
	INC	DE
	INC	DE
	INC	DE
	LD	A, (DE)
	LD	C, A
	XOR	(HL)
	JP	M, _fcmp_dsgn
	LD	A, C
	CP	(HL)
	JR	NZ, _fcmp_diff
	LD	B, 3
_fcmp_lp:
	DEC	DE
	DEC	HL
	LD	A, (DE)
	CP	(HL)
	JR	NZ, _fcmp_diff
	DJNZ	_fcmp_lp
	LD	HL, 0
	RET
_fcmp_dsgn:
	LD	A, C
	OR	(HL)
	AND	07FH
	EX	DE, HL
	DEC	HL
	OR	(HL)
	DEC	HL
	OR	(HL)
	DEC	HL
	OR	(HL)
	DEC	HL
	DEC	HL
	OR	(HL)
	DEC	HL
	OR	(HL)
	DEC	HL
	OR	(HL)
	JR	NZ, _fcmp_sgn
	LD	HL, 0
	RET
_fcmp_sgn:
	BIT	7, C
	JR	NZ, _fcmp_neg
_fcmp_pos:
	LD	HL, 1
	RET
_fcmp_diff:
	JR	C, _fcmp_altb
	BIT	7, C
	JR	Z, _fcmp_pos
_fcmp_neg:
	LD	HL, 0FFFFH
	RET
_fcmp_altb:
	BIT	7, C
	JR	NZ, _fcmp_pos
	LD	HL, 0FFFFH
	RET
#endasm
}
