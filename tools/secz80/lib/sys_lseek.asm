; sys_lseek.asm - long lseek(int fd, long offset, int whence) -> DE:HL
; Stack after PUSH IX; LD IX,0; ADD IX,SP:
;   IX+4..5  = whence (0=SET, 1=CUR, 2=END)
;   IX+6..9  = offset (32-bit LE)
;   IX+10..11 = fd
	.SECTION	CODE
	.PUBLIC	_lseek
	.EXTERN	__cz_fd_slot
	.EXTERN	__cz_set_err

_lseek:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	A, (IX+4)
	LD	(_ls_wh), A
	LD	A, (IX+6)
	LD	(_ls_off+0), A
	LD	A, (IX+7)
	LD	(_ls_off+1), A
	LD	A, (IX+8)
	LD	(_ls_off+2), A
	LD	A, (IX+9)
	LD	(_ls_off+3), A
	LD	L, (IX+10)
	LD	H, (IX+11)
	CALL	__cz_fd_slot
	JR	NC, _ls_ok
	LD	A, 9
	CALL	__cz_set_err
	POP	IX
	RET
_ls_ok:
	LD	A, (_ls_wh)
	OR	A
	JR	Z, _ls_set
	CP	1
	JR	Z, _ls_cur
	CP	2
	JR	Z, _ls_end
	LD	A, 22
	CALL	__cz_set_err
	POP	IX
	RET
_ls_set:
	XOR	A
	LD	(_ls_bas+0), A
	LD	(_ls_bas+1), A
	LD	(_ls_bas+2), A
	LD	(_ls_bas+3), A
	JR	_ls_add
_ls_cur:
	LD	A, (IX+2)
	LD	(_ls_bas+0), A
	LD	A, (IX+3)
	LD	(_ls_bas+1), A
	LD	A, (IX+4)
	LD	(_ls_bas+2), A
	LD	A, (IX+5)
	LD	(_ls_bas+3), A
	JR	_ls_add
_ls_end:
	LD	A, (IX+6)
	LD	(_ls_bas+0), A
	LD	A, (IX+7)
	LD	(_ls_bas+1), A
	LD	A, (IX+8)
	LD	(_ls_bas+2), A
	LD	A, (IX+9)
	LD	(_ls_bas+3), A
_ls_add:
	LD	A, (_ls_bas+0)
	LD	HL, _ls_off+0
	ADD	A, (HL)
	LD	(_ls_res+0), A
	LD	A, (_ls_bas+1)
	INC	HL
	ADC	A, (HL)
	LD	(_ls_res+1), A
	LD	A, (_ls_bas+2)
	INC	HL
	ADC	A, (HL)
	LD	(_ls_res+2), A
	LD	A, (_ls_bas+3)
	INC	HL
	ADC	A, (HL)
	LD	(_ls_res+3), A
; Reject negative resulting offset
	BIT	7, A
	JR	Z, _ls_pos
	LD	A, 22
	CALL	__cz_set_err
	POP	IX
	RET
_ls_pos:
	LD	A, (_ls_res+0)
	LD	(IX+2), A
	LD	L, A
	LD	A, (_ls_res+1)
	LD	(IX+3), A
	LD	H, A
	LD	A, (_ls_res+2)
	LD	(IX+4), A
	LD	E, A
	LD	A, (_ls_res+3)
	LD	(IX+5), A
	LD	D, A
	POP	IX
	RET

	.SECTION	BSS
_ls_wh:
	DS	1
_ls_off:
	DS	4
_ls_bas:
	DS	4
_ls_res:
	DS	4
