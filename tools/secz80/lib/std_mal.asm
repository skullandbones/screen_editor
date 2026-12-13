; std_mal.asm - Free-list malloc(size) & coalescing free(ptr) for SECZ80
; Block header (4 bytes before payload):
;   +0..1  size_flags (even usable bytes; bit 0 = 1 if allocated, 0 if free)
;   +2..3  next_hdr   (pointer to next block header in address order, or 0)
	.SECTION	CODE
	.PUBLIC	_malloc
	.PUBLIC	_free
	.EXTERN	__cz_sbrk_u

; void *malloc(unsigned int size)
_malloc:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
; Reject absurd sizes (>= 0FFF0H) that would wrap header addition
	LD	A, H
	CP	0FFH
	JR	NZ, _ml_nz
	LD	A, L
	CP	0F0H
	JP	NC, _ml_null
_ml_nz:
; Round 0 -> 2, odd -> next even
	LD	A, H
	OR	L
	JR	NZ, _ml_ev
	LD	HL, 2
	JR	_ml_req
_ml_ev:
	INC	HL
	RES	0, L
_ml_req:
	LD	(_ml_sz), HL
; First-fit search through heap chain
	LD	HL, (_mh_head)
_ml_lp:
	LD	A, H
	OR	L
	JR	Z, _ml_grow
	PUSH	HL
	POP	IX
	LD	E, (IX+0)
	LD	D, (IX+1)
	BIT	0, E
	JR	NZ, _ml_nxt
; Free block: check size (DE) >= req
	LD	BC, (_ml_sz)
	EX	DE, HL
	OR	A
	SBC	HL, BC
	JR	C, _ml_nxt
; Fits! Check if remainder (HL) >= 6 for split (4B hdr + >=2B payload)
	LD	A, H
	OR	A
	JR	NZ, _ml_spl
	LD	A, L
	CP	6
	JR	C, _ml_take
_ml_spl:
; Split: new_blk = IX + 4 + req; new_sz = rem - 4
	LD	DE, 4
	OR	A
	SBC	HL, DE
	PUSH	HL
	PUSH	IX
	POP	HL
	ADD	HL, DE
	ADD	HL, BC
; HL = new_blk; set new_blk->size = rem-4, new_blk->next = IX->next
	POP	DE
	LD	(HL), E
	INC	HL
	LD	(HL), D
	INC	HL
	LD	E, (IX+2)
	LD	D, (IX+3)
	LD	(HL), E
	INC	HL
	LD	(HL), D
	DEC	HL
	DEC	HL
	DEC	HL
; IX->next = new_blk; IX->size = req | 1
	LD	(IX+2), L
	LD	(IX+3), H
	LD	A, C
	OR	01H
	LD	(IX+0), A
	LD	(IX+1), B
; If IX was tail, update tail = new_blk
	LD	A, D
	OR	E
	JR	NZ, _ml_ret
	LD	(_mh_tail), HL
	JR	_ml_ret
_ml_take:
	SET	0, (IX+0)
	JR	_ml_ret
_ml_nxt:
	LD	L, (IX+2)
	LD	H, (IX+3)
	JR	_ml_lp

; Grow heap via __cz_sbrk_u(req + 4)
_ml_grow:
	LD	HL, (_ml_sz)
	LD	DE, 4
	ADD	HL, DE
	CALL	__cz_sbrk_u
	JR	C, _ml_null
	PUSH	HL
	POP	IX
	LD	BC, (_ml_sz)
	LD	A, C
	OR	01H
	LD	(IX+0), A
	LD	(IX+1), B
	LD	(IX+2), 0
	LD	(IX+3), 0
	LD	DE, (_mh_head)
	LD	A, D
	OR	E
	JR	NZ, _ml_app
	LD	(_mh_head), HL
	LD	(_mh_tail), HL
	JR	_ml_ret
_ml_app:
	EX	DE, HL
	LD	HL, (_mh_tail)
	INC	HL
	INC	HL
	LD	(HL), E
	INC	HL
	LD	(HL), D
	LD	(_mh_tail), DE
_ml_ret:
	PUSH	IX
	POP	HL
	LD	DE, 4
	ADD	HL, DE
	POP	IX
	RET
_ml_null:
	LD	HL, 0
	POP	IX
	RET

; void free(void *ptr) - mark free and coalesce all adjacent free blocks
_free:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	A, H
	OR	L
	JR	Z, _fr_dn
	LD	DE, 4
	OR	A
	SBC	HL, DE
	RES	0, (HL)
; Coalesce pass from _mh_head
	LD	HL, (_mh_head)
_fr_lp:
	LD	A, H
	OR	L
	JR	Z, _fr_dn
	PUSH	HL
	POP	IX
	LD	C, (IX+0)
	LD	B, (IX+1)
	BIT	0, C
	JR	NZ, _fr_nxt
; IX is free; check IX->next
	LD	L, (IX+2)
	LD	H, (IX+3)
	LD	A, H
	OR	L
	JR	Z, _fr_dn
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	DEC	HL
	BIT	0, E
	JR	NZ, _fr_nxt
; Both IX and next (HL) are free: verify contiguous (IX + 4 + BC == HL)
	PUSH	HL
	PUSH	IX
	POP	HL
	ADD	HL, BC
	LD	BC, 4
	ADD	HL, BC
	POP	BC
	OR	A
	SBC	HL, BC
	JR	NZ, _fr_nc
; Merge BC (next) into IX: IX->size += 4 + DE; IX->next = BC->next
	LD	L, (IX+0)
	LD	H, (IX+1)
	ADD	HL, DE
	LD	DE, 4
	ADD	HL, DE
	LD	(IX+0), L
	LD	(IX+1), H
	LD	L, C
	LD	H, B
	INC	HL
	INC	HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	(IX+2), E
	LD	(IX+3), D
; If merged tail, update _mh_tail = IX
	LD	A, D
	OR	E
	JR	NZ, _fr_same
	LD	(_mh_tail), IX
_fr_same:
	PUSH	IX
	POP	HL
	JR	_fr_lp
_fr_nc:
	LD	L, C
	LD	H, B
	JR	_fr_lp
_fr_nxt:
	LD	L, (IX+2)
	LD	H, (IX+3)
	JR	_fr_lp
_fr_dn:
	POP	IX
	RET

	.SECTION	BSS
_mh_head:
	DS	2
_mh_tail:
	DS	2
_ml_sz:
	DS	2
