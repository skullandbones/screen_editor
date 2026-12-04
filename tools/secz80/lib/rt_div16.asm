; rt_div16.asm - 16-bit unsigned & signed div/mod (DE / HL -> HL q, DE r)
	.SECTION	CODE
	.PUBLIC	__cz_udiv16
	.PUBLIC	__cz_sdiv16
__cz_udiv16:
	LD	B, H
	LD	C, L
	LD	A, B
	OR	C
	JR	NZ, __cz_ud_ok
	LD	HL, 0
	LD	DE, 0
	RET
__cz_ud_ok:
	LD	HL, 0
	LD	A, 16
__cz_ud_lp:
	SLA	E
	RL	D
	ADC	HL, HL
	JR	C, __cz_ud_sub
	SBC	HL, BC
	JR	NC, __cz_ud_ge
	ADD	HL, BC
	JR	__cz_ud_nx
__cz_ud_sub:
	OR	A
	SBC	HL, BC
__cz_ud_ge:
	INC	E
__cz_ud_nx:
	DEC	A
	JR	NZ, __cz_ud_lp
	EX	DE, HL
	RET
__cz_sdiv16:
	LD	A, D
	XOR	H
	PUSH	AF
	LD	A, D
	PUSH	AF
	BIT	7, D
	JR	Z, __cz_sd_p1
	XOR	A
	SUB	E
	LD	E, A
	SBC	A, A
	SUB	D
	LD	D, A
__cz_sd_p1:
	BIT	7, H
	JR	Z, __cz_sd_p2
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
__cz_sd_p2:
	CALL	__cz_udiv16
	POP	AF
	BIT	7, A
	JR	Z, __cz_sd_rp
	XOR	A
	SUB	E
	LD	E, A
	SBC	A, A
	SUB	D
	LD	D, A
__cz_sd_rp:
	POP	AF
	BIT	7, A
	RET	Z
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
	RET
