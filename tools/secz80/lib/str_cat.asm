; str_cat.asm - strcat(dst, src) -> dst
	.SECTION	CODE
	.PUBLIC	_strcat

_strcat:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+6)
	LD	D, (IX+7)
	PUSH	DE
	LD	L, (IX+4)
	LD	H, (IX+5)
_sct_end:
	LD	A, (DE)
	OR	A
	JR	Z, _sct_cp
	INC	DE
	JR	_sct_end
_sct_cp:
	LD	A, (HL)
	LD	(DE), A
	INC	HL
	INC	DE
	OR	A
	JR	NZ, _sct_cp
	POP	HL
	POP	IX
	RET
