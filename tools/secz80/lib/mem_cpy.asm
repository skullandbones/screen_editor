; mem_cpy.asm - Hand-tuned Z80 LDIR __callee memcpy(dst, src, n) -> dst
	.SECTION	CODE
	.PUBLIC	_memcpy
_memcpy:
	POP	HL
	POP	BC
	POP	DE
	EX	(SP), HL
	PUSH	HL
	EX	DE, HL
	LD	A, B
	OR	C
	JR	Z, __cz_mcpy_dn
	LDIR
__cz_mcpy_dn:
	POP	HL
	RET
