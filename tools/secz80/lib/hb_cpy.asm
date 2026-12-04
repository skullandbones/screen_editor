; hb_cpy.asm - RomWBW HBIOS Far-RAM block copy (SYSSETCPY + SYSBNKCPY)
	.SECTION	CODE
	.PUBLIC	_hb_bnkcpy
_hb_bnkcpy:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	IY
	LD	D, (IX+12)
	LD	E, (IX+8)
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	B, 0F4H
	PUSH	IX
	RST	08H
	POP	IX
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+10)
	LD	D, (IX+11)
	LD	B, 0F5H
	PUSH	IX
	RST	08H
	POP	IX
	POP	IY
	POP	IX
	RET
