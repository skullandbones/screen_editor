; rt_frame.asm - Compact shared IX/IY frame, compare, & cold-local helpers
; Frame helpers preserve HL, DE, and AF across entry/exit.
	.SECTION	CODE
	.PUBLIC	__cz_ent_ix
	.PUBLIC	__cz_ent_ixy
	.PUBLIC	__cz_ret_ix
	.PUBLIC	__cz_ret_ixy
	.PUBLIC	__cz_scmp_k
	.PUBLIC	__cz_sext_l
	.PUBLIC	__cz_ldix
	.PUBLIC	__cz_ldixp

__cz_ent_ix:
	POP	BC
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	BC
	RET

__cz_ent_ixy:
	POP	BC
	PUSH	IY
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	BC
	RET

__cz_ret_ix:
	LD	SP, IX
	POP	IX
	RET

__cz_ret_ixy:
	LD	SP, IX
	POP	IX
	POP	IY
	RET

__cz_scmp_k:
	LD	A, H
	XOR	80H
	LD	H, A
	OR	A
	SBC	HL, DE
	RET

__cz_sext_l:
	LD	A, L
	RLCA
	SBC	A, A
	LD	H, A
	RET

; __cz_ldix: inline 1-byte signed IX displacement -> HL = *(IX+d)
; Preserves BC, IX, IY; clobbers AF, DE.
__cz_ldix:
	POP	HL
	LD	A, (HL)
	INC	HL
	PUSH	HL
	LD	L, A
	RLCA
	SBC	A, A
	LD	H, A
	PUSH	IX
	POP	DE
	ADD	HL, DE
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	RET

; __cz_ldixp: inline 1-byte signed IX displacement -> PUSH *(IX+d)
; Preserves BC, IX, IY; clobbers AF, DE, HL.
__cz_ldixp:
	POP	HL
	LD	A, (HL)
	INC	HL
	EX	DE, HL
	LD	L, A
	RLCA
	SBC	A, A
	LD	H, A
	EX	DE, HL
	PUSH	HL
	PUSH	IX
	POP	HL
	ADD	HL, DE
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	EX	(SP), HL
	JP	(HL)
