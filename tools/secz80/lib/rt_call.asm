; rt_call.asm - Indirect function pointer trampoline (JP (HL))
	.SECTION	CODE
	.PUBLIC	__cz_call_hl
__cz_call_hl:
	JP	(HL)
