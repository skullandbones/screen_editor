; io_getc.asm - getchar() via CP/M BDOS Call 1
	.SECTION	CODE
	.PUBLIC	_getchar
_getchar:
	LD	C, 1
	CALL	0005H
	LD	L, A
	LD	H, 0
	RET
