; io_sprtf.asm - sprintf(dst, fmt, ...) and vsprintf(dst, fmt, ap)
	.SECTION	CODE
	.PUBLIC	_sprintf
	.PUBLIC	_vsprintf
	.EXTERN	__cz_vfmt

; int sprintf(char *dst, const char *fmt, ...) [FN_VARARG: HL=pbytes]
_sprintf:
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	(_sp_dst), DE
	DEC	HL
	DEC	HL
	DEC	HL
	LD	D, H
	LD	E, L
	LD	A, (HL)
	INC	HL
	LD	H, (HL)
	LD	L, A
	LD	BC, _sp_emit
	CALL	__cz_vfmt
	LD	DE, (_sp_dst)
	XOR	A
	LD	(DE), A
	RET

; int vsprintf(char *dst, const char *fmt, va_list ap)
_vsprintf:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_sp_dst), HL
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
	POP	IX
	LD	BC, _sp_emit
	CALL	__cz_vfmt
	LD	DE, (_sp_dst)
	XOR	A
	LD	(DE), A
	RET

_sp_emit:
	LD	HL, (_sp_dst)
	LD	(HL), A
	INC	HL
	LD	(_sp_dst), HL
	RET

	.SECTION	BSS
_sp_dst:
	DS	2
