; str_cat.asm - __callee strcat(dst, src) -> dst
	.SECTION	CODE
	.PUBLIC	_strcat

_strcat:
	POP	BC
	POP	HL
	POP	DE
	PUSH	BC
	PUSH	DE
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
	RET
