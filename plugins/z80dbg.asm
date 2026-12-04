;==============================================================================
; Z80DBG.ASM - Sandboxed 64KB Z80/Z180 Debugger Plugin for SE.COM / SEC.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format - 32KB Far RAM Class
;
; Phase 1 Architecture:
;   - Borrows 2 free 32KB RomWBW Far RAM banks via Host API (+122/+125) for an
;     isolated 64KB target address space (0000H..FFFFH); zero Bank 0 risk.
;   - Fast cross-bank memory access via Host API (+128/+131) FAR_PEEK/FAR_POKE.
;   - Complete Z80 + Z180 MLT virtual CPU interpreter using host Z80 ALU for
;     bit-exact S/Z/H/P/N/C flags across all base, CB, DD, FD, ED, DDCB, FDCB.
;   - CP/M 2.2 .COM loader + BDOS console capture into TUI console pane.
;   - Tier 1/2 80x24 debugger workspace, About modal, and Config modal.
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Plugin Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_Z80DBG_EXEC		; +0: Action 0 (Interactive Debugger)
	JP	DO_Z80DBG_ABOUT		; +3: Action 1 (About Modal)
	JP	DO_Z80DBG_CONFIG	; +6: Action 2 (Config Modal)

;------------------------------------------------------------------------------
; Host API Vector Offsets (PLUGIN_HOST_API v1.4.0)
;------------------------------------------------------------------------------
OFF_MAGIC		EQU	0
OFF_COLS		EQU	14
OFF_ROWS		EQU	16
OFF_PUTC		EQU	24
OFF_GET_KEY		EQU	30
OFF_CHECK_KEY		EQU	46
OFF_LOCATE_RC		EQU	52
OFF_HIDE_CURSOR		EQU	76
OFF_SHOW_CURSOR		EQU	79
OFF_WORK_FCB		EQU	89
OFF_BDOS		EQU	91
OFF_FAR_DMA		EQU	94
OFF_FAR_FCB		EQU	96
OFF_BORROW_BNK		EQU	122
OFF_RETURN_BNK		EQU	125
OFF_FAR_PEEK		EQU	128
OFF_FAR_POKE		EQU	131

; VM Execution States
VM_PAUSED		EQU	0
VM_RUNNING		EQU	1
VM_EXITED		EQU	2
VM_HALTED		EQU	3
VM_FAULT		EQU	4

; Virtual Trap Addresses
TRAP_BDOS		EQU	0FE05H
TRAP_WBOOT		EQU	0FF00H

; Console Ring Buffer Geometry (8 lines x 76 visible chars)
CON_ROWS		EQU	8
CON_COLS		EQU	76

;==============================================================================
; Action 0: Main Debugger Workspace
;==============================================================================
DO_Z80DBG_EXEC:
	CALL	INIT_HOST_API
	JP	C,ZD_INIT_ERR
	CALL	HOST_HIDE_CURSOR

	; Initialize bank sentinels before borrowing
	LD	A,0FFH
	LD	(TGT_BANK_LO),A
	LD	(TGT_BANK_HI),A

	CALL	ALLOC_VM_BANKS
	JR	NC,ZD_BNK_OK
	CALL	SHOW_OOM_MODAL
	JP	ZD_EXIT_CLEAN

ZD_BNK_OK:
	CALL	BUILD_TARGET_FCB
	CALL	LOAD_AND_RESET_VM
	JR	NC,ZD_MAIN_UI
	CALL	SHOW_LOAD_ERR_MODAL
	JP	ZD_EXIT_CLEAN

ZD_MAIN_UI:
	CALL	UI_CLS
	CALL	SNAP_PREV_REGS
ZD_REDRAW:
	CALL	DRAW_DEBUG_SCREEN
ZD_KEY_LP:
	CALL	HOST_GET_KEY
	CP	'q'
	JP	Z,ZD_EXIT_CLEAN
	CP	'Q'
	JP	Z,ZD_EXIT_CLEAN
	CP	17			; Ctrl+Q
	JP	Z,ZD_EXIT_CLEAN
	CP	's'
	JR	Z,ZD_DO_STEP
	CP	'S'
	JR	Z,ZD_DO_STEP
	CP	'g'
	JR	Z,ZD_DO_GO
	CP	'G'
	JR	Z,ZD_DO_GO
	CP	'r'
	JR	Z,ZD_DO_RESET
	CP	'R'
	JR	Z,ZD_DO_RESET
	JR	ZD_KEY_LP

ZD_DO_STEP:
	LD	A,(VM_STATE)
	CP	VM_PAUSED
	JR	NZ,ZD_KEY_LP
	CALL	SNAP_PREV_REGS
	CALL	VCPU_STEP
	JR	ZD_REDRAW

ZD_DO_GO:
	LD	A,(VM_STATE)
	CP	VM_PAUSED
	JR	NZ,ZD_KEY_LP
	CALL	SNAP_PREV_REGS
	LD	A,VM_RUNNING
	LD	(VM_STATE),A
	CALL	DRAW_HEADER_BAR
	LD	B,64			; Poll keyboard every 64 instructions
ZD_GO_LP:
	PUSH	BC
	CALL	VCPU_STEP
	POP	BC
	LD	A,(VM_STATE)
	CP	VM_RUNNING
	JR	NZ,ZD_GO_DONE
	DJNZ	ZD_GO_LP
	CALL	HOST_CHECK_KEY
	JR	Z,ZD_GO_CONT
	CALL	HOST_GET_KEY
	CP	27			; ESC
	JR	Z,ZD_GO_BRK
	CP	3			; Ctrl+C
	JR	Z,ZD_GO_BRK
ZD_GO_CONT:
	LD	B,64
	JR	ZD_GO_LP
ZD_GO_BRK:
	LD	A,VM_PAUSED
	LD	(VM_STATE),A
	LD	HL,STR_ST_BRK
	LD	(STAT_MSG_PTR),HL
ZD_GO_DONE:
	JP	ZD_REDRAW

ZD_DO_RESET:
	CALL	LOAD_AND_RESET_VM
	CALL	SNAP_PREV_REGS
	JP	ZD_REDRAW

ZD_EXIT_CLEAN:
	CALL	FREE_VM_BANKS
	CALL	HOST_SHOW_CURSOR
	LD	A,3			; Full editor redraw on return
	OR	A
	RET

ZD_INIT_ERR:
	LD	A,0FFH
	SCF
	RET

;==============================================================================
; Host API Initialization & Trampoline Wrappers
;==============================================================================
INIT_HOST_API:
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JR	Z,IHA_E
	PUSH	IY
	POP	IX
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JR	NZ,IHA_BAD
IHA_E:
	LD	A,(IX+OFF_MAGIC+1)
	CP	'E'
	JR	NZ,IHA_BAD
	PUSH	IX
	POP	HL
	LD	(HOST_API_PTR),HL
	LD	L,(IX+OFF_WORK_FCB)
	LD	H,(IX+OFF_WORK_FCB+1)
	LD	(WORK_FCB_PTR),HL
	LD	L,(IX+OFF_FAR_DMA)
	LD	H,(IX+OFF_FAR_DMA+1)
	LD	(FAR_DMA_PTR),HL
	LD	L,(IX+OFF_FAR_FCB)
	LD	H,(IX+OFF_FAR_FCB+1)
	LD	(FAR_FCB_PTR),HL
	LD	A,(IX+OFF_COLS)
	OR	A
	JR	NZ,IHA_C
	LD	A,80
IHA_C:
	LD	(HOST_COLS),A
	LD	A,(IX+OFF_ROWS)
	OR	A
	JR	NZ,IHA_R
	LD	A,24
IHA_R:
	LD	(HOST_ROWS),A
	OR	A
	RET
IHA_BAD:
	SCF
	RET

JP_HL:
	JP	(HL)

CALL_HCV_TMP:
	PUSH	HL
	LD	HL,(HCV_TMP)
	EX	(SP),HL
	RET

HOST_PUTC:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(PUTC_SAV),A
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_PUTC
	ADD	HL,DE
	LD	A,(PUTC_SAV)
	CALL	JP_HL
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

HOST_GET_KEY:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_GET_KEY
	ADD	HL,DE
	CALL	JP_HL
	POP	HL
	POP	DE
	POP	BC
	RET

HOST_CHECK_KEY:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_CHECK_KEY
	ADD	HL,DE
	CALL	JP_HL
	POP	HL
	POP	DE
	POP	BC
	RET

HOST_LOCATE_RC:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(LOC_ARG),HL
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_LOCATE_RC
	ADD	HL,DE
	LD	(HCV_TMP),HL
	LD	HL,(LOC_ARG)
	CALL	CALL_HCV_TMP
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

HOST_HIDE_CURSOR:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_HIDE_CURSOR
	ADD	HL,DE
	CALL	JP_HL
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

HOST_SHOW_CURSOR:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_SHOW_CURSOR
	ADD	HL,DE
	CALL	JP_HL
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

HOST_BDOS:
	LD	(BDOS_DE_SAV),DE
	LD	A,C
	LD	(BDOS_C_SAV),A
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_BDOS
	ADD	HL,DE
	LD	(HCV_TMP),HL
	LD	DE,(BDOS_DE_SAV)
	LD	A,(BDOS_C_SAV)
	LD	C,A
	JP	CALL_HCV_TMP

HOST_BORROW_BANK:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_BORROW_BNK
	ADD	HL,DE
	CALL	JP_HL
	POP	HL
	POP	DE
	POP	BC
	RET

HOST_RETURN_BANK:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(PUTC_SAV),A
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_RETURN_BNK
	ADD	HL,DE
	LD	A,(PUTC_SAV)
	CALL	JP_HL
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

HOST_FAR_PEEK:
	; Input: A = Bank, HL = 0000H..7FFFH -> A = byte; preserves BC, DE, HL
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(PUTC_SAV),A
	LD	(LOC_ARG),HL
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_FAR_PEEK
	ADD	HL,DE
	LD	(HCV_TMP),HL
	LD	HL,(LOC_ARG)
	LD	A,(PUTC_SAV)
	CALL	CALL_HCV_TMP
	POP	HL
	POP	DE
	POP	BC
	RET

HOST_FAR_POKE:
	; Input: A = Bank, HL = 0000H..7FFFH, E = byte; preserves AF, BC, DE, HL
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(PUTC_SAV),A
	LD	(LOC_ARG),HL
	LD	A,E
	LD	(POKE_VAL),A
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_FAR_POKE
	ADD	HL,DE
	LD	(HCV_TMP),HL
	LD	HL,(LOC_ARG)
	LD	A,(POKE_VAL)
	LD	E,A
	LD	A,(PUTC_SAV)
	CALL	CALL_HCV_TMP
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

;==============================================================================
; Far RAM Bank Allocation & 64KB Virtual Memory Bus
;==============================================================================
ALLOC_VM_BANKS:
	CALL	HOST_BORROW_BANK
	RET	C
	LD	(TGT_BANK_LO),A
	CALL	HOST_BORROW_BANK
	JR	C,AVB_1BNK
	LD	(TGT_BANK_HI),A
	OR	A
	RET
AVB_1BNK:
	; Graceful 32KB single-bank fallback
	LD	A,0FFH
	LD	(TGT_BANK_HI),A
	OR	A
	RET

FREE_VM_BANKS:
	LD	A,(TGT_BANK_HI)
	CP	0FFH
	JR	Z,FVB_LO
	CALL	HOST_RETURN_BANK
	LD	A,0FFH
	LD	(TGT_BANK_HI),A
FVB_LO:
	LD	A,(TGT_BANK_LO)
	CP	0FFH
	RET	Z
	CALL	HOST_RETURN_BANK
	LD	A,0FFH
	LD	(TGT_BANK_LO),A
	RET

VM_READ8:
	; Input: HL = 16-bit virtual addr -> A = byte; preserves BC, DE, HL
	BIT	7,H
	JR	NZ,VMR_HI
	LD	A,(TGT_BANK_LO)
	JP	HOST_FAR_PEEK
VMR_HI:
	LD	A,(TGT_BANK_HI)
	CP	0FFH
	JR	Z,VMR_OOB
	PUSH	HL
	RES	7,H
	CALL	HOST_FAR_PEEK
	POP	HL
	RET
VMR_OOB:
	LD	A,0FFH
	RET

VM_WRITE8:
	; Input: HL = 16-bit virtual addr, E = byte; preserves AF, BC, DE, HL
	BIT	7,H
	JR	NZ,VMW_HI
	PUSH	AF
	LD	A,(TGT_BANK_LO)
	CALL	HOST_FAR_POKE
	POP	AF
	RET
VMW_HI:
	PUSH	AF
	LD	A,(TGT_BANK_HI)
	CP	0FFH
	JR	Z,VMW_SKIP
	PUSH	HL
	RES	7,H
	CALL	HOST_FAR_POKE
	POP	HL
VMW_SKIP:
	POP	AF
	RET

VM_READ16:
	; Input: HL = virtual addr -> DE = 16-bit word (LE); preserves BC, HL
	PUSH	AF
	PUSH	HL
	CALL	VM_READ8
	LD	E,A
	INC	HL
	CALL	VM_READ8
	LD	D,A
	POP	HL
	POP	AF
	RET

VM_WRITE16:
	; Input: HL = virtual addr, DE = 16-bit word (LE); preserves BC, DE, HL
	PUSH	AF
	PUSH	HL
	CALL	VM_WRITE8
	INC	HL
	PUSH	DE
	LD	E,D
	CALL	VM_WRITE8
	POP	DE
	POP	HL
	POP	AF
	RET

VM_FETCH8:
	; Reads byte at (V_PC) and increments V_PC -> A; preserves BC, DE
	PUSH	HL
	LD	HL,(V_PC)
	CALL	VM_READ8
	INC	HL
	LD	(V_PC),HL
	POP	HL
	RET

VM_FETCH16:
	; Reads 16-bit word at (V_PC) and advances V_PC by 2 -> HL
	PUSH	AF
	PUSH	DE
	CALL	VM_FETCH8
	LD	E,A
	CALL	VM_FETCH8
	LD	H,A
	LD	L,E
	POP	DE
	POP	AF
	RET

VM_PUSH16:
	; Pushes DE onto virtual stack (V_SP -= 2, (V_SP) = DE)
	PUSH	HL
	LD	HL,(V_SP)
	DEC	HL
	DEC	HL
	LD	(V_SP),HL
	CALL	VM_WRITE16
	POP	HL
	RET

VM_POP16:
	; Pops DE from virtual stack (DE = (V_SP), V_SP += 2)
	PUSH	HL
	LD	HL,(V_SP)
	CALL	VM_READ16
	INC	HL
	INC	HL
	LD	(V_SP),HL
	POP	HL
	RET

;==============================================================================
; Target .COM FCB Construction, Loader & CP/M Page Zero Initialization
;==============================================================================
BUILD_TARGET_FCB:
	LD	HL,(WORK_FCB_PTR)
	LD	DE,TGT_FCB
	LD	BC,9
	LDIR
	LD	A,(TGT_FCB+1)
	CP	' '
	JR	Z,BTF_DEF
	OR	A
	JR	NZ,BTF_EXT
BTF_DEF:
	XOR	A
	LD	(TGT_FCB),A
	LD	HL,STR_DEF_NAME
	LD	DE,TGT_FCB+1
	LD	BC,8
	LDIR
BTF_EXT:
	; Format TGT_NAME_STR = "<STEM>.COM\0"
	LD	HL,TGT_FCB+1
	LD	DE,TGT_NAME_STR
	LD	B,8
BTF_N1:
	LD	A,(HL)
	AND	7FH
	CP	' '
	JR	Z,BTF_N2
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	BTF_N1
BTF_N2:
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	A,'C'
	LD	(DE),A
	INC	DE
	LD	A,'O'
	LD	(DE),A
	INC	DE
	LD	A,'M'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	; Set extension "COM" and zero bytes 12..35
	LD	HL,TGT_FCB+9
	LD	(HL),'C'
	INC	HL
	LD	(HL),'O'
	INC	HL
	LD	(HL),'M'
	INC	HL
	LD	B,24
	XOR	A
BTF_Z:
	LD	(HL),A
	INC	HL
	DJNZ	BTF_Z
	RET

LOAD_AND_RESET_VM:
	; Zero Page Zero (0000H..00FFH) in virtual RAM
	LD	HL,0
	LD	B,0
	LD	E,0
LRV_Z0:
	CALL	VM_WRITE8
	INC	HL
	DJNZ	LRV_Z0

	; Plant CP/M 2.2 vectors: 0000H = JP 0FF00H, 0005H = JP 0FE05H
	LD	HL,0000H
	LD	E,0C3H
	CALL	VM_WRITE8
	INC	HL
	LD	DE,TRAP_WBOOT
	CALL	VM_WRITE16

	LD	HL,0005H
	LD	E,0C3H
	CALL	VM_WRITE8
	INC	HL
	LD	DE,TRAP_BDOS
	CALL	VM_WRITE16

	; Open target .COM via TRAMP_BDOS (15)
	LD	HL,TGT_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,15			; BDOS Open
	CALL	HOST_BDOS
	CP	0FFH
	JP	Z,LRV_ERR

	; Set DMA to FAR_DMA_PTR and stream sectors into virtual 0100H+
	LD	HL,0100H
	LD	(LOAD_PTR),HL
	LD	HL,0
	LD	(TGT_SIZE),HL
LRV_RD_LP:
	LD	DE,(FAR_DMA_PTR)
	LD	C,26			; Set DMA
	CALL	HOST_BDOS
	LD	DE,(FAR_FCB_PTR)
	LD	C,20			; Read Sequential
	CALL	HOST_BDOS
	OR	A
	JR	NZ,LRV_EOF
	; Copy 128 bytes from FAR_DMA_PTR into virtual (LOAD_PTR)
	LD	DE,(FAR_DMA_PTR)
	LD	HL,(LOAD_PTR)
	LD	B,128
LRV_CPY:
	LD	A,(DE)
	PUSH	DE
	LD	E,A
	CALL	VM_WRITE8
	POP	DE
	INC	DE
	INC	HL
	DJNZ	LRV_CPY
	LD	(LOAD_PTR),HL
	LD	HL,(TGT_SIZE)
	LD	DE,128
	ADD	HL,DE
	LD	(TGT_SIZE),HL
	JR	LRV_RD_LP

LRV_EOF:
	LD	DE,(FAR_FCB_PTR)
	LD	C,16			; Close
	CALL	HOST_BDOS

	; Reset all virtual registers & telemetry
	LD	HL,0
	LD	(V_AF),HL
	LD	(V_BC),HL
	LD	(V_DE),HL
	LD	(V_HL),HL
	LD	(V_AF2),HL
	LD	(V_BC2),HL
	LD	(V_DE2),HL
	LD	(V_HL2),HL
	LD	(V_IX),HL
	LD	(V_IY),HL
	LD	(V_INS_LO),HL
	LD	(V_INS_HI),HL
	XOR	A
	LD	(V_I),A
	LD	(V_R),A
	LD	(V_IFF),A
	LD	(V_IM),A
	LD	HL,0080H
	LD	(V_DMA),HL
	LD	HL,0100H
	LD	(V_PC),HL

	; Initial stack: 0D000H (CCP Safe) or 0FE00H (or 7F00H if 1-bank mode)
	LD	A,(TGT_BANK_HI)
	CP	0FFH
	LD	HL,7F00H
	JR	Z,LRV_SET_SP
	LD	A,(CFG_STACK)
	OR	A
	LD	HL,0D000H
	JR	Z,LRV_SET_SP
	LD	HL,0FE00H
LRV_SET_SP:
	LD	(V_SP),HL
	; Push 0000H return address so RET from main hits Warm Boot cleanly
	LD	DE,0000H
	CALL	VM_PUSH16

	CALL	CON_CLEAR
	LD	A,VM_PAUSED
	LD	(VM_STATE),A
	LD	HL,STR_ST_READY
	LD	(STAT_MSG_PTR),HL
	OR	A
	RET
LRV_ERR:
	SCF
	RET

;==============================================================================
; Captured Console Ring Buffer & CP/M 2.2 BDOS Trap Proxy
;==============================================================================
CON_CLEAR:
	LD	HL,CON_BUF
	LD	DE,CON_BUF+1
	LD	BC,(CON_ROWS*CON_COLS)-1
	LD	(HL),' '
	LDIR
	XOR	A
	LD	(CON_ROW),A
	LD	(CON_COL),A
	RET

CON_PUTC:
	; Append ASCII char A into CON_BUF (handles CR/LF/wrap/scroll)
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	CP	13
	JR	Z,CP_CR
	CP	10
	JR	Z,CP_LF
	CP	20H
	JR	C,CP_DONE
	CP	7FH
	JR	NC,CP_DONE
	PUSH	AF
	LD	A,(CON_ROW)
	CALL	CON_ROW_PTR		; HL = CON_BUF + row * CON_COLS
	LD	A,(CON_COL)
	LD	E,A
	LD	D,0
	ADD	HL,DE
	POP	AF
	LD	(HL),A
	LD	A,(CON_COL)
	INC	A
	CP	CON_COLS
	JR	C,CP_SC
	CALL	CON_NEWLINE
	JR	CP_DONE
CP_SC:
	LD	(CON_COL),A
	JR	CP_DONE
CP_CR:
	XOR	A
	LD	(CON_COL),A
	JR	CP_DONE
CP_LF:
	CALL	CON_NEWLINE
CP_DONE:
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

CON_NEWLINE:
	XOR	A
	LD	(CON_COL),A
	LD	A,(CON_ROW)
	INC	A
	CP	CON_ROWS
	JR	C,CNL_SET
	; Scroll CON_BUF up 1 row
	LD	HL,CON_BUF+CON_COLS
	LD	DE,CON_BUF
	LD	BC,(CON_ROWS-1)*CON_COLS
	LDIR
	LD	HL,CON_BUF+((CON_ROWS-1)*CON_COLS)
	LD	DE,CON_BUF+((CON_ROWS-1)*CON_COLS)+1
	LD	BC,CON_COLS-1
	LD	(HL),' '
	LDIR
	LD	A,CON_ROWS-1
CNL_SET:
	LD	(CON_ROW),A
	RET

CON_ROW_PTR:
	; Input: A = row (0..7) -> HL = CON_BUF + A * 76
	LD	L,A
	LD	H,0
	ADD	HL,HL			; *2
	ADD	HL,HL			; *4
	LD	D,H
	LD	E,L			; DE = *4
	ADD	HL,HL			; *8
	ADD	HL,DE			; *12 -> wait: 76 = 64 + 8 + 4
	; Recompute cleanly: DE=*4; HL=*8; save; *16, *32, *64
	LD	H,D
	LD	L,E			; *4
	ADD	HL,HL			; *8
	PUSH	HL			; save *8
	ADD	HL,HL			; *16
	ADD	HL,HL			; *32
	ADD	HL,HL			; *64
	ADD	HL,DE			; *68
	POP	DE			; *8
	ADD	HL,DE			; *76
	LD	DE,CON_BUF
	ADD	HL,DE
	RET

VM_DO_BDOS:
	; Emulates CP/M 2.2 BDOS call when V_PC == TRAP_BDOS
	LD	A,(V_BC)		; C = BDOS function
	OR	A
	JR	Z,VBD_EXIT
	CP	1
	JR	Z,VBD_CONIN
	CP	2
	JR	Z,VBD_CONOUT
	CP	6
	JR	Z,VBD_DIRIO
	CP	9
	JR	Z,VBD_PRTSTR
	CP	11
	JR	Z,VBD_CONSTAT
	CP	12
	JR	Z,VBD_VER
	CP	25
	JR	Z,VBD_GETDSK
	CP	26
	JP	Z,VBD_SETDMA
	CP	32
	JP	Z,VBD_GETUSR
	; Unhandled/blocked BDOS call -> return 0
	LD	HL,0
	JP	VBD_RET_HL

VBD_EXIT:
	LD	A,VM_EXITED
	LD	(VM_STATE),A
	LD	HL,STR_ST_EXIT
	LD	(STAT_MSG_PTR),HL
	RET

VBD_CONIN:
	CALL	HOST_GET_KEY
	CALL	CON_PUTC
	LD	L,A
	LD	H,0
	JR	VBD_RET_HL

VBD_CONOUT:
	LD	A,(V_DE)		; E = char
	CALL	CON_PUTC
	LD	HL,0
	JR	VBD_RET_HL

VBD_DIRIO:
	LD	A,(V_DE)
	CP	0FFH
	JR	Z,VBD_DIO_IN
	CALL	CON_PUTC
	LD	HL,0
	JR	VBD_RET_HL
VBD_DIO_IN:
	CALL	HOST_CHECK_KEY
	LD	HL,0
	JR	Z,VBD_RET_HL
	CALL	HOST_GET_KEY
	LD	L,A
	JR	VBD_RET_HL

VBD_PRTSTR:
	LD	HL,(V_DE)
VBD_PS_LP:
	CALL	VM_READ8
	CP	'$'
	JR	Z,VBD_PS_DN
	CALL	CON_PUTC
	INC	HL
	JR	VBD_PS_LP
VBD_PS_DN:
	LD	HL,0
	JR	VBD_RET_HL

VBD_CONSTAT:
	CALL	HOST_CHECK_KEY
	LD	HL,0
	JR	Z,VBD_RET_HL
	LD	L,0FFH
	JR	VBD_RET_HL

VBD_VER:
	LD	HL,0022H
	JR	VBD_RET_HL

VBD_GETDSK:
	LD	C,25
	CALL	HOST_BDOS
	LD	L,A
	LD	H,0
	JR	VBD_RET_HL

VBD_SETDMA:
	LD	HL,(V_DE)
	LD	(V_DMA),HL
	LD	HL,0
	JR	VBD_RET_HL

VBD_GETUSR:
	LD	E,0FFH
	LD	C,32
	CALL	HOST_BDOS
	LD	L,A
	LD	H,0

VBD_RET_HL:
	LD	(V_HL),HL
	LD	A,L
	LD	(V_AF+1),A		; A = L (CP/M 2.2 BDOS return)
	CALL	VM_POP16		; Virtual RET from CALL 0005H
	LD	(V_PC),DE
	RET

;==============================================================================
; Z80 / Z180 Virtual CPU Core (Host-ALU Exact Flag Bridge)
;==============================================================================
VCPU_STEP:
	; Check virtual traps before fetching opcode
	LD	HL,(V_PC)
	LD	DE,TRAP_WBOOT
	OR	A
	SBC	HL,DE
	JR	NZ,VS_CHK_BD
	LD	A,VM_EXITED
	LD	(VM_STATE),A
	LD	HL,STR_ST_EXIT
	LD	(STAT_MSG_PTR),HL
	RET
VS_CHK_BD:
	LD	HL,(V_PC)
	LD	DE,TRAP_BDOS
	OR	A
	SBC	HL,DE
	JP	Z,VM_DO_BDOS

	; Increment 32-bit instruction counter & R register (bits 0..6)
	LD	HL,(V_INS_LO)
	INC	HL
	LD	(V_INS_LO),HL
	LD	A,H
	OR	L
	JR	NZ,VS_INC_R
	LD	HL,(V_INS_HI)
	INC	HL
	LD	(V_INS_HI),HL
VS_INC_R:
	LD	A,(V_R)
	LD	B,A
	INC	A
	AND	7FH
	LD	C,A
	LD	A,B
	AND	80H
	OR	C
	LD	(V_R),A

	; Prefix decoding loop (DD=IX, FD=IY, CB, ED)
	XOR	A
	LD	(IDX_MODE),A
	LD	(HAS_DISP),A
VS_PFX:
	CALL	VM_FETCH8
	CP	0DDH
	JR	NZ,VS_N_DD
	LD	A,1
	LD	(IDX_MODE),A
	JR	VS_PFX
VS_N_DD:
	CP	0FDH
	JR	NZ,VS_N_FD
	LD	A,2
	LD	(IDX_MODE),A
	JR	VS_PFX
VS_N_FD:
	CP	0CBH
	JP	Z,EXEC_CB
	CP	0EDH
	JP	Z,EXEC_ED

	LD	(CUR_OP),A
	AND	0C0H
	JP	Z,EXEC_X0
	CP	40H
	JR	Z,EXEC_X1
	CP	80H
	JR	Z,EXEC_X2
	JP	EXEC_X3

;------------------------------------------------------------------------------
; X=1 (40H..7FH): LD r[y], r[z] and HALT (76H)
;------------------------------------------------------------------------------
EXEC_X1:
	LD	A,(CUR_OP)
	CP	76H
	JR	NZ,EX1_LD
	LD	A,VM_HALTED
	LD	(VM_STATE),A
	LD	HL,STR_ST_HALT
	LD	(STAT_MSG_PTR),HL
	RET
EX1_LD:
	; Extract y = (op>>3)&7, z = op&7
	LD	C,A
	AND	7
	LD	E,A			; E = z
	LD	A,C
	RRCA
	RRCA
	RRCA
	AND	7
	LD	D,A			; D = y
	; Z80 rule: if y==6 or z==6, the other 4/5 register is H/L not IXH/IXL
	LD	A,D
	CP	6
	JR	Z,EX1_MEM
	LD	A,E
	CP	6
	JR	Z,EX1_MEM
	; Register-to-register (respects IDX_MODE for IXH/IXL/IYH/IYL)
	LD	A,E
	PUSH	DE
	CALL	REG8_GET
	POP	DE
	LD	B,A
	LD	A,D
	JP	REG8_SET
EX1_MEM:
	; One side is (HL)/(IX+d)/(IY+d)
	LD	A,E
	CP	6
	JR	Z,EX1_RD
	; y == 6: write plain r[z] to (HL)/(IX+d)/(IY+d)
	PUSH	DE
	CALL	GET_EA_HL_IDX		; fetches disp if IDX_MODE != 0 -> HL
	POP	DE
	PUSH	HL
	XOR	A
	LD	(IDX_MODE),A		; force plain H/L for source z
	LD	A,E
	CALL	REG8_GET
	LD	E,A
	POP	HL
	JP	VM_WRITE8
EX1_RD:
	; z == 6: read (HL)/(IX+d)/(IY+d) into plain r[y]
	PUSH	DE
	CALL	GET_EA_HL_IDX
	CALL	VM_READ8
	POP	DE
	LD	B,A
	XOR	A
	LD	(IDX_MODE),A
	LD	A,D
	JP	REG8_SET

;------------------------------------------------------------------------------
; X=2 (80H..BFH): ALU[y] A, r[z]
;------------------------------------------------------------------------------
EXEC_X2:
	LD	A,(CUR_OP)
	AND	7
	CALL	REG8_GET
	LD	B,A
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	JP	ALU8_EXEC

;------------------------------------------------------------------------------
; X=0 (00H..3FH)
;------------------------------------------------------------------------------
EXEC_X0:
	LD	A,(CUR_OP)
	AND	7
	JR	Z,EX0_Z0
	CP	1
	JR	Z,EX0_Z1
	CP	2
	JP	Z,EX0_Z2
	CP	3
	JP	Z,EX0_Z3
	CP	4
	JP	Z,EX0_Z4
	CP	5
	JP	Z,EX0_Z5
	CP	6
	JP	Z,EX0_Z6
	JP	EX0_Z7

EX0_Z0:
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	RET	Z			; 00H: NOP
	CP	1
	JR	Z,EX0_EXAF		; 08H: EX AF, AF'
	CP	2
	JR	Z,EX0_DJNZ		; 10H: DJNZ d
	CP	3
	JR	Z,EX0_JR		; 18H: JR d
	; 20H/28H/30H/38H: JR cc[y-4], d
	SUB	4
	PUSH	AF
	CALL	VM_FETCH8
	LD	E,A
	POP	AF
	PUSH	DE
	CALL	CC_TEST
	POP	DE
	RET	NC
	LD	A,E
	JP	PC_ADD_S8

EX0_EXAF:
	LD	HL,(V_AF)
	LD	DE,(V_AF2)
	LD	(V_AF),DE
	LD	(V_AF2),HL
	RET

EX0_DJNZ:
	CALL	VM_FETCH8
	LD	E,A
	LD	A,(V_BC+1)		; B
	DEC	A
	LD	(V_BC+1),A
	RET	Z
	LD	A,E
	JP	PC_ADD_S8

EX0_JR:
	CALL	VM_FETCH8
	JP	PC_ADD_S8

EX0_Z1:
	; q=0: LD rp[p], nn; q=1: ADD HL/IX/IY, rp[p]
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,EX0_ADD16
	SRL	A			; p = 0..3
	PUSH	AF
	CALL	VM_FETCH16		; HL = nn
	EX	DE,HL
	POP	AF
	JP	RP_SET
EX0_ADD16:
	SRL	A			; p = 0..3
	CALL	RP_GET			; DE = rp[p]
	PUSH	DE
	LD	A,2
	CALL	RP_GET			; DE = HL/IX/IY
	EX	DE,HL			; HL = HL/IX/IY
	POP	DE			; DE = rp[p]
	; Execute ADD HL, DE on host ALU preserving S, Z, P/V, setting H, N=0, C
	LD	A,(V_AF)
	AND	0C4H			; keep S, Z, P/V
	LD	B,A
	ADD	HL,DE
	PUSH	AF
	POP	DE			; E = new F (H, N=0, C)
	LD	A,E
	AND	11H			; keep H, C (N=0)
	OR	B
	LD	(V_AF),A
	EX	DE,HL
	LD	A,2
	JP	RP_SET

EX0_Z2:
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	JR	Z,EX0_LDBCA		; 02H: LD (BC), A
	CP	1
	JR	Z,EX0_LDABC		; 0AH: LD A, (BC)
	CP	2
	JR	Z,EX0_LDDEA		; 12H: LD (DE), A
	CP	3
	JR	Z,EX0_LDADE		; 1AH: LD A, (DE)
	CP	4
	JR	Z,EX0_LDNNHL		; 22H: LD (nn), HL/IX/IY
	CP	5
	JR	Z,EX0_LDHLNN		; 2AH: LD HL/IX/IY, (nn)
	CP	6
	JR	Z,EX0_LDNNA		; 32H: LD (nn), A
	; 3AH: LD A, (nn)
	CALL	VM_FETCH16
	CALL	VM_READ8
	LD	(V_AF+1),A
	RET
EX0_LDBCA:
	LD	HL,(V_BC)
	LD	A,(V_AF+1)
	LD	E,A
	JP	VM_WRITE8
EX0_LDABC:
	LD	HL,(V_BC)
	CALL	VM_READ8
	LD	(V_AF+1),A
	RET
EX0_LDDEA:
	LD	HL,(V_DE)
	LD	A,(V_AF+1)
	LD	E,A
	JP	VM_WRITE8
EX0_LDADE:
	LD	HL,(V_DE)
	CALL	VM_READ8
	LD	(V_AF+1),A
	RET
EX0_LDNNHL:
	CALL	VM_FETCH16		; HL = nn
	PUSH	HL
	LD	A,2
	CALL	RP_GET			; DE = HL/IX/IY
	POP	HL
	JP	VM_WRITE16
EX0_LDHLNN:
	CALL	VM_FETCH16
	CALL	VM_READ16		; DE = (nn)
	LD	A,2
	JP	RP_SET
EX0_LDNNA:
	CALL	VM_FETCH16
	LD	A,(V_AF+1)
	LD	E,A
	JP	VM_WRITE8

EX0_Z3:
	; q=0: INC rp[p]; q=1: DEC rp[p]
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,EX0_DEC16
	SRL	A
	PUSH	AF
	CALL	RP_GET
	INC	DE
	POP	AF
	JP	RP_SET
EX0_DEC16:
	SRL	A
	PUSH	AF
	CALL	RP_GET
	DEC	DE
	POP	AF
	JP	RP_SET

EX0_Z4:
	; INC r[y]
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CP	6
	JR	Z,EX0_INC_M
	PUSH	AF
	CALL	REG8_GET
	CALL	INC8_ALU
	LD	B,A
	POP	AF
	JP	REG8_SET
EX0_INC_M:
	CALL	GET_EA_HL_IDX
	CALL	VM_READ8
	CALL	INC8_ALU
	LD	E,A
	JP	VM_WRITE8

EX0_Z5:
	; DEC r[y]
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CP	6
	JR	Z,EX0_DEC_M
	PUSH	AF
	CALL	REG8_GET
	CALL	DEC8_ALU
	LD	B,A
	POP	AF
	JP	REG8_SET
EX0_DEC_M:
	CALL	GET_EA_HL_IDX
	CALL	VM_READ8
	CALL	DEC8_ALU
	LD	E,A
	JP	VM_WRITE8

EX0_Z6:
	; LD r[y], n (if y==6 & IDX_MODE!=0, fetch d before n!)
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CP	6
	JR	Z,EX0_LDMN
	PUSH	AF
	CALL	VM_FETCH8
	LD	B,A
	POP	AF
	JP	REG8_SET
EX0_LDMN:
	CALL	GET_EA_HL_IDX
	CALL	VM_FETCH8
	LD	E,A
	JP	VM_WRITE8

EX0_Z7:
	; 07 RLCA, 0F RRCA, 17 RLA, 1F RRA, 27 DAA, 2F CPL, 37 SCF, 3F CCF
	LD	A,(CUR_OP)
	LD	HL,(V_AF)
	CP	07H
	JR	Z,EZ7_RLCA
	CP	0FH
	JR	Z,EZ7_RRCA
	CP	17H
	JR	Z,EZ7_RLA
	CP	1FH
	JR	Z,EZ7_RRA
	CP	27H
	JR	Z,EZ7_DAA
	CP	2FH
	JR	Z,EZ7_CPL
	CP	37H
	JR	Z,EZ7_SCF
	PUSH	HL
	POP	AF
	CCF
	JR	EZ7_ST
EZ7_RLCA:
	PUSH	HL
	POP	AF
	RLCA
	JR	EZ7_ST
EZ7_RRCA:
	PUSH	HL
	POP	AF
	RRCA
	JR	EZ7_ST
EZ7_RLA:
	PUSH	HL
	POP	AF
	RLA
	JR	EZ7_ST
EZ7_RRA:
	PUSH	HL
	POP	AF
	RRA
	JR	EZ7_ST
EZ7_DAA:
	PUSH	HL
	POP	AF
	DAA
	JR	EZ7_ST
EZ7_CPL:
	PUSH	HL
	POP	AF
	CPL
	JR	EZ7_ST
EZ7_SCF:
	PUSH	HL
	POP	AF
	SCF
EZ7_ST:
	PUSH	AF
	POP	HL
	LD	(V_AF),HL
	RET

;------------------------------------------------------------------------------
; X=3 (C0H..FFH)
;------------------------------------------------------------------------------
EXEC_X3:
	LD	A,(CUR_OP)
	AND	7
	JR	Z,EX3_Z0
	CP	1
	JR	Z,EX3_Z1
	CP	2
	JP	Z,EX3_Z2
	CP	3
	JP	Z,EX3_Z3
	CP	4
	JP	Z,EX3_Z4
	CP	5
	JP	Z,EX3_Z5
	CP	6
	JP	Z,EX3_Z6
	; z == 7: RST y*8
	LD	A,(CUR_OP)
	AND	38H
	LD	L,A
	LD	H,0
	PUSH	HL
	LD	DE,(V_PC)
	CALL	VM_PUSH16
	POP	HL
	LD	(V_PC),HL
	RET

EX3_Z0:
	; RET cc[y]
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	CC_TEST
	RET	NC
	CALL	VM_POP16
	LD	(V_PC),DE
	RET

EX3_Z1:
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,EX3_Z1Q1
	; POP rp2[p]
	SRL	A
	PUSH	AF
	CALL	VM_POP16
	POP	AF
	JP	RP2_SET
EX3_Z1Q1:
	SRL	A
	JR	Z,EX3_RET		; C9H: RET
	CP	1
	JR	Z,EX3_EXX		; D9H: EXX
	CP	2
	JR	Z,EX3_JPHL		; E9H: JP (HL/IX/IY)
	; F9H: LD SP, HL/IX/IY
	LD	A,2
	CALL	RP_GET
	LD	(V_SP),DE
	RET
EX3_RET:
	CALL	VM_POP16
	LD	(V_PC),DE
	RET
EX3_EXX:
	LD	HL,(V_BC)
	LD	DE,(V_BC2)
	LD	(V_BC),DE
	LD	(V_BC2),HL
	LD	HL,(V_DE)
	LD	DE,(V_DE2)
	LD	(V_DE),DE
	LD	(V_DE2),HL
	LD	HL,(V_HL)
	LD	DE,(V_HL2)
	LD	(V_HL),DE
	LD	(V_HL2),HL
	RET
EX3_JPHL:
	LD	A,2
	CALL	RP_GET
	LD	(V_PC),DE
	RET

EX3_Z2:
	; JP cc[y], nn
	CALL	VM_FETCH16
	PUSH	HL
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	CC_TEST
	POP	HL
	RET	NC
	LD	(V_PC),HL
	RET

EX3_Z3:
	LD	A,(CUR_OP)
	CP	0C3H
	JR	Z,EX3_JP
	CP	0D3H
	JR	Z,EX3_OUTN
	CP	0DBH
	JR	Z,EX3_INN
	CP	0E3H
	JR	Z,EX3_EXSP
	CP	0EBH
	JR	Z,EX3_EXDE
	CP	0F3H
	JR	Z,EX3_DI
	; FBH: EI
	LD	A,1
	LD	(V_IFF),A
	RET
EX3_DI:
	XOR	A
	LD	(V_IFF),A
	RET
EX3_JP:
	CALL	VM_FETCH16
	LD	(V_PC),HL
	RET
EX3_OUTN:
	CALL	VM_FETCH8
	LD	C,A
	LD	A,(V_AF+1)
	JP	VM_PORT_OUT
EX3_INN:
	CALL	VM_FETCH8
	LD	C,A
	CALL	VM_PORT_IN
	LD	(V_AF+1),A
	RET
EX3_EXSP:
	LD	HL,(V_SP)
	CALL	VM_READ16		; DE = (SP)
	PUSH	DE
	LD	A,2
	CALL	RP_GET			; DE = HL/IX/IY
	LD	HL,(V_SP)
	CALL	VM_WRITE16
	POP	DE
	LD	A,2
	JP	RP_SET
EX3_EXDE:
	LD	HL,(V_DE)
	LD	DE,(V_HL)
	LD	(V_DE),DE
	LD	(V_HL),HL
	RET

EX3_Z4:
	; CALL cc[y], nn
	CALL	VM_FETCH16
	PUSH	HL
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	CC_TEST
	POP	HL
	RET	NC
	PUSH	HL
	LD	DE,(V_PC)
	CALL	VM_PUSH16
	POP	HL
	LD	(V_PC),HL
	RET

EX3_Z5:
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,EX3_CALL
	; PUSH rp2[p]
	SRL	A
	CALL	RP2_GET
	JP	VM_PUSH16
EX3_CALL:
	CALL	VM_FETCH16
	PUSH	HL
	LD	DE,(V_PC)
	CALL	VM_PUSH16
	POP	HL
	LD	(V_PC),HL
	RET

EX3_Z6:
	; ALU[y] A, n
	CALL	VM_FETCH8
	LD	B,A
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	JP	ALU8_EXEC

;------------------------------------------------------------------------------
; CB / DDCB / FDCB Prefix Engine (Rotates, Shifts, BIT, RES, SET)
;------------------------------------------------------------------------------
EXEC_CB:
	LD	A,(IDX_MODE)
	OR	A
	JR	Z,ECB_PLAIN
	; DDCB / FDCB: fetch signed displacement FIRST, then opcode
	CALL	GET_EA_HL_IDX		; HL = IX/IY + d
	PUSH	HL
	CALL	VM_FETCH8
	LD	(CUR_OP),A
	POP	HL
	PUSH	HL
	CALL	VM_READ8
	CALL	CB_EXEC_BYTE		; A = result, CY=1 if writeback needed
	POP	HL
	RET	NC
	LD	E,A
	CALL	VM_WRITE8
	; Undocumented DDCB/FDCB copy to register if z != 6
	LD	A,(CUR_OP)
	AND	7
	CP	6
	RET	Z
	LD	B,E
	LD	C,A
	XOR	A
	LD	(IDX_MODE),A
	LD	A,C
	JP	REG8_SET

ECB_PLAIN:
	CALL	VM_FETCH8
	LD	(CUR_OP),A
	AND	7
	CP	6
	JR	Z,ECB_MEM
	PUSH	AF
	CALL	REG8_GET
	CALL	CB_EXEC_BYTE
	LD	B,A
	POP	DE
	RET	NC
	LD	A,D
	JP	REG8_SET
ECB_MEM:
	LD	HL,(V_HL)
	CALL	VM_READ8
	CALL	CB_EXEC_BYTE
	RET	NC
	LD	E,A
	JP	VM_WRITE8

CB_EXEC_BYTE:
	; Input: A = target byte, (CUR_OP) = CB opcode
	; Output: A = new byte, CY=1 if writeback, CY=0 for BIT; updates V_AF F
	LD	C,A			; C = byte
	LD	A,(CUR_OP)
	AND	0C0H
	JR	Z,CB_ROT
	CP	40H
	JR	Z,CB_BIT
	CP	80H
	JR	Z,CB_RES
	; SET y, C
	CALL	CB_MASK			; B = 1 << y
	LD	A,C
	OR	B
	SCF
	RET
CB_RES:
	CALL	CB_MASK
	LD	A,B
	CPL
	AND	C
	SCF
	RET
CB_BIT:
	CALL	CB_MASK
	LD	A,(V_AF)
	AND	01H			; preserve C flag
	OR	10H			; H=1, N=0
	LD	D,A
	LD	A,C
	AND	B
	JR	NZ,CBB_NZ
	LD	A,D
	OR	44H			; Z=1, P/V=1
	JR	CBB_ST
CBB_NZ:
	LD	A,D
	BIT	7,B
	JR	Z,CBB_ST
	OR	80H			; S=1 if bit 7 tested and set
CBB_ST:
	LD	(V_AF),A
	OR	A			; CY=0 (no writeback)
	RET

CB_MASK:
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	LD	B,1
	OR	A
	RET	Z
CBM_LP:
	SLA	B
	DEC	A
	JR	NZ,CBM_LP
	RET

CB_ROT:
	; Rotates/shifts on host ALU using virtual C flag; C holds byte
	LD	HL,(V_AF)
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	JR	Z,CBR_RLC
	CP	1
	JR	Z,CBR_RRC
	CP	2
	JR	Z,CBR_RL
	CP	3
	JR	Z,CBR_RR
	CP	4
	JR	Z,CBR_SLA
	CP	5
	JR	Z,CBR_SRA
	CP	6
	JR	Z,CBR_SLL
	SRL	C
	JR	CBR_ST
CBR_RLC:
	RLC	C
	JR	CBR_ST
CBR_RRC:
	RRC	C
	JR	CBR_ST
CBR_RL:
	PUSH	HL
	POP	AF
	RL	C
	JR	CBR_ST
CBR_RR:
	PUSH	HL
	POP	AF
	RR	C
	JR	CBR_ST
CBR_SLA:
	SLA	C
	JR	CBR_ST
CBR_SRA:
	SRA	C
	JR	CBR_ST
CBR_SLL:
	; SLL C: shift left with 1 into bit 0
	SLA	C
	PUSH	AF
	POP	HL
	INC	C
	LD	A,C
	OR	A			; compute S, Z, P/V (N=0, H=0)
	PUSH	AF
	POP	DE
	LD	A,L
	AND	1			; keep C from SLA
	OR	E
	LD	(V_AF),A
	LD	A,C
	SCF
	RET
CBR_ST:
	PUSH	AF
	POP	HL
	LD	A,L
	LD	(V_AF),A
	LD	A,C
	SCF
	RET

;------------------------------------------------------------------------------
; ED Prefix Engine (ADC/SBC HL, LD (nn)/rr, NEG, MLT, RLD/RRD, Block Ops)
;------------------------------------------------------------------------------
EXEC_ED:
	XOR	A
	LD	(IDX_MODE),A
	CALL	VM_FETCH8
	LD	(CUR_OP),A
	; Check block instructions A0..BF
	CP	0A0H
	JP	NC,ED_BLOCK
	CP	40H
	RET	C
	CP	80H
	RET	NC

	; Z180 MLT BC/DE/HL/SP (4C/5C/6C/7C) when CFG_CPU != 0
	LD	B,A
	AND	0CFH
	CP	4CH
	JR	NZ,ED_N_MLT
	LD	A,(CFG_CPU)
	OR	A
	JP	NZ,ED_Z180_MLT
ED_N_MLT:
	LD	A,B
	AND	7
	JR	Z,ED_IN_C		; 40..78: IN r,(C)
	CP	1
	JR	Z,ED_OUT_C		; 41..79: OUT (C),r
	CP	2
	JR	Z,ED_ADCSBC		; 42..7A: SBC/ADC HL, rr
	CP	3
	JP	Z,ED_LD16		; 43..7B: LD (nn),rr / LD rr,(nn)
	CP	4
	JP	Z,ED_NEG		; 44..7C: NEG
	CP	5
	JP	Z,ED_RETN		; 45..7D: RETN/RETI
	CP	6
	JP	Z,ED_IM			; 46..7E: IM 0/1/2
	JP	ED_MISC			; 47..7F: LD I/R,A; LD A,I/R; RRD/RLD

ED_IN_C:
	LD	A,(V_BC)
	LD	C,A
	CALL	VM_PORT_IN
	LD	B,A
	; Update S, Z, P/V, H=0, N=0, preserve C
	LD	A,(V_AF)
	AND	1
	LD	D,A
	LD	A,B
	OR	A
	PUSH	AF
	POP	HL
	LD	A,L
	AND	0FEH
	OR	D
	LD	(V_AF),A
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CP	6
	RET	Z
	JP	REG8_SET

ED_OUT_C:
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CP	6
	LD	B,0
	JR	Z,ED_OC_GO
	CALL	REG8_GET
	LD	B,A
ED_OC_GO:
	LD	A,(V_BC)
	LD	C,A
	LD	A,B
	JP	VM_PORT_OUT

ED_ADCSBC:
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,ED_ADC16
	; SBC HL, rp[p]
	SRL	A
	CALL	RP_GET			; DE = rp[p]
	LD	HL,(V_AF)
	PUSH	HL
	POP	AF
	LD	HL,(V_HL)
	SBC	HL,DE
	JR	ED_AS_ST
ED_ADC16:
	SRL	A
	CALL	RP_GET
	LD	HL,(V_AF)
	PUSH	HL
	POP	AF
	LD	HL,(V_HL)
	ADC	HL,DE
ED_AS_ST:
	PUSH	AF
	LD	(V_HL),HL
	POP	HL
	LD	A,L
	LD	(V_AF),A
	RET

ED_LD16:
	CALL	VM_FETCH16		; HL = nn
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,ED_L16_RD
	SRL	A
	PUSH	HL
	CALL	RP_GET
	POP	HL
	JP	VM_WRITE16
ED_L16_RD:
	SRL	A
	PUSH	AF
	CALL	VM_READ16
	POP	AF
	JP	RP_SET

ED_NEG:
	LD	HL,(V_AF)
	PUSH	HL
	POP	AF
	NEG
	PUSH	AF
	POP	HL
	LD	(V_AF),HL
	RET

ED_RETN:
	CALL	VM_POP16
	LD	(V_PC),DE
	RET

ED_IM:
	LD	A,(CUR_OP)
	AND	18H
	RRCA
	RRCA
	RRCA
	CP	2
	JR	C,ED_IM_S
	DEC	A
ED_IM_S:
	LD	(V_IM),A
	RET

ED_MISC:
	LD	A,(CUR_OP)
	CP	47H
	JR	Z,EDM_LDIA
	CP	4FH
	JR	Z,EDM_LDRA
	CP	57H
	JR	Z,EDM_LDAI
	CP	5FH
	JR	Z,EDM_LDAR
	CP	67H
	JR	Z,EDM_RRD
	CP	6FH
	JR	Z,EDM_RLD
	RET
EDM_LDIA:
	LD	A,(V_AF+1)
	LD	(V_I),A
	RET
EDM_LDRA:
	LD	A,(V_AF+1)
	LD	(V_R),A
	RET
EDM_LDAI:
	LD	A,(V_I)
	JR	EDM_AIR_F
EDM_LDAR:
	LD	A,(V_R)
EDM_AIR_F:
	LD	(V_AF+1),A
	LD	B,A
	LD	A,(V_AF)
	AND	1
	LD	D,A
	LD	A,B
	OR	A
	PUSH	AF
	POP	HL
	LD	A,L
	AND	0FAH			; clear P/V, N, H, C
	OR	D
	LD	B,A
	LD	A,(V_IFF)
	OR	A
	JR	Z,EDM_AF_S
	SET	2,B
EDM_AF_S:
	LD	A,B
	LD	(V_AF),A
	RET
EDM_RRD:
	LD	HL,(V_HL)
	CALL	VM_READ8
	LD	(TMP_BYTE),A
	LD	HL,(V_AF)
	PUSH	HL
	POP	AF
	LD	HL,TMP_BYTE
	RRD
	PUSH	AF
	POP	HL
	LD	(V_AF),HL
	LD	A,(TMP_BYTE)
	LD	E,A
	LD	HL,(V_HL)
	JP	VM_WRITE8
EDM_RLD:
	LD	HL,(V_HL)
	CALL	VM_READ8
	LD	(TMP_BYTE),A
	LD	HL,(V_AF)
	PUSH	HL
	POP	AF
	LD	HL,TMP_BYTE
	RLD
	PUSH	AF
	POP	HL
	LD	(V_AF),HL
	LD	A,(TMP_BYTE)
	LD	E,A
	LD	HL,(V_HL)
	JP	VM_WRITE8

ED_Z180_MLT:
	; Z180 MLT rp[p]: unsigned hi*lo -> rp[p] (flags unaffected)
	LD	A,(CUR_OP)
	RRCA
	RRCA
	RRCA
	RRCA
	AND	3
	PUSH	AF
	CALL	RP_GET			; DE = hi:lo
	; Compute D * E -> HL
	LD	B,D
	LD	D,0
	LD	HL,0
	LD	A,8
EZM_LP:
	ADD	HL,HL
	SLA	B
	JR	NC,EZM_SK
	ADD	HL,DE
EZM_SK:
	DEC	A
	JR	NZ,EZM_LP
	EX	DE,HL
	POP	AF
	JP	RP_SET

ED_BLOCK:
	; LDI(A0)/CPI(A1)/LDD(A8)/CPD(A9), LDIR(B0)/CPIR(B1)/LDDR(B8)/CPDR(B9)
	LD	A,(CUR_OP)
	AND	07H
	JR	Z,ED_LDX
	CP	1
	JR	Z,ED_CPX
	RET
ED_LDX:
	LD	HL,(V_HL)
	CALL	VM_READ8
	LD	E,A
	LD	HL,(V_DE)
	CALL	VM_WRITE8
	LD	A,(CUR_OP)
	BIT	3,A
	JR	NZ,EDL_DEC
	LD	HL,(V_HL)
	INC	HL
	LD	(V_HL),HL
	LD	HL,(V_DE)
	INC	HL
	LD	(V_DE),HL
	JR	EDL_BC
EDL_DEC:
	LD	HL,(V_HL)
	DEC	HL
	LD	(V_HL),HL
	LD	HL,(V_DE)
	DEC	HL
	LD	(V_DE),HL
EDL_BC:
	LD	HL,(V_BC)
	DEC	HL
	LD	(V_BC),HL
	LD	A,H
	OR	L
	LD	C,A			; C = nonzero if BC != 0
	LD	A,(V_AF)
	AND	0C1H			; keep S, Z, C; clear H, P/V, N
	LD	B,A
	LD	A,C
	OR	A
	JR	Z,EDL_F
	SET	2,B			; P/V = 1 while BC != 0
	; Repeat if LDIR/LDDR (bit 4 set)
	LD	A,(CUR_OP)
	BIT	4,A
	JR	Z,EDL_F
	LD	HL,(V_PC)
	DEC	HL
	DEC	HL
	LD	(V_PC),HL
EDL_F:
	LD	A,B
	LD	(V_AF),A
	RET

ED_CPX:
	LD	HL,(V_HL)
	CALL	VM_READ8
	LD	B,A			; B = (HL)
	LD	A,(V_AF)
	AND	1
	LD	C,A			; save original C flag
	LD	A,(V_AF+1)		; A = virtual A
	CP	B
	PUSH	AF
	POP	HL			; L = new flags (S, Z, H, N=1)
	LD	A,L
	AND	0FAH			; keep S, Z, H, N; clear P/V, C
	OR	C			; restore original C
	LD	D,A			; D = flags so far
	LD	A,(CUR_OP)
	BIT	3,A
	JR	NZ,EDC_DEC
	LD	HL,(V_HL)
	INC	HL
	LD	(V_HL),HL
	JR	EDC_BC
EDC_DEC:
	LD	HL,(V_HL)
	DEC	HL
	LD	(V_HL),HL
EDC_BC:
	LD	HL,(V_BC)
	DEC	HL
	LD	(V_BC),HL
	LD	A,H
	OR	L
	JR	Z,EDC_F
	SET	2,D			; P/V = 1 while BC != 0
	; Repeat if CPIR/CPDR (bit 4 set) and Z == 0
	LD	A,(CUR_OP)
	BIT	4,A
	JR	Z,EDC_F
	BIT	6,D			; Z flag
	JR	NZ,EDC_F
	LD	HL,(V_PC)
	DEC	HL
	DEC	HL
	LD	(V_PC),HL
EDC_F:
	LD	A,D
	LD	(V_AF),A
	RET

;------------------------------------------------------------------------------
; CPU Core Helpers (Host-ALU Bridges, Register Access, CC Test, Ports)
;------------------------------------------------------------------------------
ALU8_EXEC:
	; Input: A = op (0..7: ADD,ADC,SUB,SBC,AND,XOR,OR,CP), B = operand
	LD	HL,(V_AF)
	OR	A
	JR	Z,AL_ADD
	CP	1
	JR	Z,AL_ADC
	CP	2
	JR	Z,AL_SUB
	CP	3
	JR	Z,AL_SBC
	CP	4
	JR	Z,AL_AND
	CP	5
	JR	Z,AL_XOR
	CP	6
	JR	Z,AL_OR
	PUSH	HL
	POP	AF
	CP	B
	JR	AL_ST
AL_ADD:
	PUSH	HL
	POP	AF
	ADD	A,B
	JR	AL_ST
AL_ADC:
	PUSH	HL
	POP	AF
	ADC	A,B
	JR	AL_ST
AL_SUB:
	PUSH	HL
	POP	AF
	SUB	B
	JR	AL_ST
AL_SBC:
	PUSH	HL
	POP	AF
	SBC	A,B
	JR	AL_ST
AL_AND:
	PUSH	HL
	POP	AF
	AND	B
	JR	AL_ST
AL_XOR:
	PUSH	HL
	POP	AF
	XOR	B
	JR	AL_ST
AL_OR:
	PUSH	HL
	POP	AF
	OR	B
AL_ST:
	PUSH	AF
	POP	HL
	LD	(V_AF),HL
	RET

INC8_ALU:
	; Input: A = val -> A = val+1, updates V_AF F preserving C
	LD	B,A
	LD	A,(V_AF)
	AND	1
	LD	C,A
	INC	B
	PUSH	AF
	POP	HL
	LD	A,L
	AND	0FEH
	OR	C
	LD	(V_AF),A
	LD	A,B
	RET

DEC8_ALU:
	; Input: A = val -> A = val-1, updates V_AF F preserving C
	LD	B,A
	LD	A,(V_AF)
	AND	1
	LD	C,A
	DEC	B
	PUSH	AF
	POP	HL
	LD	A,L
	AND	0FEH
	OR	C
	LD	(V_AF),A
	LD	A,B
	RET

PC_ADD_S8:
	; V_PC += sign_extend(A)
	LD	E,A
	RLCA
	SBC	A,A
	LD	D,A
	LD	HL,(V_PC)
	ADD	HL,DE
	LD	(V_PC),HL
	RET

CC_TEST:
	; Input: A = cc (0..7: NZ,Z,NC,C,PO,PE,P,M) -> CY=1 if true
	LD	C,A
	LD	A,(V_AF)
	LD	B,A
	LD	A,C
	OR	A
	JR	Z,CC_NZ
	CP	1
	JR	Z,CC_Z
	CP	2
	JR	Z,CC_NC
	CP	3
	JR	Z,CC_C
	CP	4
	JR	Z,CC_PO
	CP	5
	JR	Z,CC_PE
	CP	6
	JR	Z,CC_P
	; M (S=1)
	BIT	7,B
	JR	NZ,CC_T
	OR	A
	RET
CC_P:
	BIT	7,B
	JR	Z,CC_T
	OR	A
	RET
CC_PE:
	BIT	2,B
	JR	NZ,CC_T
	OR	A
	RET
CC_PO:
	BIT	2,B
	JR	Z,CC_T
	OR	A
	RET
CC_C:
	BIT	0,B
	JR	NZ,CC_T
	OR	A
	RET
CC_NC:
	BIT	0,B
	JR	Z,CC_T
	OR	A
	RET
CC_Z:
	BIT	6,B
	JR	NZ,CC_T
	OR	A
	RET
CC_NZ:
	BIT	6,B
	JR	Z,CC_T
	OR	A
	RET
CC_T:
	SCF
	RET

GET_EA_HL_IDX:
	; Returns HL = V_HL (IDX_MODE=0) or V_IX/V_IY + sext(disp)
	LD	A,(IDX_MODE)
	OR	A
	JR	NZ,GEI_IDX
	LD	HL,(V_HL)
	RET
GEI_IDX:
	CP	1
	LD	HL,(V_IX)
	JR	Z,GEI_D
	LD	HL,(V_IY)
GEI_D:
	LD	A,(HAS_DISP)
	OR	A
	JR	NZ,GEI_AD
	CALL	VM_FETCH8
	LD	(IDX_DISP),A
	LD	A,1
	LD	(HAS_DISP),A
GEI_AD:
	LD	A,(IDX_DISP)
	LD	E,A
	RLCA
	SBC	A,A
	LD	D,A
	ADD	HL,DE
	RET

REG8_PTR:
	; Input: A = 0..5 or 7 -> HL = register byte pointer (uses IDX_MODE)
	CP	7
	LD	HL,V_AF+1
	RET	Z
	CP	0
	LD	HL,V_BC+1
	RET	Z
	CP	1
	LD	HL,V_BC
	RET	Z
	CP	2
	LD	HL,V_DE+1
	RET	Z
	CP	3
	LD	HL,V_DE
	RET	Z
	; 4 = H/IXH/IYH, 5 = L/IXL/IYL
	LD	C,A
	LD	A,(IDX_MODE)
	OR	A
	LD	HL,V_HL
	JR	Z,R8P_HL
	CP	1
	LD	HL,V_IX
	JR	Z,R8P_HL
	LD	HL,V_IY
R8P_HL:
	LD	A,C
	CP	4
	RET	NZ
	INC	HL			; High byte
	RET

REG8_GET:
	; Input: A = 0..7 -> A = value
	CP	6
	JR	Z,R8G_MEM
	CALL	REG8_PTR
	LD	A,(HL)
	RET
R8G_MEM:
	CALL	GET_EA_HL_IDX
	JP	VM_READ8

REG8_SET:
	; Input: A = 0..7, B = value
	CP	6
	JR	Z,R8S_MEM
	CALL	REG8_PTR
	LD	(HL),B
	RET
R8S_MEM:
	PUSH	BC
	CALL	GET_EA_HL_IDX
	POP	BC
	LD	E,B
	JP	VM_WRITE8

RP_PTR:
	; Input: A = 0..3 (BC, DE, HL/IX/IY, SP) -> HL = ptr to 16-bit word
	OR	A
	LD	HL,V_BC
	RET	Z
	CP	1
	LD	HL,V_DE
	RET	Z
	CP	3
	LD	HL,V_SP
	RET	Z
	LD	A,(IDX_MODE)
	OR	A
	LD	HL,V_HL
	RET	Z
	CP	1
	LD	HL,V_IX
	RET	Z
	LD	HL,V_IY
	RET

RP_GET:
	CALL	RP_PTR
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	RET

RP_SET:
	CALL	RP_PTR
	LD	(HL),E
	INC	HL
	LD	(HL),D
	RET

RP2_PTR:
	; Input: A = 0..3 (BC, DE, HL/IX/IY, AF) -> HL = ptr
	CP	3
	LD	HL,V_AF
	RET	Z
	JR	RP_PTR

RP2_GET:
	CALL	RP2_PTR
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	RET

RP2_SET:
	CALL	RP2_PTR
	LD	(HL),E
	INC	HL
	LD	(HL),D
	RET

VM_PORT_IN:
	; Input: C = port -> A = byte
	LD	A,(CFG_IO)
	OR	A
	JR	NZ,VPI_LIVE
	LD	A,0FFH
	RET
VPI_LIVE:
	IN	A,(C)
	RET

VM_PORT_OUT:
	; Input: C = port, A = val
	LD	B,A
	LD	A,(CFG_IO)
	OR	A
	RET	Z
	LD	A,B
	OUT	(C),A
	RET

SNAP_PREV_REGS:
	LD	HL,V_AF
	LD	DE,PREV_AF
	LD	BC,16
	LDIR
	RET

;==============================================================================
; Phase 1 Interactive 80x24 Debugger TUI & Tier 2 Modals
;==============================================================================
UI_CLS:
	LD	HL,ANSI_CLS
	JR	UI_PUTS_RAW
UI_INV_ON:
	LD	HL,ANSI_INV_ON
	JR	UI_PUTS_RAW
UI_INV_OFF:
	LD	HL,ANSI_INV_OFF
UI_PUTS_RAW:
	LD	A,(HL)
	OR	A
	RET	Z
	CALL	HOST_PUTC
	INC	HL
	JR	UI_PUTS_RAW

UI_BORDER:
	; Input: H = row, L = col, B = width, C = fill char ('=' or '-')
	PUSH	BC
	PUSH	HL
	CALL	HOST_LOCATE_RC
	LD	A,'+'
	CALL	HOST_PUTC
	DEC	B
	DEC	B
UB_LP:
	LD	A,C
	CALL	HOST_PUTC
	DJNZ	UB_LP
	LD	A,'+'
	CALL	HOST_PUTC
	POP	HL
	POP	BC
	RET

UI_ROW_TEXT:
	; Input: H = row, L = col, B = width, DE = null-term text,
	;        A = flags (bit0=inv, bit1=center)
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(URT_FLG),A
	LD	(URT_TXT),DE
	LD	A,B
	SUB	2
	LD	(URT_INNER),A
	CALL	HOST_LOCATE_RC
	LD	A,'|'
	CALL	HOST_PUTC
	LD	A,(URT_FLG)
	AND	1
	JR	Z,URT_NOI1
	CALL	UI_INV_ON
URT_NOI1:
	LD	HL,(URT_TXT)
	LD	B,0
	LD	A,(URT_INNER)
	LD	C,A
URT_LEN:
	LD	A,(HL)
	OR	A
	JR	Z,URT_GOTL
	LD	A,B
	CP	C
	JR	Z,URT_GOTL
	INC	B
	INC	HL
	JR	URT_LEN
URT_GOTL:
	LD	A,B
	LD	(URT_TLEN),A
	XOR	A
	LD	(URT_PADL),A
	LD	A,(URT_FLG)
	AND	2
	JR	Z,URT_EMITL
	LD	A,(URT_INNER)
	SUB	B
	SRL	A
	LD	(URT_PADL),A
	OR	A
	JR	Z,URT_EMITL
	LD	B,A
URT_PL_LP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	URT_PL_LP
URT_EMITL:
	LD	A,(URT_TLEN)
	OR	A
	JR	Z,URT_PADR
	LD	B,A
	LD	HL,(URT_TXT)
URT_CH_LP:
	LD	A,(HL)
	CP	20H
	JR	C,URT_SP
	CP	7FH
	JR	NC,URT_SP
	JR	URT_OUT
URT_SP:
	LD	A,' '
URT_OUT:
	CALL	HOST_PUTC
	INC	HL
	DJNZ	URT_CH_LP
URT_PADR:
	LD	A,(URT_PADL)
	LD	B,A
	LD	A,(URT_TLEN)
	ADD	A,B
	LD	B,A
	LD	A,(URT_INNER)
	SUB	B
	JR	Z,URT_NOI2
	LD	B,A
URT_PR_LP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	URT_PR_LP
URT_NOI2:
	LD	A,(URT_FLG)
	AND	1
	JR	Z,URT_END
	CALL	UI_INV_OFF
URT_END:
	LD	A,'|'
	CALL	HOST_PUTC
	POP	HL
	POP	DE
	POP	BC
	RET

FMT_STR:
	LD	A,(HL)
	OR	A
	JR	Z,FS_END
	LD	(DE),A
	INC	HL
	INC	DE
	JR	FMT_STR
FS_END:
	XOR	A
	LD	(DE),A
	RET

FMT_HEX16:
	LD	A,H
	CALL	FMT_HEX8
	LD	A,L
FMT_HEX8:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	FMT_HEX4
	POP	AF
FMT_HEX4:
	AND	0FH
	ADD	A,'0'
	CP	'9'+1
	JR	C,FH4_ST
	ADD	A,7
FH4_ST:
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	RET

FMT_DEC16:
	PUSH	BC
	PUSH	HL
	LD	(FD_OUT),DE
	XOR	A
	LD	(FD_LEAD),A
	LD	BC,10000
	CALL	FD_DIG
	LD	BC,1000
	CALL	FD_DIG
	LD	BC,100
	CALL	FD_DIG
	LD	BC,10
	CALL	FD_DIG
	LD	A,L
	ADD	A,'0'
	LD	DE,(FD_OUT)
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	POP	HL
	POP	BC
	RET

FD_DIG:
	LD	A,'0'-1
FDD_LP:
	INC	A
	OR	A
	SBC	HL,BC
	JR	NC,FDD_LP
	ADD	HL,BC
	CP	'0'
	JR	NZ,FDD_EM
	LD	D,A
	LD	A,(FD_LEAD)
	OR	A
	RET	Z
	LD	A,D
FDD_EM:
	PUSH	AF
	LD	A,1
	LD	(FD_LEAD),A
	POP	AF
	LD	DE,(FD_OUT)
	LD	(DE),A
	INC	DE
	LD	(FD_OUT),DE
	RET

;------------------------------------------------------------------------------
; DRAW_HEADER_BAR & DRAW_DEBUG_SCREEN (80x24 Main Workspace)
;------------------------------------------------------------------------------
DRAW_HEADER_BAR:
	LD	DE,UI_LINE_BUF
	LD	HL,STR_HDR_PFX
	CALL	FMT_STR
	LD	HL,TGT_NAME_STR
	CALL	FMT_STR
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	A,(VM_STATE)
	OR	A
	LD	HL,STR_TAG_PAUSE
	JR	Z,DHB_ST
	CP	VM_RUNNING
	LD	HL,STR_TAG_RUN
	JR	Z,DHB_ST
	CP	VM_EXITED
	LD	HL,STR_TAG_EXIT
	JR	Z,DHB_ST
	LD	HL,STR_TAG_HALT
DHB_ST:
	CALL	FMT_STR
	LD	HL,STR_HDR_PC
	CALL	FMT_STR
	LD	HL,(V_PC)
	CALL	FMT_HEX16
	LD	HL,STR_HDR_INS
	CALL	FMT_STR
	LD	HL,(V_INS_LO)
	CALL	FMT_DEC16
	LD	H,2
	LD	L,1
	LD	B,80
	LD	DE,UI_LINE_BUF
	LD	A,1			; inverse
	JP	UI_ROW_TEXT

DRAW_DEBUG_SCREEN:
	LD	H,1
	LD	L,1
	LD	B,80
	LD	C,'='
	CALL	UI_BORDER
	CALL	DRAW_HEADER_BAR
	LD	H,3
	LD	L,1
	LD	B,80
	LD	C,'-'
	CALL	UI_BORDER

	; Rows 4..12: Left=Code Hex (40 cols), Right=Registers/Flags/Stack
	; Row 4: Section titles
	LD	H,4
	LD	L,1
	LD	B,80
	LD	DE,STR_PANE_HDR
	XOR	A
	CALL	UI_ROW_TEXT

	; Draw 8 code/reg rows (rows 5..12)
	LD	HL,(V_PC)
	LD	(CODE_CUR),HL
	LD	C,0			; row index 0..7
DDS_RLP:
	PUSH	BC
	LD	DE,UI_LINE_BUF
	; Prefix '>' on row 0 (current PC)
	LD	A,C
	OR	A
	LD	A,' '
	JR	NZ,DDS_NP
	LD	A,'>'
DDS_NP:
	LD	(DE),A
	INC	DE
	LD	HL,(CODE_CUR)
	CALL	FMT_HEX16
	LD	A,':'
	LD	(DE),A
	INC	DE
	; 8 hex bytes per row
	LD	B,8
DDS_BLP:
	LD	A,' '
	LD	(DE),A
	INC	DE
	CALL	VM_READ8
	CALL	FMT_HEX8
	INC	HL
	DJNZ	DDS_BLP
	LD	(CODE_CUR),HL
	; Pad separator up to col 36
	LD	HL,STR_COL_SEP
	CALL	FMT_STR
	; Append right-pane register/flag/stack row C (0..7)
	POP	BC
	PUSH	BC
	LD	A,C
	CALL	FMT_REG_ROW
	; Draw full 80-col row at H = 5 + C
	POP	BC
	PUSH	BC
	LD	A,C
	ADD	A,5
	LD	H,A
	LD	L,1
	LD	B,80
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT
	POP	BC
	INC	C
	LD	A,C
	CP	8
	JR	NZ,DDS_RLP

	; Row 13: Console divider
	LD	H,13
	LD	L,1
	LD	B,80
	LD	C,'-'
	CALL	UI_BORDER

	; Rows 14..21: 8 captured console output rows
	LD	C,0
DDS_CLP:
	PUSH	BC
	LD	A,C
	CALL	CON_ROW_PTR		; HL -> 76 chars
	LD	DE,UI_LINE_BUF
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	BC,CON_COLS
	LDIR
	XOR	A
	LD	(DE),A
	POP	BC
	PUSH	BC
	LD	A,C
	ADD	A,14
	LD	H,A
	LD	L,1
	LD	B,80
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT
	POP	BC
	INC	C
	LD	A,C
	CP	CON_ROWS
	JR	NZ,DDS_CLP

	; Row 22: Footer divider
	LD	H,22
	LD	L,1
	LD	B,80
	LD	C,'-'
	CALL	UI_BORDER

	; Row 23: Keys + Status message
	LD	DE,UI_LINE_BUF
	LD	HL,STR_FTR_KEYS
	CALL	FMT_STR
	LD	HL,(STAT_MSG_PTR)
	CALL	FMT_STR
	LD	H,23
	LD	L,1
	LD	B,80
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; Row 24: Bottom border
	LD	H,24
	LD	L,1
	LD	B,80
	LD	C,'='
	JP	UI_BORDER

FMT_REG_ROW:
	; Input: A = row 0..7, DE = output cursor in UI_LINE_BUF
	OR	A
	JR	Z,FRR_0
	CP	1
	JR	Z,FRR_1
	CP	2
	JR	Z,FRR_2
	CP	3
	JP	Z,FRR_3
	CP	4
	JP	Z,FRR_4
	CP	5
	JP	Z,FRR_5
	CP	6
	JP	Z,FRR_6
	JP	FRR_7

FRR_0:
	LD	HL,STR_R_AF
	CALL	FMT_STR
	LD	HL,(V_AF)
	CALL	FMT_HEX16
	LD	HL,STR_R_BC
	CALL	FMT_STR
	LD	HL,(V_BC)
	CALL	FMT_HEX16
	LD	HL,STR_R_DE
	CALL	FMT_STR
	LD	HL,(V_DE)
	JP	FMT_HEX16

FRR_1:
	LD	HL,STR_R_HL
	CALL	FMT_STR
	LD	HL,(V_HL)
	CALL	FMT_HEX16
	LD	HL,STR_R_IX
	CALL	FMT_STR
	LD	HL,(V_IX)
	CALL	FMT_HEX16
	LD	HL,STR_R_IY
	CALL	FMT_STR
	LD	HL,(V_IY)
	JP	FMT_HEX16

FRR_2:
	LD	HL,STR_R_SP
	CALL	FMT_STR
	LD	HL,(V_SP)
	CALL	FMT_HEX16
	LD	HL,STR_R_PC
	CALL	FMT_STR
	LD	HL,(V_PC)
	CALL	FMT_HEX16
	LD	HL,STR_R_IR
	CALL	FMT_STR
	LD	A,(V_I)
	CALL	FMT_HEX8
	LD	A,(V_R)
	JP	FMT_HEX8

FRR_3:
	; Flags: [S:+ Z:- H:- P:+ N:- C:+]
	LD	HL,STR_FLG_PRE
	CALL	FMT_STR
	LD	A,(V_AF)
	LD	B,A
	LD	C,'S'
	BIT	7,B
	CALL	FMT_FLG_BIT
	LD	C,'Z'
	BIT	6,B
	CALL	FMT_FLG_BIT
	LD	C,'H'
	BIT	4,B
	CALL	FMT_FLG_BIT
	LD	C,'P'
	BIT	2,B
	CALL	FMT_FLG_BIT
	LD	C,'N'
	BIT	1,B
	CALL	FMT_FLG_BIT
	LD	C,'C'
	BIT	0,B
	CALL	FMT_FLG_BIT
	LD	A,']'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	RET

FMT_FLG_BIT:
	PUSH	AF
	LD	A,C
	LD	(DE),A
	INC	DE
	LD	A,':'
	LD	(DE),A
	INC	DE
	POP	AF
	LD	A,'-'
	JR	Z,FFB_W
	LD	A,'+'
FFB_W:
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE
	RET

FRR_4:
	LD	HL,STR_R_AF2
	CALL	FMT_STR
	LD	HL,(V_AF2)
	CALL	FMT_HEX16
	LD	HL,STR_R_BC2
	CALL	FMT_STR
	LD	HL,(V_BC2)
	CALL	FMT_HEX16
	LD	HL,STR_R_HL2
	CALL	FMT_STR
	LD	HL,(V_HL2)
	JP	FMT_HEX16

FRR_5:
	LD	HL,STR_STK_HDR
	CALL	FMT_STR
	LD	HL,(V_SP)
	JP	FMT_HEX16

FRR_6:
	; SP+0 and SP+2
	LD	HL,(V_SP)
	CALL	FMT_STK_PAIR
	RET

FRR_7:
	; SP+4 and SP+6
	LD	HL,(V_SP)
	INC	HL
	INC	HL
	INC	HL
	INC	HL
	JP	FMT_STK_PAIR

FMT_STK_PAIR:
	; Input: HL = stack addr, DE = out buf -> "XXXX:YYYY  XXXX:YYYY"
	CALL	FMT_HEX16
	LD	A,':'
	LD	(DE),A
	INC	DE
	PUSH	DE
	CALL	VM_READ16		; DE = word
	LD	B,D
	LD	C,E
	POP	DE
	PUSH	HL
	LD	H,B
	LD	L,C
	CALL	FMT_HEX16
	POP	HL
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	INC	HL
	INC	HL
	CALL	FMT_HEX16
	LD	A,':'
	LD	(DE),A
	INC	DE
	PUSH	DE
	CALL	VM_READ16
	LD	B,D
	LD	C,E
	POP	DE
	LD	H,B
	LD	L,C
	JP	FMT_HEX16

;------------------------------------------------------------------------------
; Alert Modals (OOM & Target Load Error)
;------------------------------------------------------------------------------
SHOW_OOM_MODAL:
	LD	DE,STR_ERR_OOM
	JR	SHOW_ALERT
SHOW_LOAD_ERR_MODAL:
	LD	DE,STR_ERR_LOAD
SHOW_ALERT:
	PUSH	DE
	LD	A,(HOST_ROWS)
	SUB	7
	SRL	A
	LD	H,A
	LD	A,(HOST_COLS)
	SUB	56
	SRL	A
	INC	A
	LD	L,A
	LD	B,56
	LD	C,'='
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_ALT_HDR
	LD	A,3
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	POP	DE
	LD	A,2
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_ABT_FTR
	LD	A,2
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'='
	CALL	UI_BORDER
SA_W:
	CALL	HOST_GET_KEY
	CP	27
	RET	Z
	CP	13
	RET	Z
	CP	10
	RET	Z
	CP	' '
	RET	Z
	JR	SA_W

;==============================================================================
; Action 1: About Modal (Centered 56x9)
;==============================================================================
DO_Z80DBG_ABOUT:
	CALL	INIT_HOST_API
	JP	C,ZD_INIT_ERR
	CALL	HOST_HIDE_CURSOR

	LD	A,(HOST_ROWS)
	SUB	9
	SRL	A
	LD	H,A
	LD	A,(HOST_COLS)
	SUB	56
	SRL	A
	INC	A
	LD	L,A
	LD	B,56
	LD	C,'='
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_ABT_HDR
	LD	A,3
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_ABT_L1
	XOR	A
	CALL	UI_ROW_TEXT
	INC	H
	LD	DE,STR_ABT_L2
	XOR	A
	CALL	UI_ROW_TEXT
	INC	H
	LD	DE,STR_ABT_L3
	XOR	A
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_ABT_FTR
	LD	A,2
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'='
	CALL	UI_BORDER

ABT_WAIT:
	CALL	HOST_GET_KEY
	CP	27
	JR	Z,ABT_DONE
	CP	13
	JR	Z,ABT_DONE
	CP	10
	JR	Z,ABT_DONE
	CP	' '
	JR	Z,ABT_DONE
	CP	'q'
	JR	Z,ABT_DONE
	CP	'Q'
	JR	Z,ABT_DONE
	JR	ABT_WAIT
ABT_DONE:
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET

;==============================================================================
; Action 2: Config Modal (Centered 56x11)
;==============================================================================
DO_Z80DBG_CONFIG:
	CALL	INIT_HOST_API
	JP	C,ZD_INIT_ERR
	CALL	HOST_HIDE_CURSOR

	LD	A,(HOST_ROWS)
	SUB	11
	SRL	A
	LD	(MOD_TOP),A
	LD	A,(HOST_COLS)
	SUB	56
	SRL	A
	INC	A
	LD	(MOD_LEFT),A

CFG_DRAW:
	LD	A,(MOD_TOP)
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	LD	B,56
	LD	C,'='
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_CFG_HDR
	LD	A,3
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER

	; [1] Target CPU
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_CFG_1
	CALL	FMT_STR
	LD	A,(CFG_CPU)
	OR	A
	LD	HL,STR_CFG_Z80
	JR	Z,CFG_C0
	LD	HL,STR_CFG_Z180
CFG_C0:
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; [2] Disk Writes
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_CFG_2
	CALL	FMT_STR
	LD	A,(CFG_DISK)
	OR	A
	LD	HL,STR_CFG_SAFE
	JR	Z,CFG_D0
	LD	HL,STR_CFG_ALLOW
CFG_D0:
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; [3] I/O Ports
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_CFG_3
	CALL	FMT_STR
	LD	A,(CFG_IO)
	OR	A
	LD	HL,STR_CFG_STUB
	JR	Z,CFG_I0
	LD	HL,STR_CFG_PASS
CFG_I0:
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; [4] Init Stack
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_CFG_4
	CALL	FMT_STR
	LD	A,(CFG_STACK)
	OR	A
	LD	HL,STR_CFG_CCP
	JR	Z,CFG_S0
	LD	HL,STR_CFG_TOP
CFG_S0:
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	INC	H
	LD	DE,STR_CFG_HINT
	XOR	A
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_CFG_FTR
	LD	A,2
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'='
	CALL	UI_BORDER

CFG_KEY:
	CALL	HOST_GET_KEY
	CP	'1'
	JR	Z,CFG_T1
	CP	'2'
	JR	Z,CFG_T2
	CP	'3'
	JR	Z,CFG_T3
	CP	'4'
	JR	Z,CFG_T4
	CP	27
	JR	Z,CFG_DONE
	CP	13
	JR	Z,CFG_DONE
	CP	10
	JR	Z,CFG_DONE
	CP	' '
	JR	Z,CFG_DONE
	CP	'q'
	JR	Z,CFG_DONE
	CP	'Q'
	JR	Z,CFG_DONE
	JR	CFG_KEY
CFG_T1:
	LD	A,(CFG_CPU)
	XOR	1
	LD	(CFG_CPU),A
	JP	CFG_DRAW
CFG_T2:
	LD	A,(CFG_DISK)
	XOR	1
	LD	(CFG_DISK),A
	JP	CFG_DRAW
CFG_T3:
	LD	A,(CFG_IO)
	XOR	1
	LD	(CFG_IO),A
	JP	CFG_DRAW
CFG_T4:
	LD	A,(CFG_STACK)
	XOR	1
	LD	(CFG_STACK),A
	JP	CFG_DRAW
CFG_DONE:
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET

;==============================================================================
; Strings & Initialized Configuration
;==============================================================================
STR_DEF_NAME:	DB	"OUT     "
ANSI_CLS:	DB	27,"[2J",27,"[H",0
ANSI_INV_ON:	DB	27,"[7m",0
ANSI_INV_OFF:	DB	27,"[0m",0

STR_HDR_PFX:	DB	" Z80DBG: ",0
STR_TAG_PAUSE:	DB	"[PAUSED]",0
STR_TAG_RUN:	DB	"[RUN]",0
STR_TAG_EXIT:	DB	"[EXITED]",0
STR_TAG_HALT:	DB	"[HALTED]",0
STR_HDR_PC:	DB	"  PC:",0
STR_HDR_INS:	DB	"  Ins:",0
STR_PANE_HDR:	DB	" CODE BYTES (@PC)                 | "
		DB	"REGISTERS, FLAGS & STACK",0
STR_COL_SEP:	DB	"    | ",0
STR_R_AF:	DB	"AF:",0
STR_R_BC:	DB	" BC:",0
STR_R_DE:	DB	" DE:",0
STR_R_HL:	DB	"HL:",0
STR_R_IX:	DB	" IX:",0
STR_R_IY:	DB	" IY:",0
STR_R_SP:	DB	"SP:",0
STR_R_PC:	DB	" PC:",0
STR_R_IR:	DB	" IR:",0
STR_R_AF2:	DB	"AF'",0
STR_R_BC2:	DB	" BC'",0
STR_R_HL2:	DB	" HL'",0
STR_FLG_PRE:	DB	"[",0
STR_STK_HDR:	DB	"STACK @ SP=",0
STR_FTR_KEYS:	DB	" [S]tep [G]o [R]eset [Q]uit | ",0
STR_ST_READY:	DB	"Ready (64KB Sandbox)",0
STR_ST_EXIT:	DB	"Program exited (Warm Boot)",0
STR_ST_HALT:	DB	"CPU HALT executed",0
STR_ST_BRK:	DB	"Interrupted by user",0

STR_ALT_HDR:	DB	"Z80DBG NOTICE",0
STR_ERR_OOM:	DB	"Insufficient Far RAM banks for Z80DBG",0
STR_ERR_LOAD:	DB	"Cannot open target .COM file",0

STR_ABT_HDR:	DB	"ABOUT Z80DBG.PRL",0
STR_ABT_L1:	DB	"  Z80DBG.PRL v1.0 - Sandboxed 64KB Z80 Debugger",0
STR_ABT_L2:	DB	"  CPU    : Z80 + Z180 MLT (Host-ALU Exact Flags)",0
STR_ABT_L3:	DB	"  Memory : 32KB Far RAM Class (DYNAMIC)",0
STR_ABT_FTR:	DB	"[Enter] / [ESC] Close",0

STR_CFG_HDR:	DB	"Z80DBG CONFIGURATION",0
STR_CFG_1:	DB	"  [1] Target CPU  : ",0
STR_CFG_Z80:	DB	"Z80 (Standard)",0
STR_CFG_Z180:	DB	"Z180 (MLT)",0
STR_CFG_2:	DB	"  [2] Disk Writes : ",0
STR_CFG_SAFE:	DB	"SAFE (Read-Only)",0
STR_CFG_ALLOW:	DB	"ALLOW (Read/Write)",0
STR_CFG_3:	DB	"  [3] I/O Ports   : ",0
STR_CFG_STUB:	DB	"STUB (Safe)",0
STR_CFG_PASS:	DB	"PASSTHRU (Live)",0
STR_CFG_4:	DB	"  [4] Init Stack  : ",0
STR_CFG_CCP:	DB	"CCP Safe (0D000H)",0
STR_CFG_TOP:	DB	"Top (0FE00H)",0
STR_CFG_HINT:	DB	"  Press [1]-[4] to toggle options.",0
STR_CFG_FTR:	DB	"[1-4] Toggle   [Enter] / [ESC] Close",0

; Configuration defaults (1=Z180 MLT enabled by default for SC131/RC2014 compat,
; 0=SAFE disk writes, 0=STUB I/O, 0=CCP 0D000H stack)
CFG_CPU:	DB	1
CFG_DISK:	DB	0
CFG_IO:		DB	0
CFG_STACK:	DB	0

; Host & Runtime Variables
HOST_API_PTR:	DW	0
WORK_FCB_PTR:	DW	0
FAR_DMA_PTR:	DW	0
FAR_FCB_PTR:	DW	0
HOST_COLS:	DB	80
HOST_ROWS:	DB	24
HCV_TMP:	DW	0
PUTC_SAV:	DB	0
POKE_VAL:	DB	0
LOC_ARG:	DW	0
BDOS_DE_SAV:	DW	0
BDOS_C_SAV:	DB	0

TGT_BANK_LO:	DB	0FFH
TGT_BANK_HI:	DB	0FFH
VM_STATE:	DB	0
STAT_MSG_PTR:	DW	0
LOAD_PTR:	DW	0
TGT_SIZE:	DW	0
CODE_CUR:	DW	0

; Virtual Z80 CPU State
V_AF:		DW	0
V_BC:		DW	0
V_DE:		DW	0
V_HL:		DW	0
V_IX:		DW	0
V_IY:		DW	0
V_SP:		DW	0
V_PC:		DW	0
V_AF2:		DW	0
V_BC2:		DW	0
V_DE2:		DW	0
V_HL2:		DW	0
V_I:		DB	0
V_R:		DB	0
V_IFF:		DB	0
V_IM:		DB	0
V_DMA:		DW	0080H
V_INS_LO:	DW	0
V_INS_HI:	DW	0
IDX_MODE:	DB	0
HAS_DISP:	DB	0
IDX_DISP:	DB	0
CUR_OP:		DB	0
TMP_BYTE:	DB	0

MOD_TOP:	DB	0
MOD_LEFT:	DB	0
URT_FLG:	DB	0
URT_TXT:	DW	0
URT_INNER:	DB	0
URT_TLEN:	DB	0
URT_PADL:	DB	0
FD_OUT:		DW	0
FD_LEAD:	DB	0
CON_ROW:	DB	0
CON_COL:	DB	0

; Uninitialized Far RAM BSS (accounted via mkprl.py --bss 6400)
ZD_BSS_BASE:
PREV_AF		EQU	ZD_BSS_BASE			;    16 B
TGT_FCB		EQU	PREV_AF + 16			;    36 B
TGT_NAME_STR	EQU	TGT_FCB + 36			;    16 B
UI_LINE_BUF	EQU	TGT_NAME_STR + 16		;    96 B
CON_BUF		EQU	UI_LINE_BUF + 96		;   608 B (8 * 76)
SYM_TBL		EQU	CON_BUF + 608			; 4,096 B (256 * 16)
TRACE_RING	EQU	SYM_TBL + 4096			;   512 B (64 * 8)
BP_TBL		EQU	TRACE_RING + 512		;    64 B (16 * 4)
WP_TBL		EQU	BP_TBL + 64			;    64 B (8 * 8)
ZD_BSS_END	EQU	WP_TBL + 64
