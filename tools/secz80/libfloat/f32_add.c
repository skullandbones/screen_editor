/* f32_add.c - Hand-tuned Z80 IEEE-754 single-precision add and subtract */
#include <float32.h>

static unsigned char f32a_s[8];

__naked f32_t f32_sub(f32_t a, f32_t b)
{
#asm
	LD	HL, 5
	ADD	HL, SP
	LD	A, (HL)
	XOR	080H
	LD	(HL), A
	JP	_f32_add
#endasm
}

__naked f32_t f32_add(f32_t a, f32_t b)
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
	INC	HL
	LD	A, D
	AND	080H
	LD	(_G_f32a_s+5), A
	SLA	E
	RL	D
	SCF
	RR	E
	LD	(_G_f32a_s), BC
	LD	(_G_f32a_s+2), DE
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	A, D
	AND	080H
	LD	(_G_f32a_s+4), A
	LD	HL, _G_f32a_s+5
	XOR	(HL)
	LD	(HL), A
	SLA	E
	RL	D
	SCF
	RR	E
	LD	A, D
	OR	A
	JP	Z, _fadd_az
	LD	A, (_G_f32a_s+3)
	OR	A
	JP	Z, _fadd_ra
	LD	A, D
	CP	0FFH
	JP	Z, _fadd_ainf
	LD	A, (_G_f32a_s+3)
	CP	0FFH
	JP	Z, _fadd_rb
	LD	HL, _G_f32a_s+3
	LD	A, D
	SUB	(HL)
	JR	C, _fadd_swp
	JR	NZ, _fadd_nsw
	DEC	HL
	LD	A, E
	CP	(HL)
	JR	C, _fadd_swp
	JR	NZ, _fadd_d0
	DEC	HL
	LD	A, B
	CP	(HL)
	JR	C, _fadd_swp
	JR	NZ, _fadd_d0
	DEC	HL
	LD	A, C
	CP	(HL)
	JR	C, _fadd_swp
	JR	NZ, _fadd_d0
	LD	A, (_G_f32a_s+5)
	OR	A
	JP	M, _fadd_rz
_fadd_d0:
	XOR	A
_fadd_nsw:
	CP	26
	JP	NC, _fadd_ra
	LD	HL, (_G_f32a_s)
	LD	(_G_f32a_s), BC
	LD	B, A
	LD	A, (_G_f32a_s+2)
	LD	(_G_f32a_s+2), DE
	LD	E, A
	LD	A, B
	JR	_fadd_aln
_fadd_swp:
	LD	A, (_G_f32a_s+5)
	LD	HL, _G_f32a_s+4
	XOR	(HL)
	LD	(HL), A
	LD	A, (_G_f32a_s+3)
	SUB	D
	CP	26
	JP	NC, _fadd_rb
	LD	H, B
	LD	L, C
_fadd_aln:
	LD	D, 0
	OR	A
	JR	Z, _fadd_op
	CP	16
	JR	C, _fadd_a8
	SUB	16
	LD	C, A
	LD	A, L
	OR	A
	LD	D, H
	JR	Z, _fadd_a16z
	SET	0, D
_fadd_a16z:
	LD	L, E
	LD	H, 0
	LD	E, 0
	LD	A, C
_fadd_a8:
	CP	8
	JR	C, _fadd_ab
	SUB	8
	LD	C, A
	LD	A, D
	OR	A
	LD	D, L
	JR	Z, _fadd_a8z
	SET	0, D
_fadd_a8z:
	LD	L, H
	LD	H, E
	LD	E, 0
	LD	A, C
_fadd_ab:
	OR	A
	JR	Z, _fadd_op
	LD	B, A
_fadd_shl:
	SRL	E
	RR	H
	RR	L
	RR	D
	JR	NC, _fadd_shn
	SET	0, D
_fadd_shn:
	DJNZ	_fadd_shl
_fadd_op:
	LD	A, (_G_f32a_s+5)
	OR	A
	JP	M, _fadd_sub
	LD	BC, (_G_f32a_s)
	ADD	HL, BC
	LD	A, (_G_f32a_s+2)
	ADC	A, E
	LD	E, A
	JR	NC, _fadd_rnd
	RR	E
	RR	H
	RR	L
	RR	D
	JR	NC, _fadd_ov1
	SET	0, D
_fadd_ov1:
	LD	A, (_G_f32a_s+3)
	INC	A
	CP	0FFH
	JP	Z, _fadd_inf
	LD	(_G_f32a_s+3), A
	JR	_fadd_rnd
_fadd_sub:
	XOR	A
	SUB	D
	LD	(_G_f32a_s+6), A
	EX	DE, HL
	LD	B, L
	LD	HL, (_G_f32a_s)
	SBC	HL, DE
	LD	A, (_G_f32a_s+2)
	SBC	A, B
	LD	E, A
	LD	A, (_G_f32a_s+6)
	LD	D, A
	OR	E
	OR	H
	OR	L
	JP	Z, _fadd_rz
	LD	A, (_G_f32a_s+3)
	LD	C, A
_fadd_nzb:
	LD	A, E
	OR	A
	JR	NZ, _fadd_nbt
	LD	E, H
	LD	H, L
	LD	L, D
	LD	D, 0
	LD	A, C
	SUB	8
	JP	C, _fadd_rz
	JP	Z, _fadd_rz
	LD	C, A
	JR	_fadd_nzb
_fadd_nbt:
	BIT	7, E
	JR	NZ, _fadd_ndn
_fadd_nlp:
	SLA	D
	RL	L
	RL	H
	RL	E
	DEC	C
	JP	Z, _fadd_rz
	BIT	7, E
	JR	Z, _fadd_nlp
_fadd_ndn:
	LD	A, C
	LD	(_G_f32a_s+3), A
_fadd_rnd:
	LD	A, D
	CP	080H
	JR	C, _fadd_pk
	JR	NZ, _fadd_rup
	BIT	0, L
	JR	Z, _fadd_pk
_fadd_rup:
	INC	L
	JR	NZ, _fadd_pk
	INC	H
	JR	NZ, _fadd_pk
	INC	E
	JR	NZ, _fadd_pk
	LD	E, 080H
	LD	A, (_G_f32a_s+3)
	INC	A
	CP	0FFH
	JR	Z, _fadd_inf
	LD	(_G_f32a_s+3), A
_fadd_pk:
	LD	A, (_G_f32a_s+3)
	LD	B, A
	LD	A, (_G_f32a_s+4)
	LD	C, A
	SLA	E
	SRL	B
	RR	E
	LD	A, B
	OR	C
	LD	D, A
	RET
_fadd_ainf:
	LD	A, E
	AND	07FH
	OR	B
	OR	C
	JR	NZ, _fadd_ra
	LD	A, (_G_f32a_s+3)
	CP	0FFH
	JR	NZ, _fadd_ra
	LD	A, (_G_f32a_s+2)
	AND	07FH
	LD	HL, (_G_f32a_s)
	OR	H
	OR	L
	JR	NZ, _fadd_rb
	LD	A, (_G_f32a_s+5)
	OR	A
	JP	P, _fadd_ra
	LD	DE, 07FC0H
	LD	HL, 0
	RET
_fadd_az:
	LD	A, (_G_f32a_s+3)
	OR	A
	JR	Z, _fadd_rz
_fadd_rb:
	LD	HL, 2
	ADD	HL, SP
	JR	_fadd_ld4
_fadd_ra:
	LD	HL, 6
	ADD	HL, SP
_fadd_ld4:
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	H, B
	LD	L, C
	RET
_fadd_inf:
	LD	A, (_G_f32a_s+4)
	OR	07FH
	LD	D, A
	LD	E, 080H
	LD	HL, 0
	RET
_fadd_rz:
	LD	DE, 0
	LD	H, D
	LD	L, E
	RET
#endasm
}
