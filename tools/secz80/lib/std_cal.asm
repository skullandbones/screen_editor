; std_cal.asm - calloc(nmemb, size) with 16-bit overflow guard
	.SECTION	CODE
	.PUBLIC	_calloc
	.EXTERN	_malloc
	.EXTERN	_memset
	.EXTERN	__cz_lmul

_calloc:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
; Compute 32-bit nmemb * size to catch 16-bit overflow cleanly
	LD	BC, 0
	PUSH	BC
	LD	L, (IX+6)
	LD	H, (IX+7)
	PUSH	HL
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	DE, 0
	CALL	__cz_lmul
	LD	A, D
	OR	E
	JR	NZ, _cl_ovf
	PUSH	HL
	PUSH	HL
	CALL	_malloc
	POP	DE
	POP	BC
	LD	A, H
	OR	L
	JR	Z, _cl_ret
	PUSH	HL
	PUSH	HL
	LD	DE, 0
	PUSH	DE
	PUSH	BC
	CALL	_memset
	POP	DE
	POP	DE
	POP	DE
	POP	HL
	JR	_cl_ret
_cl_ovf:
	LD	HL, 0
_cl_ret:
	POP	IX
	RET
