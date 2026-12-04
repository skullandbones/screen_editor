; io_pdec.asm - print_int(v) and print_uint(v)
	.SECTION	CODE
	.PUBLIC	_print_int
	.PUBLIC	_print_uint
	.EXTERN	__cz_putc_hl
	.EXTERN	__cz_udiv16
_print_int:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	BIT	7, H
	JR	Z, __cz_pu_hl
	PUSH	HL
	LD	HL, 002DH
	CALL	__cz_putc_hl
	POP	HL
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
	JR	__cz_pu_hl
_print_uint:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
__cz_pu_hl:
	LD	A, H
	OR	L
	JR	NZ, __cz_pu_nz
	LD	HL, 0030H
	JP	__cz_putc_hl
__cz_pu_nz:
	LD	B, 0
__cz_pu_lp:
	LD	A, H
	OR	L
	JR	Z, __cz_pu_out
	PUSH	BC
	EX	DE, HL
	LD	HL, 10
	CALL	__cz_udiv16
	POP	BC
	LD	A, E
	ADD	A, 30H
	PUSH	AF
	INC	B
	JR	__cz_pu_lp
__cz_pu_out:
	POP	AF
	PUSH	BC
	LD	L, A
	LD	H, 0
	CALL	__cz_putc_hl
	POP	BC
	DJNZ	__cz_pu_out
	RET
