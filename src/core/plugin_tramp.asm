;==============================================================================
; PLUGIN_TRAMP.ASM: Core Subsystem - Upper Memory Host API Trampolines
;
; Purpose:
;   Provides Upper Memory (> 8000h) resident jump vectors and Host API
;   trampolines accessible across all Far RAM banked contexts, and PLUGIN.CFG
;   configuration persistence routines.
;
; Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture
;==============================================================================

;==============================================================================
; Plugin Subsystem High-Memory Variables & Registry
;==============================================================================
BORROWED_BANKS_CNT:	DB	0
BORROWED_BANKS_TBL:	DS	8
LOAD_FAR_BANK:		DB	0
LOAD_BASE_PAGE:		DB	0
LOAD_SIZE_CLASS:	DB	0
LOAD_PAGE_COUNT:	DB	0
ALLOC_PAGE_COUNT:	DB	0
ALLOC_SUBALLOC_FLAG:	DB	0
ALLOC_TEMP_BANK:	DB	0
IRF_TARGET_BANK:	DB	0
IRF_CAND_EC:		DB	0
PAYLOAD_SECTORS_REMAIN:	DW	0
EP_TPA_FAR_BANK:	DB	0
EP_TPA_COPY_LEN:	DW	0
PLUGIN_FAR_BANK:	DB	0
PLUGIN_LOAD_COUNT:	DB	0
PLUGIN_CUR_SLOT:	DB	0
PLUGIN_ACTION_INDEX:	DB	0
PLUGIN_IS_FAR_EXEC:	DB	0
PLUGIN_RET_CODE:	DB	0
PLUGIN_STATUS_MSG_PTR:	DW	0
PLUGIN_ORIG_USER:	DB	0
PLUGIN_USER_AREA:	DB	0
FAR_SLOT_BASE_ADDR:	DW	0
FAR_SECT_DEST:		DW	0
RELOC_BIAS:		DB	0
RELOC_CUR_BYTE:		DB	0
POPUP_CONTEXT_ID:	DB	0
POPUP_ROW:		DB	0
POPUP_COL:		DB	0
POPUP_START_ROW:	DB	0
POPUP_SAVE_START_ROW:	DB	0
POPUP_ACTION_MODAL:	DB	0
PLUGIN_MGR_SLOT:	DB	0FFH
PLUGIN_MGR_BANK:	DB	0
PLUGIN_MGR_LOADED:	DB	0
TRAMP_NAME_BUF		EQU	INPUT_FILENAME_BUF
CFG_AUTOLOAD_PLUGIN_MGR: DB	1
PLUGIN_SAVED_DOC_ROW:	DW	0
PLUGIN_SAVED_COL:	DW	0
PLUGIN_SAVED_TARGET_COL: DW	0
PLUGIN_SAVED_TOP_ROW:	DW	0
PLUGIN_SAVED_VIEW_LEFT:	DW	0

;------------------------------------------------------------------------------
; FAT VFS Subsystem State (Phase 2)
; Located in Upper Common RAM (> 8000h)
;------------------------------------------------------------------------------
DOC_IS_FAT:		DB	0		; 1 if active doc is FAT file
FAT_DOC_UNIT:		DB	0FFH		; HBIOS unit (0..7, 0xFF=def)
FAT_DOC_PATH:		DS	128		; Full null-terminated DOS path
FAT_DOC_FNAME:		DS	13		; Base 8.3 fname + null
CURRENT_DIR_IS_FAT:	DB	0		; 0=CP/M drive, 1=FAT volume
CURRENT_DIR_FAT_UNIT:	DB	0FFH	; FAT browsing unit (0..7, 0xFF=default)
CURRENT_DIR_FAT_PATH:	DS	64	; Active directory path (e.g. "/")
BLOCK_INSERT_IS_FAT:	DB	0		; 1 during FAT block insertion
; Buffer for block insertion path (64B overlaid on CFG_IO_BUF)
FAT_INSERT_PATH		EQU	CFG_IO_BUF
FAT_EXPORT_IS_FAT:	DB	0	; 1 if plugin export target is FAT
FAT_EXPORT_UNIT:	DB	0FFH	; Unit for plugin export save
CMDLINE_IS_FAT:		DB	0	; 1 if startup argument was FAT file
CMDLINE_FAT_UNIT:	DB	0FFH	; Unit from command line argument
STR_SLASH:		DB	"/",0
STR_FATFS_PRL:		DB	"FATFS.PRL",0	; Plugin filename for auto-load
IFDEF TARGET_NEXT_CPM
STR_NEXTFS_PRL:		DB	"NEXTFS.PRL",0	; Next VFS plugin filename
ENDIF
STR_TITLE_PAREN_CRLF:	DB	")",13,10,0	; Title closing parenthesis

ALIGN 2
VFS_REQ_PKT:
VFS_REQ_CMD:		DB	0		; +0: Command opcode (VFS_CMD_*)
VFS_REQ_UNIT:		DB	0FFH		; +1: Disk unit (0..7, 0xFF=def)
VFS_REQ_STATUS:		DB	0		; +2: Output status (VFS_STAT_*)
VFS_REQ_FLAGS:		DB	0		; +3: Option flags
VFS_REQ_PATH:		DW	0		; +4: Pointer to DOS path
VFS_REQ_BUFFER:		DW	0		; +6: Pointer to data buffer
VFS_REQ_BUFSIZE:	DW	0		; +8: Buffer capacity
VFS_REQ_COUNT:		DW	0		; +10: Output count
VFS_REQ_START_LINE:	DW	0		; +12: Start line for block save
VFS_REQ_END_LINE:	DW	0		; +14: End line for block save
; FAT stream buffer in Common RAM (128B overlaid on CFG_IO_BUF + 64)
FAT_CHUNK_BUF		EQU	CFG_IO_BUF + 64

;==============================================================================
; Upper Memory Host API Trampoline & Vector Table
; Physically situated in Upper 32KB (> 8000h) so it is resident across all
; banks.
;==============================================================================
ALIGN 4
PLUGIN_HOST_API:
	DB "SE"				; +0:  Magic
	IFDEF TARGET_NEXT
	DW 0150H			; +2:  Host version (v1.5.0)
	ELSE
	DW 0150H			; +2:  Host version (v1.5.0)
	ENDIF
	DW ACTIVE_LINE_BUF		; +4:  Pointer to ACTIVE_LINE_BUF

	DW ACTIVE_LINE_LEN		; +6:  Pointer to ACTIVE_LINE_LEN
	DW CUR_DOC_ROW			; +8:  Pointer to CUR_DOC_ROW
	DW DOC_TOTAL_LINES		; +10: Pointer to DOC_TOTAL_LINES
	DW CUR_COL			; +12: Pointer to CUR_COL
HOST_API_COLS:
	DB 80				; +14: Screen cols (80 or 120)
HOST_API_CONTEXT:
	DB 0				; +15: Screen Context ID (0..6)
HOST_API_ROWS:
	DB 24				; +16: Screen rows (24 or 40)
HOST_API_MGR_SLOT:
	DB 0FFH			; +17: Plugin Manager Slot (0..7 or 0xFF)
	JP TRAMP_CHECKOUT_LINE		; +18: Call HOST_CHECKOUT_LINE
	JP TRAMP_COMMIT_LINE		; +21: Call HOST_COMMIT_LINE
	JP TRAMP_PUTC			; +24: Call PUTC
	JP TRAMP_PRINT_STR		; +27: Call PRINT_STR
	JP TRAMP_GET_KEY		; +30: Call GET_KEY
	JP TRAMP_SET_STATUS_MSG		; +33: Call SET_STATUS_MSG
	DW BLOCK_ACTIVE			; +36: Pointer to BLOCK_ACTIVE
	DW BLOCK_START_ROW		; +38: Pointer to BLOCK_START_ROW
	DW BLOCK_END_ROW		; +40: Pointer to BLOCK_END_ROW
	DW CFG_TAB_WIDTH		; +42: Pointer to CFG_TAB_WIDTH
	DW PLUGIN_REGISTRY	; +44: Pointer to PLUGIN_REGISTRY (256 bytes)
	JP TRAMP_CHECK_KEY		; +46: Call CHECK_KEY_READY
	JP TRAMP_CLEAR_DOCUMENT		; +49: Call HOST_CLEAR_DOCUMENT
	JP TRAMP_LOCATE_RC		; +52: Call LOCATE_RC (H=Row, L=Col)
	JP TRAMP_LOAD_PLUGIN	; +55: Call LOAD_PLUGIN_BY_NAME (DE=filename)
	JP TRAMP_UNLOAD_SLOT	; +58: Call UNLOAD_PLUGIN_SLOT (A=slot 0..7)
	JP TRAMP_REDRAW_BASE	; +61: Call REDRAW_BASE_SCREEN (A=context 0..6)
	JP TRAMP_OPEN_PLUGIN_UI	; +64: Call DO_OPEN_FILE_UI (plugin mode)
	JP TRAMP_SAVE_PLUGIN_CFG	; +67: Call HOST_SAVE_PLUGIN_CFG
	JP TRAMP_LOAD_PLUGIN_CFG	; +70: Call HOST_LOAD_PLUGIN_CFG
	JP TRAMP_RENDER_STATUS_BAR	; +73: Call RENDER_STATUS_BAR
	JP TRAMP_HIDE_CURSOR		; +76: Call TERM_HIDE_CURSOR
	JP TRAMP_SHOW_CURSOR		; +79: Call TERM_SHOW_CURSOR
	IFDEF TARGET_NEXT_CPM
	JP TRAMP_NEXTCPM_USERF		; +82: Call NextCPM BIOS USERF gate
	DW NEXTCPM_CPM_TO_NEXT		; +85: Ptr to CP/M -> Next table
	DW NEXTCPM_NEXT_TO_CPM		; +87: Ptr to Next -> CP/M table
	ELSE
	DS 7, 0				; +82..+88: Padding to match NEXTCPM
	ENDIF
	DW WORK_FCB			; +89: Pointer to WORK_FCB (36 bytes)
	JP TRAMP_BDOS			; +91: Call BDOS_ENTRY (C=func, DE=parm)
	DW FAR_BDOS_DMA			; +94: Pointer to 128B Common RAM DMA
	DW FAR_BDOS_FCB			; +96: Pointer to 36B Common RAM FCB
	JP TRAMP_SAVE_PLUGIN_UI		; +98: Call DO_SAVE_FILE_UI (plugin)
	JP TRAMP_VFS_EXEC		; +101: Call VFS_EXEC_REQUEST (DE=req)
	DW FAT_EXPORT_IS_FAT		; +104: Pointer to target IS_FAT (1B)
	DW FAT_EXPORT_UNIT		; +106: Pointer to target FAT_UNIT (1B)
	DW FAT_EXPORT_PATH		; +108: Pointer to FAT_PATH (128B)
	JP TRAMP_COMPARE_PLUGIN_UI	; +110: Call DO_OPEN_FILE_UI (compare)
	JP TRAMP_SAVE_ACTIVE_FILE	; +113: Call SAVE_FILE directly
	JP TRAMP_HBIOS			; +116: Call HBIOS 0FFF0H via Bank 0
	JP TRAMP_OPEN_FILE_TARGET	; +119: Load FAR_BDOS_DMA file to ed
	JP TRAMP_BORROW_FAR_BANK	; +122: Borrow 32K Far RAM bank -> A
	JP TRAMP_RETURN_FAR_BANK	; +125: Return 32K Far RAM bank A
	JP TRAMP_FAR_PEEK		; +128: Read byte (A=bank, HL) -> A
	JP TRAMP_FAR_POKE		; +131: Write byte (A=bank, HL, E)

;------------------------------------------------------------------------------
; TRAMP_CHECKOUT_LINE: Host API trampoline for line checkout across memory banks
;
; Purpose:
;   If calling plugin executes in Far RAM, switches to CPM_USER_BANK, invokes
;   HOST_CHECKOUT_LINE, and restores PLUGIN_FAR_BANK before returning.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+18) by running plugins.
;
; Inputs:
;   HL = Target document line number (0-based).
;
; Outputs:
;   ACTIVE_LINE_BUF populated, BC = Line length.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_CHECKOUT_LINE:
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,HOST_CHECKOUT_LINE
	PUSH AF
	LD A,(CPM_USER_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	EI
	ENDIF
	CALL HOST_CHECKOUT_LINE
	DI
	LD A,(PLUGIN_FAR_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	POP AF
	RET

;------------------------------------------------------------------------------
; TRAMP_COMMIT_LINE: Host API trampoline for line commit across memory banks
;
; Purpose:
;   If calling plugin executes in Far RAM, switches to CPM_USER_BANK, invokes
;   HOST_COMMIT_LINE, and restores PLUGIN_FAR_BANK before returning.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+21) by running plugins.
;
; Inputs:
;   HL = Line number, DE = Buffer pointer, BC = Line length.
;
; Outputs:
;   Line committed to far RAM line table.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_COMMIT_LINE:
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,HOST_COMMIT_LINE
	PUSH AF
	LD A,(CPM_USER_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	EI
	ENDIF
	CALL HOST_COMMIT_LINE
	DI
	LD A,(PLUGIN_FAR_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	POP AF
	RET

;------------------------------------------------------------------------------
; TRAMP_PUTC: Host API trampoline for character output across memory banks
;
; Purpose:
;   Emits character in A to terminal screen via PUTC, switching memory banks
;   between Far RAM and Bank 0 if calling plugin runs in Far RAM.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+24).
;
; Inputs:
;   A = Character to emit.
;
; Outputs:
;   Character printed to terminal.
;
; Preserves / Modifies:
;   Preserves AF, BC, DE, HL across bank switch.
;------------------------------------------------------------------------------
TRAMP_PUTC:
	PUSH AF
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JR Z,TPC_DIRECT
	LD A,(CPM_USER_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	EI
	ENDIF
	POP AF
	PUSH AF
	CALL PUTC
	DI
	LD A,(PLUGIN_FAR_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	POP AF
	RET
TPC_DIRECT:
	POP AF
	JP PUTC

;------------------------------------------------------------------------------
; TRAMP_PRINT_STR: Host API trampoline for string printing from Far RAM
;
; Purpose:
;   Iterates through characters of string in Far RAM or Bank 0 at DE, emitting
;   each character via TRAMP_PUTC until terminating null or '$' is reached.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+27).
;
; Inputs:
;   DE = Pointer to null- or '$'-terminated string.
;
; Outputs:
;   String printed to terminal.
;
; Preserves / Modifies:
;   Preserves BC, DE, HL.
;------------------------------------------------------------------------------
TRAMP_PRINT_STR:
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,PRINT_STR
	PUSH BC
	PUSH DE
	PUSH HL
	EX DE,HL			; HL = pointer in Far RAM
TPS_LOOP:
	LD A,(HL)
	OR A
	JR Z,TPS_DONE
	CP '$'
	JR Z,TPS_DONE
	PUSH HL
	CALL TRAMP_PUTC
	POP HL
	INC HL
	JR TPS_LOOP
TPS_DONE:
	POP HL
	POP DE
	POP BC
	RET

;------------------------------------------------------------------------------
; TRAMP_GET_KEY: Host API trampoline for blocking keyboard input across banks
;
; Purpose:
;   Calls GET_KEY across banks via TRAMP_FAR_CALL to retrieve next keystroke.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+30).
;
; Inputs:
;   None.
;
; Outputs:
;   A = ASCII character or escape sequence code.
;
; Preserves / Modifies:
;   Preserves BC, DE, HL.
;------------------------------------------------------------------------------
TRAMP_GET_KEY:
	LD HL,GET_KEY
	JP TRAMP_DISPATCH_HL

;------------------------------------------------------------------------------
; TRAMP_SET_STATUS_MSG: Host API trampoline to display popup status notification
;
; Purpose:
;   Dispatches to HOST_SET_STATUS_MSG to format and display plugin notification
;   inside centered Tier 2 modal popup dialog.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+33).
;
; Inputs:
;   DE = Pointer to null-terminated status message string.
;
; Outputs:
;   Popup notification displayed on terminal.
;
; Preserves / Modifies:
;   Preserves all registers.
;------------------------------------------------------------------------------
TRAMP_SET_STATUS_MSG:
	JP HOST_SET_STATUS_MSG

;------------------------------------------------------------------------------
; TRAMP_CHECK_KEY: Host API trampoline for non-blocking key check across banks
;
; Purpose:
;   Calls CHECK_KEY_READY across banks via TRAMP_FAR_CALL to test if keystroke
;   is available in terminal input buffer.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+46).
;
; Inputs:
;   None.
;
; Outputs:
;   Zero flag (Z) set if no key ready; NZ if key available.
;
; Preserves / Modifies:
;   Preserves BC, DE, HL.
;------------------------------------------------------------------------------
TRAMP_CHECK_KEY:
	LD HL,CHECK_KEY_READY
	JP TRAMP_DISPATCH_HL

;------------------------------------------------------------------------------
; TRAMP_CLEAR_DOCUMENT: Host API trampoline to clear document across banks
;
; Purpose:
;   Calls HOST_CLEAR_DOCUMENT across memory banks via TRAMP_FAR_CALL.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+49).
;
; Inputs:
;   None.
;
; Outputs:
;   Document lines cleared; state reset.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_CLEAR_DOCUMENT:
	LD HL,HOST_CLEAR_DOCUMENT
	JP TRAMP_DISPATCH_HL

;------------------------------------------------------------------------------
; TRAMP_LOCATE_RC: Host API trampoline for cursor positioning across banks
;
; Purpose:
;   Calls LOCATE_RC across memory banks to position terminal hardware cursor
;   at row B and column C.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+52).
;
; Inputs:
;   B = Row (0-based).
;   C = Column (0-based).
;
; Outputs:
;   Hardware cursor repositioned.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_LOCATE_RC:
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,LOCATE_RC
	PUSH AF
	LD A,(CPM_USER_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	EI
	ENDIF
	CALL LOCATE_RC
	DI
	LD A,(PLUGIN_FAR_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	POP AF
	RET

;------------------------------------------------------------------------------
; TRAMP_LOAD_PLUGIN: Host API trampoline to load external plugin across banks
;
; Purpose:
;   Copies filename string into TRAMP_NAME_BUF in Bank 0 and invokes
;   LOAD_PLUGIN_BY_NAME via TRAMP_FAR_CALL.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+55).
;
; Inputs:
;   DE = Pointer to null-terminated plugin filename string.
;
; Outputs:
;   Carry = 0 and A = slot index on success; Carry = 1 on error.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_LOAD_PLUGIN:
	; Input: DE = pointer to null-terminated ASCII filename
	; Returns: Carry=0 on success, A=slot number; Carry=1 on error
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,LOAD_PLUGIN_BY_NAME
	PUSH BC
	PUSH HL
	LD HL,TRAMP_NAME_BUF
	LD B,15				; Bound filename to 15 chars + null
TLP_CPY:
	LD A,(DE)
	OR A
	JR Z,TLP_CPY_DONE
	LD (HL),A
	INC DE
	INC HL
	DJNZ TLP_CPY
TLP_CPY_DONE:
	XOR A
	LD (HL),A			; Guarantee null terminator
	POP HL
	POP BC
	LD HL,HOST_LOAD_PLUGIN_FAR
	JP TRAMP_FAR_CALL

HOST_LOAD_PLUGIN_FAR:
	LD DE,TRAMP_NAME_BUF
	JP LOAD_PLUGIN_BY_NAME

;------------------------------------------------------------------------------
; TRAMP_UNLOAD_SLOT: Host API trampoline to unload plugin slot across banks
;
; Purpose:
;   Calls UNLOAD_PLUGIN_SLOT across memory banks to unregister slot A (0..7).
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+58).
;
; Inputs:
;   A = Slot number (0..7).
;
; Outputs:
;   Slot unloaded.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_UNLOAD_SLOT:
	; Input: A = slot number (0..7)
	LD C,A
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	LD A,C
	JP Z,UNLOAD_PLUGIN_SLOT
	LD HL,UNLOAD_PLUGIN_SLOT
	JP TRAMP_FAR_CALL

;------------------------------------------------------------------------------
; TRAMP_REDRAW_BASE: Host API trampoline to repaint underlying screen context
;
; Purpose:
;   Calls REDRAW_BASE_SCREEN across memory banks to repaint screen context A.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+61).
;
; Inputs:
;   A = Context ID (0..6).
;
; Outputs:
;   Screen repainted.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_REDRAW_BASE:
	; Input: A = Context ID (0..6)
	LD C,A
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	LD A,C
	JP Z,HOST_REDRAW_BASE_FAR
	LD HL,HOST_REDRAW_BASE_FAR
	JP TRAMP_FAR_CALL

HOST_REDRAW_BASE_FAR:
	LD (POPUP_CONTEXT_ID),A
	JP REDRAW_BASE_SCREEN

;------------------------------------------------------------------------------
; TRAMP_OPEN_PLUGIN_UI: Host API trampoline for interactive plugin file selector
;
; Purpose:
;   Sets IS_PLUGIN_LOAD_UI flag and invokes DO_OPEN_FILE_UI across memory banks
;   to present plugin file browsing modal dialog.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+64).
;
; Inputs:
;   None.
;
; Outputs:
;   Carry = 0 and A = loaded slot on success; Carry = 1 on cancellation.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_OPEN_PLUGIN_UI:
	; Interactive file selector for plugin files (.PRL/.OVL)
	; Returns Carry=0, A=slot on success; Carry=1 on cancel
	LD HL,HOST_OPEN_PLUGIN_UI_FAR
	JP TRAMP_DISPATCH_HL

HOST_OPEN_PLUGIN_UI_FAR:
	LD A,1
	LD (IS_PLUGIN_LOAD_UI),A
	JP DO_OPEN_FILE_UI

;------------------------------------------------------------------------------
; TRAMP_SAVE_PLUGIN_UI: Host API trampoline for interactive plugin file save
;
; Purpose:
;   Presents canonical Tier 1 Save File screen (DO_SAVE_FILE_UI) for plugins,
;   prefilling INPUT_FILENAME_BUF with string from DE if provided.
;   On confirmation, writes 36-byte target FCB to FAR_BDOS_FCB in Common RAM
;   and restores original document WORK_FCB.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+98).
;
; Inputs:
;   DE = Pointer to null-terminated prefilled filename string in caller bank,
;        or 0 for no prefill.
;
; Outputs:
;   Carry = 0 on confirm (FAR_BDOS_FCB contains 36-byte CP/M FCB).
;   Carry = 1 on cancellation (ESC).
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_SAVE_PLUGIN_UI:
	LD HL,HOST_SAVE_PLUGIN_UI_FAR
	JP TRAMP_DISPATCH_HL

HOST_SAVE_PLUGIN_UI_FAR:
	CALL COPY_PREFILL_TO_INPUT_BUF
	LD A,1
	LD (IS_PLUGIN_SAVE_UI),A
	JP DO_SAVE_FILE_UI

;------------------------------------------------------------------------------
; TRAMP_COMPARE_PLUGIN_UI: Host API trampoline for interactive compare selector
;
; Purpose:
;   Presents canonical Tier 1 Open File screen with "COMPARE FILE" title,
;   prefilling INPUT_FILENAME_BUF with string from FAR_BDOS_DMA if provided.
;   On confirmation, writes 36-byte target FCB to FAR_BDOS_FCB in Common RAM
;   and restores original document WORK_FCB.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+110).
;
; Inputs:
;   FAR_BDOS_DMA = Optional null-terminated prefill string (or 0 for default).
;
; Outputs:
;   Carry = 0 on confirm (FAR_BDOS_FCB contains 36-byte CP/M FCB).
;   Carry = 1 on cancellation (ESC).
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_COMPARE_PLUGIN_UI:
	LD HL,HOST_COMPARE_PLUGIN_UI_FAR
	JP TRAMP_DISPATCH_HL

HOST_COMPARE_PLUGIN_UI_FAR:
	LD HL,FAR_BDOS_DMA
	LD A,(HL)
	CP 1
	LD A,1
	JR NZ,HCPU_SET_MODE
	INC HL
	INC A				; 2 = Debug .COM selector mode
HCPU_SET_MODE:
	LD (IS_COMPARE_FILE_UI),A
	CALL COPY_HL_TO_INPUT_BUF
	JP DO_OPEN_FILE_UI

TRAMP_SAVE_ACTIVE_FILE:
	LD HL,SAVE_FILE
	JP TRAMP_DISPATCH_HL

TRAMP_HBIOS:
	IFDEF TARGET_NEXT
	LD A,0FFH
	SCF
	RET
	ELSE
	LD HL,0FFF0H
	JP TRAMP_DISPATCH_HL
	ENDIF

;------------------------------------------------------------------------------
; TRAMP_BORROW_FAR_BANK / TRAMP_RETURN_FAR_BANK / TRAMP_FAR_PEEK / POKE
; Host API v1.4.0 (+122..+131): Cross-bank 32KB workspace for Z80DBG.PRL
;------------------------------------------------------------------------------
TRAMP_BORROW_FAR_BANK:
	LD HL,BORROW_MODAL_FAR_BANK
	JP TRAMP_DISPATCH_HL

TRAMP_RETURN_FAR_BANK:
	LD C,A
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	LD A,C
	JP Z,RELEASE_FAR_BANK
	LD HL,RELEASE_FAR_BANK
	JP TRAMP_FAR_CALL

TRAMP_FAR_PEEK:
	DI
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	LD A,(HL)
	PUSH AF
	LD A,(PLUGIN_FAR_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	POP AF
	RET

TRAMP_FAR_POKE:
	DI
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	LD (HL),E
	LD A,(PLUGIN_FAR_BANK)
	IFDEF TARGET_NEXT
	JP NEXT_BNKSEL
	ELSE
	JP 0FFF3H
	ENDIF

TRAMP_OPEN_FILE_TARGET:
	LD C,A
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	LD A,C
	LD HL,HOST_OPEN_FILE_TARGET_FAR
	JP Z,CALL_HL
	JP TRAMP_FAR_CALL

HOST_OPEN_FILE_TARGET_FAR:
	PUSH AF				; Save mode (A=0 CP/M, A=1 VFS)
	PUSH BC				; Save B (VFS unit when A=1)
	LD A,(DOC_MODIFIED)
	OR A
	JR Z,HOFT_GO
	CALL DO_SAVE_CHANGES_POPUP
	JR C,HOFT_ABORT
	CP 'Y'
	JR NZ,HOFT_GO
	CALL SAVE_FILE
	JR C,HOFT_ABORT
HOFT_GO:
	POP BC
	POP AF
	OR A
	JR NZ,HOFT_VFS
	CALL COPY_PREFILL_TO_INPUT_BUF
	CALL PARSE_FILENAME_TO_FCB
	LD A,(WORK_FCB)
	CALL CHECK_TARGET_DRIVE_UNAVAILABLE
	RET C
	XOR A
	LD (DOC_IS_FAT),A
	CALL LOAD_FILE
	RET C
	JR HOFT_LOADED
HOFT_ABORT:
	POP BC
	POP AF
	SCF
	RET
HOFT_VFS:
	LD A,B
	LD (VFS_REQ_UNIT),A
	LD (FAT_DOC_UNIT),A
	LD HL,FAR_BDOS_DMA
	LD DE,FAT_DOC_PATH
	PUSH DE
	LD BC,127
	LDIR
	XOR A
	LD (DE),A
	POP HL
	CALL EXTRACT_BASE_FILENAME
	CALL SET_DIR_FROM_DOC_PATH
	CALL VFS_LOAD_FAT_FILE
	RET C
	LD A,1
	LD (DOC_IS_FAT),A
	JR HOFT_SET_FLAGS
HOFT_LOADED:
	LD A,1
HOFT_SET_FLAGS:
	LD (HAS_FILE_ARG),A
	LD (IN_EDITOR_MODE),A
	XOR A
	LD (IS_SPLASH_SCREEN),A
	LD (DOC_MODIFIED),A
	LD (BLOCK_ACTIVE),A
	LD HL,0
	LD (CUR_COL),HL
	LD (TARGET_COL),HL
	LD (CUR_DOC_ROW),HL
	LD (TOP_DOC_ROW),HL
	LD (VIEW_LEFT_COL),HL
	OR A
	RET
COPY_PREFILL_TO_INPUT_BUF:
	LD HL,FAR_BDOS_DMA
COPY_HL_TO_INPUT_BUF:
	LD DE,INPUT_FILENAME_BUF
	LD C,0
CPTIB_LOOP:
	LD A,(HL)
	LD (DE),A
	OR A
	JR Z,CPTIB_DONE
	INC HL
	INC DE
	INC C
	JR CPTIB_LOOP
CPTIB_DONE:
	LD A,C
	LD (INPUT_BUF_LEN),A
	RET

;------------------------------------------------------------------------------
; TRAMP_VFS_EXEC: Host API trampoline to execute VFS filesystem request packet
;
; Purpose:
;   Copies request packet (or directly passes DE in Upper Common RAM) to
;   VFS_EXEC_REQUEST to perform headless FAT operations on behalf of plugins.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+101).
;
; Inputs:
;   DE = Pointer to FatVfsRequest structure (> 0x8000 in Upper Common RAM).
;
; Outputs:
;   Carry = 0 on success, Carry = 1 on error; req->status contains result.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_VFS_EXEC:
	PUSH BC
	PUSH DE
	PUSH HL

	; Copy 16-byte FatVfsRequest from caller DE to VFS_REQ_PKT
	PUSH DE
	LD HL,VFS_REQ_PKT
	EX DE,HL
	LD BC,16
	LDIR
	POP IX

	; Redirect Far-RAM VFS_CMD_LIST_DIR buffer (< 0x8000) via DIR_NAMES_BUF
	LD A,(VFS_REQ_CMD)
	CP 1
	JR NZ,TVE_CHK_FAR
	LD A,(VFS_REQ_BUFFER+1)
	CP 80H
	JR NC,TVE_CHK_LFN_IN
	LD HL,DIR_NAMES_BUF
	LD (VFS_REQ_BUFFER),HL
TVE_CHK_LFN_IN:
	IFDEF TARGET_NEXT_CPM
	; Redirect Far-RAM LFN buffer (VFS_REQ_START_LINE) via DIR_LFN_BUF
	LD A,(VFS_REQ_FLAGS)
	AND 01H				; VFS_FLAG_LFN
	JR Z,TVE_CHK_FAR
	LD A,(VFS_REQ_START_LINE+1)
	CP 80H
	JR NC,TVE_CHK_FAR
	LD HL,DIR_LFN_BUF
	LD (VFS_REQ_START_LINE),HL
	; Clamp max entries to DIR_LFN_MAX_ENTRIES (108) to fit LINE_STORAGE
	LD HL,(VFS_REQ_BUFSIZE)
	LD A,H
	OR A
	JR NZ,TVE_CLAMP_LFN
	LD A,L
	OR A
	JR Z,TVE_CLAMP_LFN
	CP DIR_LFN_MAX_ENTRIES + 1
	JR C,TVE_CHK_FAR
TVE_CLAMP_LFN:
	LD HL,DIR_LFN_MAX_ENTRIES
	LD (VFS_REQ_BUFSIZE),HL
	ENDIF
TVE_CHK_FAR:
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JR Z,TVE_EXEC_DIRECT

	; Preserve caller Far RAM bank
	LD A,(PLUGIN_FAR_BANK)
	PUSH AF

	; Switch to CPM_USER_BANK to run host VFS subsystem
	LD A,(CPM_USER_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	IFNDEF TARGET_NEXT_NATIVE
	EI
	ENDIF

	CALL VFS_EXEC_REQUEST
	POP BC				; B = Caller Far RAM bank
	PUSH AF				; Preserve VFS return status

	; Restore caller Far RAM bank (keep DI while Far RAM is mapped!)
	DI
	LD A,B
	LD (PLUGIN_FAR_BANK),A
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	LD A,1
	LD (PLUGIN_IS_FAR_EXEC),A
	POP AF				; Restore VFS return status
	JR TVE_RESTORE_STATUS

TVE_EXEC_DIRECT:
	CALL VFS_EXEC_REQUEST

TVE_RESTORE_STATUS:
	; Copy unit (+1), status (+2), and count (+10..11) back to caller (IX)
	PUSH AF
	LD A,(VFS_REQ_UNIT)
	LD (IX+1),A
	LD A,(VFS_REQ_STATUS)
	LD (IX+2),A
	LD HL,(VFS_REQ_COUNT)
	LD (IX+10),L
	LD (IX+11),H

	; Copy DIR_NAMES_BUF -> caller Far RAM buffer for VFS_CMD_LIST_DIR
	OR A
	JR NZ,TVE_RET_DONE
	LD A,(IX+0)
	CP 1
	JR NZ,TVE_RET_DONE
	LD A,H
	OR L
	JR Z,TVE_RET_DONE
	LD A,(IX+7)
	CP 80H
	JR NC,TVE_CHK_LFN_OUT
	; Compute BC = count * 13 (HL = count)
	PUSH HL
	LD D,H
	LD E,L
	ADD HL,HL			; *2
	ADD HL,DE			; *3
	ADD HL,HL			; *6
	ADD HL,HL			; *12
	ADD HL,DE			; *13
	LD B,H
	LD C,L
	LD E,(IX+6)
	LD D,(IX+7)
	LD HL,DIR_NAMES_BUF
	LDIR
	POP HL
TVE_CHK_LFN_OUT:
	IFDEF TARGET_NEXT_CPM
	; Copy DIR_LFN_BUF -> caller Far RAM LFN buffer when VFS_FLAG_LFN set
	LD A,(IX+3)
	AND 01H				; VFS_FLAG_LFN
	JR Z,TVE_RET_DONE
	LD A,(IX+13)
	CP 80H
	JR NC,TVE_RET_DONE
	; Compute BC = count * 24 (HL = count)
	ADD HL,HL			; *2
	LD D,H
	LD E,L				; DE = *2
	ADD HL,HL			; *4
	ADD HL,DE			; *6
	ADD HL,HL			; *12
	ADD HL,HL			; *24
	LD B,H
	LD C,L
	LD E,(IX+12)
	LD D,(IX+13)
	LD HL,DIR_LFN_BUF
	LDIR
	ENDIF
TVE_RET_DONE:
	POP AF
	POP HL
	POP DE
	POP BC
	RET

;------------------------------------------------------------------------------
; TRAMP_SAVE_PLUGIN_CFG: Host API trampoline to save plugin config to disk
;
; Purpose:
;   Copies 128 bytes from DE to CFG_IO_BUF and calls HOST_SAVE_PLUGIN_CFG_DISK
;   across memory banks to write PLUGIN.CFG.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+67).
;
; Inputs:
;   DE = Pointer to 128-byte configuration buffer.
;
; Outputs:
;   Carry = 0 on success, Carry = 1 on disk error.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_SAVE_PLUGIN_CFG:
	; Input: DE = pointer to 256-byte buffer
	LD HL,CFG_IO_BUF
	EX DE,HL			; HL = user buffer, DE = CFG_IO_BUF
	LD BC,PLUGIN_CFG_BUF_SIZE
	LDIR
	LD HL,HOST_SAVE_PLUGIN_CFG_DISK
	JR TRAMP_FAR_CALL

;------------------------------------------------------------------------------
; TRAMP_LOAD_PLUGIN_CFG: Host API trampoline to load plugin config from disk
;
; Purpose:
;   Calls HOST_LOAD_PLUGIN_CFG_DISK across memory banks and copies 256 bytes
;   from CFG_IO_BUF into caller's buffer at DE.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+70).
;
; Inputs:
;   DE = Pointer to destination 256-byte buffer.
;
; Outputs:
;   Carry = 0 on success, Carry = 1 on read error or file not found.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_LOAD_PLUGIN_CFG:
	; Input: DE = pointer to 256-byte buffer
	PUSH DE				; Preserve destination
	LD HL,HOST_LOAD_PLUGIN_CFG_DISK
	CALL TRAMP_FAR_CALL
	POP DE
	RET C				; On read error, return Carry = 1
	LD HL,CFG_IO_BUF
	LD BC,PLUGIN_CFG_BUF_SIZE
	LDIR
	OR A
	RET

;------------------------------------------------------------------------------
; TRAMP_RENDER_STATUS_BAR: Host API trampoline to redraw editor status bar
;
; Purpose:
;   Calls RENDER_STATUS_BAR across memory banks to refresh status line.
;
; Call Usage / Protocol:
;   Called via PLUGIN_HOST_API jump vector (+73).
;
; Inputs:
;   None.
;
; Outputs:
;   Status bar updated on terminal.
;
; Preserves / Modifies:
;   Preserves caller bank context.
;------------------------------------------------------------------------------
TRAMP_RENDER_STATUS_BAR:
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,RENDER_STATUS_BAR
	LD HL,RENDER_STATUS_BAR
	JP TRAMP_FAR_CALL

;------------------------------------------------------------------------------
; TRAMP_FAR_CALL: Core cross-bank subroutine invocation trampoline
;
; Purpose:
;   Switches from calling Far RAM bank to CPM_USER_BANK, calls Bank 0 function
;   at HL, preserves return status and flags, and restores Far RAM bank.
;
; Call Usage / Protocol:
;   Called via CALL from Host API trampolines.
;
; Inputs:
;   HL = Target function address in Bank 0.
;   AF, BC, DE passed as arguments to target function.
;
; Outputs:
;   Target return values returned in AF, BC, DE, HL; caller bank restored.
;
; Preserves / Modifies:
;   Preserves return flags from target function.
;------------------------------------------------------------------------------
TRAMP_DISPATCH_HL:
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,CALL_HL
	JR TRAMP_FAR_CALL

TRAMP_FAR_CALL:
	PUSH AF				; Preserve input AF (parameters)
	LD A,(CPM_USER_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	EI
	ENDIF
	POP AF				; Restore input AF
	CALL CALL_HL		; Call target function with original AF, BC, DE
	PUSH AF				; Preserve return AF (results & Carry)
	DI
	LD A,(PLUGIN_FAR_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	POP AF				; Restore return AF
	RET

;------------------------------------------------------------------------------
; TRAMP_HIDE_CURSOR / TRAMP_SHOW_CURSOR: Host API trampolines for cursor state
;
; Purpose:
;   Calls TERM_HIDE_CURSOR (+76) or TERM_SHOW_CURSOR (+79) across memory banks.
;------------------------------------------------------------------------------
TRAMP_HIDE_CURSOR:
	LD HL,TERM_HIDE_CURSOR
	JP TRAMP_DISPATCH_HL

TRAMP_SHOW_CURSOR:
	LD HL,TERM_SHOW_CURSOR
	JP TRAMP_DISPATCH_HL

;------------------------------------------------------------------------------
; TRAMP_BDOS: Host API trampoline to execute BDOS calls from Far RAM plugins
;
; Purpose:
;   Executes BDOS call across memory banks. Switches from Far RAM to
;   CPM_USER_BANK, invokes BDOS_ENTRY, and restores caller bank context.
;
; Inputs:
;   C = BDOS function code
;   DE = BDOS parameter (must point to Common RAM >= 0x8000)
;
; Outputs:
;   A = BDOS return status
;
; Preserves / Modifies:
;   Preserves BC, DE, HL; caller bank context restored.
;------------------------------------------------------------------------------
TRAMP_BDOS:
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,BDOS_ENTRY
	PUSH BC
	PUSH DE
	LD HL,BDOS_ENTRY
	CALL TRAMP_FAR_CALL
	POP DE
	POP BC
	RET

	IFDEF TARGET_NEXT_CPM
;------------------------------------------------------------------------------
; Active Far RAM Banking State (Slot 5, >= 0xA000, consecutive for 16-bit push)
;------------------------------------------------------------------------------
NEXT_CURRENT_SLOT3_FAR_PAGE: DB	0	; Active Slot 3 Far page (4K/8K mode)
NEXT_ACTIVE_IS_32K:	DB	0	; 1 if active plugin maps Slots 0..3

;------------------------------------------------------------------------------
; TRAMP_NEXTCPM_USERF: Host API trampoline for NextCPM BIOS USERF calls
;
; Purpose:
;   Executes NextCPM BIOS Function 30 (USERF). Restores TPA Bank 1 before
;   entering BIOS/NextZXOS with EI, then restores the caller's Far RAM mapping
;   (Slot 3 for 4K/8K plugins or Slots 0..3 for 16K/32K plugins) with DI.
;------------------------------------------------------------------------------
TRAMP_NEXTCPM_USERF:
	DI
	PUSH AF
	CALL NEXT_RESTORE_SLOT3_PAGE11
	POP AF
	EI
	EXX
	EX AF,AF'
	LD C,1
	CALL NEXTCPM_CALL_USERF
	DI
	AND A
	JR Z,TNU_USERF_OK
	EX AF,AF'
	EXX
	OR A				; Carry = 0 (BIOS error)
	JR TNU_RESTORE_SLOT3

TNU_USERF_OK:
	EX AF,AF'
	EXX

TNU_RESTORE_SLOT3:
	PUSH AF
	PUSH BC
	PUSH DE
	PUSH HL
	LD A,(NEXT_ACTIVE_IS_32K)
	OR A
	JR NZ,TNU_MAP_32K
	LD A,(NEXT_CURRENT_SLOT3_FAR_PAGE)
	OR A
	JR Z,TNU_NO_MAP
	CALL NEXT_MAP_SLOT3_PAGE_A
	JR TNU_NO_MAP
TNU_MAP_32K:
	LD A,(PLUGIN_FAR_BANK)
	CALL NEXT_MAP_SLOTS03_BANK_A
	EI
TNU_NO_MAP:
	POP HL
	POP DE
	POP BC
	POP AF
	RET

;------------------------------------------------------------------------------
; NEXT_BNKCALL: Dual-mode Far RAM plugin dispatcher for NextCPM (Slot 5)
;
; Purpose:
;   - 4K/8K plugins (bit 7 of HDR_CAPABILITIES_LO == 0 or sub-allocated):
;     maps single 8KB page into Slot 3 ($6000..$7FFF), runs relocated at 6100H.
;   - 16K/32K plugins (BASE_PAGE == 0 and bit 7 of HDR_CAPABILITIES_LO == 1):
;     maps all 4 8KB pages of Bank A into Slots 0..3 ($0000..$7FFF), executes
;     natively at 0100H..7FFFH without relocation.
;   Saves/restores outer (slot3_page, is_32k) on Slot 5 stack for nested calls
;   (e.g. 32K FILEMGR.PRL -> TRAMP_VFS_EXEC -> 8K NEXTFS.PRL).
;------------------------------------------------------------------------------
NEXT_BNKCALL:
	DI
	LD HL,(NEXT_CURRENT_SLOT3_FAR_PAGE)
	PUSH HL				; Save outer (slot3_page, is_32k)
	PUSH DE				; Preserve caller DE (e.g. VFS_REQ_PKT)
	PUSH BC				; Preserve caller BC

	LD D,A				; D = Target Far RAM Bank ID (0..11)
	ADD A,A
	ADD A,A
	LD C,A				; C = Bank * 4
	PUSH IX
	POP HL				; HL = entry addr (BASE_PAGE+1)*256+off
	LD A,H
	RLCA
	RLCA
	RLCA
	AND 07H
	ADD A,C
	ADD A,NEXT_FAR_RAM_BASE_PAGE	; A = physical 8KB page for entry slot
	LD C,A				; C = physical 8KB page

	; Map entry page into Slot 3 to check HDR_CAPABILITIES_LO (0x601C)
	; when H == 1 (dedicated BASE_PAGE == 0 plugin).
	CALL NEXT_MAP_SLOT3_PAGE_A
	LD A,H
	CP 01H
	JR NZ,NBC_SLOT3_MODE
	LD A,(0601CH)
	BIT 7,A
	JR NZ,NBC_SLOTS03_MODE

NBC_SLOT3_MODE:
	; 4K/8K plugin: keep Slot 3 mapped, adjust entry HL into $6000..$7FFF
	LD A,C
	LD (NEXT_CURRENT_SLOT3_FAR_PAGE),A
	XOR A
	LD (NEXT_ACTIVE_IS_32K),A
	LD A,H
	AND 01FH
	OR 060H
	LD H,A
	JR NBC_INVOKE

NBC_SLOTS03_MODE:
	; 16K/32K plugin: map Bank D across Slots 0..3; run natively at IX
	XOR A
	LD (NEXT_CURRENT_SLOT3_FAR_PAGE),A
	INC A
	LD (NEXT_ACTIVE_IS_32K),A
	LD A,D				; A = Target Far RAM Bank ID
	CALL NEXT_MAP_SLOTS03_BANK_A
	; Patch $0038 (unused PRL header pad 0x38..0xFF) with Slot 5 IM1
	; bridge and enable EI so NextCPM's 50 Hz VBlank keyboard-scan ISR
	; keeps firing continuously during 32KB plugin execution.
	PUSH HL
	LD A,0C3H
	LD (0038H),A
	LD HL,NEXT_FAR_IM1_ISR
	LD (0039H),HL
	POP HL
	EI

NBC_INVOKE:
	POP BC				; Restore caller BC
	POP DE				; Restore caller DE
	PUSH IY
	POP IX				; Pass IX = IY = PLUGIN_HOST_API
	CALL CALL_HL_IN_SLOT3

	; Epilogue: restore outer Far state & TPA Bank 1; preserve AF/BC/DE/HL
	DI
	EX (SP),HL			; HL = outer state, (SP) = return HL
	LD (NEXT_CURRENT_SLOT3_FAR_PAGE),HL
	POP HL				; Restore return HL
	CALL NEXT_RESTORE_SLOT3_PAGE11
	EI
	RET

CALL_HL_IN_SLOT3:
	JP (HL)

;------------------------------------------------------------------------------
; NEXT_BNKSEL: Switch NextCPM MMU between Host TPA Bank 1 and active Far Plugin
;
; Purpose:
;   If A == CPM_USER_BANK, restores host TPA Bank 1 and enables EI so host
;   routines/BDOS/BIOS execute safely. Otherwise disables DI and remaps either
;   Slots 0..3 for Bank A (when NEXT_ACTIVE_IS_32K == 1) or Slot 3 to
;   NEXT_CURRENT_SLOT3_FAR_PAGE (when NEXT_ACTIVE_IS_32K == 0).
;   Preserves BC, DE, HL.
;------------------------------------------------------------------------------
NEXT_BNKSEL:
	PUSH HL
	LD HL,CPM_USER_BANK
	CP (HL)
	JR Z,NBS3_HOST
	LD HL,NEXT_ACTIVE_IS_32K
	BIT 0,(HL)
	JR NZ,NBS3_32K
	LD A,(NEXT_CURRENT_SLOT3_FAR_PAGE)
	OR A
	JR Z,NBS3_DONE
	DI
	CALL NEXT_MAP_SLOT3_PAGE_A
	JR NBS3_DONE
NBS3_32K:
	DI
	CALL NEXT_MAP_SLOTS03_BANK_A
	; Re-enable IM1 only when mapping the active 32KB plugin bank
	; (whose $0038 holds JP NEXT_FAR_IM1_ISR; keep DI for peek/poke
	; of other banks).
	LD HL,PLUGIN_FAR_BANK
	CP (HL)
	JR NZ,NBS3_DONE
	EI
	JR NBS3_DONE
NBS3_HOST:
	DI
	CALL NEXT_RESTORE_SLOT3_PAGE11
	EI
NBS3_DONE:
	POP HL
	RET

;------------------------------------------------------------------------------
; NEXT_FAR_IM1_ISR: IM1 50Hz VBlank keyboard-scan bridge for 32KB Far plugins
;
; Runs in always-mapped Slot 5 (>= 0xA000). Temporarily switches Slots 0..3
; to TPA Bank 1, invokes NextCPM's native $0038 keyboard-scan ISR (F8AAh),
; and remaps the active 32KB Far RAM bank. Preserves both main and shadow
; registers so ChaCha20/X25519 EXX loops are 100% interrupt-safe.
;------------------------------------------------------------------------------
NEXT_FAR_IM1_ISR:
	PUSH AF
	EX AF,AF'
	PUSH AF
	EX AF,AF'
	EXX
	PUSH BC
	PUSH DE
	PUSH HL
	EXX
	CALL NEXT_RESTORE_SLOT3_PAGE11
	CALL 0038H
	DI
	LD A,(PLUGIN_FAR_BANK)
	CALL NEXT_MAP_SLOTS03_BANK_A
	EXX
	POP HL
	POP DE
	POP BC
	EXX
	EX AF,AF'
	POP AF
	EX AF,AF'
	POP AF
	EI
	RET

;------------------------------------------------------------------------------
; NEXT_MAP_SLOTS03_BANK_A: Map 32KB Far Bank A into Slots 0..3 ($0000..$7FFF)
;
; Runs in Slot 5 (>= $A000, fixed Bank 2 page 0x05) so clearing Port 0x1FFD
; bit 0 (exiting +3 All-RAM mode to unlock NextRegs 0x50..0x57) is safe.
; Maps 32 + A*4 + 0..3 into Slots 0..3 and keeps Common Slots 6..7 (06, 07).
; Preserves AF, BC, DE, HL.
;------------------------------------------------------------------------------
NEXT_MAP_SLOTS03_BANK_A:
	PUSH BC
	PUSH DE
	PUSH AF
	ADD A,A
	ADD A,A
	ADD A,NEXT_FAR_RAM_BASE_PAGE
	LD D,A				; D = base physical 8KB page
	LD BC,01FFDH
	XOR A
	OUT (C),A			; Exit +3 All-RAM mode
	LD BC,NEXT_PORT_REG_SELECT
	LD A,050H
	OUT (C),A
	INC B
	OUT (C),D			; Slot 0 = P + 0
	INC D
	DEC B
	LD A,051H
	OUT (C),A
	INC B
	OUT (C),D			; Slot 1 = P + 1
	INC D
	DEC B
	LD A,052H
	OUT (C),A
	INC B
	OUT (C),D			; Slot 2 = P + 2
	INC D
	DEC B
	LD A,053H
	OUT (C),A
	INC B
	OUT (C),D			; Slot 3 = P + 3
	DEC B
	LD A,056H
	OUT (C),A
	INC B
	LD A,006H			; Slot 6 = Common page 0x06
	OUT (C),A
	DEC B
	LD A,057H
	OUT (C),A
	INC B
	LD A,007H			; Slot 7 = Common page 0x07
	OUT (C),A
	POP AF
	POP DE
	POP BC
	RET

;------------------------------------------------------------------------------
; NEXT_MAP_SLOT3_PAGE_A: Map Far RAM 8KB page A into Slot 3 ($6000..$7FFF)
;
; Runs in Slot 5 (>= $A000, fixed Bank 2 page 0x05) so clearing Port 0x1FFD
; bit 0 (exiting +3 All-RAM mode to unlock NextReg 0x50..0x57) is safe.
; Preserves BC, DE, HL.
;------------------------------------------------------------------------------
NEXT_MAP_SLOT3_PAGE_A:
	PUSH BC
	PUSH AF
	LD BC,01FFDH
	XOR A
	OUT (C),A			; Exit +3 All-RAM mode
	LD BC,NEXT_PORT_REG_SELECT
	LD A,050H
	OUT (C),A
	INC B
	XOR A				; Slot 0 = TPA page 0x00
	OUT (C),A
	DEC B
	LD A,051H
	OUT (C),A
	INC B
	LD A,001H			; Slot 1 = TPA page 0x01
	OUT (C),A
	DEC B
	LD A,052H
	OUT (C),A
	INC B
	LD A,002H			; Slot 2 = TPA page 0x02
	OUT (C),A
	DEC B
	LD A,056H
	OUT (C),A
	INC B
	LD A,006H			; Slot 6 = Common page 0x06
	OUT (C),A
	DEC B
	LD A,057H
	OUT (C),A
	INC B
	LD A,007H			; Slot 7 = Common page 0x07
	OUT (C),A
	DEC B
	LD A,053H
	OUT (C),A
	POP AF
	INC B
	OUT (C),A			; Slot 3 = target Far RAM page A
	POP BC
	RET

;------------------------------------------------------------------------------
; NEXT_RESTORE_SLOT3_PAGE11: Restore NextCPM +3 All-RAM TPA Bank 1 (00..07)
;------------------------------------------------------------------------------
NEXT_RESTORE_SLOT3_PAGE11:
	PUSH BC
	PUSH AF
	LD BC,01FFDH
	LD A,001H			; +3 All-RAM config 0,1,2,3 (TPA Bank 1)
	OUT (C),A
	POP AF
	POP BC
	RET

	ELSE
	IFDEF TARGET_NEXT
;------------------------------------------------------------------------------
; NEXT_BNKCALL: Execute Far RAM entry point (IX) in Next MMU Far RAM Bank A
;
; Purpose:
;   Saves MMU Slots 0..3 ($0000..$7FFF, NextRegs 0x50..0x53) on stack (nesting
;   safe) and snapshots user slots into NEXT_SAVED_MMU_SLOTS at depth 0, maps
;   the 4 8KB pages of Far RAM Bank A into Slots 0..3, sets IX = IY = Host API,
;   invokes the entry address via HL, and restores original MMU Slots 0..3.
;------------------------------------------------------------------------------
NEXT_BNKCALL:
	DI
	LD (NEXT_BC_TMP_BC),BC
	LD (NEXT_BC_TMP_DE),DE
	LD (NEXT_BC_TMP_BNK),A

	; Read current MMU Slots 0..3 into NEXT_BC_CUR_SLOTS & push onto stack
	LD HL,NEXT_BC_CUR_SLOTS
	LD D,050H
	LD E,4
NBC_RD_LP:
	LD BC,NEXT_PORT_REG_SELECT
	OUT (C),D
	INC B
	IN A,(C)
	LD (HL),A
	INC HL
	INC D
	DEC E
	JR NZ,NBC_RD_LP

	LD HL,(NEXT_BC_CUR_SLOTS)
	PUSH HL
	LD HL,(NEXT_BC_CUR_SLOTS + 2)
	PUSH HL

	; Snapshot SE.NEX user Slots 0..3 at outermost call (depth == 0)
	LD A,(NEXT_BNK_DEPTH)
	OR A
	JR NZ,NBC_DEPTH_INC
	LD HL,NEXT_BC_CUR_SLOTS
	LD DE,NEXT_SAVED_MMU_SLOTS
	LD BC,4
	LDIR
NBC_DEPTH_INC:
	LD HL,NEXT_BNK_DEPTH
	INC (HL)

	; Map target Far RAM bank A into Slots 0..3
	LD A,(NEXT_BC_TMP_BNK)
	CALL NEXT_BNKSEL

	; Pass IX = IY = PLUGIN_HOST_API and jump to entry (old IX) via HL
	PUSH IX
	POP HL
	PUSH IY
	POP IX
	LD BC,(NEXT_BC_TMP_BC)
	LD DE,(NEXT_BC_TMP_DE)
	CALL NEXT_CALL_HL

	; Preserve return AF, BC, DE, HL across MMU slot restoration
	LD (NEXT_BC_TMP_BC),BC
	LD (NEXT_BC_TMP_DE),DE
	LD (NEXT_BC_TMP_HL),HL
	PUSH AF
	POP HL
	LD (NEXT_BC_TMP_AF),HL

	LD HL,NEXT_BNK_DEPTH
	DEC (HL)

	POP HL
	LD (NEXT_BC_CUR_SLOTS + 2),HL
	POP HL
	LD (NEXT_BC_CUR_SLOTS),HL
	LD HL,NEXT_BC_CUR_SLOTS
	CALL NBS_WRITE_4SLOTS

	LD HL,(NEXT_BC_TMP_AF)
	PUSH HL
	POP AF
	LD BC,(NEXT_BC_TMP_BC)
	LD DE,(NEXT_BC_TMP_DE)
	LD HL,(NEXT_BC_TMP_HL)
	RET

NEXT_CALL_HL:
	JP (HL)

;------------------------------------------------------------------------------
; NEXT_BNKSEL: Switch Next MMU Slots 0..3 ($0000..$7FFF) to Bank A or User Bank
;
; Purpose:
;   If A == CPM_USER_BANK, restores saved MMU Slots 0..3 from
;   NEXT_SAVED_MMU_SLOTS. Otherwise maps the 4 8KB pages of Far RAM Bank A
;   (NEXT_FAR_RAM_BASE_PAGE + A * 4) into NextRegs 0x50..0x53 with interrupts
;   disabled. Preserves BC, DE, HL.
;------------------------------------------------------------------------------
NEXT_BNKSEL:
	PUSH BC
	PUSH DE
	PUSH HL
	LD HL,CPM_USER_BANK
	CP (HL)
	JR Z,NBS_RESTORE_USER
	DI
	ADD A,A
	ADD A,A
	ADD A,NEXT_FAR_RAM_BASE_PAGE
	LD L,A
	LD D,050H
	LD E,4
NBS_MAP_FAR:
	LD BC,NEXT_PORT_REG_SELECT
	OUT (C),D
	LD BC,NEXT_PORT_REG_DATA
	OUT (C),L
	INC L
	INC D
	DEC E
	JR NZ,NBS_MAP_FAR
	JR NBS_DONE

NBS_RESTORE_USER:
	LD HL,NEXT_SAVED_MMU_SLOTS
	CALL NBS_WRITE_4SLOTS
NBS_DONE:
	POP HL
	POP DE
	POP BC
	RET

NBS_WRITE_4SLOTS:
	LD D,050H
	LD E,4
NBS_REST_LOOP:
	LD BC,NEXT_PORT_REG_SELECT
	OUT (C),D
	INC B
	LD A,(HL)
	OUT (C),A
	INC HL
	INC D
	DEC E
	JR NZ,NBS_REST_LOOP
	RET

NEXT_SAVED_MMU_SLOTS:
	DS 4
NEXT_BC_CUR_SLOTS:
	DS 4
NEXT_BNK_DEPTH:
	DB 0
NEXT_BC_TMP_BNK:
	DB 0
NEXT_BC_TMP_AF:
	DW 0
NEXT_BC_TMP_BC:
	DW 0
NEXT_BC_TMP_DE:
	DW 0
NEXT_BC_TMP_HL:
	DW 0
	ENDIF
	ENDIF

;------------------------------------------------------------------------------
; EXEC_PLUGIN_MGR_ACTION: Execute specific entry point of PLUGIN.PRL via HBIOS
;
; Purpose:
;   Sets Host API geometry and context fields, sets IX to entry point
;   0x0100 + C * 3, sets IY to PLUGIN_HOST_API, sets Far RAM bank, and invokes
;   HBIOS HB_BNKCALL (0xFFF9) or Next MMU NEXT_BNKCALL.
;
; Call Usage / Protocol:
;   Called via CALL to launch Plugin Manager actions (0..3).
;
; Inputs:
;   C = Action index (0 = Manager UI, 1 = Popup, 2 = About, 3 = Autoload).
;
; Outputs:
;   Returns registers and Carry flag from PLUGIN.PRL.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
EXEC_PLUGIN_MGR_ACTION:
	; Input: C = Action index (0 = Plugin Manager, 1 = Context Popup, 2 =
	; About)
	; Output: Returns Carry and registers from PLUGIN.PRL
	LD A,1
	LD (PLUGIN_IS_FAR_EXEC),A
	; Synchronize screen geometry and context in Host API (+14, +15, +16,
	; +17)
	LD A,(ACTIVE_COLS)
	LD (HOST_API_COLS),A
	LD A,(POPUP_CONTEXT_ID)
	LD (HOST_API_CONTEXT),A
	LD A,(ACTIVE_ROWS)
	LD (HOST_API_ROWS),A
	LD A,0FFH
	LD (HOST_API_MGR_SLOT),A

	; Calculate entry address: 0x0100 + C * 3
	LD HL,0100H
	LD A,C
	OR A
	JR Z,EPMA_ENTRY
	ADD A,A				; C * 2
	ADD A,C				; C * 3
	LD C,A
	LD B,0
	ADD HL,BC
EPMA_ENTRY:
	PUSH HL
	POP IX			; IX = entry point (0x0100, 0x0103, 0x0106)
	LD IY,PLUGIN_HOST_API
	LD A,(PLUGIN_MGR_BANK)
	LD (PLUGIN_FAR_BANK),A	; In case host trampolines need PLUGIN_FAR_BANK
	DI
	IFDEF TARGET_NEXT
	CALL NEXT_BNKCALL
	ELSE
	CALL 0FFF9H			; HB_BNKCALL
	ENDIF
	IFNDEF TARGET_NEXT_NATIVE
	EI
	ENDIF
	PUSH AF
	XOR A
	LD (PLUGIN_IS_FAR_EXEC),A
	POP AF
	RET

;------------------------------------------------------------------------------
; BORROW_PLUGIN_MGR_BANK: Reserve dedicated Far RAM bank for PLUGIN.PRL
;
; Purpose:
;   Decrements EXT_BANK_COUNT (requiring >= 2 banks) and allocates a dedicated
;   Far RAM bank for hosting PLUGIN.PRL permanently in memory.
;
; Call Usage / Protocol:
;   Called via CALL from ENSURE_PLUGIN_MGR_LOADED.
;
; Inputs:
;   EXT_BANK_COUNT, EXT_BANK_TABLE.
;
; Outputs:
;   Carry = 0, A = allocated Far RAM bank ID; Carry = 1 if insufficient banks.
;
; Preserves / Modifies:
;   Clobbers AF, DE, HL; preserves BC.
;------------------------------------------------------------------------------
BORROW_PLUGIN_MGR_BANK:
	LD A,(EXT_BANK_COUNT)
	CP 2
	JR C,BPMB_FAIL			; Keep at least 1 bank for document
	DEC A
	LD (EXT_BANK_COUNT),A		; Decrement available document banks
	LD E,A
	LD D,0
	LD HL,EXT_BANK_TABLE
	ADD HL,DE
	LD A,(HL)			; A = Stolen Far RAM Bank ID
	OR A				; Carry = 0
	RET
BPMB_FAIL:
	SCF
	RET

;------------------------------------------------------------------------------
; ENSURE_PLUGIN_MGR_LOADED: Ensure PLUGIN.PRL is loaded into dedicated bank
;
; Purpose:
;   Checks PLUGIN_MGR_LOADED flag. If not loaded, verifies Far RAM bank count,
;   borrows bank, reads PLUGIN.PRL via BDOS, copies payload to Far RAM bank,
;   and executes Action 3 (Autoload plugins from PLUGIN.CFG).
;
; Call Usage / Protocol:
;   Called via CALL on editor startup and when opening Plugin Manager.
;
; Inputs:
;   None.
;
; Outputs:
;   Carry = 0 if loaded; Carry = 1 on file open or read error.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
ENSURE_PLUGIN_MGR_LOADED:
	LD A,(PLUGIN_MGR_LOADED)
	OR A
	RET NZ				; Already loaded! Carry = 0

	; Check if plugin manager autoload is disabled in config
	LD A,(CFG_AUTOLOAD_PLUGIN_MGR)
	OR A
	JP Z,EPML_FAIL

	; Check if Far RAM is available (at least 2 banks: 1 for doc, 1 for
	; plugin mgr)
	LD A,(EXT_BANK_COUNT)
	CP 2
	JP C,EPML_FAIL

	; Borrow a dedicated Far RAM bank for PLUGIN.PRL (not in
	; BORROWED_BANKS_TBL)
	CALL BORROW_PLUGIN_MGR_BANK
	JP C,EPML_FAIL
	LD (PLUGIN_MGR_BANK),A

	; Open PLUGIN.PRL
	LD HL,STR_DEF_PLUGIN_MGR
	CALL PARSE_STRING_TO_PLUGIN_FCB

	; Query current user
	LD E,0FFH
	LD C,32
	CALL BDOS_ENTRY
	LD (PLUGIN_ORIG_USER),A

	; Target user
	LD A,(PLUGIN_USER_AREA)
	LD E,A
	LD C,32
	CALL BDOS_ENTRY

	; Open file
	LD DE,PLUGIN_FCB
	LD C,15
	CALL BDOS_ENTRY
	CP 0FFH
	JP Z,EPML_FILE_ERR

	; Set BDOS DMA to LINE_STORAGE + 4096
	LD DE,LINE_STORAGE + 4096
	LD C,26
	CALL BDOS_ENTRY

	; Read first 2 sectors (256-byte header)
	LD DE,PLUGIN_FCB
	LD C,20
	CALL BDOS_ENTRY
	OR A
	JP NZ,EPML_READ_ERR

	LD DE,LINE_STORAGE + 4096 + 128
	LD C,26
	CALL BDOS_ENTRY

	LD DE,PLUGIN_FCB
	LD C,20
	CALL BDOS_ENTRY
	OR A
	JP NZ,EPML_READ_ERR

	; Copy 256-byte header to PLUGIN_MGR_BANK at 0x0000
	LD A,(PLUGIN_MGR_BANK)
	LD D,A
	LD A,(CPM_USER_BANK)
	LD E,A
	LD HL,256
	CALL DO_SYSSETCPY

	LD HL,LINE_STORAGE + 4096
	LD DE,0000H
	CALL DO_SYSBNKCPY

	; Calculate sector count from PROG_SIZE at (LINE_STORAGE + 4096 + 1)
	LD HL,(LINE_STORAGE + 4096 + 1)		; PROG_SIZE
	IFDEF TARGET_NEXT_CPM
	; Include PRL relocation bitmap ((PROG_SIZE + 7) / 8) for Slot 3 reloc
	PUSH HL
	LD DE,7
	ADD HL,DE
	SRL H
	RR L
	SRL H
	RR L
	SRL H
	RR L
	POP DE
	ADD HL,DE
	ENDIF
	LD DE,127
	ADD HL,DE
	SRL H
	RR L
	SRL H
	RR L
	SRL H
	RR L
	SRL H
	RR L
	SRL H
	RR L
	SRL H
	RR L
	SRL H
	RR L
	LD (PAYLOAD_SECTORS_REMAIN),HL

	LD HL,0100H			; Code destination in PLUGIN_MGR_BANK
	LD (FAR_SECT_DEST),HL

EPML_SECTOR_LOOP:
	LD HL,(PAYLOAD_SECTORS_REMAIN)
	LD A,H
	OR L
	JR Z,EPML_SECTORS_DONE
	DEC HL
	LD (PAYLOAD_SECTORS_REMAIN),HL

	LD DE,LINE_STORAGE + 4096
	LD C,26
	CALL BDOS_ENTRY

	LD DE,PLUGIN_FCB
	LD C,20
	CALL BDOS_ENTRY
	OR A
	JP NZ,EPML_READ_ERR

	LD A,(PLUGIN_MGR_BANK)
	LD D,A
	LD A,(CPM_USER_BANK)
	LD E,A
	LD HL,128
	CALL DO_SYSSETCPY

	LD HL,LINE_STORAGE + 4096
	LD DE,(FAR_SECT_DEST)
	CALL DO_SYSBNKCPY

	LD HL,(FAR_SECT_DEST)
	LD DE,128
	ADD HL,DE
	LD (FAR_SECT_DEST),HL
	JR EPML_SECTOR_LOOP

EPML_SECTORS_DONE:
	IFDEF TARGET_NEXT_CPM
	; Relocate PLUGIN.PRL payload to Slot 3 (0x6100) using its Far header
	LD A,(PLUGIN_MGR_BANK)
	ADD A,A
	ADD A,A
	ADD A,NEXT_FAR_RAM_BASE_PAGE
	CALL NEXT_RELOCATE_FAR_PRL
	ELSE
	; Close FCB
	LD DE,PLUGIN_FCB
	LD C,16
	CALL BDOS_ENTRY
	ENDIF

	; Restore original user area
	LD A,(PLUGIN_ORIG_USER)
	LD E,A
	LD C,32
	CALL BDOS_ENTRY

	; Restore default DMA address
	LD DE,DEFAULT_DMA
	LD C,26
	CALL BDOS_ENTRY

	LD A,1
	LD (PLUGIN_MGR_LOADED),A
	LD C,3				; Action 3: Autoload from PLUGIN.CFG
	CALL EXEC_PLUGIN_MGR_ACTION
	OR A					; Carry = 0
	RET

EPML_READ_ERR:
	; Close FCB
	LD DE,PLUGIN_FCB
	LD C,16
	CALL BDOS_ENTRY

EPML_FILE_ERR:
	; Restore original user area
	LD A,(PLUGIN_ORIG_USER)
	LD E,A
	LD C,32
	CALL BDOS_ENTRY

	; Restore default DMA address
	LD DE,DEFAULT_DMA
	LD C,26
	CALL BDOS_ENTRY

	; Release bank
	LD A,(PLUGIN_MGR_BANK)
	CALL RELEASE_FAR_BANK

EPML_FAIL:
	XOR A
	LD (PLUGIN_MGR_LOADED),A
	SCF					; Carry = 1
	RET

;------------------------------------------------------------------------------
; AUTO_LOAD_PLUGIN_MGR: Probe and autoload Plugin Manager on editor startup
;
; Purpose:
;   Checks CFG_AUTOLOAD_PLUGIN_MGR setting and Far RAM availability; if enabled,
;   invokes ENSURE_PLUGIN_MGR_LOADED to pre-load plugins from PLUGIN.CFG.
;
; Call Usage / Protocol:
;   Called via CALL from START during initial program boot.
;
; Inputs:
;   CFG_AUTOLOAD_PLUGIN_MGR, EXT_BANK_COUNT.
;
; Outputs:
;   None.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
AUTO_LOAD_PLUGIN_MGR:
	LD A,(EXT_BANK_COUNT)
	CP 2
	JR NC,ALPM_CHK_CFG
	XOR A
	LD (CFG_AUTOLOAD_PLUGIN_MGR),A
	RET
ALPM_CHK_CFG:
	LD A,(CFG_AUTOLOAD_PLUGIN_MGR)
	CP PLUGIN_MODE_AUTOLOAD
	RET NZ
	JP ENSURE_PLUGIN_MGR_LOADED

;==============================================================================
; Plugin Configuration File Management (PLUGIN.CFG)
;==============================================================================
STR_PLUGIN_CFG_NAME:	DB	"PLUGIN  CFG"

;------------------------------------------------------------------------------
; INIT_PLUGIN_CFG_FCB: Initialize CFG_FCB with "PLUGIN  CFG" filename
;
; Purpose:
;   Sets default drive (0), copies "PLUGIN  CFG" into CFG_FCB, and clears
;   extent and record count fields.
;
; Call Usage / Protocol:
;   Called via CALL before opening or creating PLUGIN.CFG.
;
; Inputs:
;   None.
;
; Outputs:
;   CFG_FCB initialized.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
INIT_PLUGIN_CFG_FCB:
	LD DE,CFG_FCB
	XOR A
	LD (DE),A			; Default drive (0)
	INC DE
	LD HL,STR_PLUGIN_CFG_NAME
	LD BC,11
	LDIR
	EX DE,HL			; HL = CFG_FCB + 12
	LD B,24
	JP INIT_CFG_ZERO

;------------------------------------------------------------------------------
; BDOS_CFG_FCB: Helper to execute BDOS file operation on CFG_FCB
;
; Purpose:
;   Sets DE = CFG_FCB and jumps directly to BDOS_ENTRY.
;
; Call Usage / Protocol:
;   Called via CALL for PLUGIN.CFG operations.
;
; Inputs:
;   C = BDOS function code.
;
; Outputs:
;   A = BDOS return status.
;
; Preserves / Modifies:
;   Clobbers AF, DE.
;------------------------------------------------------------------------------
BDOS_CFG_FCB:
	LD DE,CFG_FCB
	JP BDOS_ENTRY

;------------------------------------------------------------------------------
; BDOS_CFG_DMA: Set BDOS DMA transfer address to CFG_IO_BUF
;
; Purpose:
;   Sets DE = CFG_IO_BUF and calls BDOS Set DMA (function 26).
;
; Call Usage / Protocol:
;   Called via CALL prior to reading or writing PLUGIN.CFG records.
;
; Inputs:
;   None.
;
; Outputs:
;   DMA address configured to CFG_IO_BUF.
;
; Preserves / Modifies:
;   Clobbers AF, DE.
;------------------------------------------------------------------------------
BDOS_CFG_DMA:
	LD DE,CFG_IO_BUF
	LD C,26
	JP BDOS_ENTRY

;------------------------------------------------------------------------------
; BDOS_RESTORE_DMA: Restore default BDOS DMA transfer address (0080H)
;
; Purpose:
;   Sets DE = DEFAULT_DMA (0080H) and calls BDOS Set DMA (function 26).
;
; Call Usage / Protocol:
;   Called via CALL following completion of PLUGIN.CFG I/O.
;
; Inputs:
;   None.
;
; Outputs:
;   DMA address restored to 0080H.
;
; Preserves / Modifies:
;   Clobbers AF, DE.
;------------------------------------------------------------------------------
BDOS_RESTORE_DMA:
	LD DE,DEFAULT_DMA
	LD C,26
	JP BDOS_ENTRY

;------------------------------------------------------------------------------
; HOST_SAVE_PLUGIN_CFG_DISK: Write 128-byte configuration to PLUGIN.CFG file
;
; Purpose:
;   Sets DMA to CFG_IO_BUF, deletes existing PLUGIN.CFG, creates new file,
;   writes 128-byte record from CFG_IO_BUF, closes file, and restores DMA.
;
; Call Usage / Protocol:
;   Called via CALL or JP from TRAMP_SAVE_PLUGIN_CFG.
;
; Inputs:
;   CFG_IO_BUF populated with 128 bytes of configuration data.
;
; Outputs:
;   Carry = 0 on success, Carry = 1 on disk error.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
HOST_SAVE_PLUGIN_CFG_DISK:
	CALL INIT_PLUGIN_CFG_FCB
	LD C,19				; Delete existing PLUGIN.CFG
	CALL BDOS_CFG_FCB
	CALL INIT_PLUGIN_CFG_FCB
	LD C,22				; Make PLUGIN.CFG
	CALL BDOS_CFG_FCB
	INC A
	JR Z,HSPC_ERR
	LD HL,CFG_IO_BUF
	LD B,PLUGIN_CFG_BUF_SIZE / 128	; 4 sectors (512 bytes)
HSPC_WR_LOOP:
	PUSH BC
	PUSH HL
	EX DE,HL
	LD C,26				; Set DMA to current sector
	CALL BDOS_ENTRY
	LD C,21				; Write sequential sector
	CALL BDOS_CFG_FCB
	POP HL
	POP BC
	OR A
	JR NZ,HSPC_ERR_CLOSE
	LD DE,128
	ADD HL,DE
	DJNZ HSPC_WR_LOOP
	LD C,16				; Close file
	CALL BDOS_CFG_FCB
	INC A
	JR Z,HSPC_ERR
	CALL BDOS_RESTORE_DMA
	OR A				; Carry = 0 (Success)
	RET

HSPC_ERR_CLOSE:
	LD C,16
	CALL BDOS_CFG_FCB
HSPC_ERR:
	CALL BDOS_RESTORE_DMA
	SCF				; Carry = 1 (Error)
	RET

;------------------------------------------------------------------------------
; HOST_LOAD_PLUGIN_CFG_DISK: Read 512-byte configuration from PLUGIN.CFG file
;
; Purpose:
;   Sets DMA to CFG_IO_BUF, opens PLUGIN.CFG, reads up to 512 bytes (4 CP/M
;   sectors) into CFG_IO_BUF, closes file, and restores DMA to 0080H.
;
; Call Usage / Protocol:
;   Called via CALL or JP from TRAMP_LOAD_PLUGIN_CFG.
;
; Inputs:
;   None.
;
; Outputs:
;   Carry = 0 on success; Carry = 1 on file not found or read error.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
HOST_LOAD_PLUGIN_CFG_DISK:
	CALL INIT_PLUGIN_CFG_FCB
	LD C,15				; Open
	CALL BDOS_CFG_FCB
	INC A
	JR Z,HLPC_NOT_FOUND

	; Pre-fill CFG_IO_BUF (512 bytes) with 1AH (CP/M EOF)
	LD HL,CFG_IO_BUF
	LD (HL),1AH
	LD DE,CFG_IO_BUF+1
	LD BC,PLUGIN_CFG_BUF_SIZE - 1
	LDIR

	LD HL,CFG_IO_BUF
	LD B,PLUGIN_CFG_BUF_SIZE / 128	; Read up to 4 sectors (512 bytes)
HLPC_RD_LOOP:
	PUSH BC
	PUSH HL
	EX DE,HL
	LD C,26				; Set DMA to current sector
	CALL BDOS_ENTRY
	LD C,20				; Read sequential sector
	CALL BDOS_CFG_FCB
	POP HL
	POP BC
	OR A
	JR NZ,HLPC_RD_EOF
	LD DE,128
	ADD HL,DE
	DJNZ HLPC_RD_LOOP
	JR HLPC_CLOSE_OK
HLPC_RD_EOF:
	LD A,B
	CP PLUGIN_CFG_BUF_SIZE / 128	; EOF on very first sector -> error
	JR Z,HLPC_READ_ERR
HLPC_CLOSE_OK:
	LD C,16				; Close
	CALL BDOS_CFG_FCB
	CALL BDOS_RESTORE_DMA
	OR A				; Carry = 0 (Success)
	RET

HLPC_READ_ERR:
	LD C,16				; Close
	CALL BDOS_CFG_FCB
	CALL BDOS_RESTORE_DMA
	SCF				; Carry = 1 (Error)
	RET
HLPC_NOT_FOUND:
	CALL BDOS_RESTORE_DMA
	SCF				; Carry = 1 (File not found)
	RET

;------------------------------------------------------------------------------
; HOST_CLEAR_DOCUMENT: Reset editor state and line table to empty document
;
; Purpose:
;   Initializes slot allocation table, resets line counts and cursor coordinates
;   to zero, clears cache dirty flags, and resets document modification flags.
;
; Call Usage / Protocol:
;   Called via CALL or JP from TRAMP_CLEAR_DOCUMENT.
;
; Inputs:
;   None.
;
; Outputs:
;   Document initialized to empty state.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
HOST_CLEAR_DOCUMENT:
	CALL INIT_SLOT_SYSTEM
	LD HL,0
	LD (DOC_TOTAL_LINES),HL
	LD (CUR_DOC_ROW),HL
	LD (TOP_DOC_ROW),HL
	LD (CACHE_START_ROW),HL
	LD (CUR_COL),HL
	LD (TARGET_COL),HL
	LD (VIEW_LEFT_COL),HL
	CALL CLEAR_CACHE_DIRTY_FLAGS
	XOR A
	LD (ACTIVE_LINE_DIRTY),A
	LD HL,0FFFFH
	LD (ACTIVE_LINE_ROW),HL
	XOR A
	LD (DOC_MODIFIED),A
	LD (DOC_IS_FAT),A
	DEC A
	LD (FAT_DOC_UNIT),A
	XOR A
	LD (BLOCK_ACTIVE),A
	LD (STATUS_OOM_FLAG),A
	LD (FILE_IS_TRUNCATED),A
	LD (ACTIVE_LINE_BUF),A
	LD HL,0
	LD (ACTIVE_LINE_LEN),HL
	RET

;------------------------------------------------------------------------------
; HOST_CHECKOUT_LINE: Checkout line HL into ACTIVE_LINE_BUF and return length
;
; Purpose:
;   Sets CUR_DOC_ROW to HL, checks out line from far RAM into ACTIVE_LINE_BUF,
;   measures line length, and returns length in BC and ACTIVE_LINE_LEN.
;
; Call Usage / Protocol:
;   Called via CALL or JP from TRAMP_CHECKOUT_LINE.
;
; Inputs:
;   HL = Line index to checkout.
;
; Outputs:
;   ACTIVE_LINE_BUF populated, BC = Line length.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
HOST_CHECKOUT_LINE:
	LD (CUR_DOC_ROW),HL
	CALL CHECKOUT_ACTIVE_LINE
	CALL GET_CUR_ROW_LEN
	LD (ACTIVE_LINE_LEN),DE
	LD B,D
	LD C,E				; BC = line length
	RET

;------------------------------------------------------------------------------
; HOST_COMMIT_LINE: Commit line buffer at DE to document line table at row HL
;
; Purpose:
;   Ensures null termination of line buffer at DE, checks whether line index HL
;   appends to end of document (HL == DOC_TOTAL_LINES) or overwrites existing
;   line (HL < DOC_TOTAL_LINES), and writes line data to far RAM storage.
;
; Call Usage / Protocol:
;   Called via CALL or JP from TRAMP_COMMIT_LINE.
;
; Inputs:
;   HL = Target line number.
;   DE = Pointer to line buffer (must reside in common RAM).
;   BC = Line length.
;
; Outputs:
;   Line committed to far RAM; Carry = 1 on out-of-memory.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
HOST_COMMIT_LINE:
	; Inputs:
	; HL = line number
	; DE = buffer pointer (must be in Common RAM)
	; BC = line length
	PUSH AF
	PUSH HL
	PUSH DE
	EX DE,HL
	ADD HL,BC
	LD (HL),0			; Defensively ensure null termination
	POP DE
	POP HL
	LD A,(ACTIVE_LINE_ROW)
	CP L
	JR NZ,HCL_NOT_ACTIVE
	LD A,(ACTIVE_LINE_ROW+1)
	CP H
	JR Z,HCL_ACTIVE_RESTORE

HCL_NOT_ACTIVE:
	; Line HL is not active line. Compare HL with DOC_TOTAL_LINES
	PUSH BC
	PUSH DE
	LD DE,(DOC_TOTAL_LINES)
	LD A,H
	CP D
	JR NZ,HCL_NOT_EQUAL
	LD A,L
	CP E
	JR NZ,HCL_NOT_EQUAL

	; HL == DOC_TOTAL_LINES -> Append mode
	POP DE				; Restore buffer pointer
	POP BC				; Restore length
	POP AF				; Clean stack
	CALL APPEND_LINE_SLOT		; BC = allocated slot ID, Carry on OOM
	RET C
	LD BC,(DOC_TOTAL_LINES)		; BC = line index
	EX DE,HL			; HL = buffer pointer
	CALL WRITE_FAR_LINE
	LD HL,(DOC_TOTAL_LINES)
	INC HL
	LD (DOC_TOTAL_LINES),HL
	OR A
	RET

HCL_NOT_EQUAL:
	; Check if HL < DOC_TOTAL_LINES
	EX DE,HL			; HL = DOC_TOTAL_LINES, DE = line_num
	OR A
	SBC HL,DE		; If line_num < DOC_TOTAL_LINES, Carry = 0, NZ
	EX DE,HL			; HL = line_num
	JR C,HCL_OUT_OF_BOUNDS		; line_num > DOC_TOTAL_LINES
	; HL < DOC_TOTAL_LINES -> Overwrite mode
	POP DE				; Restore buffer pointer
	POP BC				; Restore length
	POP AF				; Clean stack
	LD B,H
	LD C,L				; BC = line index
	EX DE,HL			; HL = buffer pointer
	CALL WRITE_FAR_LINE
	OR A
	RET

HCL_OUT_OF_BOUNDS:
	POP DE
	POP BC
HCL_ACTIVE_RESTORE:
	POP AF
HCL_ACTIVE:
	LD A,1
	LD (ACTIVE_LINE_DIRTY),A
	CALL COMMIT_ACTIVE_LINE
	OR A
	RET

;------------------------------------------------------------------------------
; HOST_SET_STATUS_MSG: Display status message in Tier 2 modal popup
;
; Purpose:
;   Tests if message pointer DE is non-null; if valid, invokes
;   SHOW_PLUGIN_STATUS_POPUP while preserving all working registers.
;
; Call Usage / Protocol:
;   Called via CALL or JP from TRAMP_SET_STATUS_MSG.
;
; Inputs:
;   DE = Pointer to null-terminated status message string.
;
; Outputs:
;   Modal popup displayed.
;
; Preserves / Modifies:
;   Preserves all registers (AF, BC, DE, HL).
;------------------------------------------------------------------------------
HOST_SET_STATUS_MSG:
	LD A,D
	OR E
	RET Z
	; Display plugin notification in centered Tier 2 modal pop-up
	PUSH AF
	PUSH BC
	PUSH DE
	PUSH HL
	CALL SHOW_PLUGIN_STATUS_POPUP
	POP HL
	POP DE
	POP BC
	POP AF
	RET

;------------------------------------------------------------------------------
; SHOW_PLUGIN_STATUS_POPUP: Center message and display modal status popup
;
; Purpose:
;   Initializes 50-character popup line buffer with border bars, calculates
;   centering padding, copies message text from DE into buffer, and invokes
;   SHOW_STATUS_EVENT_POPUP to render centered modal dialog box.
;
; Call Usage / Protocol:
;   Called via CALL from HOST_SET_STATUS_MSG.
;
; Inputs:
;   DE = Pointer to null-terminated status string.
;
; Outputs:
;   Popup dialog rendered on terminal.
;
; Preserves / Modifies:
;   Clobbers all working registers.
;------------------------------------------------------------------------------
SHOW_PLUGIN_STATUS_POPUP:
	; DE = pointer to plugin status string
	; Copy and center inside PLUGIN_POPUP_MSG_BUF (50 chars: "| ... |", 0)
	PUSH DE

	; 1. Initialize buffer with spaces enclosed in '|'
	LD HL,PLUGIN_POPUP_MSG_BUF
	LD (HL),'|'
	INC HL
	LD B,48
SPSP_INIT_SPACE:
	LD (HL),' '
	INC HL
	DJNZ SPSP_INIT_SPACE
	LD (HL),'|'
	INC HL
	LD (HL),0

	; 2. Measure string length in DE (max 46 chars)
	POP HL				; HL = source string
	PUSH HL
	LD C,0
SPSP_LEN_LOOP:
	LD A,(HL)
	OR A
	JR Z,SPSP_LEN_DONE
	CP '$'
	JR Z,SPSP_LEN_DONE
	INC HL
	INC C
	LD A,C
	CP 46
	JR C,SPSP_LEN_LOOP
SPSP_LEN_DONE:
	LD A,C
	OR A
	JR NZ,SPSP_CALC_PAD
	INC C				; at least 1
SPSP_CALC_PAD:
	; Calculate left offset: ((48 - C) / 2) + 1
	LD A,48
	SUB C
	SRL A
	INC A
	LD E,A
	LD D,0
	LD HL,PLUGIN_POPUP_MSG_BUF
	ADD HL,DE			; HL = target in buffer
	POP DE				; DE = source string
	LD B,C
SPSP_COPY_LOOP:
	LD A,(DE)
	LD (HL),A
	INC DE
	INC HL
	DJNZ SPSP_COPY_LOOP

	; 3. Invoke Tier 2 status event pop-up
	LD DE,STR_POPUP_PLUGIN_TITLE
	LD HL,PLUGIN_POPUP_MSG_BUF
	LD BC,STR_POPUP_BLANK_ROW
	LD A,(PLUGIN_IS_FAR_EXEC)
	OR A
	JP Z,SHOW_STATUS_EVENT_POPUP
	PUSH AF
	LD A,(CPM_USER_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	EI
	ENDIF
	CALL SHOW_STATUS_EVENT_POPUP
	DI
	LD A,(PLUGIN_FAR_BANK)
	IFDEF TARGET_NEXT
	CALL NEXT_BNKSEL
	ELSE
	CALL 0FFF3H
	ENDIF
	POP AF
	RET

	IFNDEF TARGET_NEXT_NATIVE
LOCAL_STACK_TOP:
	IFDEF TARGET_NEXT_CPM
	DS 192
	ELSE
	DS 96
	ENDIF
LOCAL_STACK:
	ENDIF

