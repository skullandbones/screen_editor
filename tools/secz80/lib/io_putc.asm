; io_putc.asm - putchar(c) via CP/M BDOS Call 2 with LF->CRLF expansion
	.SECTION	CODE
	.PUBLIC	_putchar
	.PUBLIC	__cz_putc_hl
_putchar:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
__cz_putc_hl:
	PUSH	HL
	LD	A, L
	CP	0AH
	JR	NZ, __cz_pc_raw
	LD	C, 2
	LD	E, 0DH
	PUSH	IY
	CALL	0005H
	POP	IY
	POP	HL
	PUSH	HL
	LD	A, L
__cz_pc_raw:
	LD	E, A
	LD	C, 2
	PUSH	IY
	CALL	0005H
	POP	IY
	POP	HL
	RET
