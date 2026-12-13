; str_cmp.asm - __callee strcmp(const char *a, const char *b) -> int
	.SECTION	CODE
	.PUBLIC	_strcmp
_strcmp:
	POP	BC
	POP	DE
	POP	HL
	PUSH	BC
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
	RET
__cz_scmp_df:
	LD	L, A
	SBC	A, A
	LD	H, A
	RET
