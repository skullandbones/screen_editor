; io_fseek.asm - fseek, ftell, rewind, feof, ferror, clearerr
	.SECTION	CODE
	.PUBLIC	_fseek
	.PUBLIC	_ftell
	.PUBLIC	_rewind
	.PUBLIC	_feof
	.PUBLIC	_ferror
	.PUBLIC	_clearerr
	.EXTERN	_lseek

; int fseek(FILE *fp, long offset, int whence)
; Stack: IX+4..5=whence, IX+6..9=offset, IX+10..11=fp
_fseek:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+10)
	LD	H, (IX+11)
	LD	A, H
	OR	L
	JR	Z, _fsk_er
	LD	C, (IX+4)
	LD	B, (IX+5)
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	(_fsk_lo), DE
	LD	E, (IX+8)
	LD	D, (IX+9)
	LD	(_fsk_hi), DE
	PUSH	HL
	POP	IX
	BIT	0, (IX+1)
	JR	Z, _fsk_er
	RES	4, (IX+1)
	RES	6, (IX+1)
	LD	L, (IX+0)
	LD	H, 0
	PUSH	HL
	LD	HL, (_fsk_hi)
	PUSH	HL
	LD	HL, (_fsk_lo)
	PUSH	HL
	PUSH	BC
	CALL	_lseek
	POP	BC
	POP	BC
	POP	BC
	POP	BC
	BIT	7, D
	JR	NZ, _fsk_er
	LD	HL, 0
	POP	IX
	RET
_fsk_er:
	LD	HL, 0FFFFH
	POP	IX
	RET

; long ftell(FILE *fp) -> DE:HL
_ftell:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _ftl_er
	PUSH	HL
	POP	IX
	BIT	0, (IX+1)
	JR	Z, _ftl_er
	LD	L, (IX+0)
	LD	H, 0
	PUSH	HL
	LD	HL, 0
	PUSH	HL
	PUSH	HL
	LD	HL, 1
	PUSH	HL
	CALL	_lseek
	POP	BC
	POP	BC
	POP	BC
	POP	BC
	BIT	7, D
	JR	NZ, _ftl_er
	BIT	6, (IX+1)
	JR	Z, _ftl_ok
; Subtract 1 for pushed-back ungetc char if pos > 0
	LD	A, H
	OR	L
	OR	D
	OR	E
	JR	Z, _ftl_ok
	LD	BC, 1
	OR	A
	SBC	HL, BC
	JR	NC, _ftl_ok
	DEC	DE
_ftl_ok:
	POP	IX
	RET
_ftl_er:
	LD	HL, 0FFFFH
	LD	DE, 0FFFFH
	POP	IX
	RET

; void rewind(FILE *fp)
_rewind:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _rw_dn
	PUSH	HL
	POP	IX
	RES	4, (IX+1)
	RES	5, (IX+1)
	RES	6, (IX+1)
	LD	L, (IX+0)
	LD	H, 0
	PUSH	HL
	LD	HL, 0
	PUSH	HL
	PUSH	HL
	PUSH	HL
	CALL	_lseek
	POP	BC
	POP	BC
	POP	BC
	POP	BC
_rw_dn:
	POP	IX
	RET

; int feof(FILE *fp)
_feof:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	LD	A, H
	OR	L
	JR	Z, _fe_z
	INC	HL
	LD	A, (HL)
	AND	10H
	LD	HL, 0
	RET	Z
	INC	HL
	RET
_fe_z:
	LD	HL, 0
	RET

; int ferror(FILE *fp)
_ferror:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	LD	A, H
	OR	L
	JR	Z, _frr_z
	INC	HL
	LD	A, (HL)
	AND	20H
	LD	HL, 0
	RET	Z
	INC	HL
	RET
_frr_z:
	LD	HL, 0
	RET

; void clearerr(FILE *fp)
_clearerr:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	LD	A, H
	OR	L
	RET	Z
	INC	HL
	LD	A, (HL)
	AND	0CFH
	LD	(HL), A
	RET

	.SECTION	BSS
_fsk_lo:
	DS	2
_fsk_hi:
	DS	2
