; std_labs.asm - long labs(long x) -> DE:HL
	.SECTION	CODE
	.PUBLIC	_labs
	.EXTERN	__cz_lneg

_labs:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	E, (IX+6)
	LD	D, (IX+7)
	POP	IX
	BIT	7, D
	RET	Z
	JP	__cz_lneg
