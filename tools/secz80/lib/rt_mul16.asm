; rt_mul16.asm - 16x16 -> 16-bit multiplication (HL = DE * HL)
; Fast 8-bit early-exit path when either operand fits in 0..255 (8 iters).
	.SECTION	CODE
	.PUBLIC	__cz_mul16
__cz_mul16:
	LD	A, H
	OR	A
	JR	Z, __cz_mul8_l
	LD	A, D
	OR	A
	JR	NZ, __cz_mul_full
	LD	C, E
	EX	DE, HL
	JR	__cz_mul8_go
__cz_mul8_l:
	LD	C, L
__cz_mul8_go:
	LD	B, 8
	LD	HL, 0
__cz_mul8:
	ADD	HL, HL
	SLA	C
	JR	NC, __cz_mul8_nc
	ADD	HL, DE
__cz_mul8_nc:
	DJNZ	__cz_mul8
	RET
__cz_mul_full:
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
