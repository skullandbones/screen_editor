; str_ncat.asm - strncat(dst, src, n) -> dst (always NUL-terminated)
	.SECTION	CODE
	.PUBLIC	_strncat

_strncat:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+8)
	LD	D, (IX+9)
	PUSH	DE
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
_sna_end:
	LD	A, (DE)
	OR	A
	JR	Z, _sna_lp
	INC	DE
	JR	_sna_end
_sna_lp:
	LD	A, B
	OR	C
	JR	Z, _sna_nul
	LD	A, (HL)
	OR	A
	JR	Z, _sna_nul
	LD	(DE), A
	INC	HL
	INC	DE
	DEC	BC
	JR	_sna_lp
_sna_nul:
	XOR	A
	LD	(DE), A
	POP	HL
	POP	IX
	RET
