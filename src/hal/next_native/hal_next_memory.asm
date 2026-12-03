;==============================================================================
; HAL_NEXT_MEMORY.ASM: Hardware Abstraction Layer - Native Next Memory Driver
;
; Purpose:
;   Implements ZX Spectrum Next MMU memory management via NextRegs 0x50..0x57.
;   Provides 8KB SRAM page banking across 1024 KB / 2048 KB on-board SRAM for
;   Profile 3 (Native ZX Spectrum Next / NextZXOS).
;   Uses MMU Slot 0 ($0000..$1FFF, NextReg 0x50) under DI for conflict-free
;   Far RAM transfers with 8KB page-boundary splitting.
;
; Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture
;==============================================================================

;------------------------------------------------------------------------------
; ZX Spectrum Next Hardware Register Ports & NextRegs
;------------------------------------------------------------------------------
NEXT_PORT_REG_SELECT	EQU	0243BH	; NextReg select port
NEXT_PORT_REG_DATA	EQU	0253BH	; NextReg data read/write port
NEXT_REG_MACHINE_ID	EQU	001H	; NextReg 0x01: Machine ID register
NEXT_REG_MMU_SLOT0	EQU	050H	; NextReg 0x50: MMU Slot 0 ($0000-$1FFF)
NEXT_REG_MMU_SLOT4	EQU	054H	; NextReg 0x54: MMU Slot 4 ($8000-$9FFF)
NEXT_REG_MMU_SLOT5	EQU	055H	; NextReg 0x55: MMU Slot 5 ($A000-$BFFF)

; Far RAM Base 8KB Page allocation (above system reserved 128K pages)
NEXT_FAR_RAM_BASE_PAGE	EQU	020H	; 8KB Page 32 (256 KB offset)

;------------------------------------------------------------------------------
; HAL Memory & Far Banking API Entry Points
;------------------------------------------------------------------------------
HAL_MEM_INIT		EQU	NEXT_MEM_INIT
HAL_MEM_DETECT		EQU	NEXT_MEM_DETECT
HAL_MEM_READ_SLOT	EQU	READ_FAR_SLOT
HAL_MEM_WRITE_SLOT	EQU	WRITE_FAR_SLOT

;------------------------------------------------------------------------------
; NEXT_MEM_DETECT: Probe ZX Spectrum Next hardware presence
;
; Outputs:
;   Zero flag (Z) set if Next hardware detected; NZ set if absent.
;   A = Machine ID byte if Next detected (0x0A) or 0 on generic Next core.
;------------------------------------------------------------------------------
NEXT_MEM_DETECT:
	PUSH BC
	LD BC,NEXT_PORT_REG_SELECT
	LD A,NEXT_REG_MACHINE_ID
	OUT (C),A			; Select NextReg 0x01
	LD BC,NEXT_PORT_REG_DATA
	IN A,(C)			; Read Machine ID
	POP BC
	CP 00AH				; Machine ID 0x0A = ZX Spectrum Next
	RET Z				; Z=1: confirmed ZX Spectrum Next
	OR A
	JR Z,NMD_ABSENT			; 0x00 = No Next hardware
	CP 0FFH
	JR Z,NMD_ABSENT			; 0xFF = Floating bus / No hardware
	XOR A				; Z=1: other valid Next core ID
	RET
NMD_ABSENT:
	LD A,1
	OR A				; Z=0 (NZ): Next hardware absent
	RET

;------------------------------------------------------------------------------
; NEXT_MEM_INIT: Initialize Far RAM MMU pages for Native Next environment
;
; Purpose:
;   Configures Line Table banks according to CFG_LINES_MODE (0=16K, 1=32K)
;   and populates EXT_BANK_TABLE with 10 32KB Far RAM banks (banks 2..11).
;
; Outputs:
;   EXT_BANK_COUNT = 10, LINE_TABLE_BANK = 0, LINE_TABLE_BANK_1 = 0 or 1.
;   Carry = 0 on success.
;------------------------------------------------------------------------------
NEXT_MEM_INIT:
	; Set CPM_USER_BANK to 0xFF (so user bank never collides with 0..11)
	LD A,0FFH
	LD (CPM_USER_BANK),A

	; Configure Line Table banks according to CFG_LINES_MODE (0=16K, 1=32K)
	XOR A
	LD (LINE_TABLE_BANK),A		; Bank 0: lines 0..16383
	LD A,(CFG_LINES_MODE)
	OR A
	JR NZ,NMI_MODE_32K
	LD (LINE_TABLE_BANK_1),A	; 16K mode: LINE_TABLE_BANK_1 = 0
	LD HL,MAX_DOC_LINES_16K
	JR NMI_SET_LIMIT
NMI_MODE_32K:
	LD A,1
	LD (LINE_TABLE_BANK_1),A	; Bank 1: lines 16384..32767
	LD HL,MAX_DOC_LINES_32K
NMI_SET_LIMIT:
	LD (MAX_DOC_LINES_LIMIT),HL

	; Populate EXT_BANK_TABLE with text slot banks 2..11 (10 banks)
	LD HL,EXT_BANK_TABLE
	LD B,10
	LD A,2
NMI_BANK_LOOP:
	LD (HL),A
	INC HL
	INC A
	DJNZ NMI_BANK_LOOP

	LD A,10
	LD (EXT_BANK_COUNT),A
	OR A				; Clear carry (success)
	RET

;------------------------------------------------------------------------------
; NEXT_SYSSETCPY: Setup source/destination banks and length for Next bank copy
;
; Inputs:
;   D = Destination Bank ID, E = Source Bank ID, HL = Byte Count
;------------------------------------------------------------------------------
NEXT_SYSSETCPY:
	PUSH AF
	LD A,D
	LD (NEXT_CPY_DEST_BNK),A
	LD A,E
	LD (NEXT_CPY_SRC_BNK),A
	LD (NEXT_CPY_LEN),HL
	POP AF
	RET

;------------------------------------------------------------------------------
; NEXT_SYSBNKCPY: Copy memory between Local RAM and Next MMU Far RAM (Slot 0)
;
; Purpose:
;   Maps target Far RAM 8KB page into MMU Slot 0 ($0000-$1FFF, NextReg 0x50)
;   under DI, splitting transfers that cross an 8KB page boundary, and restores
;   Slot 0 before returning. Never touches Slot 1 ($2000-$3FFF).
;
; Inputs:
;   HL = Source Address, DE = Destination Address
;------------------------------------------------------------------------------
NEXT_SYSBNKCPY:
	LD BC,(NEXT_CPY_LEN)
	LD A,B
	OR C
	RET Z

	LD A,(NEXT_CPY_SRC_BNK)
	LD B,A
	LD A,(CPM_USER_BANK)
	CP B
	JR Z,NSB_SRC_IS_USER

	; Case 1: Source is Far RAM Bank (B), Destination is Local RAM (DE)
	LD A,B
	CALL NSB_CALC_BASE_PAGE		; A = base 8KB page for bank B
	LD C,A
	LD A,H
	RLCA
	RLCA
	RLCA
	AND 07H				; H >> 5 (0..3)
	ADD A,C
	LD (NEXT_TARGET_FAR_PAGE),A
	LD A,H
	AND 01FH			; Offset within Slot 0 ($0000..$1FFF)
	LD H,A
	XOR A				; Direction = 0 (Far -> Local)
	JR NSB_RUN_CHUNKS

NSB_SRC_IS_USER:
	; Case 2: Source is Local RAM (HL), Destination is Far RAM Bank
	LD A,(NEXT_CPY_DEST_BNK)
	LD B,A
	LD A,(CPM_USER_BANK)
	CP B
	JP Z,NSB_LOCAL_TO_LOCAL

	LD A,B
	CALL NSB_CALC_BASE_PAGE
	LD C,A
	LD A,D
	RLCA
	RLCA
	RLCA
	AND 07H				; D >> 5 (0..3)
	ADD A,C
	LD (NEXT_TARGET_FAR_PAGE),A
	LD A,D
	AND 01FH			; Offset within Slot 0 ($0000..$1FFF)
	LD D,A
	LD A,1				; Direction = 1 (Local -> Far)

NSB_RUN_CHUNKS:
	LD (NEXT_CPY_DIR),A
	DI
	; Save Slot 0 once across all chunks of this transfer
	LD BC,NEXT_PORT_REG_SELECT
	LD A,NEXT_REG_MMU_SLOT0
	OUT (C),A
	INC B
	IN A,(C)
	LD (NEXT_SAVED_SLOT0_PAGE),A

NSB_CHUNK_LOOP:
	; Compute bytes remaining in current 8KB page: 0x2000 - far_offset
	PUSH HL
	PUSH DE
	LD A,(NEXT_CPY_DIR)
	OR A
	JR Z,NSB_FAR_IN_HL
	EX DE,HL			; HL = Far offset ($0000..$1FFF)
NSB_FAR_IN_HL:
	EX DE,HL			; DE = Far offset
	LD HL,02000H
	OR A
	SBC HL,DE			; HL = bytes left in current 8KB page
	LD DE,(NEXT_CPY_LEN)		; DE = total bytes remaining
	; chunk = min(HL, DE)
	OR A
	SBC HL,DE
	JR C,NSB_USE_PAGE_REM
	; rem <= page_rem: copy all rem bytes
	LD B,D
	LD C,E
	LD HL,0
	LD (NEXT_CPY_LEN),HL
	JR NSB_HAVE_CHUNK
NSB_USE_PAGE_REM:
	; page_rem < rem: restore page_rem = HL + DE
	ADD HL,DE
	LD B,H
	LD C,L				; BC = page_rem
	EX DE,HL			; HL = rem, DE = page_rem
	OR A
	SBC HL,DE
	LD (NEXT_CPY_LEN),HL		; rem -= page_rem
NSB_HAVE_CHUNK:
	POP DE
	POP HL

	; Map current target 8KB page into Slot 0 ($0000..$1FFF)
	PUSH BC
	LD BC,NEXT_PORT_REG_SELECT
	LD A,NEXT_REG_MMU_SLOT0
	OUT (C),A
	INC B
	LD A,(NEXT_TARGET_FAR_PAGE)
	OUT (C),A
	POP BC

	; Copy BC bytes
	LDIR

	; Check if more bytes remain (crossed 8KB boundary)
	LD A,(NEXT_CPY_LEN)
	LD B,A
	LD A,(NEXT_CPY_LEN+1)
	OR B
	JR Z,NSB_RESTORE_SLOT0

	; Advance to next 8KB page and wrap Far pointer back to $0000
	LD A,(NEXT_TARGET_FAR_PAGE)
	INC A
	LD (NEXT_TARGET_FAR_PAGE),A
	LD A,(NEXT_CPY_DIR)
	OR A
	JR Z,NSB_WRAP_HL
	LD DE,0
	JR NSB_CHUNK_LOOP
NSB_WRAP_HL:
	LD HL,0
	JR NSB_CHUNK_LOOP

NSB_RESTORE_SLOT0:
	LD BC,NEXT_PORT_REG_SELECT
	LD A,NEXT_REG_MMU_SLOT0
	OUT (C),A
	INC B
	LD A,(NEXT_SAVED_SLOT0_PAGE)
	OUT (C),A
	EI
	RET

NSB_CALC_BASE_PAGE:
	ADD A,A				; * 2
	ADD A,A				; * 4
	ADD A,NEXT_FAR_RAM_BASE_PAGE
	RET

NSB_LOCAL_TO_LOCAL:
	LD BC,(NEXT_CPY_LEN)
	LDIR
	RET

;------------------------------------------------------------------------------
; HAL_MEM_SET_BANK: Map target Far RAM bank into CPU address space
;------------------------------------------------------------------------------
HAL_MEM_SET_BANK:
	PUSH BC
	ADD A,NEXT_FAR_RAM_BASE_PAGE
	PUSH AF
	LD BC,NEXT_PORT_REG_SELECT
	LD A,NEXT_REG_MMU_SLOT4
	OUT (C),A
	LD BC,NEXT_PORT_REG_DATA
	POP AF
	OUT (C),A
	POP BC
	RET

;------------------------------------------------------------------------------
; Far Memory Transfer State Variables
;------------------------------------------------------------------------------
NEXT_CPY_DEST_BNK:	DB	0
NEXT_CPY_SRC_BNK:	DB	0
NEXT_CPY_LEN:		DW	0
NEXT_CPY_DIR:		DB	0
NEXT_SAVED_SLOT0_PAGE:	DB	0
NEXT_TARGET_FAR_PAGE:	DB	0

; End of HAL_NEXT_MEMORY.ASM
