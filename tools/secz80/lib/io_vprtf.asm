; io_vprtf.asm - vprintf(fmt, va_list ap) delegating to __cz_vfmt
	.SECTION	CODE
	.PUBLIC	_vprintf
	.EXTERN	__cz_vfmt
	.EXTERN	__cz_pf_put

_vprintf:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
	POP	IX
	LD	BC, __cz_pf_put
	JP	__cz_vfmt
