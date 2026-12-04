; hb_peek.asm - RomWBW HBIOS Far-RAM byte peek and poke
	.SECTION	CODE
	.PUBLIC	_hb_peek
	.PUBLIC	_hb_poke
_hb_peek:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	IY
	LD	D, (IX+6)
	LD	L, (IX+4)
	LD	H, (IX+5)
	LD	B, 0FAH
	PUSH	IX
	RST	08H
	POP	IX
	LD	L, E
	LD	H, 0
	POP	IY
	POP	IX
	RET
_hb_poke:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	IY
	LD	D, (IX+8)
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	B, 0FBH
	PUSH	IX
	RST	08H
	POP	IX
	POP	IY
	POP	IX
	RET
