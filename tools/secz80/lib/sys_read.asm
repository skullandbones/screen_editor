; sys_read.asm - read(int fd, void *buf, unsigned int count) for CP/M
	.SECTION	CODE
	.PUBLIC	_read
	.EXTERN	__cz_fd_slot
	.EXTERN	__cz_fd_rec
	.EXTERN	__cz_fd_load
	.EXTERN	__cz_fd_avail
	.EXTERN	__cz_fd_adv
	.EXTERN	__cz_set_err

_read:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
	LD	(_rd_buf), DE
	LD	(_rd_rem), BC
	LD	DE, 0
	LD	(_rd_tot), DE
; fd == 0: read from CON: via BDOS 1
	LD	A, H
	OR	L
	JR	NZ, _rd_file
_rd_con:
	LD	HL, (_rd_rem)
	LD	A, H
	OR	L
	JP	Z, _rd_done
	LD	C, 1
	PUSH	IY
	CALL	0005H
	POP	IY
	LD	HL, (_rd_buf)
	LD	(HL), A
	INC	HL
	LD	(_rd_buf), HL
	LD	HL, (_rd_tot)
	INC	HL
	LD	(_rd_tot), HL
	LD	HL, (_rd_rem)
	DEC	HL
	LD	(_rd_rem), HL
	CP	0DH
	JP	Z, _rd_done
	CP	0AH
	JP	Z, _rd_done
	JR	_rd_con
_rd_file:
	CALL	__cz_fd_slot
	JR	NC, _rd_chk
	LD	A, 9
	CALL	__cz_set_err
	POP	IX
	RET
_rd_chk:
	BIT	1, (IX+0)
	JR	NZ, _rd_lp
	LD	A, 9
	CALL	__cz_set_err
	POP	IX
	RET
_rd_lp:
	LD	HL, (_rd_rem)
	LD	A, H
	OR	L
	JP	Z, _rd_done
	CALL	__cz_fd_avail
	OR	A
	JP	Z, _rd_done
	LD	(_rd_chk_n), A
	CALL	__cz_fd_rec
	PUSH	AF
	CALL	__cz_fd_load
	POP	BC
	JR	C, _rd_err
; chunk = min(avail, rem)
	LD	A, (_rd_chk_n)
	LD	C, A
	LD	HL, (_rd_rem)
	LD	A, H
	OR	A
	JR	NZ, _rd_c_ok
	LD	A, L
	CP	C
	JR	NC, _rd_c_ok
	LD	C, A
_rd_c_ok:
	LD	A, C
	OR	A
	JP	Z, _rd_done
; copy C bytes from slot+48+(pos&7FH) to _rd_buf
	PUSH	BC
	LD	A, B
	ADD	A, 48
	LD	E, A
	LD	D, 0
	PUSH	IX
	POP	HL
	ADD	HL, DE
	LD	DE, (_rd_buf)
	LD	B, 0
	LDIR
	LD	(_rd_buf), DE
	POP	BC
	LD	B, 0
	PUSH	BC
	CALL	__cz_fd_adv
	POP	BC
	LD	HL, (_rd_tot)
	ADD	HL, BC
	LD	(_rd_tot), HL
	LD	HL, (_rd_rem)
	OR	A
	SBC	HL, BC
	LD	(_rd_rem), HL
	JR	_rd_lp
_rd_done:
	LD	HL, (_rd_tot)
	POP	IX
	RET
_rd_err:
	LD	HL, 0FFFFH
	POP	IX
	RET

	.SECTION	BSS
_rd_buf:
	DS	2
_rd_rem:
	DS	2
_rd_tot:
	DS	2
_rd_chk_n:
	DS	1
