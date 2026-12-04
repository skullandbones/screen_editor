; rt_ldiv.asm - 32-bit unsigned & signed div/mod (8-bit RL/SUB/SBC safe)
	.SECTION	CODE
	.PUBLIC	__cz_ludiv
	.PUBLIC	__cz_lsdiv
	.EXTERN	__cz_lneg
	.EXTERN	_CZ_LRET
	.EXTERN	_CZ_LRET2
	.EXTERN	_CZ_LL
	.EXTERN	_CZ_LREM
	.EXTERN	_CZ_LR
	.EXTERN	_CZ_LR2
__cz_ludiv:
	EX	(SP), HL
	LD	(_CZ_LRET), HL
	POP	HL
	LD	(_CZ_LR), HL
	LD	(_CZ_LR+2), DE
	POP	HL
	LD	(_CZ_LL), HL
	POP	HL
	LD	(_CZ_LL+2), HL
	LD	HL, 0
	LD	(_CZ_LREM), HL
	LD	(_CZ_LREM+2), HL
	LD	A, 32
__cz_lud_lp:
	PUSH	AF
	LD	HL, _CZ_LL
	LD	B, 8
	OR	A
__cz_lud_sh:
	RL	(HL)
	INC	HL
	DJNZ	__cz_lud_sh
	LD	A, 0
	RLA
	PUSH	AF
	LD	HL, (_CZ_LREM)
	LD	BC, (_CZ_LR)
	LD	A, L
	SUB	C
	LD	L, A
	LD	A, H
	SBC	A, B
	LD	H, A
	PUSH	HL
	LD	HL, (_CZ_LREM+2)
	LD	BC, (_CZ_LR+2)
	LD	A, L
	SBC	A, C
	LD	L, A
	LD	A, H
	SBC	A, B
	LD	H, A
	POP	DE
	POP	BC
	JR	NC, __cz_lud_st
	DEC	B
	JR	NZ, __cz_lud_nx
__cz_lud_st:
	LD	(_CZ_LREM), DE
	LD	(_CZ_LREM+2), HL
	LD	A, (_CZ_LL)
	INC	A
	LD	(_CZ_LL), A
__cz_lud_nx:
	POP	AF
	DEC	A
	JR	NZ, __cz_lud_lp
	LD	HL, (_CZ_LL)
	LD	DE, (_CZ_LL+2)
	LD	BC, (_CZ_LRET)
	PUSH	BC
	RET
__cz_lsdiv:
	EX	(SP), HL
	LD	(_CZ_LRET2), HL
	POP	HL
	POP	BC
	LD	(_CZ_LL), BC
	POP	BC
	LD	(_CZ_LL+2), BC
	LD	A, B
	XOR	D
	PUSH	AF
	LD	A, B
	PUSH	AF
	BIT	7, D
	JR	Z, __cz_lsd_p1
	CALL	__cz_lneg
__cz_lsd_p1:
	LD	(_CZ_LR2), HL
	LD	(_CZ_LR2+2), DE
	LD	HL, (_CZ_LL)
	LD	DE, (_CZ_LL+2)
	BIT	7, D
	JR	Z, __cz_lsd_p2
	CALL	__cz_lneg
__cz_lsd_p2:
	PUSH	DE
	PUSH	HL
	LD	HL, (_CZ_LR2)
	LD	DE, (_CZ_LR2+2)
	CALL	__cz_ludiv
	POP	AF
	BIT	7, A
	JR	Z, __cz_lsd_rp
	PUSH	DE
	PUSH	HL
	LD	HL, (_CZ_LREM)
	LD	DE, (_CZ_LREM+2)
	CALL	__cz_lneg
	LD	(_CZ_LREM), HL
	LD	(_CZ_LREM+2), DE
	POP	HL
	POP	DE
__cz_lsd_rp:
	POP	AF
	BIT	7, A
	JR	Z, __cz_lsd_dn
	CALL	__cz_lneg
__cz_lsd_dn:
	LD	BC, (_CZ_LRET2)
	PUSH	BC
	RET
