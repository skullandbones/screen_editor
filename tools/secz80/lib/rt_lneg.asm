; rt_lneg.asm - 32-bit two's-complement negation (DEHL = -DEHL)
	.SECTION	CODE
	.PUBLIC	__cz_lneg
__cz_lneg:
	XOR	A
	SUB	L
	LD	L, A
	LD	A, 0
	SBC	A, H
	LD	H, A
	LD	A, 0
	SBC	A, E
	LD	E, A
	LD	A, 0
	SBC	A, D
	LD	D, A
	RET
