; std_stol.asm - strtol, strtoul, atol (base 0 or 2..36, endptr, ERANGE)
	.SECTION	CODE
	.PUBLIC	_strtol
	.PUBLIC	_strtoul
	.PUBLIC	_atol
	.EXTERN	__cz_lneg
	.EXTERN	__cz_set_err

; long atol(const char *s)
_atol:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	PUSH	HL
	LD	HL, 0
	PUSH	HL
	LD	HL, 10
	PUSH	HL
	CALL	_strtol
	POP	BC
	POP	BC
	POP	BC
	RET

; unsigned long strtoul(const char *s, char **endptr, int base)
_strtoul:
	LD	A, 1
	JR	_st_ent

; long strtol(const char *s, char **endptr, int base)
_strtol:
	XOR	A
_st_ent:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	(_st_uns), A
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_st_org), HL
	LD	(_st_ptr), HL
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	(_st_ep), DE
	LD	A, (IX+4)
	LD	(_st_bas), A
	XOR	A
	LD	(_st_neg), A
	LD	(_st_dig), A
	LD	(_st_ovf), A
	LD	HL, 0
	LD	(_st_vlo), HL
	LD	(_st_vhi), HL

; Validate base: 0 or 2..36
	LD	A, (IX+5)
	OR	A
	JR	NZ, _st_b_inv
	LD	A, (_st_bas)
	OR	A
	JR	Z, _st_ws
	CP	2
	JR	C, _st_b_inv
	CP	37
	JR	C, _st_ws
_st_b_inv:
	LD	A, 22
	CALL	__cz_set_err
	LD	HL, 0
	LD	DE, 0
	JP	_st_ste

; Skip leading whitespace
_st_ws:
	LD	HL, (_st_ptr)
_st_wlp:
	LD	A, (HL)
	CP	20H
	JR	Z, _st_wnx
	CP	09H
	JR	C, _st_sgn
	CP	0EH
	JR	NC, _st_sgn
_st_wnx:
	INC	HL
	JR	_st_wlp

; Optional '+' / '-'
_st_sgn:
	CP	2DH
	JR	Z, _st_sm
	CP	2BH
	JR	Z, _st_sp
	JR	_st_pfx
_st_sm:
	LD	A, 1
	LD	(_st_neg), A
_st_sp:
	INC	HL

; Base detection (0, 0x/0X, 0oct)
_st_pfx:
	LD	A, (_st_bas)
	OR	A
	JR	NZ, _st_b16
	LD	A, (HL)
	CP	30H
	JR	NZ, _st_s10
	INC	HL
	LD	A, (HL)
	CP	78H
	JR	Z, _st_s16
	CP	58H
	JR	Z, _st_s16
	DEC	HL
	LD	A, 8
	LD	(_st_bas), A
	JR	_st_dl0
_st_s16:
	INC	HL
	LD	A, (HL)
	CALL	_st_ch2d
	JR	C, _st_s16b
	CP	16
	JR	C, _st_s16y
_st_s16b:
	DEC	HL
	DEC	HL
	LD	A, 10
	LD	(_st_bas), A
	JR	_st_dl0
_st_s16y:
	LD	A, 16
	LD	(_st_bas), A
	JR	_st_dl0
_st_s10:
	LD	A, 10
	LD	(_st_bas), A
	JR	_st_dl0
_st_b16:
	CP	16
	JR	NZ, _st_dl0
	LD	A, (HL)
	CP	30H
	JR	NZ, _st_dl0
	INC	HL
	LD	A, (HL)
	CP	78H
	JR	Z, _st_p16
	CP	58H
	JR	Z, _st_p16
	DEC	HL
	JR	_st_dl0
_st_p16:
	INC	HL
	LD	A, (HL)
	CALL	_st_ch2d
	JR	C, _st_p16b
	CP	16
	JR	C, _st_dl0
_st_p16b:
	DEC	HL
	DEC	HL

; Digit accumulation loop
_st_dl0:
	LD	(_st_ptr), HL
_st_dlp:
	LD	HL, (_st_ptr)
	LD	A, (HL)
	CALL	_st_ch2d
	JR	C, _st_ddn
	LD	B, A
	LD	A, (_st_bas)
	CP	B
	JR	Z, _st_ddn
	JR	C, _st_ddn
	LD	A, 1
	LD	(_st_dig), A
	INC	HL
	LD	(_st_ptr), HL
; Check overflow before multiplying: compute val * base + B
	LD	A, (_st_ovf)
	OR	A
	JR	NZ, _st_dlp
; Save old high word to detect unsigned wrap
	LD	A, B
	LD	(_st_cur), A
; Detect multiply overflow: check if old >= (0xFFFFFFFF / base)
; Simpler: shift-add 32-bit val * base checking carry!
	CALL	_st_mulb
	JR	NC, _st_add
	LD	A, 1
	LD	(_st_ovf), A
	JR	_st_dlp
_st_add:
	LD	HL, (_st_vlo)
	LD	DE, (_st_vhi)
	LD	A, (_st_cur)
	LD	C, A
	LD	B, 0
	ADD	HL, BC
	JR	NC, _st_anc
	INC	DE
	LD	A, D
	OR	E
	JR	NZ, _st_anc
	LD	A, 1
	LD	(_st_ovf), A
_st_anc:
	LD	(_st_vlo), HL
	LD	(_st_vhi), DE
	JR	_st_dlp

_st_ddn:
	LD	A, (_st_dig)
	OR	A
	JR	NZ, _st_hasd
	LD	HL, (_st_org)
	LD	(_st_ptr), HL
	LD	HL, 0
	LD	DE, 0
	JR	_st_ste

_st_hasd:
	LD	HL, (_st_vlo)
	LD	DE, (_st_vhi)
	LD	A, (_st_uns)
	OR	A
	JR	NZ, _st_uout
; Signed strtol clamping & negation
	LD	A, (_st_ovf)
	OR	A
	JR	NZ, _st_sov
	LD	A, (_st_neg)
	OR	A
	JR	Z, _st_spos
; Negative: allow up to 0x80000000
	BIT	7, D
	JR	Z, _st_dneg
	LD	A, D
	CP	80H
	JR	NZ, _st_sov
	LD	A, E
	OR	H
	OR	L
	JR	NZ, _st_sov
	JR	_st_ste
_st_dneg:
	CALL	__cz_lneg
	JR	_st_ste
_st_spos:
	BIT	7, D
	JR	Z, _st_ste
_st_sov:
	LD	A, 34
	CALL	__cz_set_err
	LD	A, (_st_neg)
	OR	A
	JR	Z, _st_smax
	LD	HL, 0000H
	LD	DE, 8000H
	JR	_st_ste
_st_smax:
	LD	HL, 0FFFFH
	LD	DE, 7FFFH
	JR	_st_ste

; Unsigned strtoul
_st_uout:
	LD	A, (_st_ovf)
	OR	A
	JR	Z, _st_uneg
	LD	A, 34
	CALL	__cz_set_err
	LD	HL, 0FFFFH
	LD	DE, 0FFFFH
	JR	_st_ste
_st_uneg:
	LD	A, (_st_neg)
	OR	A
	JR	Z, _st_ste
	CALL	__cz_lneg

; Store *endptr if non-NULL
_st_ste:
	PUSH	DE
	PUSH	HL
	LD	HL, (_st_ep)
	LD	A, H
	OR	L
	JR	Z, _st_ret
	LD	DE, (_st_ptr)
	LD	(HL), E
	INC	HL
	LD	(HL), D
_st_ret:
	POP	HL
	POP	DE
	POP	IX
	RET

; Multiply 32-bit (_st_vhi:_st_vlo) by (_st_bas) with carry overflow check
_st_mulb:
	LD	HL, 0
	LD	(_st_alo), HL
	LD	(_st_ahi), HL
	LD	HL, (_st_vlo)
	LD	DE, (_st_vhi)
	LD	A, (_st_bas)
	LD	C, A
_st_mlp:
	LD	A, C
	OR	A
	JR	Z, _st_mdn
	SRL	C
	JR	NC, _st_mdbl
; acc += DE:HL
	PUSH	BC
	PUSH	HL
	PUSH	DE
	LD	BC, (_st_alo)
	ADD	HL, BC
	LD	(_st_alo), HL
	LD	HL, (_st_ahi)
	ADC	HL, DE
	LD	(_st_ahi), HL
	POP	DE
	POP	HL
	POP	BC
	RET	C
_st_mdbl:
	LD	A, C
	OR	A
	JR	Z, _st_mdn
; DE:HL <<= 1
	ADD	HL, HL
	RL	E
	RL	D
	RET	C
	JR	_st_mlp
_st_mdn:
	LD	HL, (_st_alo)
	LD	(_st_vlo), HL
	LD	HL, (_st_ahi)
	LD	(_st_vhi), HL
	OR	A
	RET

; Convert ASCII char A -> digit 0..35; CF=1 if invalid
_st_ch2d:
	CP	30H
	RET	C
	CP	3AH
	JR	NC, _st_ca
	SUB	30H
	OR	A
	RET
_st_ca:
	AND	0DFH
	CP	41H
	RET	C
	CP	5BH
	JR	C, _st_caz
	SCF
	RET
_st_caz:
	SUB	37H
	OR	A
	RET

	.SECTION	BSS
_st_org:
	DS	2
_st_ptr:
	DS	2
_st_ep:
	DS	2
_st_vlo:
	DS	2
_st_vhi:
	DS	2
_st_alo:
	DS	2
_st_ahi:
	DS	2
_st_bas:
	DS	1
_st_uns:
	DS	1
_st_neg:
	DS	1
_st_dig:
	DS	1
_st_ovf:
	DS	1
_st_cur:
	DS	1
