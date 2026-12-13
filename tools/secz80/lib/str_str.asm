; str_str.asm - strstr(hay, ndl) -> first match or NULL
	.SECTION	CODE
	.PUBLIC	_strstr

_strstr:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
; Empty needle returns hay immediately
	LD	A, (DE)
	OR	A
	JR	Z, _sst_ok
_sst_lp:
	LD	A, (HL)
	OR	A
	JR	Z, _sst_no
	PUSH	HL
	PUSH	DE
_sst_in:
	LD	A, (DE)
	OR	A
	JR	Z, _sst_hit
	CP	(HL)
	JR	NZ, _sst_mis
	INC	HL
	INC	DE
	JR	_sst_in
_sst_hit:
	POP	DE
	POP	HL
_sst_ok:
	POP	IX
	RET
_sst_mis:
	POP	DE
	POP	HL
	INC	HL
	JR	_sst_lp
_sst_no:
	LD	HL, 0
	POP	IX
	RET
