; str_ncpy.asm - strncpy(dst, src, n) -> dst (zero-padded to n)
	.SECTION	CODE
	.PUBLIC	_strncpy

_strncpy:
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
	POP	IX
	RET
