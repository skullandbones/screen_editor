; io_getc.asm - getchar() via CP/M BDOS Call 1
	.SECTION	CODE
	.PUBLIC	_getchar
_getchar:
	LD	C, 1
	PUSH	IY
	CALL	0005H
	POP	IY
	LD	L, A
	LD	H, 0
	RET
