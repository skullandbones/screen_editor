; mem_chr.asm - Hand-tuned Z80 CPIR memchr(s, ch, n) -> void * or NULL
	.SECTION	CODE
	.PUBLIC	_memchr

_memchr:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	A, (IX+6)
	LD	C, (IX+4)
	LD	B, (IX+5)
	PUSH	AF
	LD	A, B
	OR	C
	JR	Z, _mch_no
	POP	AF
	CPIR
	JR	NZ, _mch_nul
	DEC	HL
	POP	IX
	RET
_mch_no:
	POP	AF
_mch_nul:
	LD	HL, 0
	POP	IX
	RET
