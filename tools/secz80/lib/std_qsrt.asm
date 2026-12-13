; std_qsrt.asm - Iterative O(n log n) heapsort qsort(base, nmemb, size, cmp)
; Uses O(1) stack space; safe for large or adversarial inputs on CP/M.
	.SECTION	CODE
	.PUBLIC	_qsort
	.EXTERN	__cz_mul16
	.EXTERN	__cz_call_hl

_qsort:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+10)
	LD	H, (IX+11)
	LD	(_qs_base), HL
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_qs_n), HL
; If nmemb < 2, nothing to sort
	LD	A, H
	OR	A
	JR	NZ, _qs_n2
	LD	A, L
	CP	2
	JR	C, _qs_ret
_qs_n2:
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	(_qs_sz), HL
	LD	A, H
	OR	L
	JR	Z, _qs_ret
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	(_qs_cmp), HL

; Phase 1: build max-heap: start = nmemb >> 1; while (start > 0) sift(--start, n)
	LD	HL, (_qs_n)
	LD	(_qs_lim), HL
	SRL	H
	RR	L
	LD	(_qs_idx), HL
_qs_p1:
	LD	HL, (_qs_idx)
	LD	A, H
	OR	L
	JR	Z, _qs_p2s
	DEC	HL
	LD	(_qs_idx), HL
	CALL	_qs_sift
	JR	_qs_p1

; Phase 2: for (end = n - 1; end > 0; end--) { swap(0, end); sift(0, end); }
_qs_p2s:
	LD	HL, (_qs_n)
	DEC	HL
	LD	(_qs_end), HL
_qs_p2:
	LD	HL, (_qs_end)
	LD	A, H
	OR	L
	JR	Z, _qs_ret
	LD	DE, 0
	CALL	_qs_swap
	LD	HL, (_qs_end)
	LD	(_qs_lim), HL
	LD	HL, 0
	CALL	_qs_sift
	LD	HL, (_qs_end)
	DEC	HL
	LD	(_qs_end), HL
	JR	_qs_p2

_qs_ret:
	POP	IX
	RET

; Sift down root=HL within [0, _qs_lim)
_qs_sift:
	LD	(_qs_rt), HL
_qs_slp:
; child = root * 2 + 1
	LD	HL, (_qs_rt)
	ADD	HL, HL
	INC	HL
	LD	DE, (_qs_lim)
	PUSH	HL
	OR	A
	SBC	HL, DE
	POP	HL
	RET	NC
	LD	(_qs_ch), HL
; If child + 1 < _qs_lim and cmp(child, child+1) < 0, child++
	INC	HL
	PUSH	HL
	OR	A
	SBC	HL, DE
	POP	HL
	JR	NC, _qs_cr
	EX	DE, HL
	LD	HL, (_qs_ch)
	CALL	_qs_cmpi
	BIT	7, H
	JR	Z, _qs_cr
	LD	HL, (_qs_ch)
	INC	HL
	LD	(_qs_ch), HL
_qs_cr:
; If cmp(root, child) < 0, swap(root, child), root = child, continue
	LD	HL, (_qs_rt)
	LD	DE, (_qs_ch)
	CALL	_qs_cmpi
	BIT	7, H
	RET	Z
	LD	DE, (_qs_rt)
	LD	HL, (_qs_ch)
	CALL	_qs_swap
	LD	HL, (_qs_ch)
	LD	(_qs_rt), HL
	JR	_qs_slp

; Compare elem(HL) vs elem(DE) via (*_qs_cmp)(elem(HL), elem(DE)) -> HL
_qs_cmpi:
	PUSH	DE
	CALL	_qs_addr
	POP	DE
	PUSH	HL
	EX	DE, HL
	CALL	_qs_addr
	POP	DE
	PUSH	DE
	PUSH	HL
	LD	HL, (_qs_cmp)
	CALL	__cz_call_hl
	POP	DE
	POP	DE
	RET

; Swap elem(DE) and elem(HL) byte-by-byte (_qs_sz bytes)
_qs_swap:
	PUSH	DE
	CALL	_qs_addr
	POP	DE
	PUSH	HL
	EX	DE, HL
	CALL	_qs_addr
	POP	DE
	LD	BC, (_qs_sz)
_qs_swlp:
	LD	A, (HL)
	LD	(_qs_tmp), A
	LD	A, (DE)
	LD	(HL), A
	LD	A, (_qs_tmp)
	LD	(DE), A
	INC	HL
	INC	DE
	DEC	BC
	LD	A, B
	OR	C
	JR	NZ, _qs_swlp
	RET

; Address of element HL: _qs_base + HL * _qs_sz
_qs_addr:
	LD	DE, (_qs_sz)
	CALL	__cz_mul16
	LD	DE, (_qs_base)
	ADD	HL, DE
	RET

	.SECTION	BSS
_qs_base:
	DS	2
_qs_n:
	DS	2
_qs_sz:
	DS	2
_qs_cmp:
	DS	2
_qs_lim:
	DS	2
_qs_idx:
	DS	2
_qs_end:
	DS	2
_qs_rt:
	DS	2
_qs_ch:
	DS	2
_qs_tmp:
	DS	1
