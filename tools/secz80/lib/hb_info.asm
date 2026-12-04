; hb_info.asm - RomWBW HBIOS detection, version, CPU, memory & bank info
	.SECTION	CODE
	.PUBLIC	_hb_present
	.PUBLIC	_hb_ver
	.PUBLIC	_hb_meminfo
	.PUBLIC	_hb_cpuinfo
	.PUBLIC	_hb_curbank
	.PUBLIC	_hb_appbanks
_hb_present:
	PUSH	IX
	PUSH	IY
	LD	B, 0F8H
	LD	C, 000H
	RST	08H
	POP	IY
	POP	IX
	OR	A
	LD	HL, 0
	RET	NZ
	INC	L
	RET
_hb_ver:
	PUSH	IX
	PUSH	IY
	LD	B, 0F1H
	RST	08H
	EX	DE, HL
	POP	IY
	POP	IX
	RET
_hb_meminfo:
	PUSH	IX
	PUSH	IY
	LD	B, 0F8H
	LD	C, 0F1H
	RST	08H
	EX	DE, HL
	POP	IY
	POP	IX
	RET
_hb_cpuinfo:
	PUSH	IX
	PUSH	IY
	LD	B, 0F8H
	LD	C, 0F0H
	RST	08H
	POP	IY
	POP	IX
	RET
_hb_curbank:
	PUSH	IX
	PUSH	IY
	LD	B, 0F3H
	RST	08H
	LD	L, C
	LD	H, 0
	POP	IY
	POP	IX
	RET
_hb_appbanks:
	PUSH	IX
	PUSH	IY
	LD	B, 0F8H
	LD	C, 0F5H
	RST	08H
	POP	IY
	POP	IX
	RET
