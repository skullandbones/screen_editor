; str_rchr.asm - strrchr(s, ch) -> last occurrence of ch or NULL
	.SECTION	CODE
	.PUBLIC	_strrchr

_strrchr:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	C, (IX+4)
	LD	DE, 0
_src_lp:
	LD	A, (HL)
	CP	C
	JR	NZ, _src_nx
	LD	D, H
	LD	E, L
_src_nx:
	OR	A
	JR	Z, _src_dn
	INC	HL
	JR	_src_lp
_src_dn:
	EX	DE, HL
	POP	IX
	RET
