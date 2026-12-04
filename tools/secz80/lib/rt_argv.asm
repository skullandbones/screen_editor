; rt_argv.asm - CP/M 0080H command-tail tokenizer for main(argc, argv)
; Copies 0080H tail into BSS _CZ_CMD, tokenizes whitespace & "quoted args",
; sets argv[0] = "", argv[1..argc-1], argv[argc] = NULL (max 16 args).
; Output: HL = argc, DE = _CZ_ARGV (preserves IX).
	.SECTION	CODE
	.PUBLIC	__cz_argv

__cz_argv:
	LD	HL, 0080H
	LD	C, (HL)
	RES	7, C
	LD	B, 0
	INC	HL
	LD	DE, _CZ_CMD
	LD	A, C
	OR	A
	JR	Z, _ca_copied
	LDIR
_ca_copied:
	XOR	A
	LD	(DE), A
	LD	HL, _CZ_NUL
	LD	(_CZ_ARGV), HL
	LD	DE, _CZ_ARGV + 2
	LD	HL, _CZ_CMD
	LD	B, 1

_ca_skip:
	LD	A, (HL)
	OR	A
	JR	Z, _ca_done
	CP	20H
	JR	Z, _ca_sk_nx
	CP	09H
	JR	NZ, _ca_tok
_ca_sk_nx:
	INC	HL
	JR	_ca_skip

_ca_tok:
	LD	A, B
	CP	16
	JR	NC, _ca_done
	LD	A, (HL)
	CP	22H
	JR	NZ, _ca_unq
	INC	HL
	CALL	_ca_store
_ca_qlp:
	LD	A, (HL)
	OR	A
	JR	Z, _ca_done
	CP	22H
	JR	Z, _ca_term
	INC	HL
	JR	_ca_qlp

_ca_unq:
	CALL	_ca_store
_ca_ulp:
	LD	A, (HL)
	OR	A
	JR	Z, _ca_done
	CP	20H
	JR	Z, _ca_term
	CP	09H
	JR	Z, _ca_term
	INC	HL
	JR	_ca_ulp

_ca_term:
	LD	(HL), 0
	INC	HL
	JR	_ca_skip

_ca_store:
	EX	DE, HL
	LD	(HL), E
	INC	HL
	LD	(HL), D
	INC	HL
	EX	DE, HL
	INC	B
	RET

_ca_done:
	EX	DE, HL
	LD	(HL), 0
	INC	HL
	LD	(HL), 0
	LD	L, B
	LD	H, 0
	LD	DE, _CZ_ARGV
	RET

_CZ_NUL:
	DB	00H

	.SECTION	BSS
_CZ_CMD:
	DS	130
_CZ_ARGV:
	DS	34
