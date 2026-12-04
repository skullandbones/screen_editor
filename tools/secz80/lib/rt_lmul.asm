; rt_lmul.asm - 32x32 -> 32-bit multiplication (stack LHS * DEHL -> DEHL)
	.SECTION	CODE
	.PUBLIC	__cz_lmul
	.EXTERN	_CZ_LRET
	.EXTERN	_CZ_LL
	.EXTERN	_CZ_LR
__cz_lmul:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	HL
	LD	(_CZ_LR), HL
	LD	(_CZ_LR+2), DE
	POP	HL
	LD	(_CZ_LL), HL
	POP	HL
	LD	(_CZ_LL+2), HL
	LD	HL, 0
	LD	DE, 0
	LD	A, 32
__cz_lm_lp:
	PUSH	AF
	ADD	HL, HL
	EX	DE, HL
	ADC	HL, HL
	EX	DE, HL
	LD	BC, (_CZ_LR)
	SLA	C
	RL	B
	LD	(_CZ_LR), BC
	LD	BC, (_CZ_LR+2)
	RL	C
	RL	B
	LD	(_CZ_LR+2), BC
	JR	NC, __cz_lm_nc
	LD	BC, (_CZ_LL)
	ADD	HL, BC
	EX	DE, HL
	LD	BC, (_CZ_LL+2)
	ADC	HL, BC
	EX	DE, HL
__cz_lm_nc:
	POP	AF
	DEC	A
	JR	NZ, __cz_lm_lp
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
