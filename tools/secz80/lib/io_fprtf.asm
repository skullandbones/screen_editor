; io_fprtf.asm - fprintf(fp, fmt, ...) and vfprintf(fp, fmt, ap)
	.SECTION	CODE
	.PUBLIC	_fprintf
	.PUBLIC	_vfprintf
	.EXTERN	__cz_vfmt
	.EXTERN	__cz_fputc_ix

; int fprintf(FILE *fp, const char *fmt, ...) [FN_VARARG: HL=pbytes]
_fprintf:
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	(_fp_cur), DE
	DEC	HL
	DEC	HL
	DEC	HL
	LD	D, H
	LD	E, L
	LD	A, (HL)
	INC	HL
	LD	H, (HL)
	LD	L, A
	LD	BC, _fp_emit
	JP	__cz_vfmt

; int vfprintf(FILE *fp, const char *fmt, va_list ap)
_vfprintf:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	(_fp_cur), HL
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
	POP	IX
	LD	BC, _fp_emit
	JP	__cz_vfmt

_fp_emit:
	LD	IX, (_fp_cur)
	JP	__cz_fputc_ix

	.SECTION	BSS
_fp_cur:
	DS	2
