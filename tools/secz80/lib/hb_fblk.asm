; hb_fblk.asm - Fast SYSBNKCPY block transfers for __far pointers
; void hb_far_to(void __far *dst, const void *src, unsigned int len)
; void hb_far_from(void *dst, const void __far *src, unsigned int len)
	.SECTION	CODE
	.PUBLIC	_hb_far_to
	.PUBLIC	_hb_far_from
	.EXTERN	___cz_far_init
	.EXTERN	___cz_far_top

; Stack for hb_far_to: (IX+4)=len, (IX+6)=src, (IX+8)=dst_lo, (IX+10)=dst_hi
_hb_far_to:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	IY
	LD	A, 1
	LD	(_fb_dir), A
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_fb_flo), HL
	LD	L, (IX+10)
	LD	H, (IX+11)
	LD	(_fb_fhi), HL
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	(_fb_near), HL
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	(_fb_rem), HL
	JR	_fb_go

; Stack for hb_far_from: (IX+4)=len, (IX+6)=src_lo, (IX+8)=src_hi, (IX+10)=dst
_hb_far_from:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	IY
	XOR	A
	LD	(_fb_dir), A
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	(_fb_flo), HL
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_fb_fhi), HL
	LD	L, (IX+10)
	LD	H, (IX+11)
	LD	(_fb_near), HL
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	(_fb_rem), HL

_fb_go:
	LD	A, (___cz_far_top)
	OR	A
	CALL	Z, ___cz_far_init
	LD	B, 0F3H
	PUSH	IX
	RST	08H
	POP	IX
	LD	A, C
	LD	(_fb_tpa), A

_fb_lp:
	LD	HL, (_fb_rem)
	LD	A, H
	OR	L
	JP	Z, _fb_done

	; Compute physical far bank & 0..7FFFH bank offset from (_fb_fhi:_fb_flo)
	LD	HL, (_fb_flo)
	LD	DE, (_fb_fhi)
	LD	A, H
	RLA
	LD	A, E
	RLA
	LD	C, A
	LD	A, (___cz_far_top)
	SUB	C
	LD	(_fb_fbnk), A
	RES	7, H
	LD	(_fb_foff), HL

	; avail = 0x8000 - foff; chunk = min(avail, rem)
	EX	DE, HL
	LD	HL, 8000H
	OR	A
	SBC	HL, DE
	LD	BC, (_fb_rem)
	PUSH	HL
	OR	A
	SBC	HL, BC
	POP	HL
	JR	C, _fb_usehl
	LD	H, B
	LD	L, C
_fb_usehl:
	LD	(_fb_chk), HL

	; SYSSETCPY: D=dst_bnk, E=src_bnk, HL=len
	LD	A, (_fb_dir)
	OR	A
	JR	Z, _fb_from
	LD	A, (_fb_fbnk)
	LD	D, A
	LD	A, (_fb_tpa)
	LD	E, A
	LD	B, 0F4H
	PUSH	IX
	RST	08H
	POP	IX
	LD	HL, (_fb_near)
	LD	DE, (_fb_foff)
	JR	_fb_docpy
_fb_from:
	LD	A, (_fb_tpa)
	LD	D, A
	LD	A, (_fb_fbnk)
	LD	E, A
	LD	B, 0F4H
	PUSH	IX
	RST	08H
	POP	IX
	LD	HL, (_fb_foff)
	LD	DE, (_fb_near)
_fb_docpy:
	LD	B, 0F5H
	PUSH	IX
	RST	08H
	POP	IX

	; Advance near, 32-bit far, and decrement rem by _fb_chk
	LD	BC, (_fb_chk)
	LD	HL, (_fb_near)
	ADD	HL, BC
	LD	(_fb_near), HL
	LD	HL, (_fb_flo)
	ADD	HL, BC
	LD	(_fb_flo), HL
	JR	NC, _fb_nc
	LD	HL, (_fb_fhi)
	INC	HL
	LD	(_fb_fhi), HL
_fb_nc:
	LD	HL, (_fb_rem)
	OR	A
	SBC	HL, BC
	LD	(_fb_rem), HL
	JP	_fb_lp

_fb_done:
	POP	IY
	POP	IX
	RET

	.SECTION	BSS
_fb_dir:	DS	1
_fb_tpa:	DS	1
_fb_fbnk:	DS	1
_fb_flo:	DS	2
_fb_fhi:	DS	2
_fb_foff:	DS	2
_fb_near:	DS	2
_fb_rem:	DS	2
_fb_chk:	DS	2
