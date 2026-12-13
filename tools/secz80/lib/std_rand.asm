; std_rand.asm - ANSI C89 LCG rand() & srand(seed) (RAND_MAX = 32767)
; next = next * 1103515245UL + 12345UL; return (next >> 16) & 0x7FFF;
; 1103515245 = 0x41C64E6D, 12345 = 0x00003039
	.SECTION	CODE
	.PUBLIC	_rand
	.PUBLIC	_srand
	.EXTERN	__cz_lmul

_srand:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	LD	(_rn_lo), HL
	LD	HL, 0
	LD	(_rn_hi), HL
	RET

_rand:
	LD	HL, (_rn_hi)
	PUSH	HL
	LD	HL, (_rn_lo)
	PUSH	HL
	LD	DE, 41C6H
	LD	HL, 4E6DH
	CALL	__cz_lmul
	LD	BC, 3039H
	ADD	HL, BC
	JR	NC, _rn_nc
	INC	DE
_rn_nc:
	LD	(_rn_lo), HL
	LD	(_rn_hi), DE
	EX	DE, HL
	RES	7, H
	RET

	.SECTION	DATA
_rn_lo:
	DW	1
_rn_hi:
	DW	0
