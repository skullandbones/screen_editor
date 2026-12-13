/* f32_mul.c - Hand-tuned Z80 IEEE-754 single-precision multiply */
#include <float32.h>

static unsigned char f32m_s[10];

__naked f32_t f32_mul(f32_t a, f32_t b)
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
	LD	(_G_f32m_s+3), A
	SLA	E
	RL	D
	LD	A, D
	OR	A
	JP	Z, _fmul_rz
	SCF
	RR	E
	LD	(_G_f32m_s+6), BC
	LD	A, E
	LD	(_G_f32m_s+8), A
	LD	A, D
	LD	(_G_f32m_s+4), A
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	A, D
	AND	080H
	LD	HL, _G_f32m_s+3
	XOR	(HL)
	LD	(HL), A
	SLA	E
	RL	D
	LD	A, D
	OR	A
	JP	Z, _fmul_rz
	CP	0FFH
	JP	Z, _fmul_ainf
	LD	A, (_G_f32m_s+4)
	CP	0FFH
	JP	Z, _fmul_binf
	SCF
	RR	E
	LD	A, E
	LD	(_G_f32m_s), A
	LD	E, D
	LD	D, 0
	LD	A, (_G_f32m_s+4)
	LD	L, A
	LD	H, 0
	ADD	HL, DE
	LD	DE, 0FF81H
	ADD	HL, DE
	LD	(_G_f32m_s+4), HL
	LD	HL, (_G_f32m_s+6)
	LD	A, H
	OR	L
	JR	NZ, _fmul_chka
	LD	A, (_G_f32m_s+8)
	CP	080H
	JR	NZ, _fmul_go
	LD	A, (_G_f32m_s)
	LD	E, A
	LD	H, B
	LD	L, C
	JP	_fmul_chke
_fmul_chka:
	LD	A, B
	OR	C
	JR	NZ, _fmul_go
	LD	A, (_G_f32m_s)
	CP	080H
	JR	NZ, _fmul_go
	LD	A, (_G_f32m_s+8)
	LD	E, A
	JP	_fmul_chke
_fmul_go:
	LD	D, B
	LD	E, C
	PUSH	IX
	LD	IX, _G_f32m_s
	LD	HL, 0
	LD	C, 0
	LD	A, (IX+6)
	OR	A
	JR	Z, _fmul_b1
	LD	(IX+1), A
	XOR	A
	CALL	_fmul_8
_fmul_b1:
	LD	B, A
	LD	A, (IX+7)
	LD	(IX+1), A
	LD	A, B
	CALL	_fmul_byte
	LD	B, A
	LD	A, (IX+8)
	LD	(IX+1), A
	LD	A, B
	CALL	_fmul_8
	POP	IX
	LD	E, C
	LD	D, A
	BIT	7, E
	JR	NZ, _fmul_hi
	SLA	D
	RL	L
	RL	H
	RL	E
	JR	_fmul_rnd
_fmul_hi:
	PUSH	HL
	LD	HL, (_G_f32m_s+4)
	INC	HL
	LD	(_G_f32m_s+4), HL
	POP	HL
_fmul_rnd:
	LD	A, D
	CP	080H
	JR	C, _fmul_chke
	JR	NZ, _fmul_rup
	BIT	0, L
	JR	Z, _fmul_chke
_fmul_rup:
	INC	L
	JR	NZ, _fmul_chke
	INC	H
	JR	NZ, _fmul_chke
	INC	E
	JR	NZ, _fmul_chke
	LD	E, 080H
	PUSH	HL
	LD	HL, (_G_f32m_s+4)
	INC	HL
	LD	(_G_f32m_s+4), HL
	POP	HL
_fmul_chke:
	LD	BC, (_G_f32m_s+4)
	BIT	7, B
	JR	NZ, _fmul_rz
	LD	A, B
	OR	A
	JR	NZ, _fmul_ovf
	LD	A, C
	OR	A
	JR	Z, _fmul_rz
	CP	0FFH
	JR	Z, _fmul_ovf
	LD	B, C
	LD	A, (_G_f32m_s+3)
	LD	C, A
	SLA	E
	SRL	B
	RR	E
	LD	A, B
	OR	C
	LD	D, A
	RET
_fmul_ainf:
	LD	A, E
	AND	0FEH
	OR	B
	OR	C
	JR	NZ, _fmul_nan
	JR	_fmul_ovf
_fmul_binf:
	LD	A, (_G_f32m_s+8)
	AND	07FH
	LD	HL, (_G_f32m_s+6)
	OR	H
	OR	L
	JR	NZ, _fmul_nan
_fmul_ovf:
	LD	A, (_G_f32m_s+3)
	OR	07FH
	LD	D, A
	LD	E, 080H
	LD	HL, 0
	RET
_fmul_nan:
	LD	DE, 07FC0H
	LD	HL, 0
	RET
_fmul_rz:
	LD	DE, 0
	LD	H, D
	LD	L, E
	RET
_fmul_byte:
	LD	B, A
	LD	A, (IX+1)
	OR	A
	JR	NZ, _fmul_bgo
	LD	A, B
	OR	A
	LD	A, L
	JR	Z, _fmul_bz1
	OR	1
_fmul_bz1:
	LD	L, H
	LD	H, C
	LD	C, 0
	RET
_fmul_bgo:
	LD	A, B
_fmul_8:
	LD	B, 8
_fmul_blp:
	SRL	(IX+1)
	JR	NC, _fmul_sh0
	ADD	HL, DE
	LD	(_G_f32m_s+2), A
	LD	A, C
	ADC	A, (IX+0)
	LD	C, A
	LD	A, (_G_f32m_s+2)
	JR	_fmul_sh1
_fmul_sh0:
	OR	A
_fmul_sh1:
	RR	C
	RR	H
	RR	L
	RRA
	JR	NC, _fmul_ns
	OR	1
_fmul_ns:
	DJNZ	_fmul_blp
	RET
#endasm
}
