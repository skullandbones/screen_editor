; rt_lbss.asm - Shared 32-bit scratch BSS (LL and LREM strictly contiguous)
	.SECTION	BSS
	.PUBLIC	_CZ_LRET
	.PUBLIC	_CZ_LRET2
	.PUBLIC	_CZ_LL
	.PUBLIC	_CZ_LREM
	.PUBLIC	_CZ_LR
	.PUBLIC	_CZ_LR2
_CZ_LRET:
	DS	2
_CZ_LRET2:
	DS	2
_CZ_LL:
	DS	4
_CZ_LREM:
	DS	4
_CZ_LR:
	DS	4
_CZ_LR2:
	DS	4
