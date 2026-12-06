;==============================================================================
; TERM.ASM - Authenticated Remote BASH Terminal Plugin for SE.COM (TERM.PRL)
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format (8KB Far RAM Slot)
;
; Implements CP/NET-TERM v1.0 over DRI Extension Format FMT=0x80 / FMT=0x81
; (zero collision with CP/M 2.2 or MP/M II BDOS functions under FMT=0x00).
; Supports both direct RomWBW HBIOS UART 1 (TRAMP_HBIOS 0FFF0H) and resident
; CP/NET BDOS 66/67 (Send/Receive Message) transports with zero Bank 0 TPA.
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Plugin ABI Jump Table (+0..+6)
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_TERM_EXEC		; +0: Action 0 (Remote BASH Terminal)
	JP	DO_TERM_ABOUT		; +3: Action 1 (About Modal)
	JP	DO_TERM_CONFIG		; +6: Action 2 (Config Modal)

;------------------------------------------------------------------------------
; Constants
;------------------------------------------------------------------------------
BF_CIOIN	EQU	00H		; HBIOS Character input
BF_CIOOUT	EQU	01H		; HBIOS Character output
BF_CIOIST	EQU	02H		; HBIOS Character input status (count)
BF_SYSGET	EQU	0F8H		; HBIOS System get
SYSGET_CIOCNT	EQU	00H		; Serial unit count in E
SYSGET_TIMER	EQU	0D0H		; 50Hz timer in DE:HL

CPN_SOH		EQU	01H
CPN_STX		EQU	02H
CPN_ETX		EQU	03H
CPN_EOT		EQU	04H
CPN_ENQ		EQU	05H
CPN_ACK		EQU	06H
CPN_NAK		EQU	15H

FMT_EXT_REQ	EQU	80H		; DRI user-defined request format
FMT_EXT_RESP	EQU	81H		; DRI user-defined response format

FNC_TERM_PROBE	EQU	10H
FNC_TERM_CHAL	EQU	11H
FNC_TERM_AUTH	EQU	12H
FNC_TERM_OPEN	EQU	13H
FNC_TERM_IO	EQU	14H
FNC_TERM_RESIZE	EQU	15H
FNC_TERM_CLOSE	EQU	16H

TERM_OK		EQU	00H
TERM_ERR_AUTH	EQU	01H
TERM_ERR_LOCKED	EQU	02H
TERM_ERR_DIS	EQU	03H

FLAG_MORE_DATA	EQU	01H
FLAG_SHELL_EOF	EQU	02H
AUTH_WHITENED	EQU	01H

ESC_HOTKEY	EQU	1DH		; Ctrl+] local escape prefix
MAX_USER_LEN	EQU	16
MAX_PASS_LEN	EQU	24
MAX_TX_BURST	EQU	32

;------------------------------------------------------------------------------
; Persistent In-Image Configuration Defaults (modifiable via [C] Config)
;------------------------------------------------------------------------------
CFG_UNIT:	DB	1		; HBIOS Char Unit (1..7, default 1)
CFG_SERVER_ID:	DB	00H		; CP/NET Server DID (00h..0Fh)
CFG_CLIENT_ID:	DB	0FFH		; CP/NET Client SID
CFG_TIMEOUT_S:	DB	2		; Serial byte timeout (1..5s)
CFG_TRANSPORT:	DB	0		; 0=AUTO, 1=HBIOS, 2=BDOS66

;------------------------------------------------------------------------------
; Action 0: Main Remote BASH Terminal Entry
;------------------------------------------------------------------------------
DO_TERM_EXEC:
	CALL	INIT_HOST_API
	JP	C,EXEC_ABI_ERR

	CALL	TERM_INIT_TRANSPORT
	JR	NC,DTE_TRANS_OK
	XOR	A
	OR	A
	RET

DTE_TRANS_OK:
	; Step 1: Probe host for CP/NET-TERM v1.0 support
	LD	HL,PKT_BUF
	LD	(HL),'T'
	INC	HL
	LD	(HL),'M'
	INC	HL
	LD	(HL),1
	INC	HL
	LD	(HL),0
	LD	A,FNC_TERM_PROBE
	LD	B,4
	CALL	TERM_RPC
	JR	NC,DTE_PROBE_OK
	LD	DE,STR_ERR_CONN
	CALL	SHOW_MSG_MODAL
	JP	TERM_RET_CLEAN

DTE_PROBE_OK:
	LD	A,(PKT_BUF)
	OR	A
	JR	NZ,DTE_ERR_CONN
	LD	A,(PKT_BUF + 1)
	CP	'T'
	JR	NZ,DTE_ERR_CONN
	LD	A,(PKT_BUF + 2)
	CP	'M'
	JR	NZ,DTE_ERR_CONN
	LD	A,(PKT_BUF + 5)		; caps byte
	BIT	0,A
	JR	NZ,LOGIN_LOOP
	LD	DE,STR_ERR_DIS
	CALL	SHOW_MSG_MODAL
	JP	TERM_RET_CLEAN

DTE_ERR_CONN:
	LD	DE,STR_ERR_CONN
	CALL	SHOW_MSG_MODAL
	JP	TERM_RET_CLEAN

;------------------------------------------------------------------------------
; Authentication Flow: Challenge -> Tier 2 Login Modal -> Auth RPC
;------------------------------------------------------------------------------
LOGIN_LOOP:
	; Request fresh session ID + 16-byte nonce
	XOR	A
	LD	(PKT_BUF),A
	LD	A,FNC_TERM_CHAL
	LD	B,1
	CALL	TERM_RPC
	JR	C,DTE_ERR_CONN
	LD	A,(PKT_BUF)
	CP	TERM_ERR_LOCKED
	JP	Z,LL_LOCKED
	OR	A
	JR	NZ,DTE_ERR_CONN
	LD	A,(PKT_BUF + 1)
	LD	(SESS_ID),A
	LD	HL,PKT_BUF + 2
	LD	DE,NONCE_BUF
	LD	BC,16
	LDIR

	; Prompt for Username & Masked Password
	CALL	PROMPT_LOGIN_MODAL
	JP	C,TERM_RET_CLEAN	; Cancelled via ESC

	; Assemble TERM_AUTH packet:
	; [SESS_ID, AUTH_WHITENED, ulen, user..., plen, pass^nonce...]
	LD	DE,PKT_BUF
	LD	A,(SESS_ID)
	LD	(DE),A
	INC	DE
	LD	A,AUTH_WHITENED
	LD	(DE),A
	INC	DE
	LD	A,(USER_LEN)
	LD	(DE),A
	INC	DE
	OR	A
	JR	Z,LL_NO_USR
	LD	C,A
	LD	B,0
	LD	HL,USER_BUF
	LDIR
LL_NO_USR:
	LD	A,(PASS_LEN)
	LD	(DE),A
	INC	DE
	OR	A
	JR	Z,LL_WIPE_PASS
	LD	B,A
	LD	C,0			; nonce index (0..15)
	LD	HL,PASS_BUF
LL_WHITEN_LP:
	LD	A,(HL)
	INC	HL
	PUSH	HL			; save src ptr
	PUSH	DE			; save dst ptr
	PUSH	BC			; save B=count, C=index
	LD	E,A			; E = plaintext byte
	LD	A,C
	AND	0FH
	LD	C,A
	LD	B,0
	LD	HL,NONCE_BUF
	ADD	HL,BC
	LD	A,(HL)			; A = nonce[i % 16]
	XOR	E			; A = plaintext ^ nonce[i % 16]
	POP	BC
	POP	DE
	POP	HL
	LD	(DE),A
	INC	DE
	INC	C
	DJNZ	LL_WHITEN_LP

LL_WIPE_PASS:
	; Immediately scrub plaintext password buffer from BSS
	PUSH	DE
	CALL	WIPE_PASS_BUF
	POP	HL
	LD	DE,PKT_BUF
	OR	A
	SBC	HL,DE			; L = total payload length
	LD	B,L
	LD	A,FNC_TERM_AUTH
	CALL	TERM_RPC
	JP	C,DTE_ERR_CONN
	LD	A,(PKT_BUF)
	OR	A
	JR	Z,TERM_START_PTY
	CP	TERM_ERR_LOCKED
	JR	Z,LL_LOCKED
	LD	DE,STR_ERR_AUTH
	CALL	SHOW_MSG_MODAL
	JP	LOGIN_LOOP

LL_LOCKED:
	LD	DE,STR_ERR_LOCK
	CALL	SHOW_MSG_MODAL
	JP	TERM_RET_CLEAN

;------------------------------------------------------------------------------
; Open Remote PTY & Run Full-Screen VT100 Pass-Through Loop
;------------------------------------------------------------------------------
TERM_START_PTY:
	LD	HL,PKT_BUF
	LD	A,(SESS_ID)
	LD	(HL),A
	INC	HL
	LD	A,(HOST_COLS)
	LD	(HL),A
	INC	HL
	LD	A,(HOST_ROWS)
	LD	(HL),A
	INC	HL
	LD	(HL),5
	INC	HL
	EX	DE,HL
	LD	HL,STR_VT100
	LD	BC,5
	LDIR
	LD	A,FNC_TERM_OPEN
	LD	B,9
	CALL	TERM_RPC
	JP	C,DTE_ERR_CONN
	LD	A,(PKT_BUF)
	OR	A
	JP	NZ,DTE_ERR_CONN

	; Enter raw VT100 pass-through mode
	LD	DE,STR_VT_RESET
	CALL	PRINT_STR_Z
	CALL	HOST_SHOW_CURSOR
	XOR	A
	LD	(PENDING_LIT_ESC),A

TERM_IO_LOOP:
	; Collect up to MAX_TX_BURST queued local keystrokes
	XOR	A
	LD	(TX_LEN),A
	LD	HL,TX_BUF
	LD	A,(PENDING_LIT_ESC)
	OR	A
	JR	Z,TIL_KBD_LP
	XOR	A
	LD	(PENDING_LIT_ESC),A
	LD	(HL),ESC_HOTKEY
	INC	HL
	LD	A,1
	LD	(TX_LEN),A

TIL_KBD_LP:
	LD	A,(TX_LEN)
	CP	MAX_TX_BURST
	JR	NC,TIL_SEND_IO
	PUSH	HL
	CALL	HOST_CHECK_KEY
	POP	HL
	JR	Z,TIL_SEND_IO
	PUSH	HL
	CALL	HOST_GET_KEY
	POP	HL
	CP	ESC_HOTKEY		; Ctrl+] -> Local Escape Menu
	JR	Z,TIL_ESCAPE
	LD	(HL),A
	INC	HL
	LD	A,(TX_LEN)
	INC	A
	LD	(TX_LEN),A
	JR	TIL_KBD_LP

TIL_ESCAPE:
	CALL	DO_ESCAPE_MENU
	; Returns A: 0=Resume, 1=Quit to SE, 2=Logout to Login, 3=Send literal
	CP	1
	JP	Z,TERM_CLOSE_EXIT
	CP	2
	JP	Z,TERM_CLOSE_LOGIN
	CP	3
	JR	NZ,TERM_IO_LOOP
	LD	A,1
	LD	(PENDING_LIT_ESC),A
	JR	TERM_IO_LOOP

TIL_SEND_IO:
	; Build TERM_IO request: [SESS_ID, TX_LEN, TX_BUF...]
	LD	HL,PKT_BUF
	LD	A,(SESS_ID)
	LD	(HL),A
	INC	HL
	LD	A,(TX_LEN)
	LD	(HL),A
	INC	HL
	OR	A
	JR	Z,TIL_RPC
	LD	C,A
	LD	B,0
	EX	DE,HL
	LD	HL,TX_BUF
	LDIR
TIL_RPC:
	LD	A,(TX_LEN)
	ADD	A,2
	LD	B,A
	LD	A,FNC_TERM_IO
	CALL	TERM_RPC
	JR	C,TIL_CONN_LOST
	LD	A,(PKT_BUF)
	OR	A
	JR	NZ,TIL_CONN_LOST

	LD	A,(PKT_BUF + 1)
	LD	(IO_FLAGS),A
	LD	A,(PKT_BUF + 2)
	LD	(IO_RXLEN),A
	OR	A
	JR	Z,TIL_CHK_EOF

	; Emit received PTY bytes directly to local VT100 console
	LD	B,A
	LD	HL,PKT_BUF + 3
TIL_OUT_LP:
	LD	A,(HL)
	INC	HL
	CALL	HOST_PUTC
	DJNZ	TIL_OUT_LP

TIL_CHK_EOF:
	LD	A,(IO_FLAGS)
	BIT	1,A			; FLAG_SHELL_EOF
	JR	NZ,TIL_REMOTE_EOF

	; Adaptive poll: immediate re-poll if active or MORE_DATA set
	BIT	0,A			; FLAG_MORE_DATA
	JP	NZ,TERM_IO_LOOP
	LD	A,(TX_LEN)
	OR	A
	JP	NZ,TERM_IO_LOOP
	LD	A,(IO_RXLEN)
	OR	A
	JP	NZ,TERM_IO_LOOP

	; Idle: wait up to 2 ticks (40ms) while waking immediately on keypress
	CALL	IDLE_WAIT_KBD
	JP	TERM_IO_LOOP

TIL_CONN_LOST:
	LD	DE,STR_VT_RESET
	CALL	PRINT_STR_Z
	LD	DE,STR_ERR_LOST
	CALL	SHOW_MSG_MODAL
	JP	TERM_CLEAN_EXIT

TIL_REMOTE_EOF:
	CALL	SEND_TERM_CLOSE
	LD	DE,STR_VT_RESET
	CALL	PRINT_STR_Z
	LD	DE,STR_MSG_EOF
	CALL	SHOW_MSG_MODAL
	JP	TERM_CLEAN_EXIT

TERM_CLOSE_EXIT:
	CALL	SEND_TERM_CLOSE
	JP	TERM_CLEAN_EXIT

TERM_CLOSE_LOGIN:
	CALL	SEND_TERM_CLOSE
	LD	DE,STR_VT_RESET
	CALL	PRINT_STR_Z
	JP	LOGIN_LOOP

SEND_TERM_CLOSE:
	LD	A,(SESS_ID)
	LD	(PKT_BUF),A
	LD	A,FNC_TERM_CLOSE
	LD	B,1
	JP	TERM_RPC

TERM_CLEAN_EXIT:
	LD	DE,STR_VT_RESET
	CALL	PRINT_STR_Z
TERM_RET_CLEAN:
	CALL	WIPE_PASS_BUF
	CALL	HOST_SHOW_CURSOR
	XOR	A
	OR	A			; A=0, CY=0 (no doc mutation)
	RET

EXEC_ABI_ERR:
	LD	A,0FFH
	SCF
	RET

;------------------------------------------------------------------------------
; IDLE_WAIT_KBD: Wait up to 2 ticks (40ms) or wake immediately on keypress
;------------------------------------------------------------------------------
IDLE_WAIT_KBD:
	LD	A,(USE_BDOS_NET)
	OR	A
	JR	NZ,IWK_FALLBACK
	LD	B,BF_SYSGET
	LD	C,SYSGET_TIMER
	CALL	CALL_HBIOS
	LD	A,L
	LD	(IDLE_T0),A
IWK_TMR_LP:
	CALL	HOST_CHECK_KEY
	RET	NZ
	LD	B,BF_SYSGET
	LD	C,SYSGET_TIMER
	CALL	CALL_HBIOS
	LD	A,(IDLE_T0)
	LD	B,A
	LD	A,L
	SUB	B
	CP	2
	JR	C,IWK_TMR_LP
	RET
IWK_FALLBACK:
	LD	BC,1200
IWK_FB_LP:
	PUSH	BC
	CALL	HOST_CHECK_KEY
	POP	BC
	RET	NZ
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,IWK_FB_LP
	RET

;------------------------------------------------------------------------------
; DO_ESCAPE_MENU: Centered Tier 2 Overlay on Ctrl+]
; Output: A = 0 Resume, 1 Quit to SE, 2 Logout to Login, 3 Send Literal Ctrl+]
;------------------------------------------------------------------------------
DO_ESCAPE_MENU:
	CALL	HOST_HIDE_CURSOR
	CALL	CALC_MODAL_POS
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_ESC_TITLE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_ESC_L1
	CALL	MODAL_LINE
	LD	DE,STR_ESC_L2
	CALL	MODAL_LINE
	LD	DE,STR_ESC_L3
	CALL	MODAL_LINE
	LD	DE,STR_ESC_L4
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
DEM_KEY:
	CALL	HOST_GET_KEY
	CP	'q'
	JR	Z,DEM_QUIT
	CP	'Q'
	JR	Z,DEM_QUIT
	CP	'd'
	JR	Z,DEM_LOGOUT
	CP	'D'
	JR	Z,DEM_LOGOUT
	CP	']'
	JR	Z,DEM_LIT
	CP	'r'
	JR	Z,DEM_RESIZE
	CP	'R'
	JR	Z,DEM_RESIZE
	CP	1BH
	JR	Z,DEM_RES
	CP	0DH
	JR	Z,DEM_RES
	CP	' '
	JR	Z,DEM_RES
	JR	DEM_KEY
DEM_RESIZE:
	LD	HL,PKT_BUF
	LD	A,(SESS_ID)
	LD	(HL),A
	INC	HL
	LD	A,(HOST_COLS)
	LD	(HL),A
	INC	HL
	LD	A,(HOST_ROWS)
	LD	(HL),A
	LD	A,FNC_TERM_RESIZE
	LD	B,3
	CALL	TERM_RPC
DEM_RES:
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET
DEM_QUIT:
	LD	A,1
	RET
DEM_LOGOUT:
	LD	A,2
	RET
DEM_LIT:
	CALL	HOST_SHOW_CURSOR
	LD	A,3
	RET

;------------------------------------------------------------------------------
; PROMPT_LOGIN_MODAL: Tier 2 Username + Masked Password Entry
; Output: CY=0 submitted (USER_BUF/PASS_BUF), CY=1 cancelled (ESC)
;------------------------------------------------------------------------------
PROMPT_LOGIN_MODAL:
	CALL	WIPE_PASS_BUF
	XOR	A
	LD	(USER_LEN),A
	LD	(USER_BUF),A
	LD	(CUR_FIELD),A		; 0=User, 1=Pass

	CALL	HOST_HIDE_CURSOR
	LD	DE,STR_VT_RESET
	CALL	PRINT_STR_Z
	CALL	CALC_MODAL_POS
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	DE,STR_LOG_TITLE
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	LD	A,(MODAL_ROW)
	LD	(USR_ROW),A
	LD	DE,STR_LOG_USR
	CALL	MODAL_LINE
	LD	A,(MODAL_ROW)
	LD	(PWD_ROW),A
	LD	DE,STR_LOG_PWD
	CALL	MODAL_LINE
	LD	DE,STR_LOG_FTR
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE
	CALL	HOST_SHOW_CURSOR

PLM_LOOP:
	; Redraw User field at MODAL_COL + 12
	LD	A,(USR_ROW)
	LD	H,A
	LD	A,(MODAL_COL)
	ADD	A,12
	LD	L,A
	CALL	HOST_LOCATE_RC
	LD	DE,USER_BUF
	CALL	PRINT_STR_Z
	LD	A,MAX_USER_LEN
	LD	HL,USER_LEN
	SUB	(HL)
	CALL	PRINT_N_SPACES

	; Redraw Password field (masked with '*') at MODAL_COL + 12
	LD	A,(PWD_ROW)
	LD	H,A
	LD	A,(MODAL_COL)
	ADD	A,12
	LD	L,A
	CALL	HOST_LOCATE_RC
	LD	A,(PASS_LEN)
	OR	A
	JR	Z,PLM_PWD_SP
	LD	B,A
PLM_STAR_LP:
	LD	A,'*'
	CALL	HOST_PUTC
	DJNZ	PLM_STAR_LP
PLM_PWD_SP:
	LD	A,MAX_PASS_LEN
	LD	HL,PASS_LEN
	SUB	(HL)
	CALL	PRINT_N_SPACES

	; Position hardware cursor in active field
	LD	A,(CUR_FIELD)
	OR	A
	JR	NZ,PLM_CUR_PWD
	LD	A,(USR_ROW)
	LD	H,A
	LD	A,(USER_LEN)
	JR	PLM_CUR_SET
PLM_CUR_PWD:
	LD	A,(PWD_ROW)
	LD	H,A
	LD	A,(PASS_LEN)
PLM_CUR_SET:
	LD	B,A
	LD	A,(MODAL_COL)
	ADD	A,12
	ADD	A,B
	LD	L,A
	CALL	HOST_LOCATE_RC

	CALL	HOST_GET_KEY
	CP	1BH
	JP	Z,PLM_CANCEL
	CP	09H			; Tab switches User <-> Pass
	JR	Z,PLM_TOGGLE
	CP	0DH
	JP	Z,PLM_ENTER
	CP	08H
	JR	Z,PLM_BS
	CP	7FH
	JR	Z,PLM_BS
	CP	20H
	JP	C,PLM_LOOP
	CP	7FH
	JP	NC,PLM_LOOP

	; Append printable ASCII char to active buffer
	LD	C,A
	LD	A,(CUR_FIELD)
	OR	A
	JR	NZ,PLM_ADD_PWD
	LD	A,(USER_LEN)
	CP	MAX_USER_LEN
	JP	NC,PLM_LOOP
	LD	HL,USER_BUF
	LD	E,A
	LD	D,0
	ADD	HL,DE
	LD	(HL),C
	INC	HL
	LD	(HL),0
	INC	A
	LD	(USER_LEN),A
	JP	PLM_LOOP

PLM_ADD_PWD:
	LD	A,(PASS_LEN)
	CP	MAX_PASS_LEN
	JP	NC,PLM_LOOP
	LD	HL,PASS_BUF
	LD	E,A
	LD	D,0
	ADD	HL,DE
	LD	(HL),C
	INC	HL
	LD	(HL),0
	INC	A
	LD	(PASS_LEN),A
	JP	PLM_LOOP

PLM_TOGGLE:
	LD	A,(CUR_FIELD)
	XOR	1
	LD	(CUR_FIELD),A
	JP	PLM_LOOP

PLM_BS:
	LD	A,(CUR_FIELD)
	OR	A
	JR	NZ,PLM_BS_PWD
	LD	A,(USER_LEN)
	OR	A
	JP	Z,PLM_LOOP
	DEC	A
	LD	(USER_LEN),A
	LD	HL,USER_BUF
	LD	E,A
	LD	D,0
	ADD	HL,DE
	LD	(HL),0
	JP	PLM_LOOP

PLM_BS_PWD:
	LD	A,(PASS_LEN)
	OR	A
	JP	Z,PLM_LOOP
	DEC	A
	LD	(PASS_LEN),A
	LD	HL,PASS_BUF
	LD	E,A
	LD	D,0
	ADD	HL,DE
	LD	(HL),0
	JP	PLM_LOOP

PLM_ENTER:
	LD	A,(CUR_FIELD)
	OR	A
	JR	NZ,PLM_SUBMIT
	LD	A,1
	LD	(CUR_FIELD),A
	JP	PLM_LOOP

PLM_SUBMIT:
	LD	A,(USER_LEN)
	OR	A
	JP	Z,PLM_LOOP
	CALL	HOST_HIDE_CURSOR
	OR	A			; CY = 0
	RET

PLM_CANCEL:
	CALL	HOST_HIDE_CURSOR
	SCF
	RET

WIPE_PASS_BUF:
	LD	HL,PASS_BUF
	LD	B,MAX_PASS_LEN + 1
	XOR	A
WPB_LP:
	LD	(HL),A
	INC	HL
	DJNZ	WPB_LP
	LD	(PASS_LEN),A
	RET

PRINT_N_SPACES:
	OR	A
	RET	Z
	LD	B,A
PNS_LP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PNS_LP
	RET

;------------------------------------------------------------------------------
; Action 1: About Modal (ENTRY + 3)
;------------------------------------------------------------------------------
DO_TERM_ABOUT:
	CALL	INIT_HOST_API
	JP	C,EXEC_ABI_ERR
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
	CALL	HOST_GET_KEY
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET

;------------------------------------------------------------------------------
; Action 2: Config Modal (ENTRY + 6)
;------------------------------------------------------------------------------
DO_TERM_CONFIG:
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
	CALL	FORMAT_CFG_TRN
	LD	DE,LINE_BUF
	CALL	MODAL_LINE
	LD	DE,STR_CFG_KEYS
	CALL	MODAL_LINE
	LD	DE,STR_BOX_TOP
	CALL	MODAL_LINE

	CALL	HOST_GET_KEY
	CP	1BH
	JR	Z,CFG_DONE
	CP	0DH
	JR	Z,CFG_DONE
	CP	'u'
	JR	Z,CFG_U
	CP	'U'
	JR	Z,CFG_U
	CP	's'
	JR	Z,CFG_S
	CP	'S'
	JR	Z,CFG_S
	CP	't'
	JR	Z,CFG_T
	CP	'T'
	JR	Z,CFG_T
	CP	'm'
	JR	Z,CFG_M
	CP	'M'
	JR	Z,CFG_M
	JR	CFG_LOOP

CFG_U:
	LD	A,(CFG_UNIT)
	INC	A
	CP	8
	JR	C,CFG_SU
	LD	A,1
CFG_SU:
	LD	(CFG_UNIT),A
	JP	CFG_LOOP
CFG_S:
	LD	A,(CFG_SERVER_ID)
	INC	A
	AND	0FH
	LD	(CFG_SERVER_ID),A
	JP	CFG_LOOP
CFG_T:
	LD	A,(CFG_TIMEOUT_S)
	INC	A
	CP	6
	JR	C,CFG_ST
	LD	A,1
CFG_ST:
	LD	(CFG_TIMEOUT_S),A
	JP	CFG_LOOP
CFG_M:
	LD	A,(CFG_TRANSPORT)
	INC	A
	CP	3
	JR	C,CFG_SM
	XOR	A
CFG_SM:
	LD	(CFG_TRANSPORT),A
	JP	CFG_LOOP

CFG_DONE:
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET

;------------------------------------------------------------------------------
; Transport Initialization: Auto-Select HBIOS UART 1 vs Resident BDOS 66/67
;------------------------------------------------------------------------------
TERM_INIT_TRANSPORT:
	; Check BDOS Function 12 (H bit 1 = CP/NET resident)
	LD	C,12
	LD	DE,0
	CALL	HOST_BDOS
	BIT	1,H
	JR	Z,TIT_NO_CPNET

	; CP/NET is resident
	LD	A,(CFG_TRANSPORT)
	CP	1			; Forced HBIOS? Refuse while resident
	JR	NZ,TIT_USE_BDOS
	LD	DE,STR_ERR_RES
	CALL	SHOW_MSG_MODAL
	SCF
	RET
TIT_USE_BDOS:
	LD	A,1
	LD	(USE_BDOS_NET),A
	OR	A
	RET

TIT_NO_CPNET:
	LD	A,(CFG_TRANSPORT)
	CP	2			; Forced BDOS66? Refuse if absent
	JR	NZ,TIT_TRY_HBIOS
	LD	DE,STR_ERR_NOBD
	CALL	SHOW_MSG_MODAL
	SCF
	RET
TIT_TRY_HBIOS:
	LD	A,(CFG_UNIT)
	OR	A
	JR	Z,TIT_NO_UART
	LD	B,BF_SYSGET
	LD	C,SYSGET_CIOCNT
	CALL	CALL_HBIOS
	OR	A
	JR	NZ,TIT_NO_UART
	LD	A,(CFG_UNIT)
	CP	E
	JR	NC,TIT_NO_UART
	XOR	A
	LD	(USE_BDOS_NET),A
	CALL	SERIAL_DRAIN_RX
	OR	A
	RET
TIT_NO_UART:
	LD	DE,STR_ERR_UART
	CALL	SHOW_MSG_MODAL
	SCF
	RET

;==============================================================================
; DRI CP/NET 1.2 Framing Layer (FMT=0x80 Request / FMT=0x81 Response)
;==============================================================================
TERM_RPC:
	; Input: A=FNC, B=payload_len (1..255) at PKT_BUF
	; Output: CY=0 OK (RX_LEN, PKT_BUF populated), CY=1 error
	LD	(RPC_FNC),A
	LD	A,B
	LD	(RPC_LEN),A
	LD	A,(USE_BDOS_NET)
	OR	A
	JP	NZ,TERM_RPC_BDOS66

	CALL	SEND_EXT_PKT
	RET	C
	JP	RECV_EXT_PKT

; --- Resident CP/NET Transport via BDOS 66 (Send) / BDOS 67 (Receive) ---
TERM_RPC_BDOS66:
	; Build [FMT, DID, SID, FNC, SIZ, MSG...] in FAR_BDOS_DMA (128B max)
	LD	IX,(HOST_API_PTR)
	LD	E,(IX+94)
	LD	D,(IX+95)		; DE = FAR_BDOS_DMA (Common RAM)
	PUSH	DE
	LD	A,FMT_EXT_REQ
	LD	(DE),A
	INC	DE
	LD	A,(CFG_SERVER_ID)
	LD	(DE),A
	INC	DE
	LD	A,(CFG_CLIENT_ID)
	LD	(DE),A
	INC	DE
	LD	A,(RPC_FNC)
	LD	(DE),A
	INC	DE
	LD	A,(RPC_LEN)
	DEC	A
	LD	(DE),A
	INC	DE
	LD	A,(RPC_LEN)
	LD	C,A
	LD	B,0
	LD	HL,PKT_BUF
	LDIR
	POP	DE
	PUSH	DE
	LD	C,66			; BDOS 66: Send Message
	CALL	HOST_BDOS
	POP	DE
	INC	A
	JR	Z,TRB_ERR
	PUSH	DE
	LD	C,67			; BDOS 67: Receive Message
	CALL	HOST_BDOS
	POP	HL
	INC	A
	JR	Z,TRB_ERR
	LD	A,(HL)			; FMT must be 0x81
	CP	FMT_EXT_RESP
	JR	NZ,TRB_ERR
	INC	HL
	INC	HL
	INC	HL
	INC	HL
	LD	A,(HL)			; SIZ = len - 1
	INC	A
	LD	(RX_LEN),A
	INC	HL
	LD	C,A
	LD	B,0
	LD	DE,PKT_BUF
	LDIR
	OR	A
	RET
TRB_ERR:
	SCF
	RET

; --- Direct HBIOS UART 1 Serial Framing (RC2014 SIO1 & SC131 ASCI1) ---
SEND_EXT_PKT:
	LD	A,2
	LD	(RETRY_CNT),A
SEP_TRY:
	LD	A,CPN_ENQ
	CALL	SER_WRITE_BYTE
	CALL	SER_WAIT_ACK
	JR	C,SEP_RETRY

	LD	C,0
	LD	A,CPN_SOH
	CALL	SER_WRITE_CKS
	LD	A,FMT_EXT_REQ
	CALL	SER_WRITE_CKS
	LD	A,(CFG_SERVER_ID)
	CALL	SER_WRITE_CKS
	LD	A,(CFG_CLIENT_ID)
	CALL	SER_WRITE_CKS
	LD	A,(RPC_FNC)
	CALL	SER_WRITE_CKS
	LD	A,(RPC_LEN)
	DEC	A
	CALL	SER_WRITE_CKS
	LD	A,C
	NEG
	CALL	SER_WRITE_BYTE
	CALL	SER_WAIT_ACK
	JR	C,SEP_RETRY

	LD	C,0
	LD	A,CPN_STX
	CALL	SER_WRITE_CKS
	LD	HL,PKT_BUF
	LD	A,(RPC_LEN)
	LD	B,A
SEP_DAT:
	LD	A,(HL)
	INC	HL
	PUSH	HL
	PUSH	BC
	CALL	SER_WRITE_CKS
	LD	D,C
	POP	BC
	LD	C,D
	POP	HL
	DJNZ	SEP_DAT
	LD	A,CPN_ETX
	CALL	SER_WRITE_CKS
	LD	A,C
	NEG
	CALL	SER_WRITE_BYTE
	LD	A,CPN_EOT
	CALL	SER_WRITE_BYTE
	CALL	SER_WAIT_ACK
	RET	NC
SEP_RETRY:
	CALL	SERIAL_DRAIN_RX
	LD	A,(RETRY_CNT)
	DEC	A
	LD	(RETRY_CNT),A
	JP	NZ,SEP_TRY
	SCF
	RET

RECV_EXT_PKT:
	LD	A,3
	LD	(RETRY_CNT),A
REP_WAIT_ENQ:
	CALL	SER_READ_BYTE
	RET	C
	CP	CPN_ENQ
	JR	NZ,REP_WAIT_ENQ
	LD	A,CPN_ACK
	CALL	SER_WRITE_BYTE

	; Header: SOH, FMT(0x81), DID, SID, FNC, SIZ, HCS
	LD	C,0
	CALL	SER_READ_CKS
	RET	C
	CP	CPN_SOH
	JR	NZ,REP_NAK
	CALL	SER_READ_CKS		; FMT
	RET	C
	CP	FMT_EXT_RESP
	JR	NZ,REP_NAK
	CALL	SER_READ_CKS		; DID
	RET	C
	CALL	SER_READ_CKS		; SID
	RET	C
	CALL	SER_READ_CKS		; FNC
	RET	C
	CALL	SER_READ_CKS		; SIZ
	RET	C
	INC	A
	LD	(RX_LEN),A
	CALL	SER_READ_BYTE		; HCS
	RET	C
	ADD	A,C
	JR	NZ,REP_NAK
	LD	A,CPN_ACK
	CALL	SER_WRITE_BYTE

	; Body: STX, payload[RX_LEN], ETX, CKS, EOT
	LD	C,0
	CALL	SER_READ_CKS
	RET	C
	CP	CPN_STX
	JR	NZ,REP_NAK
	LD	HL,PKT_BUF
	LD	A,(RX_LEN)
	LD	B,A
REP_DAT:
	PUSH	HL
	PUSH	BC
	CALL	SER_READ_CKS
	LD	D,A
	LD	E,C
	POP	BC
	POP	HL
	RET	C
	LD	(HL),D
	INC	HL
	LD	C,E
	DJNZ	REP_DAT
	CALL	SER_READ_CKS		; ETX
	RET	C
	CP	CPN_ETX
	JR	NZ,REP_NAK
	CALL	SER_READ_BYTE		; CKS
	RET	C
	ADD	A,C
	JR	NZ,REP_NAK
	CALL	SER_READ_BYTE		; EOT
	RET	C
	CP	CPN_EOT
	JR	NZ,REP_NAK
	LD	A,CPN_ACK
	CALL	SER_WRITE_BYTE
	OR	A
	RET

REP_NAK:
	CALL	SERIAL_DRAIN_RX
	LD	A,CPN_NAK
	CALL	SER_WRITE_BYTE
	LD	A,(RETRY_CNT)
	DEC	A
	LD	(RETRY_CNT),A
	JP	NZ,REP_WAIT_ENQ
REP_ERR:
	SCF
	RET

SER_WRITE_CKS:
	PUSH	AF
	ADD	A,C
	LD	C,A
	POP	AF
SER_WRITE_BYTE:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	E,A
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOOUT
	CALL	CALL_HBIOS
	POP	HL
	POP	DE
	POP	BC
	RET

SER_READ_CKS:
	CALL	SER_READ_BYTE
	RET	C
	PUSH	AF
	ADD	A,C
	LD	C,A
	POP	AF
	OR	A
	RET

SER_WAIT_ACK:
	; Skip unlimited idle-high 0xFF glitches coupled onto SC131 ASCI1 RX
	CALL	SER_READ_BYTE
	RET	C
	CP	0FFH
	JR	Z,SER_WAIT_ACK
	CP	CPN_ACK
	JR	Z,SWA_OK
	SCF
	RET
SWA_OK:
	OR	A
	RET

SER_READ_BYTE:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	; Compute 50Hz ticks = min(CFG_TIMEOUT_S, 4) * 50 and fallback iter cap
	; 12,500 iters/s-unit => ~2.7s/try on 7.37MHz RC2014, ~2.2s on 18.4MHz
	LD	A,(CFG_TIMEOUT_S)
	CP	5
	JR	C,SRB_TMO_OK
	LD	A,4
SRB_TMO_OK:
	LD	B,A
	XOR	A
	LD	HL,0
	LD	DE,12500
SRB_MUL:
	ADD	A,50			; 50 ticks/sec
	ADD	HL,DE
	DJNZ	SRB_MUL
	LD	(TMO_TICKS),A
	PUSH	HL			; save fallback iteration budget
	LD	B,BF_SYSGET
	LD	C,SYSGET_TIMER
	CALL	CALL_HBIOS
	LD	A,L
	LD	(TMO_START),A
	POP	DE			; DE = bounded fallback iteration count
SRB_POLL:
	PUSH	DE
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOIST
	CALL	CALL_HBIOS
	POP	DE
	OR	A
	JR	NZ,SRB_READY
	LD	A,E
	AND	3FH
	JR	NZ,SRB_DEC
	PUSH	DE
	LD	B,BF_SYSGET
	LD	C,SYSGET_TIMER
	CALL	CALL_HBIOS
	OR	A
	JR	NZ,SRB_NO_TMR
	LD	A,(TMO_START)
	LD	B,A
	LD	A,L
	SUB	B
	JR	Z,SRB_NO_TMR
	LD	HL,TMO_TICKS
	CP	(HL)
	JR	NC,SRB_TMO_POP
	POP	DE
	LD	DE,0FFFFH		; Timer advancing: keep polling to tick
	JR	SRB_DEC
SRB_NO_TMR:
	POP	DE
SRB_DEC:
	DEC	DE
	LD	A,D
	OR	E
	JR	NZ,SRB_POLL
	JR	SRB_TIMEOUT
SRB_TMO_POP:
	POP	DE
	JR	SRB_TIMEOUT
SRB_READY:
	LD	A,(CFG_UNIT)
	LD	C,A
	LD	B,BF_CIOIN
	CALL	CALL_HBIOS
	LD	A,E
	POP	HL
	POP	DE
	POP	BC
	OR	A
	RET
SRB_TIMEOUT:
	POP	HL
	POP	DE
	POP	BC
	SCF
	RET

SERIAL_DRAIN_RX:
	LD	D,0
SDR_LP:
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
	JR	NZ,SDR_LP
	RET

;==============================================================================
; Modal & Formatting Helpers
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
	CALL	HOST_GET_KEY
	RET

FORMAT_CFG_UNIT:
	LD	HL,STR_CFG_U
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	LD	A,(CFG_UNIT)
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	LD	HL,STR_CFG_P1
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

FORMAT_CFG_SRV:
	LD	HL,STR_CFG_S
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	LD	A,(CFG_SERVER_ID)
	CALL	FMT_HEX_BYTE
	LD	HL,STR_CFG_P2
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

FORMAT_CFG_TMO:
	LD	HL,STR_CFG_T
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	LD	A,(CFG_TIMEOUT_S)
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	LD	HL,STR_CFG_P1
	CALL	COPY_STR_Z
	XOR	A
	LD	(DE),A
	RET

FORMAT_CFG_TRN:
	LD	HL,STR_CFG_M
	LD	DE,LINE_BUF
	CALL	COPY_STR_Z
	LD	A,(CFG_TRANSPORT)
	OR	A
	LD	HL,STR_TRN_AUTO
	JR	Z,FCT_CPY
	CP	1
	LD	HL,STR_TRN_HBIOS
	JR	Z,FCT_CPY
	LD	HL,STR_TRN_BDOS
FCT_CPY:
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
	CP	'9' + 1
	JR	C,FHN_PUT
	ADD	A,7
FHN_PUT:
	LD	(DE),A
	INC	DE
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
	OR	A
	RET
IHA_ERR:
	SCF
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

HOST_LOCATE_RC:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,52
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

CALL_HBIOS:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,116			; Offset +116: TRAMP_HBIOS
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

;==============================================================================
; Read-Only Strings
;==============================================================================
STR_VT_RESET:	DB	1BH,"[r",1BH,"[0m",1BH,"[2J",1BH,"[H",0
STR_VT100:	DB	"vt100"

STR_BOX_TOP:
	DB	"+------------------------------------------------+",0
STR_MSG_TITLE:
	DB	"|             SE - Remote BASH Term              |",0
STR_BOX_KEY:
	DB	"|           Press any key to continue            |",0

STR_LOG_TITLE:
	DB	"|          SE - Remote BASH Shell Login          |",0
STR_LOG_USR:
	DB	"|   User : [                ]                    |",0
STR_LOG_PWD:
	DB	"|   Pass : [                        ]            |",0
STR_LOG_FTR:
	DB	"|    [Tab]=Field   [Enter]=Login   [ESC]=Exit    |",0

STR_ESC_TITLE:
	DB	"|         Remote Terminal Menu (Ctrl+])          |",0
STR_ESC_L1:
	DB	"|   [Q]   Disconnect and return to SE.COM        |",0
STR_ESC_L2:
	DB	"|   [D]   Logout and return to Login prompt      |",0
STR_ESC_L3:
	DB	"|   []]   Send literal Ctrl+]   [R] Resize PTY   |",0
STR_ESC_L4:
	DB	"|   [ESC] / [Enter] Resume terminal session      |",0

STR_ABT_TITLE:
	DB	"|             About TERM.PRL v"
	INCLUDE	"ver_gen/ver_term.inc"
	DB	"             |", 0
STR_ABT_L1:
	DB	"|   Authenticated Remote BASH Terminal Client    |",0
STR_ABT_L2:
	DB	"|   CP/NET-TERM v1.0 (DRI FMT 0x80 / 0x81)       |",0
STR_ABT_L3:
	DB	"|   HBIOS UART 1 & BDOS 66/67 - Ctrl+] Escape    |",0

STR_CFG_TITLE:
	DB	"|             TERM.PRL Configuration             |",0
STR_CFG_U:
	DB	"|   [U] HBIOS Char Unit (1..7): [ ",0
STR_CFG_S:
	DB	"|   [S] CP/NET Server ID (DID): [ ",0
STR_CFG_T:
	DB	"|   [T] Serial Timeout (1..5s): [ ",0
STR_CFG_M:
	DB	"|   [M] Transport Mode        : [ ",0
STR_CFG_P1:
	DB	" ]            |",0
STR_CFG_P2:
	DB	"h ]          |",0
STR_TRN_AUTO:
	DB	"AUTO  ]        |",0
STR_TRN_HBIOS:
	DB	"HBIOS ]        |",0
STR_TRN_BDOS:
	DB	"BDOS66]        |",0
STR_CFG_KEYS:
	DB	"|    Press [U/S/T/M] to change, [ESC] to exit    |",0

STR_ERR_RES:
	DB	"|  CP/NET resident: set Transport to AUTO/BDOS66 |",0
STR_ERR_NOBD:
	DB	"|  BDOS 66/67 requires resident CPNETLDR         |",0
STR_ERR_UART:
	DB	"|  Configured HBIOS Char Unit is not available   |",0
STR_ERR_CONN:
	DB	"|  Host CP/NET-TERM server unreachable           |",0
STR_ERR_DIS:
	DB	"|  Host shell disabled (start --enable-shell)    |",0
STR_ERR_AUTH:
	DB	"|  Authentication failed - invalid credentials   |",0
STR_ERR_LOCK:
	DB	"|  Login temporarily locked (too many failures)  |",0
STR_ERR_LOST:
	DB	"|  Connection to host shell lost (timeout)       |",0
STR_MSG_EOF:
	DB	"|  Remote BASH session exited cleanly            |",0

;==============================================================================
; Uninitialized BSS (Zero Binary Footprint, Defined via EQU)
;==============================================================================
BSS_START:
HOST_API_PTR	EQU	BSS_START		; 2B
HOST_COLS	EQU	BSS_START + 2		; 1B
HOST_ROWS	EQU	BSS_START + 3		; 1B
MODAL_ROW	EQU	BSS_START + 4		; 1B
MODAL_COL	EQU	BSS_START + 5		; 1B
USR_ROW		EQU	BSS_START + 6		; 1B
PWD_ROW		EQU	BSS_START + 7		; 1B
CUR_FIELD	EQU	BSS_START + 8		; 1B
USE_BDOS_NET	EQU	BSS_START + 9		; 1B
SESS_ID		EQU	BSS_START + 10		; 1B
RPC_FNC		EQU	BSS_START + 11		; 1B
RPC_LEN		EQU	BSS_START + 12		; 1B
RX_LEN		EQU	BSS_START + 13		; 1B
RETRY_CNT	EQU	BSS_START + 14		; 1B
TMO_START	EQU	BSS_START + 15		; 1B
TMO_TICKS	EQU	BSS_START + 16		; 1B
IDLE_T0		EQU	BSS_START + 17		; 1B
TX_LEN		EQU	BSS_START + 18		; 1B
IO_FLAGS	EQU	BSS_START + 19		; 1B
IO_RXLEN	EQU	BSS_START + 20		; 1B
PENDING_LIT_ESC	EQU	BSS_START + 21		; 1B
USER_LEN	EQU	BSS_START + 22		; 1B
PASS_LEN	EQU	BSS_START + 23		; 1B
NONCE_BUF	EQU	BSS_START + 24		; 16B
USER_BUF	EQU	BSS_START + 40		; 17B
PASS_BUF	EQU	BSS_START + 57		; 25B
TX_BUF		EQU	BSS_START + 82		; 34B
LINE_BUF	EQU	BSS_START + 116		; 64B
PKT_BUF		EQU	BSS_START + 180		; 256B
BSS_END		EQU	PKT_BUF + 256
BSS_SIZE	EQU	BSS_END - BSS_START	; 436 bytes
