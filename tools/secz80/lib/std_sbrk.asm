; std_sbrk.asm - sbrk(int incr) & __cz_sbrk_u(HL=unsigned bytes)
; Grows upward from __bss_end with 512-byte safety guard below active SP.
	.SECTION	CODE
	.PUBLIC	_sbrk
	.PUBLIC	__cz_sbrk_u
	.EXTERN	__bss_end
	.EXTERN	__cz_set_err

; void *sbrk(int incr) -> old brk or (void *)-1 on ENOMEM
_sbrk:
	POP	DE
	POP	HL
	PUSH	HL
	PUSH	DE
	CALL	_sb_init
	BIT	7, H
	JR	NZ, _sb_neg
	CALL	__cz_sbrk_u
	RET	NC
	LD	A, 12
	JP	__cz_set_err
_sb_neg:
	LD	DE, (_sb_brk)
	PUSH	DE
	ADD	HL, DE
; Underflow check: new_brk must be <= old_brk and >= __bss_end
	JR	NC, _sb_badp
	LD	DE, __bss_end
	PUSH	HL
	OR	A
	SBC	HL, DE
	POP	HL
	JR	C, _sb_badp
	LD	(_sb_brk), HL
	POP	HL
	RET
_sb_badp:
	POP	DE
	LD	A, 12
	JP	__cz_set_err

; Internal: HL=unsigned bytes -> HL=old_brk (CF=0), or CF=1 on OOM
__cz_sbrk_u:
	CALL	_sb_init
	LD	DE, (_sb_brk)
	PUSH	DE
	ADD	HL, DE
	JR	C, _sbu_oom
; Guard limit = SP - 512
	EX	DE, HL
	LD	HL, 0FE00H
	ADD	HL, SP
; Check SP >= 512 and new_brk (DE) <= limit (HL)
	JR	NC, _sbu_oom
	OR	A
	SBC	HL, DE
	JR	C, _sbu_oom
	LD	(_sb_brk), DE
	POP	HL
	OR	A
	RET
_sbu_oom:
	POP	DE
	LD	HL, 0FFFFH
	SCF
	RET

_sb_init:
	PUSH	HL
	LD	HL, (_sb_brk)
	LD	A, H
	OR	L
	JR	NZ, _sbi_ok
	LD	HL, __bss_end
	LD	(_sb_brk), HL
_sbi_ok:
	POP	HL
	RET

	.SECTION	BSS
_sb_brk:
	DS	2
