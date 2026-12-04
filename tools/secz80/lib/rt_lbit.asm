; rt_lbit.asm - 32-bit bitwise AND / OR / XOR
	.SECTION	CODE
	.PUBLIC	__cz_land
	.PUBLIC	__cz_lor
	.PUBLIC	__cz_lxor
	.EXTERN	_CZ_LRET
__cz_land:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	BC
	POP	HL
	LD	A, L
	AND	C
	LD	L, A
	LD	A, H
	AND	B
	LD	H, A
	POP	BC
	LD	A, E
	AND	C
	LD	E, A
	LD	A, D
	AND	B
	LD	D, A
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
__cz_lor:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	BC
	POP	HL
	LD	A, L
	OR	C
	LD	L, A
	LD	A, H
	OR	B
	LD	H, A
	POP	BC
	LD	A, E
	OR	C
	LD	E, A
	LD	A, D
	OR	B
	LD	D, A
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
__cz_lxor:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	BC
	POP	HL
	LD	A, L
	XOR	C
	LD	L, A
	LD	A, H
	XOR	B
	LD	H, A
	POP	BC
	LD	A, E
	XOR	C
	LD	E, A
	LD	A, D
	XOR	B
	LD	D, A
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
