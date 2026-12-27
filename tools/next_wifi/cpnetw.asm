;==============================================================================
; CPNETW.ASM - Encrypted CP/NET 1.2 WiFi File Client for ZX Spectrum Next CP/M
;
; Standalone CP/M transient utility (CPNETW.COM) operating over an active
; NEXTWIFI.COM CP/NET-SEC v2.0 tunnel (ChaCha20 + HMAC-SHA256, FNC_SEC_BDOS).
; Shares the 64-byte volatile "GIT2" session cache at ((0x0007)-9)*256 + 0xC0
; with NEXTWIFI.COM, GITNEXT.COM, and CPNETW.PRL.
;
; Usage:
;   CPNETW LS [pattern]         List remote directories and files
;   CPNETW PWD                  Show current remote directory
;   CPNETW CD <dir|..|/>        Change remote directory
;   CPNETW GET <remote> [local] Download file from encrypted WiFi host
;   CPNETW PUT <local> [remote] Upload local CP/M file to WiFi host
;   CPNETW DEL <remote>         Delete remote file
;   CPNETW REN <old> <new>      Rename remote file
;   CPNETW STATUS               Show active encrypted session & Host ID
;   CPNETW -I                   Interactive encrypted CP/NET shell
;==============================================================================

	ORG	0100H

BDOS		EQU	0005H
CMD_TAIL	EQU	0080H
DEF_DMA		EQU	0080H

;==============================================================================
; Entry Point
;==============================================================================
START:
	LD	(SAVED_SP),SP
	LD	SP,LOCAL_STACK

	XOR	A
	LD	(INTER_MODE),A
	LD	(USER_ABORT),A
	LD	(HAS_SUBDIR),A
	LD	(SESS_LOADED),A

	; Copy CP/M command tail before any BDOS DMA overwrites 0080H
	CALL	COPY_CMD_TAIL

	; Select Next ESP-01 UART without altering prescaler from NEXTWIFI
	CALL	NEXT_UART_SELECT_ESP

	; Check if empty command tail -> show usage
	LD	HL,CMD_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JP	Z,SHOW_USAGE

	; Check -I / --INTERACTIVE
	LD	A,(HL)
	CP	'-'
	JR	NZ,ST_ONESHOT
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'I'
	JR	NZ,ST_ONESHOT
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,ENTER_INTER
	CP	' '
	JR	Z,ENTER_INTER

ST_ONESHOT:
	CALL	ENSURE_SESSION
	JP	C,EXIT_CLEAN
	LD	HL,CMD_BUF
	CALL	EXEC_LINE
	CALL	SAVE_IF_LOADED
	JP	EXIT_CLEAN

ENTER_INTER:
	CALL	ENSURE_SESSION
	JP	C,EXIT_CLEAN
	LD	A,1
	LD	(INTER_MODE),A
	LD	DE,MSG_BANNER
	CALL	PRINT_Z
	CALL	CMD_STATUS_FP

INTER_LOOP:
	XOR	A
	LD	(USER_ABORT),A
	LD	DE,MSG_PROMPT
	CALL	PRINT_Z
	CALL	READ_CON_LINE
	JR	C,INTER_DONE
	LD	HL,CMD_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	Z,INTER_LOOP
	; Check EXIT / QUIT
	LD	DE,KW_EXIT
	CALL	MATCH_WORD
	JR	Z,INTER_DONE
	LD	HL,CMD_BUF
	CALL	SKIP_WS
	LD	DE,KW_QUIT
	CALL	MATCH_WORD
	JR	Z,INTER_DONE
	LD	HL,CMD_BUF
	CALL	EXEC_LINE
	CALL	SAVE_IF_LOADED
	JR	INTER_LOOP

INTER_DONE:
	CALL	SAVE_IF_LOADED
	JP	EXIT_CLEAN

;------------------------------------------------------------------------------
; ENSURE_SESSION: Load "GIT2" encrypted session cache and run encrypted LOGIN
;------------------------------------------------------------------------------
ENSURE_SESSION:
	CALL	NW_LOAD_SESSION
	JR	NC,ES_LOADED
	LD	DE,MSG_NO_SES
	CALL	PRINT_Z
	SCF
	RET
ES_LOADED:
	LD	A,1
	LD	(SESS_LOADED),A
	CALL	NEXT_UART_DRAIN_RX
	; Encrypted FNC_LOGIN (64) + FNC_SELDSK (14) + FNC_EXT_PROBE (0x80)
	LD	HL,STR_PASSWORD
	LD	B,8
	LD	A,FNC_LOGIN
	CALL	NW_SEC_BDOS_RPC
	JR	C,ES_COMM_ERR
	XOR	A
	LD	(BDOS_REQ_BUF),A
	LD	HL,BDOS_REQ_BUF
	LD	B,1
	LD	A,FNC_SELDSK
	CALL	NW_SEC_BDOS_RPC
	JR	C,ES_COMM_ERR
	XOR	A
	LD	(BDOS_REQ_BUF),A
	LD	HL,BDOS_REQ_BUF
	LD	B,1
	LD	A,FNC_EXT_PROBE
	CALL	NW_SEC_BDOS_RPC
	JR	C,ES_OK
	LD	A,(HL)
	OR	A
	JR	NZ,ES_OK
	LD	A,1
	LD	(HAS_SUBDIR),A
ES_OK:
	CALL	NW_SAVE_SESSION
	OR	A
	RET
ES_COMM_ERR:
	LD	DE,MSG_COMM_ERR
	CALL	PRINT_Z
	SCF
	RET

SAVE_IF_LOADED:
	LD	A,(SESS_LOADED)
	OR	A
	RET	Z
	JP	NW_SAVE_SESSION

;------------------------------------------------------------------------------
; EXEC_LINE: Parse and dispatch command at HL
;------------------------------------------------------------------------------
EXEC_LINE:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z
	LD	DE,KW_LS
	CALL	MATCH_WORD
	JP	Z,CMD_LS
	LD	DE,KW_DIR
	CALL	MATCH_WORD
	JP	Z,CMD_LS
	LD	DE,KW_PWD
	CALL	MATCH_WORD
	JP	Z,CMD_PWD
	LD	DE,KW_CD
	CALL	MATCH_WORD
	JP	Z,CMD_CD
	LD	DE,KW_GET
	CALL	MATCH_WORD
	JP	Z,CMD_GET
	LD	DE,KW_PUT
	CALL	MATCH_WORD
	JP	Z,CMD_PUT
	LD	DE,KW_DEL
	CALL	MATCH_WORD
	JP	Z,CMD_DEL
	LD	DE,KW_REN
	CALL	MATCH_WORD
	JP	Z,CMD_REN
	LD	DE,KW_STATUS
	CALL	MATCH_WORD
	JP	Z,CMD_STATUS
	LD	DE,KW_HELP
	CALL	MATCH_WORD
	JP	Z,CMD_HELP
	LD	DE,MSG_BAD_CMD
	JP	PRINT_Z

CMD_HELP:
	LD	DE,MSG_USAGE
	JP	PRINT_Z

SHOW_USAGE:
	LD	DE,MSG_USAGE
	CALL	PRINT_Z
	JP	EXIT_CLEAN

;------------------------------------------------------------------------------
; CMD_STATUS: Print active Host ID TOFU fingerprint, session ID, and PWD
;------------------------------------------------------------------------------
CMD_STATUS:
	CALL	CMD_STATUS_FP
	JP	CMD_PWD

CMD_STATUS_FP:
	LD	DE,MSG_STAT_HD
	CALL	PRINT_Z
	LD	A,(SESS_ID)
	CALL	PRINT_HEX8
	LD	DE,MSG_STAT_FP
	CALL	PRINT_Z
	LD	DE,FMT_BUF
	CALL	SEC_FMT_HOST_FP
	LD	DE,FMT_BUF
	CALL	PRINT_Z
	JP	PRINT_CRLF

;------------------------------------------------------------------------------
; CMD_PWD: Query and display remote working directory (FNC_EXT_GETCWD)
;------------------------------------------------------------------------------
CMD_PWD:
	XOR	A
	LD	(BDOS_REQ_BUF),A
	LD	HL,BDOS_REQ_BUF
	LD	B,1
	LD	A,FNC_EXT_GETCWD
	CALL	NW_SEC_BDOS_RPC
	JP	C,PRINT_COMM_ERR
	LD	A,(HL)
	OR	A
	JP	NZ,PRINT_HOST_ERR
	INC	HL
	EX	DE,HL
	CALL	PRINT_Z
	JP	PRINT_CRLF

;------------------------------------------------------------------------------
; CMD_CD: Change remote directory (HL -> argument)
;------------------------------------------------------------------------------
CMD_CD:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	NZ,CCD_ARG
	; Default CD with no arg -> "/"
	LD	HL,STR_SLASH
CCD_ARG:
	LD	DE,BDOS_REQ_BUF
	LD	B,0
CCD_CPY:
	LD	A,(HL)
	OR	A
	JR	Z,CCD_TERM
	CP	' '
	JR	Z,CCD_TERM
	LD	(DE),A
	INC	HL
	INC	DE
	INC	B
	LD	A,B
	CP	30
	JR	C,CCD_CPY
CCD_TERM:
	XOR	A
	LD	(DE),A
	INC	B
	LD	HL,BDOS_REQ_BUF
	LD	A,FNC_EXT_CHDIR
	CALL	NW_SEC_BDOS_RPC
	JP	C,PRINT_COMM_ERR
	LD	A,(HL)
	OR	A
	JR	Z,CCD_OK
	LD	DE,MSG_CD_ERR
	JP	PRINT_Z
CCD_OK:
	JP	CMD_PWD

;------------------------------------------------------------------------------
; CMD_LS: List remote subdirectories and matching 8.3 files
; Input: HL -> optional wildcard pattern
;------------------------------------------------------------------------------
CMD_LS:
	PUSH	HL
	LD	DE,MSG_DIR_HDR
	CALL	PRINT_Z
	CALL	CMD_PWD
	POP	HL
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	NZ,CLS_PAT
	; Default pattern "*.*" -> 11 '?' chars
	LD	HL,WORK_FCB
	CALL	ZERO_FCB
	LD	HL,WORK_FCB + 1
	LD	B,11
CLS_Q:
	LD	(HL),'?'
	INC	HL
	DJNZ	CLS_Q
	JR	CLS_DIRS
CLS_PAT:
	LD	DE,WORK_FCB
	CALL	PARSE_83_PAT
	JR	NC,CLS_DIRS
	LD	DE,MSG_BAD_NAME
	JP	PRINT_Z

CLS_DIRS:
	; List subdirectories via FNC_EXT_LISTDIR (0x83) if supported
	LD	A,(HAS_SUBDIR)
	OR	A
	JR	Z,CLS_FILES
	XOR	A
	LD	(DIR_START),A
CLS_DIR_LP:
	LD	A,(DIR_START)
	LD	(BDOS_REQ_BUF),A
	LD	HL,BDOS_REQ_BUF
	LD	B,1
	LD	A,FNC_EXT_LISTDIR
	CALL	NW_SEC_BDOS_RPC
	JR	C,CLS_FILES
	LD	A,(HL)
	OR	A
	JR	NZ,CLS_FILES
	INC	HL
	LD	A,(HL)			; count
	OR	A
	JR	Z,CLS_FILES
	LD	B,A
	INC	HL
CLS_D_PR:
	PUSH	BC
	PUSH	HL
	LD	DE,MSG_DIR_TAG
	CALL	PRINT_Z
	POP	HL
	PUSH	HL
	CALL	PRINT_FCB11
	CALL	PRINT_CRLF
	POP	HL
	LD	DE,11
	ADD	HL,DE
	POP	BC
	DJNZ	CLS_D_PR
	LD	A,(DIR_START)
	ADD	A,16
	LD	(DIR_START),A
	JR	CLS_DIR_LP

CLS_FILES:
	; Send FNC_SFIRST: [disk=0, user=0, WORK_FCB(36)]
	LD	HL,BDOS_REQ_BUF
	XOR	A
	LD	(HL),A
	INC	HL
	LD	(HL),A
	INC	HL
	EX	DE,HL
	LD	HL,WORK_FCB
	LD	BC,36
	LDIR
	LD	HL,BDOS_REQ_BUF
	LD	B,38
	LD	A,FNC_SFIRST
	CALL	NW_SEC_BDOS_RPC
	JP	C,PRINT_COMM_ERR
	XOR	A
	LD	(FILE_CNT),A
CLS_F_LP:
	LD	A,(HL)
	CP	0FFH
	JR	Z,CLS_DONE
	; HL+1..HL+32 is 32-byte CP/M dirent: +1..+11 name11, +15 RC
	PUSH	HL
	LD	DE,MSG_FIL_SPC
	CALL	PRINT_Z
	POP	HL
	PUSH	HL
	INC	HL
	INC	HL			; HL -> name11
	CALL	PRINT_FCB11
	LD	DE,MSG_REC_PRE
	CALL	PRINT_Z
	POP	HL
	LD	DE,16			; +1(err)+15(RC)
	ADD	HL,DE
	LD	A,(HL)
	CALL	PRINT_DEC8
	LD	DE,MSG_REC_SFX
	CALL	PRINT_Z
	LD	HL,FILE_CNT
	INC	(HL)
	; Fetch next match via FNC_SNEXT
	XOR	A
	LD	(BDOS_REQ_BUF),A
	LD	HL,BDOS_REQ_BUF
	LD	B,1
	LD	A,FNC_SNEXT
	CALL	NW_SEC_BDOS_RPC
	JP	C,PRINT_COMM_ERR
	JR	CLS_F_LP

CLS_DONE:
	LD	A,(FILE_CNT)
	CALL	PRINT_DEC8
	LD	DE,MSG_FILES_TOT
	JP	PRINT_Z

;------------------------------------------------------------------------------
; CMD_GET: Download remote file to local CP/M disk
; Syntax: GET <remote> [local]
;------------------------------------------------------------------------------
CMD_GET:
	CALL	PARSE_TWO_ARGS
	JP	C,PRINT_BAD_NAME
	; Remote FCB in WORK_FCB, Local FCB in LOC_FCB
	CALL	BUILD_USER_FCB_REQ
	LD	HL,BDOS_REQ_BUF
	LD	B,37
	LD	A,FNC_OPEN
	CALL	NW_SEC_BDOS_RPC
	JP	C,PRINT_COMM_ERR
	LD	A,(HL)
	CP	0FFH
	JR	NZ,CGT_OPEN_OK
	LD	DE,MSG_NOT_FOUND
	JP	PRINT_Z
CGT_OPEN_OK:
	; Save server-returned FCB into WORK_FCB
	INC	HL
	LD	DE,WORK_FCB
	LD	BC,36
	LDIR
	; Delete existing local file and create fresh local file
	LD	DE,LOC_FCB
	LD	C,19			; BDOS Delete
	CALL	BDOS
	LD	DE,LOC_FCB
	LD	C,22			; BDOS Make
	CALL	BDOS
	CP	0FFH
	JR	NZ,CGT_LOOP_INIT
	LD	DE,MSG_LOC_ERR
	JP	PRINT_Z

CGT_LOOP_INIT:
	LD	HL,0
	LD	(REC_COUNT),HL
CGT_LP:
	CALL	NW_CHECK_ABORT
	JR	C,CGT_ABORT
	CALL	BUILD_USER_FCB_REQ
	LD	HL,BDOS_REQ_BUF
	LD	B,37
	LD	A,FNC_READSEQ
	CALL	NW_SEC_BDOS_RPC
	JP	C,CGT_ERR_CLOSE
	LD	A,(HL)
	CP	01H			; EOF
	JR	Z,CGT_EOF
	OR	A
	JR	NZ,CGT_ERR_CLOSE
	; Copy updated FCB (HL+1..+36) -> WORK_FCB
	PUSH	HL
	INC	HL
	LD	DE,WORK_FCB
	LD	BC,36
	LDIR
	; Copy 128B record (HL now points at data) -> LOC_DMA
	LD	DE,LOC_DMA
	LD	BC,128
	LDIR
	POP	HL
	; Write 128B record to local CP/M file
	LD	DE,LOC_DMA
	LD	C,26			; BDOS Set DMA
	CALL	BDOS
	LD	DE,LOC_FCB
	LD	C,21			; BDOS Write Seq
	CALL	BDOS
	OR	A
	JR	NZ,CGT_DISK_FULL
	LD	HL,(REC_COUNT)
	INC	HL
	LD	(REC_COUNT),HL
	JR	CGT_LP

CGT_EOF:
	LD	DE,LOC_FCB
	LD	C,16			; BDOS Close
	CALL	BDOS
	CALL	BUILD_USER_FCB_REQ
	LD	HL,BDOS_REQ_BUF
	LD	B,37
	LD	A,FNC_CLOSE
	CALL	NW_SEC_BDOS_RPC
	LD	DE,MSG_GET_OK
	CALL	PRINT_Z
	LD	HL,(REC_COUNT)
	CALL	PRINT_DEC16
	LD	DE,MSG_REC_SFX
	JP	PRINT_Z

CGT_ABORT:
	LD	DE,LOC_FCB
	LD	C,16
	CALL	BDOS
	LD	DE,MSG_ABORTED
	JP	PRINT_Z
CGT_DISK_FULL:
	LD	DE,LOC_FCB
	LD	C,16
	CALL	BDOS
	LD	DE,MSG_LOC_ERR
	JP	PRINT_Z
CGT_ERR_CLOSE:
	LD	DE,LOC_FCB
	LD	C,16
	CALL	BDOS
	JP	PRINT_COMM_ERR

;------------------------------------------------------------------------------
; CMD_PUT: Upload local CP/M file to encrypted WiFi host
; Syntax: PUT <local> [remote]
;------------------------------------------------------------------------------
CMD_PUT:
	; Parse arg1 -> LOC_FCB, optional arg2 -> WORK_FCB (else same)
	CALL	PARSE_PUT_ARGS
	JP	C,PRINT_BAD_NAME
	LD	DE,LOC_FCB
	LD	C,15			; BDOS Open local
	CALL	BDOS
	CP	0FFH
	JR	NZ,CPT_LOC_OK
	LD	DE,MSG_LOC_404
	JP	PRINT_Z
CPT_LOC_OK:
	; Delete remote if exists, then FNC_MAKE
	CALL	BUILD_USER_FCB_REQ
	LD	HL,BDOS_REQ_BUF
	LD	B,37
	LD	A,FNC_DELETE
	CALL	NW_SEC_BDOS_RPC
	CALL	BUILD_USER_FCB_REQ
	LD	HL,BDOS_REQ_BUF
	LD	B,37
	LD	A,FNC_MAKE
	CALL	NW_SEC_BDOS_RPC
	JP	C,CPT_ERR
	LD	A,(HL)
	CP	0FFH
	JR	NZ,CPT_MK_OK
	LD	DE,MSG_HOST_ERR
	CALL	PRINT_Z
	JP	CPT_CLOSE_LOC
CPT_MK_OK:
	INC	HL
	LD	DE,WORK_FCB
	LD	BC,36
	LDIR
	LD	HL,0
	LD	(REC_COUNT),HL
CPT_LP:
	CALL	NW_CHECK_ABORT
	JR	C,CPT_ABORT
	LD	DE,LOC_DMA
	LD	C,26
	CALL	BDOS
	LD	DE,LOC_FCB
	LD	C,20			; BDOS Read Seq
	CALL	BDOS
	OR	A
	JR	NZ,CPT_EOF
	; Build [user=0, WORK_FCB(36), LOC_DMA(128)] = 165B
	CALL	BUILD_USER_FCB_REQ
	LD	HL,LOC_DMA
	LD	DE,BDOS_REQ_BUF + 37
	LD	BC,128
	LDIR
	LD	HL,BDOS_REQ_BUF
	LD	B,165
	LD	A,FNC_WRITESEQ
	CALL	NW_SEC_BDOS_RPC
	JP	C,CPT_ERR
	LD	A,(HL)
	OR	A
	JR	NZ,CPT_ERR
	INC	HL
	LD	DE,WORK_FCB
	LD	BC,36
	LDIR
	LD	HL,(REC_COUNT)
	INC	HL
	LD	(REC_COUNT),HL
	JR	CPT_LP

CPT_EOF:
	LD	DE,LOC_FCB
	LD	C,16
	CALL	BDOS
	CALL	BUILD_USER_FCB_REQ
	LD	HL,BDOS_REQ_BUF
	LD	B,37
	LD	A,FNC_CLOSE
	CALL	NW_SEC_BDOS_RPC
	LD	DE,MSG_PUT_OK
	CALL	PRINT_Z
	LD	HL,(REC_COUNT)
	CALL	PRINT_DEC16
	LD	DE,MSG_REC_SFX
	JP	PRINT_Z

CPT_ABORT:
	LD	DE,MSG_ABORTED
	CALL	PRINT_Z
	JR	CPT_CLOSE_LOC
CPT_ERR:
	CALL	PRINT_COMM_ERR
CPT_CLOSE_LOC:
	LD	DE,LOC_FCB
	LD	C,16
	JP	BDOS

;------------------------------------------------------------------------------
; CMD_DEL: Delete remote file (FNC_DELETE)
;------------------------------------------------------------------------------
CMD_DEL:
	CALL	SKIP_WS
	LD	DE,WORK_FCB
	CALL	PARSE_83_PAT
	JP	C,PRINT_BAD_NAME
	CALL	BUILD_USER_FCB_REQ
	LD	HL,BDOS_REQ_BUF
	LD	B,37
	LD	A,FNC_DELETE
	CALL	NW_SEC_BDOS_RPC
	JP	C,PRINT_COMM_ERR
	LD	A,(HL)
	OR	A
	JR	NZ,CDL_404
	LD	DE,MSG_DEL_OK
	JP	PRINT_Z
CDL_404:
	LD	DE,MSG_NOT_FOUND
	JP	PRINT_Z

;------------------------------------------------------------------------------
; CMD_REN: Rename remote file (FNC_RENAME: old in FCB+1..11, new in FCB+17..27)
;------------------------------------------------------------------------------
CMD_REN:
	CALL	PARSE_TWO_ARGS
	JP	C,PRINT_BAD_NAME
	; Copy LOC_FCB+1..11 into WORK_FCB+17..27
	LD	HL,LOC_FCB + 1
	LD	DE,WORK_FCB + 17
	LD	BC,11
	LDIR
	CALL	BUILD_USER_FCB_REQ
	LD	HL,BDOS_REQ_BUF
	LD	B,37
	LD	A,FNC_RENAME
	CALL	NW_SEC_BDOS_RPC
	JP	C,PRINT_COMM_ERR
	LD	A,(HL)
	OR	A
	JR	NZ,CRN_ERR
	LD	DE,MSG_REN_OK
	JP	PRINT_Z
CRN_ERR:
	LD	DE,MSG_HOST_ERR
	JP	PRINT_Z

;------------------------------------------------------------------------------
; Argument & FCB Helpers
;------------------------------------------------------------------------------
BUILD_USER_FCB_REQ:
	XOR	A
	LD	(BDOS_REQ_BUF),A
	LD	HL,WORK_FCB
	LD	DE,BDOS_REQ_BUF + 1
	LD	BC,36
	LDIR
	RET

; PARSE_TWO_ARGS: arg1 -> WORK_FCB, optional arg2 -> LOC_FCB (default = arg1)
PARSE_TWO_ARGS:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	Z,PTA_BAD
	LD	DE,WORK_FCB
	CALL	PARSE_83_NO_WILD
	RET	C
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	NZ,PTA_ARG2
	LD	HL,WORK_FCB
	LD	DE,LOC_FCB
	LD	BC,36
	LDIR
	OR	A
	RET
PTA_ARG2:
	LD	DE,LOC_FCB
	JP	PARSE_83_NO_WILD
PTA_BAD:
	SCF
	RET

; PARSE_PUT_ARGS: arg1 -> LOC_FCB, optional arg2 -> WORK_FCB (default = arg1)
PARSE_PUT_ARGS:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	Z,PTA_BAD
	LD	DE,LOC_FCB
	CALL	PARSE_83_NO_WILD
	RET	C
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	NZ,PPA_ARG2
	LD	HL,LOC_FCB
	LD	DE,WORK_FCB
	LD	BC,36
	LDIR
	OR	A
	RET
PPA_ARG2:
	LD	DE,WORK_FCB
	JP	PARSE_83_NO_WILD

ZERO_FCB:
	PUSH	HL
	LD	B,36
	XOR	A
ZFB_LP:
	LD	(HL),A
	INC	HL
	DJNZ	ZFB_LP
	POP	HL
	PUSH	HL
	INC	HL
	LD	B,11
ZFB_SP:
	LD	(HL),' '
	INC	HL
	DJNZ	ZFB_SP
	POP	HL
	RET

; PARSE_83_NO_WILD / PARSE_83_PAT: HL = token ptr, DE = 36B FCB
; Advances HL past token. CY=1 on invalid/empty name.
PARSE_83_NO_WILD:
	XOR	A
	JR	P83_GO
PARSE_83_PAT:
	LD	A,1
P83_GO:
	LD	(P83_WILD),A
	PUSH	DE
	EX	DE,HL
	CALL	ZERO_FCB
	EX	DE,HL
	POP	DE
	; Optional drive prefix "A:" .. "P:"
	LD	A,(HL)
	OR	A
	JP	Z,P83_ERR
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	':'
	JR	NZ,P83_NAME
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'A'
	JP	C,P83_ERR
	CP	'P'+1
	JP	NC,P83_ERR
	SUB	'A' - 1
	LD	(DE),A
	INC	HL
	INC	HL
P83_NAME:
	PUSH	DE
	INC	DE			; DE = FCB+1 (name)
	LD	B,8
	LD	C,0			; chars seen
P83_N_LP:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE_POP
	CP	' '
	JR	Z,P83_DONE_POP
	CP	'.'
	JR	Z,P83_EXT_START
	CP	'*'
	JR	Z,P83_N_STAR
	CALL	TO_UPPER
	LD	(DE),A
	INC	DE
	INC	HL
	INC	C
	DJNZ	P83_N_LP
	; Skip excess name chars until '.', space, or NUL
P83_N_SK:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE_POP
	CP	' '
	JR	Z,P83_DONE_POP
	CP	'.'
	JR	Z,P83_EXT_START
	INC	HL
	JR	P83_N_SK
P83_N_STAR:
	LD	A,(P83_WILD)
	OR	A
	JR	Z,P83_ERR_POP
	INC	HL
	INC	C
P83_NS_F:
	LD	(DE),'?'
	INC	DE
	DJNZ	P83_NS_F
	JR	P83_N_SK
P83_EXT_START:
	INC	HL			; skip '.'
	POP	DE
	PUSH	DE
	LD	A,E
	ADD	A,9
	LD	E,A
	JR	NC,P83_E_OK
	INC	D
P83_E_OK:
	LD	B,3
P83_E_LP:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE_POP
	CP	' '
	JR	Z,P83_DONE_POP
	CP	'*'
	JR	Z,P83_E_STAR
	CALL	TO_UPPER
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	P83_E_LP
P83_E_SK:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE_POP
	CP	' '
	JR	Z,P83_DONE_POP
	INC	HL
	JR	P83_E_SK
P83_E_STAR:
	LD	A,(P83_WILD)
	OR	A
	JR	Z,P83_ERR_POP
	INC	HL
P83_ES_F:
	LD	(DE),'?'
	INC	DE
	DJNZ	P83_ES_F
	JR	P83_E_SK
P83_DONE_POP:
	POP	DE
	LD	A,C
	OR	A
	JR	Z,P83_ERR
	OR	A
	RET
P83_ERR_POP:
	POP	DE
P83_ERR:
	SCF
	RET

;------------------------------------------------------------------------------
; Console & String Helpers
;------------------------------------------------------------------------------
NW_CHECK_ABORT:
	LD	A,(USER_ABORT)
	OR	A
	JR	NZ,NCA_YES
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	C,6
	LD	E,0FFH
	CALL	BDOS
	POP	HL
	POP	DE
	POP	BC
	CP	03H
	JR	Z,NCA_SET
	CP	1BH
	JR	Z,NCA_SET
	OR	A
	RET
NCA_SET:
	LD	A,1
	LD	(USER_ABORT),A
NCA_YES:
	SCF
	RET

COPY_CMD_TAIL:
	LD	HL,CMD_TAIL
	LD	A,(HL)
	INC	HL
	CP	126
	JR	C,CCT_OK
	LD	A,126
CCT_OK:
	LD	DE,CMD_BUF
	OR	A
	JR	Z,CCT_TERM
	LD	B,A
CCT_LP:
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	CCT_LP
CCT_TERM:
	XOR	A
	LD	(DE),A
	RET

READ_CON_LINE:
	LD	HL,CON_LINE_BUF
	LD	(HL),120
	EX	DE,HL
	LD	C,10			; BDOS Read Console Buffer
	CALL	BDOS
	CALL	PRINT_CRLF
	LD	A,(CON_LINE_BUF + 1)
	LD	DE,CMD_BUF
	OR	A
	JR	Z,RCL_TERM
	LD	HL,CON_LINE_BUF + 2
	LD	B,A
RCL_CP:
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	RCL_CP
RCL_TERM:
	XOR	A
	LD	(DE),A
	OR	A
	RET

SKIP_WS:
	LD	A,(HL)
	CP	' '
	JR	Z,SWS_N
	CP	09H
	RET	NZ
SWS_N:
	INC	HL
	JR	SKIP_WS

TO_UPPER:
	CP	'a'
	RET	C
	CP	'z'+1
	RET	NC
	SUB	20H
	RET

; MATCH_WORD: Compare word at HL (case-insensitive) with NUL-terminated DE.
; On Z: HL advances past word. On NZ: HL preserved.
MATCH_WORD:
	PUSH	HL
MW_LP:
	LD	A,(DE)
	OR	A
	JR	Z,MW_END
	LD	B,A
	LD	A,(HL)
	CALL	TO_UPPER
	CP	B
	JR	NZ,MW_NO
	INC	HL
	INC	DE
	JR	MW_LP
MW_END:
	LD	A,(HL)
	OR	A
	JR	Z,MW_YES
	CP	' '
	JR	Z,MW_YES
	CP	09H
	JR	Z,MW_YES
MW_NO:
	POP	HL
	OR	1
	RET
MW_YES:
	POP	BC			; discard saved HL
	XOR	A
	RET

PRINT_FCB11:
	; HL -> 11-byte FCB name+ext
	PUSH	HL
	LD	B,8
PF11_N:
	LD	A,(HL)
	AND	7FH
	CP	' '
	JR	Z,PF11_NS
	CALL	CON_PUTC
PF11_NS:
	INC	HL
	DJNZ	PF11_N
	POP	HL
	LD	DE,8
	ADD	HL,DE
	LD	A,(HL)
	AND	7FH
	CP	' '
	RET	Z
	LD	A,'.'
	CALL	CON_PUTC
	LD	B,3
PF11_E:
	LD	A,(HL)
	AND	7FH
	CP	' '
	RET	Z
	CALL	CON_PUTC
	INC	HL
	DJNZ	PF11_E
	RET

PRINT_COMM_ERR:
	LD	DE,MSG_COMM_ERR
	JP	PRINT_Z
PRINT_HOST_ERR:
	LD	DE,MSG_HOST_ERR
	JP	PRINT_Z
PRINT_BAD_NAME:
	LD	DE,MSG_BAD_NAME
	JP	PRINT_Z

PRINT_Z:
	LD	A,(DE)
	OR	A
	RET	Z
	CALL	CON_PUTC
	INC	DE
	JR	PRINT_Z

PRINT_CRLF:
	LD	A,0DH
	CALL	CON_PUTC
	LD	A,0AH
CON_PUTC:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	E,A
	LD	C,2
	CALL	BDOS
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

PRINT_HEX8:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	PH_NIB
	POP	AF
PH_NIB:
	AND	0FH
	ADD	A,'0'
	CP	'9'+1
	JR	C,PH_OUT
	ADD	A,7
PH_OUT:
	JP	CON_PUTC

PRINT_DEC8:
	LD	L,A
	LD	H,0
PRINT_DEC16:
	LD	DE,FMT_BUF
	LD	BC,10000
	CALL	PD_DIG
	LD	BC,1000
	CALL	PD_DIG
	LD	BC,100
	CALL	PD_DIG
	LD	BC,10
	CALL	PD_DIG
	LD	A,L
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	LD	DE,FMT_BUF
PD_SKIP0:
	LD	A,(DE)
	CP	'0'
	JR	NZ,PD_PR
	INC	DE
	LD	A,(DE)
	OR	A
	JR	NZ,PD_SKIP0
	DEC	DE
PD_PR:
	JP	PRINT_Z
PD_DIG:
	LD	A,'0'-1
PD_SUB:
	INC	A
	OR	A
	SBC	HL,BC
	JR	NC,PD_SUB
	ADD	HL,BC
	LD	(DE),A
	INC	DE
	RET

EXIT_CLEAN:
	LD	SP,(SAVED_SP)
	RET

;==============================================================================
; Shared Next ESP-01 UART + CP/NET-SEC v2.0 Symmetric Crypto
;==============================================================================
	INCLUDE	"tools/next_wifi/next_uart.inc"
	INCLUDE	"tools/cpnet_crypto/cpnet_crypto.inc"

;==============================================================================
; Constants & Messages
;==============================================================================
CFG_SERVER_ID:	DB	00H
CFG_CLIENT_ID:	DB	0FFH
CFG_TIMEOUT_S:	DB	4

STR_PASSWORD:	DB	"PASSWORD"
STR_SLASH:	DB	"/",0

KW_LS:		DB	"LS",0
KW_DIR:		DB	"DIR",0
KW_PWD:		DB	"PWD",0
KW_CD:		DB	"CD",0
KW_GET:		DB	"GET",0
KW_PUT:		DB	"PUT",0
KW_DEL:		DB	"DEL",0
KW_REN:		DB	"REN",0
KW_STATUS:	DB	"STATUS",0
KW_HELP:	DB	"HELP",0
KW_EXIT:	DB	"EXIT",0
KW_QUIT:	DB	"QUIT",0

MSG_BANNER:
	DB	"CPNETW v1.0 - Encrypted CP/NET 1.2 WiFi Client",0DH,0AH
	DB	"Type HELP for commands, EXIT to quit.",0DH,0AH,0
MSG_PROMPT:	DB	"cpnetw> ",0
MSG_STAT_HD:	DB	"Session: 0x",0
MSG_STAT_FP:	DB	"  Host ID: ",0
MSG_DIR_HDR:	DB	"Remote directory: ",0
MSG_DIR_TAG:	DB	"  <DIR>  ",0
MSG_FIL_SPC:	DB	"         ",0
MSG_REC_PRE:	DB	"  (",0
MSG_REC_SFX:	DB	" recs)",0DH,0AH,0
MSG_FILES_TOT:	DB	" file(s)",0DH,0AH,0
MSG_GET_OK:	DB	"Downloaded (",0
MSG_PUT_OK:	DB	"Uploaded (",0
MSG_DEL_OK:	DB	"Deleted.",0DH,0AH,0
MSG_REN_OK:	DB	"Renamed.",0DH,0AH,0
MSG_NO_SES:
	DB	"Error: No active encrypted WiFi session.",0DH,0AH
	DB	"Run NEXTWIFI CONNECT first.",0DH,0AH,0
MSG_COMM_ERR:
	DB	"Error: Encrypted WiFi transport timeout or MAC failure."
	DB	0DH,0AH,0
MSG_HOST_ERR:	DB	"Error: Remote host rejected operation.",0DH,0AH,0
MSG_CD_ERR:	DB	"Error: Directory not found.",0DH,0AH,0
MSG_NOT_FOUND:	DB	"Error: Remote file not found.",0DH,0AH,0
MSG_LOC_404:	DB	"Error: Local CP/M file not found.",0DH,0AH,0
MSG_LOC_ERR:	DB	"Error: Local CP/M disk write failed.",0DH,0AH,0
MSG_BAD_NAME:	DB	"Error: Invalid 8.3 filename.",0DH,0AH,0
MSG_BAD_CMD:	DB	"Unknown command. Type HELP.",0DH,0AH,0
MSG_ABORTED:	DB	"Aborted.",0DH,0AH,0
MSG_USAGE:
	DB	"CPNETW - Encrypted CP/NET WiFi Client (NextCPM)",0DH,0AH
	DB	"  CPNETW LS [pat] | PWD | CD <dir|..|/>",0DH,0AH
	DB	"  CPNETW GET <rem> [loc] | PUT <loc> [rem]",0DH,0AH
	DB	"  CPNETW DEL <rem> | REN <old> <new> | STATUS | -I"
	DB	0DH,0AH,0

;==============================================================================
; Uninitialized BSS
;==============================================================================
BSS_BASE:
SAVED_SP	EQU	BSS_BASE
INTER_MODE	EQU	SAVED_SP + 2
USER_ABORT	EQU	INTER_MODE + 1
HAS_SUBDIR	EQU	USER_ABORT + 1
SESS_LOADED	EQU	HAS_SUBDIR + 1
SESS_ID		EQU	SESS_LOADED + 1
SEC_CACHE_FLAGS	EQU	SESS_ID + 1
DIR_START	EQU	SEC_CACHE_FLAGS + 1
FILE_CNT	EQU	DIR_START + 1
P83_WILD	EQU	FILE_CNT + 1
REC_COUNT	EQU	P83_WILD + 1		; 2B
AUTH_TOKEN	EQU	REC_COUNT + 2		; 8B
WORK_FCB	EQU	AUTH_TOKEN + 8		; 36B
LOC_FCB		EQU	WORK_FCB + 36		; 36B
FMT_BUF		EQU	LOC_FCB + 36		; 32B
CMD_BUF		EQU	FMT_BUF + 32		; 130B
CON_LINE_BUF	EQU	CMD_BUF + 130		; 124B
LOC_DMA		EQU	CON_LINE_BUF + 124	; 128B
BDOS_REQ_BUF	EQU	LOC_DMA + 128		; 170B
PKT_TX_BUF	EQU	BDOS_REQ_BUF + 170	; 260B
PKT_RX_BUF	EQU	PKT_TX_BUF + 260	; 260B
CRYPTO_BSS	EQU	PKT_RX_BUF + 260
LOCAL_STACK	EQU	CRYPTO_BSS + CRYPTO_BSS_SIZE + 256
