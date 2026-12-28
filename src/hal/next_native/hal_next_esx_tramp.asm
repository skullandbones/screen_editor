;==============================================================================
; HAL_NEXT_ESX_TRAMP.ASM: NextZXOS-Safe RST 08h Trampoline & Bounce Buffers
;
; Purpose:
;   Placed in $8000..$BFFF (MMU Slots 4..5, pages 27..28) so that during every
;   NextZXOS / esxDOS RST 08h call, MMU Slots 0..3 and 6..7 can be switched to
;   the canonical NextZXOS layout:
;     Slot 0..1 ($0000..$3FFF) = 0xFF, 0xFF (48K ROM; safe for DivMMC automap)
;     Slot 2..3 ($4000..$7FFF) = 0x0A, 0x0B (Bank 5 sysvars $5B00..$5FFF + VRAM)
;     Slot 6..7 ($C000..$FFFF) = 0x00, 0x01 (Bank 0; safe for +3DOS Bank 7 swap)
;   All code, stack, and IX buffers used by RST 08h reside strictly inside
;   $8000..$BFFF and never collide with DivMMC, Bank 5 sysvars, or +3DOS.
;
; Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture
;==============================================================================

NEXT_ESX_TRAMP_START:

;------------------------------------------------------------------------------
; NEXT_ESX_CALL: Invoke NextZXOS / esxDOS syscall safely from SE.NEX
;
; Usage:
;   CALL NEXT_ESX_CALL
;   DEFB <esx_hook_code>
;
; Inputs:
;   AF, BC, DE, HL, IX = esxDOS arguments (IX pointers must lie in $8000..$BFFF)
;
; Outputs:
;   AF (incl. Carry), BC, DE, HL = exact esxDOS return values; IX, IY preserved.
;   Returns with DI and SE.NEX MMU slots + LOCAL_STACK fully restored.
;------------------------------------------------------------------------------
NEXT_ESX_CALL:
	DI
	LD (NEXT_ESX_HL),HL
	PUSH AF
	POP HL
	LD (NEXT_ESX_AF),HL
	LD (NEXT_ESX_BC),BC
	LD (NEXT_ESX_DE),DE
	LD (NEXT_ESX_IY),IY

	; Read inline hook byte from caller return address (Slot 6 still mapped)
	POP HL
	LD A,(HL)
	LD (NEXT_ESX_HOOK),A
	INC HL
	PUSH HL

	IFNDEF NEXT_DOT_COMMAND
	; Switch to $8000..$BFFF trampoline stack before unmapping Slot 6/7
	LD (NEXT_ESX_SAVED_SP),SP
	LD SP,NEXT_ESX_STACK_TOP

	; Ensure Layer 2 writes are disabled (NextZXOS API requirement)
	LD BC,0123BH
	XOR A
	OUT (C),A

	; Save MMU0..MMU3 (0x50..0x53) and MMU6..MMU7 (0x56..0x57)
	LD HL,NEXT_ESX_SAVED_MMU
	LD BC,0243BH
	LD D,050H
	CALL NEXT_ESX_READ_REG
	INC D
	CALL NEXT_ESX_READ_REG
	INC D
	CALL NEXT_ESX_READ_REG
	INC D
	CALL NEXT_ESX_READ_REG
	LD D,056H
	CALL NEXT_ESX_READ_REG
	INC D
	CALL NEXT_ESX_READ_REG

	; Map NextZXOS slots: ROM3 ($0000..$3FFF), Bank 5 ($4000..$7FFF),
	; Bank 0 ($C000..$FFFF) so DivMMC and +3DOS run without conflict
	LD D,050H
	LD E,0FFH
	CALL NEXT_ESX_WRITE_REG
	LD D,051H
	CALL NEXT_ESX_WRITE_REG
	LD D,052H
	LD E,00AH
	CALL NEXT_ESX_WRITE_REG
	LD D,053H
	LD E,00BH
	CALL NEXT_ESX_WRITE_REG
	LD D,056H
	LD E,000H
	CALL NEXT_ESX_WRITE_REG
	LD D,057H
	LD E,001H
	CALL NEXT_ESX_WRITE_REG
	ENDIF

	; Restore caller registers and ensure IY = $5C3A (ERR_NR)
	LD IY,05C3AH
	LD HL,(NEXT_ESX_AF)
	PUSH HL
	POP AF
	LD BC,(NEXT_ESX_BC)
	LD DE,(NEXT_ESX_DE)
	LD HL,(NEXT_ESX_HL)

	; Invoke NextZXOS / esxDOS syscall
	RST 008H
NEXT_ESX_HOOK:
	DEFB 000H

	; Immediately disable interrupts before restoring SE.NEX MMU pages
	DI

	; Capture return registers (preserving Carry/Zero flags in AF)
	LD (NEXT_ESX_HL),HL
	PUSH AF
	POP HL
	LD (NEXT_ESX_AF),HL
	LD (NEXT_ESX_BC),BC
	LD (NEXT_ESX_DE),DE
	LD (NEXT_ESX_IY),IY

	IFNDEF NEXT_DOT_COMMAND
	; Restore saved MMU0..MMU3 and MMU6..MMU7
	LD HL,NEXT_ESX_SAVED_MMU
	LD BC,0243BH
	LD D,050H
	CALL NEXT_ESX_RESTORE_REG
	INC D
	CALL NEXT_ESX_RESTORE_REG
	INC D
	CALL NEXT_ESX_RESTORE_REG
	INC D
	CALL NEXT_ESX_RESTORE_REG
	LD D,056H
	CALL NEXT_ESX_RESTORE_REG
	INC D
	CALL NEXT_ESX_RESTORE_REG

	; Restore caller stack in Slot 6
	LD SP,(NEXT_ESX_SAVED_SP)
	ENDIF

	; Restore return registers and return past inline hook byte
	LD HL,(NEXT_ESX_AF)
	PUSH HL
	POP AF
	LD BC,(NEXT_ESX_BC)
	LD DE,(NEXT_ESX_DE)
	LD HL,(NEXT_ESX_HL)
	LD IY,(NEXT_ESX_IY)
	RET

NEXT_ESX_READ_REG:
	OUT (C),D
	INC B
	IN A,(C)
	DEC B
	LD (HL),A
	INC HL
	RET

NEXT_ESX_WRITE_REG:
	OUT (C),D
	INC B
	OUT (C),E
	DEC B
	RET

NEXT_ESX_RESTORE_REG:
	OUT (C),D
	INC B
	LD A,(HL)
	INC HL
	OUT (C),A
	DEC B
	RET

; Trampoline register save area & 128-byte private stack (all in $8000..$BFFF)
NEXT_ESX_AF:		DW	0
NEXT_ESX_BC:		DW	0
NEXT_ESX_DE:		DW	0
NEXT_ESX_HL:		DW	0
NEXT_ESX_IY:		DW	0
NEXT_ESX_SAVED_SP:	DW	0
NEXT_ESX_SAVED_MMU:	DS	6

NEXT_ESX_STACK_BASE:	DS	64
NEXT_ESX_STACK_TOP:

; Dedicated $8000..$BFFF I/O bounce buffers for NextZXOS RST 08h calls
NEXT_ESX_DMA_BUF:	DS	128	; 128B sector bounce buffer
NEXT_ESX_PATH_BUF:	DS	64	; Null-terminated path / F_GETCWD buf
NEXT_ESX_DIR_BUF:	DS	32	; Short-name F_READDIR buf (<=22B)
NEXT_ESX_STAT_BUF	EQU	NEXT_ESX_DIR_BUF ; 11-byte F_FSTAT buffer
NEXT_DOT_PATH:		DB	".",0	; Current directory spec
NEXT_ROOT_PATH:		DB	"/",0	; Root directory spec

NEXT_ESX_TRAMP_END:

; End of HAL_NEXT_ESX_TRAMP.ASM
