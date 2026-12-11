;==============================================================================
; RUNCOM.ASM - Sandboxed CP/M .COM Quick-Run Launcher for SE.COM / SEC.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format - 4KB Far RAM Class
;
; Launches any already-built CP/M .COM binary directly inside SE.COM via
; Z80DBG.PRL's sandboxed 64KB Far RAM Quick-Run mode (no rebuild required):
;   - In Editor Mode: auto-runs <active_file>.COM if present, else opens the
;     Tier 1 *.COM file browser.
;   - From Splash Screen: opens the Tier 1 *.COM file browser and immediately
;     runs the selected .COM in full-screen sandboxed console view.
;
; Entry:
;   IX / IY = Pointer to PLUGIN_HOST_API vector (Upper Common RAM)
; Returns:
;   Action 0: A = 4 (EPT_CHAIN_Z80DBG), CY = 0
;   Action 1: A = 0 (About modal closed), CY = 0
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Plugin Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_RUNCOM_EXEC		; +0: Action 0 (Quick-Run .COM)
	JP	DO_RUNCOM_ABOUT		; +3: Action 1 (About Modal)
	SCF				; +6: Action 2 (Config - N/A)
	RET
	NOP

;------------------------------------------------------------------------------
; Host API Vector Offsets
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
OFF_FAR_DMA		EQU	94

;==============================================================================
; Action 0: Chain to Z80DBG.PRL in Quick-Run Mode (A = 4)
;==============================================================================
DO_RUNCOM_EXEC:
	CALL	INIT_HOST_API
	JR	C,RC_ERR
	; Populate one-shot "ZDBG" handoff in Upper Common RAM (FAR_DMA_PTR):
	;   [0..3]="ZDBG", [4]=1 (Quick-Run), [5]=0 (auto-detect or browse)
	LD	DE,(FAR_DMA_PTR)
	LD	A,'Z'
	LD	(DE),A
	INC	DE
	LD	A,'D'
	LD	(DE),A
	INC	DE
	LD	A,'B'
	LD	(DE),A
	INC	DE
	LD	A,'G'
	LD	(DE),A
	INC	DE
	LD	A,1
	LD	(DE),A			; QUICK_RUN_MODE = 1
	INC	DE
	XOR	A
	LD	(DE),A			; has_fcb = 0 (auto-load / browse)
	LD	A,4			; EPT_CHAIN_Z80DBG
	OR	A			; CY = 0
	RET

RC_ERR:
	LD	A,0FFH
	SCF
	RET

;==============================================================================
; Action 1: About Modal (Centered 56x9)
;==============================================================================
DO_RUNCOM_ABOUT:
	CALL	INIT_HOST_API
	JR	C,RC_ERR
	CALL	HOST_HIDE_CURSOR

	LD	A,(HOST_ROWS)
	SUB	9
	SRL	A
	INC	A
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
	CALL	READ_KEY_HYG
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

; Debounced UART poll for CSI/SS3 follow-up byte (~32ms @ 7.37 MHz).
WAIT_ESC_FOLLOW:
	LD	BC,600
WEF_LP:
	PUSH	BC
	CALL	HOST_CHECK_KEY
	POP	BC
	OR	A
	RET	NZ
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,WEF_LP
	RET

; Read key; return 27 only for standalone ESC, draining full CSI/SS3 tails.
READ_KEY_HYG:
	CALL	HOST_GET_KEY
	CP	27
	RET	NZ
	CALL	WAIT_ESC_FOLLOW
	JR	NZ,RKH_SEQ
	LD	A,27
	RET
RKH_SEQ:
	CALL	HOST_GET_KEY
	CP	'['
	JR	Z,RKH_CSI
	CP	'O'
	JR	Z,RKH_SS3
	XOR	A
	RET
RKH_SS3:
	CALL	WAIT_ESC_FOLLOW
	JR	Z,RKH_IGN
	CALL	HOST_GET_KEY
	XOR	A
	RET
RKH_CSI:
	CALL	WAIT_ESC_FOLLOW
	JR	Z,RKH_IGN
	CALL	HOST_GET_KEY
	CP	40H
	JR	C,RKH_CSI
	CP	7FH
	JR	NC,RKH_CSI
RKH_IGN:
	XOR	A
	RET

;==============================================================================
; Host API Initialization & Trampolines
;==============================================================================
INIT_HOST_API:
	LD	(HOST_API_PTR),IY
	LD	A,(IY+OFF_MAGIC)
	CP	'S'
	JR	NZ,IHA_FAIL
	LD	A,(IY+OFF_MAGIC+1)
	CP	'E'
	JR	NZ,IHA_FAIL
	LD	A,(IY+OFF_COLS)
	OR	A
	JR	NZ,IHA_COLS_OK
	LD	A,80
IHA_COLS_OK:
	LD	(HOST_COLS),A
	LD	A,(IY+OFF_ROWS)
	OR	A
	JR	NZ,IHA_ROWS_OK
	LD	A,24
IHA_ROWS_OK:
	LD	(HOST_ROWS),A
	LD	L,(IY+OFF_FAR_DMA)
	LD	H,(IY+OFF_FAR_DMA+1)
	LD	(FAR_DMA_PTR),HL
	OR	A
	RET
IHA_FAIL:
	SCF
	RET

CALL_HOST_VEC:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	ADD	HL,DE
	EX	(SP),HL
	RET

HOST_PUTC:
	PUSH	DE
	LD	DE,OFF_PUTC
	CALL	CALL_HOST_VEC
	POP	DE
	RET

HOST_GET_KEY:
	PUSH	DE
	LD	DE,OFF_GET_KEY
	CALL	CALL_HOST_VEC
	POP	DE
	RET

HOST_CHECK_KEY:
	PUSH	DE
	LD	DE,OFF_CHECK_KEY
	CALL	CALL_HOST_VEC
	POP	DE
	RET

HOST_LOCATE_RC:
	PUSH	DE
	LD	DE,OFF_LOCATE_RC
	CALL	CALL_HOST_VEC
	POP	DE
	RET

HOST_HIDE_CURSOR:
	PUSH	DE
	LD	DE,OFF_HIDE_CURSOR
	CALL	CALL_HOST_VEC
	POP	DE
	RET

HOST_SHOW_CURSOR:
	PUSH	DE
	LD	DE,OFF_SHOW_CURSOR
	CALL	CALL_HOST_VEC
	POP	DE
	RET

;==============================================================================
; Minimal Tier 2 Modal Drawing Helpers (56-col box)
;==============================================================================
UI_BORDER:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	CALL	HOST_LOCATE_RC
	LD	A,'+'
	CALL	HOST_PUTC
	LD	A,B
	SUB	2
	LD	B,A
UIB_LP:
	LD	A,C
	CALL	HOST_PUTC
	DJNZ	UIB_LP
	LD	A,'+'
	CALL	HOST_PUTC
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

UI_ROW_TEXT:
	; H=row, L=col, B=width, DE=str, A=flags (bit0=inv, bit1=center)
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(ROW_FLAGS),A
	CALL	HOST_LOCATE_RC
	LD	A,'|'
	CALL	HOST_PUTC
	LD	A,(ROW_FLAGS)
	BIT	0,A
	JR	Z,URT_NOINV
	LD	HL,STR_ANSI_INV
	CALL	UI_PUTS
URT_NOINV:
	; Compute string length in C
	PUSH	DE
	LD	C,0
URT_LEN:
	LD	A,(DE)
	OR	A
	JR	Z,URT_LD
	INC	DE
	INC	C
	JR	URT_LEN
URT_LD:
	POP	DE
	LD	A,B
	SUB	2			; interior width = 54
	LD	B,A
	LD	A,(ROW_FLAGS)
	BIT	1,A
	JR	Z,URT_PRINT
	; Left pad = (interior - len) / 2
	LD	A,B
	SUB	C
	JR	C,URT_PRINT
	SRL	A
	JR	Z,URT_PRINT
	PUSH	BC
	LD	B,A
URT_LPAD:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	URT_LPAD
	POP	BC
	LD	A,B
	SUB	C
	SRL	A
	LD	C,A
	LD	A,B
	SUB	C
	LD	B,A
URT_PRINT:
	LD	A,(DE)
	OR	A
	JR	Z,URT_RPAD
	LD	A,B
	OR	A
	JR	Z,URT_END
	LD	A,(DE)
	CALL	HOST_PUTC
	INC	DE
	DEC	B
	JR	URT_PRINT
URT_RPAD:
	LD	A,B
	OR	A
	JR	Z,URT_END
	LD	A,' '
	CALL	HOST_PUTC
	DEC	B
	JR	URT_RPAD
URT_END:
	LD	A,(ROW_FLAGS)
	BIT	0,A
	JR	Z,URT_DONE
	LD	HL,STR_ANSI_RST
	CALL	UI_PUTS
URT_DONE:
	LD	A,'|'
	CALL	HOST_PUTC
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

UI_PUTS:
	LD	A,(HL)
	OR	A
	RET	Z
	CALL	HOST_PUTC
	INC	HL
	JR	UI_PUTS

;==============================================================================
; Strings & Variables
;==============================================================================
STR_ANSI_INV:	DB	27,"[7m",0
STR_ANSI_RST:	DB	27,"[0m",0

STR_ABT_HDR:	DB	"ABOUT RUNCOM.PRL",0
STR_ABT_L1:
	DB	"  RUNCOM.PRL v"
	INCLUDE	"ver_gen/ver_runcom_raw.inc"
	DB	" - Sandboxed .COM Launcher",0
STR_ABT_L2:	DB	"  Engine : Z80DBG.PRL 64KB Far RAM Quick-Run",0
STR_ABT_L3:	DB	"  Memory : 4KB Far RAM Class (DYNAMIC)",0
STR_ABT_FTR:	DB	"[Enter] / [ESC] Close",0

HOST_API_PTR:	DW	0
FAR_DMA_PTR:	DW	0
HOST_COLS:	DB	80
HOST_ROWS:	DB	24
ROW_FLAGS:	DB	0
