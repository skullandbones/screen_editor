; sys_ren.asm - rename(oldpath, newpath) via CP/M BDOS 23
	.SECTION	CODE
	.PUBLIC	_rename
	.EXTERN	__cz_mkfcb
	.EXTERN	__cz_set_err

_rename:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	HL, _rn_fcb
	CALL	__cz_mkfcb
	OR	A
	JR	Z, _rn_inv
	LD	E, (IX+4)
	LD	D, (IX+5)
	LD	HL, _rn_new
	CALL	__cz_mkfcb
	OR	A
	JR	Z, _rn_inv
; Copy new 16-byte FCB header into _rn_fcb+16
	LD	HL, _rn_new
	LD	DE, _rn_fcb+16
	LD	BC, 16
	LDIR
	LD	DE, _rn_fcb
	LD	C, 23
	PUSH	IY
	CALL	0005H
	POP	IY
	CP	0FFH
	JR	Z, _rn_no
	LD	HL, 0
	POP	IX
	RET
_rn_inv:
	LD	A, 22
	CALL	__cz_set_err
	POP	IX
	RET
_rn_no:
	LD	A, 2
	CALL	__cz_set_err
	POP	IX
	RET

	.SECTION	BSS
_rn_fcb:
	DS	36
_rn_new:
	DS	36
