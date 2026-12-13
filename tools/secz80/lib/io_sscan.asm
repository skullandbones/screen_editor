; io_sscan.asm - sscanf(str, fmt, ...) using __cz_vscan (no FILE dep)
	.SECTION	CODE
	.PUBLIC	_sscanf
	.EXTERN	__cz_vscan
	.EXTERN	_VS_UGFN

_sscanf:
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	(_ss_ptr), DE
	DEC	HL
	DEC	HL
	DEC	HL
	LD	D, H
	LD	E, L
	LD	A, (HL)
	INC	HL
	LD	H, (HL)
	LD	L, A
	PUSH	HL
	LD	HL, _ss_unget
	LD	(_VS_UGFN), HL
	POP	HL
	LD	BC, _ss_getc
	JP	__cz_vscan

_ss_getc:
	LD	HL, (_ss_ptr)
	LD	A, (HL)
	OR	A
	JR	Z, _ss_eof
	INC	HL
	LD	(_ss_ptr), HL
	LD	L, A
	LD	H, 0
	RET
_ss_eof:
	LD	HL, 0FFFFH
	RET

_ss_unget:
	LD	HL, (_ss_ptr)
	DEC	HL
	LD	(_ss_ptr), HL
	RET

	.SECTION	BSS
_ss_ptr:
	DS	2
