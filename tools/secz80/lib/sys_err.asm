; sys_err.asm - Global errno storage & error return helper for SECZ80
	.SECTION	CODE
	.PUBLIC	__cz_set_err
	.PUBLIC	_G_errno
__cz_set_err:
	LD	L, A
	LD	H, 0
	LD	(_G_errno), HL
	LD	HL, 0FFFFH
	LD	DE, 0FFFFH
	RET
	.SECTION	BSS
_G_errno:
	DS	2
