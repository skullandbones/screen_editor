; std_itoa.asm - itoa, utoa, ltoa (radix 2..36) for SECZ80 LIBC.LIB
	.SECTION	CODE
	.PUBLIC	_itoa
	.PUBLIC	_utoa
	.PUBLIC	_ltoa
	.EXTERN	__cz_ludiv
	.EXTERN	__cz_lneg
	.EXTERN	_CZ_LREM

; char *itoa(int val, char *buf, int radix)
_itoa:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	A, (IX+4)
	LD	(_it_rad), A
	LD	(_it_buf), DE
	XOR	A
	LD	(_it_neg), A
	LD	A, (_it_rad)
	CP	10
	JR	NZ, _it_u16
	BIT	7, H
	JR	Z, _it_u16
	LD	A, 1
	LD	(_it_neg), A
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
_it_u16:
	LD	DE, 0
	JR	_it_fmt

; char *utoa(unsigned int val, char *buf, int radix)
_utoa:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	A, (IX+4)
	LD	(_it_rad), A
	LD	(_it_buf), DE
	XOR	A
	LD	(_it_neg), A
	LD	DE, 0
	JR	_it_fmt

; char *ltoa(long val, char *buf, int radix)
; Stack: IX+8..11=val32, IX+6..7=buf, IX+4..5=radix
_ltoa:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	E, (IX+10)
	LD	D, (IX+11)
	LD	C, (IX+6)
	LD	B, (IX+7)
	LD	(_it_buf), BC
	LD	A, (IX+4)
	LD	(_it_rad), A
	XOR	A
	LD	(_it_neg), A
	LD	A, (_it_rad)
	CP	10
	JR	NZ, _it_fmt
	BIT	7, D
	JR	Z, _it_fmt
	LD	A, 1
	LD	(_it_neg), A
	CALL	__cz_lneg

; Format unsigned 32-bit DE:HL in base _it_rad into _it_buf
_it_fmt:
	LD	A, (_it_rad)
	CP	2
	JR	C, _it_b10
	CP	37
	JR	C, _it_rok
_it_b10:
	LD	A, 10
	LD	(_it_rad), A
_it_rok:
	LD	BC, (_it_buf)
	LD	(_it_p), BC
	LD	A, H
	OR	L
	OR	D
	OR	E
	JR	NZ, _it_lp
	LD	HL, (_it_p)
	LD	(HL), 30H
	INC	HL
	LD	(HL), 0
	LD	HL, (_it_buf)
	POP	IX
	RET
_it_lp:
	LD	A, H
	OR	L
	OR	D
	OR	E
	JR	Z, _it_sgn
	PUSH	DE
	PUSH	HL
	LD	DE, 0
	LD	A, (_it_rad)
	LD	L, A
	LD	H, 0
	CALL	__cz_ludiv
	LD	A, (_CZ_LREM)
	CP	10
	JR	C, _it_d0
	ADD	A, 57H
	JR	_it_ds
_it_d0:
	ADD	A, 30H
_it_ds:
	PUSH	HL
	LD	HL, (_it_p)
	LD	(HL), A
	INC	HL
	LD	(_it_p), HL
	POP	HL
	JR	_it_lp
_it_sgn:
	LD	A, (_it_neg)
	OR	A
	JR	Z, _it_rev
	LD	HL, (_it_p)
	LD	(HL), 2DH
	INC	HL
	LD	(_it_p), HL
_it_rev:
	LD	HL, (_it_p)
	LD	(HL), 0
	DEC	HL
	LD	DE, (_it_buf)
_it_rlp:
; Reverse [DE..HL] in place while DE < HL
	PUSH	HL
	OR	A
	SBC	HL, DE
	POP	HL
	JR	Z, _it_dn
	JR	C, _it_dn
	LD	A, (DE)
	LD	B, (HL)
	LD	(HL), A
	LD	A, B
	LD	(DE), A
	INC	DE
	DEC	HL
	JR	_it_rlp
_it_dn:
	LD	HL, (_it_buf)
	POP	IX
	RET

	.SECTION	BSS
_it_buf:
	DS	2
_it_p:
	DS	2
_it_rad:
	DS	1
_it_neg:
	DS	1
