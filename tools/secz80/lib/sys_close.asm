; sys_close.asm - close(int fd) for CP/M BDOS
	.SECTION	CODE
	.PUBLIC	_close
	.EXTERN	__cz_fd_slot
	.EXTERN	__cz_fd_flush
	.EXTERN	__cz_set_err

_close:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
; fds 0..2 (CON:) succeed as no-op
	LD	A, H
	OR	A
	JR	NZ, _cl_fd
	LD	A, L
	CP	3
	JR	NC, _cl_fd
	LD	HL, 0
	POP	IX
	RET
_cl_fd:
	CALL	__cz_fd_slot
	JR	NC, _cl_ok
	LD	A, 9
	CALL	__cz_set_err
	POP	IX
	RET
_cl_ok:
	CALL	__cz_fd_flush
	PUSH	AF
	PUSH	IX
	POP	HL
	LD	DE, 12
	ADD	HL, DE
	EX	DE, HL
	LD	C, 16
	PUSH	IY
	CALL	0005H
	POP	IY
	LD	(IX+0), 0
	POP	AF
	JR	C, _cl_er
	CP	0FFH
	JR	Z, _cl_io
	LD	HL, 0
	POP	IX
	RET
_cl_io:
	LD	A, 5
	CALL	__cz_set_err
_cl_er:
	LD	HL, 0FFFFH
	POP	IX
	RET
