; str_ncpy.asm - __callee strncpy(dst, src, n) -> dst (zero-padded to n)
	.SECTION	CODE
	.PUBLIC	_strncpy

_strncpy:
	POP	HL
	POP	BC
	POP	DE
	EX	(SP), HL
	PUSH	HL
	EX	DE, HL
_snc_lp:
	LD	A, B
	OR	C
	JR	Z, _snc_dn
	LD	A, (HL)
	LD	(DE), A
	INC	DE
	DEC	BC
	OR	A
	JR	Z, _snc_zp
	INC	HL
	JR	_snc_lp
_snc_zp:
	LD	A, B
	OR	C
	JR	Z, _snc_dn
	XOR	A
	LD	(DE), A
	INC	DE
	DEC	BC
	JR	_snc_zp
_snc_dn:
	POP	HL
	RET
