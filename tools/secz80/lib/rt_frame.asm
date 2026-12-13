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
	.PUBLIC	__cz_ldixa
	.PUBLIC	__cz_ldix16
	.PUBLIC	__cz_ldix8u
	.PUBLIC	__cz_stix
	.PUBLIC	__cz_stind16
	.PUBLIC	__cz_stde16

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
; Preserves BC, DE, IX, IY; clobbers AF.
__cz_ldix:
	POP	HL
	LD	A, (HL)
	INC	HL
	PUSH	HL
	PUSH	DE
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
	POP	DE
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

; __cz_ldixa: inline 1-byte signed IX displacement -> HL = IX + d
; Preserves BC, IX, IY; clobbers AF, DE.
__cz_ldixa:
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
	RET

; __cz_ldix16: inline 16-bit IX displacement -> HL = IX + disp16
; Preserves BC, IX, IY; clobbers AF, DE.
__cz_ldix16:
	POP	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	INC	HL
	PUSH	HL
	PUSH	IX
	POP	HL
	ADD	HL, DE
	RET

; __cz_ldix8u: inline 1-byte signed IX displacement -> HL = (u8)*(IX+d)
; Preserves BC, DE, IX, IY; clobbers AF.
__cz_ldix8u:
	POP	HL
	LD	A, (HL)
	INC	HL
	PUSH	HL
	PUSH	DE
	LD	L, A
	RLCA
	SBC	A, A
	LD	H, A
	PUSH	IX
	POP	DE
	ADD	HL, DE
	LD	L, (HL)
	LD	H, 0
	POP	DE
	RET

; __cz_stix: inline 1-byte signed IX displacement -> *(IX+d) = HL
; Preserves BC, HL, IX, IY; clobbers AF, DE.
__cz_stix:
	EX	DE, HL
	POP	HL
	LD	A, (HL)
	INC	HL
	PUSH	HL
	LD	L, A
	RLCA
	SBC	A, A
	LD	H, A
	PUSH	BC
	PUSH	IX
	POP	BC
	ADD	HL, BC
	POP	BC
	LD	(HL), E
	INC	HL
	LD	(HL), D
	EX	DE, HL
	RET

; __cz_stind16: pop addr from stack, store HL at (addr), preserve BC/HL/IX/IY
; __cz_stde16 : store HL at (DE), preserve BC/HL/IX/IY
__cz_stind16:
	POP	DE
	EX	(SP), HL
	EX	DE, HL
	EX	(SP), HL
__cz_stde16:
	LD	A, L
	LD	(DE), A
	INC	DE
	LD	A, H
	LD	(DE), A
	RET
