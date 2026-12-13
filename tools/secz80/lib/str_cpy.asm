; str_cpy.asm - __callee strcpy(char *dst, const char *src) -> dst
	.SECTION	CODE
	.PUBLIC	_strcpy
_strcpy:
	POP	BC
	POP	HL
	POP	DE
	PUSH	BC
	PUSH	DE
__cz_scpy_lp:
	LD	A, (HL)
	LD	(DE), A
	OR	A
	JR	Z, __cz_scpy_dn
	INC	HL
	INC	DE
	JR	__cz_scpy_lp
__cz_scpy_dn:
	POP	HL
	RET
