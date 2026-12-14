; rt_lmulz.asm - Z180 hardware MLT 32x32 -> 32-bit multiply
; ABI matches __cz_lmul: stack LHS * DEHL -> DEHL (callee pops 4-byte LHS).
; Demand-linked only under -mz180 / -Z180 (10 hardware MLT, zero new BSS).
	.SECTION	CODE
	.PUBLIC	__cz_lmul_z180
	.EXTERN	_CZ_LRET
	.EXTERN	_CZ_LL
	.EXTERN	_CZ_LR
__cz_lmul_z180:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	HL
	LD	(_CZ_LR), HL
	LD	(_CZ_LR+2), DE
	POP	HL
	LD	(_CZ_LL), HL
	POP	DE
	LD	(_CZ_LL+2), DE
	; L = a0, H = a1; compute p00 = a0*b0, p01 = a0*b1, p10 = a1*b0
	LD	BC, (_CZ_LR)
	LD	D, L
	LD	E, C
	MLT	DE
	PUSH	DE
	LD	E, H
	LD	H, L
	LD	L, B
	MLT	HL
	LD	B, E
	MLT	BC
	LD	E, D
	LD	D, 0
	ADD	HL, DE
	LD	E, 0
	ADD	HL, BC
	JR	NC, __cz_lmz_nc
	INC	E
__cz_lmz_nc:
	POP	BC
	LD	B, L
	PUSH	BC
	LD	L, H
	LD	H, E
	; HL = running (P2, P3); add (a0,a1) x (b2,b3) and a1*b1
	LD	DE, (_CZ_LL)
	LD	BC, (_CZ_LR+2)
	LD	A, B
	LD	B, E
	MLT	BC
	ADD	HL, BC
	LD	B, E
	LD	C, A
	MLT	BC
	LD	A, H
	ADD	A, C
	LD	H, A
	LD	A, (_CZ_LR+2)
	LD	B, D
	LD	C, A
	MLT	BC
	LD	A, H
	ADD	A, C
	LD	H, A
	LD	A, (_CZ_LR+1)
	LD	B, D
	LD	C, A
	MLT	BC
	ADD	HL, BC
	; Add (a2,a3) x (b0,b1)
	LD	DE, (_CZ_LL+2)
	LD	BC, (_CZ_LR)
	LD	A, B
	LD	B, E
	MLT	BC
	ADD	HL, BC
	LD	B, E
	LD	C, A
	MLT	BC
	LD	A, H
	ADD	A, C
	LD	H, A
	LD	A, (_CZ_LR)
	LD	B, D
	LD	C, A
	MLT	BC
	LD	A, H
	ADD	A, C
	LD	H, A
	EX	DE, HL
	POP	HL
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
