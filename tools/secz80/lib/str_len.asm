; str_len.asm - Hand-tuned Z80 CPIR strlen(const char *s)
	.SECTION	CODE
	.PUBLIC	_strlen
_strlen:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	XOR	A
	LD	BC, 0FFFFH
	CPIR
	LD	HL, 0FFFEH
	OR	A
	SBC	HL, BC
	RET
