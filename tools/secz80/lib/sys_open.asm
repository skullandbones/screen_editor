; sys_open.asm - open(path, flags, ...) and creat(path, mode) for CP/M
	.SECTION	CODE
	.PUBLIC	_open
	.PUBLIC	_creat
	.PUBLIC	__cz_open_raw
	.EXTERN	__cz_mkfcb
	.EXTERN	__cz_fd_alloc
	.EXTERN	__cz_set_err

; int open(const char *path, int flags, ...) [FN_VARARG: HL=pbytes]
_open:
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	DEC	HL
	DEC	HL
	DEC	HL
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	JR	__cz_open_raw

; int creat(const char *path, int mode)
_creat:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+6)
	LD	D, (IX+7)
	POP	IX
	LD	BC, 0241H
	JR	__cz_open_raw

; __cz_open_raw: DE=path, BC=flags -> HL=fd(3..7) or -1
; O_RDONLY=0, O_WRONLY=1, O_RDWR=2, O_CREAT=40H, O_EXCL=80H,
; O_TRUNC=200H, O_APPEND=400H
__cz_open_raw:
	PUSH	IX
	PUSH	BC
	PUSH	DE
	CALL	__cz_fd_alloc
	JR	NC, _op_got
	POP	DE
	POP	BC
	LD	A, 24
	CALL	__cz_set_err
	POP	IX
	RET
_op_got:
	LD	(_op_fd), A
; Zero slot header (bytes 0..11)
	PUSH	IX
	POP	HL
	LD	B, 12
	XOR	A
_op_zh:
	LD	(HL), A
	INC	HL
	DJNZ	_op_zh
; Build FCB at IX+12
	POP	DE
	PUSH	IX
	POP	HL
	LD	BC, 12
	ADD	HL, BC
	CALL	__cz_mkfcb
	POP	BC
	OR	A
	JR	NZ, _op_fcbok
	LD	A, 22
	CALL	__cz_set_err
	POP	IX
	RET
_op_fcbok:
	LD	(_op_fl), BC
; Try opening existing file (BDOS 15) unless O_CREAT|O_TRUNC without O_EXCL
	LD	A, C
	AND	0C0H
	CP	0C0H
	JR	Z, _op_tryex
	BIT	6, C
	JR	Z, _op_tryex
	LD	A, B
	AND	02H
	JR	NZ, _op_trunc
_op_tryex:
	PUSH	IX
	POP	HL
	LD	DE, 12
	ADD	HL, DE
	EX	DE, HL
	LD	C, 15
	PUSH	IY
	CALL	0005H
	POP	IY
	CP	0FFH
	JR	Z, _op_noent
; File exists: check O_CREAT|O_EXCL
	LD	BC, (_op_fl)
	LD	A, C
	AND	0C0H
	CP	0C0H
	JR	NZ, _op_exok
	LD	A, 17
	CALL	__cz_set_err
	POP	IX
	RET
_op_exok:
	LD	A, B
	AND	02H
	JR	NZ, _op_trunc
; Compute file size via BDOS 35 -> size = rec_count << 7
	PUSH	IX
	POP	HL
	LD	DE, 12
	ADD	HL, DE
	EX	DE, HL
	LD	C, 35
	PUSH	IY
	CALL	0005H
	POP	IY
	LD	A, (IX+47)
	SRL	A
	LD	(IX+9), A
	LD	A, (IX+46)
	RRA
	LD	(IX+8), A
	LD	A, (IX+45)
	RRA
	LD	(IX+7), A
	LD	A, 0
	RRA
	LD	(IX+6), A
	JR	_op_fin
_op_noent:
	LD	BC, (_op_fl)
	LD	A, C
	AND	40H
	JR	NZ, _op_make
	LD	A, 2
	CALL	__cz_set_err
	POP	IX
	RET
_op_trunc:
	PUSH	IX
	POP	HL
	LD	DE, 12
	ADD	HL, DE
	EX	DE, HL
	LD	C, 19
	PUSH	IY
	CALL	0005H
	POP	IY
	LD	(IX+24), 0
	LD	(IX+25), 0
	LD	(IX+26), 0
	LD	(IX+27), 0
	LD	(IX+44), 0
_op_make:
	PUSH	IX
	POP	HL
	LD	DE, 12
	ADD	HL, DE
	EX	DE, HL
	LD	C, 22
	PUSH	IY
	CALL	0005H
	POP	IY
	CP	0FFH
	JR	NZ, _op_fin
	LD	A, 28
	CALL	__cz_set_err
	POP	IX
	RET
_op_fin:
; Set slot flags from O_RDONLY/O_WRONLY/O_RDWR/O_APPEND
	LD	BC, (_op_fl)
	LD	A, C
	AND	03H
	LD	D, 03H
	OR	A
	JR	Z, _op_smod
	LD	D, 05H
	CP	1
	JR	Z, _op_smod
	LD	D, 07H
_op_smod:
	LD	A, B
	AND	04H
	JR	Z, _op_noap
	LD	A, D
	OR	08H
	LD	D, A
; Set pos = size for O_APPEND
	LD	A, (IX+6)
	LD	(IX+2), A
	LD	A, (IX+7)
	LD	(IX+3), A
	LD	A, (IX+8)
	LD	(IX+4), A
	LD	A, (IX+9)
	LD	(IX+5), A
_op_noap:
	LD	(IX+0), D
	LD	A, (_op_fd)
	LD	L, A
	LD	H, 0
	POP	IX
	RET

	.SECTION	BSS
_op_fl:
	DS	2
_op_fd:
	DS	1
