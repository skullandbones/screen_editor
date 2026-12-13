; cpm_bdos.asm - bdos(fn, de) returning HL (CP/M 2.2/3)
	.SECTION	CODE
	.PUBLIC	_bdos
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
