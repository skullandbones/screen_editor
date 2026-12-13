; std_exit.asm - exit(status), atexit(fn), abort() for SECZ80 CP/M
	.SECTION	CODE
	.PUBLIC	_exit
	.PUBLIC	_atexit
	.PUBLIC	_abort
	.EXTERN	_CZ_SAVED_SP
	.EXTERN	__cz_exit_fl
	.EXTERN	__cz_call_hl

; int atexit(void (*func)(void)) - up to 8 LIFO handlers
_atexit:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	LD	A, H
	OR	L
	JR	Z, _ae_err
	LD	A, (_ae_cnt)
	CP	8
	JR	NC, _ae_err
	EX	DE, HL
	ADD	A, A
	LD	L, A
	LD	H, 0
	LD	BC, _ae_tbl
	ADD	HL, BC
	LD	(HL), E
	INC	HL
	LD	(HL), D
	LD	HL, _ae_cnt
	INC	(HL)
	LD	HL, 0
	RET
_ae_err:
	LD	HL, 0FFFFH
	RET

; void exit(int status) - run atexit LIFO, flush stdio if linked, return CCP
_exit:
	POP	DE
	POP	HL
	LD	(_ex_st), HL
_ex_lp:
	LD	A, (_ae_cnt)
	OR	A
	JR	Z, _ex_fl
	DEC	A
	LD	(_ae_cnt), A
	ADD	A, A
	LD	L, A
	LD	H, 0
	LD	BC, _ae_tbl
	ADD	HL, BC
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	CALL	__cz_call_hl
	JR	_ex_lp
_ex_fl:
	LD	HL, (__cz_exit_fl)
	LD	A, H
	OR	L
	CALL	NZ, __cz_call_hl
	LD	HL, (_ex_st)
	LD	SP, (_CZ_SAVED_SP)
	RET

; void abort(void) - print notice and exit immediately without atexit
_abort:
	LD	DE, _ab_msg
	LD	C, 9
	CALL	0005H
	LD	HL, 1
	LD	SP, (_CZ_SAVED_SP)
	RET

_ab_msg:
	DB	"Aborted", 0DH, 0AH, 24H

	.SECTION	BSS
_ae_cnt:
	DS	1
_ae_tbl:
	DS	16
_ex_st:
	DS	2
