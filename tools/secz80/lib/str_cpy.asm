; str_cpy.asm - strcpy(char *dst, const char *src) -> dst
	.SECTION	CODE
	.PUBLIC	_strcpy
_strcpy:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+6)
	LD	D, (IX+7)
	PUSH	DE
	LD	L, (IX+4)
	LD	H, (IX+5)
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
	POP	IX
	RET
