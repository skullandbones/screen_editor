; mem_move.asm - Overlap-safe memmove(dst, src, n) -> dst (LDIR / LDDR)
	.SECTION	CODE
	.PUBLIC	_memmove

_memmove:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	E, (IX+8)
	LD	D, (IX+9)
	PUSH	DE
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
	LD	A, B
	OR	C
	JR	Z, _mmv_dn
; Compare dst (DE) vs src (HL): if DE <= HL, use forward LDIR
	PUSH	DE
	EX	DE, HL
	OR	A
	SBC	HL, DE
	EX	DE, HL
	POP	DE
	JR	Z, _mmv_dn
	JR	C, _mmv_fwd
; dst > src: copy backward with LDDR from src+n-1 to dst+n-1
	ADD	HL, BC
	DEC	HL
	EX	DE, HL
	ADD	HL, BC
	DEC	HL
	EX	DE, HL
	LDDR
	JR	_mmv_dn
_mmv_fwd:
	LDIR
_mmv_dn:
	POP	HL
	POP	IX
	RET
