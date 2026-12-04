; std_atoi.asm - atoi(const char *s) -> int
	.SECTION	CODE
	.PUBLIC	_atoi
_atoi:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	EX	DE, HL
	LD	B, 0
__cz_at_sp:
	LD	A, (DE)
	CP	20H
	JR	Z, __cz_at_sk
	CP	09H
	JR	NZ, __cz_at_sg
__cz_at_sk:
	INC	DE
	JR	__cz_at_sp
__cz_at_sg:
	CP	2DH
	JR	NZ, __cz_at_pl
	LD	B, 1
	INC	DE
	JR	__cz_at_go
__cz_at_pl:
	CP	2BH
	JR	NZ, __cz_at_go
	INC	DE
__cz_at_go:
	LD	HL, 0
__cz_at_lp:
	LD	A, (DE)
	SUB	30H
	JR	C, __cz_at_dn
	CP	10
	JR	NC, __cz_at_dn
	PUSH	BC
	LD	B, H
	LD	C, L
	ADD	HL, HL
	ADD	HL, HL
	ADD	HL, BC
	ADD	HL, HL
	LD	C, A
	LD	B, 0
	ADD	HL, BC
	POP	BC
	INC	DE
	JR	__cz_at_lp
__cz_at_dn:
	LD	A, B
	OR	A
	RET	Z
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
	RET
