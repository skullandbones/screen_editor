; hb_timer.asm - RomWBW HBIOS 32-bit tick timer (DEHL)
	.SECTION	CODE
	.PUBLIC	_hb_timer
_hb_timer:
	PUSH	IX
	PUSH	IY
	LD	B, 0F8H
	LD	C, 0D0H
	RST	08H
	POP	IY
	POP	IX
	RET
