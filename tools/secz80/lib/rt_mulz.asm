; rt_mulz.asm - Z180 hardware MLT 16x16 -> 16-bit multiply (HL = DE * HL)
; Demand-linked only under -mz180 / -Z180 (zero Z180 opcodes in Z80 builds).
; 3 hardware MLT instructions: 15 bytes, 92 Z180 T-states, zero BSS/stack.
	.SECTION	CODE
	.PUBLIC	__cz_mul16_z180
__cz_mul16_z180:
	LD	B, H
	LD	C, E
	MLT	BC
	LD	H, E
	LD	E, L
	MLT	DE
	MLT	HL
	LD	A, H
	ADD	A, E
	ADD	A, C
	LD	H, A
	RET
