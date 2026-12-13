; std_labs.asm - __fastcall long labs(long x) -> DE:HL (arg in DE:HL)
	.SECTION	CODE
	.PUBLIC	_labs
	.EXTERN	__cz_lneg

_labs:
	BIT	7, D
	RET	Z
	JP	__cz_lneg
