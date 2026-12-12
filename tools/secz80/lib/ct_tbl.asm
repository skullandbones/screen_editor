; ct_tbl.asm - Compact 128-byte ASCII <ctype.h> lookup table & classifiers
; Bits: 01=U, 02=L, 04=D, 08=S, 10=P, 20=C, 40=X(A-F/a-f), 80=B(space)
	.SECTION	CODE
	.PUBLIC	_isupper
	.PUBLIC	_islower
	.PUBLIC	_isalpha
	.PUBLIC	_isdigit
	.PUBLIC	_isalnum
	.PUBLIC	_isspace
	.PUBLIC	_ispunct
	.PUBLIC	_isgraph
	.PUBLIC	_isprint
	.PUBLIC	_iscntrl
	.PUBLIC	_isxdigit

_isupper:
	LD	E, 01H
	JR	_ct_chk
_islower:
	LD	E, 02H
	JR	_ct_chk
_isalpha:
	LD	E, 03H
	JR	_ct_chk
_isdigit:
	LD	E, 04H
	JR	_ct_chk
_isalnum:
	LD	E, 07H
	JR	_ct_chk
_isspace:
	LD	E, 08H
	JR	_ct_chk
_ispunct:
	LD	E, 10H
	JR	_ct_chk
_isgraph:
	LD	E, 17H
	JR	_ct_chk
_isprint:
	LD	E, 97H
	JR	_ct_chk
_iscntrl:
	LD	E, 20H
	JR	_ct_chk
_isxdigit:
	LD	E, 44H

_ct_chk:
	POP	BC
	POP	HL
	PUSH	HL
	PUSH	BC
	LD	A, H
	OR	A
	JR	NZ, _ct_no
	BIT	7, L
	JR	NZ, _ct_no
	LD	BC, _ct_tab
	ADD	HL, BC
	LD	A, (HL)
	AND	E
	LD	HL, 0
	RET	Z
	INC	HL
	RET
_ct_no:
	LD	HL, 0
	RET

	.SECTION	DATA
_ct_tab:
; 0x00..0x0F (0x09..0x0D = C|S = 28H)
	DB	20H, 20H, 20H, 20H, 20H, 20H, 20H, 20H
	DB	20H, 28H, 28H, 28H, 28H, 28H, 20H, 20H
; 0x10..0x1F (C = 20H)
	DB	20H, 20H, 20H, 20H, 20H, 20H, 20H, 20H
	DB	20H, 20H, 20H, 20H, 20H, 20H, 20H, 20H
; 0x20..0x2F (' '=B|S=88H, '!'..'/'=P=10H)
	DB	88H, 10H, 10H, 10H, 10H, 10H, 10H, 10H
	DB	10H, 10H, 10H, 10H, 10H, 10H, 10H, 10H
; 0x30..0x3F ('0'..'9'=D=04H, ':'..'?'=P=10H)
	DB	04H, 04H, 04H, 04H, 04H, 04H, 04H, 04H
	DB	04H, 04H, 10H, 10H, 10H, 10H, 10H, 10H
; 0x40..0x4F ('@'=P=10H, 'A'..'F'=U|X=41H, 'G'..'O'=U=01H)
	DB	10H, 41H, 41H, 41H, 41H, 41H, 41H, 01H
	DB	01H, 01H, 01H, 01H, 01H, 01H, 01H, 01H
; 0x50..0x5F ('P'..'Z'=U=01H, '['..'_'=P=10H)
	DB	01H, 01H, 01H, 01H, 01H, 01H, 01H, 01H
	DB	01H, 01H, 01H, 10H, 10H, 10H, 10H, 10H
; 0x60..0x6F ('`'=P=10H, 'a'..'f'=L|X=42H, 'g'..'o'=L=02H)
	DB	10H, 42H, 42H, 42H, 42H, 42H, 42H, 02H
	DB	02H, 02H, 02H, 02H, 02H, 02H, 02H, 02H
; 0x70..0x7F ('p'..'z'=L=02H, '{'..'~'=P=10H, DEL=C=20H)
	DB	02H, 02H, 02H, 02H, 02H, 02H, 02H, 02H
	DB	02H, 02H, 02H, 10H, 10H, 10H, 10H, 20H
