; rt_mul16.asm - 16x16 -> 16-bit multiplication (HL = DE * HL)
	.SECTION	CODE
	.PUBLIC	__cz_mul16
__cz_mul16:
	LD	B, H
	LD	C, L
	LD	HL, 0
	LD	A, 16
__cz_mul_lp:
	ADD	HL, HL
	RL	C
	RL	B
	JR	NC, __cz_mul_nc
	ADD	HL, DE
__cz_mul_nc:
	DEC	A
	JR	NZ, __cz_mul_lp
	RET
