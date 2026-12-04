; rt_lsh.asm - 32-bit shifts (stack LHS << or >> L -> DEHL)
	.SECTION	CODE
	.PUBLIC	__cz_lshl
	.PUBLIC	__cz_llsr
	.PUBLIC	__cz_lasr
	.EXTERN	_CZ_LRET
__cz_lshl:
	LD	A, L
	AND	1FH
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	BC
	POP	HL
	POP	DE
	OR	A
	JR	Z, __cz_lsh_d
	LD	B, A
__cz_lsh_lp:
	ADD	HL, HL
	EX	DE, HL
	ADC	HL, HL
	EX	DE, HL
	DJNZ	__cz_lsh_lp
__cz_lsh_d:
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
__cz_llsr:
	LD	A, L
	AND	1FH
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	BC
	POP	HL
	POP	DE
	OR	A
	JR	Z, __cz_lls_d
	LD	B, A
__cz_lls_lp:
	SRL	D
	RR	E
	RR	H
	RR	L
	DJNZ	__cz_lls_lp
__cz_lls_d:
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
__cz_lasr:
	LD	A, L
	AND	1FH
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	BC
	POP	HL
	POP	DE
	OR	A
	JR	Z, __cz_las_d
	LD	B, A
__cz_las_lp:
	SRA	D
	RR	E
	RR	H
	RR	L
	DJNZ	__cz_las_lp
__cz_las_d:
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
