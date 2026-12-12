; io_fscan.asm - fscanf(fp, fmt, ...) using __cz_vscan and fgetc/ungetc
	.SECTION	CODE
	.PUBLIC	_fscanf
	.EXTERN	__cz_vscan
	.EXTERN	_VS_UGFN
	.EXTERN	__cz_fgetc_ix
	.EXTERN	_ungetc

_fscanf:
	ADD	HL, SP
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	LD	(_fs_fp), DE
	DEC	HL
	DEC	HL
	DEC	HL
	LD	D, H
	LD	E, L
	LD	A, (HL)
	INC	HL
	LD	H, (HL)
	LD	L, A
	PUSH	HL
	LD	HL, _fs_unget
	LD	(_VS_UGFN), HL
	POP	HL
	LD	BC, _fs_getc
	JP	__cz_vscan

_fs_getc:
	PUSH	IX
	LD	IX, (_fs_fp)
	CALL	__cz_fgetc_ix
	POP	IX
	RET

_fs_unget:
	LD	L, A
	LD	H, 0
	PUSH	HL
	LD	HL, (_fs_fp)
	PUSH	HL
	CALL	_ungetc
	POP	DE
	POP	DE
	RET

	.SECTION	BSS
_fs_fp:
	DS	2
