; io_phex.asm - print_hex(v) prints 4 uppercase hex digits
	.SECTION	CODE
	.PUBLIC	_print_hex
	.EXTERN	__cz_putc_hl
_print_hex:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	LD	A, H
	CALL	__cz_ph_b
	LD	A, L
__cz_ph_b:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	__cz_ph_n
	POP	AF
__cz_ph_n:
	AND	0FH
	ADD	A, 30H
	CP	3AH
	JR	C, __cz_ph_ok
	ADD	A, 7
__cz_ph_ok:
	PUSH	HL
	LD	L, A
	LD	H, 0
	CALL	__cz_putc_hl
	POP	HL
	RET
