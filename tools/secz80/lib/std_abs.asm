; std_abs.asm - abs(int x) -> int
	.SECTION	CODE
	.PUBLIC	_abs
_abs:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	BIT	7, H
	RET	Z
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
	RET
