; rt_va.asm - Return current vararg base pointer saved at (IX-2)
	.SECTION	CODE
	.PUBLIC	___cz_va_base
___cz_va_base:
	LD	L, (IX-2)
	LD	H, (IX-1)
	RET
