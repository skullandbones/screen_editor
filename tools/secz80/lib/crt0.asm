; crt0.asm - CP/M-80 CCP-preserving C startup (CZ80 Phase 3)
	.SECTION	CODE
	.PUBLIC	_CZ_START
	.PUBLIC	_CZ_SAVED_SP
	.EXTERN	_main
	.EXTERN	__bss_start
	.EXTERN	__bss_size
_CZ_START:
	LD	(_CZ_SAVED_SP), SP
	LD	SP, 0D000H
	LD	BC, __bss_size
	LD	A, B
	OR	C
	JR	Z, _cz_bss_ok
	LD	HL, __bss_start
	LD	(HL), 0
	DEC	BC
	LD	A, B
	OR	C
	JR	Z, _cz_bss_ok
	LD	D, H
	LD	E, L
	INC	DE
	LDIR
_cz_bss_ok:
	PUSH	HL
	PUSH	HL
	CALL	_main
	LD	SP, (_CZ_SAVED_SP)
	RET
	.SECTION	DATA
_CZ_SAVED_SP:
	DW	0
