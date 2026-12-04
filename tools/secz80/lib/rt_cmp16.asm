; rt_cmp16.asm - 16-bit unsigned & signed compare (DE vs HL -> CY, Z)
	.SECTION	CODE
	.PUBLIC	__cz_ucmp
	.PUBLIC	__cz_scmp
__cz_ucmp:
	LD	A, D
	CP	H
	RET	NZ
	LD	A, E
	CP	L
	RET
__cz_scmp:
	LD	A, D
	XOR	80H
	LD	B, A
	LD	A, H
	XOR	80H
	LD	C, A
	LD	A, B
	CP	C
	RET	NZ
	LD	A, E
	CP	L
	RET
