; io_port.asm - Z80 hardware port inp(port) and outp(port, val)
	.SECTION	CODE
	.PUBLIC	_inp
	.PUBLIC	_outp
_inp:
	POP	DE
	POP	BC
	PUSH	BC
	PUSH	DE
	IN	L, (C)
	LD	H, 0
	RET
_outp:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	C, (IX+6)
	LD	B, (IX+7)
	LD	A, (IX+4)
	OUT	(C), A
	POP	IX
	RET
