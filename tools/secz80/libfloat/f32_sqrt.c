/* f32_sqrt.c - Hand-tuned Z80 IEEE-754 exact digit-by-digit sqrt */
#include <float32.h>

static unsigned char f32s_s[8];

__naked f32_t f32_sqrt(f32_t a)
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
	BIT	7, D
	JP	NZ, _fsq_rz
	LD	H, B
	LD	L, C
	SLA	E
	RL	D
	LD	A, D
	OR	A
	JP	Z, _fsq_rz
	CP	0FFH
	JP	Z, _fsq_ra
	SCF
	RR	E
	ADD	A, 127
	RRA
	LD	(_G_f32s_s+7), A
	SLA	L
	RL	H
	RL	E
	BIT	0, D
	JR	NZ, _fsq_odd
	SLA	L
	RL	H
	RL	E
	LD	A, 1
	ADC	A, 0
	JR	_fsq_ini
_fsq_odd:
	XOR	A
_fsq_ini:
	LD	(_G_f32s_s+4), HL
	LD	C, A
	LD	A, E
	LD	(_G_f32s_s+6), A
	PUSH	IX
	LD	IX, _G_f32s_s
	LD	(IX+0), 4
	LD	(IX+1), 0
	LD	(IX+2), 0
	LD	(IX+3), 0
	LD	L, C
	LD	H, 0
	LD	DE, 0
	LD	B, 12
_fsq_l1:
	SLA	(IX+4)
	RL	(IX+5)
	RL	(IX+6)
	ADC	HL, HL
	RL	E
	RL	D
	SLA	(IX+4)
	RL	(IX+5)
	RL	(IX+6)
	ADC	HL, HL
	RL	E
	RL	D
	CALL	_fsq_st
	DJNZ	_fsq_l1
	LD	B, 12
_fsq_l2:
	ADD	HL, HL
	RL	E
	RL	D
	ADD	HL, HL
	RL	E
	RL	D
	CALL	_fsq_st
	DJNZ	_fsq_l2
	LD	L, (IX+0)
	LD	H, (IX+1)
	LD	E, (IX+2)
	LD	D, (IX+3)
	LD	A, L
	ADD	A, 4
	LD	L, A
	JR	NC, _fsq_sh3
	INC	H
	JR	NZ, _fsq_sh3
	INC	E
	JR	NZ, _fsq_sh3
	INC	D
_fsq_sh3:
	LD	B, 3
_fsq_s3l:
	SRL	D
	RR	E
	RR	H
	RR	L
	DJNZ	_fsq_s3l
	POP	IX
	LD	A, (_G_f32s_s+7)
	LD	B, A
	SLA	E
	SRL	B
	RR	E
	LD	D, B
	RET
_fsq_st:
	PUSH	HL
	PUSH	DE
	LD	A, (IX+0)
	OR	1
	LD	C, A
	LD	A, L
	SUB	C
	LD	L, A
	LD	A, H
	SBC	A, (IX+1)
	LD	H, A
	LD	A, E
	SBC	A, (IX+2)
	LD	E, A
	LD	A, D
	SBC	A, (IX+3)
	LD	D, A
	JR	C, _fsq_fl
	POP	AF
	POP	AF
	SLA	(IX+0)
	RL	(IX+1)
	RL	(IX+2)
	RL	(IX+3)
	SET	2, (IX+0)
	RET
_fsq_fl:
	POP	DE
	POP	HL
	SLA	(IX+0)
	RL	(IX+1)
	RL	(IX+2)
	RL	(IX+3)
	RET
_fsq_ra:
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
	RET
_fsq_rz:
	LD	DE, 0
	LD	H, D
	LD	L, E
	RET
#endasm
}

__naked f32_t sqrt(f32_t a)
{
#asm
	JP	_f32_sqrt
#endasm
}
