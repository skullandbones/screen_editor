; str_icmp.asm - strcasecmp(a, b) and strncasecmp(a, b, n)
	.SECTION	CODE
	.PUBLIC	_strcasecmp
	.PUBLIC	_strncasecmp

_strcasecmp:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	L, (IX+4)
	LD	H, (IX+5)
_sic_lp:
	LD	A, (DE)
	CALL	_sic_up
	LD	B, A
	LD	A, (HL)
	CALL	_sic_up
	LD	C, A
	LD	A, B
	SUB	C
	JR	NZ, _sic_df
	LD	A, B
	OR	A
	JR	Z, _sic_eq
	INC	DE
	INC	HL
	JR	_sic_lp

_strncasecmp:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+8)
	LD	D, (IX+9)
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
_snic_lp:
	LD	A, B
	OR	C
	JR	Z, _sic_eq
	PUSH	BC
	LD	A, (DE)
	CALL	_sic_up
	LD	B, A
	LD	A, (HL)
	CALL	_sic_up
	LD	C, A
	LD	A, B
	SUB	C
	POP	BC
	JR	NZ, _sic_df
	LD	A, (DE)
	OR	A
	JR	Z, _sic_eq
	INC	DE
	INC	HL
	DEC	BC
	JR	_snic_lp

_sic_df:
	LD	L, A
	SBC	A, A
	LD	H, A
	POP	IX
	RET
_sic_eq:
	LD	HL, 0
	POP	IX
	RET

_sic_up:
	CP	'a'
	RET	C
	CP	'z'+1
	RET	NC
	SUB	32
	RET
