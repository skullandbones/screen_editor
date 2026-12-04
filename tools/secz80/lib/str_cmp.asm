; str_cmp.asm - strcmp(const char *a, const char *b) -> int
	.SECTION	CODE
	.PUBLIC	_strcmp
_strcmp:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
__cz_scmp_lp:
	LD	A, (DE)
	LD	B, A
	LD	A, (HL)
	SUB	B
	JR	NZ, __cz_scmp_df
	LD	A, (HL)
	OR	A
	JR	Z, __cz_scmp_eq
	INC	HL
	INC	DE
	JR	__cz_scmp_lp
__cz_scmp_eq:
	LD	HL, 0
	POP	IX
	RET
__cz_scmp_df:
	LD	L, A
	SBC	A, A
	LD	H, A
	POP	IX
	RET
