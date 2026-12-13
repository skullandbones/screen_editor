; mem_cmp.asm - __callee memcmp(const void *a, const void *b, unsigned int n)
	.SECTION	CODE
	.PUBLIC	_memcmp
_memcmp:
	POP	HL
	POP	BC
	POP	DE
	EX	(SP), HL
__cz_mcmp_lp:
	LD	A, B
	OR	C
	JR	Z, __cz_mcmp_eq
	LD	A, (DE)
	PUSH	BC
	LD	B, A
	LD	A, (HL)
	SUB	B
	POP	BC
	JR	NZ, __cz_mcmp_df
	INC	HL
	INC	DE
	DEC	BC
	JR	__cz_mcmp_lp
__cz_mcmp_eq:
	LD	HL, 0
	RET
__cz_mcmp_df:
	LD	L, A
	SBC	A, A
	LD	H, A
	RET
