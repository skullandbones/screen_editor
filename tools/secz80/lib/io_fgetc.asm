; io_fgetc.asm - fgetc, ungetc, fgets for SECZ80 buffered stdio
	.SECTION	CODE
	.PUBLIC	_fgetc
	.PUBLIC	_ungetc
	.PUBLIC	_fgets
	.PUBLIC	__cz_fgetc_ix
	.EXTERN	_read

; int fgetc(FILE *fp)
_fgetc:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _fg_eof
	PUSH	HL
	POP	IX
	CALL	__cz_fgetc_ix
	POP	IX
	RET
_fg_eof:
	LD	HL, 0FFFFH
	POP	IX
	RET

; Internal: IX=FILE* -> HL=char (0..255) or -1 (EOF)
__cz_fgetc_ix:
	BIT	0, (IX+1)
	JR	Z, _fgi_eof
	BIT	1, (IX+1)
	JR	Z, _fgi_eof
	BIT	6, (IX+1)
	JR	Z, _fgi_rd
	RES	6, (IX+1)
	LD	L, (IX+2)
	LD	H, 0
	RET
_fgi_rd:
	BIT	4, (IX+1)
	JR	NZ, _fgi_eof
_fgi_lp:
	LD	L, (IX+0)
	LD	H, 0
	PUSH	HL
	LD	HL, _fg_ch
	PUSH	HL
	LD	HL, 1
	PUSH	HL
	CALL	_read
	POP	DE
	POP	DE
	POP	DE
	BIT	7, H
	JR	NZ, _fgi_err
	LD	A, H
	OR	L
	JR	Z, _fgi_seof
	LD	A, (_fg_ch)
	BIT	3, (IX+1)
	JR	NZ, _fgi_ret
	CP	1AH
	JR	Z, _fgi_seof
	CP	0DH
	JR	NZ, _fgi_ret
; On CON: (fd 0), CR -> LF; on file, skip CR in CRLF
	LD	A, (IX+0)
	OR	A
	JR	NZ, _fgi_lp
	LD	A, 0AH
_fgi_ret:
	LD	L, A
	LD	H, 0
	RET
_fgi_err:
	SET	5, (IX+1)
	JR	_fgi_eof
_fgi_seof:
	SET	4, (IX+1)
_fgi_eof:
	LD	HL, 0FFFFH
	RET

; int ungetc(int c, FILE *fp)
_ungetc:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	L, (IX+4)
	LD	H, (IX+5)
	BIT	7, D
	JR	NZ, _ug_bad
	LD	A, H
	OR	L
	JR	Z, _ug_bad
	PUSH	HL
	POP	IX
	BIT	0, (IX+1)
	JR	Z, _ug_bad
	BIT	6, (IX+1)
	JR	NZ, _ug_bad
	LD	(IX+2), E
	SET	6, (IX+1)
	RES	4, (IX+1)
	LD	L, E
	LD	H, 0
	POP	IX
	RET
_ug_bad:
	LD	HL, 0FFFFH
	POP	IX
	RET

; char *fgets(char *s, int n, FILE *fp)
_fgets:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+8)
	LD	D, (IX+9)
	LD	C, (IX+6)
	LD	B, (IX+7)
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _fgs_nl
	BIT	7, B
	JR	NZ, _fgs_nl
	LD	A, B
	OR	C
	JR	Z, _fgs_nl
	PUSH	DE
	PUSH	HL
	POP	IX
	DEC	BC
	LD	HL, 0
	LD	(_fgs_cnt), HL
_fgs_lp:
	LD	A, B
	OR	C
	JR	Z, _fgs_end
	PUSH	BC
	PUSH	DE
	CALL	__cz_fgetc_ix
	POP	DE
	POP	BC
	BIT	7, H
	JR	NZ, _fgs_eof
	LD	A, L
	LD	(DE), A
	INC	DE
	DEC	BC
	LD	HL, (_fgs_cnt)
	INC	HL
	LD	(_fgs_cnt), HL
	CP	0AH
	JR	Z, _fgs_end
	JR	_fgs_lp
_fgs_eof:
	LD	HL, (_fgs_cnt)
	LD	A, H
	OR	L
	JR	NZ, _fgs_end
	POP	DE
_fgs_nl:
	LD	HL, 0
	POP	IX
	RET
_fgs_end:
	XOR	A
	LD	(DE), A
	POP	HL
	POP	IX
	RET

	.SECTION	BSS
_fg_ch:
	DS	1
_fgs_cnt:
	DS	2
