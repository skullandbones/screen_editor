; crt0_prl.asm - SE.COM Plugin CRT0 (.PRL / .OVL 3-entry jump table)
; Links at 0100H (for .PRL) or BA00H (for .OVL) with SEZLD -mprl / -movl.
; Accepts PLUGIN_HOST_API in IY (Far RAM) or IX (TPA Overlay), checks "SE".
	.SECTION	CODE
	.PUBLIC	_SE_ENTRY
	.PUBLIC	___se_api
	.PUBLIC	___se_about_vec
	.PUBLIC	___se_config_vec
	.EXTERN	_se_main
	.EXTERN	__bss_start
	.EXTERN	__bss_size

_SE_ENTRY:
	JP	_se_tramp_exec
	JP	_se_tramp_about
	JP	_se_tramp_config

_se_tramp_exec:
	CALL	_se_init_api
	JR	C, _se_bad_api
	LD	HL, _se_main
_se_call_fn:
	PUSH	IX
	PUSH	IY
	CALL	_se_jp_hl
	LD	A, L
	POP	IY
	POP	IX
	OR	A
	RET

_se_tramp_about:
	CALL	_se_init_api
	JR	C, _se_bad_api
	LD	HL, (___se_about_vec)
	LD	A, H
	OR	L
	JR	NZ, _se_call_fn
	XOR	A
	OR	A
	RET

_se_tramp_config:
	CALL	_se_init_api
	JR	C, _se_bad_api
	LD	HL, (___se_config_vec)
	LD	A, H
	OR	L
	JR	NZ, _se_call_fn
	XOR	A
	OR	A
	RET

_se_jp_hl:
	JP	(HL)

_se_bad_api:
	LD	A, 0FFH
	SCF
	RET

_se_init_api:
	; Check IY first (Far RAM), then IX (TPA Overlay) for "SE" magic
	LD	A, (IY+0)
	CP	'S'
	JR	NZ, _se_try_ix
	LD	A, (IY+1)
	CP	'E'
	JR	NZ, _se_try_ix
	PUSH	IY
	POP	HL
	JR	_se_got_api
_se_try_ix:
	LD	A, (IX+0)
	CP	'S'
	JR	NZ, _se_fail_api
	LD	A, (IX+1)
	CP	'E'
	JR	NZ, _se_fail_api
	PUSH	IX
	POP	HL
_se_got_api:
	; Zero BSS before storing ___se_api (kept in DATA so never zeroed)
	PUSH	HL
	LD	BC, __bss_size
	LD	A, B
	OR	C
	JR	Z, _se_bss_ok
	LD	HL, __bss_start
	LD	(HL), 0
	DEC	BC
	LD	A, B
	OR	C
	JR	Z, _se_bss_ok
	LD	D, H
	LD	E, L
	INC	DE
	LDIR
_se_bss_ok:
	POP	HL
	LD	(___se_api), HL
	OR	A
	RET
_se_fail_api:
	SCF
	RET

	.SECTION	DATA
___se_api:
	DW	0
___se_about_vec:
	DW	0
___se_config_vec:
	DW	0
