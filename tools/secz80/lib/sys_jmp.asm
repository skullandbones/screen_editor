; sys_jmp.asm - Z80 setjmp(jmp_buf) & longjmp(jmp_buf, val)
; jmp_buf[5] layout (10 bytes):
;   +0..1  SP (post-RET SP pointing at caller's env arg slot)
;   +2..3  IX
;   +4..5  IY
;   +6..7  BC
;   +8..9  PC (return address)
	.SECTION	CODE
	.PUBLIC	_setjmp
	.PUBLIC	_longjmp

_setjmp:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
; HL = env, DE = ret_PC; save SP+2 (post-RET SP) into env[0]
	PUSH	HL
	LD	HL, 4
	ADD	HL, SP
	EX	DE, HL
	POP	HL
; Wait: DE now holds SP+2, ret_PC is on top of stack!
	LD	(HL), E
	INC	HL
	LD	(HL), D
	INC	HL
; Save IX
	PUSH	IX
	POP	DE
	LD	(HL), E
	INC	HL
	LD	(HL), D
	INC	HL
; Save IY
	PUSH	IY
	POP	DE
	LD	(HL), E
	INC	HL
	LD	(HL), D
	INC	HL
; Save BC
	LD	(HL), C
	INC	HL
	LD	(HL), B
	INC	HL
; Save return PC (currently at top of stack)
	POP	DE
	PUSH	DE
	LD	(HL), E
	INC	HL
	LD	(HL), D
	LD	HL, 0
	RET

_longjmp:
	POP	DE
	POP	HL
	POP	DE
; DE = env, HL = val (ANSI C89: val == 0 becomes 1)
	LD	A, H
	OR	L
	JR	NZ, _lj_nz
	INC	HL
_lj_nz:
	LD	(_lj_val), HL
	EX	DE, HL
; Load saved SP into DE, switch SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	INC	HL
	EX	DE, HL
	LD	SP, HL
	EX	DE, HL
; Restore IX
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	INC	HL
	PUSH	DE
	POP	IX
; Restore IY
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	INC	HL
	PUSH	DE
	POP	IY
; Restore BC
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
; Load return PC and jump via PUSH+RET
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	PUSH	DE
	LD	HL, (_lj_val)
	RET

	.SECTION	BSS
_lj_val:
	DS	2
