; str_len.asm - Hand-tuned Z80 CPIR __fastcall strlen(const char *s)
	.SECTION	CODE
	.PUBLIC	_strlen
_strlen:
	XOR	A
	LD	BC, 0FFFFH
	CPIR
	LD	HL, 0FFFEH
	OR	A
	SBC	HL, BC
	RET
