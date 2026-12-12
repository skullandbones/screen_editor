; ct_case.asm - tolower(c) and toupper(c) for SECZ80 LIBC.LIB
	.SECTION	CODE
	.PUBLIC	_tolower
	.PUBLIC	_toupper

_tolower:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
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
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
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
