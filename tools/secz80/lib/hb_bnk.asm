; hb_bnk.asm - RomWBW HBIOS Far-RAM __banked call trampoline & loader
	.SECTION	CODE
	.PUBLIC	___cz_bnkcall
	.PUBLIC	___cz_bnk_init
	.EXTERN	___cz_bnk_cfg

___cz_bnkcall:
	PUSH	AF
	LD	A, (_cz_bnk_base)
	OR	A
	CALL	Z, ___cz_bnk_init
	POP	AF
	DEC	A
	PUSH	HL
	LD	HL, _cz_bnk_base
	ADD	A, (HL)
	POP	HL
	JP	0FFF9H

___cz_bnk_init:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	IX
	PUSH	IY

	; Query current TPA bank & first RomWBW application Far RAM bank
	LD	B, 0F3H
	RST	08H
	LD	A, C
	LD	(_cz_tpa_bnk), A
	LD	B, 0F8H
	LD	C, 0F5H
	RST	08H
	LD	A, H
	LD	(_cz_bnk_base), A

	; Build 36-byte CP/M FCB from ___cz_bnk_cfg (1B count + 11B FCB name)
	LD	HL, _cz_bnk_fcb
	LD	(HL), 0
	INC	HL
	EX	DE, HL
	LD	HL, ___cz_bnk_cfg
	LD	A, (HL)
	LD	(_cz_bnk_nb), A
	INC	HL
	LD	BC, 11
	LDIR
	EX	DE, HL
	LD	B, 24
_bi_z:
	LD	(HL), 0
	INC	HL
	DJNZ	_bi_z

	; Open <PROG>.BNK via BDOS 15
	LD	DE, _cz_bnk_fcb
	LD	C, 15
	PUSH	IY
	CALL	0005H
	POP	IY
	INC	A
	JR	NZ, _bi_opok
	; Missing .BNK file: print BNK? and warm boot cleanly
	LD	E, 'B'
	LD	C, 2
	CALL	0005H
	LD	E, 'N'
	LD	C, 2
	CALL	0005H
	LD	E, 'K'
	LD	C, 2
	CALL	0005H
	LD	E, '?'
	LD	C, 2
	CALL	0005H
	JP	0000H

_bi_opok:
	LD	A, 128
	LD	(_cz_bnk_pos), A
	; Skip 8-byte CZBK header (magic4 + nbanks2 + rsvd2)
	LD	B, 8
_bi_sk:
	PUSH	BC
	CALL	_bi_getc
	POP	BC
	DJNZ	_bi_sk

	LD	A, (_cz_bnk_base)
	LD	(_cz_bnk_cur), A
	LD	A, (_cz_bnk_nb)
	LD	(_cz_bnk_bi), A

_bi_bloop:
	LD	A, (_cz_bnk_bi)
	OR	A
	JR	Z, _bi_done
	DEC	A
	LD	(_cz_bnk_bi), A

	; Read load_org (u16) and bank payload size (u16)
	CALL	_bi_get16
	LD	(_cz_bnk_dst), HL
	CALL	_bi_get16
	LD	(_cz_bnk_rem), HL

_bi_cloop:
	LD	HL, (_cz_bnk_rem)
	LD	A, H
	OR	L
	JR	Z, _bi_bnxt
	LD	A, (_cz_bnk_pos)
	CP	128
	CALL	NC, _bi_refill
	; chunk = min(128 - pos, rem)
	LD	A, (_cz_bnk_pos)
	LD	E, A
	LD	A, 128
	SUB	E
	LD	C, A
	LD	B, 0
	LD	HL, (_cz_bnk_rem)
	OR	A
	SBC	HL, BC
	JR	NC, _bi_usebc
	LD	BC, (_cz_bnk_rem)
_bi_usebc:
	; SYSSETCPY: D=dst_bnk, E=tpa_bnk, HL=len
	PUSH	BC
	LD	H, B
	LD	L, C
	LD	A, (_cz_bnk_cur)
	LD	D, A
	LD	A, (_cz_tpa_bnk)
	LD	E, A
	LD	B, 0F4H
	RST	08H
	; SYSBNKCPY: HL=src_in_tpa, DE=dst_in_far
	LD	A, (_cz_bnk_pos)
	LD	L, A
	LD	H, 0
	LD	DE, _cz_bnk_dma
	ADD	HL, DE
	LD	DE, (_cz_bnk_dst)
	LD	B, 0F5H
	RST	08H
	POP	BC
	; Advance pos, dst, rem by BC
	LD	A, (_cz_bnk_pos)
	ADD	A, C
	LD	(_cz_bnk_pos), A
	LD	HL, (_cz_bnk_dst)
	ADD	HL, BC
	LD	(_cz_bnk_dst), HL
	LD	HL, (_cz_bnk_rem)
	OR	A
	SBC	HL, BC
	LD	(_cz_bnk_rem), HL
	JR	_bi_cloop

_bi_bnxt:
	LD	A, (_cz_bnk_cur)
	INC	A
	LD	(_cz_bnk_cur), A
	JR	_bi_bloop

_bi_done:
	LD	DE, _cz_bnk_fcb
	LD	C, 16
	PUSH	IY
	CALL	0005H
	POP	IY
	LD	DE, 0080H
	LD	C, 26
	PUSH	IY
	CALL	0005H
	POP	IY

	POP	IY
	POP	IX
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

_bi_refill:
	LD	DE, _cz_bnk_dma
	LD	C, 26
	PUSH	IY
	CALL	0005H
	POP	IY
	LD	DE, _cz_bnk_fcb
	LD	C, 20
	PUSH	IY
	CALL	0005H
	POP	IY
	XOR	A
	LD	(_cz_bnk_pos), A
	RET

_bi_getc:
	LD	A, (_cz_bnk_pos)
	CP	128
	CALL	NC, _bi_refill
	LD	A, (_cz_bnk_pos)
	LD	E, A
	INC	A
	LD	(_cz_bnk_pos), A
	LD	D, 0
	LD	HL, _cz_bnk_dma
	ADD	HL, DE
	LD	A, (HL)
	RET

_bi_get16:
	CALL	_bi_getc
	PUSH	AF
	CALL	_bi_getc
	LD	H, A
	POP	AF
	LD	L, A
	RET

	.SECTION	BSS
_cz_bnk_base:	DS	1
_cz_tpa_bnk:	DS	1
_cz_bnk_nb:	DS	1
_cz_bnk_bi:	DS	1
_cz_bnk_cur:	DS	1
_cz_bnk_pos:	DS	1
_cz_bnk_dst:	DS	2
_cz_bnk_rem:	DS	2
_cz_bnk_fcb:	DS	36
_cz_bnk_dma:	DS	128
