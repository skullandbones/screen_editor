; sys_write.asm - write(int fd, const void *buf, unsigned int count)
	.SECTION	CODE
	.PUBLIC	_write
	.EXTERN	__cz_fd_slot
	.EXTERN	__cz_fd_rec
	.EXTERN	__cz_fd_load
	.EXTERN	__cz_fd_adv
	.EXTERN	__cz_set_err

_write:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
	LD	(_wr_buf), DE
	LD	(_wr_rem), BC
	LD	DE, 0
	LD	(_wr_tot), DE
; fd 1 or 2: CON: via BDOS 2
	LD	A, H
	OR	A
	JR	NZ, _wr_file
	LD	A, L
	CP	1
	JR	Z, _wr_con
	CP	2
	JR	NZ, _wr_file
_wr_con:
	LD	HL, (_wr_rem)
	LD	A, H
	OR	L
	JP	Z, _wr_done
	LD	HL, (_wr_buf)
	LD	E, (HL)
	INC	HL
	LD	(_wr_buf), HL
	LD	C, 2
	PUSH	IY
	CALL	0005H
	POP	IY
	LD	HL, (_wr_tot)
	INC	HL
	LD	(_wr_tot), HL
	LD	HL, (_wr_rem)
	DEC	HL
	LD	(_wr_rem), HL
	JR	_wr_con
_wr_file:
	CALL	__cz_fd_slot
	JR	NC, _wr_chk
	LD	A, 9
	CALL	__cz_set_err
	POP	IX
	RET
_wr_chk:
	BIT	2, (IX+0)
	JR	NZ, _wr_app
	LD	A, 9
	CALL	__cz_set_err
	POP	IX
	RET
_wr_app:
	BIT	3, (IX+0)
	JR	Z, _wr_lp
; O_APPEND: snap pos = size
	LD	A, (IX+6)
	LD	(IX+2), A
	LD	A, (IX+7)
	LD	(IX+3), A
	LD	A, (IX+8)
	LD	(IX+4), A
	LD	A, (IX+9)
	LD	(IX+5), A
_wr_lp:
	LD	HL, (_wr_rem)
	LD	A, H
	OR	L
	JP	Z, _wr_done
	CALL	__cz_fd_rec
	PUSH	AF
	CALL	__cz_fd_load
	POP	BC
	JR	C, _wr_err
; chunk = min(128 - off, rem)
	LD	A, 80H
	SUB	B
	LD	C, A
	LD	HL, (_wr_rem)
	LD	A, H
	OR	A
	JR	NZ, _wr_c_ok
	LD	A, L
	CP	C
	JR	NC, _wr_c_ok
	LD	C, A
_wr_c_ok:
	PUSH	BC
	LD	A, B
	ADD	A, 48
	LD	E, A
	LD	D, 0
	PUSH	IX
	POP	HL
	ADD	HL, DE
	EX	DE, HL
	LD	HL, (_wr_buf)
	LD	B, 0
	LDIR
	LD	(_wr_buf), HL
	SET	4, (IX+0)
	POP	BC
	LD	B, 0
	PUSH	BC
	CALL	__cz_fd_adv
	POP	BC
	LD	HL, (_wr_tot)
	ADD	HL, BC
	LD	(_wr_tot), HL
	LD	HL, (_wr_rem)
	OR	A
	SBC	HL, BC
	LD	(_wr_rem), HL
	JR	_wr_lp
_wr_done:
	LD	HL, (_wr_tot)
	POP	IX
	RET
_wr_err:
	LD	HL, 0FFFFH
	POP	IX
	RET

	.SECTION	BSS
_wr_buf:
	DS	2
_wr_rem:
	DS	2
_wr_tot:
	DS	2
