; io_fputc.asm - fputc and fputs for SECZ80 buffered stdio
	.SECTION	CODE
	.PUBLIC	_fputc
	.PUBLIC	_fputs
	.PUBLIC	__cz_fputc_ix
	.EXTERN	_write
	.EXTERN	__cz_putc_hl

; int fputc(int c, FILE *fp)
_fputc:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	A, (IX+6)
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	E, A
	LD	A, H
	OR	L
	JR	Z, _fp_eof
	PUSH	HL
	POP	IX
	LD	A, E
	CALL	__cz_fputc_ix
	POP	IX
	RET
_fp_eof:
	LD	HL, 0FFFFH
	POP	IX
	RET

; Internal: A=char, IX=FILE* -> HL=char (0..255) or -1 (EOF)
__cz_fputc_ix:
	BIT	0, (IX+1)
	JR	Z, _fpi_eof
	BIT	2, (IX+1)
	JR	Z, _fpi_eof
	LD	(_fp_ch), A
	LD	A, (IX+0)
	CP	1
	JR	Z, _fpi_con
	CP	2
	JR	Z, _fpi_con
	SET	7, (IX+1)
; Text mode: emit CR before LF
	BIT	3, (IX+1)
	JR	NZ, _fpi_raw
	LD	A, (_fp_ch)
	CP	0AH
	JR	NZ, _fpi_raw
	LD	A, 0DH
	LD	(_fp_cr), A
	LD	L, (IX+0)
	LD	H, 0
	PUSH	HL
	LD	HL, _fp_cr
	PUSH	HL
	LD	HL, 1
	PUSH	HL
	CALL	_write
	POP	DE
	POP	DE
	POP	DE
	LD	A, H
	OR	A
	JR	NZ, _fpi_err
	LD	A, L
	CP	1
	JR	NZ, _fpi_err
_fpi_raw:
	LD	L, (IX+0)
	LD	H, 0
	PUSH	HL
	LD	HL, _fp_ch
	PUSH	HL
	LD	HL, 1
	PUSH	HL
	CALL	_write
	POP	DE
	POP	DE
	POP	DE
	LD	A, H
	OR	A
	JR	NZ, _fpi_err
	LD	A, L
	CP	1
	JR	NZ, _fpi_err
	LD	A, (_fp_ch)
	LD	L, A
	LD	H, 0
	RET
_fpi_con:
	LD	A, (_fp_ch)
	LD	L, A
	LD	H, 0
	JP	__cz_putc_hl
_fpi_err:
	SET	5, (IX+1)
_fpi_eof:
	LD	HL, 0FFFFH
	RET

; int fputs(const char *s, FILE *fp)
_fputs:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _fps_eof
	PUSH	HL
	POP	IX
_fps_lp:
	LD	A, (DE)
	OR	A
	JR	Z, _fps_ok
	PUSH	DE
	CALL	__cz_fputc_ix
	POP	DE
	BIT	7, H
	JR	NZ, _fps_eof
	INC	DE
	JR	_fps_lp
_fps_ok:
	LD	HL, 0
	POP	IX
	RET
_fps_eof:
	LD	HL, 0FFFFH
	POP	IX
	RET

	.SECTION	BSS
_fp_ch:
	DS	1
_fp_cr:
	DS	1
