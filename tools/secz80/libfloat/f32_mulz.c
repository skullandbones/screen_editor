/* f32_mulz.c - Z180 MLT-accelerated IEEE-754 single-precision multiply */
#include <float32.h>

static unsigned char f32mz_s[10];

__naked f32_t f32_mul_z180(f32_t a, f32_t b)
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
	LD	(_G_f32mz_s+3), A
	SLA	E
	RL	D
	LD	A, D
	OR	A
	JP	Z, _fmz_rz
	SCF
	RR	E
	LD	(_G_f32mz_s+6), BC
	LD	A, E
	LD	(_G_f32mz_s+8), A
	LD	A, D
	LD	(_G_f32mz_s+4), A
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	A, D
	AND	080H
	LD	HL, _G_f32mz_s+3
	XOR	(HL)
	LD	(HL), A
	SLA	E
	RL	D
	LD	A, D
	OR	A
	JP	Z, _fmz_rz
	CP	0FFH
	JP	Z, _fmz_ainf
	LD	A, (_G_f32mz_s+4)
	CP	0FFH
	JP	Z, _fmz_binf
	SCF
	RR	E
	LD	A, E
	LD	(_G_f32mz_s), A
	LD	E, D
	LD	D, 0
	LD	A, (_G_f32mz_s+4)
	LD	L, A
	LD	H, 0
	ADD	HL, DE
	LD	DE, 0FF81H
	ADD	HL, DE
	LD	(_G_f32mz_s+4), HL
	LD	HL, (_G_f32mz_s+6)
	LD	A, H
	OR	L
	JR	NZ, _fmz_chka
	LD	A, (_G_f32mz_s+8)
	CP	080H
	JR	NZ, _fmz_go
	LD	A, (_G_f32mz_s)
	LD	E, A
	LD	H, B
	LD	L, C
	JP	_fmz_chke
_fmz_chka:
	LD	A, B
	OR	C
	JR	NZ, _fmz_go
	LD	A, (_G_f32mz_s)
	CP	080H
	JR	NZ, _fmz_go
	LD	A, (_G_f32mz_s+8)
	LD	E, A
	JP	_fmz_chke
_fmz_go:
	LD	A, C
	LD	(_G_f32mz_s+1), A
	LD	A, B
	LD	(_G_f32mz_s+2), A
	PUSH	IX
	LD	IX, _G_f32mz_s
	LD	H, (IX+6)
	LD	L, (IX+1)
	MLT	HL
	LD	(IX+9), L
	LD	L, H
	LD	H, 0
	LD	C, 0
	LD	D, (IX+6)
	LD	E, (IX+2)
	MLT	DE
	ADD	HL, DE
	LD	D, (IX+7)
	LD	E, (IX+1)
	MLT	DE
	ADD	HL, DE
	JR	NC, _fmz_c1
	INC	C
_fmz_c1:
	LD	A, (IX+9)
	OR	L
	LD	(IX+9), A
	LD	L, H
	LD	H, C
	LD	C, 0
	LD	D, (IX+6)
	LD	E, (IX+0)
	MLT	DE
	ADD	HL, DE
	LD	D, (IX+7)
	LD	E, (IX+2)
	MLT	DE
	ADD	HL, DE
	JR	NC, _fmz_c2a
	INC	C
_fmz_c2a:
	LD	D, (IX+8)
	LD	E, (IX+1)
	MLT	DE
	ADD	HL, DE
	JR	NC, _fmz_c2b
	INC	C
_fmz_c2b:
	LD	A, (IX+9)
	OR	A
	LD	A, L
	JR	Z, _fmz_ns
	OR	1
_fmz_ns:
	LD	(IX+9), A
	LD	L, H
	LD	H, C
	LD	C, 0
	LD	D, (IX+7)
	LD	E, (IX+0)
	MLT	DE
	ADD	HL, DE
	JR	NC, _fmz_c3a
	INC	C
_fmz_c3a:
	LD	D, (IX+8)
	LD	E, (IX+2)
	MLT	DE
	ADD	HL, DE
	JR	NC, _fmz_c3b
	INC	C
_fmz_c3b:
	LD	B, L
	LD	L, H
	LD	H, C
	LD	D, (IX+8)
	LD	E, (IX+0)
	MLT	DE
	ADD	HL, DE
	LD	D, (IX+9)
	POP	IX
	LD	E, H
	LD	H, L
	LD	L, B
	BIT	7, E
	JR	NZ, _fmz_hi
	SLA	D
	RL	L
	RL	H
	RL	E
	JR	_fmz_rnd
_fmz_hi:
	PUSH	HL
	LD	HL, (_G_f32mz_s+4)
	INC	HL
	LD	(_G_f32mz_s+4), HL
	POP	HL
_fmz_rnd:
	LD	A, D
	CP	080H
	JR	C, _fmz_chke
	JR	NZ, _fmz_rup
	BIT	0, L
	JR	Z, _fmz_chke
_fmz_rup:
	INC	L
	JR	NZ, _fmz_chke
	INC	H
	JR	NZ, _fmz_chke
	INC	E
	JR	NZ, _fmz_chke
	LD	E, 080H
	PUSH	HL
	LD	HL, (_G_f32mz_s+4)
	INC	HL
	LD	(_G_f32mz_s+4), HL
	POP	HL
_fmz_chke:
	LD	BC, (_G_f32mz_s+4)
	BIT	7, B
	JR	NZ, _fmz_rz
	LD	A, B
	OR	A
	JR	NZ, _fmz_ovf
	LD	A, C
	OR	A
	JR	Z, _fmz_rz
	CP	0FFH
	JR	Z, _fmz_ovf
	LD	B, C
	LD	A, (_G_f32mz_s+3)
	LD	C, A
	SLA	E
	SRL	B
	RR	E
	LD	A, B
	OR	C
	LD	D, A
	RET
_fmz_ainf:
	LD	A, E
	AND	0FEH
	OR	B
	OR	C
	JR	NZ, _fmz_nan
	JR	_fmz_ovf
_fmz_binf:
	LD	A, (_G_f32mz_s+8)
	AND	07FH
	LD	HL, (_G_f32mz_s+6)
	OR	H
	OR	L
	JR	NZ, _fmz_nan
_fmz_ovf:
	LD	A, (_G_f32mz_s+3)
	OR	07FH
	LD	D, A
	LD	E, 080H
	LD	HL, 0
	RET
_fmz_nan:
	LD	DE, 07FC0H
	LD	HL, 0
	RET
_fmz_rz:
	LD	DE, 0
	LD	H, D
	LD	L, E
	RET
#endasm
}
