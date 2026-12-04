; mem_cmp.asm - memcmp(const void *a, const void *b, unsigned int n)
	.SECTION	CODE
	.PUBLIC	_memcmp
_memcmp:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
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
	POP	IX
	RET
__cz_mcmp_df:
	LD	L, A
	SBC	A, A
	LD	H, A
	POP	IX
	RET
