; hb_far.asm - RomWBW HBIOS __far pointer load/store runtime (24-bit linear)
; Far RAM banks are allocated top-down from HB_APP_FIRST + HB_APP_COUNT - 1
; so __far data never collides with bottom-up __banked code banks.
	.SECTION	CODE
	.PUBLIC	___cz_far_init
	.PUBLIC	___cz_far_top
	.PUBLIC	___cz_far_ld8
	.PUBLIC	___cz_far_ld16
	.PUBLIC	___cz_far_ld32
	.PUBLIC	___cz_far_st8
	.PUBLIC	___cz_far_st16
	.PUBLIC	___cz_far_st32
	.PUBLIC	_hb_far_size

___cz_far_init:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	IX
	PUSH	IY
	LD	B, 0F8H
	LD	C, 0F5H
	RST	08H
	LD	A, L
	LD	(_cz_far_cnt), A
	ADD	A, H
	DEC	A
	LD	(___cz_far_top), A
	POP	IY
	POP	IX
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

; Internal: DE:HL (24-bit linear far addr) -> D = phys bank, HL = 0..7FFFH
_far_xlate:
	LD	A, (___cz_far_top)
	OR	A
	CALL	Z, ___cz_far_init
	LD	A, H
	RLA
	LD	A, E
	RLA
	LD	C, A
	LD	A, (___cz_far_top)
	SUB	C
	LD	D, A
	RES	7, H
	RET

; Internal: increment 32-bit DE:HL by 1
_far_inc32:
	INC	HL
	LD	A, H
	OR	L
	RET	NZ
	INC	DE
	RET

; Internal: read 1 byte at far DE:HL into A (preserves DE, HL, IX, IY)
_far_peek1:
	PUSH	DE
	PUSH	HL
	PUSH	BC
	CALL	_far_xlate
	LD	B, 0FAH
	PUSH	IX
	PUSH	IY
	RST	08H
	POP	IY
	POP	IX
	LD	A, E
	POP	BC
	POP	HL
	POP	DE
	RET

; Internal: write byte A to far DE:HL (preserves DE, HL, IX, IY)
_far_poke1:
	PUSH	DE
	PUSH	HL
	PUSH	BC
	PUSH	AF
	CALL	_far_xlate
	POP	AF
	LD	E, A
	LD	B, 0FBH
	PUSH	IX
	PUSH	IY
	RST	08H
	POP	IY
	POP	IX
	POP	BC
	POP	HL
	POP	DE
	RET

___cz_far_ld8:
	CALL	_far_peek1
	LD	L, A
	LD	H, 0
	RET

___cz_far_ld16:
	CALL	_far_peek1
	PUSH	AF
	CALL	_far_inc32
	CALL	_far_peek1
	LD	H, A
	POP	AF
	LD	L, A
	RET

___cz_far_ld32:
	CALL	_far_peek1
	LD	(_cz_fv0), A
	CALL	_far_inc32
	CALL	_far_peek1
	LD	(_cz_fv1), A
	CALL	_far_inc32
	CALL	_far_peek1
	LD	(_cz_fv2), A
	CALL	_far_inc32
	CALL	_far_peek1
	LD	D, A
	LD	A, (_cz_fv2)
	LD	E, A
	LD	HL, (_cz_fv0)
	RET

; Stack at entry: (SP)=ret, (SP+2)=far_lo, (SP+4)=far_hi; HL=val
___cz_far_st8:
	LD	(_cz_fv0), HL
	POP	BC
	LD	(_cz_fret), BC
	POP	HL
	POP	DE
	LD	A, (_cz_fv0)
	CALL	_far_poke1
	LD	HL, (_cz_fv0)
	LD	BC, (_cz_fret)
	PUSH	BC
	RET

___cz_far_st16:
	LD	(_cz_fv0), HL
	POP	BC
	LD	(_cz_fret), BC
	POP	HL
	POP	DE
	LD	A, (_cz_fv0)
	CALL	_far_poke1
	CALL	_far_inc32
	LD	A, (_cz_fv1)
	CALL	_far_poke1
	LD	HL, (_cz_fv0)
	LD	BC, (_cz_fret)
	PUSH	BC
	RET

___cz_far_st32:
	LD	(_cz_fv0), HL
	LD	(_cz_fv2), DE
	POP	BC
	LD	(_cz_fret), BC
	POP	HL
	POP	DE
	LD	A, (_cz_fv0)
	CALL	_far_poke1
	CALL	_far_inc32
	LD	A, (_cz_fv1)
	CALL	_far_poke1
	CALL	_far_inc32
	LD	A, (_cz_fv2)
	CALL	_far_poke1
	CALL	_far_inc32
	LD	A, (_cz_fv3)
	CALL	_far_poke1
	LD	HL, (_cz_fv0)
	LD	DE, (_cz_fv2)
	LD	BC, (_cz_fret)
	PUSH	BC
	RET

_hb_far_size:
	LD	A, (___cz_far_top)
	OR	A
	CALL	Z, ___cz_far_init
	LD	A, (_cz_far_cnt)
	LD	E, A
	SRL	E
	LD	D, 0
	RRA
	AND	80H
	LD	H, A
	LD	L, 0
	RET

	.SECTION	BSS
___cz_far_top:	DS	1
_cz_far_cnt:	DS	1
_cz_fret:	DS	2
_cz_fv0:	DS	1
_cz_fv1:	DS	1
_cz_fv2:	DS	1
_cz_fv3:	DS	1
