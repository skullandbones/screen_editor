;==============================================================================
; CPNET.ASM - Clean-Room CP/NET 1.2 Serial Virtual Disk Plugin for SE.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format (8KB Far RAM Slot)
;
; Implements a clean-room DRI CP/NET 1.2 serial client communicating over
; RomWBW HBIOS Char Unit 1 (2nd RC2014 UART: SIO1: / ASCI1:) via CALL 0FFF0H.
; Zero Bank 0 TPA footprint; supports DYNAMIC load-on-demand policy.
;
; Safety Interlocks:
;   1. BDOS Function 12 (H & 0x02): Refuses UART access if CP/NET is resident.
;   2. HBIOS SYSGET CIOCNT + Console Exclusion: Validates Char Unit presence.
;   3. Bounded 256-byte RX FIFO drain prior to handshake.
;   4. Non-blocking CIOIST polling with 50Hz HBIOS TIMER timeout & ESC abort.
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Plugin ABI Jump Table (+0..+9)
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_CPNET_EXEC		; +0: Action 0 (Virtual Disk Browser)
	JP	DO_CPNET_ABOUT		; +3: Action 1 (About Modal)
	JP	DO_CPNET_CONFIG		; +6: Action 2 (Config Modal)
	JP	DO_CPNET_DIRECT_SAVE	; +9: Action 3 (Direct Ctrl+S Save)
	JP	DO_CPNET_VFS_EXEC	; +12: Action 4 (Headless VFS API)

;------------------------------------------------------------------------------
; Constants
;------------------------------------------------------------------------------
HBIOS_PROXY	EQU	0FFF0H		; RomWBW HBIOS Common RAM entry
BF_CIOIN	EQU	00H		; Character input
BF_CIOOUT	EQU	01H		; Character output
BF_CIOIST	EQU	02H		; Character input status (count)
BF_CIOOST	EQU	03H		; Character output status (ready)
BF_SYSGET	EQU	0F8H		; System get
SYSGET_CIOCNT	EQU	00H		; Subfunc: serial unit count in E
SYSGET_TIMER	EQU	0D0H		; Subfunc: 50Hz timer in DE:HL

CPN_SOH		EQU	01H
CPN_STX		EQU	02H
CPN_ETX		EQU	03H
CPN_EOT		EQU	04H
CPN_ENQ		EQU	05H
CPN_ACK		EQU	06H
CPN_NAK		EQU	15H

FNC_SELDSK	EQU	14
FNC_OPEN	EQU	15
FNC_CLOSE	EQU	16
FNC_SFIRST	EQU	17
FNC_SNEXT	EQU	18
FNC_DELETE	EQU	19
FNC_READSEQ	EQU	20
FNC_WRITESEQ	EQU	21
FNC_MAKE	EQU	22
FNC_RENAME	EQU	23
FNC_LOGIN	EQU	64
FNC_LOGOFF	EQU	65
FNC_EXT_PROBE	EQU	80H		; Optional subdir capability probe
FNC_EXT_CHDIR	EQU	81H		; Optional chdir (null-terminated)
FNC_EXT_GETCWD	EQU	82H		; Optional getcwd
FNC_EXT_LISTDIR	EQU	83H		; Optional list subdirectories
DIR_TAG_MARKER	EQU	0FFH		; Entry[11]=0xFF marks <DIR> entry

MAX_DIR_FILES	EQU	32		; Max cached directory entries
DIR_ENTRY_SZ	EQU	12		; 11B FCB name + 1B RC records
VIS_ROWS	EQU	8		; Visible rows in Tier 1 browser
BROWSER_LINES	EQU	16		; Total Tier 1 content lines

;------------------------------------------------------------------------------
; Persistent In-Image Configuration Defaults (modifiable via [C] Config)
;------------------------------------------------------------------------------
CFG_UNIT:	DB	1		; HBIOS Char Unit (1..7, default 1)
CFG_SERVER_ID:	DB	00H		; CP/NET Server DID (00h..FEh)
CFG_CLIENT_ID:	DB	0FFH		; CP/NET Client SID (01h..FFh)
CFG_TIMEOUT_S:	DB	2		; Serial byte timeout in seconds (1..5)
VFS_SESS_OK:	DB	0		; Headless VFS session active flag

;------------------------------------------------------------------------------
; Action 0: Main Virtual Disk Browser
;------------------------------------------------------------------------------
DO_CPNET_EXEC:
	CALL	INIT_HOST_API
	JP	C,EXEC_ABI_ERR

	CALL	CPNET_SAFETY_GUARDS
	JR	NC,EXEC_UART_OK
	XOR	A
	OR	A
	RET

;------------------------------------------------------------------------------
; CPNET_SAFETY_GUARDS: Enforce Guard 1 (BDOS 12) & Guard 2 (HBIOS Char Unit)
; Output: CY=0 safe to use UART, CY=1 blocked (modal already displayed)
;------------------------------------------------------------------------------
CPNET_SAFETY_GUARDS:
	; Guard 1: Check BDOS Function 12 (H bit 1 = CP/NET resident)
	LD	C,12
	LD	DE,0
	CALL	HOST_BDOS
	BIT	1,H
	JR	Z,CSG_NO_RES_CPNET
	LD	DE,STR_ERR_RESIDENT
	CALL	SHOW_MSG_MODAL
	SCF
	RET

CSG_NO_RES_CPNET:
	; Guard 2: Verify HBIOS Char Unit presence and non-console unit
	LD	A,(CFG_UNIT)
	OR	A
	JR	Z,CSG_NO_UART
	LD	B,BF_SYSGET
	LD	C,SYSGET_CIOCNT
	CALL	CALL_HBIOS
	OR	A
	JR	NZ,CSG_NO_UART
	LD	A,(CFG_UNIT)
	CP	E
	JR	C,CSG_OK
CSG_NO_UART:
	LD	DE,STR_ERR_NO_UART
	CALL	SHOW_MSG_MODAL
	SCF
	RET
CSG_OK:
	OR	A
	RET

EXEC_UART_OK:
	; Guard 3: Drain up to 256 stale RX bytes from UART FIFO
	CALL	SERIAL_DRAIN_RX

	; Establish CP/NET session: LOGIN (FNC 64) + SELECT_DISK 0 (FNC 14)
	CALL	CPNET_DO_LOGIN
	JR	NC,EXEC_LOGGED_IN
	LD	DE,STR_ERR_CONNECT
	CALL	SHOW_MSG_MODAL
	XOR	A
	OR	A
	RET

EXEC_LOGGED_IN:
	XOR	A
	LD	(SEL_IDX),A
	LD	(SCROLL_TOP),A
	LD	(DOC_CHANGED),A
	CALL	CPNET_PROBE_EXT
	CALL	CPNET_REFRESH_DIR

BROWSER_LOOP:
	CALL	RENDER_BROWSER
BROWSER_KEY_LOOP:
	CALL	HOST_GET_KEY

	; Handle ESC or ANSI arrow sequence
	CP	1BH
	JR	Z,BL_HANDLE_ESC
	CP	0BH			; Ctrl+K: Help keybindings modal
	JP	Z,DO_CPNET_HELP
	CP	0DH			; Enter: Open file or enter subdir
	JP	Z,DO_OPEN_SELECTED
	CP	08H			; Backspace: parent directory '..'
	JR	Z,BL_PARENT_DIR
	CP	7FH			; DEL/BS: parent directory '..'
	JR	Z,BL_PARENT_DIR
	CP	's'
	JP	Z,DO_SAVE_ACTIVE
	CP	'S'
	JP	Z,DO_SAVE_ACTIVE
	CP	'd'
	JP	Z,DO_DELETE_SELECTED
	CP	'D'
	JP	Z,DO_DELETE_SELECTED
	CP	'r'
	JP	Z,DO_RENAME_SELECTED
	CP	'R'
	JP	Z,DO_RENAME_SELECTED
	CP	'l'
	JR	Z,BL_REFRESH
	CP	'L'
	JR	Z,BL_REFRESH
	CP	'k'
	JR	Z,BL_MOVE_UP
	CP	'j'
	JR	Z,BL_MOVE_DOWN
	JR	BROWSER_KEY_LOOP

BL_REFRESH:
	CALL	CPNET_REFRESH_DIR
	JR	BROWSER_LOOP

BL_PARENT_DIR:
	LD	A,(HAS_SUBDIR_EXT)
	OR	A
	JR	Z,BROWSER_KEY_LOOP
	LD	HL,STR_DOTDOT
	CALL	CPNET_DO_CHDIR
	CALL	CPNET_REFRESH_DIR
	JR	BROWSER_LOOP

BL_HANDLE_ESC:
	; Check if ESC is start of VT100 arrow/CSI/SS3 sequence
	CALL	WAIT_ESC_SEQ
	JR	C,BL_EXIT		; Standalone ESC -> exit browser
	CP	'['
	JR	Z,BL_CSI
	CP	'O'
	JR	Z,BL_SS3
	JR	BROWSER_KEY_LOOP	; Ignore unknown 2-byte ESC seq
BL_SS3:
	CALL	WAIT_ESC_SEQ		; Consume single SS3 final byte
	JR	BROWSER_KEY_LOOP
BL_CSI:
	CALL	WAIT_ESC_SEQ
	JP	C,BROWSER_KEY_LOOP
	CP	'A'
	JR	Z,BL_MOVE_UP
	CP	'B'
	JR	Z,BL_MOVE_DOWN
BL_CSI_DRAIN:
	CP	40H			; VT100 CSI final byte: 40H..7EH
	JR	C,BL_CSI_NEXT
	CP	7FH
	JP	C,BROWSER_KEY_LOOP
BL_CSI_NEXT:
	CALL	WAIT_ESC_SEQ
	JP	C,BROWSER_KEY_LOOP
	JR	BL_CSI_DRAIN

BL_MOVE_UP:
	LD	A,(SEL_IDX)
	OR	A
	JP	Z,BROWSER_KEY_LOOP
	LD	E,A			; E = old SEL_IDX
	LD	A,(SCROLL_TOP)
	LD	D,A			; D = old SCROLL_TOP
	LD	A,E
	DEC	A
	LD	(SEL_IDX),A
	PUSH	DE
	CALL	ADJUST_SCROLL
	POP	DE
	CALL	REFRESH_SELECTION
	JP	BROWSER_KEY_LOOP

BL_MOVE_DOWN:
	LD	A,(DIR_COUNT)
	OR	A
	JP	Z,BROWSER_KEY_LOOP
	DEC	A
	LD	B,A
	LD	A,(SEL_IDX)
	CP	B
	JP	NC,BROWSER_KEY_LOOP
	LD	E,A			; E = old SEL_IDX
	LD	A,(SCROLL_TOP)
	LD	D,A			; D = old SCROLL_TOP
	LD	A,E
	INC	A
	LD	(SEL_IDX),A
	PUSH	DE
	CALL	ADJUST_SCROLL
	POP	DE
	CALL	REFRESH_SELECTION
	JP	BROWSER_KEY_LOOP

BL_EXIT:
	CALL	CPNET_DO_LOGOFF
	XOR	A
	LD	(VFS_SESS_OK),A
	CALL	HOST_SHOW_CURSOR
	LD	A,(DOC_CHANGED)
	OR	A			; CY = 0
	RET

EXEC_ABI_ERR:
	LD	A,0FFH
	SCF
	RET

;------------------------------------------------------------------------------
; WAIT_ESC_SEQ: Poll briefly (~50ms on 7.37 MHz Far RAM) for follow-up byte
; Output: CY=0, A=byte if received; CY=1 if standalone ESC
;------------------------------------------------------------------------------
WAIT_ESC_SEQ:
	LD	BC,600
WES_LOOP:
	CALL	HOST_CHECK_KEY
	JR	NZ,WES_GOT
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,WES_LOOP
	SCF
	RET
WES_GOT:
	CALL	HOST_GET_KEY
	OR	A
	RET

;------------------------------------------------------------------------------
; WAIT_KEY_HYGIENIC: Read any key and drain trailing ESC/CSI/SS3 bytes
;------------------------------------------------------------------------------
WAIT_KEY_HYGIENIC:
	CALL	HOST_GET_KEY
	CP	1BH
	RET	NZ
	CALL	CHECK_STANDALONE_ESC
	RET

;------------------------------------------------------------------------------
; CHECK_STANDALONE_ESC: Distinguish standalone ESC from VT100 escape sequence
; Output: CY=1 if standalone ESC; CY=0 if escape sequence was drained
;------------------------------------------------------------------------------
CHECK_STANDALONE_ESC:
	CALL	WAIT_ESC_SEQ
	RET	C			; Timeout -> standalone ESC (CY=1)
	CP	'['
	JR	Z,CSE_CSI
	CP	'O'
	JR	Z,CSE_SS3
	OR	A			; 2-byte ESC sequence consumed
	RET
CSE_SS3:
	CALL	WAIT_ESC_SEQ		; Consume single SS3 final byte
	OR	A
	RET
CSE_CSI:
	CALL	WAIT_ESC_SEQ
	JR	C,CSE_DONE
	CP	40H			; VT100 CSI final byte is 40H..7EH
	JR	C,CSE_CSI
	CP	7FH
	JR	NC,CSE_CSI
CSE_DONE:
	OR	A			; CY=0 -> ignore arrow/function key
	RET

;------------------------------------------------------------------------------
; ADJUST_SCROLL: Keep SEL_IDX within [SCROLL_TOP .. SCROLL_TOP + VIS_ROWS - 1]
;------------------------------------------------------------------------------
ADJUST_SCROLL:
	LD	A,(SEL_IDX)
	LD	B,A
	LD	A,(SCROLL_TOP)
	CP	B
	JR	C,AS_CHK_BOT
	JR	Z,AS_CHK_BOT
	LD	A,B
	LD	(SCROLL_TOP),A
	RET
AS_CHK_BOT:
	ADD	A,VIS_ROWS - 1
	CP	B
	RET	NC
	LD	A,B
	SUB	VIS_ROWS - 1
	LD	(SCROLL_TOP),A
	RET

;------------------------------------------------------------------------------
; Action 1: About Modal (ENTRY + 3)
;------------------------------------------------------------------------------
DO_CPNET_ABOUT:
	CALL	INIT_HOST_API
	JR	C,EXEC_ABI_ERR
	CALL	HOST_HIDE_CURSOR
	CALL	CALC_MODAL_POS
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_ABT_TITLE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_ABT_L1
	CALL	MODAL_LINE
	LD	DE,STR_ABT_L2
	CALL	MODAL_LINE
	LD	DE,STR_ABT_L3
	CALL	MODAL_LINE
	LD	DE,STR_BOX_KEY
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	CALL	WAIT_KEY_HYGIENIC
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET

;------------------------------------------------------------------------------
; Action 2: Config Modal (ENTRY + 6)
;------------------------------------------------------------------------------
DO_CPNET_CONFIG:
	CALL	INIT_HOST_API
	JP	C,EXEC_ABI_ERR
CFG_LOOP:
	CALL	HOST_HIDE_CURSOR
	CALL	CALC_MODAL_POS
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_CFG_TITLE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	CALL	FORMAT_CFG_UNIT
	LD	DE,LINE_BUF
	CALL	MODAL_LINE
	CALL	FORMAT_CFG_SRV
	LD	DE,LINE_BUF
	CALL	MODAL_LINE
	CALL	FORMAT_CFG_TMO
	LD	DE,LINE_BUF
	CALL	MODAL_LINE
	LD	DE,STR_CFG_KEYS
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE

	CALL	HOST_GET_KEY
	CP	1BH
	JR	Z,CFG_CHK_ESC
	CP	0DH
	JR	Z,CFG_DONE
	CP	'u'
	JR	Z,CFG_INC_UNIT
	CP	'U'
	JR	Z,CFG_INC_UNIT
	CP	's'
	JR	Z,CFG_INC_SRV
	CP	'S'
	JR	Z,CFG_INC_SRV
	CP	't'
	JR	Z,CFG_INC_TMO
	CP	'T'
	JR	Z,CFG_INC_TMO
	JR	CFG_LOOP

CFG_CHK_ESC:
	CALL	CHECK_STANDALONE_ESC
	JR	C,CFG_DONE
	JR	CFG_LOOP

CFG_INC_UNIT:
	; Cycle HBIOS Char Unit 1..7 (Unit 0 console excluded)
	LD	A,(CFG_UNIT)
	INC	A
	CP	8
	JR	C,CFG_SET_U
	LD	A,1
CFG_SET_U:
	LD	(CFG_UNIT),A
	JR	CFG_LOOP

CFG_INC_SRV:
	LD	A,(CFG_SERVER_ID)
	INC	A
	AND	0FH			; Cycle Server ID 00h..0Fh
	LD	(CFG_SERVER_ID),A
	JP	CFG_LOOP

CFG_INC_TMO:
	LD	A,(CFG_TIMEOUT_S)
	INC	A
	CP	6
	JR	C,CFG_SET_T
	LD	A,1
CFG_SET_T:
	LD	(CFG_TIMEOUT_S),A
	JP	CFG_LOOP

CFG_DONE:
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET

;------------------------------------------------------------------------------
; File Operations: Open Selected File into SE.COM Active Buffer
;------------------------------------------------------------------------------
DO_OPEN_SELECTED:
	LD	A,(DIR_COUNT)
	OR	A
	JP	Z,BROWSER_LOOP

	; Check if selected entry is a <DIR> (byte 11 == DIR_TAG_MARKER)
	LD	A,(SEL_IDX)
	CALL	GET_DIR_ENTRY_PTR
	PUSH	HL
	LD	BC,11
	ADD	HL,BC
	LD	A,(HL)
	POP	HL
	CP	DIR_TAG_MARKER
	JR	NZ,DOS_IS_FILE

	; Format directory name from entry (HL) into INPUT_BUF and CHDIR
	LD	DE,INPUT_BUF
	LD	A,(HL)
	CP	'.'
	JR	NZ,DOS_DIR_FMT
	LD	HL,STR_DOTDOT
	CALL	CPNET_DO_CHDIR
	CALL	CPNET_REFRESH_DIR
	JP	BROWSER_LOOP
DOS_DIR_FMT:
	CALL	FMT_ENTRY11_TO_Z
	LD	HL,INPUT_BUF
	CALL	CPNET_DO_CHDIR
	CALL	CPNET_REFRESH_DIR
	JP	BROWSER_LOOP

DOS_IS_FILE:
	; Build 36-byte FCB for selected entry
	CALL	BUILD_SEL_FCB
	CALL	CPNET_OPEN_FCB
	JR	NC,DOS_OPEN_OK
	LD	DE,STR_ERR_OPEN
	CALL	SHOW_MSG_MODAL
	JP	BROWSER_LOOP

DOS_OPEN_OK:
	; Clear SE.COM document buffer and stream lines via COMMIT_LINE
	CALL	HOST_CLEAR_DOC
	LD	HL,0
	LD	(CUR_LINE_NUM),HL
	LD	(CUR_LINE_LEN),HL
	LD	A,3			; ABI code 0x03 = Document loaded
	LD	(DOC_CHANGED),A

DOS_REC_LOOP:
	CALL	CPNET_READ_SEQ_FCB
	JR	C,DOS_READ_DONE		; EOF or error -> flush final line

	; Stream 128 bytes from PKT_BUF + 37 into active line buffer
	LD	HL,PKT_BUF + 37
	LD	B,128
DOS_BYTE_LOOP:
	LD	A,(HL)
	INC	HL
	CP	1AH			; CP/M EOF sentinel
	JR	Z,DOS_READ_DONE
	CP	0DH			; Ignore CR (commit on LF)
	JR	Z,DOS_NEXT_BYTE
	CP	0AH			; LF -> commit line
	JR	Z,DOS_COMMIT_NL

	; Append printable/tab char to Common RAM active line buffer
	PUSH	HL
	PUSH	BC
	LD	C,A
	LD	HL,(CUR_LINE_LEN)
	LD	A,H
	CP	03H			; Cap line length at 768 bytes
	JR	NC,DOS_SKIP_CHAR
	LD	DE,(HOST_LINE_PTR)
	ADD	HL,DE
	LD	(HL),C
	LD	HL,(CUR_LINE_LEN)
	INC	HL
	LD	(CUR_LINE_LEN),HL
DOS_SKIP_CHAR:
	POP	BC
	POP	HL
	JR	DOS_NEXT_BYTE

DOS_COMMIT_NL:
	PUSH	HL
	PUSH	BC
	CALL	COMMIT_ACCUM_LINE
	POP	BC
	POP	HL
	JR	C,DOS_OOM		; Out of Far RAM memory

DOS_NEXT_BYTE:
	DJNZ	DOS_BYTE_LOOP
	JR	DOS_REC_LOOP

DOS_READ_DONE:
	; Commit any trailing line without final LF
	LD	HL,(CUR_LINE_LEN)
	LD	A,H
	OR	L
	JR	Z,DOS_FINISH
	CALL	COMMIT_ACCUM_LINE
	JR	DOS_FINISH

DOS_OOM:
	LD	DE,STR_ERR_OOM
	CALL	SHOW_MSG_MODAL

DOS_FINISH:
	; Ensure at least 1 line exists if file was empty
	LD	HL,(CUR_LINE_NUM)
	LD	A,H
	OR	L
	JR	NZ,DOS_EXIT_TO_ED
	CALL	COMMIT_ACCUM_LINE
DOS_EXIT_TO_ED:
	CALL	STAMP_CPNET_DMA_FROM_FCB
	JP	BL_EXIT

;------------------------------------------------------------------------------
; STAMP_CPNET_DMA_FROM_FCB: Write "CPNET:<NAME>[.<EXT>]\0" into FAR_BDOS_DMA
;------------------------------------------------------------------------------
STAMP_CPNET_DMA_FROM_FCB:
	LD	IX,(HOST_API_PTR)
	LD	E,(IX+94)
	LD	D,(IX+95)		; DE = FAR_BDOS_DMA in Common RAM
	LD	HL,STR_CPNET_TAG
	LD	BC,6
	LDIR				; Copy "CPNET:"
	; Copy up to 8 name chars (trimming trailing spaces)
	LD	HL,WORK_FCB + 1
	LD	B,8
SCD_NAME:
	LD	A,(HL)
	CP	' '
	JR	Z,SCD_CHK_EXT
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	SCD_NAME
SCD_CHK_EXT:
	LD	HL,WORK_FCB + 9
	LD	A,(HL)
	CP	' '
	JR	Z,SCD_TERM
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	B,3
SCD_EXT:
	LD	A,(HL)
	CP	' '
	JR	Z,SCD_TERM
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	SCD_EXT
SCD_TERM:
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; COMMIT_ACCUM_LINE: Commit CUR_LINE_LEN bytes at HOST_LINE_PTR to CUR_LINE_NUM
; Output: CY=1 on OOM
;------------------------------------------------------------------------------
COMMIT_ACCUM_LINE:
	LD	HL,(CUR_LINE_NUM)
	LD	DE,(HOST_LINE_PTR)
	LD	BC,(CUR_LINE_LEN)
	CALL	HOST_COMMIT_LINE
	RET	C
	LD	HL,(CUR_LINE_NUM)
	INC	HL
	LD	(CUR_LINE_NUM),HL
	LD	HL,0
	LD	(CUR_LINE_LEN),HL
	OR	A
	RET

;------------------------------------------------------------------------------
; File Operations: Save Active SE.COM Document to CPNET: Host
;------------------------------------------------------------------------------
DO_SAVE_ACTIVE:
	LD	DE,STR_PROMPT_SAVE
	CALL	PROMPT_FILENAME
	JP	C,BROWSER_LOOP		; Cancelled

	; Convert INPUT_BUF -> WORK_FCB
	LD	HL,INPUT_BUF
	LD	DE,WORK_FCB
	CALL	PARSE_83_TO_FCB
	JR	NC,DSA_NAME_OK
	LD	DE,STR_ERR_BADNAME
	CALL	SHOW_MSG_MODAL
	JP	BROWSER_LOOP

DSA_NAME_OK:
	CALL	CPNET_SAVE_WORK_FCB
	JR	C,DSA_WR_ERR
	LD	DE,STR_OK_SAVED
	CALL	SHOW_MSG_MODAL
	CALL	CPNET_REFRESH_DIR
	JP	BROWSER_LOOP

DSA_WR_ERR:
	LD	DE,STR_ERR_SAVE
	CALL	SHOW_MSG_MODAL
	JP	BROWSER_LOOP

;------------------------------------------------------------------------------
; DO_CPNET_DIRECT_SAVE: Action 3 (+9) - Direct Ctrl+S Save-Back to CPNET:
; Input: FAR_BDOS_DMA (IX+94) = null-terminated 8.3 filename.
; Output: A=0, CY=0 on success; A=0FFH, CY=1 on error.
;------------------------------------------------------------------------------
DO_CPNET_DIRECT_SAVE:
	CALL	INIT_HOST_API
	JR	C,DCDS_ERR
	CALL	CPNET_SAFETY_GUARDS
	JR	C,DCDS_ERR

	; Copy filename from FAR_BDOS_DMA into INPUT_BUF
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+94)
	LD	H,(IX+95)
	LD	DE,INPUT_BUF
	LD	B,12
DCDS_CPY_NAME:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	JR	Z,DCDS_NAME_END
	INC	HL
	INC	DE
	DJNZ	DCDS_CPY_NAME
	XOR	A
	LD	(DE),A
DCDS_NAME_END:
	LD	HL,INPUT_BUF
	LD	DE,WORK_FCB
	CALL	PARSE_83_TO_FCB
	JR	C,DCDS_ERR

	CALL	SERIAL_DRAIN_RX
	CALL	CPNET_DO_LOGIN
	JR	C,DCDS_CONN_ERR

	CALL	CPNET_SAVE_WORK_FCB
	JR	C,DCDS_SAVE_ERR
	CALL	CPNET_DO_LOGOFF
	XOR	A			; A = 0, CY = 0 (Clean save)
	RET

DCDS_CONN_ERR:
	LD	DE,STR_ERR_CONNECT
	CALL	SHOW_MSG_MODAL
	JR	DCDS_ERR
DCDS_SAVE_ERR:
	CALL	CPNET_DO_LOGOFF
	LD	DE,STR_ERR_SAVE
	CALL	SHOW_MSG_MODAL
DCDS_ERR:
	LD	A,0FFH
	SCF
	RET

;------------------------------------------------------------------------------
; DO_CPNET_VFS_EXEC: Action 4 (+12) - Headless VFS Provider API for FILEMGR
; Input: DE = VFS_REQ_PKT (16B in Common RAM), IY = PLUGIN_HOST_API.
; Output: A = status, VFS_REQ_PKT+2 = status, CY = 0 OK / 1 error.
;------------------------------------------------------------------------------
DO_CPNET_VFS_EXEC:
	LD	(VFS_PKT_PTR),DE
	CALL	INIT_HOST_API
	JR	C,DCVE_ERR_FF

	LD	IX,(VFS_PKT_PTR)
	LD	A,(IX+0)		; VFS_REQ_CMD
	CP	8			; VFS_CMD_GET_DEF_UNIT
	JR	Z,DCVE_GET_UNIT
	CP	1			; VFS_CMD_LIST_DIR
	JP	Z,DCVE_LIST_DIR
	CP	5			; VFS_CMD_OPEN_FILE
	JP	Z,DCVE_OPEN_FILE
	CP	6			; VFS_CMD_READ_CHUNK
	JP	Z,DCVE_READ_CHUNK
	CP	7			; VFS_CMD_CLOSE_FILE
	JP	Z,DCVE_CLOSE_FILE
	CP	9			; VFS_CMD_CREATE_FILE
	JP	Z,DCVE_CREATE_FILE
	CP	10			; VFS_CMD_WRITE_CHUNK
	JP	Z,DCVE_WRITE_CHUNK
	CP	11			; VFS_CMD_DELETE_FILE
	JP	Z,DCVE_DELETE_FILE
	CP	12			; VFS_CMD_RENAME_FILE
	JP	Z,DCVE_RENAME_FILE

DCVE_ERR_FF:
	LD	IX,(VFS_PKT_PTR)
	LD	(IX+2),0FFH
	LD	A,0FFH
	SCF
	RET

DCVE_OK:
	LD	IX,(VFS_PKT_PTR)
	LD	(IX+2),0
	XOR	A			; A = 0, CY = 0
	RET

; --- Headless Safety Guards (no UI modal) ---
CPNET_GUARDS_HEADLESS:
	LD	C,12
	LD	DE,0
	CALL	HOST_BDOS
	BIT	1,H
	JR	NZ,CGH_FAIL
	LD	A,(CFG_UNIT)
	OR	A
	JR	Z,CGH_FAIL
	LD	B,BF_SYSGET
	LD	C,SYSGET_CIOCNT
	CALL	CALL_HBIOS
	OR	A
	JR	NZ,CGH_FAIL
	LD	A,(CFG_UNIT)
	CP	E
	JR	NC,CGH_FAIL
	OR	A			; CY = 0
	RET
CGH_FAIL:
	SCF
	RET

; --- Ensure CP/NET session logged in ---
VFS_ENSURE_SESSION:
	LD	A,(VFS_SESS_OK)
	OR	A
	RET	NZ			; Already logged in (CY = 0)
	CALL	CPNET_GUARDS_HEADLESS
	RET	C
	CALL	SERIAL_DRAIN_RX
	CALL	CPNET_DO_LOGIN
	RET	C
	CALL	CPNET_PROBE_EXT
	LD	A,1
	LD	(VFS_SESS_OK),A
	OR	A
	RET

; --- VFS_CMD_GET_DEF_UNIT (8) ---
DCVE_GET_UNIT:
	CALL	CPNET_GUARDS_HEADLESS
	JR	C,DCVE_ERR_FF
	LD	IX,(VFS_PKT_PTR)
	LD	A,(CFG_UNIT)
	LD	(IX+1),A
	JR	DCVE_OK

; --- VFS_CMD_LIST_DIR (1) ---
DCVE_LIST_DIR:
	CALL	VFS_ENSURE_SESSION
	JR	C,DCVE_ERR_FF
	LD	A,(HAS_SUBDIR_EXT)
	OR	A
	JR	Z,DCVE_LD_SCAN
	; Sync remote CWD to VFS_REQ_PATH ("/" or "/SUB[/SUB2]")
	LD	HL,STR_SLASH
	CALL	CPNET_DO_CHDIR
	LD	IX,(VFS_PKT_PTR)
	LD	L,(IX+4)
	LD	H,(IX+5)		; HL = VFS_REQ_PATH
	CALL	VFS_CHDIR_PATH
DCVE_LD_SCAN:
	CALL	CPNET_REFRESH_DIR
	LD	IX,(VFS_PKT_PTR)
	LD	E,(IX+6)
	LD	D,(IX+7)		; DE = output buffer (13B records)
	LD	A,(DIR_COUNT)
	LD	C,A			; C = total entries
	LD	A,(IX+8)		; Low byte of max entries
	CP	C
	JR	NC,DCVE_LD_CNT
	LD	C,A
DCVE_LD_CNT:
	LD	(IX+10),C
	LD	(IX+11),0
	LD	A,C
	OR	A
	JP	Z,DCVE_OK
	LD	B,C			; B = remaining entries
	LD	C,0			; C = current index
DCVE_LD_LP:
	PUSH	BC
	PUSH	DE
	LD	A,C
	CALL	GET_DIR_ENTRY_PTR	; HL -> 12B entry (11B name + 1B tag)
	POP	DE
	; Copy 8-byte name
	LD	BC,8
	LDIR
	; Peek attr byte at HL+3 (original entry + 11)
	PUSH	HL
	INC	HL
	INC	HL
	INC	HL
	LD	A,(HL)
	POP	HL
	CP	DIR_TAG_MARKER
	LD	A,'.'
	JR	NZ,DCVE_LD_SEP
	LD	A,'/'
DCVE_LD_SEP:
	LD	(DE),A
	INC	DE
	; Copy 3-byte ext + null terminator
	LD	BC,3
	LDIR
	XOR	A
	LD	(DE),A
	INC	DE
	POP	BC
	INC	C
	DJNZ	DCVE_LD_LP
	JP	DCVE_OK

; Walk '/'-delimited segments in HL and invoke CPNET_DO_CHDIR for each
VFS_CHDIR_PATH:
VCP_SKIP:
	LD	A,(HL)
	OR	A
	RET	Z
	CP	'/'
	JR	NZ,VCP_SEG
	INC	HL
	JR	VCP_SKIP
VCP_SEG:
	LD	DE,INPUT_BUF
	LD	B,12
VCP_CPY:
	LD	A,(HL)
	OR	A
	JR	Z,VCP_END
	CP	'/'
	JR	Z,VCP_END
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	VCP_CPY
VCP_END:
	XOR	A
	LD	(DE),A
	PUSH	HL
	LD	HL,INPUT_BUF
	CALL	CPNET_DO_CHDIR
	POP	HL
	JR	VCP_SKIP

; Copy basename after last '/' from VFS_REQ_PATH into WORK_FCB
VFS_PARSE_PATH_FCB:
	LD	IX,(VFS_PKT_PTR)
	LD	L,(IX+4)
	LD	H,(IX+5)
VFS_PARSE_HL_FCB:
	; Find last '/' in HL
	LD	D,H
	LD	E,L			; DE = start of basename
VPF_SCAN:
	LD	A,(HL)
	OR	A
	JR	Z,VPF_FOUND
	INC	HL
	CP	'/'
	JR	NZ,VPF_SCAN
	LD	D,H
	LD	E,L
	JR	VPF_SCAN
VPF_FOUND:
	EX	DE,HL			; HL = basename
	LD	DE,WORK_FCB
	JP	PARSE_83_TO_FCB

; --- VFS_CMD_OPEN_FILE (5) ---
DCVE_OPEN_FILE:
	CALL	VFS_ENSURE_SESSION
	JP	C,DCVE_ERR_FF
	CALL	VFS_PARSE_PATH_FCB
	JP	C,DCVE_ERR_FF
	CALL	CPNET_OPEN_FCB
	JP	C,DCVE_ERR_FF
	XOR	A
	LD	(WORK_FCB + 32),A
	JP	DCVE_OK

; --- VFS_CMD_READ_CHUNK (6) ---
DCVE_READ_CHUNK:
	CALL	CPNET_READ_SEQ_FCB
	JR	NC,DCVE_RC_DATA
	LD	IX,(VFS_PKT_PTR)
	LD	(IX+10),0
	LD	(IX+11),0
	JP	DCVE_OK
DCVE_RC_DATA:
	LD	IX,(VFS_PKT_PTR)
	LD	E,(IX+6)
	LD	D,(IX+7)
	LD	HL,PKT_BUF + 37
	LD	BC,128
	LDIR
	LD	(IX+10),128
	LD	(IX+11),0
	JP	DCVE_OK

; --- VFS_CMD_CLOSE_FILE (7) ---
DCVE_CLOSE_FILE:
	CALL	CPNET_CLOSE_FCB
	JP	DCVE_OK

; --- VFS_CMD_CREATE_FILE (9) ---
DCVE_CREATE_FILE:
	CALL	VFS_ENSURE_SESSION
	JP	C,DCVE_ERR_FF
	CALL	VFS_PARSE_PATH_FCB
	JP	C,DCVE_ERR_FF
	CALL	CPNET_DELETE_FCB
	CALL	CPNET_MAKE_FCB
	JP	C,DCVE_ERR_FF
	XOR	A
	LD	(WORK_FCB + 32),A
	JP	DCVE_OK

; --- VFS_CMD_WRITE_CHUNK (10) ---
DCVE_WRITE_CHUNK:
	; Fill REC_BUF with 0x1A, then copy up to 128B from VFS_REQ_BUFFER
	LD	HL,REC_BUF
	LD	B,128
	LD	A,1AH
DCVE_WC_PAD:
	LD	(HL),A
	INC	HL
	DJNZ	DCVE_WC_PAD
	LD	IX,(VFS_PKT_PTR)
	LD	C,(IX+8)
	LD	B,(IX+9)		; BC = BUFSIZE
	LD	A,B
	OR	C
	JR	Z,DCVE_WC_SEND
	LD	A,B
	OR	A
	JR	NZ,DCVE_WC_CAP
	LD	A,C
	CP	128
	JR	C,DCVE_WC_CPY
DCVE_WC_CAP:
	LD	BC,128
DCVE_WC_CPY:
	LD	L,(IX+6)
	LD	H,(IX+7)
	LD	DE,REC_BUF
	LDIR
DCVE_WC_SEND:
	CALL	CPNET_WRITE_SEQ_FCB
	JP	C,DCVE_ERR_FF
	LD	IX,(VFS_PKT_PTR)
	LD	(IX+10),128
	LD	(IX+11),0
	JP	DCVE_OK

; --- VFS_CMD_DELETE_FILE (11) ---
DCVE_DELETE_FILE:
	CALL	VFS_ENSURE_SESSION
	JP	C,DCVE_ERR_FF
	CALL	VFS_PARSE_PATH_FCB
	JP	C,DCVE_ERR_FF
	CALL	CPNET_DELETE_FCB
	JP	C,DCVE_ERR_FF
	LD	A,(PKT_BUF)
	CP	0FFH
	JP	Z,DCVE_ERR_FF
	JP	DCVE_OK

; --- VFS_CMD_RENAME_FILE (12) ---
DCVE_RENAME_FILE:
	CALL	VFS_ENSURE_SESSION
	JP	C,DCVE_ERR_FF
	CALL	VFS_PARSE_PATH_FCB
	JP	C,DCVE_ERR_FF
	LD	IX,(VFS_PKT_PTR)
	LD	L,(IX+6)
	LD	H,(IX+7)		; HL = new name
	LD	DE,WORK_FCB + 16
	CALL	PARSE_83_TO_FCB16
	JP	C,DCVE_ERR_FF
	CALL	CPNET_RENAME_FCB
	JP	C,DCVE_ERR_FF
	LD	A,(PKT_BUF)
	CP	0FFH
	JP	Z,DCVE_ERR_FF
	JP	DCVE_OK

;------------------------------------------------------------------------------
; CPNET_SAVE_WORK_FCB: Stream active SE.COM document into WORK_FCB on CPNET:
; Output: CY=0 on success, CY=1 on error.
;------------------------------------------------------------------------------
CPNET_SAVE_WORK_FCB:
	; Delete existing file (ignore FFH), then Make new file
	CALL	CPNET_DELETE_FCB
	CALL	CPNET_MAKE_FCB
	RET	C

	XOR	A
	LD	(REC_POS),A
	LD	HL,0
	LD	(CUR_LINE_NUM),HL

	; Read DOC_TOTAL_LINES from host pointer
	LD	HL,(HOST_TOTAL_PTR)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(SAVE_TOTAL),DE

CSW_LINE_LOOP:
	LD	HL,(CUR_LINE_NUM)
	LD	DE,(SAVE_TOTAL)
	OR	A
	SBC	HL,DE
	JR	NC,CSW_LINES_DONE

	; Checkout line CUR_LINE_NUM to HOST_LINE_PTR (Common RAM)
	LD	HL,(CUR_LINE_NUM)
	LD	DE,(HOST_LINE_PTR)
	CALL	HOST_CHECKOUT_LINE
	JR	C,CSW_LINES_DONE

	; Stream BC bytes from HOST_LINE_PTR into 128B REC_BUF
	LD	HL,(HOST_LINE_PTR)
CSW_CH_LOOP:
	LD	A,B
	OR	C
	JR	Z,CSW_EMIT_CRLF
	LD	A,(HL)
	INC	HL
	PUSH	HL
	PUSH	BC
	CALL	SAVE_PUT_BYTE
	POP	BC
	POP	HL
	RET	C
	DEC	BC
	JR	CSW_CH_LOOP

CSW_EMIT_CRLF:
	LD	A,0DH
	CALL	SAVE_PUT_BYTE
	RET	C
	LD	A,0AH
	CALL	SAVE_PUT_BYTE
	RET	C

	LD	HL,(CUR_LINE_NUM)
	INC	HL
	LD	(CUR_LINE_NUM),HL
	JR	CSW_LINE_LOOP

CSW_LINES_DONE:
	; Pad remaining bytes of partial record with 1AH and flush
	LD	A,(REC_POS)
	OR	A
	JR	Z,CSW_CLOSE
CSW_PAD_LOOP:
	LD	A,1AH
	CALL	SAVE_PUT_BYTE
	RET	C
	LD	A,(REC_POS)
	OR	A
	JR	NZ,CSW_PAD_LOOP

CSW_CLOSE:
	CALL	CPNET_CLOSE_FCB
	OR	A
	RET

;------------------------------------------------------------------------------
; SAVE_PUT_BYTE: Append byte A to REC_BUF; flush via FNC 21 when 128B full
; Output: CY=0 OK, CY=1 write error
;------------------------------------------------------------------------------
SAVE_PUT_BYTE:
	LD	C,A
	LD	A,(REC_POS)
	LD	E,A
	LD	D,0
	LD	HL,REC_BUF
	ADD	HL,DE
	LD	(HL),C
	INC	A
	CP	128
	JR	C,SPB_STORE
	XOR	A
	LD	(REC_POS),A
	JP	CPNET_WRITE_SEQ_FCB
SPB_STORE:
	LD	(REC_POS),A
	OR	A			; CY = 0
	RET

;------------------------------------------------------------------------------
; File Operations: Delete Selected Host File
;------------------------------------------------------------------------------
DO_DELETE_SELECTED:
	LD	A,(DIR_COUNT)
	OR	A
	JP	Z,BROWSER_LOOP
	CALL	IS_SEL_DIR
	JP	Z,BROWSER_LOOP
	LD	DE,STR_CONF_DEL
	CALL	SHOW_CONFIRM_MODAL
	JP	C,BROWSER_LOOP
	CALL	BUILD_SEL_FCB
	CALL	CPNET_DELETE_FCB
	CALL	CPNET_REFRESH_DIR
	JP	BROWSER_LOOP

;------------------------------------------------------------------------------
; File Operations: Rename Selected Host File
;------------------------------------------------------------------------------
DO_RENAME_SELECTED:
	LD	A,(DIR_COUNT)
	OR	A
	JP	Z,BROWSER_LOOP
	CALL	IS_SEL_DIR
	JP	Z,BROWSER_LOOP
	LD	DE,STR_PROMPT_REN
	CALL	PROMPT_FILENAME
	JP	C,BROWSER_LOOP

	CALL	BUILD_SEL_FCB
	; Parse new 8.3 name into WORK_FCB + 16 (16-byte rename slot)
	LD	HL,INPUT_BUF
	LD	DE,WORK_FCB + 16
	CALL	PARSE_83_TO_FCB16
	JR	NC,DRS_OK
	LD	DE,STR_ERR_BADNAME
	CALL	SHOW_MSG_MODAL
	JP	BROWSER_LOOP
DRS_OK:
	CALL	CPNET_RENAME_FCB
	CALL	CPNET_REFRESH_DIR
	JP	BROWSER_LOOP

;==============================================================================
; CP/NET 1.2 BDOS Client Operations
;==============================================================================

;------------------------------------------------------------------------------
; CPNET_DO_LOGIN: Send FNC 64 (LOGIN) + FNC 14 (SELECT_DISK 0)
; Output: CY=0 success, CY=1 error
;------------------------------------------------------------------------------
CPNET_DO_LOGIN:
	LD	HL,STR_PASSWORD
	LD	DE,PKT_BUF
	LD	BC,8
	LDIR
	LD	A,FNC_LOGIN
	LD	B,8
	CALL	CPNET_RPC
	RET	C
	LD	A,(PKT_BUF)
	OR	A
	SCF
	RET	NZ

	XOR	A
	LD	(PKT_BUF),A		; Disk 0 (A:)
	LD	A,FNC_SELDSK
	LD	B,1
	CALL	CPNET_RPC
	RET

;------------------------------------------------------------------------------
; CPNET_DO_LOGOFF: Send FNC 65 (LOGOFF)
;------------------------------------------------------------------------------
CPNET_DO_LOGOFF:
	XOR	A
	LD	(PKT_BUF),A
	LD	A,FNC_LOGOFF
	LD	B,1
	CALL	CPNET_RPC
	RET

;------------------------------------------------------------------------------
; IS_SEL_DIR: Returns Z=1 if DIR_ENTRIES[SEL_IDX] is a <DIR> entry
;------------------------------------------------------------------------------
IS_SEL_DIR:
	LD	A,(SEL_IDX)
	CALL	GET_DIR_ENTRY_PTR
	LD	BC,11
	ADD	HL,BC
	LD	A,(HL)
	CP	DIR_TAG_MARKER
	RET

;------------------------------------------------------------------------------
; FMT_ENTRY11_TO_Z: Format 11-byte FCB entry (HL) into null-terminated (DE)
;------------------------------------------------------------------------------
FMT_ENTRY11_TO_Z:
	LD	B,8
FEZ_NAME:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,FEZ_NAME_NEXT
	LD	(DE),A
	INC	DE
FEZ_NAME_NEXT:
	DJNZ	FEZ_NAME
	LD	A,(HL)
	CP	' '
	JR	Z,FEZ_TERM
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	B,3
FEZ_EXT:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,FEZ_EXT_NEXT
	LD	(DE),A
	INC	DE
FEZ_EXT_NEXT:
	DJNZ	FEZ_EXT
FEZ_TERM:
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; Optional Subdirectory Extension (FNC 0x80..0x83)
;------------------------------------------------------------------------------
CPNET_PROBE_EXT:
	XOR	A
	LD	(HAS_SUBDIR_EXT),A
	LD	(PKT_BUF),A
	LD	A,FNC_EXT_PROBE
	LD	B,1
	CALL	CPNET_RPC
	RET	C
	LD	A,(PKT_BUF)
	OR	A
	RET	NZ			; Unsupported (third-party server)
	LD	A,1
	LD	(HAS_SUBDIR_EXT),A
	RET

CPNET_GETCWD:
	XOR	A
	LD	(PKT_BUF),A
	LD	A,FNC_EXT_GETCWD
	LD	B,1
	CALL	CPNET_RPC
	RET	C
	LD	A,(PKT_BUF)
	OR	A
	RET	NZ
	LD	HL,PKT_BUF + 1
	LD	DE,CUR_DIR_PATH
	LD	B,31
CGC_CPY:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	RET	Z
	INC	HL
	INC	DE
	DJNZ	CGC_CPY
	XOR	A
	LD	(DE),A
	RET

CPNET_DO_CHDIR:
	; Input: HL = null-terminated dir name
	LD	DE,PKT_BUF
	LD	B,0
CDC_CPY:
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	INC	B
	OR	A
	JR	NZ,CDC_CPY
	LD	A,FNC_EXT_CHDIR
	CALL	CPNET_RPC
	RET

;------------------------------------------------------------------------------
; CPNET_REFRESH_DIR: Populate DIR_ENTRIES (optional subdirs + FNC 17/18 files)
;------------------------------------------------------------------------------
CPNET_REFRESH_DIR:
	XOR	A
	LD	(DIR_COUNT),A
	LD	(SEL_IDX),A
	LD	(SCROLL_TOP),A

	; Optional FNC 0x82/0x83: query CWD and prepend '..' + subdirectories
	LD	A,(HAS_SUBDIR_EXT)
	OR	A
	JR	Z,CRD_FILES_ONLY
	CALL	CPNET_GETCWD
	JR	C,CRD_FILES_ONLY

	; If CUR_DIR_PATH[1] != 0 (not "/"), prepend synthetic ".." entry
	LD	A,(CUR_DIR_PATH + 1)
	OR	A
	JR	Z,CRD_LIST_SUBS
	XOR	A
	CALL	GET_DIR_ENTRY_PTR
	EX	DE,HL
	LD	HL,STR_DOTDOT_11
	LD	BC,11
	LDIR
	LD	A,DIR_TAG_MARKER
	LD	(DE),A
	LD	A,1
	LD	(DIR_COUNT),A

CRD_LIST_SUBS:
	XOR	A
	LD	(PKT_BUF),A		; start index = 0
	LD	A,FNC_EXT_LISTDIR
	LD	B,1
	CALL	CPNET_RPC
	JR	C,CRD_FILES_ONLY
	LD	A,(PKT_BUF)
	OR	A
	JR	NZ,CRD_FILES_ONLY
	LD	A,(PKT_BUF + 1)		; subdir count
	OR	A
	JR	Z,CRD_FILES_ONLY
	LD	B,A
	LD	HL,PKT_BUF + 2
CRD_SUB_LOOP:
	PUSH	BC
	PUSH	HL
	LD	A,(DIR_COUNT)
	CP	MAX_DIR_FILES
	JR	NC,CRD_SUB_DONE
	CALL	GET_DIR_ENTRY_PTR
	EX	DE,HL			; DE = dest entry
	POP	HL
	PUSH	HL
	LD	BC,11
	LDIR
	LD	A,DIR_TAG_MARKER
	LD	(DE),A
	LD	A,(DIR_COUNT)
	INC	A
	LD	(DIR_COUNT),A
	POP	HL
	LD	BC,11
	ADD	HL,BC
	POP	BC
	DJNZ	CRD_SUB_LOOP
	JR	CRD_FILES_ONLY
CRD_SUB_DONE:
	POP	HL
	POP	BC

CRD_FILES_ONLY:
	; Build FNC 17 payload: [disk=0, user=0, fcb(36) with '???????????']
	LD	HL,PKT_BUF
	LD	(HL),0			; disk 0
	INC	HL
	LD	(HL),0			; user 0
	INC	HL
	LD	(HL),0			; fcb[0] = 0
	INC	HL
	LD	B,11
CRD_WILD:
	LD	(HL),'?'
	INC	HL
	DJNZ	CRD_WILD
	LD	B,24
CRD_ZERO:
	LD	(HL),0
	INC	HL
	DJNZ	CRD_ZERO

	LD	A,FNC_SFIRST
	LD	B,38
	CALL	CPNET_RPC
	RET	C

CRD_LOOP:
	LD	A,(PKT_BUF)
	CP	0FFH
	RET	Z			; No more matches
	LD	A,(DIR_COUNT)
	CP	MAX_DIR_FILES
	RET	NC

	; Store 11-byte name + RC byte into DIR_ENTRIES[DIR_COUNT]
	CALL	GET_DIR_ENTRY_PTR
	EX	DE,HL			; DE = dest entry
	LD	HL,PKT_BUF + 2		; PKT_BUF[0]=rc, [1]=user, [2..12]=name
	LD	BC,11
	LDIR
	LD	A,(PKT_BUF + 16)	; dirent[15] = RC (record count)
	LD	(DE),A

	LD	A,(DIR_COUNT)
	INC	A
	LD	(DIR_COUNT),A

	; Request next match via FNC 18
	XOR	A
	LD	(PKT_BUF),A
	LD	A,FNC_SNEXT
	LD	B,1
	CALL	CPNET_RPC
	RET	C
	JR	CRD_LOOP

;------------------------------------------------------------------------------
; CPNET_OPEN_FCB / MAKE / CLOSE / DELETE / RENAME / READ_SEQ / WRITE_SEQ
;------------------------------------------------------------------------------
PREP_USER_FCB_PKT:
	XOR	A
	LD	(PKT_BUF),A		; User 0
	LD	HL,WORK_FCB
	LD	DE,PKT_BUF + 1
	LD	BC,36
	LDIR
	RET

COPY_PKT_TO_FCB:
	LD	HL,PKT_BUF + 1
	LD	DE,WORK_FCB
	LD	BC,36
	LDIR
	RET

CPNET_OPEN_FCB:
	CALL	PREP_USER_FCB_PKT
	LD	A,FNC_OPEN
	LD	B,37
	CALL	CPNET_RPC
	RET	C
	LD	A,(PKT_BUF)
	CP	0FFH
	SCF
	RET	Z
	CALL	COPY_PKT_TO_FCB
	OR	A
	RET

CPNET_MAKE_FCB:
	CALL	PREP_USER_FCB_PKT
	LD	A,FNC_MAKE
	LD	B,37
	CALL	CPNET_RPC
	RET	C
	LD	A,(PKT_BUF)
	CP	0FFH
	SCF
	RET	Z
	CALL	COPY_PKT_TO_FCB
	OR	A
	RET

CPNET_CLOSE_FCB:
	CALL	PREP_USER_FCB_PKT
	LD	A,FNC_CLOSE
	LD	B,37
	CALL	CPNET_RPC
	RET

CPNET_DELETE_FCB:
	CALL	PREP_USER_FCB_PKT
	LD	A,FNC_DELETE
	LD	B,37
	CALL	CPNET_RPC
	RET

CPNET_RENAME_FCB:
	CALL	PREP_USER_FCB_PKT
	LD	A,FNC_RENAME
	LD	B,37
	CALL	CPNET_RPC
	RET

CPNET_READ_SEQ_FCB:
	CALL	PREP_USER_FCB_PKT
	LD	A,FNC_READSEQ
	LD	B,37
	CALL	CPNET_RPC
	RET	C
	LD	A,(PKT_BUF)
	OR	A
	SCF
	RET	NZ			; EOF or error
	CALL	COPY_PKT_TO_FCB
	OR	A
	RET

CPNET_WRITE_SEQ_FCB:
	CALL	PREP_USER_FCB_PKT
	LD	HL,REC_BUF
	LD	DE,PKT_BUF + 37
	LD	BC,128
	LDIR
	LD	A,FNC_WRITESEQ
	LD	B,165
	CALL	CPNET_RPC
	RET	C
	LD	A,(PKT_BUF)
	OR	A
	SCF
	RET	NZ
	CALL	COPY_PKT_TO_FCB
	OR	A
	RET

;==============================================================================
; Clean-Room DRI CP/NET 1.2 Serial Framing Layer (HBIOS CIO via 0FFF0H)
;==============================================================================

;------------------------------------------------------------------------------
; CPNET_RPC: Send request (A=FNC, B=payload_len at PKT_BUF), receive response
; Output: CY=0 on success (response payload in PKT_BUF, len in RX_LEN)
;         CY=1 on timeout, NAK exhaustion, or ESC abort
;------------------------------------------------------------------------------
CPNET_RPC:
	LD	(RPC_FNC),A
	LD	A,B
	LD	(RPC_LEN),A
	CALL	SEND_CPN_PKT
	RET	C
	CALL	RECV_CPN_PKT
	RET

SEND_CPN_PKT:
	LD	A,4
	LD	(RETRY_CNT),A
SCP_TRY:
	; Step 1: Send ENQ, wait ACK
	LD	A,CPN_ENQ
	CALL	SER_WRITE_BYTE
	JP	C,SCP_ABORT		; TX blocked (CTS high / ESC)
	CALL	SER_WAIT_ACK
	JP	C,SCP_RETRY
	CP	CPN_ACK
	JP	NZ,SCP_RETRY

	; Step 2: Send SOH + FMT(00) + DID + SID + FNC + SIZ(len-1) + HCS
	LD	C,0			; C = running sum
	LD	A,CPN_SOH
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	XOR	A			; FMT = 00h (Request)
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	LD	A,(CFG_SERVER_ID)	; DID
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	LD	A,(CFG_CLIENT_ID)	; SID
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	LD	A,(RPC_FNC)		; FNC
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	LD	A,(RPC_LEN)
	DEC	A			; SIZ = len - 1
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	LD	A,C
	NEG				; HCS = -sum & 0xFF
	CALL	SER_WRITE_BYTE
	JP	C,SCP_ABORT

	CALL	SER_WAIT_ACK
	JP	C,SCP_RETRY
	CP	CPN_ACK
	JP	NZ,SCP_RETRY

	; Step 3: Send STX + payload + ETX + CKS + EOT
	LD	C,0
	LD	A,CPN_STX
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	LD	HL,PKT_BUF
	LD	A,(RPC_LEN)
	LD	B,A
SCP_BODY_LOOP:
	LD	A,(HL)
	INC	HL
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	DJNZ	SCP_BODY_LOOP
	LD	A,CPN_ETX
	CALL	SER_TX_SUM
	JP	C,SCP_ABORT
	LD	A,C
	NEG				; CKS = -sum & 0xFF
	CALL	SER_WRITE_BYTE
	JP	C,SCP_ABORT
	LD	A,CPN_EOT
	CALL	SER_WRITE_BYTE
	JP	C,SCP_ABORT

	CALL	SER_WAIT_ACK
	JP	C,SCP_RETRY
	CP	CPN_ACK
	JP	NZ,SCP_RETRY
	OR	A			; CY = 0 (Success)
	RET

;------------------------------------------------------------------------------
; SER_WAIT_ACK: Wait for ACK/NAK control byte, ignoring idle 0xFF line glitches
; Output: CY=0, A=byte (!= 0xFF); CY=1 on timeout or ESC abort
;------------------------------------------------------------------------------
SER_WAIT_ACK:
	CALL	SER_READ_BYTE
	RET	C
	CP	0FFH
	JR	Z,SER_WAIT_ACK
	OR	A
	RET

SCP_RETRY:
	LD	A,(RETRY_CNT)
	DEC	A
	LD	(RETRY_CNT),A
	JP	NZ,SCP_TRY
SCP_ABORT:
	SCF
	RET

;------------------------------------------------------------------------------
; RECV_CPN_PKT: Receive response packet into PKT_BUF
;------------------------------------------------------------------------------
RECV_CPN_PKT:
	LD	A,4
	LD	(RETRY_CNT),A
RCP_TRY:
	; Wait for ENQ
	CALL	SER_READ_BYTE
	JP	C,RCP_FAIL
	CP	CPN_ENQ
	JR	NZ,RCP_TRY
	LD	A,CPN_ACK
	CALL	SER_WRITE_BYTE

	; Read 7-byte header: SOH, FMT, DID, SID, FNC, SIZ, HCS
	LD	C,0
	CALL	SER_RX_SUM		; SOH
	JP	C,RCP_FAIL
	CP	CPN_SOH
	JR	NZ,RCP_NAK
	CALL	SER_RX_SUM		; FMT
	JP	C,RCP_FAIL
	CALL	SER_RX_SUM		; DID
	JP	C,RCP_FAIL
	CALL	SER_RX_SUM		; SID
	JP	C,RCP_FAIL
	CALL	SER_RX_SUM		; FNC
	JP	C,RCP_FAIL
	CALL	SER_RX_SUM		; SIZ
	JP	C,RCP_FAIL
	INC	A
	LD	(RX_LEN),A		; payload_len = SIZ + 1 (0 => 256)
	CALL	SER_RX_SUM		; HCS
	JP	C,RCP_FAIL
	LD	A,C
	OR	A
	JR	NZ,RCP_NAK
	LD	A,CPN_ACK
	CALL	SER_WRITE_BYTE

	; Read STX + payload + ETX + CKS + EOT
	LD	C,0
	CALL	SER_RX_SUM		; STX
	JR	C,RCP_FAIL
	CP	CPN_STX
	JR	NZ,RCP_NAK
	LD	HL,PKT_BUF
	LD	A,(RX_LEN)
	LD	B,A
RCP_DATA_LOOP:
	CALL	SER_RX_SUM
	JR	C,RCP_FAIL
	LD	(HL),A
	INC	HL
	DJNZ	RCP_DATA_LOOP
	CALL	SER_RX_SUM		; ETX
	JR	C,RCP_FAIL
	CP	CPN_ETX
	JR	NZ,RCP_NAK
	CALL	SER_RX_SUM		; CKS
	JR	C,RCP_FAIL
	CALL	SER_READ_BYTE		; EOT
	JR	C,RCP_FAIL
	CP	CPN_EOT
	JR	NZ,RCP_NAK
	LD	A,C
	OR	A
	JR	NZ,RCP_NAK
	LD	A,CPN_ACK
	CALL	SER_WRITE_BYTE
	OR	A			; CY = 0 (Success)
	RET

RCP_NAK:
	CALL	SERIAL_DRAIN_RX
	LD	A,CPN_NAK
	CALL	SER_WRITE_BYTE
	LD	A,(RETRY_CNT)
	DEC	A
	LD	(RETRY_CNT),A
	JP	NZ,RCP_TRY
RCP_FAIL:
	SCF
	RET

;------------------------------------------------------------------------------
; Low-Level HBIOS Serial Helpers (Non-Blocking Timeout + ESC Abort)
;------------------------------------------------------------------------------
;------------------------------------------------------------------------------
; CALL_HBIOS: Invoke RomWBW HBIOS proxy (0FFF0H) via Host API +116 TRAMP_HBIOS
; Executes 0FFF0H from Bank 0 with EI and restores DI BEFORE returning to Far
; RAM, eliminating the Far RAM IM1 0038H interrupt window completely.
;------------------------------------------------------------------------------
CALL_HBIOS:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,116			; Offset +116: TRAMP_HBIOS
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

SER_TX_SUM:
	PUSH	AF
	ADD	A,C
	LD	C,A
	POP	AF
;------------------------------------------------------------------------------
; SER_WRITE_BYTE: Poll CIOOST with 50Hz HBIOS TIMER timeout & ESC abort
; Input:  A = byte to transmit
; Output: CY=0 on success, CY=1 on TX timeout (CTS blocked) or ESC abort
;------------------------------------------------------------------------------
SER_WRITE_BYTE:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	AF			; Save TX byte on stack

	; Fast path: check BF_CIOOST once before arming 50Hz timer
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOOST
	CALL	CALL_HBIOS
	OR	A
	JR	NZ,SWB_SEND

	; Slow path: TX buffer full (e.g. /CTS de-asserted). Arm timer.
	LD	A,(CFG_TIMEOUT_S)
	CP	5
	JR	C,SWB_TMO_OK
	LD	A,4
SWB_TMO_OK:
	LD	B,A
	XOR	A
	LD	HL,0
	LD	DE,8000			; ~1s Far-RAM HBIOS cap at 7.37 MHz
SWB_MUL50:
	ADD	A,50
	ADD	HL,DE
	DJNZ	SWB_MUL50
	LD	(TMO_TICKS),A
	PUSH	HL

	LD	B,BF_SYSGET
	LD	C,SYSGET_TIMER
	CALL	CALL_HBIOS
	LD	A,L
	LD	(TMO_START),A
	POP	DE
SWB_POLL:
	PUSH	DE
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOOST
	CALL	CALL_HBIOS
	POP	DE
	OR	A
	JR	NZ,SWB_SEND

	LD	A,E
	AND	3FH
	JR	NZ,SWB_DEC
	PUSH	DE
	CALL	HOST_CHECK_KEY
	JR	Z,SWB_CHK_TMR
	CALL	HOST_GET_KEY
	CP	1BH
	JR	Z,SWB_ABORT_POP
SWB_CHK_TMR:
	LD	B,BF_SYSGET
	LD	C,SYSGET_TIMER
	CALL	CALL_HBIOS
	OR	A
	JR	NZ,SWB_NOKEY
	LD	A,(TMO_START)
	LD	B,A
	LD	A,L
	SUB	B
	JR	Z,SWB_NOKEY		; Timer static: use DE fallback cap
	LD	B,A
	LD	A,(TMO_TICKS)
	CP	B
	JR	C,SWB_ABORT_POP
	POP	DE
	LD	DE,0FFFFH		; Timer advancing: rely on 50Hz ticks
	JR	SWB_DEC
SWB_NOKEY:
	POP	DE
SWB_DEC:
	DEC	DE
	LD	A,D
	OR	E
	JR	NZ,SWB_POLL
	JR	SWB_ABORT

SWB_ABORT_POP:
	POP	DE
SWB_ABORT:
	POP	AF			; Discard saved TX byte
	POP	HL
	POP	DE
	POP	BC
	SCF
	RET

SWB_SEND:
	POP	AF			; Restore TX byte
	LD	E,A
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOOUT
	CALL	CALL_HBIOS
	POP	HL
	POP	DE
	POP	BC
	OR	A			; CY = 0 (Success)
	RET

SER_RX_SUM:
	CALL	SER_READ_BYTE
	RET	C
	PUSH	AF
	ADD	A,C
	LD	C,A
	POP	AF
	OR	A
	RET

;------------------------------------------------------------------------------
; SER_READ_BYTE: Poll CIOIST with 50Hz HBIOS TIMER timeout & ESC abort
; CPU-speed independent across 7.37 MHz RC2014 Z80 and 18.43 MHz SC131 Z180.
; Output: CY=0, A=byte; CY=1 on timeout or ESC abort
;------------------------------------------------------------------------------
SER_READ_BYTE:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	; Compute target 50Hz ticks = min(CFG_TIMEOUT_S, 4) * 50 (<= 200)
	LD	A,(CFG_TIMEOUT_S)
	CP	5
	JR	C,SRB_TMO_OK
	LD	A,4
SRB_TMO_OK:
	LD	B,A
	XOR	A
	LD	HL,0
	LD	DE,8000			; ~1s Far-RAM HBIOS cap at 7.37 MHz
SRB_MUL50:
	ADD	A,50
	ADD	HL,DE
	DJNZ	SRB_MUL50
	LD	(TMO_TICKS),A
	PUSH	HL

	; Snapshot starting 50Hz tick low byte (L) via TRAMP_HBIOS
	LD	B,BF_SYSGET
	LD	C,SYSGET_TIMER
	CALL	CALL_HBIOS
	LD	A,L
	LD	(TMO_START),A
	POP	DE
SRB_POLL:
	; TRAMP_HBIOS enters Bank 0 with EI so RomWBW ISR drains UART1
	PUSH	DE
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOIST
	CALL	CALL_HBIOS
	POP	DE
	OR	A
	JR	NZ,SRB_READY

	; Poll ESC abort and 50Hz timer once every 64 idle iterations
	LD	A,E
	AND	3FH
	JR	NZ,SRB_DEC
	PUSH	DE
	CALL	HOST_CHECK_KEY
	JR	Z,SRB_CHK_TMR
	CALL	HOST_GET_KEY
	CP	1BH
	JR	Z,SRB_ABORT_POP
SRB_CHK_TMR:
	LD	B,BF_SYSGET
	LD	C,SYSGET_TIMER
	CALL	CALL_HBIOS
	OR	A
	JR	NZ,SRB_NOKEY
	LD	A,(TMO_START)
	LD	B,A
	LD	A,L
	SUB	B			; Elapsed 50Hz ticks (mod 256)
	JR	Z,SRB_NOKEY		; Timer static: use DE fallback cap
	LD	B,A
	LD	A,(TMO_TICKS)
	CP	B
	JR	C,SRB_ABORT_POP		; Elapsed > TMO_TICKS -> timeout
	POP	DE
	LD	DE,0FFFFH		; Timer advancing: rely on 50Hz ticks
	JR	SRB_DEC
SRB_NOKEY:
	POP	DE

SRB_DEC:
	DEC	DE
	LD	A,D
	OR	E
	JR	NZ,SRB_POLL
	JR	SRB_ABORT

SRB_ABORT_POP:
	POP	DE
SRB_ABORT:
	POP	HL
	POP	DE
	POP	BC
	SCF
	RET

SRB_READY:
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOIN
	CALL	CALL_HBIOS
	LD	A,E			; Received byte in E
	POP	HL
	POP	DE
	POP	BC
	OR	A			; CY = 0
	RET

;------------------------------------------------------------------------------
; SERIAL_DRAIN_RX: Drain up to 256 stale bytes from UART FIFO
;------------------------------------------------------------------------------
SERIAL_DRAIN_RX:
	LD	D,0			; 256 iterations max
SDR_LOOP:
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOIST
	CALL	CALL_HBIOS
	OR	A
	RET	Z
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOIN
	CALL	CALL_HBIOS
	DEC	D
	JR	NZ,SDR_LOOP
	RET

;==============================================================================
; Tier 1 Browser & Tier 2 Modal UI Rendering (UI_UX_DESIGN.md Conformance)
;==============================================================================
RENDER_BROWSER:
	CALL	HOST_HIDE_CURSOR
	LD	DE,STR_CLS
	CALL	PRINT_STR_Z

	; Vertical centering: top_pad = ((HOST_ROWS - 1) - BROWSER_LINES) / 2
	LD	A,(HOST_ROWS)
	DEC	A
	SUB	BROWSER_LINES
	JR	Z,RB_NO_PAD
	JR	C,RB_NO_PAD
	SRL	A
	LD	(TOP_PAD),A
	OR	A
	JR	Z,RB_NO_PAD
	LD	B,A
RB_TOP_LOOP:
	CALL	PRINT_TILDE_CRLF
	DJNZ	RB_TOP_LOOP
	JR	RB_BODY
RB_NO_PAD:
	XOR	A
	LD	(TOP_PAD),A

RB_BODY:
	LD	DE,STR_TITLE
	CALL	PRINT_CENTERED
	CALL	PRINT_TILDE_CRLF
	CALL	FORMAT_BANNER
	LD	DE,LINE_BUF
	CALL	PRINT_CENTERED
	CALL	PRINT_TILDE_CRLF
	LD	DE,STR_RULE
	CALL	PRINT_CENTERED

	; Render VIS_ROWS (8) file rows
	LD	B,0
RB_ROW_LOOP:
	PUSH	BC
	CALL	FORMAT_FILE_ROW
	LD	DE,LINE_BUF
	CALL	PRINT_CENTERED
	POP	BC
	INC	B
	LD	A,B
	CP	VIS_ROWS
	JR	NZ,RB_ROW_LOOP

	LD	DE,STR_RULE
	CALL	PRINT_CENTERED
	CALL	PRINT_TILDE_CRLF
	LD	DE,STR_FOOTER
	CALL	PRINT_CENTERED

	; Bottom tilde padding
	LD	A,(HOST_ROWS)
	DEC	A
	LD	HL,TOP_PAD
	SUB	(HL)
	SUB	BROWSER_LINES
	JR	Z,RB_STAT
	JR	C,RB_STAT
	LD	B,A
RB_BOT_LOOP:
	CALL	PRINT_TILDE_CRLF
	DJNZ	RB_BOT_LOOP

RB_STAT:
	CALL	HOST_RENDER_STATUS
	RET

;------------------------------------------------------------------------------
; REFRESH_SELECTION: Partial update on Up/Down without full-screen clear
; Input: D = previous SCROLL_TOP, E = previous SEL_IDX
;------------------------------------------------------------------------------
REFRESH_SELECTION:
	LD	A,(SCROLL_TOP)
	CP	D
	JR	NZ,RENDER_FILE_ROWS
	; Same viewport: erase old '>' marker and draw new '>' marker
	LD	A,E
	SUB	D
	LD	B,A
	LD	C,' '
	CALL	UPDATE_CURSOR_MARKER
	LD	A,(SCROLL_TOP)
	LD	D,A
	LD	A,(SEL_IDX)
	SUB	D
	LD	B,A
	LD	C,'>'
	CALL	UPDATE_CURSOR_MARKER
	RET

;------------------------------------------------------------------------------
; UPDATE_CURSOR_MARKER: Patch single '>' or ' ' cell for visible row B (0..7)
; Input: B = visible row (0..7), C = marker char ('>' or ' ')
;------------------------------------------------------------------------------
UPDATE_CURSOR_MARKER:
	PUSH	BC
	LD	A,(TOP_PAD)
	ADD	A,6
	ADD	A,B
	LD	H,A			; 1-based screen row
	LD	A,(HOST_COLS)
	DEC	A
	SUB	72
	JR	NC,UCM_PAD_OK
	XOR	A
UCM_PAD_OK:
	SRL	A
	ADD	A,4			; Col 1 '~' + pad + 2 spaces + 1
	LD	L,A			; 1-based screen col
	CALL	HOST_LOCATE_RC
	POP	BC
	LD	A,C
	CALL	HOST_PUTC
	RET

;------------------------------------------------------------------------------
; RENDER_FILE_ROWS: Redraw only the 8 visible file rows in-place (no ESC[2J])
;------------------------------------------------------------------------------
RENDER_FILE_ROWS:
	LD	B,0
RFR_LOOP:
	PUSH	BC
	LD	A,(TOP_PAD)
	ADD	A,6
	ADD	A,B
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE_RC
	POP	BC
	PUSH	BC
	CALL	FORMAT_FILE_ROW
	LD	DE,LINE_BUF
	CALL	PRINT_CENTERED_NO_NL
	POP	BC
	INC	B
	LD	A,B
	CP	VIS_ROWS
	JR	NZ,RFR_LOOP
	RET

;------------------------------------------------------------------------------
; DO_CPNET_HELP: Centered Tier 2 Help Keybindings Modal (Ctrl+K)
;------------------------------------------------------------------------------
DO_CPNET_HELP:
	CALL	HOST_HIDE_CURSOR
	CALL	CALC_MODAL_POS
	LD	A,(MODAL_ROW)
	SUB	2
	JR	NC,DCH_ROW_OK
	LD	A,1
DCH_ROW_OK:
	LD	(MODAL_ROW),A
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_HELP_TITLE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_HELP_L1
	CALL	MODAL_LINE
	LD	DE,STR_HELP_L2
	CALL	MODAL_LINE
	LD	DE,STR_HELP_L3
	CALL	MODAL_LINE
	LD	DE,STR_HELP_L4
	CALL	MODAL_LINE
	LD	DE,STR_HELP_L5
	CALL	MODAL_LINE
	LD	DE,STR_HELP_L6
	CALL	MODAL_LINE
	LD	DE,STR_HELP_L7
	CALL	MODAL_LINE
	LD	DE,STR_BOX_KEY
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	CALL	WAIT_KEY_HYGIENIC
	JP	BROWSER_LOOP

;------------------------------------------------------------------------------
; FORMAT_BANNER: "Link: [HBIOS Unit N]   Volume: [CPNET: XXh/A:]  Files: [NN]"
;------------------------------------------------------------------------------
FORMAT_BANNER:
	LD	HL,STR_BAN_1
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	LD	A,(CFG_UNIT)
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	LD	HL,STR_BAN_2
	CALL	COPY_STR_Z
	LD	A,(HAS_SUBDIR_EXT)
	OR	A
	JR	Z,FB_FLAT_VOL
	LD	HL,CUR_DIR_PATH
	CALL	COPY_STR_Z
	LD	HL,STR_BAN_3_SUB
	JR	FB_COUNT
FB_FLAT_VOL:
	LD	A,(CFG_SERVER_ID)
	CALL	FMT_HEX_BYTE
	LD	HL,STR_BAN_3
FB_COUNT:
	CALL	COPY_STR_Z
	LD	A,(DIR_COUNT)
	CALL	FMT_DEC_2
	LD	A,']'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; FORMAT_FILE_ROW: Format visible row B (0..7) into 72-char LINE_BUF
;------------------------------------------------------------------------------
FORMAT_FILE_ROW:
	PUSH	BC			; Save visible row in B
	LD	HL,LINE_BUF
	LD	B,72
FFR_CLR:
	LD	(HL),' '
	INC	HL
	DJNZ	FFR_CLR
	LD	(HL),0
	POP	BC			; B = visible row (0..7)

	LD	A,(DIR_COUNT)
	OR	A
	JR	NZ,FFR_HAS_FILES
	LD	A,B
	OR	A
	RET	NZ
	LD	HL,STR_EMPTY_DIR
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	RET

FFR_HAS_FILES:
	LD	A,(SCROLL_TOP)
	ADD	A,B			; A = entry index
	LD	C,A
	LD	A,(DIR_COUNT)
	CP	C
	RET	Z			; idx == DIR_COUNT -> blank row
	RET	C			; idx > DIR_COUNT -> blank row

	; Cursor indicator '>' if C == SEL_IDX
	LD	DE,LINE_BUF + 2
	LD	A,(SEL_IDX)
	CP	C
	LD	A,' '
	JR	NZ,FFR_NO_CUR
	LD	A,'>'
FFR_NO_CUR:
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE

	; Copy 8.3 name from DIR_ENTRIES[C] (preserve DE = LINE_BUF + 4)
	PUSH	DE
	LD	A,C
	CALL	GET_DIR_ENTRY_PTR	; HL = entry (11B name + 1B RC)
	POP	DE
	PUSH	HL
	LD	B,8
FFR_NAME:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,FFR_NAME_NEXT
	LD	(DE),A
	INC	DE
FFR_NAME_NEXT:
	DJNZ	FFR_NAME

	; Emit '.' + extension if non-space
	LD	A,(HL)
	CP	' '
	JR	Z,FFR_SIZE
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	B,3
FFR_EXT:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,FFR_EXT_NEXT
	LD	(DE),A
	INC	DE
FFR_EXT_NEXT:
	DJNZ	FFR_EXT

FFR_SIZE:
	; Emit <DIR> for directories or KB estimate at LINE_BUF + 24
	POP	HL
	LD	BC,11
	ADD	HL,BC
	LD	A,(HL)			; RC (0..128) or DIR_TAG_MARKER (0FFH)
	LD	DE,LINE_BUF + 24
	CP	DIR_TAG_MARKER
	JR	NZ,FFR_FILE_KB
	LD	HL,STR_DIR_TAG
	CALL	COPY_STR_Z
	RET
FFR_FILE_KB:
	ADD	A,7
	SRL	A
	SRL	A
	SRL	A			; ceil(RC / 8) = KB
	CALL	FMT_DEC_2
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	A,'K'
	LD	(DE),A
	INC	DE
	LD	A,'B'
	LD	(DE),A
	RET

;==============================================================================
; Utility & Modal Helpers
;==============================================================================
CALC_MODAL_POS:
	LD	A,(HOST_ROWS)
	SUB	8
	SRL	A
	INC	A
	LD	(MODAL_ROW),A
	LD	A,(HOST_COLS)
	SUB	50
	SRL	A
	INC	A
	LD	(MODAL_COL),A
	RET

MODAL_LINE:
	PUSH	DE
	LD	A,(MODAL_ROW)
	LD	H,A
	INC	A
	LD	(MODAL_ROW),A
	LD	A,(MODAL_COL)
	LD	L,A
	CALL	HOST_LOCATE_RC
	POP	DE
	CALL	PRINT_STR_Z
	RET

SHOW_MSG_MODAL:
	PUSH	DE
	CALL	HOST_HIDE_CURSOR
	CALL	CALC_MODAL_POS
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_MSG_TITLE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	POP	DE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_KEY
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	CALL	WAIT_KEY_HYGIENIC
	RET

SHOW_CONFIRM_MODAL:
	PUSH	DE
	CALL	HOST_HIDE_CURSOR
	CALL	CALC_MODAL_POS
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_MSG_TITLE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	POP	DE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_YN
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
SCM_KEY:
	CALL	HOST_GET_KEY
	CP	'y'
	JR	Z,SCM_YES
	CP	'Y'
	JR	Z,SCM_YES
	CP	'n'
	JR	Z,SCM_NO
	CP	'N'
	JR	Z,SCM_NO
	CP	1BH
	JR	Z,SCM_CHK_ESC
	JR	SCM_KEY
SCM_CHK_ESC:
	CALL	CHECK_STANDALONE_ESC
	JR	C,SCM_NO
	JR	SCM_KEY
SCM_YES:
	OR	A			; CY = 0
	RET
SCM_NO:
	SCF				; CY = 1
	RET

;------------------------------------------------------------------------------
; PROMPT_FILENAME: Tier 2 modal 8.3 filename input into INPUT_BUF
; Input: DE = prompt line; Output: CY=0 OK, CY=1 cancelled
;------------------------------------------------------------------------------
PROMPT_FILENAME:
	PUSH	DE
	CALL	CALC_MODAL_POS
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	POP	DE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	A,(MODAL_ROW)
	LD	(INP_ROW),A
	LD	DE,STR_BOX_INP
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE

	XOR	A
	LD	(INP_LEN),A
	LD	(INPUT_BUF),A
	CALL	HOST_SHOW_CURSOR

PF_LOOP:
	; Position cursor inside [            ] at MODAL_COL + 15
	LD	A,(INP_ROW)
	LD	H,A
	LD	A,(MODAL_COL)
	ADD	A,15
	LD	L,A
	CALL	HOST_LOCATE_RC
	LD	DE,INPUT_BUF
	CALL	PRINT_STR_Z
	LD	A,12
	LD	HL,INP_LEN
	SUB	(HL)
	JR	Z,PF_CUR_POS
	LD	B,A
PF_PAD_SPC:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PF_PAD_SPC
PF_CUR_POS:
	LD	A,(MODAL_COL)
	ADD	A,15
	LD	B,A
	LD	A,(INP_LEN)
	ADD	A,B
	LD	L,A
	LD	A,(INP_ROW)
	LD	H,A
	CALL	HOST_LOCATE_RC

	CALL	HOST_GET_KEY
	CP	1BH
	JR	Z,PF_CHK_ESC
	CP	0DH
	JR	Z,PF_ENTER
	CP	08H
	JR	Z,PF_BS
	CP	7FH
	JR	Z,PF_BS
	CP	21H
	JR	C,PF_LOOP
	CP	7FH
	JR	NC,PF_LOOP

	; Uppercase and append if INP_LEN < 12
	CP	'a'
	JR	C,PF_UP_OK
	CP	'z'+1
	JR	NC,PF_UP_OK
	SUB	20H
PF_UP_OK:
	LD	C,A
	LD	A,(INP_LEN)
	CP	12
	JR	NC,PF_LOOP
	LD	HL,INPUT_BUF
	LD	D,0
	LD	E,A
	ADD	HL,DE
	LD	(HL),C
	INC	HL
	LD	(HL),0
	INC	A
	LD	(INP_LEN),A
	JR	PF_LOOP

PF_CHK_ESC:
	CALL	CHECK_STANDALONE_ESC
	JR	C,PF_CANCEL
	JR	PF_LOOP

PF_BS:
	LD	A,(INP_LEN)
	OR	A
	JP	Z,PF_LOOP
	DEC	A
	LD	(INP_LEN),A
	LD	HL,INPUT_BUF
	LD	D,0
	LD	E,A
	ADD	HL,DE
	LD	(HL),0
	JP	PF_LOOP

PF_ENTER:
	CALL	HOST_HIDE_CURSOR
	LD	A,(INP_LEN)
	OR	A
	JR	Z,PF_CANCEL
	OR	A
	RET

PF_CANCEL:
	CALL	HOST_HIDE_CURSOR
	SCF
	RET

;------------------------------------------------------------------------------
; FCB Helpers: BUILD_SEL_FCB, PARSE_83_TO_FCB, GET_DIR_ENTRY_PTR
;------------------------------------------------------------------------------
GET_DIR_ENTRY_PTR:
	; Input: A = index (0..31); Output: HL = DIR_ENTRIES + A * 12
	LD	L,A
	LD	H,0
	ADD	HL,HL			; *2
	ADD	HL,HL			; *4
	LD	D,H
	LD	E,L
	ADD	HL,HL			; *8
	ADD	HL,DE			; *12
	LD	DE,DIR_ENTRIES
	ADD	HL,DE
	RET

BUILD_SEL_FCB:
	LD	HL,WORK_FCB
	LD	B,36
BSF_CLR:
	LD	(HL),0
	INC	HL
	DJNZ	BSF_CLR
	LD	A,(SEL_IDX)
	CALL	GET_DIR_ENTRY_PTR
	LD	DE,WORK_FCB + 1
	LD	BC,11
	LDIR
	RET

PARSE_83_TO_FCB:
	; Input: HL = null-terminated 8.3 string, DE = 36-byte FCB dest
	; Output: CY=0 valid, CY=1 invalid
	LD	B,24			; Zero bytes +12..+35 (full 36B FCB)
	JR	P83_INIT

PARSE_83_TO_FCB16:
	; Input: HL = null-terminated 8.3 string, DE = 16-byte rename slot
	; Output: CY=0 valid, CY=1 invalid (writes only +0..+15, no overrun)
	LD	B,4			; Zero bytes +12..+15 only

P83_INIT:
	PUSH	DE
	PUSH	BC
	LD	(DE),0
	INC	DE
	LD	B,11
P83_SPC:
	LD	A,' '
	LD	(DE),A
	INC	DE
	DJNZ	P83_SPC
	POP	BC
P83_Z:
	XOR	A
	LD	(DE),A
	INC	DE
	DJNZ	P83_Z
	POP	DE
	INC	DE			; DE = FCB+1 (name)

	LD	A,(HL)
	OR	A
	SCF
	RET	Z

	; Copy up to 8 name chars until '.' or 0
	LD	B,8
	PUSH	DE
P83_NLOOP:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE_OK
	CP	'.'
	JR	Z,P83_DOT
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	P83_NLOOP
	; Skip extra name chars until '.' or 0
P83_NSKIP:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE_OK
	CP	'.'
	JR	Z,P83_DOT
	INC	HL
	JR	P83_NSKIP

P83_DOT:
	INC	HL			; Skip '.'
	POP	DE
	LD	A,8
	ADD	A,E
	LD	E,A
	ADC	A,D
	SUB	E
	LD	D,A			; DE = FCB+9 (ext)
	LD	B,3
P83_ELOOP:
	LD	A,(HL)
	OR	A
	JR	Z,P83_RET_OK
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	P83_ELOOP
P83_RET_OK:
	OR	A
	RET

P83_DONE_OK:
	POP	DE
	OR	A
	RET

;------------------------------------------------------------------------------
; Formatting Helpers
;------------------------------------------------------------------------------
FORMAT_CFG_UNIT:
	LD	HL,STR_CFG_U_PRE
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	LD	A,(CFG_UNIT)
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	LD	HL,STR_CFG_POST
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

FORMAT_CFG_SRV:
	LD	HL,STR_CFG_S_PRE
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	LD	A,(CFG_SERVER_ID)
	CALL	FMT_HEX_BYTE
	LD	HL,STR_CFG_S_POST
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

FORMAT_CFG_TMO:
	LD	HL,STR_CFG_T_PRE
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	LD	A,(CFG_TIMEOUT_S)
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	LD	HL,STR_CFG_POST
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

COPY_STR_Z:
	LD	A,(HL)
	OR	A
	RET	Z
	LD	(DE),A
	INC	HL
	INC	DE
	JR	COPY_STR_Z

FMT_HEX_BYTE:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	FMT_HEX_NIB
	POP	AF
FMT_HEX_NIB:
	AND	0FH
	ADD	A,'0'
	CP	'9'+1
	JR	C,FHN_PUT
	ADD	A,7
FHN_PUT:
	LD	(DE),A
	INC	DE
	RET

FMT_DEC_2:
	LD	B,'0'
FD2_TENS:
	CP	10
	JR	C,FD2_EMIT
	SUB	10
	INC	B
	JR	FD2_TENS
FD2_EMIT:
	PUSH	AF
	LD	A,B
	LD	(DE),A
	INC	DE
	POP	AF
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	RET

PRINT_TILDE_CRLF:
	LD	A,'~'
	CALL	HOST_PUTC
	LD	A,0DH
	CALL	HOST_PUTC
	LD	A,0AH
	CALL	HOST_PUTC
	RET

PRINT_CENTERED:
	; Input: DE = null-terminated string
	CALL	PRINT_CENTERED_NO_NL
	LD	A,0DH
	CALL	HOST_PUTC
	LD	A,0AH
	CALL	HOST_PUTC
	RET

PRINT_CENTERED_NO_NL:
	; Input: DE = null-terminated string (emits '~' + pad + string)
	PUSH	DE
	LD	A,'~'
	CALL	HOST_PUTC
	; Compute length in B
	LD	HL,0
	EX	DE,HL
	LD	B,0
PC_LEN:
	LD	A,(HL)
	OR	A
	JR	Z,PC_PAD
	INC	HL
	INC	B
	JR	PC_LEN
PC_PAD:
	LD	A,(HOST_COLS)
	DEC	A
	SUB	B
	JR	Z,PC_TEXT
	JR	C,PC_TEXT
	SRL	A
	JR	Z,PC_TEXT
	LD	B,A
PC_SP_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PC_SP_LOOP
PC_TEXT:
	POP	DE
	CALL	PRINT_STR_Z
	RET

PRINT_STR_Z:
	LD	A,(DE)
	OR	A
	RET	Z
	CALL	HOST_PUTC
	INC	DE
	JR	PRINT_STR_Z

;==============================================================================
; Host API Initialization & Trampoline Wrappers
;==============================================================================
INIT_HOST_API:
	LD	A,(IX+0)
	CP	'S'
	JR	NZ,IHA_TRY_IY
	LD	A,(IX+1)
	CP	'E'
	JR	Z,IHA_OK
IHA_TRY_IY:
	PUSH	IY
	POP	IX
	LD	A,(IX+0)
	CP	'S'
	JR	NZ,IHA_ERR
	LD	A,(IX+1)
	CP	'E'
	JR	NZ,IHA_ERR
IHA_OK:
	LD	(HOST_API_PTR),IX
	LD	A,(IX+14)
	LD	(HOST_COLS),A
	LD	A,(IX+16)
	LD	(HOST_ROWS),A
	LD	L,(IX+4)
	LD	H,(IX+5)
	LD	(HOST_LINE_PTR),HL
	LD	L,(IX+10)
	LD	H,(IX+11)
	LD	(HOST_TOTAL_PTR),HL
	OR	A
	RET
IHA_ERR:
	SCF
	RET

CALL_HOST_VEC:
	; Input: HL = offset into PLUGIN_HOST_API
	PUSH	DE
	LD	DE,(HOST_API_PTR)
	ADD	HL,DE
	POP	DE
	JP	(HL)

HOST_CHECKOUT_LINE:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	BC,18
	ADD	HL,BC
	EX	(SP),HL
	RET

HOST_COMMIT_LINE:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,21
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_PUTC:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,24
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_GET_KEY:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,30
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_CHECK_KEY:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,46
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_CLEAR_DOC:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,49
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_LOCATE_RC:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,52
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_RENDER_STATUS:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,73
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_HIDE_CURSOR:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,76
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_SHOW_CURSOR:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,79
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

HOST_BDOS:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,91
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

;==============================================================================
; Read-Only Strings
;==============================================================================
STR_CLS:	DB	1BH,"[2J",1BH,"[H",0
STR_CPNET_TAG:	DB	"CPNET:"
STR_PASSWORD:	DB	"PASSWORD"
STR_TITLE:	DB	"SE - CP/NET 1.2 Virtual Disk Browser (UART 1)",0
STR_BAN_1:	DB	"Link: [HBIOS Unit ",0
STR_BAN_2:	DB	"]   Volume: [CPNET:",0
STR_BAN_3:	DB	"h/A:]   Files: [",0
STR_BAN_3_SUB:	DB	"]   Entries: [",0
STR_DOTDOT:	DB	"..",0
STR_SLASH:	DB	"/",0
STR_DOTDOT_11:	DB	"..         "
STR_DIR_TAG:	DB	"<DIR>",0
STR_RULE:
	DB	"========================================"
	DB	"================================",0
STR_FOOTER:
	DB	"[^K]=Help   [Enter]=Open   [ESC]=Exit",0

STR_HELP_TITLE:
	DB	"|              CPNET.PRL Help Keys               |",0
STR_HELP_L1:
	DB	"|  Up/Down, k/j  : Move file selection cursor    |",0
STR_HELP_L2:
	DB	"|  Enter         : Open file or enter <DIR>      |",0
STR_HELP_L3:
	DB	"|  Backspace     : Go to parent directory (..)   |",0
STR_HELP_L4:
	DB	"|  [S]           : Save active buffer to CPNET:  |",0
STR_HELP_L5:
	DB	"|  [D] / [R]     : Delete / Rename selected file |",0
STR_HELP_L6:
	DB	"|  [L]           : Refresh remote directory      |",0
STR_HELP_L7:
	DB	"|  [^K] / [ESC]  : This help / Exit CP/NET       |",0

STR_BOX_TOP:
	DB	"+------------------------------------------------+",0
STR_MSG_TITLE:
	DB	"|               CP/NET 1.2 Client                |",0
STR_BOX_KEY:
	DB	"|           Press any key to continue            |",0
STR_BOX_YN:
	DB	"|        [Y]es      [N]o      [ESC]=Cancel       |",0
STR_BOX_INP:
	DB	"|   Filename: [            ]    [Enter]=OK       |",0

STR_ABT_TITLE:
	DB	"|             About CPNET.PRL v"
	INCLUDE	"ver_gen/ver_cpnet.inc"
	DB	"            |", 0
STR_ABT_L1:
	DB	"|   Clean-room CP/NET 1.2 Serial Virtual Disk    |",0
STR_ABT_L2:
	DB	"|   Direct HBIOS CIO (0FFF0h) - Zero TPA Cost    |",0
STR_ABT_L3:
	DB	"|   Volume Namespace: CPNET: (8KB Far RAM PRL)   |",0

STR_CFG_TITLE:
	DB	"|            CPNET.PRL Configuration             |",0
STR_CFG_U_PRE:
	DB	"|   [U] HBIOS Char Unit (1..7): [ ",0
STR_CFG_S_PRE:
	DB	"|   [S] CP/NET Server ID (DID): [ ",0
STR_CFG_S_POST:
	DB	"h ]          |",0
STR_CFG_T_PRE:
	DB	"|   [T] Serial Timeout (1..5s): [ ",0
STR_CFG_POST:
	DB	" ]            |",0
STR_CFG_KEYS:
	DB	"|     Press [U/S/T] to change, [ESC] to exit     |",0

STR_ERR_RESIDENT:
	DB	"| CP/NET already resident - use K: drive instead |",0
STR_ERR_NO_UART:
	DB	"|  Configured HBIOS Char Unit is not available   |",0
STR_ERR_CONNECT:
	DB	"|  Host CP/NET server unreachable (timeout/ESC)  |",0
STR_ERR_OPEN:
	DB	"|       Failed to open file on CPNET: host       |",0
STR_ERR_SAVE:
	DB	"|       Failed to save file to CPNET: host       |",0
STR_ERR_OOM:
	DB	"|    Document truncated: Far RAM memory full     |",0
STR_ERR_BADNAME:
	DB	"|       Invalid CP/M 8.3 filename entered        |",0
STR_OK_SAVED:
	DB	"|        File saved cleanly to CPNET: host       |",0
STR_CONF_DEL:
	DB	"|       Delete selected file on CPNET: host?     |",0
STR_PROMPT_SAVE:
	DB	"|         Save Active Document to CPNET:         |",0
STR_PROMPT_REN:
	DB	"|         Rename Selected File on CPNET:         |",0
STR_EMPTY_DIR:
	DB	"  (no files on CPNET: host - press [S] to save)   ",0

;==============================================================================
; Uninitialized BSS (Zero Binary Footprint, Defined via EQU)
;==============================================================================
BSS_START:
HOST_API_PTR	EQU	BSS_START
HOST_LINE_PTR	EQU	BSS_START + 2
HOST_TOTAL_PTR	EQU	BSS_START + 4
HOST_COLS	EQU	BSS_START + 6
HOST_ROWS	EQU	BSS_START + 7
TOP_PAD		EQU	BSS_START + 8
MODAL_ROW	EQU	BSS_START + 9
MODAL_COL	EQU	BSS_START + 10
INP_ROW		EQU	BSS_START + 11
INP_LEN		EQU	BSS_START + 12
SEL_IDX		EQU	BSS_START + 13
SCROLL_TOP	EQU	BSS_START + 14
DIR_COUNT	EQU	BSS_START + 15
DOC_CHANGED	EQU	BSS_START + 16
RPC_FNC		EQU	BSS_START + 17
RPC_LEN		EQU	BSS_START + 18
RX_LEN		EQU	BSS_START + 19
RETRY_CNT	EQU	BSS_START + 20
TMO_START	EQU	BSS_START + 21
TMO_TICKS	EQU	BSS_START + 22
REC_POS		EQU	BSS_START + 23
CUR_LINE_NUM	EQU	BSS_START + 24	; 2B
CUR_LINE_LEN	EQU	BSS_START + 26	; 2B
SAVE_TOTAL	EQU	BSS_START + 28	; 2B
INPUT_BUF	EQU	BSS_START + 30	; 16B
WORK_FCB	EQU	BSS_START + 46	; 36B
LINE_BUF	EQU	BSS_START + 82	; 80B
REC_BUF		EQU	BSS_START + 162	; 128B
PKT_BUF		EQU	BSS_START + 290	; 256B
DIR_ENTRIES	EQU	BSS_START + 546	; 32 * 12 = 384B
HAS_SUBDIR_EXT	EQU	DIR_ENTRIES + (MAX_DIR_FILES * DIR_ENTRY_SZ)
CUR_DIR_PATH	EQU	HAS_SUBDIR_EXT + 1	; 32B current path string
VFS_PKT_PTR	EQU	CUR_DIR_PATH + 32	; 2B VFS_REQ_PKT pointer
BSS_END		EQU	VFS_PKT_PTR + 2
BSS_SIZE	EQU	BSS_END - BSS_START
