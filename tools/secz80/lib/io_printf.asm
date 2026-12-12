; io_printf.asm - printf(fmt, ...) delegating to shared __cz_vfmt
	.SECTION	CODE
	.PUBLIC	_printf
	.PUBLIC	__cz_pf_put
	.EXTERN	__cz_vfmt
	.EXTERN	__cz_putc_hl

_printf:
	ADD	HL, SP
	LD	D, H
	LD	E, L
	LD	A, (HL)
	INC	HL
	LD	H, (HL)
	LD	L, A
	LD	BC, __cz_pf_put
	JP	__cz_vfmt

__cz_pf_put:
	LD	L, A
	LD	H, 0
	JP	__cz_putc_hl
