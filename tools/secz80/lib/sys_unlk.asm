; sys_unlk.asm - unlink(path) & remove(path) via CP/M BDOS 19
	.SECTION	CODE
	.PUBLIC	_unlink
	.PUBLIC	_remove
	.EXTERN	__cz_mkfcb
	.EXTERN	__cz_set_err

_remove:
_unlink:
	POP	HL
	POP	DE
	PUSH	DE
	PUSH	HL
	LD	HL, _ul_fcb
	CALL	__cz_mkfcb
	OR	A
	JR	NZ, _ul_go
	LD	A, 22
	JP	__cz_set_err
_ul_go:
	LD	DE, _ul_fcb
	LD	C, 19
	PUSH	IY
	CALL	0005H
	POP	IY
	CP	0FFH
	JR	NZ, _ul_ok
	LD	A, 2
	JP	__cz_set_err
_ul_ok:
	LD	HL, 0
	RET

	.SECTION	BSS
_ul_fcb:
	DS	36
