; io_file.asm - Buffered FILE pool, fopen, fclose, fflush for SECZ80
; FILE layout (4 bytes): +0=fd, +1=flags, +2=unget_ch, +3=pad
; flags: b0=USED, b1=RD, b2=WR, b3=BIN, b4=EOF, b5=ERR, b6=UNGET, b7=WRITTEN
	.SECTION	CODE
	.PUBLIC	_fopen
	.PUBLIC	_fclose
	.PUBLIC	_fflush
	.PUBLIC	_G_stdin
	.PUBLIC	_G_stdout
	.PUBLIC	_G_stderr
	.PUBLIC	__cz_fl_all
	.EXTERN	__cz_open_raw
	.EXTERN	_close
	.EXTERN	__cz_fd_slot
	.EXTERN	__cz_fd_flush
	.EXTERN	__cz_fd_load
	.EXTERN	__cz_fd_tpad
	.EXTERN	__cz_exit_fl

; FILE *fopen(const char *path, const char *mode)
_fopen:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	(_fo_path), HL
	LD	E, (IX+4)
	LD	D, (IX+5)
; Parse mode string in DE -> BC=oflags, A=fflags
	LD	A, (DE)
	CP	72H
	JR	Z, _fo_mr
	CP	77H
	JR	Z, _fo_mw
	CP	61H
	JR	Z, _fo_ma
	JR	_fo_null
_fo_mr:
	LD	BC, 0000H
	LD	L, 03H
	JR	_fo_m2
_fo_mw:
	LD	BC, 0241H
	LD	L, 05H
	JR	_fo_m2
_fo_ma:
	LD	BC, 0441H
	LD	L, 05H
_fo_m2:
	INC	DE
	LD	A, (DE)
	OR	A
	JR	Z, _fo_mdn
	CP	62H
	JR	Z, _fo_mbin
	CP	2BH
	JR	Z, _fo_mpls
	JR	_fo_m2
_fo_mbin:
	LD	A, L
	OR	08H
	LD	L, A
	JR	_fo_m2
_fo_mpls:
	LD	A, C
	AND	0FCH
	OR	02H
	LD	C, A
	LD	A, L
	OR	06H
	LD	L, A
	JR	_fo_m2
_fo_mdn:
	LD	A, L
	LD	(_fo_fflg), A
	LD	(_fo_oflg), BC
; Find free FILE slot among 5 dynamic slots (_f_pool+12..28)
	LD	IX, _f_pool+12
	LD	B, 5
	LD	DE, 4
_fo_slp:
	BIT	0, (IX+1)
	JR	Z, _fo_sgot
	ADD	IX, DE
	DJNZ	_fo_slp
_fo_null:
	LD	HL, 0
	POP	IX
	RET
_fo_sgot:
	PUSH	IX
	LD	DE, (_fo_path)
	LD	BC, (_fo_oflg)
	CALL	__cz_open_raw
	POP	IX
	BIT	7, H
	JR	NZ, _fo_null
	LD	(IX+0), L
	LD	A, (_fo_fflg)
	LD	(IX+1), A
	LD	(IX+2), 0
	LD	(IX+3), 0
; Install exit flush hook
	LD	HL, __cz_fl_all
	LD	(__cz_exit_fl), HL
; Text-mode append: strip trailing 1AH padding on last CP/M sector
	LD	BC, (_fo_oflg)
	BIT	2, B
	JR	Z, _fo_ret
	BIT	3, (IX+1)
	JR	NZ, _fo_ret
	PUSH	IX
	LD	L, (IX+0)
	LD	H, 0
	CALL	__cz_fd_slot
	JR	C, _fo_adn
	LD	A, (IX+6)
	OR	(IX+7)
	OR	(IX+8)
	OR	(IX+9)
	JR	Z, _fo_adn
; Compute last sector = (size - 1) >> 7
	LD	A, (IX+6)
	SUB	1
	LD	L, A
	LD	A, (IX+7)
	SBC	A, 0
	LD	H, A
	LD	A, (IX+8)
	SBC	A, 0
	LD	C, A
	LD	A, L
	RLA
	LD	E, H
	RL	E
	LD	D, C
	RL	D
	CALL	__cz_fd_load
	JR	C, _fo_adn
; Scan buf[0..127] for first 1AH
	PUSH	IX
	POP	HL
	LD	DE, 48
	ADD	HL, DE
	LD	B, 128
	LD	C, 0
_fo_sc:
	LD	A, (HL)
	CP	1AH
	JR	Z, _fo_f1a
	INC	HL
	INC	C
	DJNZ	_fo_sc
	JR	_fo_adn
_fo_f1a:
; Set pos = size = (cur_rec << 7) + C
	LD	A, (IX+11)
	SRL	A
	LD	(IX+4), A
	LD	(IX+8), A
	LD	A, (IX+10)
	RRA
	LD	(IX+3), A
	LD	(IX+7), A
	LD	A, 0
	RRA
	OR	C
	LD	(IX+2), A
	LD	(IX+6), A
	XOR	A
	LD	(IX+5), A
	LD	(IX+9), A
_fo_adn:
	POP	IX
_fo_ret:
	PUSH	IX
	POP	HL
	POP	IX
	RET

; int fflush(FILE *fp)
_fflush:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	NZ, _ff_one
	CALL	__cz_fl_all
	POP	IX
	RET
_ff_one:
	PUSH	HL
	POP	IX
	BIT	0, (IX+1)
	JR	Z, _ff_eof
	LD	A, (IX+0)
	CP	3
	JR	C, _ff_ok
	LD	L, A
	LD	H, 0
	PUSH	IX
	CALL	__cz_fd_slot
	JR	C, _ff_e2
	CALL	__cz_fd_flush
	POP	IX
	JR	C, _ff_err
_ff_ok:
	LD	HL, 0
	POP	IX
	RET
_ff_e2:
	POP	IX
_ff_err:
	SET	5, (IX+1)
_ff_eof:
	LD	HL, 0FFFFH
	POP	IX
	RET

; Flush all open dynamic FILE slots (also called by exit())
__cz_fl_all:
	PUSH	IX
	LD	IX, _f_pool+12
	LD	B, 5
	LD	DE, 0
_fa_slp:
	BIT	0, (IX+1)
	JR	Z, _fa_nxt
	PUSH	BC
	PUSH	DE
	PUSH	IX
	LD	L, (IX+0)
	LD	H, 0
	LD	C, (IX+1)
	CALL	__cz_fd_slot
	JR	C, _fa_pop
	BIT	7, C
	JR	Z, _fa_fl
	BIT	3, C
	JR	NZ, _fa_fl
	CALL	__cz_fd_tpad
_fa_fl:
	CALL	__cz_fd_flush
_fa_pop:
	POP	IX
	POP	DE
	POP	BC
	JR	NC, _fa_nxt
	SET	5, (IX+1)
	LD	DE, 0FFFFH
_fa_nxt:
	PUSH	BC
	LD	BC, 4
	ADD	IX, BC
	POP	BC
	DJNZ	_fa_slp
	EX	DE, HL
	POP	IX
	RET

; int fclose(FILE *fp)
_fclose:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _fc_eof
	PUSH	HL
	POP	IX
	BIT	0, (IX+1)
	JR	Z, _fc_eof
	LD	A, (IX+0)
	CP	3
	JR	C, _fc_con
; If text stream was written, pad partial tail sector with 1AH
	BIT	7, (IX+1)
	JR	Z, _fc_cls
	BIT	3, (IX+1)
	JR	NZ, _fc_cls
	PUSH	IX
	LD	L, A
	LD	H, 0
	CALL	__cz_fd_slot
	CALL	NC, __cz_fd_tpad
	POP	IX
_fc_cls:
	LD	L, (IX+0)
	LD	H, 0
	PUSH	HL
	CALL	_close
	POP	DE
	LD	(IX+1), 0
	POP	IX
	RET
_fc_con:
	LD	HL, 0
	POP	IX
	RET
_fc_eof:
	LD	HL, 0FFFFH
	POP	IX
	RET

	.SECTION	DATA
_G_stdin:
	DW	_f_pool+0
_G_stdout:
	DW	_f_pool+4
_G_stderr:
	DW	_f_pool+8
_f_pool:
	DB	0, 03H, 0, 0
	DB	1, 05H, 0, 0
	DB	2, 05H, 0, 0
	DS	20

	.SECTION	BSS
_fo_path:
	DS	2
_fo_oflg:
	DS	2
_fo_fflg:
	DS	1
