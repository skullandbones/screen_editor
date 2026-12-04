; mem_set.asm - Hand-tuned Z80 LDIR memset(dst, ch, n) -> dst
	.SECTION	CODE
	.PUBLIC	_memset
_memset:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	PUSH	HL
	LD	C, (IX+4)
	LD	B, (IX+5)
	LD	A, B
	OR	C
	JR	Z, __cz_mset_dn
	LD	A, (IX+6)
	LD	(HL), A
	DEC	BC
	LD	A, B
	OR	C
	JR	Z, __cz_mset_dn
	LD	D, H
	LD	E, L
	INC	DE
	LDIR
__cz_mset_dn:
	POP	HL
	POP	IX
	RET
