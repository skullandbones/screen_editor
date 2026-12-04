; rt_ladd.asm - 32-bit add and subtract (stack LHS +/- DEHL -> DEHL)
	.SECTION	CODE
	.PUBLIC	__cz_ladd
	.PUBLIC	__cz_lsub
	.EXTERN	_CZ_LRET
__cz_ladd:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	BC
	POP	HL
	ADD	HL, BC
	POP	BC
	EX	DE, HL
	ADC	HL, BC
	EX	DE, HL
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
__cz_lsub:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	BC
	POP	HL
	OR	A
	SBC	HL, BC
	POP	BC
	PUSH	HL
	LD	H, B
	LD	L, C
	SBC	HL, DE
	EX	DE, HL
	POP	HL
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
