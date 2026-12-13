; str_tok.asm - strtok(s, delim) stateful string tokenizer
	.SECTION	CODE
	.PUBLIC	_strtok

_strtok:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
	LD	A, H
	OR	L
	JR	NZ, _stk_go
	LD	HL, (_stk_pos)
	LD	A, H
	OR	L
	JR	Z, _stk_nul
_stk_go:
; Skip leading delimiter chars
_stk_skp:
	LD	A, (HL)
	OR	A
	JR	Z, _stk_end
	CALL	_stk_isd
	JR	NZ, _stk_beg
	INC	HL
	JR	_stk_skp
_stk_beg:
	PUSH	HL
; Scan until NUL or delimiter
_stk_scn:
	LD	A, (HL)
	OR	A
	JR	Z, _stk_last
	CALL	_stk_isd
	JR	Z, _stk_cut
	INC	HL
	JR	_stk_scn
_stk_cut:
	LD	(HL), 0
	INC	HL
	LD	(_stk_pos), HL
	POP	HL
	POP	IX
	RET
_stk_last:
	LD	HL, 0
	LD	(_stk_pos), HL
	POP	HL
	POP	IX
	RET
_stk_end:
	LD	HL, 0
	LD	(_stk_pos), HL
_stk_nul:
	LD	HL, 0
	POP	IX
	RET

; Check if char A is in NUL-terminated string DE -> Z if match, NZ if not
_stk_isd:
	PUSH	DE
	LD	B, A
_stk_ilp:
	LD	A, (DE)
	OR	A
	JR	Z, _stk_ino
	CP	B
	JR	Z, _stk_iyes
	INC	DE
	JR	_stk_ilp
_stk_iyes:
	POP	DE
	XOR	A
	RET
_stk_ino:
	POP	DE
	LD	A, 1
	OR	A
	RET

	.SECTION	BSS
_stk_pos:
	DS	2
