/* f32_div.c - Hand-tuned Z80 IEEE-754 single-precision divide */
#include <float32.h>

static unsigned char f32d_s[10];

__naked f32_t f32_div(f32_t a, f32_t b)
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
	LD	(_G_f32d_s+5), A
	SLA	E
	RL	D
	LD	A, D
	LD	(_G_f32d_s+6), A
	SCF
	RR	E
	LD	A, E
	LD	(_G_f32d_s), A
	LD	(_G_f32d_s+8), BC
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	A, D
	AND	080H
	LD	HL, _G_f32d_s+5
	XOR	(HL)
	LD	(HL), A
	SLA	E
	RL	D
	LD	A, (_G_f32d_s+6)
	OR	A
	JP	Z, _fdiv_ovf
	LD	A, D
	OR	A
	JP	Z, _fdiv_rz
	CP	0FFH
	JP	Z, _fdiv_ainf
	LD	A, (_G_f32d_s+6)
	CP	0FFH
	JP	Z, _fdiv_rz
	SCF
	RR	E
	LD	A, E
	LD	(_G_f32d_s+2), A
	LD	L, D
	LD	H, 0
	LD	A, (_G_f32d_s+6)
	LD	E, A
	LD	D, 0
	OR	A
	SBC	HL, DE
	LD	DE, 127
	ADD	HL, DE
	LD	(_G_f32d_s+6), HL
	LD	H, B
	LD	L, C
	LD	A, (_G_f32d_s+2)
	LD	C, A
	LD	DE, (_G_f32d_s+8)
	LD	A, (_G_f32d_s)
	LD	B, A
	LD	A, C
	CP	B
	JR	C, _fdiv_lt
	JR	NZ, _fdiv_ge
	OR	A
	SBC	HL, DE
	JR	NC, _fdiv_s0
	ADD	HL, DE
_fdiv_lt:
	ADD	HL, HL
	RL	C
	PUSH	HL
	LD	HL, (_G_f32d_s+6)
	DEC	HL
	LD	(_G_f32d_s+6), HL
	POP	HL
_fdiv_ge:
	OR	A
	SBC	HL, DE
	LD	A, C
	SBC	A, B
	LD	C, A
	JR	_fdiv_go
_fdiv_s0:
	LD	C, 0
_fdiv_go:
	PUSH	IX
	LD	IX, _G_f32d_s
	LD	(IX+1), 1
	LD	B, 7
	CALL	_fdiv_n
	LD	A, (IX+1)
	LD	(IX+2), A
	LD	B, 8
	CALL	_fdiv_n
	LD	A, (IX+1)
	LD	(IX+3), A
	LD	B, 8
	CALL	_fdiv_n
	LD	A, (IX+1)
	LD	(IX+4), A
	LD	B, 1
	CALL	_fdiv_n
	BIT	0, (IX+1)
	LD	E, (IX+2)
	LD	A, (IX+3)
	LD	B, A
	LD	A, (IX+4)
	JR	Z, _fdiv_nrnd
	LD	D, A
	LD	A, C
	OR	H
	OR	L
	LD	A, D
	JR	NZ, _fdiv_rup
	BIT	0, A
	JR	Z, _fdiv_nrnd
_fdiv_rup:
	INC	A
	JR	NZ, _fdiv_nrnd
	INC	B
	JR	NZ, _fdiv_nrnd
	INC	E
	JR	NZ, _fdiv_nrnd
	LD	E, 080H
	LD	HL, (_G_f32d_s+6)
	INC	HL
	LD	(_G_f32d_s+6), HL
_fdiv_nrnd:
	POP	IX
	LD	H, B
	LD	L, A
	LD	BC, (_G_f32d_s+6)
	BIT	7, B
	JR	NZ, _fdiv_rz
	LD	A, B
	OR	A
	JR	NZ, _fdiv_ovf
	LD	A, C
	OR	A
	JR	Z, _fdiv_rz
	CP	0FFH
	JR	Z, _fdiv_ovf
	LD	B, C
	LD	A, (_G_f32d_s+5)
	LD	C, A
	SLA	E
	SRL	B
	RR	E
	LD	A, B
	OR	C
	LD	D, A
	RET
_fdiv_ainf:
	LD	A, E
	AND	0FEH
	OR	B
	OR	C
	JR	NZ, _fdiv_nan
	LD	A, (_G_f32d_s+6)
	CP	0FFH
	JR	Z, _fdiv_nan
_fdiv_ovf:
	LD	A, (_G_f32d_s+5)
	OR	07FH
	LD	D, A
	LD	E, 080H
	LD	HL, 0
	RET
_fdiv_nan:
	LD	DE, 07FC0H
	LD	HL, 0
	RET
_fdiv_rz:
	LD	DE, 0
	LD	H, D
	LD	L, E
	RET
_fdiv_n:
	ADD	HL, HL
	RL	C
	JR	C, _fdiv_sub
	LD	A, C
	CP	(IX+0)
	JR	C, _fdiv_q0
	JR	NZ, _fdiv_sub
	OR	A
	SBC	HL, DE
	JR	NC, _fdiv_s2
	ADD	HL, DE
	JR	_fdiv_q0
_fdiv_sub:
	OR	A
	SBC	HL, DE
	LD	A, C
	SBC	A, (IX+0)
	LD	C, A
	JR	_fdiv_q1
_fdiv_s2:
	LD	C, 0
_fdiv_q1:
	SCF
	JR	_fdiv_sh
_fdiv_q0:
	OR	A
_fdiv_sh:
	RL	(IX+1)
	DJNZ	_fdiv_n
	RET
#endasm
}
