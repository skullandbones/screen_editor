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
OFF_OPEN_TARGET		EQU	119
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

; Full-Geometry Console Buffer (up to 120 cols x 40 rows = 4,800 B)
CON_MAX_ROWS		EQU	40
CON_MAX_COLS		EQU	120
CON_BUF_SIZE		EQU	CON_MAX_ROWS * CON_MAX_COLS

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
	CALL	BP_CLEAR_ALL
	CALL	WP_CLEAR_ALL
	XOR	A
	LD	(CMD_ARGS_BUF),A
	LD	(LOWER_PANE),A
	LD	(WIDE_BOT_TRACE),A
	LD	(WP_ARMED),A
	LD	(IN_CONSOLE_VIEW),A
	LD	(CON_ABORT_FLAG),A
	LD	HL,0100H
	LD	(MEM_VIEW_ADDR),HL
	; Clamp runtime console geometry to CON_MAX_COLS x CON_MAX_ROWS
	LD	A,(HOST_COLS)
	CP	CON_MAX_COLS+1
	JR	C,ZD_CC_OK
	LD	A,CON_MAX_COLS
ZD_CC_OK:
	LD	(CON_CUR_COLS),A
	LD	A,(HOST_ROWS)
	CP	CON_MAX_ROWS+1
	JR	C,ZD_CR_OK
	LD	A,CON_MAX_ROWS
ZD_CR_OK:
	LD	(CON_CUR_ROWS),A
	; Detect 120x40 wide IDE mode (HOST_COLS >= 120 && HOST_ROWS >= 36)
	XOR	A
	LD	(IS_WIDE_UI),A
	LD	A,(HOST_COLS)
	CP	120
	JR	C,ZD_SZ_DN
	LD	A,(HOST_ROWS)
	CP	36
	JR	C,ZD_SZ_DN
	LD	A,1
	LD	(IS_WIDE_UI),A
ZD_SZ_DN:
	LD	A,0FFH
	LD	(TGT_USER),A
	CALL	BUILD_TARGET_FCB
	CALL	LOAD_AND_RESET_VM
	JR	NC,ZD_LOAD_OK
	CALL	DO_STARTUP_LOAD
	JP	C,ZD_EXIT_CLEAN
ZD_LOAD_OK:
	CALL	LOAD_SYMBOLS

ZD_MAIN_UI:
	CALL	UI_CLS
	CALL	SNAP_PREV_REGS
ZD_REDRAW:
	CALL	DRAW_DEBUG_SCREEN
ZD_KEY_LP:
	CALL	READ_NAV_KEY
	CP	'q'
	JP	Z,ZD_EXIT_CLEAN
	CP	'Q'
	JP	Z,ZD_EXIT_CLEAN
	CP	17			; Ctrl+Q
	JP	Z,ZD_EXIT_CLEAN
	CP	's'
	JP	Z,ZD_DO_STEP
	CP	'S'
	JP	Z,ZD_DO_STEP
	CP	'n'
	JP	Z,ZD_DO_NEXT
	CP	'N'
	JP	Z,ZD_DO_NEXT
	CP	'u'
	JP	Z,ZD_DO_OUT
	CP	'U'
	JP	Z,ZD_DO_OUT
	CP	'r'			; [R]un (primary)
	JP	Z,ZD_DO_GO
	CP	'R'
	JP	Z,ZD_DO_GO
	CP	'g'			; [G]o (alias for Run)
	JP	Z,ZD_DO_GO
	CP	'G'
	JP	Z,ZD_DO_GO
	CP	'x'			; [X] Reset target
	JP	Z,ZD_DO_RESET
	CP	'X'
	JP	Z,ZD_DO_RESET
	CP	18			; Ctrl+R Reset target
	JP	Z,ZD_DO_RESET
	CP	'c'			; [C] Full-screen Console View
	JP	Z,ZD_DO_CONSOLE
	CP	'C'
	JP	Z,ZD_DO_CONSOLE
	CP	29			; Ctrl+] Full-screen Console toggle
	JP	Z,ZD_DO_CONSOLE
	CP	'b'
	JP	Z,ZD_DO_BP
	CP	'B'
	JP	Z,ZD_DO_BP
	CP	'w'
	JP	Z,ZD_DO_WP
	CP	'W'
	JP	Z,ZD_DO_WP
	CP	'e'
	JP	Z,ZD_DO_EDIT
	CP	'E'
	JP	Z,ZD_DO_EDIT
	CP	't'
	JP	Z,ZD_DO_TRACE
	CP	'T'
	JP	Z,ZD_DO_TRACE
	CP	'o'
	JP	Z,ZD_DO_OPEN_SRC
	CP	'O'
	JP	Z,ZD_DO_OPEN_SRC
	CP	'm'
	JP	Z,ZD_DO_MEM
	CP	'M'
	JP	Z,ZD_DO_MEM
	CP	'l'
	JP	Z,ZD_DO_LOAD
	CP	'L'
	JP	Z,ZD_DO_LOAD
	CP	'a'
	JP	Z,ZD_DO_ARGS
	CP	'A'
	JP	Z,ZD_DO_ARGS
	CP	9			; Tab: Reg Memory / Trace Ring
	JP	Z,ZD_DO_TAB
	CP	'['
	JP	Z,ZD_MEM_UP
	CP	']'
	JP	Z,ZD_MEM_DN
	CP	'j'
	JP	Z,ZD_DO_GOTO
	CP	'J'
	JP	Z,ZD_DO_GOTO
	CP	'p'
	JP	Z,ZD_DO_FOLLOW
	CP	'P'
	JP	Z,ZD_DO_FOLLOW
	CP	80H			; Up arrow
	JP	Z,ZD_DO_UP
	CP	81H			; Down arrow
	JP	Z,ZD_DO_DOWN
	JP	ZD_KEY_LP

ZD_DO_STEP:
	LD	A,(VM_STATE)
	CP	VM_PAUSED
	JP	NZ,ZD_KEY_LP
	CALL	SNAP_PREV_REGS
	CALL	VCPU_EXEC_ONE
	LD	A,(WP_HIT_FLAG)
	OR	A
	JP	NZ,ZD_GO_WPHIT
	LD	A,(VM_STATE)
	CP	VM_PAUSED
	JR	NZ,ZDS_RED
	; Format "Ran: <DIS_BUF>" into status bar for immediate clarity
	LD	HL,(LAST_EXEC_PC)
	CALL	DISASM_AT
	LD	DE,STAT_DYN_BUF
	LD	HL,STR_ST_RAN
	CALL	FMT_STR
	LD	HL,DIS_BUF
	LD	B,22
ZDS_CP:
	LD	A,(HL)
	OR	A
	JR	Z,ZDS_CD
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	ZDS_CP
ZDS_CD:
	XOR	A
	LD	(DE),A
	LD	HL,STAT_DYN_BUF
	LD	(STAT_MSG_PTR),HL
ZDS_RED:
	LD	HL,(V_PC)
	LD	(DIS_VIEW_PC),HL
	JP	ZD_REDRAW

;------------------------------------------------------------------------------
; ZD_DO_NEXT: [N] Step Over CALL/RST/DJNZ/LDIR/CPIR/LDDR/CPDR
;------------------------------------------------------------------------------
ZD_DO_NEXT:
	LD	A,(VM_STATE)
	CP	VM_PAUSED
	JP	NZ,ZD_KEY_LP
	CALL	SNAP_PREV_REGS
	; Disassemble opcode at V_PC to inspect length & call/loop type
	LD	HL,(V_PC)
	CALL	DISASM_AT		; HL = next PC, DIS_BYTES[0..1]
	LD	(STEP_TGT_PC),HL
	LD	HL,(V_SP)
	LD	(STEP_START_SP),HL

	LD	A,(DIS_BYTES)
	CP	0CDH			; CALL nn
	JR	Z,ZDN_OVER
	CP	10H			; DJNZ e
	JR	Z,ZDN_OVER
	LD	B,A
	AND	0C7H
	CP	0C4H			; CALL cc,nn
	JR	Z,ZDN_OVER
	CP	0C7H			; RST p
	JR	Z,ZDN_OVER
ZDN_SINGLE:
	CALL	VCPU_EXEC_ONE
	LD	A,(WP_HIT_FLAG)
	OR	A
	JP	NZ,ZD_GO_WPHIT
	LD	HL,(V_PC)
	LD	(DIS_VIEW_PC),HL
	JP	ZD_REDRAW

ZDN_OVER:
	LD	A,VM_RUNNING
	LD	(VM_STATE),A
	CALL	DRAW_HEADER_BAR
	LD	B,64
ZDN_LP:
	PUSH	BC
	CALL	VCPU_EXEC_ONE
	POP	BC
	LD	A,(WP_HIT_FLAG)
	OR	A
	JP	NZ,ZD_GO_WPHIT
	LD	A,(VM_STATE)
	CP	VM_RUNNING
	JP	NZ,ZD_GO_DONE
	; Check if V_PC == STEP_TGT_PC AND V_SP >= STEP_START_SP
	LD	HL,(V_PC)
	LD	DE,(STEP_TGT_PC)
	OR	A
	SBC	HL,DE
	JR	NZ,ZDN_CHKBP
	LD	HL,(V_SP)
	LD	DE,(STEP_START_SP)
	OR	A
	SBC	HL,DE
	JR	C,ZDN_CHKBP
	LD	A,VM_PAUSED
	LD	(VM_STATE),A
	LD	HL,STR_ST_NEXT
	LD	(STAT_MSG_PTR),HL
	JP	ZD_GO_DONE
ZDN_CHKBP:
	CALL	BP_CHECK_PC
	JP	C,ZD_GO_BPHIT
	DJNZ	ZDN_LP
	CALL	POLL_BREAK_KEY
	JP	C,ZD_GO_BRK
	LD	B,64
	JR	ZDN_LP

;------------------------------------------------------------------------------
; ZD_DO_OUT: [U] Step Out until V_SP > STEP_START_SP (RET / RETI / RETN)
;------------------------------------------------------------------------------
ZD_DO_OUT:
	LD	A,(VM_STATE)
	CP	VM_PAUSED
	JP	NZ,ZD_KEY_LP
	CALL	SNAP_PREV_REGS
	LD	HL,(V_SP)
	LD	(STEP_START_SP),HL
	LD	A,VM_RUNNING
	LD	(VM_STATE),A
	CALL	DRAW_HEADER_BAR
	LD	B,64
ZDO_LP:
	PUSH	BC
	CALL	VCPU_EXEC_ONE
	POP	BC
	LD	A,(WP_HIT_FLAG)
	OR	A
	JP	NZ,ZD_GO_WPHIT
	LD	A,(VM_STATE)
	CP	VM_RUNNING
	JP	NZ,ZD_GO_DONE
	; Check if V_SP > STEP_START_SP (unsigned diff in 1..7FFFH)
	LD	HL,(V_SP)
	LD	DE,(STEP_START_SP)
	OR	A
	SBC	HL,DE
	JR	C,ZDO_CHKBP
	LD	A,H
	OR	L
	JR	Z,ZDO_CHKBP
	BIT	7,H
	JR	NZ,ZDO_CHKBP
	LD	A,VM_PAUSED
	LD	(VM_STATE),A
	LD	HL,STR_ST_OUT
	LD	(STAT_MSG_PTR),HL
	JP	ZD_GO_DONE
ZDO_CHKBP:
	CALL	BP_CHECK_PC
	JP	C,ZD_GO_BPHIT
	DJNZ	ZDO_LP
	CALL	POLL_BREAK_KEY
	JP	C,ZD_GO_BRK
	LD	B,64
	JR	ZDO_LP

;------------------------------------------------------------------------------
; ZD_DO_GO: [R]un / [G]o - Run continuously (auto-reloads if exited/halted)
;------------------------------------------------------------------------------
ZD_DO_GO:
	LD	A,(VM_STATE)
	CP	VM_PAUSED
	JR	Z,ZDG_RUN
	CALL	LOAD_AND_RESET_VM
	JP	C,ZD_REDRAW
ZDG_RUN:
	CALL	SNAP_PREV_REGS
	XOR	A
	LD	(CON_ABORT_FLAG),A
	LD	A,VM_RUNNING
	LD	(VM_STATE),A
	LD	A,(CFG_AUTO_CON)
	OR	A
	JR	Z,ZDG_HDR
	LD	A,1
	LD	(IN_CONSOLE_VIEW),A
	CALL	DRAW_CONSOLE_LIVE
	JR	ZDG_START
ZDG_HDR:
	CALL	DRAW_HEADER_BAR
ZDG_START:
	LD	B,64			; Poll keyboard every 64 instructions
ZD_GO_LP:
	PUSH	BC
	CALL	VCPU_EXEC_ONE
	POP	BC
	LD	A,(CON_ABORT_FLAG)
	OR	A
	JP	NZ,ZD_GO_BRK
	LD	A,(WP_HIT_FLAG)
	OR	A
	JP	NZ,ZD_GO_WPHIT
	LD	A,(VM_STATE)
	CP	VM_RUNNING
	JP	NZ,ZD_GO_STOPPED
	CALL	BP_CHECK_PC
	JP	C,ZD_GO_BPHIT
	DJNZ	ZD_GO_LP
	CALL	POLL_BREAK_KEY
	JP	C,ZD_GO_BRK
	LD	B,64
	JR	ZD_GO_LP

ZD_GO_STOPPED:
	; If exited while on full-screen Console, stay so output stays visible
	CP	VM_EXITED
	JP	NZ,ZD_GO_DONE
	LD	A,(IN_CONSOLE_VIEW)
	OR	A
	JP	Z,ZD_GO_DONE
	LD	HL,(V_PC)
	LD	(DIS_VIEW_PC),HL
	CALL	DRAW_CON_BADGE
	JP	ZD_CON_KEY_LP

ZD_GO_WPHIT:
	LD	A,VM_PAUSED
	LD	(VM_STATE),A
	; Format "WP XXXX:OO->NN @PPPP" into STAT_DYN_BUF
	LD	DE,STAT_DYN_BUF
	LD	HL,STR_ST_WPHIT
	CALL	FMT_STR
	LD	HL,(WP_HIT_ADDR)
	CALL	FMT_HEX16
	LD	A,':'
	LD	(DE),A
	INC	DE
	LD	A,(WP_HIT_OLD)
	CALL	FMT_HEX8
	LD	HL,STR_ST_WPARR
	CALL	FMT_STR
	LD	A,(WP_HIT_NEW)
	CALL	FMT_HEX8
	LD	HL,STR_ST_WPAT
	CALL	FMT_STR
	LD	HL,(WP_HIT_PC)
	CALL	FMT_HEX16
	LD	HL,STAT_DYN_BUF
	LD	(STAT_MSG_PTR),HL
	JR	ZD_GO_DONE

ZD_GO_BPHIT:
	LD	A,VM_PAUSED
	LD	(VM_STATE),A
	LD	DE,STAT_DYN_BUF
	LD	HL,STR_ST_BPHIT
	CALL	FMT_STR
	LD	HL,(V_PC)
	CALL	FMT_HEX16
	LD	A,'H'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	LD	HL,STAT_DYN_BUF
	LD	(STAT_MSG_PTR),HL
	JR	ZD_GO_DONE

ZD_GO_BRK:
	LD	A,VM_PAUSED
	LD	(VM_STATE),A
	LD	HL,STR_ST_BRK
	LD	(STAT_MSG_PTR),HL
ZD_GO_DONE:
	LD	A,(IN_CONSOLE_VIEW)
	OR	A
	JR	Z,ZGD_REDRAW
	XOR	A
	LD	(IN_CONSOLE_VIEW),A
	CALL	HOST_HIDE_CURSOR
	CALL	UI_CLS
ZGD_REDRAW:
	LD	HL,(V_PC)
	LD	(DIS_VIEW_PC),HL
	JP	ZD_REDRAW

;------------------------------------------------------------------------------
; ZD_DO_CONSOLE: [C] / Ctrl+] Full-Geometry Console Screen & Toggle-Back Loop
;------------------------------------------------------------------------------
ZD_DO_CONSOLE:
	LD	A,1
	LD	(IN_CONSOLE_VIEW),A
	CALL	DRAW_CONSOLE_SCREEN
ZD_CON_KEY_LP:
	CALL	HOST_GET_KEY
	CP	29			; Ctrl+] (0x1D) -> return to Debug View
	JR	NZ,ZD_CON_KEY_LP
	XOR	A
	LD	(IN_CONSOLE_VIEW),A
	CALL	HOST_HIDE_CURSOR
	CALL	UI_CLS
	LD	HL,(V_PC)
	LD	(DIS_VIEW_PC),HL
	JP	ZD_REDRAW

;------------------------------------------------------------------------------
; VCPU_EXEC_ONE: Record PC trace entry, arm watchpoints, execute 1 instruction
;------------------------------------------------------------------------------
VCPU_EXEC_ONE:
	CALL	TRACE_RECORD
	LD	HL,(V_PC)
	LD	(CUR_INS_PC),HL
	; Record LAST_EXEC_PC for real instructions (skip BDOS/WBOOT traps)
	LD	DE,TRAP_BDOS
	OR	A
	SBC	HL,DE
	JR	Z,VEO_NOT_REAL
	LD	HL,(CUR_INS_PC)
	LD	DE,TRAP_WBOOT
	OR	A
	SBC	HL,DE
	JR	Z,VEO_NOT_REAL
	LD	HL,(CUR_INS_PC)
	LD	(LAST_EXEC_PC),HL
	LD	A,1
	LD	(HAS_LAST_EXEC),A
VEO_NOT_REAL:
	XOR	A
	LD	(WP_HIT_FLAG),A
	INC	A
	LD	(WP_ARMED),A
	CALL	VCPU_STEP
	XOR	A
	LD	(WP_ARMED),A
	RET

POLL_BREAK_KEY:
	; Returns CF=1 if ESC, Ctrl+C, or Ctrl+] pressed, else CF=0
	CALL	HOST_CHECK_KEY
	JR	Z,PBK_NO
	CALL	HOST_GET_KEY
	CP	29			; Ctrl+]
	SCF
	RET	Z
	CP	27			; ESC
	SCF
	RET	Z
	CP	3			; Ctrl+C
	SCF
	RET	Z
PBK_NO:
	OR	A
	RET

ZD_DO_BP:
	CALL	DO_BP_MODAL
	JP	ZD_REDRAW

ZD_DO_WP:
	CALL	DO_WP_MODAL
	JP	ZD_REDRAW

ZD_DO_EDIT:
	CALL	DO_EDIT_MODAL
	JP	ZD_REDRAW

ZD_DO_TRACE:
	XOR	A
	LD	(TRACE_SCROLL),A
	LD	A,(IS_WIDE_UI)
	OR	A
	JR	NZ,ZDT_W
	LD	A,1
	LD	(LOWER_PANE),A
	JP	ZD_REDRAW
ZDT_W:
	LD	A,(WIDE_BOT_TRACE)
	XOR	1
	LD	(WIDE_BOT_TRACE),A
	JP	ZD_REDRAW

ZD_DO_MEM:
	CALL	DO_MEM_MODAL
	JP	ZD_REDRAW

ZD_DO_LOAD:
	CALL	DO_LOAD_MODAL
	JP	ZD_REDRAW

ZD_DO_ARGS:
	CALL	DO_ARGS_MODAL
	JP	ZD_REDRAW

ZD_DO_TAB:
	LD	A,(IS_WIDE_UI)
	OR	A
	JR	NZ,ZDTB_W
	LD	A,(LOWER_PANE)
	XOR	1			; Toggle 0 (Reg Mem) <-> 1 (Trace Ring)
	LD	(LOWER_PANE),A
	JP	ZD_REDRAW
ZDTB_W:
	LD	A,(WIDE_BOT_TRACE)
	XOR	1
	LD	(WIDE_BOT_TRACE),A
	JP	ZD_REDRAW

ZD_MEM_UP:
	; If Trace Ring focused, scroll trace newer; else page M addr -16
	CALL	IS_TRACE_ACTIVE
	JR	Z,ZMU_MEM
	LD	A,(TRACE_SCROLL)
	CP	8
	JR	NC,ZMU_TS
	XOR	A
	JR	ZMU_TD
ZMU_TS:
	SUB	8
ZMU_TD:
	LD	(TRACE_SCROLL),A
	JP	ZD_REDRAW
ZMU_MEM:
	LD	HL,(MEM_VIEW_ADDR)
	LD	DE,16
	OR	A
	SBC	HL,DE
	LD	(MEM_VIEW_ADDR),HL
	JP	ZD_REDRAW

ZD_MEM_DN:
	CALL	IS_TRACE_ACTIVE
	JR	Z,ZMD_MEM
	LD	A,(TRACE_SCROLL)
	ADD	A,8
	CP	57
	JR	C,ZMD_TD
	LD	A,56
ZMD_TD:
	LD	(TRACE_SCROLL),A
	JP	ZD_REDRAW
ZMD_MEM:
	LD	HL,(MEM_VIEW_ADDR)
	LD	DE,16
	ADD	HL,DE
	LD	(MEM_VIEW_ADDR),HL
	JP	ZD_REDRAW

IS_TRACE_ACTIVE:
	; Returns Z if not active, NZ if Trace Ring has [/] scroll focus
	LD	A,(IS_WIDE_UI)
	OR	A
	JR	NZ,ITA_W
	LD	A,(LOWER_PANE)
	CP	1
	JR	Z,ITA_YES
	XOR	A
	RET
ITA_W:
	LD	A,(WIDE_BOT_TRACE)
	OR	A
	RET
ITA_YES:
	LD	A,1
	OR	A
	RET

ZD_DO_RESET:
	CALL	LOAD_AND_RESET_VM
	CALL	SNAP_PREV_REGS
	JP	ZD_REDRAW

ZD_DO_GOTO:
	CALL	DO_GOTO_MODAL
	JP	ZD_REDRAW

ZD_DO_FOLLOW:
	LD	HL,(V_PC)
	LD	(DIS_VIEW_PC),HL
	LD	HL,STR_ST_READY
	LD	(STAT_MSG_PTR),HL
	JP	ZD_REDRAW

ZD_DO_DOWN:
	LD	HL,(DIS_VIEW_PC)
	CALL	DISASM_AT
	LD	(DIS_VIEW_PC),HL
	JP	ZD_REDRAW

ZD_DO_UP:
	CALL	DIS_STEP_BACK
	JP	ZD_REDRAW

;------------------------------------------------------------------------------
; READ_NAV_KEY: Read key and decode VT100 Up (80H) / Down (81H) arrows
;------------------------------------------------------------------------------
READ_NAV_KEY:
	CALL	HOST_GET_KEY
	CP	27
	RET	NZ
	; Brief poll for CSI '[' or 'O' after ESC
	LD	B,40
RNK_POLL:
	PUSH	BC
	CALL	HOST_CHECK_KEY
	POP	BC
	JR	NZ,RNK_SEQ
	DJNZ	RNK_POLL
	LD	A,27			; Standalone ESC
	RET
RNK_SEQ:
	CALL	HOST_GET_KEY
	CP	'['
	JR	Z,RNK_CSI
	CP	'O'
	JR	Z,RNK_CSI
	RET
RNK_CSI:
	CALL	HOST_GET_KEY
	CP	'A'
	JR	NZ,RNK_CHK_B
	LD	A,80H			; Up arrow
	RET
RNK_CHK_B:
	CP	'B'
	JR	NZ,RNK_IGN
	LD	A,81H			; Down arrow
	RET
RNK_IGN:
	XOR	A			; Ignore other CSI sequences
	RET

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

HOST_OPEN_TARGET:
	; Input: A = 0 (CP/M), path string in FAR_DMA_PTR
	LD	(PUTC_SAV),A
	LD	HL,(HOST_API_PTR)
	LD	DE,OFF_OPEN_TARGET
	ADD	HL,DE
	LD	A,(PUTC_SAV)
	JP	(HL)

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
	CALL	VM_READ8_RAW
	; Fast-path: check Read+Write watchpoint only if armed & WP_RW_COUNT > 0
	PUSH	AF
	LD	A,(WP_ARMED)
	OR	A
	JR	Z,VMR_ND
	LD	A,(WP_RW_COUNT)
	OR	A
	JR	Z,VMR_ND
	POP	AF
	JP	WP_CHECK_READ
VMR_ND:
	POP	AF
	RET

VM_READ8_RAW:
	; Raw read without watchpoint check; preserves BC, DE, HL
	BIT	7,H
	JR	NZ,VMR_HI
	LD	A,(TGT_BANK_LO)
	JP	HOST_FAR_PEEK
VMR_HI:
	LD	A,(TGT_BANK_HI)
	CP	0FFH
	JR	NZ,VMR_HI2
	LD	A,(TGT_BANK_LO)		; 1-bank fallback: wrap 8000H..FFFFH
VMR_HI2:
	PUSH	HL
	RES	7,H
	CALL	HOST_FAR_PEEK
	POP	HL
	RET

VM_WRITE8:
	; Input: HL = 16-bit virtual addr, E = byte; preserves AF, BC, DE, HL
	PUSH	AF
	LD	A,(WP_ARMED)
	OR	A
	JR	Z,VMW_GO
	LD	A,(WP_COUNT)
	OR	A
	CALL	NZ,WP_CHECK_WRITE
VMW_GO:
	BIT	7,H
	JR	NZ,VMW_HI
	LD	A,(TGT_BANK_LO)
	CALL	HOST_FAR_POKE
	POP	AF
	RET
VMW_HI:
	LD	A,(TGT_BANK_HI)
	CP	0FFH
	JR	NZ,VMW_HI2
	LD	A,(TGT_BANK_LO)		; 1-bank fallback: wrap 8000H..FFFFH
VMW_HI2:
	PUSH	HL
	RES	7,H
	CALL	HOST_FAR_POKE
	POP	HL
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

SET_TGT_USER:
	; Temporarily switch CP/M user area if TGT_USER != 0FFH
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A,(TGT_USER)
	CP	0FFH
	JR	Z,STU_DN
	LD	E,0FFH
	LD	C,32			; Get current user
	CALL	HOST_BDOS
	LD	(SAV_USER),A
	LD	A,(TGT_USER)
	LD	E,A
	LD	C,32			; Set target user
	CALL	HOST_BDOS
STU_DN:
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

RESTORE_SAV_USER:
	; Restore previous CP/M user area if SET_TGT_USER switched it
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A,(TGT_USER)
	CP	0FFH
	JR	Z,RSU_DN
	LD	A,(SAV_USER)
	LD	E,A
	LD	C,32			; Restore saved user
	CALL	HOST_BDOS
RSU_DN:
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

LOAD_AND_RESET_VM:
	; Open target .COM FIRST so missing file never corrupts active VM!
	CALL	SET_TGT_USER
	LD	HL,TGT_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,15			; BDOS Open
	CALL	HOST_BDOS
	CP	0FFH
	JR	NZ,LRV_OPEN_OK
	CALL	RESTORE_SAV_USER
	JP	LRV_ERR

LRV_OPEN_OK:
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

	CALL	SETUP_VM_ARGS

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
	CALL	RESTORE_SAV_USER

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
	LD	(DIS_VIEW_PC),HL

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
	XOR	A
	LD	(TRACE_HEAD),A
	LD	(TRACE_COUNT),A
	LD	(TRACE_SCROLL),A
	LD	(HAS_LAST_EXEC),A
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
; Full-Geometry Captured Console Buffer & CP/M 2.2 BDOS Trap Proxy
;==============================================================================
CON_CLEAR:
	LD	HL,CON_BUF
	LD	DE,CON_BUF+1
	LD	BC,CON_BUF_SIZE-1
	LD	(HL),' '
	LDIR
	XOR	A
	LD	(CON_ROW),A
	LD	(CON_COL),A
	RET

CON_PUTC:
	; Append ASCII char A into full-geometry CON_BUF (+ live echo)
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	CP	13
	JR	Z,CP_CR
	CP	10
	JR	Z,CP_LF
	CP	8
	JR	Z,CP_BS
	CP	127
	JR	Z,CP_BS
	CP	9
	JR	Z,CP_TAB
	CP	20H
	JP	C,CP_DONE
	CP	7FH
	JP	NC,CP_DONE
	PUSH	AF
	LD	A,(CON_ROW)
	CALL	CON_ROW_PTR		; HL = CON_BUF + row * 120
	LD	A,(CON_COL)
	LD	E,A
	LD	D,0
	ADD	HL,DE
	POP	AF
	LD	(HL),A
	LD	B,A
	LD	A,(IN_CONSOLE_VIEW)
	OR	A
	JR	Z,CP_NO_EC
	LD	A,B
	CALL	HOST_PUTC
CP_NO_EC:
	LD	A,(CON_COL)
	INC	A
	LD	HL,CON_CUR_COLS
	CP	(HL)
	JR	C,CP_SC
	CALL	CON_NEWLINE
	JR	CP_DONE
CP_SC:
	LD	(CON_COL),A
	JR	CP_DONE
CP_CR:
	XOR	A
	LD	(CON_COL),A
	LD	A,(IN_CONSOLE_VIEW)
	OR	A
	JR	Z,CP_DONE
	LD	A,13
	CALL	HOST_PUTC
	JR	CP_DONE
CP_LF:
	CALL	CON_NEWLINE
	JR	CP_DONE
CP_BS:
	LD	A,(CON_COL)
	OR	A
	JR	Z,CP_DONE
	DEC	A
	LD	(CON_COL),A
	LD	E,A
	LD	D,0
	LD	A,(CON_ROW)
	CALL	CON_ROW_PTR
	ADD	HL,DE
	LD	(HL),' '
	LD	A,(IN_CONSOLE_VIEW)
	OR	A
	JR	Z,CP_DONE
	LD	A,8
	CALL	HOST_PUTC
	LD	A,' '
	CALL	HOST_PUTC
	LD	A,8
	CALL	HOST_PUTC
	JR	CP_DONE
CP_TAB:
	LD	A,' '
	CALL	CON_PUTC
	LD	A,(CON_COL)
	AND	7
	JR	NZ,CP_TAB
CP_DONE:
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

CON_NEWLINE:
	XOR	A
	LD	(CON_COL),A
	LD	A,(IN_CONSOLE_VIEW)
	OR	A
	JR	Z,CNL_BUF
	LD	A,13
	CALL	HOST_PUTC
	LD	A,10
	CALL	HOST_PUTC
CNL_BUF:
	LD	A,(CON_ROW)
	INC	A
	LD	HL,CON_CUR_ROWS
	CP	(HL)
	JR	C,CNL_SET
	; Scroll CON_BUF up 1 row across (CON_CUR_ROWS - 1) rows
	LD	A,(CON_CUR_ROWS)
	DEC	A
	CALL	CON_ROW_PTR		; HL = CON_BUF + (rows-1)*120
	LD	DE,CON_BUF
	OR	A
	SBC	HL,DE			; HL = byte count to copy
	LD	B,H
	LD	C,L
	LD	HL,CON_BUF+CON_MAX_COLS
	LD	DE,CON_BUF
	LDIR
	; Clear bottom row (CON_CUR_ROWS - 1)
	LD	A,(CON_CUR_ROWS)
	DEC	A
	CALL	CON_ROW_PTR
	LD	D,H
	LD	E,L
	INC	DE
	LD	BC,CON_MAX_COLS-1
	LD	(HL),' '
	LDIR
	LD	A,(CON_CUR_ROWS)
	DEC	A
CNL_SET:
	LD	(CON_ROW),A
	RET

CON_ROW_PTR:
	; Input: A = row (0..39) -> HL = CON_BUF + A * 120 (preserves DE)
	PUSH	DE
	LD	L,A
	LD	H,0
	ADD	HL,HL			; *2
	ADD	HL,HL			; *4
	ADD	HL,HL			; *8
	LD	D,H
	LD	E,L			; DE = *8
	ADD	HL,HL			; *16
	ADD	HL,HL			; *32
	ADD	HL,HL			; *64
	ADD	HL,HL			; *128
	OR	A
	SBC	HL,DE			; HL = *120
	LD	DE,CON_BUF
	ADD	HL,DE
	POP	DE
	RET

;------------------------------------------------------------------------------
; DRAW_CONSOLE_LIVE / DRAW_CONSOLE_SCREEN / DRAW_CON_BADGE
;   Full-geometry (80x24 / 120x40) Console screen renderer
;------------------------------------------------------------------------------
DRAW_CONSOLE_SCREEN:
	CALL	DRAW_CONSOLE_LIVE
	JP	DRAW_CON_BADGE

DRAW_CONSOLE_LIVE:
	CALL	HOST_HIDE_CURSOR
	CALL	UI_CLS
	LD	C,0
DCL_RLP:
	LD	A,C
	CALL	CON_ROW_PTR		; HL = row start
	; Trim trailing spaces for fast serial repaint
	LD	A,(CON_CUR_COLS)
	LD	B,A
	LD	E,A
	LD	D,0
	PUSH	HL
	ADD	HL,DE
DCL_TRIM:
	DEC	HL
	LD	A,(HL)
	CP	' '
	JR	NZ,DCL_CHK_CUR
	DJNZ	DCL_TRIM
DCL_CHK_CUR:
	; On active cursor row, preserve trailing spaces up to CON_COL
	LD	A,(CON_ROW)
	CP	C
	JR	NZ,DCL_CHK_NZ
	LD	A,(CON_COL)
	CP	B
	JR	C,DCL_CHK_NZ
	LD	B,A
DCL_CHK_NZ:
	LD	A,B
	OR	A
	JR	NZ,DCL_HAS
	POP	HL
	JR	DCL_NXT
DCL_HAS:
	POP	HL
	PUSH	BC
	PUSH	HL
	LD	A,C
	INC	A
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE_RC
	POP	HL
	POP	BC
DCL_CLP:
	LD	A,(HL)
	CALL	HOST_PUTC
	INC	HL
	DJNZ	DCL_CLP
DCL_NXT:
	INC	C
	LD	A,(CON_CUR_ROWS)
	CP	C
	JR	NZ,DCL_RLP
	CALL	CON_LOCATE_CUR
	JP	HOST_SHOW_CURSOR

CON_LOCATE_CUR:
	LD	A,(CON_ROW)
	INC	A
	LD	H,A
	LD	A,(CON_COL)
	INC	A
	LD	L,A
	JP	HOST_LOCATE_RC

DRAW_CON_BADGE:
	; Non-destructive inverse hint pill (does not modify CON_BUF)
	CALL	HOST_HIDE_CURSOR
	LD	A,(CON_CUR_ROWS)
	DEC	A
	LD	HL,CON_ROW
	CP	(HL)
	LD	H,1			; Top-right if cursor on last row
	JR	Z,DCB_COL
	INC	A
	LD	H,A			; Bottom-right otherwise
DCB_COL:
	LD	A,(CON_CUR_COLS)
	SUB	22
	LD	L,A
	CALL	HOST_LOCATE_RC
	CALL	UI_INV_ON
	LD	A,(VM_STATE)
	CP	VM_EXITED
	LD	HL,STR_CON_BDG_EX
	JR	Z,DCB_PR
	LD	HL,STR_CON_BDG_PS
DCB_PR:
	CALL	UI_PUTS_RAW
	CALL	UI_INV_OFF
	CALL	CON_LOCATE_CUR
	JP	HOST_SHOW_CURSOR

VM_DO_BDOS:
	; Emulates CP/M 2.2 BDOS calls when V_PC == TRAP_BDOS
	LD	A,(V_BC)		; C = BDOS function
	OR	A
	JP	Z,VBD_EXIT
	CP	1
	JP	Z,VBD_CONIN
	CP	2
	JP	Z,VBD_CONOUT
	CP	6
	JP	Z,VBD_DIRIO
	CP	9
	JP	Z,VBD_PRTSTR
	CP	10
	JP	Z,VBD_CONBUF
	CP	11
	JP	Z,VBD_CONSTAT
	CP	12
	JP	Z,VBD_VER
	CP	15			; Open File (RO safe)
	JP	Z,VBD_F_FCB
	CP	16			; Close File (RO safe)
	JP	Z,VBD_F_FCB
	CP	17			; Search First (RO safe)
	JP	Z,VBD_F_SRCH
	CP	18			; Search Next (RO safe)
	JP	Z,VBD_F_SRCH
	CP	19			; Delete File (Write-guarded)
	JP	Z,VBD_F_WR_FCB
	CP	20			; Read Sequential (RO safe)
	JP	Z,VBD_F_READ
	CP	21			; Write Sequential (Write-guarded)
	JP	Z,VBD_F_WR_DMA
	CP	22			; Make File (Write-guarded)
	JP	Z,VBD_F_WR_FCB
	CP	23			; Rename File (Write-guarded)
	JP	Z,VBD_F_WR_FCB
	CP	25
	JP	Z,VBD_GETDSK
	CP	26
	JP	Z,VBD_SETDMA
	CP	32
	JP	Z,VBD_GETUSR
	CP	33			; Read Random (RO safe)
	JP	Z,VBD_F_READ
	CP	34			; Write Random (Write-guarded)
	JP	Z,VBD_F_WR_DMA
	CP	35			; Compute File Size (RO safe)
	JP	Z,VBD_F_FCB
	CP	36			; Set Random Record (RO safe)
	JP	Z,VBD_F_FCB
	; Unhandled BDOS call -> return 0
	LD	HL,0
	JP	VBD_RET_HL

VBD_EXIT:
	LD	A,VM_EXITED
	LD	(VM_STATE),A
	LD	HL,STR_ST_EXIT
	LD	(STAT_MSG_PTR),HL
	RET

VBD_CTRL_ABORT:
	; Ctrl+] during BDOS input: pause & return cleanly to Debug View
	LD	A,1
	LD	(CON_ABORT_FLAG),A
	LD	A,VM_PAUSED
	LD	(VM_STATE),A
	LD	HL,TRAP_BDOS
	LD	(V_PC),HL
	RET

VBD_CONIN:
	CALL	HOST_GET_KEY
	CP	29			; Ctrl+] toggles back to Debug View
	JR	Z,VBD_CTRL_ABORT
	CALL	CON_PUTC
	LD	L,A
	LD	H,0
	JP	VBD_RET_HL

VBD_CONOUT:
	LD	A,(V_DE)		; E = char
	CALL	CON_PUTC
	LD	HL,0
	JP	VBD_RET_HL

VBD_DIRIO:
	LD	A,(V_DE)
	CP	0FFH
	JR	Z,VBD_DIO_IN
	CALL	CON_PUTC
	LD	HL,0
	JP	VBD_RET_HL
VBD_DIO_IN:
	CALL	HOST_CHECK_KEY
	LD	HL,0
	JP	Z,VBD_RET_HL
	CALL	HOST_GET_KEY
	CP	29			; Ctrl+] toggles back to Debug View
	JR	Z,VBD_CTRL_ABORT
	LD	L,A
	JP	VBD_RET_HL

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
	JP	VBD_RET_HL

VBD_CONBUF:
	; BDOS 10: Read line into virtual (DE): +0=max, +1=len, +2..=chars
	LD	HL,(V_DE)
	CALL	VM_READ8
	LD	B,A			; B = max chars
	LD	C,0			; C = count
	INC	HL
	INC	HL			; HL = virtual buf+2
VBD_CB_LP:
	PUSH	BC
	PUSH	HL
	CALL	HOST_GET_KEY
	POP	HL
	POP	BC
	CP	29			; Ctrl+] toggles back to Debug View
	JR	Z,VBD_CTRL_ABORT
	CP	13
	JR	Z,VBD_CB_DN
	CP	10
	JR	Z,VBD_CB_DN
	CP	8
	JR	Z,VBD_CB_BS
	CP	127
	JR	Z,VBD_CB_BS
	CP	20H
	JR	C,VBD_CB_LP
	LD	D,A
	LD	A,C
	CP	B
	JR	NC,VBD_CB_LP
	LD	A,D
	CALL	CON_PUTC
	LD	E,A
	CALL	VM_WRITE8
	INC	HL
	INC	C
	JR	VBD_CB_LP
VBD_CB_BS:
	LD	A,C
	OR	A
	JR	Z,VBD_CB_LP
	LD	A,8
	CALL	CON_PUTC
	DEC	C
	DEC	HL
	JR	VBD_CB_LP
VBD_CB_DN:
	LD	A,13
	CALL	CON_PUTC
	LD	A,10
	CALL	CON_PUTC
	LD	HL,(V_DE)
	INC	HL
	LD	E,C
	CALL	VM_WRITE8
	LD	HL,0
	JP	VBD_RET_HL

VBD_CONSTAT:
	CALL	HOST_CHECK_KEY
	LD	HL,0
	JP	Z,VBD_RET_HL
	LD	L,0FFH
	JP	VBD_RET_HL

VBD_VER:
	LD	HL,0022H
	JP	VBD_RET_HL

VBD_GETDSK:
	LD	C,25
	CALL	HOST_BDOS
	LD	L,A
	LD	H,0
	JP	VBD_RET_HL

VBD_SETDMA:
	LD	HL,(V_DE)
	LD	(V_DMA),HL
	LD	HL,0
	JP	VBD_RET_HL

VBD_GETUSR:
	LD	E,0FFH
	LD	C,32
	CALL	HOST_BDOS
	LD	L,A
	LD	H,0
	JP	VBD_RET_HL

; --- Safe CP/M File I/O Proxy (BDOS 15..23, 33..36) ---
VBD_COPY_FCB_IN:
	; Copies 36 bytes from virtual (V_DE) -> FAR_FCB_PTR
	LD	HL,(V_DE)
	LD	DE,(FAR_FCB_PTR)
	LD	B,36
VCFI_LP:
	CALL	VM_READ8_RAW
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	VCFI_LP
	RET

VBD_COPY_FCB_OUT:
	; Copies 36 bytes from FAR_FCB_PTR -> virtual (V_DE)
	LD	DE,(FAR_FCB_PTR)
	LD	HL,(V_DE)
	LD	B,36
VCFO_LP:
	LD	A,(DE)
	PUSH	DE
	LD	E,A
	CALL	VM_WRITE8
	POP	DE
	INC	DE
	INC	HL
	DJNZ	VCFO_LP
	RET

VBD_COPY_DMA_OUT:
	; Copies 128 bytes from FAR_DMA_PTR -> virtual (V_DMA)
	LD	DE,(FAR_DMA_PTR)
	LD	HL,(V_DMA)
	LD	B,128
VCDO_LP:
	LD	A,(DE)
	PUSH	DE
	LD	E,A
	CALL	VM_WRITE8
	POP	DE
	INC	DE
	INC	HL
	DJNZ	VCDO_LP
	RET

VBD_COPY_DMA_IN:
	; Copies 128 bytes from virtual (V_DMA) -> FAR_DMA_PTR
	LD	HL,(V_DMA)
	LD	DE,(FAR_DMA_PTR)
	LD	B,128
VCDI_LP:
	CALL	VM_READ8_RAW
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	VCDI_LP
	RET

VBD_F_FCB:
	; Read-only FCB ops: 15 (Open), 16 (Close), 35 (Size), 36 (Set Rand)
	CALL	VBD_COPY_FCB_IN
	LD	DE,(FAR_FCB_PTR)
	LD	A,(V_BC)
	LD	C,A
	CALL	HOST_BDOS
	PUSH	AF
	CALL	VBD_COPY_FCB_OUT
	POP	AF
	LD	L,A
	LD	H,0
	JP	VBD_RET_HL

VBD_F_SRCH:
	; BDOS 17 (Search First) / 18 (Search Next) -> returns dir sector in DMA
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	CALL	HOST_BDOS
	LD	A,(V_BC)
	CP	17
	CALL	Z,VBD_COPY_FCB_IN
	LD	DE,(FAR_FCB_PTR)
	LD	A,(V_BC)
	LD	C,A
	CALL	HOST_BDOS
	PUSH	AF
	CP	0FFH
	CALL	NZ,VBD_COPY_DMA_OUT
	POP	AF
	LD	L,A
	LD	H,0
	JP	VBD_RET_HL

VBD_F_READ:
	; BDOS 20 (Read Seq) / 33 (Read Random) -> 128B to virtual (V_DMA)
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	CALL	HOST_BDOS
	CALL	VBD_COPY_FCB_IN
	LD	DE,(FAR_FCB_PTR)
	LD	A,(V_BC)
	LD	C,A
	CALL	HOST_BDOS
	PUSH	AF
	CALL	VBD_COPY_FCB_OUT
	POP	AF
	PUSH	AF
	OR	A
	CALL	Z,VBD_COPY_DMA_OUT
	POP	AF
	LD	L,A
	LD	H,0
	JP	VBD_RET_HL

VBD_F_WR_FCB:
	; Write-guarded FCB ops: 19 (Delete), 22 (Make), 23 (Rename)
	LD	A,(CFG_DISK)
	OR	A
	JR	Z,VBD_SAFE_BLK
	JR	VBD_F_FCB

VBD_F_WR_DMA:
	; Write-guarded DMA ops: 21 (Write Seq), 34 (Write Random)
	LD	A,(CFG_DISK)
	OR	A
	JR	Z,VBD_SAFE_BLK
	CALL	VBD_COPY_DMA_IN
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	CALL	HOST_BDOS
	CALL	VBD_COPY_FCB_IN
	LD	DE,(FAR_FCB_PTR)
	LD	A,(V_BC)
	LD	C,A
	CALL	HOST_BDOS
	PUSH	AF
	CALL	VBD_COPY_FCB_OUT
	POP	AF
	LD	L,A
	LD	H,0
	JP	VBD_RET_HL

VBD_SAFE_BLK:
	; Disk write blocked in SAFE mode: log to console pane & return 0FFH
	LD	HL,STR_SAFE_LOG1
	CALL	CON_PUTS
	LD	A,(V_BC)
	LD	DE,UI_LINE_BUF
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	HL,UI_LINE_BUF
	CALL	CON_PUTS
	LD	HL,STR_SAFE_LOG2
	CALL	CON_PUTS
	LD	HL,00FFH
	JP	VBD_RET_HL

CON_PUTS:
	LD	A,(HL)
	OR	A
	RET	Z
	CALL	CON_PUTC
	INC	HL
	JR	CON_PUTS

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
	; LDIR/LDDR (bit 4 set): execute atomically until BC == 0
	LD	A,(CUR_OP)
	BIT	4,A
	JR	Z,EDL_F
	LD	A,B
	LD	(V_AF),A
	JP	ED_LDX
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
	; CPIR/CPDR (bit 4 set): execute atomically until Z == 1 or BC == 0
	LD	A,(CUR_OP)
	BIT	4,A
	JR	Z,EDC_F
	BIT	6,D			; Z flag
	JR	NZ,EDC_F
	LD	A,D
	LD	(V_AF),A
	JP	ED_CPX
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

;==============================================================================
; Symbol Table Loader (.SYM / .MAP) & Symbolic Address Lookup (Phase 2)
;==============================================================================
; Entry layout in SYM_TBL (256 entries * 16 B = 4,096 B):
;   +0..+11 : Up to 11-char NUL-terminated symbol name (byte 11 always 0)
;   +12..+13: 16-bit address (little-endian)
;   +14     : kind (0=addr)
;   +15     : flags (1=valid)

LOAD_SYMBOLS:
	LD	HL,0
	LD	(SYM_COUNT),HL
	XOR	A
	LD	(SYM_SRC_EXT),A

	; Try <STEM>.SYM first (Z80ASM.PRL / z88dk format)
	LD	A,'S'
	LD	B,'Y'
	LD	C,'M'
	CALL	BUILD_SYM_FCB
	CALL	STREAM_SYM_FILE
	JR	C,LS_TRY_MAP
	LD	HL,(SYM_COUNT)
	LD	A,H
	OR	L
	JR	Z,LS_TRY_MAP
	LD	A,1
	LD	(SYM_SRC_EXT),A
	RET

LS_TRY_MAP:
	; Fallback to <STEM>.MAP (SEZLD.COM / z88dk format)
	LD	A,'M'
	LD	B,'A'
	LD	C,'P'
	CALL	BUILD_SYM_FCB
	CALL	STREAM_SYM_FILE
	RET	C
	LD	HL,(SYM_COUNT)
	LD	A,H
	OR	L
	RET	Z
	LD	A,2
	LD	(SYM_SRC_EXT),A
	RET

BUILD_SYM_FCB:
	; Input: A, B, C = 3-char uppercase extension
	PUSH	AF
	PUSH	BC
	LD	HL,TGT_FCB
	LD	DE,SYM_FCB
	LD	BC,9
	LDIR
	POP	BC
	POP	AF
	LD	(SYM_FCB+9),A
	LD	A,B
	LD	(SYM_FCB+10),A
	LD	A,C
	LD	(SYM_FCB+11),A
	LD	HL,SYM_FCB+12
	LD	B,24
	XOR	A
BSF_Z:
	LD	(HL),A
	INC	HL
	DJNZ	BSF_Z
	RET

STREAM_SYM_FILE:
	; Open SYM_FCB via Host BDOS 15; returns CF=0 on open OK, CF=1 on miss
	CALL	SET_TGT_USER
	LD	HL,SYM_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,15
	CALL	HOST_BDOS
	CP	0FFH
	JR	NZ,SSF_OP_OK
	CALL	RESTORE_SAV_USER
	SCF
	RET
SSF_OP_OK:

	XOR	A
	LD	(SYM_LINE_LEN),A
SSF_SEC:
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	CALL	HOST_BDOS
	LD	DE,(FAR_FCB_PTR)
	LD	C,20
	CALL	HOST_BDOS
	OR	A
	JR	NZ,SSF_EOF

	; Copy 128B sector to local BSS so parser never relies on DMA buffer
	LD	HL,(FAR_DMA_PTR)
	LD	DE,SYM_SEC_BUF
	LD	BC,128
	LDIR

	LD	HL,SYM_SEC_BUF
	LD	B,128
SSF_BYT:
	LD	A,(HL)
	INC	HL
	CP	1AH			; CP/M EOF
	JR	Z,SSF_EOF
	CP	13			; CR
	JR	Z,SSF_EOL
	CP	10			; LF
	JR	Z,SSF_EOL
	; Append char if room (< 94)
	LD	C,A
	LD	A,(SYM_LINE_LEN)
	CP	94
	JR	NC,SSF_NXT
	PUSH	HL
	LD	E,A
	LD	D,0
	LD	HL,SYM_LINE_BUF
	ADD	HL,DE
	LD	(HL),C
	INC	A
	LD	(SYM_LINE_LEN),A
	POP	HL
	JR	SSF_NXT
SSF_EOL:
	PUSH	BC
	PUSH	HL
	CALL	FLUSH_SYM_LINE
	POP	HL
	POP	BC
SSF_NXT:
	DJNZ	SSF_BYT
	; Stop early if symbol table full (256 entries)
	LD	A,(SYM_COUNT+1)
	OR	A
	JR	Z,SSF_SEC

SSF_EOF:
	CALL	FLUSH_SYM_LINE
	LD	DE,(FAR_FCB_PTR)
	LD	C,16
	CALL	HOST_BDOS
	CALL	RESTORE_SAV_USER
	OR	A
	RET

FLUSH_SYM_LINE:
	LD	A,(SYM_LINE_LEN)
	OR	A
	RET	Z
	LD	E,A
	LD	D,0
	LD	HL,SYM_LINE_BUF
	ADD	HL,DE
	XOR	A
	LD	(HL),A
	LD	(SYM_LINE_LEN),A
	JP	PARSE_SYM_LINE

PARSE_SYM_LINE:
	; Supports:
	;   1) NAME = XXXXH          (Z80ASM.PRL .SYM)
	;   2) NAME = $XXXX ; addr.. (z88dk .SYM/.MAP; skips '; const')
	;   3) XXXX NAME / XXXXH NAME (SEZLD.COM .MAP)
	LD	HL,SYM_LINE_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z
	CP	';'
	RET	Z
	LD	(SYM_PARSE_PTR),HL

	; Scan for ';' comment; if '; const' skip line, else NUL-terminate
	PUSH	HL
PSL_CMT:
	LD	A,(HL)
	OR	A
	JR	Z,PSL_CMT_D
	CP	';'
	JR	Z,PSL_HAS_C
	INC	HL
	JR	PSL_CMT
PSL_HAS_C:
	LD	(HL),0			; Strip comment
	INC	HL
	CALL	SKIP_WS
	; Check for "const" (case-insensitive)
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'C'
	JR	NZ,PSL_CMT_D
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'O'
	JR	NZ,PSL_CMT_D
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'N'
	JR	NZ,PSL_CMT_D
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'S'
	JR	NZ,PSL_CMT_D
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'T'
	JR	NZ,PSL_CMT_D
	POP	HL
	RET				; Skip '; const' entries
PSL_CMT_D:
	POP	HL

	; Search for '=' in line
	PUSH	HL
PSL_FEQ:
	LD	A,(HL)
	OR	A
	JR	Z,PSL_NO_EQ
	CP	'='
	JR	Z,PSL_FMT_EQ
	INC	HL
	JR	PSL_FEQ

PSL_FMT_EQ:
	; Format A: NAME = VALUE (HL -> '=')
	LD	(HL),0
	INC	HL
	CALL	SKIP_WS
	CALL	PARSE_HEX16_TOK		; DE = address, CF=1 if OK
	POP	BC			; BC = start of name
	RET	NC
	; Ensure token ended cleanly (NUL or space)
	LD	A,(HL)
	OR	A
	JR	Z,PSL_EQ_OK
	CP	' '
	JR	Z,PSL_EQ_OK
	CP	9
	RET	NZ
PSL_EQ_OK:
	LD	(SYM_TMP_ADDR),DE
	LD	H,B
	LD	L,C
	CALL	COPY_SYM_NAME
	RET	NC
	JP	SYM_ADD_ENTRY

PSL_NO_EQ:
	; Format B: XXXX[H] NAME
	POP	HL
	CALL	PARSE_HEX16_TOK
	RET	NC
	LD	A,(HL)
	CP	' '
	JR	Z,PSL_B_SP
	CP	9
	RET	NZ
PSL_B_SP:
	LD	(SYM_TMP_ADDR),DE
	CALL	SKIP_WS
	CALL	COPY_SYM_NAME
	RET	NC
	JP	SYM_ADD_ENTRY

SKIP_WS:
	LD	A,(HL)
	CP	' '
	JR	Z,SWS_N
	CP	9
	RET	NZ
SWS_N:
	INC	HL
	JR	SKIP_WS

TO_UPPER:
	CP	'a'
	RET	C
	CP	'z'+1
	RET	NC
	SUB	32
	RET

HEX_VAL:
	; Input: A = ASCII char -> CF=1, A=0..15; else CF=0
	CP	'0'
	JR	C,HV_NO
	CP	'9'+1
	JR	C,HV_DIG
	CALL	TO_UPPER
	CP	'A'
	JR	C,HV_NO
	CP	'F'+1
	JR	NC,HV_NO
	SUB	'A'-10
	SCF
	RET
HV_DIG:
	SUB	'0'
	SCF
	RET
HV_NO:
	OR	A
	RET

PARSE_HEX16_TOK:
	; Input: HL -> hex token (optional '$' or '0x', 1..4 hex, opt 'H')
	; Output: CF=1, DE=value, HL=char after token; else CF=0
	LD	A,(HL)
	CP	'$'
	JR	NZ,PHT_0X
	INC	HL
	JR	PHT_GO
PHT_0X:
	CP	'0'
	JR	NZ,PHT_GO
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'X'
	JR	Z,PHT_SKX
	DEC	HL
	JR	PHT_GO
PHT_SKX:
	INC	HL
PHT_GO:
	LD	DE,0
	LD	B,0			; digit count
PHT_LP:
	LD	A,(HL)
	CALL	HEX_VAL
	JR	NC,PHT_END
	INC	B
	LD	C,A
	LD	A,B
	CP	5
	JR	NC,PHT_OVF		; >4 hex digits -> reject (e.g. 64-bit)
	; DE = DE * 16 + C
	SLA	E
	RL	D
	SLA	E
	RL	D
	SLA	E
	RL	D
	SLA	E
	RL	D
	LD	A,E
	OR	C
	LD	E,A
	INC	HL
	JR	PHT_LP
PHT_OVF:
	OR	A
	RET
PHT_END:
	LD	A,B
	OR	A
	RET	Z			; 0 digits -> CF=0
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'H'
	JR	NZ,PHT_OK
	INC	HL
PHT_OK:
	SCF
	RET

COPY_SYM_NAME:
	; Input: HL -> start of name; copies up to 11 chars to SYM_TMP_NAME
	; Returns CF=1 if length >= 1, else CF=0
	LD	DE,SYM_TMP_NAME
	LD	B,11
	LD	C,0
CSN_LP:
	LD	A,(HL)
	OR	A
	JR	Z,CSN_PAD
	CP	' '
	JR	Z,CSN_PAD
	CP	9
	JR	Z,CSN_PAD
	CP	':'
	JR	Z,CSN_PAD
	LD	(DE),A
	INC	HL
	INC	DE
	INC	C
	DJNZ	CSN_LP
CSN_PAD:
	LD	A,12
	SUB	C
	LD	B,A
	XOR	A
CSN_PL:
	LD	(DE),A
	INC	DE
	DJNZ	CSN_PL
	LD	(SYM_TMP_NAME+11),A
	LD	A,C
	OR	A
	RET	Z
	SCF
	RET

SYM_ADD_ENTRY:
	LD	A,(SYM_COUNT+1)
	OR	A
	RET	NZ			; Table full (256 entries)
	LD	HL,(SYM_COUNT)
	; Offset = HL * 16
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	LD	DE,SYM_TBL
	ADD	HL,DE
	EX	DE,HL			; DE -> destination slot
	LD	HL,SYM_TMP_NAME
	LD	BC,12
	LDIR
	LD	HL,(SYM_TMP_ADDR)
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A			; kind = 0
	INC	DE
	LD	A,1
	LD	(DE),A			; flags = valid
	LD	HL,(SYM_COUNT)
	INC	HL
	LD	(SYM_COUNT),HL
	RET

;------------------------------------------------------------------------------
; SYM_FIND_ADDR: Input HL=addr -> CF=1, HL=ptr to NUL-terminated name; else CF=0
;------------------------------------------------------------------------------
SYM_FIND_ADDR:
	PUSH	BC
	PUSH	DE
	EX	DE,HL			; DE = target addr
	LD	BC,(SYM_COUNT)
	LD	A,B
	OR	C
	JR	Z,SFA_NO
	LD	HL,SYM_TBL
SFA_LP:
	PUSH	HL
	LD	A,12
	ADD	A,L
	LD	L,A
	JR	NC,SFA_NC
	INC	H
SFA_NC:
	LD	A,(HL)
	CP	E
	JR	NZ,SFA_NXT
	INC	HL
	LD	A,(HL)
	CP	D
	JR	NZ,SFA_NXT
	; Found match!
	POP	HL
	POP	DE
	POP	BC
	SCF
	RET
SFA_NXT:
	POP	HL
	LD	A,16
	ADD	A,L
	LD	L,A
	JR	NC,SFA_NC2
	INC	H
SFA_NC2:
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,SFA_LP
SFA_NO:
	EX	DE,HL			; Restore original HL
	POP	DE
	POP	BC
	OR	A
	RET

;------------------------------------------------------------------------------
; SYM_FIND_NAME: Input HL=NUL-term query -> CF=1, DE=addr; else CF=0
;------------------------------------------------------------------------------
SYM_FIND_NAME:
	PUSH	BC
	PUSH	HL
	LD	(SYM_PARSE_PTR),HL
	LD	BC,(SYM_COUNT)
	LD	A,B
	OR	C
	JR	Z,SFN_NO
	LD	HL,SYM_TBL
SFN_LP:
	PUSH	BC
	PUSH	HL
	LD	DE,(SYM_PARSE_PTR)
SFN_CMP:
	LD	A,(HL)
	CALL	TO_UPPER
	LD	B,A
	LD	A,(DE)
	CALL	TO_UPPER
	CP	B
	JR	NZ,SFN_MIS
	OR	A
	JR	Z,SFN_HIT
	INC	HL
	INC	DE
	JR	SFN_CMP
SFN_HIT:
	POP	HL
	POP	BC
	LD	DE,12
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	POP	HL
	POP	BC
	SCF
	RET
SFN_MIS:
	POP	HL
	POP	BC
	LD	DE,16
	ADD	HL,DE
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,SFN_LP
SFN_NO:
	POP	HL
	POP	BC
	OR	A
	RET

;------------------------------------------------------------------------------
; PARSE_ADDR_OR_SYM: Input HL=str -> CF=1, DE=addr; else CF=0
;   Checks symbol table first, then register aliases (PC/SP/HL/IX/IY), then hex
;------------------------------------------------------------------------------
PARSE_ADDR_OR_SYM:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z
	; 1. Exact symbol lookup (case-insensitive)
	CALL	SYM_FIND_NAME
	RET	C
	; 2. Register shortcuts (2-char PC/SP/HL/IX/IY)
	PUSH	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	B,A
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	C,A
	INC	HL
	LD	A,(HL)
	OR	A
	JR	NZ,PAOS_HEX
	LD	A,B
	CP	'P'
	JR	NZ,PAOS_SP
	LD	A,C
	CP	'C'
	JR	NZ,PAOS_HEX
	LD	DE,(V_PC)
	POP	HL
	SCF
	RET
PAOS_SP:
	CP	'S'
	JR	NZ,PAOS_HL
	LD	A,C
	CP	'P'
	JR	NZ,PAOS_HEX
	LD	DE,(V_SP)
	POP	HL
	SCF
	RET
PAOS_HL:
	CP	'H'
	JR	NZ,PAOS_IX
	LD	A,C
	CP	'L'
	JR	NZ,PAOS_HEX
	LD	DE,(V_HL)
	POP	HL
	SCF
	RET
PAOS_IX:
	CP	'I'
	JR	NZ,PAOS_HEX
	LD	A,C
	CP	'X'
	JR	NZ,PAOS_IY
	LD	DE,(V_IX)
	POP	HL
	SCF
	RET
PAOS_IY:
	CP	'Y'
	JR	NZ,PAOS_HEX
	LD	DE,(V_IY)
	POP	HL
	SCF
	RET
PAOS_HEX:
	POP	HL
	CALL	PARSE_HEX16_TOK
	RET	NC
	LD	A,(HL)
	OR	A
	JR	Z,PAOS_OK
	CP	' '
	JR	Z,PAOS_OK
	OR	A
	RET
PAOS_OK:
	SCF
	RET

;==============================================================================
; Table-Driven Z80 / Z180 Disassembler Engine (Phase 2)
;==============================================================================
; DISASM_AT:
;   Input:  HL = virtual address VA
;   Output: HL = next VA (VA + DIS_LEN), A = DIS_LEN (1..4)
;           DIS_BYTES[0..3] = fetched bytes, DIS_BUF = formatted Zilog ASCII

DISASM_AT:
	LD	(DIS_VA),HL
	LD	(DIS_CUR),HL
	XOR	A
	LD	(DIS_LEN),A
	LD	(DIS_IDX),A
	LD	(DIS_HAS_D),A
	LD	HL,DIS_BUF
	LD	(DIS_OUT),HL
	LD	(HL),0

	CALL	DIS_FETCH8
	CP	0CBH
	JP	Z,DIS_CB
	CP	0EDH
	JP	Z,DIS_ED
	CP	0DDH
	JR	Z,DIS_PFX_IX
	CP	0FDH
	JR	Z,DIS_PFX_IY
	JP	DIS_BASE

DIS_PFX_IX:
	LD	A,1
	JR	DIS_PFX_CHK
DIS_PFX_IY:
	LD	A,2
DIS_PFX_CHK:
	LD	(DIS_IDX),A
	; Peek next byte: if chained DD/FD/ED, emit 1-byte DEFB prefix
	LD	HL,(DIS_CUR)
	CALL	VM_READ8
	CP	0DDH
	JR	Z,DIS_PFX_RAW
	CP	0FDH
	JR	Z,DIS_PFX_RAW
	CP	0EDH
	JR	Z,DIS_PFX_RAW
	CALL	DIS_FETCH8
	CP	0CBH
	JP	Z,DIS_CB
	JP	DIS_BASE
DIS_PFX_RAW:
	LD	HL,STR_DM_DB
	CALL	DIS_PUTS
	LD	A,(DIS_BYTES)
	CALL	DIS_HEX8H
	JP	DIS_DONE

; --- Disassembler Output & Fetch Helpers ---
DIS_FETCH8:
	PUSH	HL
	PUSH	DE
	LD	HL,(DIS_CUR)
	CALL	VM_READ8
	INC	HL
	LD	(DIS_CUR),HL
	PUSH	AF
	LD	A,(DIS_LEN)
	CP	4
	JR	NC,DF8_S
	LD	E,A
	LD	D,0
	LD	HL,DIS_BYTES
	ADD	HL,DE
	INC	A
	LD	(DIS_LEN),A
	POP	AF
	LD	(HL),A
	POP	DE
	POP	HL
	RET
DF8_S:
	POP	AF
	POP	DE
	POP	HL
	RET

DIS_FETCH16:
	CALL	DIS_FETCH8
	LD	L,A
	CALL	DIS_FETCH8
	LD	H,A
	RET

DIS_PUTC:
	PUSH	HL
	LD	HL,(DIS_OUT)
	LD	(HL),A
	INC	HL
	LD	(HL),0
	LD	(DIS_OUT),HL
	POP	HL
	RET

DIS_PUTS:
	LD	A,(HL)
	OR	A
	RET	Z
	CALL	DIS_PUTC
	INC	HL
	JR	DIS_PUTS

DIS_HEX8H:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	DH_NIB
	POP	AF
	CALL	DH_NIB
	LD	A,'H'
	JP	DIS_PUTC

DH_NIB:
	AND	0FH
	ADD	A,'0'
	CP	'9'+1
	JR	C,DH_EM
	ADD	A,7
DH_EM:
	JP	DIS_PUTC

DIS_HEX16H:
	LD	A,H
	CALL	DH_BYTE
	LD	A,L
	CALL	DH_BYTE
	LD	A,'H'
	JP	DIS_PUTC

DH_BYTE:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	DH_NIB
	POP	AF
	JP	DH_NIB

DIS_SYM_OR_HEX16:
	; Input: HL = 16-bit addr -> emits symbol name if known, else XXXXH
	PUSH	HL
	CALL	SYM_FIND_ADDR
	JR	NC,DSOH_HEX
	CALL	DIS_PUTS
	POP	HL
	RET
DSOH_HEX:
	POP	HL
	JP	DIS_HEX16H

DIS_IMM16_SYM:
	CALL	DIS_FETCH16
	JP	DIS_SYM_OR_HEX16

DIS_REL_SYM:
	CALL	DIS_FETCH8
	LD	E,A
	LD	D,0
	BIT	7,A
	JR	Z,DRS_P
	LD	D,0FFH
DRS_P:
	LD	HL,(DIS_CUR)
	ADD	HL,DE
	JP	DIS_SYM_OR_HEX16

DIS_EMIT_HLIDX:
	LD	A,(DIS_IDX)
	OR	A
	LD	HL,STR_DR_HL
	JR	Z,DEH_GO
	CP	1
	LD	HL,STR_DR_IX
	JR	Z,DEH_GO
	LD	HL,STR_DR_IY
DEH_GO:
	JP	DIS_PUTS

DIS_EMIT_RP:
	; Input: A = 0..3, C = 0 (SP) or 1 (AF)
	OR	A
	LD	HL,STR_DR_BC
	JP	Z,DIS_PUTS
	CP	1
	LD	HL,STR_DR_DE
	JP	Z,DIS_PUTS
	CP	2
	JP	Z,DIS_EMIT_HLIDX
	LD	A,C
	OR	A
	LD	HL,STR_DR_SP
	JP	Z,DIS_PUTS
	LD	HL,STR_DR_AF
	JP	DIS_PUTS

DIS_EMIT_RP_PLAIN:
	; Input: A = 0..3 -> BC/DE/HL/SP (ignores DIS_IDX, used in ED)
	OR	A
	LD	HL,STR_DR_BC
	JP	Z,DIS_PUTS
	CP	1
	LD	HL,STR_DR_DE
	JP	Z,DIS_PUTS
	CP	2
	LD	HL,STR_DR_HL
	JP	Z,DIS_PUTS
	LD	HL,STR_DR_SP
	JP	DIS_PUTS

DIS_EMIT_CC:
	; Input: A = 0..7 -> NZ/Z/NC/C/PO/PE/P/M
	ADD	A,A
	LD	E,A
	LD	D,0
	LD	HL,TBL_DIS_CC
	ADD	HL,DE
	LD	A,(HL)
	CALL	DIS_PUTC
	INC	HL
	LD	A,(HL)
	CP	' '
	RET	Z
	JP	DIS_PUTC

DIS_EMIT_ALU:
	; Input: A = 0..7 -> "ADD  A," .. "CP   "
	LD	B,A
	LD	HL,TBL_DIS_ALU
	JR	DIS_EMIT_NTH

DIS_EMIT_ROT:
	; Input: A = 0..7 -> "RLC  " .. "SRL  "
	LD	B,A
	LD	HL,TBL_DIS_ROT
DIS_EMIT_NTH:
	LD	A,B
	OR	A
	JP	Z,DIS_PUTS
DEN_SK:
	LD	A,(HL)
	INC	HL
	OR	A
	JR	NZ,DEN_SK
	DJNZ	DEN_SK
	JP	DIS_PUTS

DIS_EMIT_MEM_IDX:
	; Emits "(HL)" or "(IX+XXH)" / "(IX-XXH)" / "(IY+XXH)" / "(IY-XXH)"
	LD	A,(DIS_IDX)
	OR	A
	JR	NZ,DMI_XY
	LD	HL,STR_DR_MHL
	JP	DIS_PUTS
DMI_XY:
	LD	A,(DIS_HAS_D)
	OR	A
	JR	NZ,DMI_HD
	CALL	DIS_FETCH8
	LD	(DIS_DISP),A
	LD	A,1
	LD	(DIS_HAS_D),A
DMI_HD:
	LD	A,'('
	CALL	DIS_PUTC
	CALL	DIS_EMIT_HLIDX
	LD	A,(DIS_DISP)
	BIT	7,A
	JR	NZ,DMI_NEG
	PUSH	AF
	LD	A,'+'
	CALL	DIS_PUTC
	POP	AF
	CALL	DIS_HEX8H
	LD	A,')'
	JP	DIS_PUTC
DMI_NEG:
	NEG
	PUSH	AF
	LD	A,'-'
	CALL	DIS_PUTC
	POP	AF
	CALL	DIS_HEX8H
	LD	A,')'
	JP	DIS_PUTC

DIS_EMIT_R8:
	; Input: A = 0..7, C = 1 allow IXH/IXL/IYH/IYL, C = 0 plain H/L
	CP	6
	JP	Z,DIS_EMIT_MEM_IDX
	CP	4
	JR	Z,DR8_H
	CP	5
	JR	Z,DR8_L
	LD	E,A
	LD	D,0
	LD	HL,TBL_DIS_R8
	ADD	HL,DE
	LD	A,(HL)
	JP	DIS_PUTC
DR8_H:
	LD	A,C
	OR	A
	JR	Z,DR8_PH
	LD	A,(DIS_IDX)
	OR	A
	JR	Z,DR8_PH
	CALL	DIS_EMIT_HLIDX
DR8_PH:
	LD	A,'H'
	JP	DIS_PUTC
DR8_L:
	LD	A,C
	OR	A
	JR	Z,DR8_PL
	LD	A,(DIS_IDX)
	OR	A
	JR	Z,DR8_PL
	CALL	DIS_EMIT_HLIDX
DR8_PL:
	LD	A,'L'
	JP	DIS_PUTC

; --- Base / DD / FD Opcode Disassembler ---
DIS_BASE:
	LD	(DIS_OP),A
	AND	0C0H
	JP	Z,DIS_X0
	CP	40H
	JP	Z,DIS_X1
	CP	80H
	JP	Z,DIS_X2
	JP	DIS_X3

DIS_X0:
	LD	A,(DIS_OP)
	AND	7
	JR	Z,DX0_Z0
	CP	1
	JR	Z,DX0_Z1
	CP	2
	JP	Z,DX0_Z2
	CP	3
	JP	Z,DX0_Z3
	CP	4
	JP	Z,DX0_Z4
	CP	5
	JP	Z,DX0_Z5
	CP	6
	JP	Z,DX0_Z6
	JP	DX0_Z7

DX0_Z0:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	OR	A
	JR	NZ,DX0_Z0_1
	LD	HL,STR_DM_NOP
	CALL	DIS_PUTS
	JP	DIS_DONE
DX0_Z0_1:
	CP	1
	JR	NZ,DX0_Z0_2
	LD	HL,STR_DM_EXAF
	CALL	DIS_PUTS
	JP	DIS_DONE
DX0_Z0_2:
	CP	2
	JR	NZ,DX0_Z0_3
	LD	HL,STR_DM_DJNZ
	CALL	DIS_PUTS
	CALL	DIS_REL_SYM
	JP	DIS_DONE
DX0_Z0_3:
	CP	3
	JR	NZ,DX0_Z0_CC
	LD	HL,STR_DM_JR
	CALL	DIS_PUTS
	CALL	DIS_REL_SYM
	JP	DIS_DONE
DX0_Z0_CC:
	SUB	4
	PUSH	AF
	LD	HL,STR_DM_JR
	CALL	DIS_PUTS
	POP	AF
	CALL	DIS_EMIT_CC
	LD	A,','
	CALL	DIS_PUTC
	CALL	DIS_REL_SYM
	JP	DIS_DONE

DX0_Z1:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,DX0_ADD16
	SRL	A
	PUSH	AF
	LD	HL,STR_DM_LD
	CALL	DIS_PUTS
	POP	AF
	LD	C,0
	CALL	DIS_EMIT_RP
	LD	A,','
	CALL	DIS_PUTC
	CALL	DIS_IMM16_SYM
	JP	DIS_DONE
DX0_ADD16:
	SRL	A
	PUSH	AF
	LD	HL,STR_DM_ADD
	CALL	DIS_PUTS
	CALL	DIS_EMIT_HLIDX
	LD	A,','
	CALL	DIS_PUTC
	POP	AF
	LD	C,0
	CALL	DIS_EMIT_RP
	JP	DIS_DONE

DX0_Z2:
	LD	HL,STR_DM_LD
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	OR	A
	JR	NZ,DX0_Z2_1
	LD	HL,STR_DO_MBCA
	CALL	DIS_PUTS
	JP	DIS_DONE
DX0_Z2_1:
	CP	1
	JR	NZ,DX0_Z2_2
	LD	HL,STR_DO_AMBC
	CALL	DIS_PUTS
	JP	DIS_DONE
DX0_Z2_2:
	CP	2
	JR	NZ,DX0_Z2_3
	LD	HL,STR_DO_MDEA
	CALL	DIS_PUTS
	JP	DIS_DONE
DX0_Z2_3:
	CP	3
	JR	NZ,DX0_Z2_4
	LD	HL,STR_DO_AMDE
	CALL	DIS_PUTS
	JP	DIS_DONE
DX0_Z2_4:
	CP	4
	JR	NZ,DX0_Z2_5
	LD	A,'('
	CALL	DIS_PUTC
	CALL	DIS_IMM16_SYM
	LD	HL,STR_DO_RCOM
	CALL	DIS_PUTS
	CALL	DIS_EMIT_HLIDX
	JP	DIS_DONE
DX0_Z2_5:
	CP	5
	JR	NZ,DX0_Z2_6
	CALL	DIS_EMIT_HLIDX
	LD	HL,STR_DO_CLPR
	CALL	DIS_PUTS
	CALL	DIS_IMM16_SYM
	LD	A,')'
	CALL	DIS_PUTC
	JP	DIS_DONE
DX0_Z2_6:
	CP	6
	JR	NZ,DX0_Z2_7
	LD	A,'('
	CALL	DIS_PUTC
	CALL	DIS_IMM16_SYM
	LD	HL,STR_DO_RCMA
	CALL	DIS_PUTS
	JP	DIS_DONE
DX0_Z2_7:
	LD	HL,STR_DO_ALPR
	CALL	DIS_PUTS
	CALL	DIS_IMM16_SYM
	LD	A,')'
	CALL	DIS_PUTC
	JP	DIS_DONE

DX0_Z3:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,DX0_DEC16
	SRL	A
	PUSH	AF
	LD	HL,STR_DM_INC
	CALL	DIS_PUTS
	POP	AF
	LD	C,0
	CALL	DIS_EMIT_RP
	JP	DIS_DONE
DX0_DEC16:
	SRL	A
	PUSH	AF
	LD	HL,STR_DM_DEC
	CALL	DIS_PUTS
	POP	AF
	LD	C,0
	CALL	DIS_EMIT_RP
	JP	DIS_DONE

DX0_Z4:
	LD	HL,STR_DM_INC
	JR	DX0_ID8
DX0_Z5:
	LD	HL,STR_DM_DEC
DX0_ID8:
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	LD	C,1
	CALL	DIS_EMIT_R8
	JP	DIS_DONE

DX0_Z6:
	LD	HL,STR_DM_LD
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	LD	C,1
	CALL	DIS_EMIT_R8
	LD	A,','
	CALL	DIS_PUTC
	CALL	DIS_FETCH8
	CALL	DIS_HEX8H
	JP	DIS_DONE

DX0_Z7:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	LD	B,A
	LD	HL,TBL_DIS_Z7
	CALL	DIS_EMIT_NTH
	JP	DIS_DONE

DIS_X1:
	LD	A,(DIS_OP)
	CP	76H
	JR	NZ,DX1_LD
	LD	HL,STR_DM_HALT
	CALL	DIS_PUTS
	JP	DIS_DONE
DX1_LD:
	LD	HL,STR_DM_LD
	CALL	DIS_PUTS
	; Z80 rule: if y==6 or z==6, other operand is plain H/L (C=0)
	LD	A,(DIS_OP)
	AND	7
	LD	B,A			; B = z
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	LD	D,A			; D = y
	LD	C,1
	CP	6
	JR	Z,DX1_NIX
	LD	A,B
	CP	6
	JR	NZ,DX1_GO
DX1_NIX:
	LD	C,0
DX1_GO:
	PUSH	BC
	LD	A,D
	CALL	DIS_EMIT_R8
	LD	A,','
	CALL	DIS_PUTC
	POP	BC
	LD	A,B
	CALL	DIS_EMIT_R8
	JP	DIS_DONE

DIS_X2:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	DIS_EMIT_ALU
	LD	A,(DIS_OP)
	AND	7
	LD	C,1
	CALL	DIS_EMIT_R8
	JP	DIS_DONE

DIS_X3:
	LD	A,(DIS_OP)
	AND	7
	JR	Z,DX3_Z0
	CP	1
	JR	Z,DX3_Z1
	CP	2
	JP	Z,DX3_Z2
	CP	3
	JP	Z,DX3_Z3
	CP	4
	JP	Z,DX3_Z4
	CP	5
	JP	Z,DX3_Z5
	CP	6
	JP	Z,DX3_Z6
	JP	DX3_Z7

DX3_Z0:
	LD	HL,STR_DM_RET_S
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	DIS_EMIT_CC
	JP	DIS_DONE

DX3_Z1:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,DX3_Z1_Q1
	SRL	A
	PUSH	AF
	LD	HL,STR_DM_POP
	CALL	DIS_PUTS
	POP	AF
	LD	C,1
	CALL	DIS_EMIT_RP
	JP	DIS_DONE
DX3_Z1_Q1:
	SRL	A
	OR	A
	JR	NZ,DX3_Z1_1
	LD	HL,STR_DM_RET
	CALL	DIS_PUTS
	JP	DIS_DONE
DX3_Z1_1:
	CP	1
	JR	NZ,DX3_Z1_2
	LD	HL,STR_DM_EXX
	CALL	DIS_PUTS
	JP	DIS_DONE
DX3_Z1_2:
	CP	2
	JR	NZ,DX3_Z1_3
	LD	HL,STR_DM_JP
	CALL	DIS_PUTS
	LD	A,'('
	CALL	DIS_PUTC
	CALL	DIS_EMIT_HLIDX
	LD	A,')'
	CALL	DIS_PUTC
	JP	DIS_DONE
DX3_Z1_3:
	LD	HL,STR_DM_LDSP
	CALL	DIS_PUTS
	CALL	DIS_EMIT_HLIDX
	JP	DIS_DONE

DX3_Z2:
	LD	HL,STR_DM_JP
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	DIS_EMIT_CC
	LD	A,','
	CALL	DIS_PUTC
	CALL	DIS_IMM16_SYM
	JP	DIS_DONE

DX3_Z3:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	OR	A
	JR	NZ,DX3_Z3_2
	LD	HL,STR_DM_JP
	CALL	DIS_PUTS
	CALL	DIS_IMM16_SYM
	JP	DIS_DONE
DX3_Z3_2:
	CP	2
	JR	NZ,DX3_Z3_3
	LD	HL,STR_DM_OUTP
	CALL	DIS_PUTS
	CALL	DIS_FETCH8
	CALL	DIS_HEX8H
	LD	HL,STR_DO_RCMA
	CALL	DIS_PUTS
	JP	DIS_DONE
DX3_Z3_3:
	CP	3
	JR	NZ,DX3_Z3_4
	LD	HL,STR_DM_INP
	CALL	DIS_PUTS
	CALL	DIS_FETCH8
	CALL	DIS_HEX8H
	LD	A,')'
	CALL	DIS_PUTC
	JP	DIS_DONE
DX3_Z3_4:
	CP	4
	JR	NZ,DX3_Z3_5
	LD	HL,STR_DM_EXSP
	CALL	DIS_PUTS
	CALL	DIS_EMIT_HLIDX
	JP	DIS_DONE
DX3_Z3_5:
	CP	5
	JR	NZ,DX3_Z3_6
	LD	HL,STR_DM_EXDE
	CALL	DIS_PUTS
	JP	DIS_DONE
DX3_Z3_6:
	CP	6
	LD	HL,STR_DM_DI
	JR	Z,DX3_Z3_E
	LD	HL,STR_DM_EI
DX3_Z3_E:
	CALL	DIS_PUTS
	JP	DIS_DONE

DX3_Z4:
	LD	HL,STR_DM_CALL
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	DIS_EMIT_CC
	LD	A,','
	CALL	DIS_PUTC
	CALL	DIS_IMM16_SYM
	JP	DIS_DONE

DX3_Z5:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,DX3_CALL
	SRL	A
	PUSH	AF
	LD	HL,STR_DM_PUSH
	CALL	DIS_PUTS
	POP	AF
	LD	C,1
	CALL	DIS_EMIT_RP
	JP	DIS_DONE
DX3_CALL:
	LD	HL,STR_DM_CALL
	CALL	DIS_PUTS
	CALL	DIS_IMM16_SYM
	JP	DIS_DONE

DX3_Z6:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	DIS_EMIT_ALU
	CALL	DIS_FETCH8
	CALL	DIS_HEX8H
	JP	DIS_DONE

DX3_Z7:
	LD	HL,STR_DM_RST
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	AND	38H
	CALL	DIS_HEX8H
	JP	DIS_DONE

; --- CB / DDCB / FDCB Prefix Disassembler ---
DIS_CB:
	LD	A,(DIS_IDX)
	OR	A
	JR	Z,DCB_OP
	; Indexed CB: fetch displacement byte BEFORE CB opcode
	CALL	DIS_FETCH8
	LD	(DIS_DISP),A
	LD	A,1
	LD	(DIS_HAS_D),A
DCB_OP:
	CALL	DIS_FETCH8
	LD	(DIS_OP),A
	AND	0C0H
	JR	NZ,DCB_BIT
	; Rotate/Shift: y = 0..7
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CALL	DIS_EMIT_ROT
	JR	DCB_OPER
DCB_BIT:
	CP	40H
	LD	HL,STR_DM_BIT
	JR	Z,DCB_BM
	CP	80H
	LD	HL,STR_DM_RES
	JR	Z,DCB_BM
	LD	HL,STR_DM_SET
DCB_BM:
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	ADD	A,'0'
	CALL	DIS_PUTC
	LD	A,','
	CALL	DIS_PUTC
DCB_OPER:
	LD	A,(DIS_IDX)
	OR	A
	JR	NZ,DCB_IXO
	LD	A,(DIS_OP)
	AND	7
	LD	C,0
	CALL	DIS_EMIT_R8
	JP	DIS_DONE
DCB_IXO:
	CALL	DIS_EMIT_MEM_IDX
	; Undocumented DDCB/FDCB copy result to register when z != 6 and x != 1
	LD	A,(DIS_OP)
	AND	0C0H
	CP	40H
	JP	Z,DIS_DONE
	LD	A,(DIS_OP)
	AND	7
	CP	6
	JP	Z,DIS_DONE
	PUSH	AF
	LD	A,','
	CALL	DIS_PUTC
	POP	AF
	LD	C,0
	CALL	DIS_EMIT_R8
	JP	DIS_DONE

; --- ED Prefix Disassembler (Z80 + Z180 MLT) ---
DIS_ED:
	XOR	A
	LD	(DIS_IDX),A
	CALL	DIS_FETCH8
	LD	(DIS_OP),A
	CP	0A0H
	JP	NC,DED_BLK
	CP	40H
	JP	C,DED_RAW
	CP	80H
	JP	NC,DED_RAW

	; Z180 MLT BC/DE/HL/SP (4C/5C/6C/7C) when CFG_CPU != 0
	LD	B,A
	AND	0CFH
	CP	4CH
	JR	NZ,DED_NMLT
	LD	A,(CFG_CPU)
	OR	A
	JR	Z,DED_NMLT
	LD	HL,STR_DM_MLT
	CALL	DIS_PUTS
	LD	A,B
	RRCA
	RRCA
	RRCA
	RRCA
	AND	3
	CALL	DIS_EMIT_RP_PLAIN
	JP	DIS_DONE
DED_NMLT:
	LD	A,B
	AND	7
	JR	Z,DED_INC
	CP	1
	JR	Z,DED_OUTC
	CP	2
	JR	Z,DED_ADCSBC
	CP	3
	JP	Z,DED_LD16
	CP	4
	JP	Z,DED_NEG
	CP	5
	JP	Z,DED_RETN
	CP	6
	JP	Z,DED_IM
	JP	DED_MISC

DED_INC:
	LD	HL,STR_DM_IN
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CP	6
	JR	Z,DED_INC6
	LD	C,0
	CALL	DIS_EMIT_R8
	LD	A,','
	CALL	DIS_PUTC
DED_INC6:
	LD	HL,STR_DO_MC
	CALL	DIS_PUTS
	JP	DIS_DONE

DED_OUTC:
	LD	HL,STR_DM_OUTC
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CP	6
	JR	NZ,DED_OC_R
	LD	A,'0'
	CALL	DIS_PUTC
	JP	DIS_DONE
DED_OC_R:
	LD	C,0
	CALL	DIS_EMIT_R8
	JP	DIS_DONE

DED_ADCSBC:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	LD	HL,STR_DM_SBCHL
	JR	Z,DED_AS_M
	LD	HL,STR_DM_ADCHL
DED_AS_M:
	SRL	A
	PUSH	AF
	CALL	DIS_PUTS
	POP	AF
	CALL	DIS_EMIT_RP_PLAIN
	JP	DIS_DONE

DED_LD16:
	LD	HL,STR_DM_LD
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	BIT	0,A
	JR	NZ,DED_LD16_R
	SRL	A
	PUSH	AF
	LD	A,'('
	CALL	DIS_PUTC
	CALL	DIS_IMM16_SYM
	LD	HL,STR_DO_RCOM
	CALL	DIS_PUTS
	POP	AF
	CALL	DIS_EMIT_RP_PLAIN
	JP	DIS_DONE
DED_LD16_R:
	SRL	A
	CALL	DIS_EMIT_RP_PLAIN
	LD	HL,STR_DO_CLPR
	CALL	DIS_PUTS
	CALL	DIS_IMM16_SYM
	LD	A,')'
	CALL	DIS_PUTC
	JP	DIS_DONE

DED_NEG:
	LD	HL,STR_DM_NEG
	CALL	DIS_PUTS
	JP	DIS_DONE

DED_RETN:
	LD	A,(DIS_OP)
	CP	4DH
	LD	HL,STR_DM_RETI
	JR	Z,DED_RT_E
	LD	HL,STR_DM_RETN
DED_RT_E:
	CALL	DIS_PUTS
	JP	DIS_DONE

DED_IM:
	LD	HL,STR_DM_IM
	CALL	DIS_PUTS
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	3
	LD	B,'0'
	CP	2
	JR	C,DED_IM_E
	LD	B,'1'
	JR	Z,DED_IM_E
	LD	B,'2'
DED_IM_E:
	LD	A,B
	CALL	DIS_PUTC
	JP	DIS_DONE

DED_MISC:
	LD	A,(DIS_OP)
	RRCA
	RRCA
	RRCA
	AND	7
	CP	6
	JR	NC,DED_RAW
	LD	B,A
	LD	HL,TBL_DIS_EDM
	CALL	DIS_EMIT_NTH
	JP	DIS_DONE

DED_BLK:
	; A0..BF: row = (op-A0)>>3 (0..3), col = op&7 (0..3)
	LD	A,(DIS_OP)
	CP	0C0H
	JR	NC,DED_RAW
	AND	7
	CP	4
	JR	NC,DED_RAW
	LD	C,A			; col 0..3
	LD	A,(DIS_OP)
	SUB	0A0H
	RRCA
	AND	0CH			; row*4 = 0,4,8,12
	OR	C			; index 0..15
	LD	B,A
	LD	HL,TBL_DIS_BLK
	CALL	DIS_EMIT_NTH
	JP	DIS_DONE

DED_RAW:
	LD	HL,STR_DM_DB
	CALL	DIS_PUTS
	LD	A,0EDH
	CALL	DIS_HEX8H
	LD	A,','
	CALL	DIS_PUTC
	LD	A,(DIS_OP)
	CALL	DIS_HEX8H

DIS_DONE:
	LD	HL,(DIS_CUR)
	LD	A,(DIS_LEN)
	RET

;------------------------------------------------------------------------------
; DIS_STEP_BACK: Move DIS_VIEW_PC backwards cleanly to previous instruction
;------------------------------------------------------------------------------
DIS_STEP_BACK:
	LD	DE,(DIS_VIEW_PC)
	LD	B,4			; Try VA-4, VA-3, VA-2, VA-1
DSB_LP:
	PUSH	BC
	PUSH	DE
	LD	L,B
	LD	H,0
	EX	DE,HL
	OR	A
	SBC	HL,DE			; HL = DIS_VIEW_PC - B
	PUSH	HL
	CALL	DISASM_AT		; HL = candidate + len
	POP	BC			; BC = candidate
	POP	DE			; DE = original DIS_VIEW_PC
	OR	A
	SBC	HL,DE
	JR	Z,DSB_HIT
	POP	BC
	DJNZ	DSB_LP
	; Fallback: decrement by 1 byte
	LD	HL,(DIS_VIEW_PC)
	DEC	HL
	LD	(DIS_VIEW_PC),HL
	RET
DSB_HIT:
	POP	AF			; discard loop counter
	LD	(DIS_VIEW_PC),BC
	RET

;------------------------------------------------------------------------------
; DO_GOTO_MODAL: Tier 2 Centered Modal for [J] Goto Address or Symbol
;------------------------------------------------------------------------------
DO_GOTO_MODAL:
	; Clear prompt buffer
	XOR	A
	LD	(PROMPT_BUF),A
	LD	(PROMPT_LEN),A

	; Compute centered 48x9 box
	LD	A,(HOST_ROWS)
	SUB	9
	SRL	A
	INC	A
	LD	(MOD_TOP),A
	LD	A,(HOST_COLS)
	SUB	48
	SRL	A
	INC	A
	LD	(MOD_LEFT),A

DGM_DRAW:
	LD	A,(MOD_TOP)
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	LD	B,48
	LD	C,'='
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_GTO_HDR
	LD	A,3
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_GTO_L1
	XOR	A
	CALL	UI_ROW_TEXT

	; Row with bracketed input field: "  Target: [                ]"
	INC	H
	CALL	DGM_DRAW_IN

	INC	H
	LD	DE,STR_GTO_L2
	XOR	A
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_GTO_FTR
	LD	A,2
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'='
	CALL	UI_BORDER
	JR	DGM_KEY

DGM_DRAW_IN:
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_GTO_IN
	CALL	FMT_STR
	LD	HL,PROMPT_BUF
	CALL	FMT_STR
	; Pad inside brackets to 16 chars
	LD	A,(PROMPT_LEN)
	LD	C,A
	LD	A,16
	SUB	C
	JR	Z,DGM_BR
	JR	C,DGM_BR
	LD	B,A
DGM_PD:
	LD	A,' '
	LD	(DE),A
	INC	DE
	DJNZ	DGM_PD
DGM_BR:
	LD	A,']'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	POP	HL
	LD	B,48
	LD	DE,UI_LINE_BUF
	XOR	A
	JP	UI_ROW_TEXT

DGM_REDRAW_IN:
	LD	A,(MOD_TOP)
	ADD	A,4
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	CALL	DGM_DRAW_IN

DGM_KEY:
	CALL	HOST_GET_KEY
	CP	27			; ESC -> cancel
	RET	Z
	CP	13			; Enter -> resolve
	JR	Z,DGM_APPLY
	CP	10
	JR	Z,DGM_APPLY
	CP	8			; Backspace
	JR	Z,DGM_BS
	CP	127			; DEL
	JR	Z,DGM_BS
	CP	20H
	JR	C,DGM_KEY
	CP	7FH
	JR	NC,DGM_KEY
	; Append char if len < 16
	LD	C,A
	LD	A,(PROMPT_LEN)
	CP	16
	JR	NC,DGM_KEY
	LD	E,A
	LD	D,0
	LD	HL,PROMPT_BUF
	ADD	HL,DE
	LD	(HL),C
	INC	HL
	LD	(HL),0
	INC	A
	LD	(PROMPT_LEN),A
	JP	DGM_REDRAW_IN

DGM_BS:
	LD	A,(PROMPT_LEN)
	OR	A
	JR	Z,DGM_KEY
	DEC	A
	LD	(PROMPT_LEN),A
	LD	E,A
	LD	D,0
	LD	HL,PROMPT_BUF
	ADD	HL,DE
	LD	(HL),0
	JP	DGM_REDRAW_IN

DGM_APPLY:
	LD	HL,PROMPT_BUF
	CALL	PARSE_ADDR_OR_SYM
	JR	C,DGM_OK
	LD	HL,STR_ST_NOSYM
	LD	(STAT_MSG_PTR),HL
	RET
DGM_OK:
	LD	(DIS_VIEW_PC),DE
	; Format status "Viewing XXXXH" into STAT_DYN_BUF
	PUSH	DE
	LD	DE,STAT_DYN_BUF
	LD	HL,STR_ST_VIEW
	CALL	FMT_STR
	POP	HL
	CALL	FMT_HEX16
	LD	A,'H'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	LD	HL,STAT_DYN_BUF
	LD	(STAT_MSG_PTR),HL
	RET

;------------------------------------------------------------------------------
; DRAW_HEADER_BAR & DRAW_DEBUG_SCREEN (80x24 Main Workspace)
;------------------------------------------------------------------------------
;==============================================================================
; Phase 3: Breakpoint Engine (16 Slots), CP/M Args, Modals, Memory & 80/120 UI
;==============================================================================
; BP_TBL entry (4 B x 16 = 64 B): +0..+1 addr, +2 enabled (0/1), +3 flags

BP_CLEAR_ALL:
	LD	HL,BP_TBL
	LD	B,64
	XOR	A
BPCA_LP:
	LD	(HL),A
	INC	HL
	DJNZ	BPCA_LP
	LD	(BP_COUNT),A
	RET

BP_FIND:
	; Input: HL = target addr -> CF=1, DE = slot ptr if enabled; else CF=0
	PUSH	BC
	PUSH	HL
	EX	DE,HL			; DE = target addr
	LD	HL,BP_TBL
	LD	B,16
BPF_LP:
	PUSH	HL
	INC	HL
	INC	HL
	LD	A,(HL)			; enabled?
	OR	A
	JR	Z,BPF_NXT
	DEC	HL
	LD	A,(HL)
	CP	D
	JR	NZ,BPF_NXT
	DEC	HL
	LD	A,(HL)
	CP	E
	JR	NZ,BPF_NXT
	POP	DE			; DE = matching slot ptr
	POP	HL
	POP	BC
	SCF
	RET
BPF_NXT:
	POP	HL
	LD	A,4
	ADD	A,L
	LD	L,A
	JR	NC,BPF_NC
	INC	H
BPF_NC:
	DJNZ	BPF_LP
	POP	HL
	POP	BC
	OR	A
	RET

BP_CHECK_PC:
	; Returns CF=1 if V_PC matches an active breakpoint
	LD	HL,(V_PC)
	JP	BP_FIND

BP_TOGGLE:
	; Input: HL = addr -> A=0 cleared, A=1 set, A=0FFH table full
	CALL	BP_FIND
	JR	NC,BPT_ADD
	; Disable existing slot at DE
	EX	DE,HL
	INC	HL
	INC	HL
	LD	(HL),0
	LD	A,(BP_COUNT)
	OR	A
	JR	Z,BPT_C0
	DEC	A
	LD	(BP_COUNT),A
BPT_C0:
	XOR	A
	RET
BPT_ADD:
	EX	DE,HL			; DE = addr to add
	LD	HL,BP_TBL
	LD	B,16
BPT_SLP:
	PUSH	HL
	INC	HL
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,BPT_FREE
	POP	HL
	LD	A,4
	ADD	A,L
	LD	L,A
	JR	NC,BPT_NC
	INC	H
BPT_NC:
	DJNZ	BPT_SLP
	LD	A,0FFH			; Table full
	RET
BPT_FREE:
	POP	HL
	LD	(HL),E
	INC	HL
	LD	(HL),D
	INC	HL
	LD	(HL),1
	INC	HL
	LD	(HL),0
	LD	A,(BP_COUNT)
	INC	A
	LD	(BP_COUNT),A
	LD	A,1
	RET

;------------------------------------------------------------------------------
; SETUP_VM_ARGS: Populate virtual 0080H cmdline tail + 005CH/006CH FCB1/FCB2
;------------------------------------------------------------------------------
SETUP_VM_ARGS:
	LD	HL,CMD_ARGS_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z
	; Write leading space at 0081H and copy args to 0082H+
	PUSH	HL
	LD	HL,0081H
	LD	E,' '
	CALL	VM_WRITE8
	POP	HL
	PUSH	HL
	LD	DE,0082H
	LD	B,1			; length includes leading space
SVA_CL:
	LD	A,(HL)
	OR	A
	JR	Z,SVA_CD
	LD	C,A
	LD	A,B
	CP	63
	JR	NC,SVA_CD
	PUSH	HL
	EX	DE,HL			; HL = virtual dst
	LD	E,C
	CALL	VM_WRITE8
	INC	HL
	EX	DE,HL
	POP	HL
	INC	HL
	INC	B
	JR	SVA_CL
SVA_CD:
	; Write length byte at 0080H and NUL terminator at DE
	LD	HL,0080H
	LD	E,B
	CALL	VM_WRITE8
	POP	HL
	; Parse 1st token into virtual 005CH (FCB1) and 2nd into 006CH (FCB2)
	LD	DE,005CH
	CALL	PARSE_VM_FCB
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z
	LD	DE,006CH
	JP	PARSE_VM_FCB

PARSE_VM_FCB:
	; Input: HL -> token in CMD_ARGS_BUF, DE = virtual FCB base (005C/006C)
	; Initializes drive + 8.3 uppercase space-padded fields in virtual RAM
	PUSH	HL
	LD	H,D
	LD	L,E
	LD	E,0
	CALL	VM_WRITE8		; drive = 0
	INC	HL
	LD	B,11
PVF_SP:
	LD	E,' '
	CALL	VM_WRITE8
	INC	HL
	DJNZ	PVF_SP
	POP	HL
	; Write name (up to 8 chars) at FCB+1
	LD	BC,8
	INC	DE			; virtual FCB+1
PVF_NM:
	LD	A,(HL)
	OR	A
	RET	Z
	CP	' '
	RET	Z
	CP	'.'
	JR	Z,PVF_EXT
	CALL	TO_UPPER
	LD	C,A
	LD	A,B
	OR	A
	JR	Z,PVF_SKN
	PUSH	HL
	EX	DE,HL
	LD	E,C
	CALL	VM_WRITE8
	INC	HL
	EX	DE,HL
	POP	HL
	DEC	B
PVF_SKN:
	INC	HL
	JR	PVF_NM
PVF_EXT:
	INC	HL
	; Advance DE to FCB+9 (using remaining B)
	LD	A,B
	ADD	A,E
	LD	E,A
	JR	NC,PVF_E1
	INC	D
PVF_E1:
	LD	B,3
PVF_EL:
	LD	A,(HL)
	OR	A
	RET	Z
	CP	' '
	RET	Z
	CALL	TO_UPPER
	LD	C,A
	LD	A,B
	OR	A
	JR	Z,PVF_SKE
	PUSH	HL
	EX	DE,HL
	LD	E,C
	CALL	VM_WRITE8
	INC	HL
	EX	DE,HL
	POP	HL
	DEC	B
PVF_SKE:
	INC	HL
	JR	PVF_EL

;------------------------------------------------------------------------------
; RUN_INPUT_MODAL: Shared Tier 2 Centered Prompt Modal (52x9)
;   Inputs: MOD_HDR_PTR, MOD_L1_PTR, MOD_L2_PTR, MOD_MAX_LEN (<= 32)
;           PROMPT_BUF pre-initialized by caller
;   Output: CF=1 on Enter (PROMPT_BUF filled), CF=0 on ESC cancel
;------------------------------------------------------------------------------
RUN_INPUT_MODAL:
	; Measure initial PROMPT_BUF length
	LD	HL,PROMPT_BUF
	LD	B,0
RIM_LEN:
	LD	A,(HL)
	OR	A
	JR	Z,RIM_SL
	INC	HL
	INC	B
	JR	RIM_LEN
RIM_SL:
	LD	A,B
	LD	(PROMPT_LEN),A

	LD	A,(HOST_ROWS)
	SUB	9
	SRL	A
	INC	A
	LD	(MOD_TOP),A
	LD	A,(HOST_COLS)
	SUB	52
	SRL	A
	INC	A
	LD	(MOD_LEFT),A

RIM_DRAW:
	LD	A,(MOD_TOP)
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	LD	B,52
	LD	C,'='
	CALL	UI_BORDER
	INC	H
	LD	DE,(MOD_HDR_PTR)
	LD	A,3
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,(MOD_L1_PTR)
	XOR	A
	CALL	UI_ROW_TEXT

	; Bracketed input field: "  Input : [                                ]"
	INC	H
	CALL	RIM_DRAW_IN

	INC	H
	LD	DE,(MOD_L2_PTR)
	XOR	A
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_MOD_FTR
	LD	A,2
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'='
	CALL	UI_BORDER
	JR	RIM_KEY

RIM_DRAW_IN:
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_INP_PRE
	CALL	FMT_STR
	LD	HL,PROMPT_BUF
	CALL	FMT_STR
	LD	A,(MOD_MAX_LEN)
	LD	C,A
	LD	A,(PROMPT_LEN)
	LD	B,A
	LD	A,C
	SUB	B
	JR	Z,RIM_BR
	JR	C,RIM_BR
	LD	B,A
RIM_PD:
	LD	A,' '
	LD	(DE),A
	INC	DE
	DJNZ	RIM_PD
RIM_BR:
	LD	A,']'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	POP	HL
	LD	B,52
	LD	DE,UI_LINE_BUF
	XOR	A
	JP	UI_ROW_TEXT

RIM_REDRAW_IN:
	LD	A,(MOD_TOP)
	ADD	A,4
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	CALL	RIM_DRAW_IN

RIM_KEY:
	CALL	HOST_GET_KEY
	CP	27			; ESC -> cancel
	JR	Z,RIM_CAN
	CP	13			; Enter -> confirm
	JR	Z,RIM_OK
	CP	10
	JR	Z,RIM_OK
	CP	8			; Backspace
	JR	Z,RIM_BS
	CP	127			; DEL
	JR	Z,RIM_BS
	CP	20H
	JR	C,RIM_KEY
	CP	7FH
	JR	NC,RIM_KEY
	LD	C,A
	LD	A,(MOD_MAX_LEN)
	LD	B,A
	LD	A,(PROMPT_LEN)
	CP	B
	JR	NC,RIM_KEY
	LD	E,A
	LD	D,0
	LD	HL,PROMPT_BUF
	ADD	HL,DE
	LD	(HL),C
	INC	HL
	LD	(HL),0
	INC	A
	LD	(PROMPT_LEN),A
	JP	RIM_REDRAW_IN

RIM_BS:
	LD	A,(PROMPT_LEN)
	OR	A
	JR	Z,RIM_KEY
	DEC	A
	LD	(PROMPT_LEN),A
	LD	E,A
	LD	D,0
	LD	HL,PROMPT_BUF
	ADD	HL,DE
	LD	(HL),0
	JP	RIM_REDRAW_IN

RIM_CAN:
	OR	A
	RET
RIM_OK:
	SCF
	RET

;------------------------------------------------------------------------------
; DO_BP_MODAL: [B] Toggle Breakpoint at address/symbol (empty=DIS_VIEW_PC)
;------------------------------------------------------------------------------
DO_BP_MODAL:
	XOR	A
	LD	(PROMPT_BUF),A
	LD	HL,STR_BP_HDR
	LD	(MOD_HDR_PTR),HL
	LD	HL,STR_BP_L1
	LD	(MOD_L1_PTR),HL
	LD	HL,STR_BP_L2
	LD	(MOD_L2_PTR),HL
	LD	A,24
	LD	(MOD_MAX_LEN),A
	CALL	RUN_INPUT_MODAL
	RET	NC

	LD	HL,PROMPT_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	NZ,DBM_PARSE
	; Empty input -> toggle at DIS_VIEW_PC
	LD	DE,(DIS_VIEW_PC)
	JR	DBM_TOG
DBM_PARSE:
	; Check '-' or 'CLEAR' to clear all breakpoints
	CP	'-'
	JR	Z,DBM_CLR
	CALL	TO_UPPER
	CP	'C'
	JR	NZ,DBM_SYM
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'L'
	DEC	HL
	JR	NZ,DBM_SYM
DBM_CLR:
	CALL	BP_CLEAR_ALL
	LD	HL,STR_ST_BPCLR
	LD	(STAT_MSG_PTR),HL
	RET
DBM_SYM:
	CALL	PARSE_ADDR_OR_SYM
	JR	C,DBM_TOG
	LD	HL,STR_ST_NOSYM
	LD	(STAT_MSG_PTR),HL
	RET
DBM_TOG:
	PUSH	DE
	EX	DE,HL
	CALL	BP_TOGGLE
	POP	HL			; HL = addr
	CP	0FFH
	JR	NZ,DBM_MSG
	LD	HL,STR_ST_BPFULL
	LD	(STAT_MSG_PTR),HL
	RET
DBM_MSG:
	PUSH	HL
	OR	A
	LD	HL,STR_ST_BPOFF
	JR	Z,DBM_M1
	LD	HL,STR_ST_BPSET
DBM_M1:
	LD	DE,STAT_DYN_BUF
	CALL	FMT_STR
	POP	HL
	CALL	FMT_HEX16
	LD	A,'H'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	LD	HL,STAT_DYN_BUF
	LD	(STAT_MSG_PTR),HL
	RET

;------------------------------------------------------------------------------
; DO_MEM_MODAL: [M] Set Memory Dump Base Address (hex/symbol/register)
;------------------------------------------------------------------------------
DO_MEM_MODAL:
	XOR	A
	LD	(PROMPT_BUF),A
	LD	HL,STR_MEM_HDR
	LD	(MOD_HDR_PTR),HL
	LD	HL,STR_MEM_L1
	LD	(MOD_L1_PTR),HL
	LD	HL,STR_MEM_L2
	LD	(MOD_L2_PTR),HL
	LD	A,24
	LD	(MOD_MAX_LEN),A
	CALL	RUN_INPUT_MODAL
	RET	NC

	LD	HL,PROMPT_BUF
	CALL	PARSE_ADDR_OR_SYM
	JR	C,DMM_OK
	LD	HL,STR_ST_NOSYM
	LD	(STAT_MSG_PTR),HL
	RET
DMM_OK:
	LD	(MEM_VIEW_ADDR),DE
	XOR	A
	LD	(LOWER_PANE),A		; Focus Reg Memory Dump on 80x24
	PUSH	DE
	LD	DE,STAT_DYN_BUF
	LD	HL,STR_ST_MEM
	CALL	FMT_STR
	POP	HL
	CALL	FMT_HEX16
	LD	A,'H'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	LD	HL,STAT_DYN_BUF
	LD	(STAT_MSG_PTR),HL
	RET

;------------------------------------------------------------------------------
; RUN_LOAD_PROMPT: Display centered Tier 2 OPEN TARGET .COM modal
;   Output: CF=1 on Enter (PROMPT_BUF filled), CF=0 on ESC cancel
;------------------------------------------------------------------------------
RUN_LOAD_PROMPT:
	LD	HL,STR_LD_HDR
	LD	(MOD_HDR_PTR),HL
	LD	HL,STR_LD_L1
	LD	(MOD_L1_PTR),HL
	LD	HL,STR_LD_L2
	LD	(MOD_L2_PTR),HL
	LD	A,32
	LD	(MOD_MAX_LEN),A
	JP	RUN_INPUT_MODAL

;------------------------------------------------------------------------------
; DO_STARTUP_LOAD: Prompt for target .COM when initial auto-load fails
;   Output: CF=0 on successful load, CF=1 if user cancelled (ESC)
;------------------------------------------------------------------------------
DO_STARTUP_LOAD:
	XOR	A
	LD	(PROMPT_BUF),A
DSL_LP:
	CALL	UI_CLS
	CALL	RUN_LOAD_PROMPT
	JR	NC,DSL_CAN
	LD	HL,PROMPT_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	Z,DSL_LP
	XOR	A			; mode 0: .COM extension optional
	CALL	PARSE_TARGET_SPEC
	JR	C,DSL_ERR
	CALL	SKIP_WS
	CALL	COPY_TO_CMD_ARGS
	CALL	LOAD_AND_RESET_VM
	JR	NC,DSL_OK
DSL_ERR:
	CALL	SHOW_LOAD_ERR_MODAL
	JR	DSL_LP
DSL_OK:
	OR	A
	RET
DSL_CAN:
	SCF
	RET

;------------------------------------------------------------------------------
; DO_LOAD_MODAL: [L] Load a new [D[U]:]FILE[.COM] [args] mid-session
;   Non-destructive: preserves active session if open fails or ESC pressed.
;------------------------------------------------------------------------------
DO_LOAD_MODAL:
	XOR	A
	LD	(PROMPT_BUF),A
DLM_LP:
	CALL	RUN_LOAD_PROMPT
	RET	NC
	LD	HL,PROMPT_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	Z,DLM_LP
	XOR	A			; mode 0: .COM extension optional
	CALL	TRY_SWITCH_TARGET
	RET	NC
	CALL	SHOW_LOAD_ERR_MODAL
	CALL	DRAW_DEBUG_SCREEN
	JR	DLM_LP

;------------------------------------------------------------------------------
; DO_ARGS_MODAL: [A] Set CP/M Command-Line Args (or switch [D[U]:]NAME.COM)
;------------------------------------------------------------------------------
DO_ARGS_MODAL:
	; Pre-fill PROMPT_BUF with current CMD_ARGS_BUF (up to 32 chars)
	LD	HL,CMD_ARGS_BUF
	LD	DE,PROMPT_BUF
	LD	B,32
DAM_CP:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	JR	Z,DAM_CP_D
	INC	HL
	INC	DE
	DJNZ	DAM_CP
	XOR	A
	LD	(DE),A
DAM_CP_D:
	LD	HL,STR_ARG_HDR
	LD	(MOD_HDR_PTR),HL
	LD	HL,STR_ARG_L1
	LD	(MOD_L1_PTR),HL
	LD	HL,STR_ARG_L2
	LD	(MOD_L2_PTR),HL
	LD	A,32
	LD	(MOD_MAX_LEN),A
	CALL	RUN_INPUT_MODAL
	RET	NC

	LD	HL,PROMPT_BUF
	CALL	SKIP_WS
	; Check if first token is [D[U]:]NAME.COM (mode 1: .COM required)
	CALL	SAVE_TGT_STATE
	LD	A,1
	CALL	PARSE_TARGET_SPEC
	JR	C,DAM_NOTCOM
	CALL	SKIP_WS
	CALL	COPY_TO_CMD_ARGS
	CALL	LOAD_AND_RESET_VM
	JR	NC,DAM_NEWOK
	CALL	RESTORE_TGT_STATE
	CALL	SHOW_LOAD_ERR_MODAL
	RET
DAM_NEWOK:
	CALL	COMMIT_NEW_TARGET
	RET

DAM_NOTCOM:
	CALL	RESTORE_TGT_STATE
	LD	HL,PROMPT_BUF
	CALL	SKIP_WS
	CALL	COPY_TO_CMD_ARGS
	CALL	LOAD_AND_RESET_VM
	CALL	SNAP_PREV_REGS
	LD	HL,STR_ST_ARGS
	LD	(STAT_MSG_PTR),HL
	RET

;------------------------------------------------------------------------------
; TRY_SWITCH_TARGET: Atomically parse & load new .COM target from HL
;   Input : HL -> token start, A = mode (0=.COM optional, 1=.COM required)
;   Output: CF=0 on success (new target loaded & symbols refreshed),
;           CF=1 on error (previous target state restored intact)
;------------------------------------------------------------------------------
TRY_SWITCH_TARGET:
	CALL	SAVE_TGT_STATE
	CALL	PARSE_TARGET_SPEC
	JR	C,TST_FAIL
	CALL	SKIP_WS
	CALL	COPY_TO_CMD_ARGS
	CALL	LOAD_AND_RESET_VM
	JR	C,TST_FAIL
	CALL	COMMIT_NEW_TARGET
	OR	A
	RET
TST_FAIL:
	CALL	RESTORE_TGT_STATE
	SCF
	RET

COMMIT_NEW_TARGET:
	CALL	BP_CLEAR_ALL
	CALL	WP_CLEAR_ALL
	LD	HL,0100H
	LD	(MEM_VIEW_ADDR),HL
	CALL	LOAD_SYMBOLS
	CALL	SNAP_PREV_REGS
	LD	HL,STR_ST_LOADED
	LD	(STAT_MSG_PTR),HL
	RET

SAVE_TGT_STATE:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,TGT_FCB
	LD	DE,SAV_TGT_FCB
	LD	BC,36
	LDIR
	LD	HL,TGT_NAME_STR
	LD	DE,SAV_TGT_NAME
	LD	BC,20
	LDIR
	LD	HL,CMD_ARGS_BUF
	LD	DE,SAV_CMD_ARGS
	LD	BC,64
	LDIR
	LD	A,(TGT_USER)
	LD	(SAV_TGT_USER),A
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

RESTORE_TGT_STATE:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,SAV_TGT_FCB
	LD	DE,TGT_FCB
	LD	BC,36
	LDIR
	LD	HL,SAV_TGT_NAME
	LD	DE,TGT_NAME_STR
	LD	BC,20
	LDIR
	LD	HL,SAV_CMD_ARGS
	LD	DE,CMD_ARGS_BUF
	LD	BC,64
	LDIR
	LD	A,(SAV_TGT_USER)
	LD	(TGT_USER),A
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

COPY_TO_CMD_ARGS:
	LD	DE,CMD_ARGS_BUF
	LD	B,62
CTCA_LP:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	RET	Z
	INC	HL
	INC	DE
	DJNZ	CTCA_LP
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; PARSE_TARGET_SPEC: Parse "[D[U]:]NAME[.COM]" at HL into TGT_FCB/TGT_USER
;   Input : HL -> token start, A = mode (0=.COM optional, 1=.COM required)
;   Output: CF=0 on success (HL -> args tail, TGT_FCB/TGT_USER/TGT_NAME_STR)
;           CF=1 on syntax error or missing .COM in mode 1
;------------------------------------------------------------------------------
PARSE_TARGET_SPEC:
	LD	(PTS_MODE),A
	LD	(PTS_START),HL
	XOR	A
	LD	(PTS_DRV),A		; 0 = default drive
	LD	A,0FFH
	LD	(PTS_USR),A		; 0FFH = current user

	; Scan up to 4 chars for ':' before whitespace / '.' / NUL
	LD	B,4
PTS_SC:
	LD	A,(HL)
	OR	A
	JR	Z,PTS_NOPFX
	CP	' '
	JR	Z,PTS_NOPFX
	CP	9
	JR	Z,PTS_NOPFX
	CP	'.'
	JR	Z,PTS_NOPFX
	CP	':'
	JR	Z,PTS_PFX
	INC	HL
	DJNZ	PTS_SC
	JR	PTS_NOPFX

PTS_PFX:
	LD	HL,(PTS_START)
	LD	A,(HL)
	CP	':'
	JP	Z,PTS_FAIL
	CALL	TO_UPPER
	CP	'A'
	JR	C,PTS_CHK_U
	CP	'P'+1
	JR	C,PTS_GOT_D
	CP	'Z'+1
	JP	C,PTS_FAIL		; invalid drive letter Q..Z
	JR	PTS_CHK_U
PTS_GOT_D:
	SUB	'A'-1			; 1..16 (A..P)
	LD	(PTS_DRV),A
	INC	HL
	LD	A,(HL)
	CP	':'
	JR	Z,PTS_PFX_DN
PTS_CHK_U:
	; Parse 1..2 decimal digits (0..15) before ':'
	LD	B,0
	LD	C,0
PTS_ULP:
	LD	A,(HL)
	CP	':'
	JR	Z,PTS_UDN
	CP	'0'
	JP	C,PTS_FAIL
	CP	'9'+1
	JP	NC,PTS_FAIL
	SUB	'0'
	LD	D,A
	LD	A,C
	CP	2
	JP	NC,PTS_FAIL
	LD	A,B
	ADD	A,A			; *2
	LD	E,A
	ADD	A,A			; *4
	ADD	A,A			; *8
	ADD	A,E			; *10
	ADD	A,D
	LD	B,A
	INC	C
	INC	HL
	JR	PTS_ULP
PTS_UDN:
	LD	A,C
	OR	A
	JP	Z,PTS_FAIL
	LD	A,B
	CP	16
	JP	NC,PTS_FAIL
	LD	(PTS_USR),A
PTS_PFX_DN:
	INC	HL			; skip ':'
	JR	PTS_NAME

PTS_NOPFX:
	LD	HL,(PTS_START)

PTS_NAME:
	; Initialize TGT_FCB with drive, 8 spaces, "COM", and 24 zero bytes
	LD	DE,TGT_FCB
	LD	A,(PTS_DRV)
	LD	(DE),A
	INC	DE
	LD	B,8
	LD	A,' '
PTS_SP:
	LD	(DE),A
	INC	DE
	DJNZ	PTS_SP
	LD	A,'C'
	LD	(DE),A
	INC	DE
	LD	A,'O'
	LD	(DE),A
	INC	DE
	LD	A,'M'
	LD	(DE),A
	INC	DE
	LD	B,24
	XOR	A
PTS_ZR:
	LD	(DE),A
	INC	DE
	DJNZ	PTS_ZR

	; Copy 1..8 valid stem characters into TGT_FCB+1..8
	LD	DE,TGT_FCB+1
	LD	C,0
PTS_NLP:
	LD	A,(HL)
	OR	A
	JR	Z,PTS_NDN
	CP	' '
	JR	Z,PTS_NDN
	CP	9
	JR	Z,PTS_NDN
	CP	'.'
	JR	Z,PTS_NDN
	CALL	IS_BAD_FCB_CH
	JP	C,PTS_FAIL
	LD	A,C
	CP	8
	JP	NC,PTS_FAIL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	(DE),A
	INC	DE
	INC	HL
	INC	C
	JR	PTS_NLP

PTS_NDN:
	LD	A,C
	OR	A
	JP	Z,PTS_FAIL		; empty stem

	LD	A,(HL)
	CP	'.'
	JR	Z,PTS_DOT
	LD	A,(PTS_MODE)
	OR	A
	JP	NZ,PTS_FAIL		; mode 1 requires .COM
	JR	PTS_OK

PTS_DOT:
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'C'
	JP	NZ,PTS_FAIL
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'O'
	JP	NZ,PTS_FAIL
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'M'
	JP	NZ,PTS_FAIL
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,PTS_OK
	CP	' '
	JR	Z,PTS_OK
	CP	9
	JP	NZ,PTS_FAIL

PTS_OK:
	LD	A,(PTS_USR)
	LD	(TGT_USER),A
	PUSH	HL
	CALL	REBUILD_TGT_NAME_STR
	POP	HL
	OR	A
	RET

PTS_FAIL:
	SCF
	RET

IS_BAD_FCB_CH:
	; Input: A = char -> CF=1 if illegal CP/M FCB filename char
	CP	21H
	RET	C
	CP	7FH
	JR	NC,IBFC_BAD
	CP	':'
	JR	Z,IBFC_BAD
	CP	'/'
	JR	Z,IBFC_BAD
	CP	5CH			; backslash
	JR	Z,IBFC_BAD
	CP	'*'
	JR	Z,IBFC_BAD
	CP	'?'
	JR	Z,IBFC_BAD
	CP	'<'
	JR	Z,IBFC_BAD
	CP	'>'
	JR	Z,IBFC_BAD
	CP	'='
	JR	Z,IBFC_BAD
	CP	','
	JR	Z,IBFC_BAD
	CP	';'
	JR	Z,IBFC_BAD
	CP	'['
	JR	Z,IBFC_BAD
	CP	']'
	JR	Z,IBFC_BAD
	OR	A
	RET
IBFC_BAD:
	SCF
	RET

REBUILD_TGT_NAME_STR:
	; Formats "[D[U]:]<STEM>.COM\0" from TGT_FCB and TGT_USER
	LD	DE,TGT_NAME_STR
	LD	C,0
	LD	A,(TGT_FCB)
	OR	A
	JR	Z,RTNS_U
	DEC	A
	ADD	A,'A'
	LD	(DE),A
	INC	DE
	LD	C,1
RTNS_U:
	LD	A,(TGT_USER)
	CP	0FFH
	JR	Z,RTNS_COL
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	C,1
RTNS_COL:
	LD	A,C
	OR	A
	JR	Z,RTNS_NM
	LD	A,':'
	LD	(DE),A
	INC	DE
RTNS_NM:
	LD	HL,TGT_FCB+1
	LD	B,8
RTNS_LP:
	LD	A,(HL)
	AND	7FH
	CP	' '
	JR	Z,RTNS_EXT
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	RTNS_LP
RTNS_EXT:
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
	RET

;------------------------------------------------------------------------------
; FMT_REG_MEM_ROW: Format 16 virtual bytes at register-pair pointer
;   Input: A = row index, HL = table (5B/entry: 3-char label + DW ptr),
;          DE = UI_LINE_BUF
;   Output: " <LBL3><XXXX>:<16 x 'BB '>|<16 ASCII>|" (75 chars)
;------------------------------------------------------------------------------
FMT_REG_MEM_ROW:
	LD	B,0
	LD	C,A
	ADD	HL,BC			; +1*A
	SLA	C
	RL	B			; 2*A
	SLA	C
	RL	B			; 4*A
	ADD	HL,BC			; +5*A
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	BC,3
	LDIR				; Copy 3-char register label
	LD	C,(HL)
	INC	HL
	LD	B,(HL)			; BC = address of register variable
	LD	H,B
	LD	L,C
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	LD	H,B
	LD	L,C			; HL = 16-bit pointer value
	CALL	FMT_HEX16
	LD	A,':'
	LD	(DE),A
	INC	DE
	PUSH	HL			; save base for ASCII pass
	LD	B,16
FMR_HEX:
	CALL	VM_READ8
	CALL	FMT_HEX8
	LD	A,' '
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	FMR_HEX
	LD	A,'|'
	LD	(DE),A
	INC	DE
	POP	HL			; restore base for ASCII pass
	LD	B,16
FMR_ASC:
	CALL	VM_READ8
	CP	20H
	JR	C,FMR_DOT
	CP	7FH
	JR	C,FMR_CH
FMR_DOT:
	LD	A,'.'
FMR_CH:
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	FMR_ASC
	LD	A,'|'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	RET

TBL_RMEM_80:
	DB	"PC "
	DW	V_PC
	DB	"SP "
	DW	V_SP
	DB	"HL "
	DW	V_HL
	DB	"DE "
	DW	V_DE
	DB	"BC "
	DW	V_BC
	DB	"IX "
	DW	V_IX
	DB	"IY "
	DW	V_IY
	DB	"M  "
	DW	MEM_VIEW_ADDR

TBL_RMEM_120:
	DB	"PC "
	DW	V_PC
	DB	"SP "
	DW	V_SP
	DB	"HL "
	DW	V_HL
	DB	"DE "
	DW	V_DE
	DB	"BC "
	DW	V_BC
	DB	"IX "
	DW	V_IX
	DB	"IY "
	DW	V_IY
	DB	"BC'"
	DW	V_BC2
	DB	"DE'"
	DW	V_DE2
	DB	"HL'"
	DW	V_HL2
	DB	"M  "
	DW	MEM_VIEW_ADDR
	DB	"M+ "
	DW	MEM_VIEW_P16

;------------------------------------------------------------------------------
; FMT_TRACE_COMPACT: Compact 37-char PC Trace entry for 120x40 bottom-right
;   Input: A = visible row (0..11), DE = output cursor in UI_LINE_BUF
;------------------------------------------------------------------------------
FMT_TRACE_COMPACT:
	LD	HL,TRACE_SCROLL
	ADD	A,(HL)
	LD	B,A			; B = age
	LD	A,(TRACE_COUNT)
	CP	B
	JR	Z,FTC_EMP
	JR	C,FTC_EMP
	LD	A,(TRACE_HEAD)
	DEC	A
	SUB	B
	AND	63
	LD	L,A
	LD	H,0
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	PUSH	DE
	LD	DE,TRACE_RING
	ADD	HL,DE
	LD	C,(HL)
	INC	HL
	LD	H,(HL)
	LD	L,C			; HL = trace PC
	POP	DE
	LD	A,'#'
	LD	(DE),A
	INC	DE
	LD	A,B
	LD	C,'0'
FTC_D10:
	CP	10
	JR	C,FTC_D1
	SUB	10
	INC	C
	JR	FTC_D10
FTC_D1:
	ADD	A,'0'
	LD	B,A
	LD	A,C
	LD	(DE),A
	INC	DE
	LD	A,B
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE
	CALL	FMT_HEX16
	LD	A,' '
	LD	(DE),A
	INC	DE
	PUSH	DE
	CALL	DISASM_AT
	POP	DE
	LD	HL,DIS_BUF
	LD	B,28
FTC_MN:
	LD	A,(HL)
	OR	A
	JR	Z,FTC_DN
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	FTC_MN
FTC_DN:
	XOR	A
	LD	(DE),A
	RET
FTC_EMP:
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; HIGHLIGHT_CHANGED_REGS: Overprint changed AF..PC hex values in inverse video
;   Input: A = REG_COL_BASE (52 for 80x24, 80 for 120x40)
;------------------------------------------------------------------------------
HIGHLIGHT_CHANGED_REGS:
	LD	(REG_COL_BASE),A
	; Table of 8 entries: (V_REG, PREV_REG, row, col_offset)
	; AF (row 5, +3), BC (5, +11), DE (5, +19)
	LD	HL,(V_AF)
	LD	DE,(PREV_AF)
	LD	B,5
	LD	C,3
	CALL	HCR_ONE
	LD	HL,(V_BC)
	LD	DE,(PREV_AF+2)
	LD	B,5
	LD	C,11
	CALL	HCR_ONE
	LD	HL,(V_DE)
	LD	DE,(PREV_AF+4)
	LD	B,5
	LD	C,19
	CALL	HCR_ONE
	; HL (row 6, +3), IX (6, +11), IY (6, +19)
	LD	HL,(V_HL)
	LD	DE,(PREV_AF+6)
	LD	B,6
	LD	C,3
	CALL	HCR_ONE
	LD	HL,(V_IX)
	LD	DE,(PREV_AF+8)
	LD	B,6
	LD	C,11
	CALL	HCR_ONE
	LD	HL,(V_IY)
	LD	DE,(PREV_AF+10)
	LD	B,6
	LD	C,19
	CALL	HCR_ONE
	; SP (row 7, +3), PC (7, +11)
	LD	HL,(V_SP)
	LD	DE,(PREV_AF+12)
	LD	B,7
	LD	C,3
	CALL	HCR_ONE
	LD	HL,(V_PC)
	LD	DE,(PREV_AF+14)
	LD	B,7
	LD	C,11
	CALL	HCR_ONE

	; Highlight individual changed flag bits on Row 8:
	;   [S:+ Z:- H:- P:+ N:- C:+]
HIGHLIGHT_CHANGED_FLAGS:
	LD	A,(V_AF)		; Current F
	LD	B,A
	LD	A,(PREV_AF)		; Previous F
	XOR	B			; A = changed bitmask
	RET	Z
	LD	C,A			; B = cur F, C = changed bitmask
	LD	HL,TBL_FLG_HL
	LD	E,6
HCF_LP:
	LD	A,(HL)			; bit mask
	INC	HL
	LD	D,A			; D = bit mask
	AND	C
	JR	Z,HCF_SK
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A,(REG_COL_BASE)
	ADD	A,(HL)			; L = REG_COL_BASE + col_offset
	INC	HL
	LD	C,(HL)			; C = flag letter
	LD	L,A
	LD	H,8			; Row 8 = Flags row
	CALL	HOST_LOCATE_RC
	CALL	UI_INV_ON
	LD	A,C
	CALL	HOST_PUTC
	LD	A,':'
	CALL	HOST_PUTC
	POP	HL
	POP	DE
	POP	BC
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A,B			; Current F
	AND	D			; Test current bit value
	LD	A,'-'
	JR	Z,HCF_SG
	LD	A,'+'
HCF_SG:
	CALL	HOST_PUTC
	CALL	UI_INV_OFF
	POP	HL
	POP	DE
	POP	BC
HCF_SK:
	INC	HL
	INC	HL
	DEC	E
	JR	NZ,HCF_LP
	RET

TBL_FLG_HL:
	DB	80H,1,'S'
	DB	40H,5,'Z'
	DB	10H,9,'H'
	DB	04H,13,'P'
	DB	02H,17,'N'
	DB	01H,21,'C'

HCR_ONE:
	; Input: HL = cur val, DE = prev val, B = row, C = col_offset
	PUSH	HL
	OR	A
	SBC	HL,DE
	POP	HL
	RET	Z			; Unchanged -> skip
	PUSH	HL
	LD	A,(REG_COL_BASE)
	ADD	A,C
	LD	L,A
	LD	H,B
	CALL	HOST_LOCATE_RC
	CALL	UI_INV_ON
	POP	HL
	LD	DE,UI_LINE_BUF
	CALL	FMT_HEX16
	LD	HL,UI_LINE_BUF
	CALL	UI_PUTS_RAW
	JP	UI_INV_OFF

;==============================================================================
; Phase 4: Watchpoints (8 Slots), Live Edit, 64-Entry Trace Ring, Jump-to-Src
;==============================================================================
; WP_TBL entry (8 B x 8 = 64 B):
;   +0..+1 start_addr, +2..+3 end_addr, +4 mode (0=free, 1=W, 2=RW)

WP_CLEAR_ALL:
	LD	HL,WP_TBL
	LD	B,64
	XOR	A
WPCA_LP:
	LD	(HL),A
	INC	HL
	DJNZ	WPCA_LP
	LD	(WP_COUNT),A
	LD	(WP_RW_COUNT),A
	LD	(WP_HIT_FLAG),A
	RET

WP_CHECK_WRITE:
	; Input: HL = virtual addr, E = new byte; preserves BC, DE, HL
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(WP_TMP_ADDR),HL
	LD	A,E
	LD	(WP_TMP_NEW),A
	LD	HL,WP_TBL
	LD	B,8
WPCW_LP:
	PUSH	HL
	LD	DE,4
	ADD	HL,DE
	LD	A,(HL)			; mode (0=free, 1=W, 2=RW)
	POP	HL
	OR	A
	JR	Z,WPCW_NXT
	; Check start <= WP_TMP_ADDR <= end
	CALL	WP_IN_RANGE
	JR	NC,WPCW_NXT
	; Watchpoint WRITE HIT!
	LD	HL,(WP_TMP_ADDR)
	LD	(WP_HIT_ADDR),HL
	CALL	VM_READ8_RAW
	LD	(WP_HIT_OLD),A
	LD	A,(WP_TMP_NEW)
	LD	(WP_HIT_NEW),A
	LD	HL,(CUR_INS_PC)
	LD	(WP_HIT_PC),HL
	LD	A,1
	LD	(WP_HIT_FLAG),A
	POP	HL
	POP	DE
	POP	BC
	RET
WPCW_NXT:
	LD	DE,8
	ADD	HL,DE
	DJNZ	WPCW_LP
	POP	HL
	POP	DE
	POP	BC
	RET

WP_CHECK_READ:
	; Input: HL = virtual addr, A = read byte; preserves A, BC, DE, HL
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(WP_TMP_ADDR),HL
	LD	(WP_TMP_NEW),A
	LD	HL,WP_TBL
	LD	B,8
WPCR_LP:
	PUSH	HL
	LD	DE,4
	ADD	HL,DE
	LD	A,(HL)
	POP	HL
	CP	2			; mode == 2 (Read+Write)
	JR	NZ,WPCR_NXT
	CALL	WP_IN_RANGE
	JR	NC,WPCR_NXT
	LD	HL,(WP_TMP_ADDR)
	LD	(WP_HIT_ADDR),HL
	LD	A,(WP_TMP_NEW)
	LD	(WP_HIT_OLD),A
	LD	(WP_HIT_NEW),A
	LD	HL,(CUR_INS_PC)
	LD	(WP_HIT_PC),HL
	LD	A,2
	LD	(WP_HIT_FLAG),A
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET
WPCR_NXT:
	LD	DE,8
	ADD	HL,DE
	DJNZ	WPCR_LP
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

WP_IN_RANGE:
	; Input: HL -> WP_TBL slot, (WP_TMP_ADDR) = addr -> CF=1 if in range
	PUSH	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = start
	INC	HL
	PUSH	HL			; save ptr to end
	LD	HL,(WP_TMP_ADDR)
	OR	A
	SBC	HL,DE			; addr - start
	POP	HL
	JR	C,WIR_NO		; addr < start
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = end
	LD	HL,(WP_TMP_ADDR)
	EX	DE,HL			; HL = end, DE = addr
	OR	A
	SBC	HL,DE			; end - addr
	JR	C,WIR_NO		; addr > end
	POP	HL
	SCF
	RET
WIR_NO:
	POP	HL
	OR	A
	RET

;------------------------------------------------------------------------------
; DO_WP_MODAL: [W] Add/Clear Memory Watchpoint (addr, sym, a..b, R:..., -)
;------------------------------------------------------------------------------
DO_WP_MODAL:
	XOR	A
	LD	(PROMPT_BUF),A
	LD	HL,STR_WP_HDR
	LD	(MOD_HDR_PTR),HL
	LD	HL,STR_WP_L1
	LD	(MOD_L1_PTR),HL
	LD	HL,STR_WP_L2
	LD	(MOD_L2_PTR),HL
	LD	A,28
	LD	(MOD_MAX_LEN),A
	CALL	RUN_INPUT_MODAL
	RET	NC

	LD	HL,PROMPT_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z
	CP	'-'
	JR	Z,DWM_CLR
	CALL	TO_UPPER
	CP	'C'
	JR	NZ,DWM_MODE
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'L'
	DEC	HL
	JR	NZ,DWM_MODE
DWM_CLR:
	CALL	WP_CLEAR_ALL
	LD	HL,STR_ST_WPCLR
	LD	(STAT_MSG_PTR),HL
	RET

DWM_MODE:
	; Check optional "R:" prefix for Read+Write mode (2), else Write (1)
	LD	A,1
	LD	(WP_REQ_MODE),A
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'R'
	JR	NZ,DWM_RNG
	INC	HL
	LD	A,(HL)
	CP	':'
	JR	Z,DWM_SRW
	DEC	HL
	JR	DWM_RNG
DWM_SRW:
	INC	HL
	LD	A,2
	LD	(WP_REQ_MODE),A

DWM_RNG:
	; Check if ".." range separator exists in remaining string
	PUSH	HL
DWM_FDT:
	LD	A,(HL)
	OR	A
	JR	Z,DWM_SGL
	CP	'.'
	JR	NZ,DWM_FN
	INC	HL
	LD	A,(HL)
	CP	'.'
	JR	Z,DWM_HASR
	JR	DWM_FDT
DWM_FN:
	INC	HL
	JR	DWM_FDT

DWM_HASR:
	; Split at "..": write NUL at first '.', HL+1 -> end token
	DEC	HL
	LD	(HL),0
	INC	HL
	INC	HL
	LD	(WP_END_PTR),HL
	POP	HL			; HL -> start token
	CALL	PARSE_ADDR_OR_SYM
	JR	NC,DWM_BAD
	LD	(WP_REQ_ST),DE
	LD	HL,(WP_END_PTR)
	CALL	PARSE_ADDR_OR_SYM
	JR	NC,DWM_BAD
	LD	(WP_REQ_END),DE
	JR	DWM_ADD

DWM_SGL:
	POP	HL
	CALL	PARSE_ADDR_OR_SYM
	JR	NC,DWM_BAD
	LD	(WP_REQ_ST),DE
	LD	(WP_REQ_END),DE

DWM_ADD:
	; Find free slot in WP_TBL (8 slots x 8 B)
	LD	HL,WP_TBL
	LD	B,8
DWM_SL:
	PUSH	HL
	LD	DE,4
	ADD	HL,DE
	LD	A,(HL)
	POP	HL
	OR	A
	JR	Z,DWM_INS
	LD	DE,8
	ADD	HL,DE
	DJNZ	DWM_SL
	LD	HL,STR_ST_WPFULL
	LD	(STAT_MSG_PTR),HL
	RET

DWM_INS:
	LD	DE,(WP_REQ_ST)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	INC	HL
	LD	DE,(WP_REQ_END)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	INC	HL
	LD	A,(WP_REQ_MODE)
	LD	(HL),A
	LD	HL,WP_COUNT
	INC	(HL)
	CP	2
	JR	NZ,DWM_MSG
	LD	HL,WP_RW_COUNT
	INC	(HL)
DWM_MSG:
	LD	DE,STAT_DYN_BUF
	LD	HL,STR_ST_WPSET
	CALL	FMT_STR
	LD	HL,(WP_REQ_ST)
	CALL	FMT_HEX16
	LD	A,'H'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	LD	HL,STAT_DYN_BUF
	LD	(STAT_MSG_PTR),HL
	RET

DWM_BAD:
	LD	HL,STR_ST_NOSYM
	LD	(STAT_MSG_PTR),HL
	RET

;------------------------------------------------------------------------------
; DO_EDIT_MODAL: [E] Live Register (HL=1234, A=42) or Memory (0200=FF, sym=val)
;------------------------------------------------------------------------------
DO_EDIT_MODAL:
	XOR	A
	LD	(PROMPT_BUF),A
	LD	HL,STR_ED_HDR
	LD	(MOD_HDR_PTR),HL
	LD	HL,STR_ED_L1
	LD	(MOD_L1_PTR),HL
	LD	HL,STR_ED_L2
	LD	(MOD_L2_PTR),HL
	LD	A,28
	LD	(MOD_MAX_LEN),A
	CALL	RUN_INPUT_MODAL
	RET	NC

	; Split PROMPT_BUF on '='
	LD	HL,PROMPT_BUF
	CALL	SKIP_WS
	PUSH	HL
DEM_FEQ:
	LD	A,(HL)
	OR	A
	JR	Z,DEM_BADP
	CP	'='
	JR	Z,DEM_EQ
	INC	HL
	JR	DEM_FEQ
DEM_BADP:
	POP	HL
DEM_BAD:
	LD	HL,STR_ST_EDBAD
	LD	(STAT_MSG_PTR),HL
	RET

DEM_EQ:
	LD	(HL),0
	INC	HL
	CALL	SKIP_WS
	; Count hex digits of RHS (<=2 digits -> 8-bit mem poke, 3..4 -> 16-bit)
	PUSH	HL
	CALL	PARSE_HEX16_TOK
	POP	BC			; BC = RHS start
	JR	NC,DEM_BADP
	LD	(ED_VAL),DE
	; Measure raw RHS digit length into ED_IS16 (1 if >2 hex chars)
	PUSH	HL
	OR	A
	SBC	HL,BC
	LD	A,L
	CP	3
	LD	A,0
	JR	C,DEM_S16
	INC	A
DEM_S16:
	LD	(ED_IS16),A
	POP	HL

	; Now examine LHS (on stack)
	POP	HL
	CALL	SKIP_WS
	; Check 1-char and 2-char register names first
	PUSH	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	B,A
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	C,A
	OR	A
	JR	Z,DEM_R8
	CP	' '
	JR	Z,DEM_R8
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,DEM_R16
	CP	' '
	JR	Z,DEM_R16
	JP	DEM_MEM

DEM_R8:
	; 1-char register in B: A, F, B, C, D, E, H, L
	LD	A,(ED_VAL)
	LD	C,A
	LD	A,B
	CP	'A'
	LD	HL,V_AF+1
	JR	Z,DEM_W8R
	CP	'F'
	LD	HL,V_AF
	JR	Z,DEM_W8R
	CP	'B'
	LD	HL,V_BC+1
	JR	Z,DEM_W8R
	CP	'C'
	LD	HL,V_BC
	JR	Z,DEM_W8R
	CP	'D'
	LD	HL,V_DE+1
	JR	Z,DEM_W8R
	CP	'E'
	LD	HL,V_DE
	JR	Z,DEM_W8R
	CP	'H'
	LD	HL,V_HL+1
	JR	Z,DEM_W8R
	CP	'L'
	LD	HL,V_HL
	JR	Z,DEM_W8R
	JP	DEM_MEM
DEM_W8R:
	POP	AF
	LD	(HL),C
	JP	DEM_OK

DEM_R16:
	; 2-char register pair in B,C: AF, BC, DE, HL, IX, IY, SP, PC
	LD	DE,(ED_VAL)
	LD	A,B
	CP	'A'
	JR	NZ,DR16_B
	LD	A,C
	CP	'F'
	JR	NZ,DEM_MEM
	LD	(V_AF),DE
	JR	DR16_DN
DR16_B:
	CP	'B'
	JR	NZ,DR16_D
	LD	A,C
	CP	'C'
	JR	NZ,DEM_MEM
	LD	(V_BC),DE
	JR	DR16_DN
DR16_D:
	CP	'D'
	JR	NZ,DR16_H
	LD	A,C
	CP	'E'
	JR	NZ,DEM_MEM
	LD	(V_DE),DE
	JR	DR16_DN
DR16_H:
	CP	'H'
	JR	NZ,DR16_I
	LD	A,C
	CP	'L'
	JR	NZ,DEM_MEM
	LD	(V_HL),DE
	JR	DR16_DN
DR16_I:
	CP	'I'
	JR	NZ,DR16_S
	LD	A,C
	CP	'X'
	JR	NZ,DR16_IY
	LD	(V_IX),DE
	JR	DR16_DN
DR16_IY:
	CP	'Y'
	JR	NZ,DEM_MEM
	LD	(V_IY),DE
	JR	DR16_DN
DR16_S:
	CP	'S'
	JR	NZ,DR16_P
	LD	A,C
	CP	'P'
	JR	NZ,DEM_MEM
	LD	(V_SP),DE
	JR	DR16_DN
DR16_P:
	CP	'P'
	JR	NZ,DEM_MEM
	LD	A,C
	CP	'C'
	JR	NZ,DEM_MEM
	LD	(V_PC),DE
	LD	(DIS_VIEW_PC),DE
DR16_DN:
	POP	AF
	JR	DEM_OK

DEM_MEM:
	; Virtual memory poke: resolve LHS via PARSE_ADDR_OR_SYM
	POP	HL
	CALL	PARSE_ADDR_OR_SYM
	JP	NC,DEM_BAD
	EX	DE,HL			; HL = virtual target addr
	LD	A,(ED_IS16)
	OR	A
	JR	NZ,DEM_M16
	LD	A,(ED_VAL)
	LD	E,A
	CALL	VM_WRITE8
	JR	DEM_OK
DEM_M16:
	LD	DE,(ED_VAL)
	CALL	VM_WRITE16

DEM_OK:
	LD	HL,STR_ST_EDOK
	LD	(STAT_MSG_PTR),HL
	RET

;------------------------------------------------------------------------------
; 64-Entry PC Execution Trace Ring Buffer (TRACE_RING: 64 * 8 B = 512 B)
;   Slot layout: +0..+1 PC, +2 op0, +3 A, +4..+5 HL, +6..+7 SP
;------------------------------------------------------------------------------
TRACE_RECORD:
	LD	A,(TRACE_HEAD)
	AND	63
	LD	L,A
	LD	H,0
	ADD	HL,HL			; *2
	ADD	HL,HL			; *4
	ADD	HL,HL			; *8
	LD	DE,TRACE_RING
	ADD	HL,DE
	EX	DE,HL			; DE -> slot
	LD	HL,(V_PC)
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A
	INC	DE
	CALL	VM_READ8_RAW		; opcode byte at V_PC
	LD	(DE),A
	INC	DE
	LD	A,(V_AF+1)		; A register
	LD	(DE),A
	INC	DE
	LD	HL,(V_HL)
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A
	INC	DE
	LD	HL,(V_SP)
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A
	; Advance TRACE_HEAD (mod 64) and saturate TRACE_COUNT at 64
	LD	A,(TRACE_HEAD)
	INC	A
	AND	63
	LD	(TRACE_HEAD),A
	LD	A,(TRACE_COUNT)
	CP	64
	RET	NC
	INC	A
	LD	(TRACE_COUNT),A
	RET

FMT_TRACE_ROW:
	; Input: A = visible row 0..11, DE = output cursor in UI_LINE_BUF
	; Displays newest-first: age = TRACE_SCROLL + A
	LD	HL,TRACE_SCROLL
	ADD	A,(HL)
	LD	B,A			; B = age (0 = most recent)
	LD	A,(TRACE_COUNT)
	CP	B
	JP	Z,FTR_EMP
	JP	C,FTR_EMP

	; Compute ring index = (TRACE_HEAD - 1 - age) & 63
	LD	A,(TRACE_HEAD)
	DEC	A
	SUB	B
	AND	63
	LD	L,A
	LD	H,0
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	LD	DE,TRACE_RING
	ADD	HL,DE
	LD	(TR_SLOT_PTR),HL

	; Format " #NN XXXX  <DISASM 24ch> A:XX HL:XXXX SP:XXXX"
	LD	DE,UI_LINE_BUF
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	A,'#'
	LD	(DE),A
	INC	DE
	; 2-digit decimal age B (00..63)
	LD	A,B
	LD	C,'0'
FTR_D10:
	CP	10
	JR	C,FTR_D1
	SUB	10
	INC	C
	JR	FTR_D10
FTR_D1:
	ADD	A,'0'
	LD	B,A
	LD	A,C
	LD	(DE),A
	INC	DE
	LD	A,B
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE

	; Read PC from slot and disassemble
	LD	HL,(TR_SLOT_PTR)
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	LD	H,B
	LD	L,C
	CALL	FMT_HEX16
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	PUSH	DE
	CALL	DISASM_AT		; fills DIS_BUF
	POP	DE
	; Copy DIS_BUF padded/truncated to 24 chars
	LD	HL,DIS_BUF
	LD	B,24
FTR_MN:
	LD	A,(HL)
	OR	A
	JR	Z,FTR_MP
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	FTR_MN
	JR	FTR_RG
FTR_MP:
	LD	A,' '
	LD	(DE),A
	INC	DE
	DJNZ	FTR_MP

FTR_RG:
	; Append " A:XX HL:XXXX SP:XXXX"
	LD	HL,STR_TR_A
	CALL	FMT_STR
	LD	HL,(TR_SLOT_PTR)
	INC	HL
	INC	HL
	INC	HL
	LD	A,(HL)
	CALL	FMT_HEX8
	INC	HL
	PUSH	HL
	LD	HL,STR_TR_HL
	CALL	FMT_STR
	POP	HL
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	INC	HL
	PUSH	HL
	LD	H,B
	LD	L,C
	CALL	FMT_HEX16
	LD	HL,STR_TR_SP
	CALL	FMT_STR
	POP	HL
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	LD	H,B
	LD	L,C
	JP	FMT_HEX16

FTR_EMP:
	LD	DE,UI_LINE_BUF
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; ZD_DO_OPEN_SRC: [O] Jump-to-Source (<STEM>.ASM or <STEM>.C via Host +119)
;   Releases borrowed VM Far RAM banks BEFORE invoking HOST_OPEN_TARGET!
;------------------------------------------------------------------------------
ZD_DO_OPEN_SRC:
	; Check if <STEM>.ASM exists; else try <STEM>.C
	LD	A,'A'
	LD	B,'S'
	LD	C,'M'
	CALL	BUILD_SYM_FCB
	CALL	TEST_SRC_EXISTS
	JR	NC,ZDOS_ASM
	LD	A,'C'
	LD	B,' '
	LD	C,' '
	CALL	BUILD_SYM_FCB
	CALL	TEST_SRC_EXISTS
	JR	NC,ZDOS_C
	LD	HL,STR_ST_NOSRC
	LD	(STAT_MSG_PTR),HL
	JP	ZD_REDRAW

ZDOS_ASM:
	LD	HL,STR_DOT_ASM
	JR	ZDOS_GO
ZDOS_C:
	LD	HL,STR_DOT_C
ZDOS_GO:
	PUSH	HL			; save extension ptr
	; Query current drive (BDOS 25) and user (BDOS 32)
	LD	A,(TGT_FCB)
	OR	A
	JR	NZ,ZDOS_HD
	LD	C,25
	CALL	HOST_BDOS
	INC	A			; 1-based drive
ZDOS_HD:
	DEC	A			; 0-based drive
	ADD	A,'A'
	LD	(SRC_DRV_CH),A
	LD	A,(TGT_USER)
	CP	0FFH
	JR	NZ,ZDOS_HU
	LD	E,0FFH
	LD	C,32
	CALL	HOST_BDOS
ZDOS_HU:
	LD	(SRC_USR_NO),A

	; Format "<DRV><USR>:<STEM>.<EXT>" into FAR_DMA_PTR
	LD	DE,(FAR_DMA_PTR)
	LD	A,(SRC_DRV_CH)
	LD	(DE),A
	INC	DE
	LD	A,(SRC_USR_NO)
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	A,':'
	LD	(DE),A
	INC	DE
	LD	HL,TGT_FCB+1
	LD	B,8
ZDOS_NM:
	LD	A,(HL)
	CP	' '
	JR	Z,ZDOS_EX
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	ZDOS_NM
ZDOS_EX:
	POP	HL			; extension string (".ASM" / ".C")
	CALL	FMT_STR

	; Unconditionally release borrowed Far RAM banks before leaving!
	CALL	FREE_VM_BANKS
	CALL	HOST_SHOW_CURSOR
	XOR	A			; A = 0 (CP/M file)
	JP	HOST_OPEN_TARGET

TEST_SRC_EXISTS:
	; Tests if SYM_FCB exists via BDOS 15 + 16; CF=0 if found, CF=1 if miss
	CALL	SET_TGT_USER
	LD	HL,SYM_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,15
	CALL	HOST_BDOS
	CP	0FFH
	JR	NZ,TSE_OK
	CALL	RESTORE_SAV_USER
	SCF
	RET
TSE_OK:
	LD	DE,(FAR_FCB_PTR)
	LD	C,16
	CALL	HOST_BDOS
	CALL	RESTORE_SAV_USER
	OR	A
	RET

;------------------------------------------------------------------------------
; DRAW_HEADER_BAR & DRAW_DEBUG_SCREEN (Responsive 80x24 & 120x40 IDE Layouts)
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
	LD	HL,STR_HDR_BPS
	CALL	FMT_STR
	LD	A,(BP_COUNT)
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	HL,STR_HDR_WPS
	CALL	FMT_STR
	LD	A,(WP_COUNT)
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	A,(IS_WIDE_UI)
	OR	A
	LD	B,80
	JR	Z,DHB_DRAW
	LD	HL,STR_TAG_120
	CALL	FMT_STR
	LD	B,120
DHB_DRAW:
	LD	H,2
	LD	L,1
	LD	DE,UI_LINE_BUF
	LD	A,1			; inverse
	JP	UI_ROW_TEXT

DRAW_DEBUG_SCREEN:
	LD	A,(IS_WIDE_UI)
	OR	A
	JP	NZ,DRAW_WIDE_SCREEN

	; === 80x24 Compact Split-Pane Layout ===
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

	; Row 4: Section titles
	CALL	FMT_DIS_PANE_HDR
	CALL	PAD_LINE_TO_48
	LD	HL,STR_REG_HDR
	CALL	FMT_STR
	LD	H,4
	LD	L,1
	LD	B,80
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; Rows 5..12: 8 rows Disassembly (48) | Registers/Flags/Stack (28)
	LD	HL,(DIS_VIEW_PC)
	LD	(CODE_CUR),HL
	XOR	A
	LD	(DIS_LBL_DONE),A
	LD	C,0
DDS_RLP:
	PUSH	BC
	LD	A,C
	LD	B,7			; max row for label guard
	CALL	FMT_DIS_LEFT_ROW
	CALL	PAD_LINE_TO_48
	LD	HL,STR_COL_SEP
	CALL	FMT_STR
	POP	BC
	PUSH	BC
	LD	A,C
	CALL	FMT_REG_ROW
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

	; Highlight changed registers in inverse video (col base = 52)
	LD	A,52
	CALL	HIGHLIGHT_CHANGED_REGS

	; Row 13: Lower pane header (Register Memory Dump / Trace Ring)
	LD	A,(LOWER_PANE)
	OR	A
	JR	NZ,DDS_TR_HDR
	LD	DE,STR_RMEM_HDR
	JR	DDS_LH_DR
DDS_TR_HDR:
	LD	DE,UI_LINE_BUF
	LD	HL,STR_TR_PHDR
	CALL	FMT_STR
	LD	A,(TRACE_COUNT)
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	HL,STR_TR_PHDR2
	CALL	FMT_STR
	LD	DE,UI_LINE_BUF
DDS_LH_DR:
	LD	H,13
	LD	L,1
	LD	B,80
	XOR	A
	CALL	UI_ROW_TEXT

	; Rows 14..21: 8 rows of Register-Pointer Memory Dump or Trace Ring
	LD	A,(LOWER_PANE)
	OR	A
	JR	NZ,DDS_TR_BODY
	LD	C,0
DDS_MLP:
	PUSH	BC
	LD	A,C
	LD	HL,TBL_RMEM_80
	LD	DE,UI_LINE_BUF
	CALL	FMT_REG_MEM_ROW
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
	CP	8
	JR	NZ,DDS_MLP
	JR	DDS_FTR

DDS_TR_BODY:
	LD	C,0
DDS_TLP:
	PUSH	BC
	LD	A,C
	CALL	FMT_TRACE_ROW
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
	CP	8
	JR	NZ,DDS_TLP

DDS_FTR:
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

;------------------------------------------------------------------------------
; DRAW_WIDE_SCREEN: 120x40 4-Pane Expanded IDE Layout
;   Top-Left (76x18): Disassembly | Top-Right (40x18): Regs, Stack, Breakpoints
;   Bot-Left (76x12): 16B Reg-Ptr Memory | Bot-Right (40x12): PC Trace Ring
;------------------------------------------------------------------------------
DRAW_WIDE_SCREEN:
	LD	H,1
	LD	L,1
	LD	B,120
	LD	C,'='
	CALL	UI_BORDER
	CALL	DRAW_HEADER_BAR
	LD	H,3
	LD	L,1
	LD	B,120
	LD	C,'-'
	CALL	UI_BORDER

	; Row 4: Top pane titles (76 | 40)
	CALL	FMT_DIS_PANE_HDR
	CALL	PAD_LINE_TO_76
	LD	HL,STR_REG_HDR
	CALL	FMT_STR
	LD	H,4
	LD	L,1
	LD	B,120
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; Rows 5..22 (18 rows): Disassembly | Regs/Flags/Stack/Breakpoints
	LD	HL,(DIS_VIEW_PC)
	LD	(CODE_CUR),HL
	XOR	A
	LD	(DIS_LBL_DONE),A
	LD	C,0
DWS_TLP:
	PUSH	BC
	LD	A,C
	LD	B,17
	CALL	FMT_DIS_LEFT_ROW
	CALL	PAD_LINE_TO_76
	LD	HL,STR_COL_SEP
	CALL	FMT_STR
	POP	BC
	PUSH	BC
	LD	A,C
	CALL	FMT_WIDE_RIGHT
	POP	BC
	PUSH	BC
	LD	A,C
	ADD	A,5
	LD	H,A
	LD	L,1
	LD	B,120
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT
	POP	BC
	INC	C
	LD	A,C
	CP	18
	JR	NZ,DWS_TLP

	; Highlight changed registers in inverse video (col base = 80)
	LD	A,80
	CALL	HIGHLIGHT_CHANGED_REGS

	; Row 23: Mid divider
	LD	H,23
	LD	L,1
	LD	B,120
	LD	C,'-'
	CALL	UI_BORDER

	; Row 24: Bottom pane titles (Reg-Ptr Memory Dump | PC Trace Ring)
	LD	DE,UI_LINE_BUF
	LD	HL,STR_WMEM_HDR
	CALL	FMT_STR
	CALL	PAD_LINE_TO_76
	LD	HL,STR_WTR_HDR
	CALL	FMT_STR
	LD	A,(TRACE_COUNT)
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	HL,STR_WTR_HDR2
	CALL	FMT_STR
	LD	H,24
	LD	L,1
	LD	B,120
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; Rows 25..36 (12 rows): Reg-Ptr Memory (76) | PC Trace Ring (40)
	LD	HL,(MEM_VIEW_ADDR)
	LD	DE,16
	ADD	HL,DE
	LD	(MEM_VIEW_P16),HL
	LD	C,0
DWS_BLP:
	PUSH	BC
	LD	A,C
	LD	HL,TBL_RMEM_120
	LD	DE,UI_LINE_BUF
	CALL	FMT_REG_MEM_ROW
	CALL	PAD_LINE_TO_76
	LD	HL,STR_COL_SEP
	CALL	FMT_STR
	POP	BC
	PUSH	BC
	LD	A,C
	CALL	FMT_TRACE_COMPACT
	POP	BC
	PUSH	BC
	LD	A,C
	ADD	A,25
	LD	H,A
	LD	L,1
	LD	B,120
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT
	POP	BC
	INC	C
	LD	A,C
	CP	12
	JR	NZ,DWS_BLP

	; Row 37: Footer divider
	LD	H,37
	LD	L,1
	LD	B,120
	LD	C,'-'
	CALL	UI_BORDER
	; Row 38: Verbose footer + Status
	LD	DE,UI_LINE_BUF
	LD	HL,STR_WFTR_KEYS
	CALL	FMT_STR
	LD	HL,(STAT_MSG_PTR)
	CALL	FMT_STR
	LD	H,38
	LD	L,1
	LD	B,120
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT
	; Row 39: Bottom border
	LD	H,39
	LD	L,1
	LD	B,120
	LD	C,'='
	JP	UI_BORDER

;------------------------------------------------------------------------------
; Shared Disassembly Pane Formatters (Used by both 80x24 and 120x40)
;------------------------------------------------------------------------------
FMT_DIS_PANE_HDR:
	LD	DE,UI_LINE_BUF
	LD	HL,STR_DIS_HDR
	CALL	FMT_STR
	LD	A,(SYM_SRC_EXT)
	OR	A
	JR	Z,FDPH_NO
	CP	1
	LD	HL,STR_EXT_SYM
	JR	Z,FDPH_SE
	LD	HL,STR_EXT_MAP
FDPH_SE:
	CALL	FMT_STR
	LD	HL,(SYM_COUNT)
	CALL	FMT_DEC16
	LD	HL,STR_SYMS_CL
	JP	FMT_STR
FDPH_NO:
	LD	HL,STR_NO_SYMS
	JP	FMT_STR

FMT_DIS_LEFT_ROW:
	; Input: A = row index C, B = max label row guard (7 or 17)
	; Formats left disassembly text into UI_LINE_BUF (advances CODE_CUR)
	; On Row 0 when following live PC after >=1 executed instruction,
	; renders '<XXXX ...' for LAST_EXEC_PC without advancing CODE_CUR.
	LD	DE,UI_LINE_BUF
	LD	C,A
	OR	A
	JR	NZ,FDLR_NORM
	LD	A,(HAS_LAST_EXEC)
	OR	A
	JR	Z,FDLR_NORM
	LD	HL,(DIS_VIEW_PC)
	LD	DE,(V_PC)
	OR	A
	SBC	HL,DE
	JR	NZ,FDLR_NORM
	; Render last executed instruction with '<' prefix (keep CODE_CUR)
	LD	DE,UI_LINE_BUF
	LD	A,'<'
	LD	(DE),A
	INC	DE
	LD	HL,(LAST_EXEC_PC)
	CALL	FMT_HEX16
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	PUSH	DE
	LD	HL,(LAST_EXEC_PC)
	CALL	DISASM_AT
	POP	DE
	JR	FDLR_EMIT_BYTES

FDLR_NORM:
	LD	DE,UI_LINE_BUF
	LD	A,(DIS_LBL_DONE)
	OR	A
	JR	NZ,FDLR_INST
	LD	A,C
	CP	B
	JR	NC,FDLR_INST
	LD	HL,(CODE_CUR)
	CALL	SYM_FIND_ADDR
	JR	NC,FDLR_INST
	LD	A,' '
	LD	(DE),A
	INC	DE
	CALL	FMT_STR
	LD	A,':'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	LD	A,1
	LD	(DIS_LBL_DONE),A
	RET

FDLR_INST:
	XOR	A
	LD	(DIS_LBL_DONE),A
	; Prefix '>' if CODE_CUR == V_PC, else '*' if active BP, else ' '
	LD	HL,(CODE_CUR)
	LD	DE,(V_PC)
	OR	A
	SBC	HL,DE
	JR	NZ,FDLR_CBP
	LD	A,'>'
	JR	FDLR_PF
FDLR_CBP:
	LD	HL,(CODE_CUR)
	CALL	BP_FIND
	LD	A,' '
	JR	NC,FDLR_PF
	LD	A,'*'
FDLR_PF:
	LD	DE,UI_LINE_BUF
	LD	(DE),A
	INC	DE
	LD	HL,(CODE_CUR)
	CALL	FMT_HEX16
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE

	PUSH	DE
	LD	HL,(CODE_CUR)
	CALL	DISASM_AT		; HL = next VA, fills DIS_BUF
	LD	(CODE_CUR),HL
	POP	DE

FDLR_EMIT_BYTES:

	LD	HL,DIS_BYTES
	LD	A,(DIS_LEN)
	LD	C,A
	LD	B,4
FDLR_BLP:
	LD	A,C
	OR	A
	JR	Z,FDLR_BSP
	LD	A,(HL)
	INC	HL
	DEC	C
	CALL	FMT_HEX8
	LD	A,' '
	LD	(DE),A
	INC	DE
	DJNZ	FDLR_BLP
	JR	FDLR_MN
FDLR_BSP:
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	DJNZ	FDLR_BLP
FDLR_MN:
	LD	HL,DIS_BUF
	LD	A,(IS_WIDE_UI)
	OR	A
	JP	Z,FMT_STR_MAX48
	JP	FMT_STR_MAX76

FMT_WIDE_RIGHT:
	; Input: A = row 0..17, DE = cursor at col 78 in UI_LINE_BUF
	CP	8
	JP	C,FMT_REG_ROW
	CP	8
	JR	Z,FWR_STK8
	CP	9
	JR	Z,FWR_STK12
	CP	10
	JR	Z,FWR_DIV
	CP	11
	JR	Z,FWR_BPH
	; Rows 12..17: list up to 6 active breakpoints (index A-12)
	SUB	12
	JP	FMT_BP_LIST_ROW
FWR_STK8:
	LD	HL,(V_SP)
	LD	BC,8
	ADD	HL,BC
	JP	FMT_STK_PAIR
FWR_STK12:
	LD	HL,(V_SP)
	LD	BC,12
	ADD	HL,BC
	JP	FMT_STK_PAIR
FWR_DIV:
	LD	HL,STR_WR_DIV
	JP	FMT_STR
FWR_BPH:
	LD	HL,STR_WR_BPH
	CALL	FMT_STR
	LD	A,(BP_COUNT)
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	A,')'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	RET

FMT_BP_LIST_ROW:
	; Input: A = Nth active BP (0..5), DE = output buf
	LD	C,A
	LD	HL,BP_TBL
	LD	B,16
FBL_LP:
	PUSH	HL
	INC	HL
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,FBL_NXT
	LD	A,C
	OR	A
	JR	Z,FBL_HIT
	DEC	C
FBL_NXT:
	POP	HL
	LD	A,4
	ADD	A,L
	LD	L,A
	JR	NC,FBL_NC
	INC	H
FBL_NC:
	DJNZ	FBL_LP
	RET
FBL_HIT:
	POP	HL
	LD	A,'*'
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	LD	H,B
	LD	L,C
	CALL	FMT_HEX16
	LD	A,'H'
	LD	(DE),A
	INC	DE
	; Append symbol name if known
	CALL	SYM_FIND_ADDR
	RET	NC
	LD	A,' '
	LD	(DE),A
	INC	DE
	JP	FMT_STR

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
; Action 2: Config Modal (Centered 56x12)
;==============================================================================
DO_Z80DBG_CONFIG:
	CALL	INIT_HOST_API
	JP	C,ZD_INIT_ERR
	CALL	HOST_HIDE_CURSOR

	LD	A,(HOST_ROWS)
	SUB	12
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

	; [5] Run -> Console auto-switch
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_CFG_5
	CALL	FMT_STR
	LD	A,(CFG_AUTO_CON)
	OR	A
	LD	HL,STR_CFG_STAY
	JR	Z,CFG_A0
	LD	HL,STR_CFG_AUTO
CFG_A0:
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
	CP	'5'
	JR	Z,CFG_T5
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
CFG_T5:
	LD	A,(CFG_AUTO_CON)
	XOR	1
	LD	(CFG_AUTO_CON),A
	JP	CFG_DRAW
CFG_DONE:
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET

;------------------------------------------------------------------------------
; FMT_STR_MAX48 / PAD_LINE_TO_48: Exact 48-col left-pane formatting helpers
;------------------------------------------------------------------------------
FMT_STR_MAX48:
	; Input: HL = NUL-term string, DE = cursor inside UI_LINE_BUF
	PUSH	BC
	LD	BC,UI_LINE_BUF + 48
	JR	FSM_LP
FMT_STR_MAX76:
	PUSH	BC
	LD	BC,UI_LINE_BUF + 76
FSM_LP:
	LD	A,(HL)
	OR	A
	JR	Z,FSM_DN
	PUSH	HL
	LD	H,D
	LD	L,E
	OR	A
	SBC	HL,BC
	POP	HL
	JR	NC,FSM_DN
	LD	(DE),A
	INC	HL
	INC	DE
	JR	FSM_LP
FSM_DN:
	XOR	A
	LD	(DE),A
	POP	BC
	RET

PAD_LINE_TO_48:
	; Pads spaces from DE up to UI_LINE_BUF + 48; returns DE = +48
	PUSH	BC
	PUSH	HL
	LD	BC,UI_LINE_BUF + 48
	JR	PLT_LP
PAD_LINE_TO_76:
	PUSH	BC
	PUSH	HL
	LD	BC,UI_LINE_BUF + 76
PLT_LP:
	LD	H,D
	LD	L,E
	OR	A
	SBC	HL,BC
	JR	NC,PLT_DN
	LD	A,' '
	LD	(DE),A
	INC	DE
	JR	PLT_LP
PLT_DN:
	XOR	A
	LD	(DE),A
	POP	HL
	POP	BC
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
STR_HDR_BPS:	DB	"  BPs:",0
STR_HDR_WPS:	DB	"  WPs:",0
STR_TAG_120:	DB	"  [120x40]",0
STR_DIS_HDR:	DB	" DISASSEMBLY (",0
STR_EXT_SYM:	DB	".SYM: ",0
STR_EXT_MAP:	DB	".MAP: ",0
STR_SYMS_CL:	DB	" syms)",0
STR_NO_SYMS:	DB	"No .SYM/.MAP)",0
STR_REG_HDR:	DB	"| REGISTERS, FLAGS & STACK",0
STR_RMEM_HDR:	DB	" REG POINTER MEMORY (16B)  ([M] Addr [/] Pg "
		DB	"[Tab] Trace [^]] Console)",0
STR_TR_PHDR:	DB	" PC TRACE RING (",0
STR_TR_PHDR2:	DB	"/64  [/] Scroll  [Tab] Reg Mem  [^]] Console)",0
STR_TR_A:	DB	" A:",0
STR_TR_HL:	DB	" HL:",0
STR_TR_SP:	DB	" SP:",0
STR_SAFE_LOG1:	DB	"[SAFE: BDOS ",0
STR_SAFE_LOG2:	DB	" BLOCKED]",13,10,0
STR_DOT_ASM:	DB	".ASM",0
STR_DOT_C:	DB	".C",0
STR_WMEM_HDR:	DB	" REG POINTER MEMORY (16B)  ([M] Addr  [/] Page"
		DB	"  [^]] Full Console)",0
STR_WTR_HDR:	DB	"| PC TRACE RING (",0
STR_WTR_HDR2:	DB	"/64)",0
STR_CON_BDG_EX:	DB	"[EXITED: Ctrl+] Debug] ",0
STR_CON_BDG_PS:	DB	"[CONSOLE: Ctrl+] Debug]",0
STR_WR_DIV:	DB	"--------------------------------------",0
STR_WR_BPH:	DB	"BREAKPOINTS (Active: ",0
STR_COL_SEP:	DB	"| ",0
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
STR_FTR_KEYS:	DB	" [S]tp [N]xt [U]t [R]un [B]p [M]m [C]on [L]d "
		DB	"[Q]| ",0
STR_WFTR_KEYS:	DB	" [S]tep [N]ext [U]Out [R]un [B]rk [M]em "
		DB	"[C]on(^]) [L]oad [A]rgs [X]Rst [Q]uit | ",0
STR_ST_READY:	DB	"Ready (64KB Sandbox)",0
STR_ST_RAN:	DB	"Ran: ",0
STR_ST_EXIT:	DB	"Program exited (Warm Boot)",0
STR_ST_HALT:	DB	"CPU HALT executed",0
STR_ST_BRK:	DB	"Interrupted by user",0
STR_ST_NOSYM:	DB	"Unknown symbol/addr",0
STR_ST_VIEW:	DB	"Viewing ",0
STR_ST_NEXT:	DB	"Step Over complete",0
STR_ST_OUT:	DB	"Step Out complete",0
STR_ST_BPHIT:	DB	"Breakpoint hit at ",0
STR_ST_BPSET:	DB	"BP set at ",0
STR_ST_BPOFF:	DB	"BP cleared at ",0
STR_ST_BPCLR:	DB	"All breakpoints cleared",0
STR_ST_BPFULL:	DB	"Breakpoints full (16)",0
STR_ST_MEM:	DB	"Memory @ ",0
STR_ST_ARGS:	DB	"Args applied & reloaded",0
STR_ST_LOADED:	DB	"Target .COM loaded",0
STR_ST_WPHIT:	DB	"WP ",0
STR_ST_WPARR:	DB	"->",0
STR_ST_WPAT:	DB	" @",0
STR_ST_WPSET:	DB	"WP set at ",0
STR_ST_WPCLR:	DB	"All watchpoints cleared",0
STR_ST_WPFULL:	DB	"Watchpoints full (8)",0
STR_ST_EDOK:	DB	"Reg/Mem updated",0
STR_ST_EDBAD:	DB	"Invalid edit syntax",0
STR_ST_NOSRC:	DB	"No .ASM/.C source found",0

; Modal Strings
STR_GTO_HDR:	DB	"GOTO ADDRESS OR SYMBOL",0
STR_GTO_L1:	DB	"  Enter hex addr, symbol, or PC/SP/HL/IX/IY:",0
STR_GTO_IN:	DB	"  Target: [",0
STR_GTO_L2:	DB	"  Examples: 0100, START, _fact, SP",0
STR_GTO_FTR:	DB	"[Enter] Jump   [ESC] Cancel",0

STR_INP_PRE:	DB	"  Input : [",0
STR_MOD_FTR:	DB	"[Enter] Confirm   [ESC] Cancel",0

STR_BP_HDR:	DB	"TOGGLE BREAKPOINT (MAX 16)",0
STR_BP_L1:	DB	"  Symbol/hex addr (blank=view PC, '-'=clear):",0
STR_BP_L2:	DB	"  Examples: _fact, HELPER, 0124, -",0

STR_WP_HDR:	DB	"MEMORY WATCHPOINT (MAX 8)",0
STR_WP_L1:	DB	"  Addr/sym, start..end, R:addr (RW), '-'=clr:",0
STR_WP_L2:	DB	"  Examples: _g_sum, 0200..020F, R:0200, -",0

STR_ED_HDR:	DB	"EDIT REGISTER OR MEMORY",0
STR_ED_L1:	DB	"  Syntax: REG=HEX or ADDR/SYM=HEX (8/16-bit):",0
STR_ED_L2:	DB	"  Examples: HL=1234, A=42, _g_sum=0064",0

STR_MEM_HDR:	DB	"MEMORY DUMP ADDRESS",0
STR_MEM_L1:	DB	"  Enter hex addr, symbol, or SP/HL/IX/IY/PC:",0
STR_MEM_L2:	DB	"  Examples: 0100, _g_sum, WORK, SP",0

STR_LD_HDR:	DB	"OPEN TARGET .COM",0
STR_LD_L1:	DB	"  Enter [D[U]:]FILE[.COM] (optional args):",0
STR_LD_L2:	DB	"  Examples: PROG.COM, C:TEST, J0:APP arg1",0

STR_ARG_HDR:	DB	"TARGET .COM & CMDLINE ARGS",0
STR_ARG_L1:	DB	"  Args or [D[U]:]NEWPROG.COM [args]:",0
STR_ARG_L2:	DB	"  Populates CP/M 0080H tail & 005CH/006CH.",0

; Disassembler Mnemonic & Operand Tables
TBL_DIS_R8:	DB	"BCDEHLMA"
TBL_DIS_CC:	DB	"NZZ NCC POPEP M "
TBL_DIS_ALU:	DB	"ADD  A,",0,"ADC  A,",0,"SUB  ",0,"SBC  A,",0
		DB	"AND  ",0,"XOR  ",0,"OR   ",0,"CP   ",0
TBL_DIS_ROT:	DB	"RLC  ",0,"RRC  ",0,"RL   ",0,"RR   ",0
		DB	"SLA  ",0,"SRA  ",0,"SLL  ",0,"SRL  ",0
TBL_DIS_Z7:	DB	"RLCA",0,"RRCA",0,"RLA",0,"RRA",0
		DB	"DAA",0,"CPL",0,"SCF",0,"CCF",0
TBL_DIS_EDM:	DB	"LD   I,A",0,"LD   R,A",0,"LD   A,I",0
		DB	"LD   A,R",0,"RRD",0,"RLD",0
TBL_DIS_BLK:	DB	"LDI",0,"CPI",0,"INI",0,"OUTI",0
		DB	"LDD",0,"CPD",0,"IND",0,"OUTD",0
		DB	"LDIR",0,"CPIR",0,"INIR",0,"OTIR",0
		DB	"LDDR",0,"CPDR",0,"INDR",0,"OTDR",0

STR_DR_BC:	DB	"BC",0
STR_DR_DE:	DB	"DE",0
STR_DR_HL:	DB	"HL",0
STR_DR_SP:	DB	"SP",0
STR_DR_AF:	DB	"AF",0
STR_DR_IX:	DB	"IX",0
STR_DR_IY:	DB	"IY",0
STR_DR_MHL:	DB	"(HL)",0

STR_DM_DB:	DB	"DEFB ",0
STR_DM_NOP:	DB	"NOP",0
STR_DM_EXAF:	DB	"EX   AF,AF'",0
STR_DM_DJNZ:	DB	"DJNZ ",0
STR_DM_JR:	DB	"JR   ",0
STR_DM_LD:	DB	"LD   ",0
STR_DM_ADD:	DB	"ADD  ",0
STR_DM_INC:	DB	"INC  ",0
STR_DM_DEC:	DB	"DEC  ",0
STR_DM_HALT:	DB	"HALT",0
STR_DM_RET:	DB	"RET",0
STR_DM_RET_S:	DB	"RET  ",0
STR_DM_POP:	DB	"POP  ",0
STR_DM_PUSH:	DB	"PUSH ",0
STR_DM_EXX:	DB	"EXX",0
STR_DM_JP:	DB	"JP   ",0
STR_DM_LDSP:	DB	"LD   SP,",0
STR_DM_OUTP:	DB	"OUT  (",0
STR_DM_INP:	DB	"IN   A,(",0
STR_DM_EXSP:	DB	"EX   (SP),",0
STR_DM_EXDE:	DB	"EX   DE,HL",0
STR_DM_DI:	DB	"DI",0
STR_DM_EI:	DB	"EI",0
STR_DM_CALL:	DB	"CALL ",0
STR_DM_RST:	DB	"RST  ",0
STR_DM_BIT:	DB	"BIT  ",0
STR_DM_RES:	DB	"RES  ",0
STR_DM_SET:	DB	"SET  ",0
STR_DM_MLT:	DB	"MLT  ",0
STR_DM_IN:	DB	"IN   ",0
STR_DM_OUTC:	DB	"OUT  (C),",0
STR_DM_SBCHL:	DB	"SBC  HL,",0
STR_DM_ADCHL:	DB	"ADC  HL,",0
STR_DM_NEG:	DB	"NEG",0
STR_DM_RETI:	DB	"RETI",0
STR_DM_RETN:	DB	"RETN",0
STR_DM_IM:	DB	"IM   ",0

STR_DO_MBCA:	DB	"(BC),A",0
STR_DO_AMBC:	DB	"A,(BC)",0
STR_DO_MDEA:	DB	"(DE),A",0
STR_DO_AMDE:	DB	"A,(DE)",0
STR_DO_RCOM:	DB	"),",0
STR_DO_CLPR:	DB	",(",0
STR_DO_RCMA:	DB	"),A",0
STR_DO_ALPR:	DB	"A,(",0
STR_DO_MC:	DB	"(C)",0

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
STR_CFG_5:	DB	"  [5] Run->Console: ",0
STR_CFG_AUTO:	DB	"AUTO (Full Screen)",0
STR_CFG_STAY:	DB	"STAY (Debug View)",0
STR_CFG_HINT:	DB	"  Press [1]-[5] to toggle options.",0
STR_CFG_FTR:	DB	"[1-5] Toggle   [Enter] / [ESC] Close",0

; Configuration defaults (1=Z180 MLT enabled by default for SC131/RC2014 compat,
; 0=SAFE disk writes, 0=STUB I/O, 0=CCP 0D000H stack, 1=AUTO full-screen con)
CFG_CPU:	DB	1
CFG_DISK:	DB	0
CFG_IO:		DB	0
CFG_STACK:	DB	0
CFG_AUTO_CON:	DB	1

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

; Disassembler & Symbol Loader State (Phase 2)
SYM_COUNT:	DW	0
SYM_SRC_EXT:	DB	0
SYM_LINE_LEN:	DB	0
SYM_PARSE_PTR:	DW	0
SYM_TMP_ADDR:	DW	0
SYM_TMP_NAME:	DS	12
DIS_VIEW_PC:	DW	0100H
DIS_VA:		DW	0
DIS_CUR:	DW	0
DIS_OUT:	DW	0
DIS_IDX:	DB	0
DIS_OP:		DB	0
DIS_LEN:	DB	0
DIS_HAS_D:	DB	0
DIS_DISP:	DB	0
DIS_LBL_DONE:	DB	0
DIS_BYTES:	DS	4
PROMPT_LEN:	DB	0

; Phase 3 Stepping, Breakpoint, Memory & Layout State
BP_COUNT:	DB	0
STEP_TGT_PC:	DW	0
STEP_START_SP:	DW	0
MEM_VIEW_ADDR:	DW	0100H
MEM_CUR:	DW	0
LOWER_PANE:	DB	0
IS_WIDE_UI:	DB	0
REG_COL_BASE:	DB	52
MOD_HDR_PTR:	DW	0
MOD_L1_PTR:	DW	0
MOD_L2_PTR:	DW	0
MOD_MAX_LEN:	DB	16

; Phase 4 Watchpoint, Edit, Trace Ring & Jump-to-Source State
WP_COUNT:	DB	0
WP_RW_COUNT:	DB	0
WP_ARMED:	DB	0
WP_HIT_FLAG:	DB	0
WP_HIT_ADDR:	DW	0
WP_HIT_OLD:	DB	0
WP_HIT_NEW:	DB	0
WP_HIT_PC:	DW	0
WP_TMP_ADDR:	DW	0
WP_TMP_NEW:	DB	0
WP_REQ_MODE:	DB	1
WP_REQ_ST:	DW	0
WP_REQ_END:	DW	0
WP_END_PTR:	DW	0
CUR_INS_PC:	DW	0
LAST_EXEC_PC:	DW	0
HAS_LAST_EXEC:	DB	0
ED_VAL:		DW	0
ED_IS16:	DB	0
TRACE_HEAD:	DB	0
TRACE_COUNT:	DB	0
TRACE_SCROLL:	DB	0
TR_SLOT_PTR:	DW	0
WIDE_BOT_TRACE:	DB	0
SRC_DRV_CH:	DB	'A'
SRC_USR_NO:	DB	0
TGT_USER:	DB	0FFH
SAV_USER:	DB	0
SAV_TGT_USER:	DB	0FFH
PTS_MODE:	DB	0
PTS_START:	DW	0
PTS_DRV:	DB	0
PTS_USR:	DB	0FFH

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
CON_CUR_COLS:	DB	80
CON_CUR_ROWS:	DB	24
IN_CONSOLE_VIEW: DB	0
CON_ABORT_FLAG:	DB	0
MEM_VIEW_P16:	DW	0110H

; Uninitialized Far RAM BSS (accounted via mkprl.py --bss 10752)
ZD_BSS_BASE:
PREV_AF		EQU	ZD_BSS_BASE			;    16 B
TGT_FCB		EQU	PREV_AF + 16			;    36 B
TGT_NAME_STR	EQU	TGT_FCB + 36			;    20 B
UI_LINE_BUF	EQU	TGT_NAME_STR + 20		;   128 B
CON_BUF		EQU	UI_LINE_BUF + 128		; 4,800 B (40 * 120)
SYM_TBL		EQU	CON_BUF + CON_BUF_SIZE		; 4,096 B (256 * 16)
TRACE_RING	EQU	SYM_TBL + 4096			;   512 B (64 * 8)
BP_TBL		EQU	TRACE_RING + 512		;    64 B (16 * 4)
WP_TBL		EQU	BP_TBL + 64			;    64 B (8 * 8)
SYM_FCB		EQU	WP_TBL + 64			;    36 B
SYM_SEC_BUF	EQU	SYM_FCB + 36			;   128 B
SYM_LINE_BUF	EQU	SYM_SEC_BUF + 128		;    96 B
DIS_BUF		EQU	SYM_LINE_BUF + 96		;    48 B
PROMPT_BUF	EQU	DIS_BUF + 48			;    40 B
STAT_DYN_BUF	EQU	PROMPT_BUF + 40			;    48 B
CMD_ARGS_BUF	EQU	STAT_DYN_BUF + 48		;    64 B
SAV_TGT_FCB	EQU	CMD_ARGS_BUF + 64		;    36 B
SAV_TGT_NAME	EQU	SAV_TGT_FCB + 36		;    20 B
SAV_CMD_ARGS	EQU	SAV_TGT_NAME + 20		;    64 B
ZD_BSS_END	EQU	SAV_CMD_ARGS + 64
