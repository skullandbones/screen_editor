; ct_case.asm - __fastcall tolower(c) and toupper(c) (arg in HL)
	.SECTION	CODE
	.PUBLIC	_tolower
	.PUBLIC	_toupper

_tolower:
	LD	A, H
	OR	A
	RET	NZ
	LD	A, L
	CP	41H
	RET	C
	CP	5BH
	RET	NC
	ADD	A, 20H
	LD	L, A
	RET

_toupper:
	LD	A, H
	OR	A
	RET	NZ
	LD	A, L
	CP	61H
	RET	C
	CP	7BH
	RET	NC
	SUB	20H
	LD	L, A
	RET
