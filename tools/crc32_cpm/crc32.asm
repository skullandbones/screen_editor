;==============================================================================
; CRC32.COM - Fast Table-Driven IEEE 802.3 CRC32 Scanner for CP/M 2.2 / RomWBW
;==============================================================================
; Usage:
;   CRC32                  Hash all files (*.*) in current drive/user
;   CRC32 <PAT> [PAT...]   Hash matching file(s) / wildcards (e.g. SE.COM *.PRL)
;
; Output format (one line per file, followed by CRC32_END <count>):
;   FILENAME.EXT <RECS_DEC> <CRC32_HEX8>
;   CRC32_END <COUNT>
;
; Preserves CCP (returns cleanly via RET). Supports Ctrl+C abort between files.
;==============================================================================

	ORG	0100H

BDOS		EQU	0005H
DMA_BUF		EQU	0080H
MAX_FILES	EQU	255

START:
	LD	(OLD_SP),SP
	LD	SP,LOCAL_SP

	; Copy CCP command tail out of 0080H before BDOS directory/disk calls
	LD	A,(DMA_BUF)
	CP	127
	JR	C,CP_LEN_OK
	LD	A,126
CP_LEN_OK:
	LD	C,A
	LD	B,0
	LD	HL,DMA_BUF+1
	LD	DE,CMD_BUF
	OR	A
	JR	Z,CP_TAIL_Z
	LDIR
CP_TAIL_Z:
	XOR	A
	LD	(DE),A

	; Build 4 x 256-byte page-aligned IEEE 802.3 CRC32 lookup tables
	CALL	BUILD_CRC_TABS

	; Initialize file list counters
	XOR	A
	LD	(NAME_CNT),A
	LD	(HASHED_CNT),A
	LD	(TOK_CNT),A

	; Parse whitespace-separated patterns from CMD_BUF
	LD	HL,CMD_BUF
PARSE_LP:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	Z,PARSE_DONE
	LD	A,(TOK_CNT)
	INC	A
	LD	(TOK_CNT),A
	CALL	PARSE_PAT_FCB		; Parses token at HL into PAT_FCB
	PUSH	HL
	CALL	COLLECT_PAT
	POP	HL
	JR	PARSE_LP

PARSE_DONE:
	LD	A,(TOK_CNT)
	OR	A
	JR	NZ,HASH_PASS
	; Empty command tail -> default to *.* on current drive
	LD	HL,PAT_FCB
	LD	(HL),0
	INC	HL
	LD	B,11
	LD	A,'?'
DEF_PAT_LP:
	LD	(HL),A
	INC	HL
	DJNZ	DEF_PAT_LP
	CALL	COLLECT_PAT

;------------------------------------------------------------------------------
; Pass 2: Open each collected unique file, hash all 128-byte records, print
;------------------------------------------------------------------------------
HASH_PASS:
	LD	A,(NAME_CNT)
	OR	A
	JR	Z,PRINT_END
	LD	B,A
	LD	HL,NAME_TBL
HP_LP:
	PUSH	BC
	PUSH	HL
	; Allow Ctrl+C interactive abort between files
	CALL	CHECK_ABORT
	JR	C,HP_ABORT
	POP	HL
	PUSH	HL
	CALL	HASH_ONE_ENTRY
	POP	HL
	LD	DE,12
	ADD	HL,DE
	POP	BC
	DJNZ	HP_LP
	JR	PRINT_END

HP_ABORT:
	POP	HL
	POP	BC
	JR	EXIT_CPM

PRINT_END:
	LD	DE,MSG_END
	CALL	PRINT_Z
	LD	A,(HASHED_CNT)
	LD	L,A
	LD	H,0
	CALL	PRINT_DEC16
	LD	A,' '
	CALL	PUTC
	LD	C,25			; BDOS 25: Get Current Disk (0..15)
	CALL	BDOS
	ADD	A,'A'
	CALL	PUTC
	LD	E,0FFH
	LD	C,32			; BDOS 32: Get Current User (0..15)
	CALL	BDOS
	LD	L,A
	LD	H,0
	CALL	PRINT_DEC16
	LD	A,':'
	CALL	PUTC
	CALL	PRINT_CRLF

EXIT_CPM:
	LD	SP,(OLD_SP)
	RET

;------------------------------------------------------------------------------
; CHECK_ABORT: Returns CY=1 if Ctrl+C (0x03) pressed on console
;------------------------------------------------------------------------------
CHECK_ABORT:
	LD	C,11			; BDOS Console Status
	CALL	BDOS
	OR	A
	RET	Z			; CY=0
	LD	E,0FFH
	LD	C,6			; Direct Console Input
	CALL	BDOS
	CP	03H
	JR	Z,CA_YES
	OR	A
	RET
CA_YES:
	SCF
	RET

;------------------------------------------------------------------------------
; BUILD_CRC_TABS: Generate 4x256-byte IEEE 802.3 tables (poly 0xEDB88320)
;------------------------------------------------------------------------------
BUILD_CRC_TABS:
	XOR	A			; A = table index 0..255
BCT_LP:
	PUSH	AF
	LD	(TMP_C0),A
	XOR	A
	LD	(TMP_C1),A
	LD	(TMP_C2),A
	LD	(TMP_C3),A
	LD	B,8
BCT_BIT:
	LD	HL,TMP_C3
	SRL	(HL)
	DEC	HL
	RR	(HL)
	DEC	HL
	RR	(HL)
	DEC	HL
	RR	(HL)
	JR	NC,BCT_NX
	LD	A,(TMP_C0)
	XOR	20H
	LD	(TMP_C0),A
	LD	A,(TMP_C1)
	XOR	83H
	LD	(TMP_C1),A
	LD	A,(TMP_C2)
	XOR	0B8H
	LD	(TMP_C2),A
	LD	A,(TMP_C3)
	XOR	0EDH
	LD	(TMP_C3),A
BCT_NX:
	DJNZ	BCT_BIT

	POP	AF
	LD	L,A
	LD	H,CRC_TAB0 >> 8
	LD	C,A
	LD	A,(TMP_C0)
	LD	(HL),A
	INC	H
	LD	A,(TMP_C1)
	LD	(HL),A
	INC	H
	LD	A,(TMP_C2)
	LD	(HL),A
	INC	H
	LD	A,(TMP_C3)
	LD	(HL),A
	LD	A,C
	INC	A
	JR	NZ,BCT_LP
	RET

;------------------------------------------------------------------------------
; SKIP_WS: Advance HL past ASCII spaces and tabs
;------------------------------------------------------------------------------
SKIP_WS:
	LD	A,(HL)
	CP	' '
	JR	Z,SWS_NX
	CP	09H
	RET	NZ
SWS_NX:
	INC	HL
	JR	SKIP_WS

;------------------------------------------------------------------------------
; PARSE_PAT_FCB: Parse token at HL into 36-byte PAT_FCB (supports D:, *, ?)
;------------------------------------------------------------------------------
PARSE_PAT_FCB:
	PUSH	HL
	LD	HL,PAT_FCB
	LD	(HL),0
	INC	HL
	LD	B,11
	LD	A,' '
PPF_CLR:
	LD	(HL),A
	INC	HL
	DJNZ	PPF_CLR
	LD	B,24
	XOR	A
PPF_Z:
	LD	(HL),A
	INC	HL
	DJNZ	PPF_Z
	POP	HL

	; Check optional D: drive prefix
	LD	A,(HL)
	OR	A
	RET	Z
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	':'
	JR	NZ,PPF_NAME
	LD	A,(HL)
	CALL	TO_UPPER
	SUB	'A'-1
	CP	17
	JR	NC,PPF_SKIP_DRV
	LD	(PAT_FCB),A
PPF_SKIP_DRV:
	INC	HL
	INC	HL

PPF_NAME:
	LD	DE,PAT_FCB+1
	LD	B,8
	XOR	A
	LD	(STAR_SEEN),A
PPF_N_LP:
	LD	A,(HL)
	OR	A
	JR	Z,PPF_NO_DOT
	CP	' '
	JR	Z,PPF_NO_DOT
	CP	09H
	JR	Z,PPF_NO_DOT
	CP	'.'
	JR	Z,PPF_DOT
	INC	HL
	CP	'*'
	JR	NZ,PPF_N_CH
	LD	A,1
	LD	(STAR_SEEN),A
PPF_N_ST:
	LD	A,B
	OR	A
	JR	Z,PPF_N_LP
	LD	A,'?'
	LD	(DE),A
	INC	DE
	DEC	B
	JR	PPF_N_ST
PPF_N_CH:
	LD	C,A
	LD	A,B
	OR	A
	JR	Z,PPF_N_LP
	LD	A,C
	CALL	TO_UPPER
	LD	(DE),A
	INC	DE
	DEC	B
	JR	PPF_N_LP

PPF_NO_DOT:
	; Bare "*" without dot matches all extensions too
	LD	A,(STAR_SEEN)
	OR	A
	RET	Z
	LD	A,(PAT_FCB+1)
	CP	'?'
	RET	NZ
	LD	DE,PAT_FCB+9
	LD	B,3
	LD	A,'?'
PPF_ALL_E:
	LD	(DE),A
	INC	DE
	DJNZ	PPF_ALL_E
	RET

PPF_DOT:
	INC	HL			; Consume '.'
	LD	DE,PAT_FCB+9
	LD	B,3
PPF_E_LP:
	LD	A,(HL)
	OR	A
	RET	Z
	CP	' '
	RET	Z
	CP	09H
	RET	Z
	INC	HL
	CP	'*'
	JR	NZ,PPF_E_CH
PPF_E_ST:
	LD	A,B
	OR	A
	JR	Z,PPF_E_LP
	LD	A,'?'
	LD	(DE),A
	INC	DE
	DEC	B
	JR	PPF_E_ST
PPF_E_CH:
	LD	C,A
	LD	A,B
	OR	A
	JR	Z,PPF_E_LP
	LD	A,C
	CALL	TO_UPPER
	LD	(DE),A
	INC	DE
	DEC	B
	JR	PPF_E_LP

TO_UPPER:
	CP	'a'
	RET	C
	CP	'z'+1
	RET	NC
	SUB	20H
	RET

;------------------------------------------------------------------------------
; COLLECT_PAT: Run BDOS 17/18 on PAT_FCB and store unique 12-byte entries
;------------------------------------------------------------------------------
COLLECT_PAT:
	LD	DE,DMA_BUF
	LD	C,26			; Set DMA
	CALL	BDOS
	LD	DE,PAT_FCB
	LD	C,17			; Search First
	CALL	BDOS
CP_LP:
	CP	0FFH
	RET	Z
	; Directory entry at DMA_BUF + (A * 32)
	ADD	A,A
	ADD	A,A
	ADD	A,A
	ADD	A,A
	ADD	A,A
	LD	E,A
	LD	D,0
	LD	HL,DMA_BUF
	ADD	HL,DE
	INC	HL			; Skip user byte -> 11-byte name

	; Build 12-byte candidate (drv + 11 stripped ASCII bytes)
	LD	A,(PAT_FCB)
	LD	(CAND_ENT),A
	LD	DE,CAND_ENT+1
	LD	B,11
CP_STRP:
	LD	A,(HL)
	AND	7FH
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	CP_STRP

	CALL	ADD_UNIQUE_ENT

	LD	DE,PAT_FCB
	LD	C,18			; Search Next
	CALL	BDOS
	JR	CP_LP

;------------------------------------------------------------------------------
; ADD_UNIQUE_ENT: Append CAND_ENT (12 bytes) to NAME_TBL if not present
;------------------------------------------------------------------------------
ADD_UNIQUE_ENT:
	LD	A,(NAME_CNT)
	OR	A
	JR	Z,AUE_ADD
	LD	B,A
	LD	HL,NAME_TBL
AUE_CHK:
	PUSH	BC
	PUSH	HL
	LD	DE,CAND_ENT
	LD	B,12
AUE_CMP:
	LD	A,(DE)
	CP	(HL)
	JR	NZ,AUE_DIFF
	INC	HL
	INC	DE
	DJNZ	AUE_CMP
	POP	HL
	POP	BC
	RET				; Duplicate found
AUE_DIFF:
	POP	HL
	LD	DE,12
	ADD	HL,DE
	POP	BC
	DJNZ	AUE_CHK

AUE_ADD:
	LD	A,(NAME_CNT)
	CP	MAX_FILES
	RET	NC
	; Destination = NAME_TBL + (NAME_CNT * 12)
	LD	L,A
	LD	H,0
	ADD	HL,HL			; *2
	ADD	HL,HL			; *4
	LD	D,H
	LD	E,L
	ADD	HL,HL			; *8
	ADD	HL,DE			; *12
	LD	DE,NAME_TBL
	ADD	HL,DE
	EX	DE,HL
	LD	HL,CAND_ENT
	LD	BC,12
	LDIR
	LD	HL,NAME_CNT
	INC	(HL)
	RET

;------------------------------------------------------------------------------
; HASH_ONE_ENTRY: HL -> 12-byte entry (drv + 11 name). Open, hash, print.
;------------------------------------------------------------------------------
HASH_ONE_ENTRY:
	PUSH	HL
	; Copy 12 bytes into WORK_FCB and zero remaining 24 bytes
	LD	DE,WORK_FCB
	LD	BC,12
	LDIR
	EX	DE,HL
	LD	B,24
	XOR	A
HOE_Z:
	LD	(HL),A
	INC	HL
	DJNZ	HOE_Z

	LD	DE,DMA_BUF
	LD	C,26			; Set DMA
	CALL	BDOS
	LD	DE,WORK_FCB
	LD	C,15			; Open File
	CALL	BDOS
	CP	0FFH
	JR	NZ,HOE_OPEN_OK
	POP	HL
	RET

HOE_OPEN_OK:
	LD	HL,0
	LD	(REC_CNT),HL
	LD	A,0FFH
	LD	(CRC_0),A
	LD	(CRC_1),A
	LD	(CRC_2),A
	LD	(CRC_3),A

HOE_RD_LP:
	LD	DE,WORK_FCB
	LD	C,20			; Read Sequential (128 bytes -> DMA_BUF)
	CALL	BDOS
	OR	A
	JR	NZ,HOE_EOF
	LD	HL,(REC_CNT)
	INC	HL
	LD	(REC_CNT),HL
	CALL	CRC32_DMA_128
	JR	HOE_RD_LP

HOE_EOF:
	; Finalize CRC32 (bitwise complement)
	LD	HL,CRC_0
	LD	B,4
HOE_CPL:
	LD	A,(HL)
	CPL
	LD	(HL),A
	INC	HL
	DJNZ	HOE_CPL

	; Print "<FILENAME.EXT> <RECS> <CRC32_HEX8>\r\n"
	POP	HL
	INC	HL			; Skip drive byte -> 11-byte name
	CALL	PRINT_FCB11
	LD	A,' '
	CALL	PUTC
	LD	HL,(REC_CNT)
	CALL	PRINT_DEC16
	LD	A,' '
	CALL	PUTC
	LD	A,(CRC_3)
	CALL	PRINT_HEX8
	LD	A,(CRC_2)
	CALL	PRINT_HEX8
	LD	A,(CRC_1)
	CALL	PRINT_HEX8
	LD	A,(CRC_0)
	CALL	PRINT_HEX8
	CALL	PRINT_CRLF

	LD	HL,HASHED_CNT
	INC	(HL)
	RET

;------------------------------------------------------------------------------
; CRC32_DMA_128: Fast table-driven IEEE 802.3 CRC32 over 128 bytes at DMA_BUF
;------------------------------------------------------------------------------
CRC32_DMA_128:
	LD	DE,(CRC_0)		; E = c0, D = c1
	LD	BC,(CRC_2)		; C = c2, B = c3
	EXX
	LD	HL,DMA_BUF
	LD	B,128
C128_LP:
	LD	A,(HL)			; Shadow bank: HL=buf, B=count
	INC	HL
	EXX				; Main bank: DE=c1:c0, BC=c3:c2
	XOR	E			; idx = byte ^ c0
	LD	L,A
	LD	H,CRC_TAB0 >> 8
	LD	A,(HL)			; T0[idx]
	XOR	D
	LD	E,A			; new c0 = c1 ^ T0[idx]
	INC	H
	LD	A,(HL)			; T1[idx]
	XOR	C
	LD	D,A			; new c1 = c2 ^ T1[idx]
	INC	H
	LD	A,(HL)			; T2[idx]
	XOR	B
	LD	C,A			; new c2 = c3 ^ T2[idx]
	INC	H
	LD	B,(HL)			; new c3 = T3[idx]
	EXX				; Back to shadow bank
	DJNZ	C128_LP
	EXX				; Back to main bank
	LD	(CRC_0),DE
	LD	(CRC_2),BC
	RET

;------------------------------------------------------------------------------
; Console Output Helpers
;------------------------------------------------------------------------------
PUTC:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	E,A
	LD	C,2
	CALL	BDOS
	POP	HL
	POP	DE
	POP	BC
	RET

PRINT_Z:
	LD	A,(DE)
	OR	A
	RET	Z
	CALL	PUTC
	INC	DE
	JR	PRINT_Z

PRINT_CRLF:
	LD	A,0DH
	CALL	PUTC
	LD	A,0AH
	JP	PUTC

PRINT_FCB11:
	; HL -> 11-byte CP/M filename (8 name + 3 ext)
	LD	B,8
PF11_N:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,PF11_NS
	CALL	PUTC
PF11_NS:
	DJNZ	PF11_N
	; Check if extension has any non-space byte
	PUSH	HL
	LD	A,(HL)
	CP	' '
	JR	NZ,PF11_HE
	INC	HL
	LD	A,(HL)
	CP	' '
	JR	NZ,PF11_HE
	INC	HL
	LD	A,(HL)
	CP	' '
	POP	HL
	RET	Z
	JR	PF11_DOT
PF11_HE:
	POP	HL
PF11_DOT:
	LD	A,'.'
	CALL	PUTC
	LD	B,3
PF11_E:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,PF11_ES
	CALL	PUTC
PF11_ES:
	DJNZ	PF11_E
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
	JR	C,PUTC
	ADD	A,7
	JP	PUTC

PRINT_DEC16:
	; Print 16-bit unsigned HL in decimal (no leading zeros)
	XOR	A
	LD	(DEC_SUP),A
	LD	DE,10000
	CALL	PD16_DIG
	LD	DE,1000
	CALL	PD16_DIG
	LD	DE,100
	CALL	PD16_DIG
	LD	DE,10
	CALL	PD16_DIG
	LD	A,L
	ADD	A,'0'
	JP	PUTC

PD16_DIG:
	LD	B,'0'-1
PD16_SUB:
	INC	B
	OR	A
	SBC	HL,DE
	JR	NC,PD16_SUB
	ADD	HL,DE
	LD	A,B
	CP	'0'
	JR	NZ,PD16_OUT
	LD	A,(DEC_SUP)
	OR	A
	RET	Z
	LD	A,'0'
	JP	PUTC
PD16_OUT:
	LD	A,1
	LD	(DEC_SUP),A
	LD	A,B
	JP	PUTC

MSG_END:	DB	"CRC32_END ",0

;------------------------------------------------------------------------------
; BSS (Unallocated RAM above binary image, page-aligned CRC tables)
;------------------------------------------------------------------------------
BSS_START:
OLD_SP		EQU	BSS_START
TMP_C0		EQU	OLD_SP + 2
TMP_C1		EQU	TMP_C0 + 1
TMP_C2		EQU	TMP_C1 + 1
TMP_C3		EQU	TMP_C2 + 1
CRC_0		EQU	TMP_C3 + 1
CRC_1		EQU	CRC_0 + 1
CRC_2		EQU	CRC_1 + 1
CRC_3		EQU	CRC_2 + 1
REC_CNT		EQU	CRC_3 + 1
NAME_CNT	EQU	REC_CNT + 2
HASHED_CNT	EQU	NAME_CNT + 1
TOK_CNT		EQU	HASHED_CNT + 1
STAR_SEEN	EQU	TOK_CNT + 1
DEC_SUP		EQU	STAR_SEEN + 1
CAND_ENT	EQU	DEC_SUP + 1		; 12 bytes
PAT_FCB		EQU	CAND_ENT + 12		; 36 bytes
WORK_FCB	EQU	PAT_FCB + 36		; 36 bytes
CMD_BUF		EQU	WORK_FCB + 36		; 128 bytes
LOCAL_STK	EQU	CMD_BUF + 128		; 128-byte stack
LOCAL_SP	EQU	LOCAL_STK + 128
CRC_TAB0	EQU	((LOCAL_SP + 255) & 0FF00H)
CRC_TAB1	EQU	CRC_TAB0 + 256
CRC_TAB2	EQU	CRC_TAB0 + 512
CRC_TAB3	EQU	CRC_TAB0 + 768
NAME_TBL	EQU	CRC_TAB0 + 1024		; 255 * 12 = 3060 bytes
BSS_END		EQU	NAME_TBL + (MAX_FILES * 12)
