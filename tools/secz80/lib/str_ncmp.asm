; str_ncmp.asm - strncmp(a, b, n) -> <0, 0, >0 (unsigned bytes)
	.SECTION	CODE
	.PUBLIC	_strncmp

_strncmp:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+8)
	LD	D, (IX+9)
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
_snm_lp:
	LD	A, B
	OR	C
	JR	Z, _snm_eq
	LD	A, (DE)
	CP	(HL)
	JR	NZ, _snm_df
	OR	A
	JR	Z, _snm_eq
	INC	DE
	INC	HL
	DEC	BC
	JR	_snm_lp
_snm_df:
	JR	C, _snm_lt
	LD	HL, 1
	POP	IX
	RET
_snm_lt:
	LD	HL, 0FFFFH
	POP	IX
	RET
_snm_eq:
	LD	HL, 0
	POP	IX
	RET
