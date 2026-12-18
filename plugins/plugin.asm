;==============================================================================
; PLUGIN.ASM - Far RAM Plugin Manager & Context Pop-up Subsystem for SE.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format
;
; Implements:
;   Action 0: Interactive Full-Screen Plugin Manager (SHOW_PLUGIN_SCREEN)
;             Slot table (0..7), size classes, exec modes, dynamic load/unload
;   Action 1: Context-Aware Pop-up Engine (DO_CONTEXT_POPUP for Ctrl+P)
;             Dynamic capability filtering, 50-col centered modal box
;   Action 2: Modal About Screen for PLUGIN.PRL
;
; Entry:
;   IX = Pointer to PLUGIN_HOST_API vector (or IY if Far RAM bankcall)
; Returns:
;   CY = 0: Action selected: A = Slot number (0..7), C = Action index (0..2)
;   CY = 1: Cancelled / dismissed / exit
;==============================================================================

	ORG	0100H

; Context Identifiers (synchronized with SE.COM)
PLUG_CTX_EDITOR		EQU	0
PLUG_CTX_SPLASH		EQU	1
PLUG_CTX_CONFIG		EQU	2
PLUG_CTX_MEM_INFO	EQU	3
PLUG_CTX_PLUGIN_MGR	EQU	4
PLUG_CTX_HELP		EQU	5
PLUG_CTX_ABOUT		EQU	6

;------------------------------------------------------------------------------
; Standard Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_PLUGIN_MANAGER	; +0: Action 0 (Full-Screen Plugin Manager)
	JP	DO_CONTEXT_POPUP	; +3: Action 1 (Context-Aware Pop-up Modal)
	JP	DO_PLUGIN_ABOUT		; +6: Action 2 (Plugin Manager About Dialog)
	JP	DO_AUTOLOAD_PLUGINS	; +9: Action 3 (Autoload from PLUGIN.CFG)

DO_AUTOLOAD_PLUGINS:
	CALL	INIT_HOST_API
	RET	C

	LD	A,(AUTOLOAD_DONE)
	OR	A
	RET	NZ
	LD	A,1
	LD	(AUTOLOAD_DONE),A

	; Guarantee null sentinel at end of buffer
	XOR	A
	LD	(CFG_BUF_SENTINEL),A

	; Call HOST_LOAD_PLUGIN_CFG with DE = PLUGIN_CFG_BUF
	LD	DE,PLUGIN_CFG_BUF
	CALL	HOST_LOAD_PLUGIN_CFG
	RET	C			; If file not found or read error, done

	; Parse lines in PLUGIN_CFG_BUF
	LD	A,0FFH
	LD	(DAP_CUR_SLOT),A
	LD	HL,PLUGIN_CFG_BUF
	JR	DAP_LINE_LOOP

DAP_SKIP_NEWLINE:
	LD	A,0FFH
	LD	(DAP_CUR_SLOT),A
DAP_SKIP_CHAR:
	INC	HL
DAP_LINE_LOOP:
	LD	A,(HL)
	OR	A
	RET	Z			; Null byte = end of buffer
	CP	1AH
	RET	Z			; CP/M EOF = end of buffer
	CP	13			; CR
	JR	Z,DAP_SKIP_NEWLINE
	CP	10			; LF
	JR	Z,DAP_SKIP_NEWLINE
	CP	' '
	JR	Z,DAP_SKIP_CHAR
	CP	9			; Tab
	JR	Z,DAP_SKIP_CHAR

	; Check if line begins with "SLOT" or "slot"
	CP	'S'
	JR	Z,DAP_CHECK_SLOT
	CP	's'
	JR	NZ,DAP_PARSE_NAME

DAP_CHECK_SLOT:
	PUSH	HL			; Save line start
	INC	HL
	LD	A,(HL)
	CP	'L'
	JR	Z,DAP_CS_1
	CP	'l'
	JR	NZ,DAP_NOT_SLOT
DAP_CS_1:
	INC	HL
	LD	A,(HL)
	CP	'O'
	JR	Z,DAP_CS_2
	CP	'o'
	JR	NZ,DAP_NOT_SLOT
DAP_CS_2:
	INC	HL
	LD	A,(HL)
	CP	'T'
	JR	Z,DAP_CS_3
	CP	't'
	JR	NZ,DAP_NOT_SLOT
DAP_CS_3:
	INC	HL
	; Optional 1- or 2-digit slot index ('0'..'15')
	LD	B,0FFH
	LD	A,(HL)
	CP	'0'
	JR	C,DAP_CS_EQ
	CP	'9'+1
	JR	NC,DAP_CS_EQ
	SUB	'0'
	LD	B,A
	INC	HL
	LD	A,(HL)
	CP	'0'
	JR	C,DAP_CS_EQ
	CP	'9'+1
	JR	NC,DAP_CS_EQ
	SUB	'0'
	LD	C,A			; C = ones digit
	LD	A,B			; A = tens digit
	ADD	A,A			; 2x
	LD	B,A
	ADD	A,A			; 4x
	ADD	A,A			; 8x
	ADD	A,B			; 10x
	ADD	A,C			; 10*tens + ones
	LD	B,A
	INC	HL
DAP_CS_EQ:
	LD	A,(HL)
	CP	'='
	JR	NZ,DAP_NOT_SLOT
	LD	A,B
	LD	(DAP_CUR_SLOT),A
	INC	HL			; Skip '='
	POP	AF			; Discard saved line start
	JP	DAP_LINE_LOOP

DAP_NOT_SLOT:
	POP	HL			; Restore line start

DAP_PARSE_NAME:
	; HL points to start of plugin filename
	LD	A,(HL)
	CP	13
	JR	Z,DAP_SKIP_CHAR
	CP	10
	JR	Z,DAP_SKIP_CHAR
	CP	1AH
	RET	Z
	OR	A
	RET	Z

	; Non-empty filename found! DE = HL
	LD	DE,HL
DAP_SCAN_NAME_END:
	LD	A,(HL)
	OR	A
	JR	Z,DAP_NAME_DELIM
	CP	1AH
	JR	Z,DAP_NAME_DELIM
	CP	13
	JR	Z,DAP_NAME_DELIM
	CP	10
	JR	Z,DAP_NAME_DELIM
	CP	','
	JR	Z,DAP_NAME_DELIM
	CP	' '
	JR	Z,DAP_NAME_DELIM
	CP	9
	JR	Z,DAP_NAME_DELIM
	INC	HL
	JR	DAP_SCAN_NAME_END

DAP_NAME_DELIM:
	LD	B,(HL)			; B = delimiter char
	XOR	A
	LD	(HL),A			; Null-terminate filename
	LD	A,1
	LD	(DAP_CUR_POLICY),A	; Default policy: 1 = DYNAMIC
	LD	A,B
	OR	A
	JR	Z,DAP_LOAD_ENTRY
	CP	1AH
	JR	Z,DAP_LOAD_ENTRY
	INC	HL			; Advance past delimiter
	CP	','
	JR	NZ,DAP_LOAD_ENTRY

	; Parse optional policy token after comma: DYNAMIC / D vs RESIDENT / R
DAP_POL_SKIP_WS:
	LD	A,(HL)
	CP	' '
	JR	Z,DAP_POL_WS_NEXT
	CP	9
	JR	NZ,DAP_POL_CHK
DAP_POL_WS_NEXT:
	INC	HL
	JR	DAP_POL_SKIP_WS
DAP_POL_CHK:
	CP	'R'
	JR	Z,DAP_POL_RES
	CP	'r'
	JR	Z,DAP_POL_RES
	CP	'D'
	JR	Z,DAP_POL_DYN
	CP	'd'
	JR	NZ,DAP_POL_SKIP_REST
DAP_POL_DYN:
	LD	A,1
	LD	(DAP_CUR_POLICY),A
	JR	DAP_POL_SKIP_REST
DAP_POL_RES:
	XOR	A
	LD	(DAP_CUR_POLICY),A
DAP_POL_SKIP_REST:
	LD	A,(HL)
	OR	A
	JR	Z,DAP_LOAD_ENTRY
	CP	1AH
	JR	Z,DAP_LOAD_ENTRY
	CP	13
	JR	Z,DAP_LOAD_ENTRY
	CP	10
	JR	Z,DAP_LOAD_ENTRY
	INC	HL
	JR	DAP_POL_SKIP_REST

DAP_LOAD_ENTRY:
	PUSH	HL			; Preserve buffer pointer
	LD	A,(DAP_CUR_POLICY)
	OR	A
	JR	NZ,DAP_REG_DYNAMIC
	CALL	HOST_LOAD_PLUGIN	; DE = filename (RESIDENT)
	JR	C,DAP_ENTRY_DONE
	LD	B,A			; Save loaded slot
	LD	A,(DAP_CUR_SLOT)
	CP	16
	JR	NC,DAP_ENTRY_DONE
	LD	C,A			; C = target slot
	LD	A,B			; A = loaded slot
	LD	B,C			; B = target slot
	CALL	RELOCATE_LOADED_SLOT
	JR	DAP_ENTRY_DONE

DAP_REG_DYNAMIC:
	CALL	REGISTER_DEFERRED_SLOT	; DE = filename (DYNAMIC)
DAP_ENTRY_DONE:
	LD	A,0FFH
	LD	(DAP_CUR_SLOT),A
	POP	HL
	JP	DAP_LINE_LOOP

;------------------------------------------------------------------------------
; REGISTER_DEFERRED_SLOT: Register DYNAMIC plugin in parsed or first free slot
; Input: DE = null-terminated 8.3 filename (e.g. "DIFF.PRL")
;------------------------------------------------------------------------------
REGISTER_DEFERRED_SLOT:
	PUSH	DE
	LD	A,(DAP_CUR_SLOT)
	CP	16
	JR	NC,RDS_SCAN_FREE
	CALL	GET_SLOT_ENTRY_PTR	; HL = parsed slot entry
	PUSH	HL
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; SLOT_STATE
	POP	HL
	OR	A
	JR	Z,RDS_GOT_SLOT
RDS_SCAN_FREE:
	LD	B,0
RDS_FIND_FREE:
	LD	A,B
	CALL	GET_SLOT_ENTRY_PTR	; HL = slot entry
	PUSH	HL
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; SLOT_STATE
	POP	HL
	OR	A
	JR	Z,RDS_GOT_SLOT
	INC	B
	LD	A,B
	CP	16
	JR	C,RDS_FIND_FREE
	POP	DE			; Registry full
	RET

RDS_GOT_SLOT:
	; Zero all 32 bytes of slot entry at HL
	PUSH	HL
	LD	D,H
	LD	E,L
	INC	DE
	LD	(HL),0
	LD	BC,31
	LDIR
	POP	HL			; HL = slot entry start
	POP	DE			; DE = filename pointer

	; Copy up to 8 uppercase stem characters into entry+0..+7
	PUSH	HL
	LD	B,8
RDS_COPY_STEM:
	LD	A,(DE)
	OR	A
	JR	Z,RDS_STEM_DONE
	CP	'.'
	JR	Z,RDS_STEM_DONE
	CP	'a'
	JR	C,RDS_NO_UP
	CP	'z'+1
	JR	NC,RDS_NO_UP
	SUB	32
RDS_NO_UP:
	LD	(HL),A
	INC	HL
	INC	DE
	DJNZ	RDS_COPY_STEM
RDS_SKIP_TO_DOT:
	LD	A,(DE)
	OR	A
	JR	Z,RDS_STEM_DONE
	CP	'.'
	JR	Z,RDS_STEM_DONE
	INC	DE
	JR	RDS_SKIP_TO_DOT

RDS_STEM_DONE:
	; Determine file type ('P' = PRL, 'O' = OVL)
	LD	C,'P'
	LD	A,(DE)
	CP	'.'
	JR	NZ,RDS_SET_META
	INC	DE
	LD	A,(DE)
	CP	'O'
	JR	Z,RDS_IS_OVL
	CP	'o'
	JR	NZ,RDS_SET_META
RDS_IS_OVL:
	LD	C,'O'

RDS_SET_META:
	POP	HL			; HL = slot entry start
	PUSH	HL
	LD	DE,22
	ADD	HL,DE
	LD	(HL),2			; +22: SLOT_STATE = 2 (DEFERRED)
	INC	HL
	INC	HL
	LD	(HL),0FFH		; +24: FAR_BANK = 0xFF (unallocated)
	POP	HL
	PUSH	HL
	LD	DE,28
	ADD	HL,DE
	LD	(HL),C			; +28: FILE_TYPE ('P' or 'O')
	POP	HL
	PUSH	HL
	LD	DE,31
	ADD	HL,DE
	LD	(HL),1			; +31: LOAD_POLICY = 1 (DYNAMIC)
	POP	HL			; HL = slot entry start
	JP	PEEK_DEFERRED_HEADER

;------------------------------------------------------------------------------
; PEEK_DEFERRED_HEADER: Read 1st 128B sector of DYNAMIC plugin via TRAMP_BDOS
; Populates +12..+15 (ver), +16..+21 (size/load/caps), +23 (mode), +26 (class).
; Input: HL = 32-byte slot entry pointer (stem at +0, FILE_TYPE at +28)
;------------------------------------------------------------------------------
PEEK_DEFERRED_HEADER:
	PUSH	IX
	PUSH	HL
	POP	IX			; IX = slot entry pointer
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,94			; +94: FAR_BDOS_DMA, +96: FAR_BDOS_FCB
	ADD	HL,BC
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = DMA_PTR
	INC	HL
	LD	C,(HL)
	INC	HL
	LD	B,(HL)			; BC = FCB_PTR
	LD	A,D
	OR	E
	JP	Z,PDH_DONE
	LD	A,B
	OR	C
	JP	Z,PDH_DONE
	PUSH	DE			; [DMA_PTR]
	PUSH	BC			; [DMA_PTR, FCB_PTR]

	; Zero 36-byte Common RAM FCB and space-pad name/ext (+1..+11)
	LD	H,B
	LD	L,C
	LD	D,H
	LD	E,L
	INC	DE
	LD	(HL),0
	LD	BC,35
	LDIR
	POP	HL			; HL = FCB_PTR
	PUSH	HL
	INC	HL			; FCB+1
	LD	D,H
	LD	E,L
	INC	DE
	LD	(HL),' '
	LD	BC,10
	LDIR

	; Copy up to 8 stem chars from IX+0..+7 into FCB+1..+8
	POP	DE			; DE = FCB_PTR
	PUSH	DE
	INC	DE			; FCB+1
	PUSH	IX
	POP	HL
	LD	B,8
PDH_STEM:
	LD	A,(HL)
	OR	A
	JR	Z,PDH_EXT
	CP	' '
	JR	Z,PDH_EXT
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	PDH_STEM
PDH_EXT:
	POP	HL			; HL = FCB_PTR
	PUSH	HL
	LD	DE,9
	ADD	HL,DE			; FCB+9
	LD	A,(IX+28)		; 'P' = PRL, 'O' = OVL
	CP	'O'
	JR	Z,PDH_EXT_OVL
	LD	(HL),'P'
	INC	HL
	LD	(HL),'R'
	INC	HL
	LD	(HL),'L'
	JR	PDH_DO_IO
PDH_EXT_OVL:
	LD	(HL),'O'
	INC	HL
	LD	(HL),'V'
	INC	HL
	LD	(HL),'L'

PDH_DO_IO:
	POP	HL			; HL = FCB_PTR
	POP	DE			; DE = DMA_PTR
	PUSH	DE			; [DMA_PTR]
	PUSH	HL			; [DMA_PTR, FCB_PTR]
	LD	C,26			; BDOS Set DMA = DMA_PTR
	CALL	HOST_BDOS
	POP	DE			; DE = FCB_PTR
	PUSH	DE
	LD	C,15			; BDOS Open File
	CALL	HOST_BDOS
	INC	A			; 0xFF -> 0 (not found)
	JR	Z,PDH_FAIL_OPEN
	POP	DE			; DE = FCB_PTR
	PUSH	DE
	LD	C,20			; BDOS Read Sequential (128B header)
	CALL	HOST_BDOS
	POP	DE			; DE = FCB_PTR
	PUSH	AF			; Save Read status (0 = OK)
	LD	C,16			; BDOS Close File
	CALL	HOST_BDOS
	LD	DE,0080H		; Restore default CP/M DMA
	LD	C,26
	CALL	HOST_BDOS
	POP	AF
	POP	HL			; HL = DMA_PTR
	OR	A
	JR	NZ,PDH_DONE

	; Validate PRL/OVL header signature (DMA[0]==0, DMA[3]==0)
	LD	A,(HL)
	OR	A
	JR	NZ,PDH_DONE
	PUSH	HL
	INC	HL
	LD	A,(HL)			; DMA[1]: PROG_SIZE lo
	LD	(IX+16),A
	INC	HL
	LD	A,(HL)			; DMA[2]: PROG_SIZE hi
	LD	(IX+17),A
	INC	HL
	LD	A,(HL)			; DMA[3] must be 0
	OR	A
	POP	HL
	JR	NZ,PDH_CLR_SZ
	PUSH	HL
	LD	DE,7
	ADD	HL,DE			; DMA[7..8]: LOAD_ADDR
	LD	A,(HL)
	LD	(IX+18),A
	INC	HL
	LD	A,(HL)
	LD	(IX+19),A
	POP	HL
	PUSH	HL
	LD	DE,28
	ADD	HL,DE			; DMA[28..29]: CAPABILITIES
	LD	A,(HL)
	LD	(IX+20),A
	LD	C,A			; Save CAPS lo
	INC	HL
	LD	A,(HL)
	LD	(IX+21),A
	XOR	A
	BIT	1,C			; CAP_FAR_EXEC -> EXEC_MODE=1
	JR	Z,PDH_MODE
	INC	A
PDH_MODE:
	LD	(IX+23),A
	LD	A,C			; SIZE_CLASS = (CAPS lo >> 6) & 3
	RLCA
	RLCA
	AND	03H
	LD	(IX+26),A
	POP	HL
	LD	DE,32
	ADD	HL,DE			; DMA[32..35]: MAJ, MIN, PAT, FLAGS
	LD	A,(HL)
	LD	(IX+12),A
	INC	HL
	LD	A,(HL)
	LD	(IX+13),A
	INC	HL
	LD	A,(HL)
	LD	(IX+14),A
	INC	HL
	LD	A,(HL)
	LD	(IX+15),A
	JR	PDH_DONE

PDH_FAIL_OPEN:
	POP	DE			; Discard FCB_PTR
	POP	DE			; Discard DMA_PTR
	LD	DE,0080H
	LD	C,26
	CALL	HOST_BDOS
	JR	PDH_DONE

PDH_CLR_SZ:
	XOR	A
	LD	(IX+16),A
	LD	(IX+17),A
PDH_DONE:
	POP	DE
	POP	BC
	POP	IX
	RET

DO_SAVE_PLUGIN_CFG:
	; Clear local PLUGIN_CFG_BUF (512 bytes) with 1AH (EOF)
	LD	HL,PLUGIN_CFG_BUF
	LD	(HL),1AH
	LD	DE,PLUGIN_CFG_BUF+1
	LD	BC,511
	LDIR
	LD	DE,PLUGIN_CFG_BUF	; DE = destination write pointer

	; Loop over slots 0..15
	LD	B,0			; B = slot 0..15
DSP_SLOT_LOOP:
	PUSH	BC

	; Write "SLOT"
	LD	A,'S'
	LD	(DE),A
	INC	DE
	LD	A,'L'
	LD	(DE),A
	INC	DE
	LD	A,'O'
	LD	(DE),A
	INC	DE
	LD	A,'T'
	LD	(DE),A
	INC	DE

	; Write decimal slot index ('0'..'15')
	LD	A,B
	CALL	EMIT_DEC_BYTE_DE

	; Write '='
	LD	A,'='
	LD	(DE),A
	INC	DE

	; Calculate slot ptr: HOST_REGISTRY_PTR + B * 32 (16-bit safe)
	PUSH	DE
	LD	A,B
	CALL	GET_SLOT_ENTRY_PTR	; HL = slot entry ptr
	POP	DE

	; Check if slot is loaded: offset 22 (SLOT_STATE != 0)
	PUSH	HL
	LD	BC,22
	ADD	HL,BC
	LD	A,(HL)
	POP	HL
	OR	A
	JR	Z,DSP_EMIT_EOL		; If empty, jump straight to emitting CRLF

	; Copy plugin name (up to 8 chars or until null/space)
	PUSH	HL
	LD	B,8
DSP_NAME_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,DSP_NAME_END
	CP	' '
	JR	Z,DSP_NAME_END
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	DSP_NAME_LOOP
DSP_NAME_END:
	POP	HL
	LD	A,'.'
	LD	(DE),A
	INC	DE

	; Determine extension (.OVL or .PRL)
	PUSH	HL
	LD	BC,28
	ADD	HL,BC
	LD	A,(HL)			; Extension char at +28
	CP	'O'
	JR	Z,DSP_EXT_OVL
	POP	HL
	PUSH	HL
	LD	BC,18
	ADD	HL,BC
	LD	A,(HL)
	INC	HL
	OR	(HL)
	JR	NZ,DSP_EXT_OVL
	POP	HL
	LD	A,'P'
	LD	(DE),A
	INC	DE
	LD	A,'R'
	LD	(DE),A
	INC	DE
	JR	DSP_EXT_COMMON
DSP_EXT_OVL:
	POP	HL
	LD	A,'O'
	LD	(DE),A
	INC	DE
	LD	A,'V'
	LD	(DE),A
	INC	DE
DSP_EXT_COMMON:
	LD	A,'L'
	LD	(DE),A
	INC	DE

	; Emit ",DYNAMIC" or ",RESIDENT" from offset +31 (LOAD_POLICY)
	PUSH	HL
	LD	BC,31
	ADD	HL,BC
	LD	A,(HL)
	POP	HL
	OR	A
	LD	HL,STR_CFG_POL_RES
	JR	Z,DSP_COPY_POL
	LD	HL,STR_CFG_POL_DYN
DSP_COPY_POL:
	LD	A,(HL)
	OR	A
	JR	Z,DSP_EMIT_EOL
	LD	(DE),A
	INC	DE
	INC	HL
	JR	DSP_COPY_POL

DSP_EMIT_EOL:
	LD	A,13
	LD	(DE),A
	INC	DE
	LD	A,10
	LD	(DE),A
	INC	DE

DSP_NEXT_SLOT:
	POP	BC
	INC	B
	LD	A,B
	CP	16
	JP	NZ,DSP_SLOT_LOOP

	; Call HOST_SAVE_PLUGIN_CFG with DE = PLUGIN_CFG_BUF
	LD	DE,PLUGIN_CFG_BUF
	CALL	HOST_SAVE_PLUGIN_CFG
	RET

;==============================================================================
; Action 0: Full-Screen Interactive Plugin Manager
;==============================================================================
DO_PLUGIN_MANAGER:
	CALL	INIT_HOST_API
	JP	C,INIT_ERR

	; Check if returning from a modal child action spawned from Ctrl+P
	LD	A,(REOPEN_CTRL_P_IN_MGR)
	OR	A
	JR	Z,DPM_CHECK_SLOT
	XOR	A
	LD	(REOPEN_CTRL_P_IN_MGR),A
	CALL	RENDER_PLUGIN_SCREEN
	JP	PKL_DO_CTRL_P

DPM_CHECK_SLOT:
	; Preserve SELECTED_SLOT if valid (< 16) across internal action returns
	LD	A,(SELECTED_SLOT)
	CP	16
	JR	C,DPM_SLOT_OK
	XOR	A
	LD	(SELECTED_SLOT),A
	LD	(PLUG_SCROLL_TOP),A
DPM_SLOT_OK:

DO_PLUG_REDRAW:
	CALL	RENDER_PLUGIN_SCREEN

PLUG_KEY_LOOP:
	CALL	HOST_GET_KEY
	CP	27			; ESC
	JP	Z,PLUG_HANDLE_ESC

	; Command: Ctrl+P -> Open Context Pop-up inside Plugin Manager
	CP	16			; Ctrl+P
	JR	NZ,PKL_NOT_CTRL_P
PKL_DO_CTRL_P:
	LD	A,PLUG_CTX_PLUGIN_MGR
	LD	(HOST_CONTEXT_ID),A
	CALL	DO_CONTEXT_POPUP_INTERNAL
	JR	C,DO_PLUG_REDRAW	; If cancelled, redraw Plugin Manager

	; Child action selected: A = slot, C = action
	; Step 1: Hide parent pop-up first before executing child action
	PUSH	AF
	PUSH	BC
	CALL	RENDER_PLUGIN_SCREEN
	POP	BC
	POP	AF

	; Check if action is modal; if so, set flag to reopen Ctrl+P on return
	LD	B,A
	CALL	IS_SLOT_MODAL_ACTION
	JR	Z,PKL_NOT_MODAL
	LD	A,1
	LD	(REOPEN_CTRL_P_IN_MGR),A
PKL_NOT_MODAL:
	LD	A,B
	OR	A			; Clear Carry (CY=0)
	RET

PKL_NOT_CTRL_P:
	CP	13			; Enter
	JP	Z,PLUG_DO_ENTER

	; Convert lowercase to uppercase for letter commands
	CP	'a'
	JR	C,PKL_NOT_LOWER
	CP	'z'+1
	JR	NC,PKL_NOT_LOWER
	SUB	32
PKL_NOT_LOWER:
	CP	'Q'
	JP	Z,PKL_EXIT
	CP	'A'
	JP	Z,PLUG_DO_ABOUT
	CP	'C'
	JP	Z,PLUG_DO_CONFIG
	CP	'L'
	JP	Z,PKL_DO_L
	CP	'U'
	JP	Z,PKL_DO_U
	CP	'M'
	JP	Z,PKL_DO_M
	CP	'S'
	JP	Z,PKL_DO_S

	; Slot action: '0'..'9'
	CP	'0'
	JR	C,PLUG_KEY_LOOP
	CP	'9'+1
	JR	NC,PLUG_KEY_LOOP
	SUB	'0'
	LD	(SELECTED_SLOT),A
	JP	PLUG_DO_ENTER

PKL_DO_L:
	LD	A,(FPSL_LOADED_CNT)
	CP	16
	JR	NZ,PKL_DO_L_OPEN
	LD	DE,STR_PLUG_FULL_TITLE
	LD	HL,STR_PLUG_FULL_MSG
	CALL	SHOW_ALERT_POPUP
	JP	DO_PLUG_REDRAW

PKL_DO_L_OPEN:
	CALL	PROMPT_LOAD_PLUGIN
	JP	DO_PLUG_REDRAW

PKL_DO_U:
	LD	A,(SELECTED_SLOT)
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; SLOT_STATE
	OR	A
	JP	Z,PLUG_KEY_LOOP		; Slot empty -> ignore
	CALL	CONFIRM_UNLOAD_SLOT
	JP	DO_PLUG_REDRAW

PKL_DO_M:
	LD	A,(SELECTED_SLOT)
	CALL	GET_SLOT_ENTRY_PTR
	PUSH	HL
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; SLOT_STATE
	POP	HL
	OR	A
	JP	Z,PLUG_KEY_LOOP		; Empty slot -> ignore
	CP	2
	JR	Z,PKL_M_TO_RES

	; RESIDENT -> DYNAMIC: preserve metadata, unload Far bank, stamp DYN
	LD	A,(SELECTED_SLOT)
	CALL	CONVERT_SLOT_TO_DYNAMIC
	JP	DO_PLUG_REDRAW

;------------------------------------------------------------------------------
; CONVERT_SLOT_TO_DYNAMIC: Convert loaded slot A into deferred DYNAMIC slot
; Preserves full 32B descriptor (name, size, caps, mode, type) across unload.
;------------------------------------------------------------------------------
CONVERT_SLOT_TO_DYNAMIC:
	PUSH	AF
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,SCRATCH_BUF
	LD	BC,32
	LDIR
	POP	AF
	PUSH	AF
	CALL	HOST_UNLOAD_SLOT
	POP	AF
	CALL	GET_SLOT_ENTRY_PTR
	PUSH	HL
	EX	DE,HL
	LD	HL,SCRATCH_BUF
	LD	BC,32
	LDIR
	POP	HL
	PUSH	HL
	LD	DE,22
	ADD	HL,DE
	LD	(HL),2			; SLOT_STATE = DEFERRED
	INC	HL
	INC	HL
	LD	(HL),0FFH		; FAR_BANK = 0xFF
	POP	HL
	LD	DE,31
	ADD	HL,DE
	LD	(HL),1			; LOAD_POLICY = DYNAMIC
	RET

PKL_M_TO_RES:
	; DYNAMIC (deferred) -> RESIDENT (loaded): preserve full 32B descriptor
	PUSH	HL
	LD	DE,SCRATCH_BUF+32
	LD	BC,32
	LDIR
	POP	HL

	; Build 8.3 filename in SCRATCH_BUF from preserved entry
	PUSH	HL
	LD	DE,SCRATCH_BUF
	LD	B,8
PMTR_COPY:
	LD	A,(HL)
	OR	A
	JR	Z,PMTR_DOT
	CP	' '
	JR	Z,PMTR_DOT
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	PMTR_COPY
PMTR_DOT:
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	A,(SCRATCH_BUF+32+28)
	CP	'O'
	JR	Z,PMTR_OVL
	LD	A,'P'
	LD	(DE),A
	INC	DE
	LD	A,'R'
	JR	PMTR_EXT_END
PMTR_OVL:
	LD	A,'O'
	LD	(DE),A
	INC	DE
	LD	A,'V'
PMTR_EXT_END:
	LD	(DE),A
	INC	DE
	LD	A,'L'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A

	; Temporarily clear SLOT_STATE so HOST_LOAD_PLUGIN can allocate
	POP	HL
	LD	DE,22
	ADD	HL,DE
	LD	(HL),0
	LD	DE,SCRATCH_BUF
	CALL	HOST_LOAD_PLUGIN
	JR	NC,PMTR_OK

	; Load failed (e.g. Far RAM OOM): restore full 32B deferred metadata
	LD	A,(SELECTED_SLOT)
	CALL	GET_SLOT_ENTRY_PTR
	EX	DE,HL
	LD	HL,SCRATCH_BUF+32
	LD	BC,32
	LDIR
	LD	DE,STR_PLUG_FULL_TITLE
	LD	HL,STR_PLUG_OOM_MSG
	CALL	SHOW_ALERT_POPUP
	JP	DO_PLUG_REDRAW

PMTR_OK:
	; Preserve original SELECTED_SLOT even if an earlier slot was empty
	LD	B,A			; B = actual loaded slot
	LD	A,(SELECTED_SLOT)
	LD	C,A			; C = target slot
	LD	A,B
	LD	B,C
	CALL	RELOCATE_LOADED_SLOT
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,31
	ADD	HL,DE
	LD	(HL),0			; LOAD_POLICY = RESIDENT
	JP	DO_PLUG_REDRAW

;------------------------------------------------------------------------------
; RELOCATE_LOADED_SLOT: Move loaded slot A into empty target slot B (0..15)
; Output: A = final slot index (B if relocated, else A)
;------------------------------------------------------------------------------
RELOCATE_LOADED_SLOT:
	CP	B
	RET	Z			; Already in desired slot
	PUSH	AF			; Save source slot (A)
	LD	A,B
	CALL	GET_SLOT_ENTRY_PTR	; HL = target slot entry
	PUSH	HL
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; Target SLOT_STATE
	POP	HL
	OR	A
	JR	Z,RLS_DO_MOVE
	POP	AF			; Target occupied -> leave in source
	RET
RLS_DO_MOVE:
	POP	AF			; A = source slot
	PUSH	AF			; Save source slot for zeroing
	PUSH	BC			; Save target slot B
	PUSH	HL			; Save target slot ptr
	CALL	GET_SLOT_ENTRY_PTR	; HL = source slot ptr
	POP	DE			; DE = target slot ptr
	LD	BC,32
	LDIR
	POP	BC			; Restore target slot B
	POP	AF			; A = source slot to clear
	PUSH	BC
	CALL	GET_SLOT_ENTRY_PTR
	LD	(HL),0
	LD	D,H
	LD	E,L
	INC	DE
	LD	BC,31
	LDIR
	POP	BC
	LD	A,B			; Return final slot index B
	RET

PLUG_DO_ENTER:
	LD	A,(SELECTED_SLOT)
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; SLOT_STATE: 0 = Free, 1 = Ready
	OR	A
	JR	NZ,PDE_OCCUPIED

	; Free slot -> Load plugin
	CALL	PROMPT_LOAD_PLUGIN
	JP	DO_PLUG_REDRAW

PDE_OCCUPIED:
	; Occupied slot -> Confirm Unload
	CALL	CONFIRM_UNLOAD_SLOT
	JP	DO_PLUG_REDRAW

PKL_DO_S:
	CALL	DO_SAVE_PLUGIN_CFG
	CALL	SHOW_SAVE_CFG_POPUP
	CP	27			; ESC?
	JR	NZ,PKL_S_NOT_ESC
	CALL	DRAIN_ESC_SEQUENCE
	JP	DO_PLUG_REDRAW
PKL_S_NOT_ESC:
	CP	'q'
	JP	Z,PKL_EXIT
	CP	'Q'
	JP	Z,PKL_EXIT
	JP	DO_PLUG_REDRAW

PLUG_PREV_SLOT:
	LD	A,(SELECTED_SLOT)
	LD	(PLUG_OLD_SLOT),A
	DEC	A
	AND	0FH
	LD	(SELECTED_SLOT),A
	JR	REDRAW_PLUG_SELECTION

PLUG_NEXT_SLOT:
	LD	A,(SELECTED_SLOT)
	LD	(PLUG_OLD_SLOT),A
	INC	A
	AND	0FH
	LD	(SELECTED_SLOT),A

;------------------------------------------------------------------------------
; REDRAW_PLUG_SELECTION: Flicker-free in-place update on Up/Down navigation
;------------------------------------------------------------------------------
REDRAW_PLUG_SELECTION:
	LD	A,(PLUG_SCROLL_TOP)
	LD	(PLUG_OLD_SCROLL),A
	CALL	UPDATE_PLUG_SCROLL
	CALL	HOST_HIDE_CURSOR

	LD	A,(PLUG_SCROLL_TOP)
	LD	HL,PLUG_OLD_SCROLL
	CP	(HL)
	JR	NZ,RPS_SCROLL_REDRAW

	; Viewport unchanged: redraw only old and new slot rows in place
	LD	A,(PLUG_OLD_SLOT)
	CALL	REDRAW_SINGLE_SLOT_ROW
	LD	A,(SELECTED_SLOT)
	CALL	REDRAW_SINGLE_SLOT_ROW
	JR	RPS_REDRAW_FOOTER

RPS_SCROLL_REDRAW:
	; Viewport scrolled: overwrite all visible slot rows in place
	LD	A,(PLUG_TOP_PAD_COUNT)
	ADD	A,7
	LD	H,A			; H = 1-based terminal row
	LD	A,(PLUG_SCROLL_TOP)
	LD	B,A			; B = slot index
	LD	A,(PLUG_VIS_ROWS)
	LD	C,A			; C = row counter
RPS_SCR_LOOP:
	PUSH	BC
	PUSH	HL
	CALL	FORMAT_PLUGIN_SLOT_ROW
	LD	DE,SCRATCH_BUF
	POP	HL
	CALL	PRINT_ABOUT_LINE_AT
	POP	BC
	INC	H
	INC	B
	DEC	C
	JR	NZ,RPS_SCR_LOOP

RPS_REDRAW_FOOTER:
	; Footer row = PLUG_TOP_PAD_COUNT + 8 + PLUG_VIS_ROWS
	LD	A,(PLUG_TOP_PAD_COUNT)
	ADD	A,8
	LD	HL,PLUG_VIS_ROWS
	ADD	A,(HL)
	LD	H,A
	PUSH	HL
	CALL	FORMAT_PLUGIN_FOOTER
	POP	HL
	CALL	PRINT_ABOUT_LINE_AT
	CALL	HOST_HIDE_CURSOR
	JP	PLUG_KEY_LOOP

;------------------------------------------------------------------------------
; REDRAW_SINGLE_SLOT_ROW: Redraw visible slot row A (0..15) in place
;------------------------------------------------------------------------------
REDRAW_SINGLE_SLOT_ROW:
	LD	B,A			; B = slot index
	LD	HL,PLUG_SCROLL_TOP
	SUB	(HL)			; A = slot - PLUG_SCROLL_TOP
	RET	C			; Guard: above viewport
	LD	HL,PLUG_VIS_ROWS
	CP	(HL)
	RET	NC			; Guard: below viewport
	LD	HL,PLUG_TOP_PAD_COUNT
	ADD	A,(HL)
	ADD	A,7
	LD	H,A			; H = 1-based terminal row
	PUSH	HL
	CALL	FORMAT_PLUGIN_SLOT_ROW
	POP	HL
	LD	DE,SCRATCH_BUF
	JP	PRINT_ABOUT_LINE_AT

;------------------------------------------------------------------------------
; UPDATE_PLUG_SCROLL: Keep SELECTED_SLOT inside [PLUG_SCROLL_TOP, +VIS_ROWS)
;------------------------------------------------------------------------------
UPDATE_PLUG_SCROLL:
	LD	A,(PLUG_VIS_ROWS)
	CP	16
	JR	C,UPS_8ROW
	XOR	A
	LD	(PLUG_SCROLL_TOP),A
	RET
UPS_8ROW:
	LD	A,(PLUG_SCROLL_TOP)
	LD	B,A
	LD	A,(SELECTED_SLOT)
	CP	B
	JR	NC,UPS_CHK_BOT
	LD	(PLUG_SCROLL_TOP),A
	JR	UPS_CLAMP_TOP
UPS_CHK_BOT:
	LD	C,A			; C = SELECTED_SLOT
	LD	A,B
	ADD	A,8			; A = PLUG_SCROLL_TOP + 8
	CP	C
	JR	Z,UPS_SCROLL_DN
	JR	NC,UPS_CLAMP_TOP
UPS_SCROLL_DN:
	LD	A,C
	SUB	7
	LD	(PLUG_SCROLL_TOP),A
UPS_CLAMP_TOP:
	LD	A,(PLUG_SCROLL_TOP)
	CP	9
	RET	C
	LD	A,8
	LD	(PLUG_SCROLL_TOP),A
	RET

PLUG_HANDLE_ESC:
	LD	BC,1000
PHE_WAIT:
	CALL	HOST_CHECK_KEY
	JR	NZ,PHE_GOT_BYTE
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,PHE_WAIT
	JP	PKL_EXIT

PHE_GOT_BYTE:
	CALL	HOST_GET_KEY
	CP	'['
	JR	Z,PHE_CSI
	CP	'O'
	JR	Z,PHE_CSI
	CALL	DRAIN_ESC_SEQUENCE
	JP	PLUG_KEY_LOOP

PHE_CSI:
	CALL	HOST_GET_KEY
	CP	'A'			; Up Arrow
	JP	Z,PLUG_PREV_SLOT
	CP	'B'			; Down Arrow
	JP	Z,PLUG_NEXT_SLOT
	CP	40H
	JR	C,PHE_CSI_DR
	CP	7FH
	JP	C,PLUG_KEY_LOOP		; Already CSI final byte
PHE_CSI_DR:
	CALL	DRAIN_ESC_CSI
	JP	PLUG_KEY_LOOP

PLUG_DO_ABOUT:
	LD	A,(SELECTED_SLOT)
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	JP	Z,PLUG_KEY_LOOP		; Empty slot

	; If selected slot is PLUGIN.PRL itself, display local about
	LD	A,(HOST_MGR_SLOT)
	LD	B,A
	LD	A,(SELECTED_SLOT)
	CP	B
	JR	NZ,PDA_CHECK_CAP
	CALL	DO_PLUGIN_ABOUT
	JP	DO_PLUG_REDRAW

PDA_CHECK_CAP:
	; Deferred dynamic slots (SLOT_STATE == 2) have CAPABILITIES == 0
	; until loaded on demand; dispatch Action 1 directly so SE.COM loads
	; and invokes the plugin's About dialog.
	LD	A,(HL)			; +22: SLOT_STATE
	CP	2
	JR	Z,PDA_HAS_ABOUT
	DEC	HL
	DEC	HL			; HL = offset +20 (Capabilities low byte)
	LD	A,(HL)
	BIT	4,A			; CAP_HAS_ABOUT (bit 4 = 0x10)
	JR	Z,PLUG_NO_ABOUT

PDA_HAS_ABOUT:
	LD	A,(SELECTED_SLOT)
	LD	C,1			; Action 1: About
	OR	A			; Clear Carry (CY=0)
	RET

PLUG_NO_ABOUT:
	LD	DE,STR_PLUG_NO_ABT_TITLE
	LD	HL,STR_PLUG_NO_ABT_MSG
	CALL	SHOW_ALERT_POPUP
	JP	DO_PLUG_REDRAW

PLUG_DO_CONFIG:
	LD	A,(SELECTED_SLOT)
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	JP	Z,PLUG_KEY_LOOP		; Empty slot

	; Deferred dynamic slots (SLOT_STATE == 2) have CAPABILITIES == 0
	; until loaded on demand; dispatch Action 2 directly so SE.COM loads
	; and invokes the plugin's Config dialog.
	CP	2
	JR	Z,PDC_HAS_CONFIG
	DEC	HL
	DEC	HL			; HL = offset +20 (Capabilities low byte)
	LD	A,(HL)
	BIT	5,A			; CAP_HAS_CONFIG (bit 5 = 0x20)
	JR	Z,PLUG_NO_CONFIG

PDC_HAS_CONFIG:
	LD	A,(SELECTED_SLOT)
	LD	C,2			; Action 2: Config
	OR	A			; Clear Carry (CY=0)
	RET

PLUG_NO_CONFIG:
	LD	DE,STR_PLUG_NO_CFG_TITLE
	LD	HL,STR_PLUG_NO_CFG_MSG
	CALL	SHOW_ALERT_POPUP
	JP	DO_PLUG_REDRAW

PKL_EXIT:
	XOR	A
	LD	(SELECTED_SLOT),A
	LD	(PLUG_SCROLL_TOP),A
	LD	(REOPEN_CTRL_P_IN_MGR),A
	SCF				; Carry = 1 (Exit / dismissed)
	RET

;------------------------------------------------------------------------------
; Render Full Plugin Manager Screen (Option A: 8-row scroll in 80x24, 16 in 40)
;------------------------------------------------------------------------------
RENDER_PLUGIN_SCREEN:
	CALL	HOST_HIDE_CURSOR
	LD	DE,STR_CLEAR_SCREEN
	CALL	HOST_PRINT_STR

	; Compute viewport height: 16 rows in 120x40 (>=32 rows), else 8 rows
	LD	A,(HOST_ROWS)
	CP	32
	JR	C,RPS_MODE_80X24
	LD	A,16
	LD	(PLUG_VIS_ROWS),A
	LD	A,24			; 8 fixed chrome + 16 slot rows
	LD	(PLUG_MENU_LINES_CUR),A
	XOR	A
	LD	(PLUG_SCROLL_TOP),A
	JR	RPS_CALC_PAD

RPS_MODE_80X24:
	LD	A,8
	LD	(PLUG_VIS_ROWS),A
	LD	A,16			; 8 fixed chrome + 8 visible rows
	LD	(PLUG_MENU_LINES_CUR),A
	CALL	UPDATE_PLUG_SCROLL

RPS_CALC_PAD:
	; Vertical top padding: ((HOST_ROWS - 1) - PLUG_MENU_LINES_CUR) / 2
	LD	A,(HOST_ROWS)
	DEC	A
	LD	HL,PLUG_MENU_LINES_CUR
	SUB	(HL)
	JR	Z,PLUG_NO_TOP_PAD
	JR	C,PLUG_NO_TOP_PAD
	SRL	A			; 3 in 80x24, 7 in 120x40
	JR	Z,PLUG_NO_TOP_PAD
	LD	(PLUG_TOP_PAD_COUNT),A
	LD	B,A
PLUG_TOP_PAD_LOOP:
	CALL	PRINT_TILDE_CRLF
	DJNZ	PLUG_TOP_PAD_LOOP
	JR	PLUG_CONTENT_START

PLUG_NO_TOP_PAD:
	XOR	A
	LD	(PLUG_TOP_PAD_COUNT),A

PLUG_CONTENT_START:
	; Row 1: Fixed centered Header
	LD	DE,STR_PLUG_TITLE
	CALL	PRINT_ABOUT_LINE

	; Row 2: Blank line
	CALL	PRINT_TILDE_CRLF

	; Row 3: System information line
	CALL	FORMAT_PLUGIN_SYS_LINE
	LD	DE,SCRATCH_BUF
	CALL	PRINT_ABOUT_LINE

	; Row 4: Blank line
	CALL	PRINT_TILDE_CRLF

	; Row 5: Table Header
	LD	DE,STR_PLUG_HDR
	CALL	PRINT_ABOUT_LINE

	; Row 6: Table Separator
	LD	DE,STR_PLUG_SEP
	CALL	PRINT_ABOUT_LINE

	; Slot rows: PLUG_SCROLL_TOP .. PLUG_SCROLL_TOP + PLUG_VIS_ROWS - 1
	LD	A,(PLUG_SCROLL_TOP)
	LD	B,A
	LD	A,(PLUG_VIS_ROWS)
	LD	C,A
RPS_ROW_LOOP:
	PUSH	BC
	CALL	FORMAT_PLUGIN_SLOT_ROW
	LD	DE,SCRATCH_BUF
	CALL	PRINT_ABOUT_LINE
	POP	BC
	INC	B
	DEC	C
	JR	NZ,RPS_ROW_LOOP

	; Blank line before footer
	CALL	PRINT_TILDE_CRLF

	; Centered Footer command summary line
	CALL	FORMAT_PLUGIN_FOOTER
	CALL	PRINT_ABOUT_LINE

	; Bottom padding: (HOST_ROWS-1) - PLUG_TOP_PAD_COUNT - PLUG_MENU_LINES
	LD	A,(HOST_ROWS)
	DEC	A
	LD	HL,PLUG_TOP_PAD_COUNT
	SUB	(HL)
	LD	HL,PLUG_MENU_LINES_CUR
	SUB	(HL)
	JR	Z,RPS_BOTTOM_DONE
	JR	C,RPS_BOTTOM_DONE
	LD	B,A
RPS_BOTTOM_LOOP:
	CALL	PRINT_TILDE_CRLF
	DJNZ	RPS_BOTTOM_LOOP

RPS_BOTTOM_DONE:
	; Row HOST_ROWS: Persistent Status bar
	CALL	HOST_RENDER_STATUS_BAR
	CALL	HOST_HIDE_CURSOR
	RET

LOCATE_STATUS_ROW:
	LD	A,(HOST_ROWS)
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE_RC
	RET

;------------------------------------------------------------------------------
; Format Footer Line for Selected Slot
;------------------------------------------------------------------------------
FORMAT_PLUGIN_FOOTER:
	LD	A,(SELECTED_SLOT)
	CALL	GET_SLOT_ENTRY_PTR
	LD	BC,22
	ADD	HL,BC
	LD	A,(HL)
	OR	A
	JR	NZ,FPF_LOADED

	; Slot empty
	LD	HL,STR_PLUG_CMDS_EMPTY
	JR	FPF_FINISH

FPF_LOADED:
	DEC	HL
	DEC	HL			; HL = offset +20 (Capabilities low byte)
	LD	A,(HL)
	BIT	4,A			; CAP_HAS_ABOUT
	JR	Z,FPF_NO_ABOUT

	BIT	5,A			; CAP_HAS_CONFIG
	JR	Z,FPF_ABOUT_ONLY

	LD	HL,STR_PLUG_CMDS_BOTH
	JR	FPF_FINISH

FPF_ABOUT_ONLY:
	LD	HL,STR_PLUG_CMDS_ABOUT
	JR	FPF_FINISH

FPF_NO_ABOUT:
	BIT	5,A			; CAP_HAS_CONFIG
	JR	Z,FPF_NEITHER
	LD	HL,STR_PLUG_CMDS_CONFIG
	JR	FPF_FINISH

FPF_NEITHER:
	LD	HL,STR_PLUG_CMDS_PLAIN

FPF_FINISH:
	PUSH	HL			; Preserve selected context string
	LD	DE,SCRATCH_BUF
	LD	HL,STR_PLUG_CMDS_PRE
	CALL	COPY_STR_Z
	POP	HL			; Restore selected context string
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	LD	DE,SCRATCH_BUF
	RET

;------------------------------------------------------------------------------
; Format System Info Line
;------------------------------------------------------------------------------
FORMAT_PLUGIN_SYS_LINE:
	LD	DE,SCRATCH_BUF
	LD	HL,STR_PLUG_SYS_PRE
	CALL	COPY_STR_Z

	; Scan registry for any active Far RAM bank and count loaded slots
	LD	B,0
	LD	C,0			; C = loaded count
	XOR	A
	LD	(FPSL_BANK_FOUND),A

FPSL_SCAN_LOOP:
	PUSH	BC
	LD	A,B
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; SLOT_STATE
	OR	A
	JR	Z,FPSL_NEXT_SLOT

	POP	BC
	INC	C			; loaded count++
	PUSH	BC

	INC	HL
	INC	HL			; HL = offset +24 (FAR_BANK)
	LD	A,(HL)
	OR	A
	JR	Z,FPSL_NEXT_SLOT
	CP	0FFH			; Skip unallocated DYNAMIC sentinel
	JR	Z,FPSL_NEXT_SLOT
	LD	(FPSL_BANK_FOUND),A

FPSL_NEXT_SLOT:
	POP	BC
	INC	B
	LD	A,B
	CP	16
	JR	NZ,FPSL_SCAN_LOOP

	LD	A,C
	LD	(FPSL_LOADED_CNT),A

	; Check if bank found
	LD	DE,SCRATCH_BUF+10	; after "Far RAM: ["
	LD	A,(FPSL_BANK_FOUND)
	OR	A
	JR	NZ,FPSL_HAS_BANK

	LD	HL,STR_PLUG_SYS_DYN
	CALL	COPY_STR_Z
	JR	FPSL_EMIT_COUNT

FPSL_HAS_BANK:
	LD	HL,STR_PLUG_SYS_BNK
	CALL	COPY_STR_Z
	LD	A,(FPSL_BANK_FOUND)
	CALL	FORMAT_HEX_BYTE_DE
	LD	HL,STR_PLUG_SYS_MID
	CALL	COPY_STR_Z

FPSL_EMIT_COUNT:
	LD	A,(FPSL_LOADED_CNT)
	CALL	EMIT_DEC_BYTE_DE
	LD	HL,STR_PLUG_SYS_POST
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; Format Slot Row B (0..15)
;------------------------------------------------------------------------------
FORMAT_PLUGIN_SLOT_ROW:
	LD	A,B
	CALL	GET_SLOT_ENTRY_PTR
	PUSH	HL

	LD	DE,SCRATCH_BUF
	LD	A,(SELECTED_SLOT)
	CP	B
	LD	A,' '
	JR	NZ,FPSR_NOT_SELECTED
	LD	A,'>'
FPSR_NOT_SELECTED:
	LD	(DE),A
	INC	DE
	LD	A,'['
	LD	(DE),A
	INC	DE
	LD	A,B
	CALL	EMIT_2DIG_DE
	LD	A,']'
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE

FPSR_SLOT_DONE:
	POP	HL
	PUSH	HL
	LD	BC,22
	ADD	HL,BC
	LD	A,(HL)
	OR	A
	JR	NZ,FPSR_LOADED

	POP	HL
	LD	HL,STR_PLUG_EMPTY_ROW
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

FPSR_LOADED:
	POP	HL
	PUSH	HL

	; Name (12 chars, NUL-terminated before +12 version bytes)
	LD	B,12
FPSR_NAME_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,FPSR_NAME_PAD
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	FPSR_NAME_LOOP
	JR	FPSR_NAME_DONE
FPSR_NAME_PAD:
	LD	A,' '
	LD	(DE),A
	INC	DE
	DJNZ	FPSR_NAME_PAD
FPSR_NAME_DONE:
	LD	A,' '
	LD	(DE),A
	INC	DE

	; Version (6 chars from slot +12..+15: MAJ, MIN, PAT, FLAGS) + 1 space
	POP	HL
	PUSH	HL
	CALL	EMIT_SLOT_VER_6_DE
	LD	A,' '
	LD	(DE),A
	INC	DE

	; Type: check +28 FILE_TYPE first (deferred), then +18 LOAD_ADDR
	POP	HL
	PUSH	HL
	LD	BC,28
	ADD	HL,BC
	LD	A,(HL)
	CP	'O'
	JR	Z,FPSR_TYPE_OVL
	POP	HL
	PUSH	HL
	LD	BC,18
	ADD	HL,BC
	LD	A,(HL)
	INC	HL
	OR	(HL)
	JR	NZ,FPSR_TYPE_OVL
	LD	HL,STR_PLUG_TYPE_PRL
	CALL	COPY_STR_Z
	JR	FPSR_TYPE_DONE
FPSR_TYPE_OVL:
	LD	HL,STR_PLUG_TYPE_OVL
	CALL	COPY_STR_Z
FPSR_TYPE_DONE:
	LD	A,' '
	LD	(DE),A
	INC	DE

	; Size
	POP	HL
	PUSH	HL
	LD	BC,16
	ADD	HL,BC
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	LD	L,C
	LD	H,B
	CALL	FORMAT_DEC_WORD_BUF
	LD	A,'B'
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE

	; Exec Mode
	POP	HL
	PUSH	HL
	LD	BC,23
	ADD	HL,BC
	LD	A,(HL)			; Offset +23: EXEC_MODE (0=TPA, 1=FAR)
	OR	A
	JR	NZ,FPSR_MODE_FAR_SZ
	LD	HL,STR_PLUG_MODE_TPA4
	CALL	COPY_STR_Z
	JR	FPSR_MODE_DONE
FPSR_MODE_FAR_SZ:
	INC	HL
	INC	HL
	INC	HL			; Offset +26: SIZE_CLASS
	LD	A,(HL)
	OR	A
	JR	NZ,FPSR_FAR_NOT_4K
	LD	HL,STR_PLUG_MODE_FAR4
	CALL	COPY_STR_Z
	JR	FPSR_MODE_DONE
FPSR_FAR_NOT_4K:
	CP	1
	JR	NZ,FPSR_FAR_NOT_8K
	LD	HL,STR_PLUG_MODE_FAR8
	CALL	COPY_STR_Z
	JR	FPSR_MODE_DONE
FPSR_FAR_NOT_8K:
	CP	2
	JR	NZ,FPSR_FAR_32K
	LD	HL,STR_PLUG_MODE_FAR16
	CALL	COPY_STR_Z
	JR	FPSR_MODE_DONE
FPSR_FAR_32K:
	LD	HL,STR_PLUG_MODE_FAR32
	CALL	COPY_STR_Z
FPSR_MODE_DONE:
	LD	A,' '
	LD	(DE),A
	INC	DE

	; Capabilities
	POP	HL
	PUSH	HL
	LD	BC,20
	ADD	HL,BC
	LD	A,(HL)
	BIT	3,A			; CAP_MODAL_UI
	JR	Z,FPSR_NOT_MODAL
	LD	HL,STR_CAP_MODAL_FAR
	CALL	COPY_STR_Z
	JR	FPSR_CAPS_DONE
FPSR_NOT_MODAL:
	BIT	2,A			; CAP_DOC_MUTATE
	JR	Z,FPSR_NOT_MUTATE
	LD	HL,STR_CAP_MUTATE_TPA
	CALL	COPY_STR_Z
	JR	FPSR_CAPS_DONE
FPSR_NOT_MUTATE:
	LD	HL,STR_CAP_DEFAULT
	CALL	COPY_STR_Z
FPSR_CAPS_DONE:
	LD	A,' '
	LD	(DE),A
	INC	DE

	; Status: [DYN] for deferred/dynamic, [RESIDENT] for resident slots
	POP	HL
	PUSH	HL
	LD	BC,22
	ADD	HL,BC
	LD	A,(HL)
	CP	2
	LD	HL,STR_PLUG_STAT_DYN
	JR	Z,FPSR_PRINT_STAT
	LD	HL,STR_PLUG_STAT_RESIDENT
FPSR_PRINT_STAT:
	CALL	COPY_STR_Z

	POP	HL
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; Prompt: Load Plugin via Host Open File UI (defaults newly added slot DYNAMIC)
;------------------------------------------------------------------------------
PROMPT_LOAD_PLUGIN:
	CALL	HOST_OPEN_PLUGIN_UI
	RET	C			; Cancelled -> retain selection
	LD	(SELECTED_SLOT),A	; Highlight newly loaded slot
	JP	CONVERT_SLOT_TO_DYNAMIC

;------------------------------------------------------------------------------
; Modal Pop-up: Confirmation to Unload Selected Slot
;------------------------------------------------------------------------------
CONFIRM_UNLOAD_SLOT:
	CALL	HOST_HIDE_CURSOR

	; Center 7-line dialog box vertically: ((HOST_ROWS - 7) / 2) + 1
	LD	A,(HOST_ROWS)
	SUB	7
	SRL	A
	INC	A
	LD	(POPUP_ROW),A

	; Center 50-col box horizontally: ((HOST_COLS - 50) / 2) + 1
	LD	A,(HOST_COLS)
	SUB	50
	SRL	A
	INC	A
	LD	(POPUP_COL),A

	; Line 1: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Line 2: Title
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_UNLOAD_TITLE
	CALL	HOST_PRINT_STR

	; Line 3: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Line 4: Description
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_UNLOAD_DESC
	CALL	HOST_PRINT_STR

	; Line 5: Confirmation prompt with slot number
	CALL	POPUP_LOCATE_NEXT
	CALL	FORMAT_UNLOAD_PROMPT
	LD	DE,SCRATCH_BUF
	CALL	HOST_PRINT_STR

	; Line 6: Instructions / Keys
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_UNLOAD_KEYS
	CALL	HOST_PRINT_STR

	; Line 7: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

CUS_KEY_LOOP:
	CALL	HOST_GET_KEY
	CP	27			; ESC
	JR	NZ,CUS_NOT_ESC
	CALL	WAIT_ESC_BYTE
	JR	Z,CUS_ESC_CANCEL	; Standalone ESC cancels
	CALL	DRAIN_ESC_AFTER_WAIT	; Swallow CSI/SS3 arrow/PgDn
	JR	CUS_KEY_LOOP
CUS_ESC_CANCEL:
	CALL	HOST_HIDE_CURSOR
	SCF				; Carry = 1 (cancelled)
	RET
CUS_NOT_ESC:
	CP	'y'
	JR	Z,CUS_CONFIRMED
	CP	'Y'
	JR	Z,CUS_CONFIRMED
	CP	13			; Enter confirms
	JR	Z,CUS_CONFIRMED
	CP	'n'
	JR	Z,CUS_CANCELLED
	CP	'N'
	JR	Z,CUS_CANCELLED
	JR	CUS_KEY_LOOP

CUS_CANCELLED:
	CALL	HOST_HIDE_CURSOR
	SCF				; Carry = 1 (cancelled)
	RET

CUS_CONFIRMED:
	CALL	HOST_HIDE_CURSOR
	LD	A,(SELECTED_SLOT)
	CALL	HOST_UNLOAD_SLOT
	OR	A			; Carry = 0 (unloaded)
	RET

FORMAT_UNLOAD_PROMPT:
	LD	DE,SCRATCH_BUF
	LD	HL,STR_UNLOAD_PROMPT_PRE
	CALL	COPY_STR_Z
	LD	A,(SELECTED_SLOT)
	CALL	EMIT_2DIG_DE
	LD	HL,STR_UNLOAD_PROMPT_POST
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

;==============================================================================
; Action 1: Context-Aware Pop-up Modal Subsystem
;==============================================================================
DO_CONTEXT_POPUP:
	CALL	INIT_HOST_API
	JP	C,INIT_ERR

DO_CONTEXT_POPUP_INTERNAL:
	; Reset match count
	XOR	A
	LD	(POPUP_MATCH_COUNT),A

	; Scan PLUGIN_REGISTRY slots 0..7
	LD	B,0
DCPP_SCAN_LOOP:
	; If slot B is HOST_MGR_SLOT, skip it!
	LD	A,(HOST_MGR_SLOT)
	CP	B
	JR	Z,DCPP_NEXT_SLOT

	LD	A,B
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; SLOT_STATE (0=free, 1=loaded, 2=dyn)
	OR	A
	JR	Z,DCPP_NEXT_SLOT
	CP	2
	JR	NZ,DCPP_CHK_CAPS
	; Deferred dynamic slot: visible in Editor (0), Splash (1),
	; Plugin Manager (4), Help (5), and About (6) contexts
	LD	A,(HOST_CONTEXT_ID)
	OR	A
	JR	Z,DCPP_RECORD_SLOT
	CP	1
	JR	Z,DCPP_RECORD_SLOT
	CP	PLUG_CTX_PLUGIN_MGR
	JR	Z,DCPP_RECORD_SLOT
	CP	PLUG_CTX_HELP
	JR	Z,DCPP_RECORD_SLOT
	CP	PLUG_CTX_ABOUT
	JR	Z,DCPP_RECORD_SLOT
	JR	DCPP_NEXT_SLOT
DCPP_CHK_CAPS:

	DEC	HL
	DEC	HL
	LD	C,(HL)			; C = Capabilities low byte (Offset +20)

	LD	A,(HOST_CONTEXT_ID)
	CP	0			; PLUG_CTX_EDITOR
	JR	NZ,DCPP_CHK_CONFIG
	; Editor screen: CAP_DOC_MUTATE (04h) or CAP_MODAL_UI (08h)
	LD	A,C
	AND	0CH
	JR	Z,DCPP_NEXT_SLOT
	JR	DCPP_RECORD_SLOT

DCPP_CHK_CONFIG:
	CP	2			; PLUG_CTX_CONFIG
	JR	NZ,DCPP_CHK_MEM
	; Config screen: CAP_HAS_CONFIG (20h)
	LD	A,C
	AND	20H
	JR	Z,DCPP_NEXT_SLOT
	JR	DCPP_RECORD_SLOT

DCPP_CHK_MEM:
	CP	3			; PLUG_CTX_MEM_INFO
	JR	NZ,DCPP_CHK_HELP
	; Mem Info screen: CAP_FAR_EXEC (02h)
	LD	A,C
	AND	02H
	JR	Z,DCPP_NEXT_SLOT
	JR	DCPP_RECORD_SLOT

DCPP_CHK_HELP:
	CP	PLUG_CTX_HELP
	JR	Z,DCPP_IS_HELP
	CP	PLUG_CTX_ABOUT
	JR	NZ,DCPP_RECORD_SLOT	; Splash (1) / Plugin Mgr (4) -> matches all
DCPP_IS_HELP:
	; Help / About screen: CAP_HAS_ABOUT (10h)
	LD	A,C
	AND	10H
	JR	Z,DCPP_NEXT_SLOT

DCPP_RECORD_SLOT:
	LD	A,(POPUP_MATCH_COUNT)
	LD	E,A
	LD	D,0
	LD	HL,POPUP_MATCH_SLOTS
	ADD	HL,DE
	LD	(HL),B
	INC	A
	LD	(POPUP_MATCH_COUNT),A

DCPP_NEXT_SLOT:
	INC	B
	LD	A,B
	CP	16
	JR	C,DCPP_SCAN_LOOP

	; Calculate layout coordinates
	; 1. POPUP_COL = ((HOST_COLS - 50) / 2) + 1
	LD	A,(HOST_COLS)
	SUB	50
	SRL	A
	INC	A
	LD	(POPUP_COL),A

	; 2. Visible rows cap: 16 in 120x40 (HOST_ROWS >= 32), else 8 (80x24)
	LD	B,8
	LD	A,(HOST_ROWS)
	CP	32
	JR	C,DCPP_MAX_OK
	LD	B,16
DCPP_MAX_OK:
	LD	A,(POPUP_MATCH_COUNT)
	CP	B
	JR	C,DCPP_VIS_OK
	LD	A,B
DCPP_VIS_OK:
	LD	(POPUP_VIS_ROWS),A
	; Total Lines: (VIS == 0) ? 6 : 6 + VIS
	OR	A
	JR	NZ,DCPP_HAS_LINES
	LD	A,6
	JR	DCPP_CALC_ROW
DCPP_HAS_LINES:
	ADD	A,6
DCPP_CALC_ROW:
	; POPUP_ROW = ((HOST_ROWS - TotalLines) / 2) + 1
	LD	B,A
	LD	A,(HOST_ROWS)
	SUB	B
	SRL	A
	INC	A
	LD	(POPUP_TOP_ROW),A
	LD	(POPUP_ROW),A

	XOR	A
	LD	(POPUP_SELECTED_INDEX),A
	LD	(POPUP_SCROLL_TOP),A

DCPP_DRAW_BOX:
	; Render Modal Box
	CALL	HOST_HIDE_CURSOR

	; Line 1: Top Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Line 2: Title Line
	CALL	GET_POPUP_TITLE_PTR
	CALL	PRINT_POPUP_BOXED_LINE

	; Line 3: Top Separator
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Lines 4..: Items or No Match Message
	LD	A,(POPUP_MATCH_COUNT)
	OR	A
	JR	NZ,DCPP_RENDER_ITEMS

	; No matches found
	LD	DE,STR_POPUP_NO_MATCH
	CALL	PRINT_POPUP_BOXED_LINE

	LD	DE,STR_POPUP_PROMPT_NOMATCH
	CALL	PRINT_POPUP_BOXED_LINE

	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

CPK_NOMATCH_KEY_LOOP:
	CALL	HOST_GET_KEY
	CP	27			; ESC
	JR	NZ,CPK_NM_NOT_ESC
	CALL	DRAIN_ESC_SEQUENCE
CPK_NM_NOT_ESC:
	JP	CPKL_DISMISS

DCPP_RENDER_ITEMS:
	; Keep POPUP_SELECTED_INDEX inside [POPUP_SCROLL_TOP, +POPUP_VIS_ROWS)
	LD	A,(POPUP_SCROLL_TOP)
	LD	B,A
	LD	A,(POPUP_SELECTED_INDEX)
	CP	B
	JR	NC,DRI_CHK_BOT
	LD	(POPUP_SCROLL_TOP),A
	JR	DRI_START
DRI_CHK_BOT:
	LD	C,A			; C = POPUP_SELECTED_INDEX
	LD	A,(POPUP_VIS_ROWS)
	ADD	A,B			; A = POPUP_SCROLL_TOP + POPUP_VIS_ROWS
	CP	C
	JR	Z,DRI_ADJ_DN
	JR	NC,DRI_START
DRI_ADJ_DN:
	LD	A,(POPUP_VIS_ROWS)
	DEC	A
	LD	B,A
	LD	A,C
	SUB	B
	LD	(POPUP_SCROLL_TOP),A
DRI_START:
	LD	A,(POPUP_SCROLL_TOP)
	LD	C,A			; C = match index
	LD	A,(POPUP_VIS_ROWS)
	LD	B,A			; B = remaining visible rows
DCPP_ITEM_LOOP:
	LD	E,C
	LD	D,0
	LD	HL,POPUP_MATCH_SLOTS
	ADD	HL,DE
	LD	A,(HL)			; A = slot number
	PUSH	BC
	CALL	RENDER_POPUP_ITEM_LINE
	POP	BC
	INC	C
	DJNZ	DCPP_ITEM_LOOP

	; Separator after items
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Prompt Line
	LD	DE,STR_POPUP_PROMPT_MATCH
	CALL	PRINT_POPUP_BOXED_LINE

	; Bottom Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

CPK_KEY_LOOP:
	CALL	HOST_GET_KEY
	CP	27			; ESC
	JP	Z,CPK_HANDLE_ESC

	CP	16			; Ctrl+P
	JP	Z,CPKL_DISMISS
	CP	17			; Ctrl+Q -> Dismiss
	JP	Z,CPKL_DISMISS
	CP	13			; Enter (Execute selected)
	JP	Z,CPK_EXECUTE_CURRENT

	; Lowercase to uppercase
	CP	'a'
	JR	C,CPKL_NOT_LOWER
	CP	'z'+1
	JR	NC,CPKL_NOT_LOWER
	SUB	32
CPKL_NOT_LOWER:
	CP	'Q'			; 'Q' -> Dismiss
	JP	Z,CPKL_DISMISS
	CP	'A'			; Action: About
	JP	Z,CPK_DO_ABOUT
	CP	'U'			; Action: Unload
	JP	Z,CPK_DO_UNLOAD

	; Digit '0'..'9' selection
	CP	'0'
	JR	C,CPK_KEY_LOOP
	CP	'9'+1
	JR	NC,CPK_KEY_LOOP

	SUB	'0'
	LD	C,A			; C = slot number
	LD	A,(POPUP_MATCH_COUNT)
	OR	A
	JP	Z,CPK_KEY_LOOP
	LD	B,A
	LD	HL,POPUP_MATCH_SLOTS
	LD	E,0			; E = match index
CPKL_CHK_SLOT:
	LD	A,(HL)
	CP	C
	JR	Z,CPKL_FOUND_SLOT_DIGIT
	INC	HL
	INC	E
	DJNZ	CPKL_CHK_SLOT
	JP	CPK_KEY_LOOP		; Digit not in match list -> ignore

CPKL_FOUND_SLOT_DIGIT:
	LD	A,E
	LD	(POPUP_SELECTED_INDEX),A
	JP	CPK_REDRAW

CPK_PREV_ITEM:
	LD	A,(POPUP_MATCH_COUNT)
	OR	A
	JP	Z,CPK_KEY_LOOP
	LD	B,A			; B = MATCH_COUNT
	LD	A,(POPUP_SELECTED_INDEX)
	OR	A
	JR	NZ,CPI_DEC
	LD	A,B			; Wrap to MATCH_COUNT
CPI_DEC:
	DEC	A
	LD	(POPUP_SELECTED_INDEX),A
	JP	CPK_REDRAW

CPK_NEXT_ITEM:
	LD	A,(POPUP_MATCH_COUNT)
	OR	A
	JP	Z,CPK_KEY_LOOP
	LD	B,A			; B = MATCH_COUNT
	LD	A,(POPUP_SELECTED_INDEX)
	INC	A
	CP	B
	JR	C,CPI_SET_NEXT
	XOR	A			; Wrap to 0
CPI_SET_NEXT:
	LD	(POPUP_SELECTED_INDEX),A
	JP	CPK_REDRAW

CPK_REDRAW:
	LD	A,(POPUP_TOP_ROW)
	LD	(POPUP_ROW),A
	JP	DCPP_DRAW_BOX

CPK_EXECUTE_CURRENT:
	LD	A,(POPUP_MATCH_COUNT)
	OR	A
	JP	Z,CPK_KEY_LOOP
	LD	A,(POPUP_SELECTED_INDEX)
	LD	E,A
	LD	D,0
	LD	HL,POPUP_MATCH_SLOTS
	ADD	HL,DE
	LD	C,(HL)			; C = slot number
	JP	CPKL_FOUND_MATCH

CPKL_DISMISS:
	SCF				; Carry = 1 (dismissed)
	RET

CPK_HANDLE_ESC:
	LD	BC,1000
CPHE_WAIT:
	CALL	HOST_CHECK_KEY
	JR	NZ,CPHE_GOT_BYTE
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,CPHE_WAIT
	JP	CPKL_DISMISS

CPHE_GOT_BYTE:
	CALL	HOST_GET_KEY
	CP	'['
	JR	Z,CPHE_CSI
	CP	'O'
	JR	Z,CPHE_CSI
	CALL	DRAIN_ESC_SEQUENCE
	JP	CPK_KEY_LOOP

CPHE_CSI:
	CALL	HOST_GET_KEY
	CP	'A'			; Up Arrow
	JP	Z,CPK_PREV_ITEM
	CP	'B'			; Down Arrow
	JP	Z,CPK_NEXT_ITEM
	CP	40H
	JR	C,CPHE_CSI_DR
	CP	7FH
	JP	C,CPK_KEY_LOOP		; Already CSI final byte
CPHE_CSI_DR:
	CALL	DRAIN_ESC_CSI
	JP	CPK_KEY_LOOP

CPKL_FOUND_MATCH:
	; Slot C selected! Determine Action Index (0, 1, or 2)
	LD	A,C
	PUSH	AF			; Save slot number
	LD	A,(HOST_CONTEXT_ID)
	CP	PLUG_CTX_CONFIG
	JR	NZ,CPEF_NOT_CONFIG
	LD	C,2			; Action 2: Config
	JR	CPEF_RETURN
CPEF_NOT_CONFIG:
	CP	PLUG_CTX_HELP
	JR	Z,CPEF_DO_ABOUT
	CP	PLUG_CTX_ABOUT
	JR	NZ,CPEF_NOT_ABOUT
CPEF_DO_ABOUT:
	LD	C,1			; Action 1: About
	JR	CPEF_RETURN
CPEF_NOT_ABOUT:
	LD	C,0			; Action 0: Main Execution
CPEF_RETURN:
	POP	AF			; A = slot number
	OR	A			; Clear Carry (CY=0)
	RET

;------------------------------------------------------------------------------
; CPK_DO_ABOUT:
; Spawn About child dialog from Ctrl+P context pop-up.
; Hides parent pop-up first, displays About, and restores parent pop-up.
;------------------------------------------------------------------------------
CPK_DO_ABOUT:
	LD	A,(POPUP_MATCH_COUNT)
	OR	A
	JP	Z,CPK_KEY_LOOP

	LD	A,(POPUP_SELECTED_INDEX)
	LD	E,A
	LD	D,0
	LD	HL,POPUP_MATCH_SLOTS
	ADD	HL,DE
	LD	A,(HL)			; A = slot number
	LD	(SELECTED_SLOT),A

	; Check if selected slot is HOST_MGR_SLOT
	LD	B,A
	LD	A,(HOST_MGR_SLOT)
	CP	B
	JR	Z,CDA_MGR_ABOUT

	; Allow deferred dynamic slots (SLOT_STATE == 2) to load on demand,
	; otherwise require CAP_HAS_ABOUT (bit 4 of offset +20).
	LD	A,(SELECTED_SLOT)
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,22
	ADD	HL,DE
	LD	A,(HL)			; +22: SLOT_STATE
	CP	2
	JR	Z,CDA_HAS_ABOUT
	DEC	HL
	DEC	HL
	LD	A,(HL)			; +20: CAPABILITIES low byte
	BIT	4,A			; CAP_HAS_ABOUT (10h)
	JR	Z,CDA_ALERT_NO_ABOUT

CDA_HAS_ABOUT:
	; Plugin has About dialog (or deferred dynamic load)
	; Hide parent pop-up before spawning child pop-up
	CALL	POPUP_HIDE_PARENT

	LD	A,(HOST_CONTEXT_ID)
	CP	PLUG_CTX_PLUGIN_MGR
	JR	Z,CDA_IN_MGR

	; On Host screen: return Action 1 (About) to Host DCPP_LOOP
	LD	A,(SELECTED_SLOT)
	LD	C,1
	OR	A			; Carry = 0
	RET

CDA_IN_MGR:
	; Inside Plugin Manager: return A=slot, C=1 to Host DPS_LOOP
	LD	A,1
	LD	(REOPEN_CTRL_P_IN_MGR),A
	LD	A,(SELECTED_SLOT)
	LD	C,1
	OR	A			; Carry = 0
	RET

CDA_MGR_ABOUT:
	; Step 1: Hide parent pop-up first
	CALL	POPUP_HIDE_PARENT
	; Step 2: Render child About pop-up (DO_PLUGIN_ABOUT at line 1604)
	CALL	DO_PLUGIN_ABOUT
	; Step 3: Clear child pop-up by redrawing base screen
	CALL	POPUP_HIDE_PARENT
	; Step 4: Redraw parent pop-up upon dismissal
	JP	CPK_REDRAW

CDA_ALERT_NO_ABOUT:
	; Step 1: Hide parent pop-up first
	CALL	POPUP_HIDE_PARENT
	; Step 2: Render alert modal pop-up
	LD	DE,STR_PLUG_NO_ABT_TITLE
	LD	HL,STR_PLUG_NO_ABT_MSG
	CALL	SHOW_ALERT_POPUP
	; Step 3: Clear child pop-up by redrawing base screen
	CALL	POPUP_HIDE_PARENT
	; Step 4: Redraw parent pop-up upon dismissal
	JP	CPK_REDRAW

;------------------------------------------------------------------------------
; CPK_DO_UNLOAD:
; Spawn CONFIRM_UNLOAD_SLOT child modal from Ctrl+P context pop-up.
; Hides parent pop-up first, displays child, and restores parent pop-up.
;------------------------------------------------------------------------------
CPK_DO_UNLOAD:
	LD	A,(POPUP_MATCH_COUNT)
	OR	A
	JP	Z,CPK_KEY_LOOP

	LD	A,(POPUP_SELECTED_INDEX)
	LD	E,A
	LD	D,0
	LD	HL,POPUP_MATCH_SLOTS
	ADD	HL,DE
	LD	A,(HL)			; A = slot number
	LD	(SELECTED_SLOT),A

	; Step 1: Hide parent pop-up first by redrawing base screen
	CALL	POPUP_HIDE_PARENT

	; Step 2: Spawn child CONFIRM_UNLOAD_SLOT pop-up (line 962)
	CALL	CONFIRM_UNLOAD_SLOT

	; Step 3: Clear child pop-up by redrawing base screen
	CALL	POPUP_HIDE_PARENT

	; Step 4: Redraw parent pop-up upon dismissal of child pop-up
	; Re-enter DO_CONTEXT_POPUP_INTERNAL to rescan slots
	JP	DO_CONTEXT_POPUP_INTERNAL

;------------------------------------------------------------------------------
; POPUP_HIDE_PARENT:
; Redraws base screen to completely erase parent pop-up from terminal display.
;------------------------------------------------------------------------------
POPUP_HIDE_PARENT:
	LD	A,(HOST_CONTEXT_ID)
	CP	PLUG_CTX_PLUGIN_MGR
	JR	NZ,PHP_HOST_BASE
	CALL	RENDER_PLUGIN_SCREEN
	RET
PHP_HOST_BASE:
	CALL	HOST_REDRAW_BASE
	RET

;------------------------------------------------------------------------------
; IS_SLOT_MODAL_ACTION:
; Check if slot in B with action in C is a modal action.
; Returns: NZ if modal, Z if non-modal. Preserves: B, C.
;------------------------------------------------------------------------------
IS_SLOT_MODAL_ACTION:
	LD	A,C
	OR	A
	RET	NZ			; C != 0 (About or Config) -> Modal
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A,B			; B = slot number
	CALL	GET_SLOT_ENTRY_PTR
	LD	DE,20			; Offset +20: Capabilities low byte
	ADD	HL,DE
	LD	A,(HL)
	AND	08H			; CAP_MODAL_UI (08h)
	POP	HL
	POP	DE
	POP	BC
	RET

POPUP_LOCATE_NEXT:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A,(POPUP_ROW)
	LD	H,A
	LD	A,(POPUP_COL)
	LD	L,A
	CALL	HOST_LOCATE_RC
	LD	HL,POPUP_ROW
	INC	(HL)
	POP	HL
	POP	DE
	POP	BC
	RET

PRINT_POPUP_BOXED_LINE:
	CALL	POPUP_LOCATE_NEXT
	LD	A,'|'
	CALL	HOST_PUTC
	CALL	HOST_PRINT_STR
	LD	A,'|'
	JP	HOST_PUTC

GET_POPUP_TITLE_PTR:
	LD	A,(HOST_CONTEXT_ID)
	CP	PLUG_CTX_EDITOR
	JR	NZ,GPTP_NOT_EDITOR
	LD	DE,STR_TITLE_EDITOR
	RET
GPTP_NOT_EDITOR:
	CP	PLUG_CTX_SPLASH
	JR	NZ,GPTP_NOT_SPLASH
	LD	DE,STR_TITLE_SPLASH
	RET
GPTP_NOT_SPLASH:
	CP	PLUG_CTX_CONFIG
	JR	NZ,GPTP_NOT_CONFIG
	LD	DE,STR_TITLE_CONFIG
	RET
GPTP_NOT_CONFIG:
	CP	PLUG_CTX_MEM_INFO
	JR	NZ,GPTP_NOT_MEM
	LD	DE,STR_TITLE_MEM_INFO
	RET
GPTP_NOT_MEM:
	CP	PLUG_CTX_HELP
	JR	Z,GPTP_HELP
	CP	PLUG_CTX_ABOUT
	JR	Z,GPTP_HELP
	LD	DE,STR_TITLE_PLUGIN_MGR
	RET
GPTP_HELP:
	LD	DE,STR_TITLE_HELP
	RET

RENDER_POPUP_ITEM_LINE:
	LD	(POPUP_SLOT_SAVED),A	; Slot number (0..7)
	CALL	GET_SLOT_ENTRY_PTR
	PUSH	HL			; Save registry entry pointer

	LD	DE,SCRATCH_BUF

	; 1. Write selection cursor or space: '>' or ' '
	LD	A,(POPUP_SELECTED_INDEX)
	CP	C
	LD	A,' '
	JR	NZ,RPIL_NOT_SEL
	LD	A,'>'
RPIL_NOT_SEL:
	LD	(DE),A
	INC	DE
	LD	A,'['
	LD	(DE),A
	INC	DE

	; 2. Write 2-digit slot number (00..15)
	LD	A,(POPUP_SLOT_SAVED)
	CALL	EMIT_2DIG_DE

	; 3. Write "] "
	LD	A,']'
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE

	; 4. Copy Plugin Name (11 characters, padded with spaces)
	POP	HL
	PUSH	HL
	LD	B,11
RPIL_NAME_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,RPIL_NAME_PAD
	CP	' '
	JR	Z,RPIL_NAME_PAD
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	RPIL_NAME_LOOP
	JR	RPIL_NAME_DONE
RPIL_NAME_PAD:
	LD	A,' '
RPIL_PAD_L:
	LD	(DE),A
	INC	DE
	DJNZ	RPIL_PAD_L
RPIL_NAME_DONE:
	LD	A,' '
	LD	(DE),A
	INC	DE

	; 5. Description (29 characters)
	POP	IY			; IY = entry pointer
	CALL	GET_ITEM_DESC_PTR	; Returns HL = pointer to 29-char string
	LD	B,29
RPIL_DESC_LOOP:
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	RPIL_DESC_LOOP

	; 6. Space at end
	LD	A,' '
	LD	(DE),A
	INC	DE

	; 7. Terminate string with 0
	XOR	A
	LD	(DE),A

	; 8. Print formatted line boxed with '|' on each side
	LD	DE,SCRATCH_BUF
	JP	PRINT_POPUP_BOXED_LINE

GET_ITEM_DESC_PTR:
	LD	A,(IY+22)		; SLOT_STATE
	CP	2
	JR	NZ,GIDP_NOT_DEFERRED
	LD	HL,STR_DESC_DYNAMIC
	RET
GIDP_NOT_DEFERRED:
	LD	A,(HOST_CONTEXT_ID)
	CP	PLUG_CTX_CONFIG
	JR	NZ,GIDP_NOT_CONFIG
	LD	HL,STR_DESC_CONFIG
	RET
GIDP_NOT_CONFIG:
	CP	PLUG_CTX_HELP
	JR	Z,GIDP_ABOUT
	CP	PLUG_CTX_ABOUT
	JR	NZ,GIDP_NOT_ABOUT
GIDP_ABOUT:
	LD	HL,STR_DESC_ABOUT
	RET
GIDP_NOT_ABOUT:
	CP	PLUG_CTX_MEM_INFO
	JR	NZ,GIDP_NOT_MEM
	LD	HL,STR_DESC_FAR
	RET
GIDP_NOT_MEM:
	; For Editor, Splash, and Plugin Mgr, choose description based on capabilities
	LD	A,(IY+20)		; Capabilities low byte
	AND	04H			; CAP_DOC_MUTATE
	JR	Z,GIDP_CHECK_MODAL
	LD	HL,STR_DESC_MUTATE
	RET
GIDP_CHECK_MODAL:
	LD	A,(IY+20)
	AND	08H			; CAP_MODAL_UI
	JR	Z,GIDP_CHECK_FAR
	LD	HL,STR_DESC_MODAL
	RET
GIDP_CHECK_FAR:
	LD	A,(IY+20)
	AND	02H			; CAP_FAR_EXEC
	JR	Z,GIDP_TOOL
	LD	HL,STR_DESC_FAR
	RET
GIDP_TOOL:
	LD	HL,STR_DESC_TOOL
	RET

;==============================================================================
; Action 2: Plugin Manager Modal About Dialog
;==============================================================================
DO_PLUGIN_ABOUT:
	CALL	INIT_HOST_API
	JP	C,INIT_ERR

	CALL	HOST_HIDE_CURSOR

	; Center 9-line dialog box vertically: ((HOST_ROWS - 9) / 2) + 1
	LD	A,(HOST_ROWS)
	SUB	9
	SRL	A
	INC	A
	LD	(POPUP_ROW),A

	; Center 50-col box horizontally: ((HOST_COLS - 50) / 2) + 1
	LD	A,(HOST_COLS)
	SUB	50
	SRL	A
	INC	A
	LD	(POPUP_COL),A

	LD	HL,ABT_LINES_TABLE
	LD	B,9
DPA_LOOP:
	PUSH	BC
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	INC	HL
	PUSH	HL
	CALL	POPUP_LOCATE_NEXT
	CALL	HOST_PRINT_STR
	POP	HL
	POP	BC
	DJNZ	DPA_LOOP

	CALL	HOST_GET_KEY
	CP	27
	CALL	Z,DRAIN_ESC_SEQUENCE

	XOR	A
	OR	A			; A = 0, Carry = 0
	RET

ABT_LINES_TABLE:
	DW	STR_POPUP_BORDER
	DW	STR_ABT_LINE1
	DW	STR_POPUP_BORDER
	DW	STR_ABT_LINE2
	DW	STR_ABT_LINE3
	DW	STR_ABT_LINE4
	DW	STR_POPUP_BORDER
	DW	STR_ABT_LINE5
	DW	STR_POPUP_BORDER

STR_ABT_LINE1:	DB	"|   SE.COM Far RAM Plugin Manager (PLUGIN.PRL)   |", 0
STR_ABT_LINE2:
	DB	"|          Version: v"
	INCLUDE	"ver_gen/ver_plugin.inc"
	DB	"("
	INCLUDE	"ver_gen/date_plugin.inc"
	DB	")          |", 0
STR_ABT_LINE3:	DB	"|   Mode   : 16KB Far RAM Modular Plugin (PRL)    |", 0
STR_ABT_LINE4:	DB	"|  Role   : Dynamic Slot Management & Pop-up UI  |", 0
STR_ABT_LINE5:	DB	"|           Press any key to continue            |", 0

;==============================================================================
; Modal Pop-up: Save Plugin Configuration Confirmation
;==============================================================================
SHOW_SAVE_CFG_POPUP:
	PUSH	AF			; Preserve Carry flag (save status)

	CALL	HOST_HIDE_CURSOR

	; Center 7-line dialog box vertically: ((HOST_ROWS - 7) / 2) + 1
	LD	A,(HOST_ROWS)
	SUB	7
	SRL	A
	INC	A
	LD	(POPUP_ROW),A

	; Center 50-col box horizontally: ((HOST_COLS - 50) / 2) + 1
	LD	A,(HOST_COLS)
	SUB	50
	SRL	A
	INC	A
	LD	(POPUP_COL),A

	; Line 1: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Line 2: Title
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_SAVE_CFG_TITLE
	CALL	HOST_PRINT_STR

	; Line 3: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Line 4: Blank line
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_SAVE_CFG_BLANK
	CALL	HOST_PRINT_STR

	; Line 5: Result status
	CALL	POPUP_LOCATE_NEXT
	POP	AF			; Restore Carry
	JR	C,SSCP_ERR
	LD	DE,STR_SAVE_CFG_OK
	JR	SSCP_PRINT_MSG
SSCP_ERR:
	LD	DE,STR_SAVE_CFG_FAIL
SSCP_PRINT_MSG:
	CALL	HOST_PRINT_STR

	; Line 6: Instructions / Prompt
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_SAVE_CFG_KEY
	CALL	HOST_PRINT_STR

	; Line 7: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Wait for keypress to dismiss (PKL_DO_S drains ESC tail if A == 27)
	CALL	HOST_GET_KEY
	RET

;------------------------------------------------------------------------------
; SHOW_ALERT_POPUP:
; Render centered 50x7 Tier 2 alert modal pop-up; wait for any key to dismiss.
; Input: DE = Title string (50 cols), HL = Msg string (50 cols)
; Preserves: none
;------------------------------------------------------------------------------
SHOW_ALERT_POPUP:
	PUSH	HL			; Save Msg pointer
	PUSH	DE			; Save Title pointer

	CALL	HOST_HIDE_CURSOR

	; Center 7-line dialog box vertically: ((HOST_ROWS - 7) / 2) + 1
	LD	A,(HOST_ROWS)
	SUB	7
	SRL	A
	INC	A
	LD	(POPUP_ROW),A

	; Center 50-col box horizontally: ((HOST_COLS - 50) / 2) + 1
	LD	A,(HOST_COLS)
	SUB	50
	SRL	A
	INC	A
	LD	(POPUP_COL),A

	; Line 1: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Line 2: Title
	CALL	POPUP_LOCATE_NEXT
	POP	DE			; DE = Title
	CALL	HOST_PRINT_STR

	; Line 3: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Line 4: Blank line
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_SAVE_CFG_BLANK
	CALL	HOST_PRINT_STR

	; Line 5: Msg
	CALL	POPUP_LOCATE_NEXT
	POP	DE			; DE = Msg
	CALL	HOST_PRINT_STR

	; Line 6: Instructions
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_SAVE_CFG_KEY
	CALL	HOST_PRINT_STR

	; Line 7: Border
	CALL	POPUP_LOCATE_NEXT
	LD	DE,STR_POPUP_BORDER
	CALL	HOST_PRINT_STR

	; Wait for keypress to dismiss
	CALL	HOST_GET_KEY
	CP	27
	JR	NZ,SAP_NOT_ESC
	CALL	DRAIN_ESC_SEQUENCE
SAP_NOT_ESC:
	RET

;==============================================================================
; Helper Routines & String Formatting
;==============================================================================

INIT_HOST_API:
	; Verify Host API Magic "SE" (check IX or IY)
	LD	A,(IX+0)
	CP	'S'
	JR	Z,IHA_OK
	PUSH	IY
	POP	IX
	LD	A,(IX+0)
	CP	'S'
	JR	NZ,INIT_ERR
IHA_OK:
	LD	A,(IX+1)
	CP	'E'
	JR	NZ,INIT_ERR

	LD	(HOST_API_PTR),IX

	; Calculate vector for HOST_LOCATE_RC trampoline (IX + 52)
	PUSH	IX
	POP	HL
	LD	BC,52
	ADD	HL,BC
	LD	(VEC_LOCATE_RC),HL

	; Pointer to PLUGIN_REGISTRY (256 bytes) at IX+44
	LD	L,(IX+44)
	LD	H,(IX+45)
	LD	(HOST_REGISTRY_PTR),HL

	; Screen geometry and context
	LD	A,(IX+14)
	LD	(HOST_COLS),A
	LD	A,(IX+15)
	LD	(HOST_CONTEXT_ID),A
	LD	A,(IX+16)
	LD	(HOST_ROWS),A
	LD	A,(IX+17)
	LD	(HOST_MGR_SLOT),A

	OR	A			; Carry = 0
	RET

INIT_ERR:
	SCF				; Carry = 1
	RET

; Get pointer to slot entry A (0..15) in PLUGIN_REGISTRY
; Returns HL = pointer to 32-byte slot record
GET_SLOT_ENTRY_PTR:
	AND	0FH
	LD	L,A
	LD	H,0
	ADD	HL,HL			; *2
	ADD	HL,HL			; *4
	ADD	HL,HL			; *8
	ADD	HL,HL			; *16
	ADD	HL,HL			; *32
	LD	DE,(HOST_REGISTRY_PTR)
	ADD	HL,DE
	RET

; Emit unsigned byte A (0..99) in decimal to (DE), advancing DE
; Emit 6-char left-aligned plugin version from slot entry HL (+12..+15) to (DE)
; Layout at HL+12: +12=MAJ, +13=MIN, +14=PAT, +15=FLAGS (bit 0 = version valid)
EMIT_SLOT_VER_6_DE:
	PUSH	BC
	PUSH	HL
	LD	BC,15
	ADD	HL,BC
	LD	A,(HL)			; +15: VER_FLAGS
	BIT	0,A
	JR	NZ,ESVD_VALID
	LD	A,'-'
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	LD	B,4
	JR	ESVD_PAD
ESVD_VALID:
	POP	HL
	PUSH	HL
	LD	BC,12
	ADD	HL,BC			; HL -> +12 (MAJ)
	LD	B,6			; Remaining width budget (6 chars)
	LD	A,(HL)
	CALL	ESVD_EMIT_U8
	LD	A,'.'
	CALL	ESVD_EMIT_CH
	INC	HL
	LD	A,(HL)
	CALL	ESVD_EMIT_U8
	LD	A,'.'
	CALL	ESVD_EMIT_CH
	INC	HL
	LD	A,(HL)
	CALL	ESVD_EMIT_U8
ESVD_PAD:
	LD	A,B
	OR	A
	JR	Z,ESVD_DONE
	LD	A,' '
	LD	(DE),A
	INC	DE
	DEC	B
	JR	ESVD_PAD
ESVD_DONE:
	POP	HL
	POP	BC
	RET

; Emit single char A into (DE) if B > 0, decrementing B
ESVD_EMIT_CH:
	PUSH	AF
	LD	A,B
	OR	A
	JR	Z,ESVD_CH_SKIP
	POP	AF
	LD	(DE),A
	INC	DE
	DEC	B
	RET
ESVD_CH_SKIP:
	POP	AF
	RET

; Emit unsigned byte A (0..255) as decimal into (DE), bounded by B
ESVD_EMIT_U8:
	PUSH	HL
	LD	L,0			; L = emitted flag
	LD	H,'0'
ESVD_U8_HUND:
	CP	100
	JR	C,ESVD_U8_HUND_OUT
	SUB	100
	INC	H
	JR	ESVD_U8_HUND
ESVD_U8_HUND_OUT:
	PUSH	AF
	LD	A,H
	CP	'0'
	JR	Z,ESVD_U8_TENS_INIT
	LD	L,1
	CALL	ESVD_EMIT_CH
ESVD_U8_TENS_INIT:
	POP	AF
	LD	H,'0'
ESVD_U8_TENS:
	CP	10
	JR	C,ESVD_U8_TENS_OUT
	SUB	10
	INC	H
	JR	ESVD_U8_TENS
ESVD_U8_TENS_OUT:
	PUSH	AF
	LD	A,H
	CP	'0'
	JR	NZ,ESVD_U8_TENS_EMIT
	LD	A,L
	OR	A
	JR	Z,ESVD_U8_ONES
	LD	A,'0'
ESVD_U8_TENS_EMIT:
	CALL	ESVD_EMIT_CH
ESVD_U8_ONES:
	POP	AF
	ADD	A,'0'
	CALL	ESVD_EMIT_CH
	POP	HL
	RET

EMIT_DEC_BYTE_DE:
	CP	10
	JR	C,EDB_ONES
	PUSH	BC
	LD	B,'0'
EDB_TENS:
	SUB	10
	INC	B
	CP	10
	JR	NC,EDB_TENS
	EX	AF,AF'
	LD	A,B
	LD	(DE),A
	INC	DE
	EX	AF,AF'
	POP	BC
EDB_ONES:
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	RET

; Emit 2-digit zero-padded decimal byte A (00..99) to (DE), advancing DE
EMIT_2DIG_DE:
	PUSH	BC
	LD	B,'0'
E2D_TENS:
	CP	10
	JR	C,E2D_OUT
	SUB	10
	INC	B
	JR	E2D_TENS
E2D_OUT:
	EX	AF,AF'
	LD	A,B
	LD	(DE),A
	INC	DE
	EX	AF,AF'
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	POP	BC
	RET

; PRINT_ABOUT_LINE_CORE: Print '~' and center string at DE horizontally
PRINT_ABOUT_LINE_CORE:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL

	PUSH	DE
	POP	HL
	LD	B,0
PALC_LEN:
	LD	A,(HL)
	OR	A
	JR	Z,PALC_LEN_DONE
	CP	'$'
	JR	Z,PALC_LEN_DONE
	INC	HL
	INC	B
	JR	PALC_LEN
PALC_LEN_DONE:
	LD	A,'~'
	CALL	HOST_PUTC

	LD	A,(HOST_COLS)
	DEC	A			; Columns remaining after '~'
	SUB	B			; Subtract length in B
	JR	C,PALC_NO_PAD
	SRL	A
	JR	Z,PALC_NO_PAD
	LD	B,A
PALC_PAD_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PALC_PAD_LOOP

PALC_NO_PAD:
	CALL	HOST_PRINT_STR

	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

; PRINT_ABOUT_LINE: Print '~', center string at DE horizontally, then CRLF
PRINT_ABOUT_LINE:
	CALL	PRINT_ABOUT_LINE_CORE
	PUSH	AF
	LD	A,13
	CALL	HOST_PUTC
	LD	A,10
	CALL	HOST_PUTC
	POP	AF
	RET

; PRINT_ABOUT_LINE_AT: Position at (row H, col 1), print centered DE + ESC[K
PRINT_ABOUT_LINE_AT:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	DE
	LD	L,1
	CALL	HOST_LOCATE_RC
	POP	DE
	CALL	PRINT_ABOUT_LINE_CORE
	LD	DE,STR_CLEAR_EOL
	CALL	HOST_PRINT_STR
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

PRINT_TILDE_CRLF:
	LD	A,'~'
	CALL	HOST_PUTC
	LD	A,13
	CALL	HOST_PUTC
	LD	A,10
	JP	HOST_PUTC

FORMAT_DEC_WORD_BUF:
	PUSH	BC
	PUSH	HL
	XOR	A
	LD	(FMT_LEAD_ZERO),A
	LD	BC,-10000
	CALL	FMT_DW_DIG
	LD	BC,-1000
	CALL	FMT_DW_DIG
	LD	BC,-100
	CALL	FMT_DW_DIG
	LD	BC,-10
	CALL	FMT_DW_DIG
	LD	A,L
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	POP	HL
	POP	BC
	RET

FMT_DW_DIG:
	LD	A,'0'-1
FMT_DW_LOOP:
	INC	A
	ADD	HL,BC
	JR	C,FMT_DW_LOOP
	SBC	HL,BC
	PUSH	AF
	LD	A,(FMT_LEAD_ZERO)
	OR	A
	JR	NZ,FDW_EMIT_DIG
	POP	AF
	CP	'0'
	JR	Z,FDW_EMIT_SPACE
	PUSH	AF
	LD	A,1
	LD	(FMT_LEAD_ZERO),A
FDW_EMIT_DIG:
	POP	AF
	LD	(DE),A
	INC	DE
	RET
FDW_EMIT_SPACE:
	LD	A,' '
	LD	(DE),A
	INC	DE
	RET

FORMAT_HEX_BYTE_DE:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	NIBBLE_TO_HEX
	LD	(DE),A
	INC	DE
	POP	AF
	CALL	NIBBLE_TO_HEX
	LD	(DE),A
	INC	DE
	RET

NIBBLE_TO_HEX:
	AND	0FH
	ADD	A,'0'
	CP	'9'+1
	RET	C
	ADD	A,7
	RET

COPY_STR_Z:
	LD	A,(HL)
	OR	A
	RET	Z
	LD	(DE),A
	INC	HL
	INC	DE
	JR	COPY_STR_Z

; Wait up to ~35 ms (BC=600 Far-trampoline polls) for next escape byte.
; Returns NZ if a byte is ready, Z if timed out.
WAIT_ESC_BYTE:
	LD	BC,600
WEB_LP:
	CALL	HOST_CHECK_KEY
	RET	NZ
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,WEB_LP
	RET

; Drain remaining CSI ('[' .. 0x40..0x7E) or SS3 ('O' + 1B) sequence
; bytes across ~35 ms inter-byte UART jitter windows.
DRAIN_ESC_SEQUENCE:
	CALL	WAIT_ESC_BYTE
	RET	Z
DRAIN_ESC_AFTER_WAIT:
	CALL	HOST_GET_KEY
	CP	'['
	JR	Z,DRAIN_ESC_CSI
	CP	'O'
	JR	NZ,DES_NON_CSI
	CALL	WAIT_ESC_BYTE
	RET	Z
	JP	HOST_GET_KEY
DRAIN_ESC_CSI:
	LD	B,16
DES_CSI_LP:
	PUSH	BC
	CALL	WAIT_ESC_BYTE
	POP	BC
	RET	Z
	CALL	HOST_GET_KEY
	CP	40H
	JR	C,DES_CSI_NX
	CP	7FH
	RET	C			; Final CSI byte (0x40..0x7E)
DES_CSI_NX:
	DJNZ	DES_CSI_LP
	RET
DES_NON_CSI:
	CP	40H
	JR	C,DRAIN_ESC_CSI
	RET

;------------------------------------------------------------------------------
; Host API Trampoline Wrappers (via HOST_API_PTR in Upper Common RAM)
;------------------------------------------------------------------------------
HOST_PUTC:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,24			; Offset +24: PUTC
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_PRINT_STR:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,27			; Offset +27: PRINT_STR
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_GET_KEY:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,30			; Offset +30: GET_KEY
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_CHECK_KEY:
	PUSH	BC
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	BC,46			; Offset +46: CHECK_KEY_READY
	ADD	HL,BC
	CALL	CALL_HL
	POP	HL
	POP	BC
	RET

CALL_HL:
	JP	(HL)

HOST_LOCATE_RC:
	PUSH	HL
	LD	HL,(VEC_LOCATE_RC)
	EX	(SP),HL
	RET

HOST_LOAD_PLUGIN:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,55			; Offset +55: LOAD_PLUGIN_BY_NAME
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_UNLOAD_SLOT:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,58			; Offset +58: UNLOAD_PLUGIN_SLOT
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_REDRAW_BASE:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,61			; Offset +61: REDRAW_BASE_SCREEN
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_OPEN_PLUGIN_UI:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,64			; Offset +64: OPEN_PLUGIN_UI
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_SAVE_PLUGIN_CFG:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,67			; Offset +67: SAVE_PLUGIN_CFG
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_LOAD_PLUGIN_CFG:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,70			; Offset +70: LOAD_PLUGIN_CFG
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_BDOS:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,91			; Offset +91: TRAMP_BDOS
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_RENDER_STATUS_BAR:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,73			; Offset +73: RENDER_STATUS_BAR
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_HIDE_CURSOR:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	CALL	HAS_CURSOR_API
	JR	C,HHC_FALLBACK
	LD	BC,76			; Offset +76: TRAMP_HIDE_CURSOR
	ADD	HL,BC
	CALL	CALL_HL
	POP	HL
	POP	DE
	POP	BC
	RET
HHC_FALLBACK:
	LD	DE,STR_HIDE_CURSOR
	CALL	HOST_PRINT_STR
	POP	HL
	POP	DE
	POP	BC
	RET

HOST_SHOW_CURSOR:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	CALL	HAS_CURSOR_API
	JR	C,HSC_FALLBACK
	LD	BC,79			; Offset +79: TRAMP_SHOW_CURSOR
	ADD	HL,BC
	CALL	CALL_HL
	POP	HL
	POP	DE
	POP	BC
	RET
HSC_FALLBACK:
	LD	DE,STR_SHOW_CURSOR
	CALL	HOST_PRINT_STR
	POP	HL
	POP	DE
	POP	BC
	RET

; Returns HL = (HOST_API_PTR), Carry = 0 if Host API version >= 0114H,
; else Carry = 1
HAS_CURSOR_API:
	LD	HL,(HOST_API_PTR)
	INC	HL
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	A,(HL)
	LD	HL,(HOST_API_PTR)
	CP	01H
	RET	C
	JR	NZ,HCA_OK
	LD	A,E
	CP	14H
	RET	C
HCA_OK:
	OR	A
	RET

;==============================================================================
; Static Strings & Data
;==============================================================================
STR_CLEAR_SCREEN:	DB	27,"[2J",27,"[H","$"
STR_CLEAR_EOL:		DB	27,"[K","$"
STR_HIDE_CURSOR:	DB	27,"[?25l","$"
STR_SHOW_CURSOR:	DB	27,"[?25h","$"

STR_POPUP_BORDER:	DB	"+------------------------------------------------+", 0

STR_TITLE_EDITOR:	DB	"        Plugins for Editor (Run Plugin)         ", 0
STR_TITLE_SPLASH:	DB	"          All Available Installed Plugins       ", 0
STR_TITLE_CONFIG:	DB	"       Plugins with Configurable Settings       ", 0
STR_TITLE_MEM_INFO:	DB	"        Plugins with Far RAM Memory Usage       ", 0
STR_TITLE_PLUGIN_MGR:	DB	"            Installed Plugin Catalog            ", 0
STR_TITLE_HELP:		DB	"       Plugins with Embedded Documentation      ", 0

STR_POPUP_NO_MATCH:	DB	"    No plugins found for this screen context    ", 0
STR_POPUP_PROMPT_NOMATCH:
	DB	"           Press any key to continue            ", 0
STR_POPUP_PROMPT_MATCH:
	DB	" [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ", 0

STR_DESC_CONFIG:	DB	"Embedded Plugin Settings     ", 0
STR_DESC_ABOUT:		DB	"Modal About & Info Dialog    ", 0
STR_DESC_FAR:		DB	"Far RAM Resident (Bank 89h)  ", 0
STR_DESC_MODAL:		DB	"Modal Dialog Summary         ", 0
STR_DESC_MUTATE:	DB	"Mutates Active Document      ", 0
STR_DESC_TOOL:		DB	"Standalone Plugin Tool       ", 0

STR_PLUG_TITLE:		DB	"SE - Plugin Manager (4K/8K/16K/32K Dynamic Far RAM)", 0
STR_PLUG_SYS_PRE:	DB	"Far RAM: [", 0
STR_PLUG_SYS_DYN:	DB	"Dynamic On-Demand]  Loaded: [", 0
STR_PLUG_SYS_BNK:	DB	"Bank ", 0
STR_PLUG_SYS_MID:	DB	"h (32KB)]    Loaded: [", 0
STR_PLUG_SYS_POST:	DB	"/16]   TPA Slot: [4KB Overlaid]", 0
STR_PLUG_HDR:
	DB	"Slot  Plugin Name  Ver    Type Size    Exec Mode  "
	DB	"Capabilities  Status    ", 0
STR_PLUG_SEP:
	DB	"-----+------------+------+----+-------+----------+"
	DB	"-------------+----------", 0

STR_PLUG_CMDS_PRE:	DB	"[Up]   [Down]=Select  ", 0
STR_PLUG_CMDS_BOTH:
	DB	"[Enter]=Unload [M]=Mode [A/C] [S]=Save [ESC]=Exit", 0
STR_PLUG_CMDS_ABOUT:
	DB	"[Enter]=Unload [M]=Mode [A]=About [S]=Save [ESC]=Exit", 0
STR_PLUG_CMDS_CONFIG:
	DB	"[Enter]=Unload [M]=Mode [C]=Config [S]=Save [ESC]=Exit", 0
STR_PLUG_CMDS_PLAIN:
	DB	"[Enter]=Unload [M]=Mode [S]=Save [ESC]=Exit", 0
STR_PLUG_CMDS_EMPTY:
	DB	"[Enter]=Load  [S]=Save  [ESC]=Exit", 0

STR_PLUG_NO_ABT_TITLE:
	DB	"|               Plugin Information               |", 0
STR_PLUG_NO_ABT_MSG:
	DB	"|        This plugin has no about dialog         |", 0
STR_PLUG_NO_CFG_TITLE:
	DB	"|              Plugin Configuration              |", 0
STR_PLUG_NO_CFG_MSG:
	DB	"|    This plugin has no configuration screen     |", 0
STR_PLUG_FULL_TITLE:
	DB	"|               Plugin Load Error                |", 0
STR_PLUG_FULL_MSG:
	DB	"|      All plugin slots are currently full       |", 0
STR_PLUG_OOM_MSG:
	DB	"|      Insufficient Far RAM or load failure      |", 0
STR_SAVE_CFG_TITLE:	DB	"|           Save Plugin Configuration            |", 0
STR_SAVE_CFG_BLANK:	DB	"|                                                |", 0
STR_SAVE_CFG_OK:	DB	"|             [Saved to PLUGIN.CFG]              |", 0
STR_SAVE_CFG_FAIL:	DB	"|           [Error saving PLUGIN.CFG]            |", 0
STR_SAVE_CFG_KEY:	DB	"|           Press any key to continue            |", 0
STR_UNLOAD_TITLE:	DB	"|                 Unload Plugin                  |", 0
STR_UNLOAD_DESC:	DB	"|      Unloading plugin frees Far RAM slot       |", 0
STR_UNLOAD_PROMPT_PRE:	DB	"|                 Unload Slot ", 0
STR_UNLOAD_PROMPT_POST:	DB	"?                |", 0
STR_UNLOAD_KEYS:	DB	"|        [Y]es      [N]o      [ESC]=Cancel       |", 0

STR_PLUG_EMPTY_ROW:
	DB	"(empty slot) --     --   --      --         "
	DB	"--            [Free]    ", 0
STR_PLUG_TYPE_PRL:	DB	"PRL ", 0
STR_PLUG_TYPE_OVL:	DB	"OVL ", 0

STR_PLUG_MODE_TPA4:	DB	"TPA (4KB) ", 0
STR_PLUG_MODE_FAR4:	DB	"FAR (4KB) ", 0
STR_PLUG_MODE_FAR8:	DB	"FAR (8KB) ", 0
STR_PLUG_MODE_FAR16:	DB	"FAR (16KB)", 0
STR_PLUG_MODE_FAR32:	DB	"FAR (32KB)", 0

STR_CAP_MODAL_FAR:	DB	"Modal, Far   ", 0
STR_CAP_MUTATE_TPA:	DB	"Mutate, TPA  ", 0
STR_CAP_DEFAULT:	DB	"Standard     ", 0
STR_PLUG_STAT_RESIDENT:	DB	"[RESIDENT]", 0
STR_PLUG_STAT_DYN:	DB	"[DYNAMIC] ", 0
STR_DESC_DYNAMIC:	DB	"[DYNAMIC] Load on Demand     ", 0
STR_CFG_POL_RES:	DB	",RESIDENT", 0
STR_CFG_POL_DYN:	DB	",DYNAMIC", 0
AUTOLOAD_DONE:		DB	0
REOPEN_CTRL_P_IN_MGR:	DB	0
PLUG_TOP_PAD_COUNT:	DB	0
SELECTED_SLOT:		DB	0
PLUG_SCROLL_TOP:	DB	0

;==============================================================================
; Uninitialized Variables (BSS - zero binary footprint, defined via EQU)
;==============================================================================
BSS_START:
HOST_API_PTR		EQU	BSS_START
HOST_REGISTRY_PTR	EQU	BSS_START + 2
HOST_COLS		EQU	BSS_START + 4
HOST_ROWS		EQU	BSS_START + 5
HOST_CONTEXT_ID		EQU	BSS_START + 6
HOST_MGR_SLOT		EQU	BSS_START + 7
POPUP_ROW		EQU	BSS_START + 8
POPUP_COL		EQU	BSS_START + 9
POPUP_MATCH_COUNT	EQU	BSS_START + 10
FMT_LEAD_ZERO		EQU	BSS_START + 11
POPUP_SLOT_SAVED	EQU	BSS_START + 12
FPSL_BANK_FOUND		EQU	BSS_START + 13
FPSL_LOADED_CNT		EQU	BSS_START + 14
POPUP_MATCH_SLOTS	EQU	BSS_START + 15	; 16 bytes
VEC_LOCATE_RC		EQU	BSS_START + 31	; 2 bytes: LOCATE_RC vector
POPUP_TOP_ROW		EQU	BSS_START + 33	; 1 byte: Top row for redraw
POPUP_SELECTED_INDEX	EQU	BSS_START + 34	; 1 byte: Selected item index
PLUG_VIS_ROWS		EQU	BSS_START + 35	; 1 byte: Visible slot rows
PLUG_MENU_LINES_CUR	EQU	BSS_START + 36	; 1 byte: Content block lines
POPUP_SCROLL_TOP	EQU	BSS_START + 37	; 1 byte: Ctrl+P top index
POPUP_VIS_ROWS		EQU	BSS_START + 38	; 1 byte: Ctrl+P visible rows
SCRATCH_BUF		EQU	BSS_START + 39	; 128 bytes scratch buffer
PLUG_REG_PTR		EQU	SCRATCH_BUF + 128 ; 2 bytes: pointer to registry
DAP_CUR_POLICY		EQU	PLUG_REG_PTR + 2 ; 1 byte: parsed policy flag
DAP_CUR_SLOT		EQU	DAP_CUR_POLICY + 1 ; 1 byte: parsed slot index
PLUGIN_CFG_BUF		EQU	DAP_CUR_SLOT + 1 ; 512 bytes: cfg I/O buffer
CFG_BUF_SENTINEL	EQU	PLUGIN_CFG_BUF + 512 ; 1 byte: null sentinel
PLUG_OLD_SLOT		EQU	CFG_BUF_SENTINEL + 1 ; 1 byte: previous slot
PLUG_OLD_SCROLL		EQU	PLUG_OLD_SLOT + 1 ; 1 byte: prev scroll top
BSS_END			EQU	PLUG_OLD_SCROLL + 1
BSS_SIZE		EQU	BSS_END - BSS_START
