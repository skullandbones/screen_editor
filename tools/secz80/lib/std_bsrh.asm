; std_bsrh.asm - bsearch(key, base, nmemb, size, cmp) for SECZ80
; Stack: IX+12=key, IX+10=base, IX+8=nmemb, IX+6=size, IX+4=cmp
	.SECTION	CODE
	.PUBLIC	_bsearch
	.EXTERN	__cz_mul16
	.EXTERN	__cz_call_hl

_bsearch:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	HL, 0
	LD	(_bs_lo), HL
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_bs_hi), HL
_bs_lp:
	LD	HL, (_bs_hi)
	LD	DE, (_bs_lo)
	OR	A
	SBC	HL, DE
	JR	Z, _bs_nf
	JR	C, _bs_nf
; mid = lo + ((hi - lo) >> 1)
	SRL	H
	RR	L
	ADD	HL, DE
	LD	(_bs_mid), HL
; ptr = base + mid * size
	LD	E, (IX+6)
	LD	D, (IX+7)
	CALL	__cz_mul16
	LD	E, (IX+10)
	LD	D, (IX+11)
	ADD	HL, DE
	LD	(_bs_ptr), HL
; res = cmp(key, ptr)
	LD	E, (IX+12)
	LD	D, (IX+13)
	PUSH	DE
	PUSH	HL
	LD	L, (IX+4)
	LD	H, (IX+5)
	CALL	__cz_call_hl
	POP	DE
	POP	DE
	LD	A, H
	OR	L
	JR	Z, _bs_hit
	BIT	7, H
	JR	Z, _bs_gt
; key < elem: hi = mid
	LD	HL, (_bs_mid)
	LD	(_bs_hi), HL
	JR	_bs_lp
_bs_gt:
; key > elem: lo = mid + 1
	LD	HL, (_bs_mid)
	INC	HL
	LD	(_bs_lo), HL
	JR	_bs_lp
_bs_hit:
	LD	HL, (_bs_ptr)
	POP	IX
	RET
_bs_nf:
	LD	HL, 0
	POP	IX
	RET

	.SECTION	BSS
_bs_lo:
	DS	2
_bs_hi:
	DS	2
_bs_mid:
	DS	2
_bs_ptr:
	DS	2
