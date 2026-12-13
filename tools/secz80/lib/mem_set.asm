; mem_set.asm - Hand-tuned Z80 LDIR __callee memset(dst, ch, n) -> dst
	.SECTION	CODE
	.PUBLIC	_memset
_memset:
	POP	HL
	POP	BC
	POP	DE
	EX	(SP), HL
	PUSH	HL
	LD	A, B
	OR	C
	JR	Z, __cz_mset_dn
	LD	(HL), E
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
	RET
