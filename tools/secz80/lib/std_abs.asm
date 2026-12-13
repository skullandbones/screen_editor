; std_abs.asm - __fastcall abs(int x) -> int (arg in HL)
	.SECTION	CODE
	.PUBLIC	_abs
_abs:
	BIT	7, H
	RET	Z
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
	RET
