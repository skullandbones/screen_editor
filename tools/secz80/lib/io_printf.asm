; io_printf.asm - Formatted console printf(fmt, ...) for SECZ80 LIBC.LIB
; Supports: %c %s %d %i %u %x %X %p %ld %li %lu %lx %lX %%
; Flags/width: '-' (left-justify), '0' (zero-pad), decimal minimum width
; Calling convention: caller pushes args left-to-right, sets HL = pbytes.
	.SECTION	CODE
	.PUBLIC	_printf
	.EXTERN	__cz_putc_hl
	.EXTERN	__cz_udiv16
	.EXTERN	__cz_ludiv
	.EXTERN	__cz_lneg
	.EXTERN	_CZ_LREM

_printf:
	ADD	HL, SP
	PUSH	IX
	LD	(PF_ARG), HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	(PF_FMT), DE
	LD	HL, 0
	LD	(PF_CNT), HL

PF_LOOP:
	CALL	PF_GETC
	OR	A
	JP	Z, PF_DONE
	CP	25H
	JR	Z, PF_SPEC
	CALL	PF_EMIT
	JR	PF_LOOP

PF_SPEC:
	XOR	A
	LD	(PF_FLG), A
	LD	(PF_WID), A

; Parse flags: '-' (bit 0), '0' (bit 1), ignore '+' and ' '
PF_FLG_LP:
	CALL	PF_GETC
	CP	2DH
	JR	Z, PF_F_LEFT
	CP	30H
	JR	Z, PF_F_ZERO
	CP	2BH
	JR	Z, PF_FLG_LP
	CP	20H
	JR	Z, PF_FLG_LP
	JR	PF_WID_CHK

PF_F_LEFT:
	LD	A, (PF_FLG)
	OR	01H
	LD	(PF_FLG), A
	JR	PF_FLG_LP

PF_F_ZERO:
	LD	A, (PF_FLG)
	OR	02H
	LD	(PF_FLG), A
	JR	PF_FLG_LP

; Parse optional decimal width (0..255)
PF_WID_LP:
	CALL	PF_GETC
PF_WID_CHK:
	CP	30H
	JR	C, PF_MOD_CHK
	CP	3AH
	JR	NC, PF_MOD_CHK
	SUB	30H
	LD	B, A
	LD	A, (PF_WID)
	LD	C, A
	ADD	A, A
	ADD	A, A
	ADD	A, C
	ADD	A, A
	ADD	A, B
	LD	(PF_WID), A
	JR	PF_WID_LP

; Optional 'l' / 'L' length modifier (bit 2)
PF_MOD_CHK:
	CP	6CH
	JR	Z, PF_SET_L
	CP	4CH
	JR	NZ, PF_DISP
PF_SET_L:
	LD	A, (PF_FLG)
	OR	04H
	LD	(PF_FLG), A
	CALL	PF_GETC

PF_DISP:
	OR	A
	JP	Z, PF_DONE
	CP	25H
	JR	Z, PF_PCT
	CP	63H
	JR	Z, PF_CHAR
	CP	73H
	JP	Z, PF_STR
	CP	64H
	JP	Z, PF_SDEC
	CP	69H
	JP	Z, PF_SDEC
	CP	75H
	JP	Z, PF_UDEC
	CP	78H
	JP	Z, PF_LHEX
	CP	58H
	JP	Z, PF_UHEX
	CP	70H
	JP	Z, PF_PTR

; Unknown specifier: emit '%' followed by char
	PUSH	AF
	LD	A, 25H
	CALL	PF_EMIT
	POP	AF
	CALL	PF_EMIT
	JP	PF_LOOP

PF_PCT:
	LD	A, 25H
	CALL	PF_EMIT
	JP	PF_LOOP

PF_CHAR:
	CALL	PF_NEXT16
	LD	A, L
	LD	(PF_BUF), A
	LD	A, 1
	LD	(PF_LEN), A
	LD	A, (PF_FLG)
	AND	01H
	LD	(PF_FLG), A
	JP	PF_EMIT_NUM

PF_STR:
	CALL	PF_NEXT16
	LD	A, H
	OR	L
	JR	NZ, PF_STR_OK
	LD	HL, PF_NULL_S
PF_STR_OK:
	LD	A, (PF_WID)
	OR	A
	JR	NZ, PF_STR_W
; Fast path: unpadded string of any length
PF_STR_RAW:
	LD	A, (HL)
	OR	A
	JP	Z, PF_LOOP
	CALL	PF_EMIT
	INC	HL
	JR	PF_STR_RAW

; Width-padded string
PF_STR_W:
	PUSH	HL
	LD	B, 0
PF_SLEN:
	LD	A, (HL)
	OR	A
	JR	Z, PF_SLEN_DN
	INC	HL
	INC	B
	LD	A, B
	CP	255
	JR	NZ, PF_SLEN
PF_SLEN_DN:
	LD	A, (PF_WID)
	SUB	B
	JR	NC, PF_SPAD_OK
	XOR	A
PF_SPAD_OK:
	LD	C, A
	LD	A, (PF_FLG)
	BIT	0, A
	JR	NZ, PF_S_LEFT
	LD	A, C
	CALL	PF_SPACES
	POP	HL
PF_S_R_LP:
	LD	A, (HL)
	OR	A
	JP	Z, PF_LOOP
	CALL	PF_EMIT
	INC	HL
	JR	PF_S_R_LP
PF_S_LEFT:
	POP	HL
PF_S_L_LP:
	LD	A, (HL)
	OR	A
	JR	Z, PF_S_L_PD
	CALL	PF_EMIT
	INC	HL
	JR	PF_S_L_LP
PF_S_L_PD:
	LD	A, C
	CALL	PF_SPACES
	JP	PF_LOOP

PF_SDEC:
	LD	A, (PF_FLG)
	BIT	2, A
	JR	NZ, PF_SDEC32
	CALL	PF_NEXT16
	BIT	7, H
	JR	Z, PF_SD16_P
	LD	A, (PF_FLG)
	OR	10H
	LD	(PF_FLG), A
	XOR	A
	SUB	L
	LD	L, A
	SBC	A, A
	SUB	H
	LD	H, A
PF_SD16_P:
	LD	A, 10
	JP	PF_U16_BASE

PF_SDEC32:
	CALL	PF_NEXT32
	BIT	7, D
	JR	Z, PF_SD32_P
	LD	A, (PF_FLG)
	OR	10H
	LD	(PF_FLG), A
	CALL	__cz_lneg
PF_SD32_P:
	LD	A, 10
	JP	PF_U32_BASE

PF_UDEC:
	LD	A, (PF_FLG)
	BIT	2, A
	JR	NZ, PF_UDEC32
	CALL	PF_NEXT16
	LD	A, 10
	JP	PF_U16_BASE
PF_UDEC32:
	CALL	PF_NEXT32
	LD	A, 10
	JP	PF_U32_BASE

PF_UHEX:
	LD	A, (PF_FLG)
	OR	08H
	LD	(PF_FLG), A
PF_LHEX:
	LD	A, (PF_FLG)
	BIT	2, A
	JR	NZ, PF_HEX32
	CALL	PF_NEXT16
	LD	A, 16
	JP	PF_U16_BASE
PF_HEX32:
	CALL	PF_NEXT32
	LD	A, 16
	JP	PF_U32_BASE

PF_PTR:
	LD	A, 30H
	CALL	PF_EMIT
	LD	A, 78H
	CALL	PF_EMIT
	CALL	PF_NEXT16
	LD	A, 0AH
	LD	(PF_FLG), A
	LD	A, 4
	LD	(PF_WID), A
	LD	A, 16
	JP	PF_U16_BASE

; Convert unsigned 16-bit HL in base A (10 or 16) into PF_BUF (LSB first)
PF_U16_BASE:
	LD	(PF_BASE), A
	LD	A, H
	OR	L
	JR	NZ, PF_U16_NZ
	LD	A, 30H
	LD	(PF_BUF), A
	LD	A, 1
	LD	(PF_LEN), A
	JP	PF_EMIT_NUM
PF_U16_NZ:
	LD	DE, PF_BUF
	LD	(PF_BPTR), DE
	XOR	A
	LD	(PF_LEN), A
PF_U16_LP:
	LD	A, H
	OR	L
	JP	Z, PF_EMIT_NUM
	EX	DE, HL
	LD	A, (PF_BASE)
	LD	L, A
	LD	H, 0
	CALL	__cz_udiv16
	LD	A, E
	CALL	PF_DIG_CH
	PUSH	HL
	LD	HL, (PF_BPTR)
	LD	(HL), A
	INC	HL
	LD	(PF_BPTR), HL
	LD	A, (PF_LEN)
	INC	A
	LD	(PF_LEN), A
	POP	HL
	JR	PF_U16_LP

; Convert unsigned 32-bit DE:HL in base A (10 or 16) into PF_BUF (LSB first)
PF_U32_BASE:
	LD	(PF_BASE), A
	LD	A, H
	OR	L
	OR	D
	OR	E
	JR	NZ, PF_U32_NZ
	LD	A, 30H
	LD	(PF_BUF), A
	LD	A, 1
	LD	(PF_LEN), A
	JP	PF_EMIT_NUM
PF_U32_NZ:
	PUSH	HL
	LD	HL, PF_BUF
	LD	(PF_BPTR), HL
	XOR	A
	LD	(PF_LEN), A
	POP	HL
PF_U32_LP:
	LD	A, H
	OR	L
	OR	D
	OR	E
	JP	Z, PF_EMIT_NUM
	PUSH	DE
	PUSH	HL
	LD	DE, 0
	LD	A, (PF_BASE)
	LD	L, A
	LD	H, 0
	CALL	__cz_ludiv
	LD	A, (_CZ_LREM)
	CALL	PF_DIG_CH
	PUSH	HL
	LD	HL, (PF_BPTR)
	LD	(HL), A
	INC	HL
	LD	(PF_BPTR), HL
	LD	A, (PF_LEN)
	INC	A
	LD	(PF_LEN), A
	POP	HL
	JR	PF_U32_LP

; Emit PF_BUF[PF_LEN-1..0] with sign, width, zero-pad, and left-justify
PF_EMIT_NUM:
	LD	A, (PF_LEN)
	LD	B, A
	LD	A, (PF_FLG)
	BIT	4, A
	JR	Z, PF_EN_NS
	INC	B
PF_EN_NS:
	LD	A, (PF_WID)
	SUB	B
	JR	NC, PF_EN_PD
	XOR	A
PF_EN_PD:
	LD	C, A
	LD	A, (PF_FLG)
	BIT	0, A
	JR	NZ, PF_EN_LEFT
	BIT	1, A
	JR	NZ, PF_EN_ZERO
; Right-justified with spaces
	LD	A, C
	CALL	PF_SPACES
	CALL	PF_EMIT_SGN
	CALL	PF_EMIT_DIG
	JP	PF_LOOP

; Right-justified with leading zeros after sign
PF_EN_ZERO:
	CALL	PF_EMIT_SGN
	LD	A, C
	CALL	PF_ZEROS
	CALL	PF_EMIT_DIG
	JP	PF_LOOP

; Left-justified with trailing spaces
PF_EN_LEFT:
	CALL	PF_EMIT_SGN
	CALL	PF_EMIT_DIG
	LD	A, C
	CALL	PF_SPACES
	JP	PF_LOOP

PF_EMIT_SGN:
	LD	A, (PF_FLG)
	BIT	4, A
	RET	Z
	LD	A, 2DH
	JP	PF_EMIT

PF_EMIT_DIG:
	LD	A, (PF_LEN)
	LD	B, A
	LD	E, A
	LD	D, 0
	LD	HL, PF_BUF
	ADD	HL, DE
PF_ED_LP:
	DEC	HL
	LD	A, (HL)
	CALL	PF_EMIT
	DJNZ	PF_ED_LP
	RET

PF_SPACES:
	OR	A
	RET	Z
	LD	B, A
PF_SP_LP:
	LD	A, 20H
	CALL	PF_EMIT
	DJNZ	PF_SP_LP
	RET

PF_ZEROS:
	OR	A
	RET	Z
	LD	B, A
PF_ZR_LP:
	LD	A, 30H
	CALL	PF_EMIT
	DJNZ	PF_ZR_LP
	RET

; Convert nibble A (0..15) to ASCII digit ('0'-'9', 'a'-'f', or 'A'-'F')
PF_DIG_CH:
	CP	10
	JR	C, PF_DC_DEC
	LD	B, A
	LD	A, (PF_FLG)
	BIT	3, A
	LD	A, B
	JR	NZ, PF_DC_UP
	ADD	A, 57H
	RET
PF_DC_UP:
	ADD	A, 37H
	RET
PF_DC_DEC:
	ADD	A, 30H
	RET

; Fetch next byte from format string
PF_GETC:
	LD	HL, (PF_FMT)
	LD	A, (HL)
	INC	HL
	LD	(PF_FMT), HL
	RET

; Pop next 16-bit argument from caller's left-to-right stack frame into HL
PF_NEXT16:
	LD	HL, (PF_ARG)
	DEC	HL
	DEC	HL
	LD	(PF_ARG), HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	RET

; Pop next 32-bit argument from caller's stack frame into DE:HL
PF_NEXT32:
	LD	HL, (PF_ARG)
	DEC	HL
	DEC	HL
	DEC	HL
	DEC	HL
	LD	(PF_ARG), HL
	LD	C, (HL)
	INC	HL
	LD	B, (HL)
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	L, C
	LD	H, B
	RET

; Emit char A via __cz_putc_hl and increment printed char count
PF_EMIT:
	PUSH	HL
	PUSH	DE
	PUSH	BC
	LD	L, A
	LD	H, 0
	CALL	__cz_putc_hl
	LD	HL, (PF_CNT)
	INC	HL
	LD	(PF_CNT), HL
	POP	BC
	POP	DE
	POP	HL
	RET

PF_DONE:
	LD	HL, (PF_CNT)
	POP	IX
	RET

PF_NULL_S:
	DB	28H, 6EH, 75H, 6CH, 6CH, 29H, 00H

	.SECTION	BSS
PF_FMT:
	DS	2
PF_ARG:
	DS	2
PF_CNT:
	DS	2
PF_BPTR:
	DS	2
PF_FLG:
	DS	1
PF_WID:
	DS	1
PF_BASE:
	DS	1
PF_LEN:
	DS	1
PF_BUF:
	DS	12
