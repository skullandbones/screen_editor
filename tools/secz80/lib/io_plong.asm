; io_plong.asm - print_long(v) and print_ulong(v)
	.SECTION	CODE
	.PUBLIC	_print_long
	.PUBLIC	_print_ulong
	.EXTERN	__cz_putc_hl
	.EXTERN	__cz_ludiv
	.EXTERN	__cz_lneg
	.EXTERN	_CZ_LREM
_print_long:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	E, (IX+6)
	LD	D, (IX+7)
	POP	IX
	BIT	7, D
	JR	Z, __cz_plu_go
	PUSH	DE
	PUSH	HL
	LD	HL, 002DH
	CALL	__cz_putc_hl
	POP	HL
	POP	DE
	CALL	__cz_lneg
	JR	__cz_plu_go
_print_ulong:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	E, (IX+6)
	LD	D, (IX+7)
	POP	IX
__cz_plu_go:
	LD	A, H
	OR	L
	OR	D
	OR	E
	JR	NZ, __cz_pl_nz
	LD	HL, 0030H
	JP	__cz_putc_hl
__cz_pl_nz:
	LD	B, 0
__cz_pl_lp:
	LD	A, H
	OR	L
	OR	D
	OR	E
	JR	Z, __cz_pl_out
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	DE, 0
	LD	HL, 10
	CALL	__cz_ludiv
	POP	BC
	LD	A, (_CZ_LREM)
	ADD	A, 30H
	PUSH	AF
	INC	B
	JR	__cz_pl_lp
__cz_pl_out:
	POP	AF
	PUSH	BC
	LD	L, A
	LD	H, 0
	CALL	__cz_putc_hl
	POP	BC
	DJNZ	__cz_pl_out
	RET
