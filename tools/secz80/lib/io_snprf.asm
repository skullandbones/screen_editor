; io_snprf.asm - snprintf(dst, size, fmt, ...) and vsnprintf(dst, size, fmt, ap)
	.SECTION	CODE
	.PUBLIC	_snprintf
	.PUBLIC	_vsnprintf
	.EXTERN	__cz_vfmt

; int snprintf(char *dst, unsigned int size, const char *fmt, ...)
_snprintf:
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	(_sn_dst), DE
	DEC	HL
	DEC	HL
	DEC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	(_sn_sz), DE
	DEC	HL
	DEC	HL
	DEC	HL
	LD	D, H
	LD	E, L
	LD	A, (HL)
	INC	HL
	LD	H, (HL)
	LD	L, A
	JR	_sn_run

; int vsnprintf(char *dst, unsigned int size, const char *fmt, va_list ap)
_vsnprintf:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+10)
	LD	H, (IX+11)
	LD	(_sn_dst), HL
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_sn_sz), HL
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
	POP	IX

_sn_run:
	LD	BC, _sn_emit
	CALL	__cz_vfmt
	LD	DE, (_sn_sz)
	LD	A, D
	OR	E
	RET	Z
	LD	DE, (_sn_dst)
	XOR	A
	LD	(DE), A
	RET

_sn_emit:
	LD	C, A
	LD	HL, (_sn_sz)
	LD	A, H
	OR	L
	RET	Z
	DEC	HL
	LD	A, H
	OR	L
	RET	Z
	LD	(_sn_sz), HL
	LD	HL, (_sn_dst)
	LD	(HL), C
	INC	HL
	LD	(_sn_dst), HL
	RET

	.SECTION	BSS
_sn_dst:
	DS	2
_sn_sz:
	DS	2
