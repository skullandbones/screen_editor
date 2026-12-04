; rt_sh16.asm - 16-bit shifts (DE << HL, DE >> HL unsigned/signed)
	.SECTION	CODE
	.PUBLIC	__cz_shl16
	.PUBLIC	__cz_lsr16
	.PUBLIC	__cz_asr16
__cz_shl16:
	EX	DE, HL
	LD	A, E
	AND	0FH
	RET	Z
	LD	B, A
__cz_shl_lp:
	ADD	HL, HL
	DJNZ	__cz_shl_lp
	RET
__cz_lsr16:
	EX	DE, HL
	LD	A, E
	AND	0FH
	RET	Z
	LD	B, A
__cz_lsr_lp:
	SRL	H
	RR	L
	DJNZ	__cz_lsr_lp
	RET
__cz_asr16:
	EX	DE, HL
	LD	A, E
	AND	0FH
	RET	Z
	LD	B, A
__cz_asr_lp:
	SRA	H
	RR	L
	DJNZ	__cz_asr_lp
	RET
