; rt_lprom.asm - 16-to-32-bit stacked LHS promotion helpers
	.SECTION	CODE
	.PUBLIC	__cz_prom_u
	.PUBLIC	__cz_prom_s
	.EXTERN	_CZ_LRET
__cz_prom_u:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	HL
	POP	BC
	PUSH	HL
	LD	HL, 0
	EX	(SP), HL
	PUSH	BC
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
__cz_prom_s:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	HL
	POP	BC
	PUSH	HL
	LD	A, B
	RLCA
	SBC	A, A
	LD	H, A
	LD	L, A
	EX	(SP), HL
	PUSH	BC
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
