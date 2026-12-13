; cpm_bdos.asm - bdos(fn, de) [cdecl] & _bdos_c(fn, de) [__callee] (CP/M 2.2/3)
	.SECTION	CODE
	.PUBLIC	_bdos
	.PUBLIC	__bdos_c
_bdos:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	C, (IX+6)
	LD	E, (IX+4)
	LD	D, (IX+5)
	PUSH	IY
	CALL	0005H
	POP	IY
	POP	IX
	RET
__bdos_c:
	POP	HL
	POP	DE
	POP	BC
	PUSH	HL
	PUSH	IY
	CALL	0005H
	POP	IY
	RET
