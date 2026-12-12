; str_chr.asm - strchr(s, ch) -> char * or NULL (matches '\0' too)
	.SECTION	CODE
	.PUBLIC	_strchr

_strchr:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	C, (IX+4)
_sch_lp:
	LD	A, (HL)
	CP	C
	JR	Z, _sch_ok
	OR	A
	JR	Z, _sch_no
	INC	HL
	JR	_sch_lp
_sch_no:
	LD	HL, 0
_sch_ok:
	POP	IX
	RET
