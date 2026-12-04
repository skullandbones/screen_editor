; mem_cpy.asm - Hand-tuned Z80 LDIR memcpy(dst, src, n) -> dst
	.SECTION	CODE
	.PUBLIC	_memcpy
_memcpy:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+8)
	LD	D, (IX+9)
	PUSH	DE
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
	LD	A, B
	OR	C
	JR	Z, __cz_mcpy_dn
	LDIR
__cz_mcpy_dn:
	POP	HL
	POP	IX
	RET
