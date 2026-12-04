; rt_lcmp.asm - 32-bit unsigned & signed compare (stack LHS vs DEHL -> CY, Z)
	.SECTION	CODE
	.PUBLIC	__cz_lucmp
	.PUBLIC	__cz_lscmp
	.EXTERN	_CZ_LRET
	.EXTERN	_CZ_LR
__cz_lucmp:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	HL
	LD	(_CZ_LR), HL
	POP	BC
	POP	HL
	LD	A, H
	CP	D
	JR	NZ, __cz_lc_r
	LD	A, L
	CP	E
	JR	NZ, __cz_lc_r
	LD	HL, (_CZ_LR)
	LD	A, B
	CP	H
	JR	NZ, __cz_lc_r
	LD	A, C
	CP	L
__cz_lc_r:
	LD	HL, (_CZ_LRET)
	JP	(HL)
__cz_lscmp:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	HL
	LD	(_CZ_LR), HL
	POP	BC
	POP	HL
	LD	A, H
	XOR	80H
	LD	H, A
	LD	A, D
	XOR	80H
	LD	D, A
	LD	A, H
	CP	D
	JR	NZ, __cz_lc_r
	LD	A, L
	CP	E
	JR	NZ, __cz_lc_r
	LD	HL, (_CZ_LR)
	LD	A, B
	CP	H
	JR	NZ, __cz_lc_r
	LD	A, C
	CP	L
	JR	__cz_lc_r
