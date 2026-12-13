; str_chr.asm - __callee strchr(s, ch) -> char * or NULL (matches '\0')
	.SECTION	CODE
	.PUBLIC	_strchr

_strchr:
	POP	DE
	POP	BC
	POP	HL
	PUSH	DE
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
	RET
