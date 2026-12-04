; io_puts.asm - puts(s) printing NUL-terminated string + newline
	.SECTION	CODE
	.PUBLIC	_puts
	.EXTERN	__cz_putc_hl
_puts:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
__cz_puts_lp:
	LD	A, (HL)
	OR	A
	JR	Z, __cz_puts_nl
	PUSH	HL
	LD	L, A
	LD	H, 0
	CALL	__cz_putc_hl
	POP	HL
	INC	HL
	JR	__cz_puts_lp
__cz_puts_nl:
	LD	HL, 000AH
	CALL	__cz_putc_hl
	LD	HL, 0
	RET
