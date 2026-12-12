; std_real.asm - realloc(ptr, size) for SECZ80 heap allocator
	.SECTION	CODE
	.PUBLIC	_realloc
	.EXTERN	_malloc
	.EXTERN	_free
	.EXTERN	_memcpy

_realloc:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
; realloc(NULL, size) == malloc(size)
	LD	A, D
	OR	E
	JR	NZ, _rl_nn
	PUSH	BC
	CALL	_malloc
	POP	DE
	POP	IX
	RET
_rl_nn:
; realloc(ptr, 0) == free(ptr), return NULL
	LD	A, B
	OR	C
	JR	NZ, _rl_sz
	PUSH	DE
	CALL	_free
	POP	DE
	LD	HL, 0
	POP	IX
	RET
_rl_sz:
; Read old usable size from header at ptr - 4
	LD	L, E
	LD	H, D
	DEC	HL
	DEC	HL
	DEC	HL
	DEC	HL
	LD	A, (HL)
	AND	0FEH
	INC	HL
	LD	H, (HL)
	LD	L, A
; If old_sz >= new_sz, keep existing block in place
	PUSH	HL
	OR	A
	SBC	HL, BC
	POP	HL
	JR	C, _rl_mv
	EX	DE, HL
	POP	IX
	RET
_rl_mv:
; Allocate new block, copy old_sz bytes, free old block
	PUSH	HL
	PUSH	DE
	PUSH	BC
	CALL	_malloc
	POP	BC
	POP	DE
	POP	BC
	LD	A, H
	OR	L
	JR	Z, _rl_ret
	PUSH	HL
	PUSH	DE
	PUSH	HL
	PUSH	DE
	PUSH	BC
	CALL	_memcpy
	POP	BC
	POP	BC
	POP	BC
	CALL	_free
	POP	DE
	POP	HL
_rl_ret:
	POP	IX
	RET
