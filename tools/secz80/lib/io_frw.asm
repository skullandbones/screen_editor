; io_frw.asm - fread and fwrite for SECZ80 buffered stdio
	.SECTION	CODE
	.PUBLIC	_fread
	.PUBLIC	_fwrite
	.EXTERN	_read
	.EXTERN	_write
	.EXTERN	__cz_fgetc_ix
	.EXTERN	__cz_fputc_ix
	.EXTERN	__cz_mul16
	.EXTERN	__cz_udiv16

; unsigned int fread(void *ptr, unsigned int size, unsigned int nmemb,
;                    FILE *fp)
_fread:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_fr_sz), HL
	LD	A, H
	OR	L
	JR	Z, _fr_zero
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	A, D
	OR	E
	JR	Z, _fr_zero
	CALL	__cz_mul16
	LD	(_fr_tot), HL
	LD	E, (IX+10)
	LD	D, (IX+11)
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _fr_zero
	PUSH	HL
	POP	IX
; Fast binary path: fd >= 3 and binary mode and no ungetc pending
	BIT	0, (IX+1)
	JR	Z, _fr_zero
	BIT	1, (IX+1)
	JR	Z, _fr_zero
	BIT	3, (IX+1)
	JR	Z, _fr_slow
	BIT	6, (IX+1)
	JR	NZ, _fr_slow
	LD	A, (IX+0)
	CP	3
	JR	C, _fr_slow
	LD	L, A
	LD	H, 0
	PUSH	HL
	PUSH	DE
	LD	HL, (_fr_tot)
	PUSH	HL
	CALL	_read
	POP	BC
	POP	BC
	POP	BC
	BIT	7, H
	JR	NZ, _fr_err
	LD	BC, (_fr_tot)
	PUSH	HL
	OR	A
	SBC	HL, BC
	POP	HL
	JR	NC, _fr_div
	SET	4, (IX+1)
	JR	_fr_div
_fr_err:
	SET	5, (IX+1)
_fr_zero:
	LD	HL, 0
	POP	IX
	RET
_fr_slow:
	LD	BC, (_fr_tot)
	LD	HL, 0
	LD	(_fr_got), HL
_fr_slp:
	LD	A, B
	OR	C
	JR	Z, _fr_sdn
	PUSH	BC
	PUSH	DE
	CALL	__cz_fgetc_ix
	POP	DE
	POP	BC
	BIT	7, H
	JR	NZ, _fr_sdn
	LD	A, L
	LD	(DE), A
	INC	DE
	DEC	BC
	LD	HL, (_fr_got)
	INC	HL
	LD	(_fr_got), HL
	JR	_fr_slp
_fr_sdn:
	LD	HL, (_fr_got)
_fr_div:
	EX	DE, HL
	LD	HL, (_fr_sz)
	CALL	__cz_udiv16
	POP	IX
	RET

; unsigned int fwrite(const void *ptr, unsigned int size,
;                     unsigned int nmemb, FILE *fp)
_fwrite:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_fr_sz), HL
	LD	A, H
	OR	L
	JR	Z, _fw_zero
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	A, D
	OR	E
	JR	Z, _fw_zero
	CALL	__cz_mul16
	LD	(_fr_tot), HL
	LD	E, (IX+10)
	LD	D, (IX+11)
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _fw_zero
	PUSH	HL
	POP	IX
	BIT	0, (IX+1)
	JR	Z, _fw_zero
	BIT	2, (IX+1)
	JR	Z, _fw_zero
	BIT	3, (IX+1)
	JR	Z, _fw_slow
	LD	A, (IX+0)
	CP	3
	JR	C, _fw_slow
	SET	7, (IX+1)
	LD	L, A
	LD	H, 0
	PUSH	HL
	PUSH	DE
	LD	HL, (_fr_tot)
	PUSH	HL
	CALL	_write
	POP	BC
	POP	BC
	POP	BC
	BIT	7, H
	JR	NZ, _fw_err
	LD	BC, (_fr_tot)
	PUSH	HL
	OR	A
	SBC	HL, BC
	POP	HL
	JR	NC, _fw_div
	SET	5, (IX+1)
	JR	_fw_div
_fw_err:
	SET	5, (IX+1)
_fw_zero:
	LD	HL, 0
	POP	IX
	RET
_fw_slow:
	LD	BC, (_fr_tot)
	LD	HL, 0
	LD	(_fr_got), HL
_fw_slp:
	LD	A, B
	OR	C
	JR	Z, _fw_sdn
	LD	A, (DE)
	PUSH	BC
	PUSH	DE
	CALL	__cz_fputc_ix
	POP	DE
	POP	BC
	BIT	7, H
	JR	NZ, _fw_sdn
	INC	DE
	DEC	BC
	LD	HL, (_fr_got)
	INC	HL
	LD	(_fr_got), HL
	JR	_fw_slp
_fw_sdn:
	LD	HL, (_fr_got)
_fw_div:
	EX	DE, HL
	LD	HL, (_fr_sz)
	CALL	__cz_udiv16
	POP	IX
	RET

	.SECTION	BSS
_fr_sz:
	DS	2
_fr_tot:
	DS	2
_fr_got:
	DS	2
