;==============================================================================
; Z80ASM.ASM - In-Editor 2-Pass Zilog Z80 Assembler Plugin for SE.COM / SEC.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format - 32KB Far RAM Class
;
; Features:
;   - 2-pass Zilog Z80 assembler reading directly from SE.COM document buffer
;   - Full standard Z80 instruction set (base, CB, DD, ED, FD, DDCB, FDCB)
;   - Directives: ORG, EQU/=, DB/DEFB/DEFM, DW/DEFW, DS/DEFS, END
;   - 16-bit expressions (+, -, *, /, %, &, |, ^, <<, >>, ~, LOW, HIGH, $, ())
;   - Streams CP/M .COM binary via BDOS 34 (Write Random, zero ghost extents)
;   - Tier 2 centered Build Report & scrollable Error List with Jump-to-Line
;
; Entry:
;   IX / IY = Pointer to PLUGIN_HOST_API vector (Upper Common RAM)
; Returns:
;   A = 0 (Clean exit, document unmodified), CY = 0
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Plugin Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_Z80ASM_EXEC		; +0: Action 0 (Assemble to .COM)
	JP	DO_Z80ASM_ABOUT		; +3: Action 1 (About Modal)
	SCF				; +6: Action 2 (Config - N/A)
	RET
	NOP

;------------------------------------------------------------------------------
; Host API Vector Offsets
;------------------------------------------------------------------------------
OFF_MAGIC		EQU	0
OFF_ACTIVE_LINE		EQU	4
OFF_CUR_ROW		EQU	8
OFF_TOTAL_LINES		EQU	10
OFF_COLS		EQU	14
OFF_ROWS		EQU	16
OFF_CHECKOUT_LINE	EQU	18
OFF_PUTC		EQU	24
OFF_GET_KEY		EQU	30
OFF_SET_STATUS		EQU	33
OFF_CHECK_KEY		EQU	46
OFF_LOCATE_RC		EQU	52
OFF_HIDE_CURSOR		EQU	76
OFF_SHOW_CURSOR		EQU	79
OFF_WORK_FCB		EQU	89
OFF_BDOS		EQU	91
OFF_FAR_DMA		EQU	94
OFF_FAR_FCB		EQU	96

;------------------------------------------------------------------------------
; Assembler Constants
;------------------------------------------------------------------------------
SYM_SLOTS		EQU	512	; Open-addressing hash table (8,192 B)
SYM_MASK_HI		EQU	01H	; 512 - 1 = 01FFH
SYM_ENT_SIZE		EQU	16	; 13B name + 1B flags + 2B value
MAX_ERRORS		EQU	32	; Up to 32 diagnostics
ERR_ENT_SIZE		EQU	32	; 2B line_no + 30B message
COM_ORIGIN		EQU	0100H
COND_MAX		EQU	8	; Up to 8 nested IF blocks
INC_MAX			EQU	3	; Up to 3 nested INCLUDE files
INC_FRAME_SIZE		EQU	168	; 36B FCB + 128B sec + 4B meta

; Operand kinds
OPK_NONE		EQU	0
OPK_REG8		EQU	1	; B=0,C=1,D=2,E=3,H=4,L=5,A=7
OPK_REG16		EQU	2	; BC..SP=0..3, AF=4, IX=5, IY=6, AF'=7
OPK_REG_I		EQU	3
OPK_REG_R		EQU	4
OPK_IND_HL		EQU	5
OPK_IND_BC		EQU	6
OPK_IND_DE		EQU	7
OPK_IND_SP		EQU	8
OPK_IND_C		EQU	9
OPK_IND_IX		EQU	10
OPK_IND_IY		EQU	11
OPK_IND_EXPR		EQU	12
OPK_EXPR		EQU	13

;==============================================================================
; Action 0: Main Execution (2-Pass Assemble Active Buffer -> .COM)
;==============================================================================
DO_Z80ASM_EXEC:
	CALL	INIT_HOST_API
	JP	C,ZA_INIT_ERR

	CALL	HOST_HIDE_CURSOR
	CALL	RESET_ASM_STATE
	CALL	BUILD_OUT_FCB

	; Save caller's cursor row so success/cancel restores it
	LD	HL,(PTR_CUR_ROW)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(ORIG_CUR_ROW),DE

	; Fetch total document lines from host
	LD	HL,(PTR_TOTAL_LINES)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(TOTAL_LINES),DE

	; Show non-blocking Processing Wait modal before Pass 1 starts
	CALL	SHOW_WAIT_MODAL

	; --- Pass 1: Collect symbols & validate Pass 1 syntax ---
	LD	A,1
	LD	(CUR_PASS),A
	CALL	RUN_PASS

	LD	A,(ERR_COUNT)
	OR	A
	JP	NZ,ZA_SHOW_ERRORS

	; --- Pass 2: Open .COM file, resolve expressions & emit bytes ---
	CALL	COM_OPEN
	JR	NC,ZA_P2_OPEN_OK
	LD	HL,1
	LD	DE,ERR_DISK_FULL
	CALL	ADD_ERROR
	JP	ZA_SHOW_ERRORS

ZA_P2_OPEN_OK:
	CALL	UPDATE_WAIT_PASS2
	LD	A,2
	LD	(CUR_PASS),A
	CALL	RUN_PASS

	LD	A,(ERR_COUNT)
	OR	A
	JR	NZ,ZA_P2_ABORT

	CALL	COM_CLOSE
	CALL	SHOW_SUCCESS_MODAL	; A=0 close, 1=[R] Run, 2=[D] Debug
	PUSH	AF
	LD	DE,(ORIG_CUR_ROW)
	LD	HL,(PTR_CUR_ROW)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	POP	AF
	OR	A
	JR	Z,ZA_CLEAN_EXIT
	; Populate "ZDBG" handoff in Upper Common RAM (FAR_DMA_PTR)
	LD	B,A			; 1=Quick-Run, 2=Debug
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
	LD	A,B
	CP	1
	LD	A,1
	JR	Z,ZA_HD_MD
	XOR	A
ZA_HD_MD:
	LD	(DE),A			; [4] = QUICK_RUN_MODE (1 or 0)
	INC	DE
	LD	A,1
	LD	(DE),A			; [5] = has_fcb (1)
	INC	DE
	LD	HL,OUT_FCB
	LD	BC,12
	LDIR				; [6..17] = 12B drive+8.3 .COM FCB
	CALL	HOST_SHOW_CURSOR
	LD	A,4			; EPT_CHAIN_Z80DBG
	OR	A
	RET

ZA_P2_ABORT:
	CALL	COM_ABORT

ZA_SHOW_ERRORS:
	CALL	SHOW_ERROR_MODAL	; Returns HL = 1-based jump line, or 0
	LD	A,H
	OR	L
	JR	Z,ZA_ERR_RESTORE
	DEC	HL			; Convert to 0-based editor row
	EX	DE,HL
	JR	ZA_SET_ROW
ZA_ERR_RESTORE:
	LD	DE,(ORIG_CUR_ROW)
ZA_SET_ROW:
	LD	HL,(PTR_CUR_ROW)
	LD	(HL),E
	INC	HL
	LD	(HL),D

ZA_CLEAN_EXIT:
	CALL	HOST_SHOW_CURSOR
	LD	A,3			; Return to Editor preserving CUR_ROW
	OR	A			; CY = 0
	RET

ZA_INIT_ERR:
	LD	A,0FFH
	SCF
	RET

;------------------------------------------------------------------------------
; RUN_PASS: Iterate lines 0 .. TOTAL_LINES-1 for CUR_PASS
;------------------------------------------------------------------------------
RUN_PASS:
	LD	HL,COM_ORIGIN
	LD	(CUR_PC),HL
	LD	(NEXT_EMIT_PC),HL
	XOR	A
	LD	(END_SEEN),A
	LD	(COND_SP),A
	LD	(INC_DEPTH),A
	LD	HL,0
	LD	(CUR_ROW_IDX),HL

RP_LOOP:
	LD	A,(END_SEEN)
	OR	A
	JR	NZ,RP_FIN
	LD	HL,(CUR_ROW_IDX)
	LD	DE,(TOTAL_LINES)
	OR	A
	SBC	HL,DE
	JR	NC,RP_FIN		; Done when CUR_ROW_IDX >= TOTAL_LINES

	; Checkout line into Common RAM ACTIVE_LINE_BUF, copy to LINE_BUF
	LD	HL,(CUR_ROW_IDX)
	LD	DE,(ACTIVE_LINE_PTR)
	CALL	HOST_CHECKOUT_LINE
	JR	C,RP_NEXT

	; Copy up to 254 bytes from ACTIVE_LINE_PTR to LINE_BUF
	LD	HL,(ACTIVE_LINE_PTR)
	LD	DE,LINE_BUF
	LD	B,254
RP_CPY:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	JR	Z,RP_CPY_DONE
	INC	HL
	INC	DE
	DJNZ	RP_CPY
	XOR	A
	LD	(DE),A
RP_CPY_DONE:
	LD	HL,(CUR_ROW_IDX)
	INC	HL
	LD	(CUR_LINE_NO),HL	; 1-based line number
	CALL	ASSEMBLE_LINE

RP_NEXT:
	LD	HL,(CUR_ROW_IDX)
	INC	HL
	LD	(CUR_ROW_IDX),HL
	JR	RP_LOOP

RP_FIN:
	LD	A,(COND_SP)
	OR	A
	RET	Z
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_UNCL_IF
	JP	ADD_ERROR

;------------------------------------------------------------------------------
; RESET_ASM_STATE: Zero symbol table, error table, and counters
;------------------------------------------------------------------------------
RESET_ASM_STATE:
	XOR	A
	LD	(ERR_COUNT),A
	LD	(END_SEEN),A
	LD	(OUT_SEC_POS),A
	LD	HL,0
	LD	(SYM_COUNT),HL
	LD	(OUT_REC_NUM),HL
	LD	(OUT_TOTAL_BYTES),HL
	; Zero symbol table (SYM_SLOTS * SYM_ENT_SIZE = 8,192 bytes)
	LD	HL,SYM_TABLE
	LD	DE,SYM_TABLE + 1
	LD	BC,(SYM_SLOTS * SYM_ENT_SIZE) - 1
	LD	(HL),0
	LDIR
	RET

;==============================================================================
; Host API Initialization & Trampoline Wrappers
;==============================================================================
INIT_HOST_API:
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JR	Z,IHA_CHK_E
	PUSH	IY
	POP	IX
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JR	NZ,IHA_BAD
IHA_CHK_E:
	LD	A,(IX+OFF_MAGIC+1)
	CP	'E'
	JR	NZ,IHA_BAD
	PUSH	IX
	POP	HL
	LD	(HOST_API_PTR),HL

	LD	L,(IX+OFF_ACTIVE_LINE)
	LD	H,(IX+OFF_ACTIVE_LINE+1)
	LD	(ACTIVE_LINE_PTR),HL
	LD	L,(IX+OFF_CUR_ROW)
	LD	H,(IX+OFF_CUR_ROW+1)
	LD	(PTR_CUR_ROW),HL
	LD	L,(IX+OFF_TOTAL_LINES)
	LD	H,(IX+OFF_TOTAL_LINES+1)
	LD	(PTR_TOTAL_LINES),HL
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

HOST_CALL_VEC:
	; Input: A = vector offset in PLUGIN_HOST_API; preserves BC, DE, HL
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	ADD	A,L
	LD	L,A
	JR	NC,HCV_NC
	INC	H
HCV_NC:
	LD	(HCV_TMP),HL
	POP	HL
	PUSH	HL
	LD	HL,(HCV_TMP)
	EX	(SP),HL
	RET				; Jump to vector in Upper Common RAM

HOST_CHECKOUT_LINE:
	LD	A,OFF_CHECKOUT_LINE
	JR	HOST_CALL_VEC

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

JP_HL:
	JP	(HL)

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

; Clean locate wrapper preserving HL argument
HOST_LOCATE_RC:
	; Input: H = row, L = col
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

CALL_HCV_TMP:
	PUSH	HL
	LD	HL,(HCV_TMP)
	EX	(SP),HL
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

HOST_SET_STATUS:
	; Input: DE = Far RAM null-terminated string -> copy to ACTIVE_LINE_PTR
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	EX	DE,HL
	LD	DE,(ACTIVE_LINE_PTR)
	LD	B,32
HSS_CPY:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	JR	Z,HSS_GO
	INC	HL
	INC	DE
	DJNZ	HSS_CPY
	XOR	A
	LD	(DE),A
HSS_GO:
	LD	DE,(ACTIVE_LINE_PTR)
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_SET_STATUS
	ADD	HL,BC
	CALL	JP_HL
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

HOST_BDOS:
	; Input: C = BDOS func, DE = param; returns A/HL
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

;==============================================================================
; Streaming CP/M .COM File Emitter (BDOS 34 Write Random)
;==============================================================================
BUILD_OUT_FCB:
	; Copy active WORK_FCB (drive + 8-char name) into OUT_FCB and SRC_NAME
	LD	HL,(WORK_FCB_PTR)
	LD	DE,OUT_FCB
	LD	BC,9
	LDIR

	; Check if untitled (OUT_FCB+1 == ' ' or 0)
	LD	A,(OUT_FCB+1)
	CP	' '
	JR	Z,BOF_DEF
	OR	A
	JR	NZ,BOF_SET_EXT
BOF_DEF:
	XOR	A
	LD	(OUT_FCB),A
	LD	HL,STR_DEF_NAME
	LD	DE,OUT_FCB+1
	LD	BC,8
	LDIR

BOF_SET_EXT:
	; Copy 8-char stem + ".COM" for display into OUT_NAME_STR
	LD	HL,OUT_FCB+1
	LD	DE,OUT_NAME_STR
	LD	B,8
BOF_N1:
	LD	A,(HL)
	AND	7FH
	CP	' '
	JR	Z,BOF_N2
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	BOF_N1
BOF_N2:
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

	; Set FCB extension = "COM", zero bytes 12..35
	LD	HL,OUT_FCB+9
	LD	(HL),'C'
	INC	HL
	LD	(HL),'O'
	INC	HL
	LD	(HL),'M'
	INC	HL
	LD	B,24
	XOR	A
BOF_Z:
	LD	(HL),A
	INC	HL
	DJNZ	BOF_Z

	; Build display SRC_NAME_STR from WORK_FCB+1..11
	LD	HL,(WORK_FCB_PTR)
	INC	HL
	LD	A,(HL)
	CP	' '
	JR	Z,BOF_UNT
	OR	A
	JR	Z,BOF_UNT
	LD	DE,SRC_NAME_STR
	LD	B,8
BOF_S1:
	LD	A,(HL)
	AND	7FH
	CP	' '
	JR	Z,BOF_S2
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	BOF_S1
BOF_S2:
	LD	HL,(WORK_FCB_PTR)
	LD	BC,9
	ADD	HL,BC
	LD	A,(HL)
	AND	7FH
	CP	' '
	JR	Z,BOF_S4
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	B,3
BOF_S3:
	LD	A,(HL)
	AND	7FH
	CP	' '
	JR	Z,BOF_S4
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	BOF_S3
BOF_S4:
	XOR	A
	LD	(DE),A
	RET
BOF_UNT:
	LD	HL,STR_UNTITLED
	LD	DE,SRC_NAME_STR
	LD	BC,11
	LDIR
	RET

COM_OPEN:
	; Copy OUT_FCB to Common RAM FAR_FCB_PTR
	LD	HL,OUT_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	; Set DMA to FAR_DMA_PTR
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	CALL	HOST_BDOS
	; Delete existing file if any (BDOS 19)
	LD	DE,(FAR_FCB_PTR)
	LD	C,19
	CALL	HOST_BDOS
	; Re-copy clean FCB and Make File (BDOS 22)
	LD	HL,OUT_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,22
	CALL	HOST_BDOS
	CP	0FFH
	JR	Z,CO_FAIL
	; Zero staging buffer and counters
	CALL	ZERO_SEC_BUF
	XOR	A
	LD	(OUT_SEC_POS),A
	LD	HL,0
	LD	(OUT_REC_NUM),HL
	LD	(OUT_TOTAL_BYTES),HL
	OR	A
	RET
CO_FAIL:
	SCF
	RET

ZERO_SEC_BUF:
	LD	HL,OUT_SEC_BUF
	LD	DE,OUT_SEC_BUF + 1
	LD	BC,127
	LD	(HL),0
	LDIR
	RET

COM_FLUSH_SEC:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	; Copy 128B OUT_SEC_BUF -> FAR_DMA_PTR
	LD	HL,OUT_SEC_BUF
	LD	DE,(FAR_DMA_PTR)
	LD	BC,128
	LDIR
	; Set DMA address
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	CALL	HOST_BDOS
	; Populate r0, r1, r2 in FAR_FCB_PTR + 33..35
	LD	HL,(FAR_FCB_PTR)
	LD	DE,33
	ADD	HL,DE
	LD	DE,(OUT_REC_NUM)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	INC	HL
	LD	(HL),0
	; BDOS 34: Write Random
	LD	DE,(FAR_FCB_PTR)
	LD	C,34
	CALL	HOST_BDOS
	OR	A
	JR	Z,CFS_OK
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_WRITE_FAIL
	CALL	ADD_ERROR
CFS_OK:
	LD	HL,(OUT_REC_NUM)
	INC	HL
	LD	(OUT_REC_NUM),HL
	XOR	A
	LD	(OUT_SEC_POS),A
	CALL	ZERO_SEC_BUF
	POP	HL
	POP	DE
	POP	BC
	RET

COM_CLOSE:
	LD	A,(OUT_SEC_POS)
	OR	A
	JR	Z,CC_NO_FL
	CALL	COM_FLUSH_SEC
CC_NO_FL:
	LD	DE,(FAR_FCB_PTR)
	LD	C,16			; BDOS Close File
	CALL	HOST_BDOS
	RET

COM_ABORT:
	LD	DE,(FAR_FCB_PTR)
	LD	C,16
	CALL	HOST_BDOS
	LD	HL,OUT_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,19			; Delete broken .COM
	CALL	HOST_BDOS
	RET

;------------------------------------------------------------------------------
; EMIT_BYTE: Emit byte A at CUR_PC (Pass 1 advances PC; Pass 2 streams to .COM)
;------------------------------------------------------------------------------
EMIT_BYTE:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	(EMIT_SAV),A
	LD	A,(CUR_PASS)
	CP	2
	JR	NZ,EB_ADV_PC

	; Pass 2: verify CUR_PC >= 0100H
	LD	HL,(CUR_PC)
	LD	DE,COM_ORIGIN
	OR	A
	SBC	HL,DE
	JR	NC,EB_GAP_CHK
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_BELOW_ORG
	CALL	ADD_ERROR
	JR	EB_ADV_PC

EB_GAP_CHK:
	; Zero-fill any forward ORG gap (NEXT_EMIT_PC < CUR_PC)
	LD	HL,(CUR_PC)
	LD	DE,(NEXT_EMIT_PC)
	OR	A
	SBC	HL,DE
	JR	Z,EB_STORE
	JR	C,EB_STORE		; Ignore backward overlap
	LD	B,H
	LD	C,L
EB_PAD_LP:
	PUSH	BC
	XOR	A
	CALL	EMIT_RAW_PASS2
	POP	BC
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,EB_PAD_LP

EB_STORE:
	LD	A,(EMIT_SAV)
	CALL	EMIT_RAW_PASS2

EB_ADV_PC:
	LD	HL,(CUR_PC)
	INC	HL
	LD	(CUR_PC),HL
	POP	HL
	POP	DE
	POP	BC
	RET

EMIT_RAW_PASS2:
	; Store byte A into OUT_SEC_BUF, flush at 128B, advance NEXT_EMIT_PC
	PUSH	AF
	LD	A,(OUT_SEC_POS)
	LD	E,A
	LD	D,0
	LD	HL,OUT_SEC_BUF
	ADD	HL,DE
	POP	AF
	LD	(HL),A
	LD	HL,(OUT_TOTAL_BYTES)
	INC	HL
	LD	(OUT_TOTAL_BYTES),HL
	LD	HL,(NEXT_EMIT_PC)
	INC	HL
	LD	(NEXT_EMIT_PC),HL
	LD	A,(OUT_SEC_POS)
	INC	A
	LD	(OUT_SEC_POS),A
	CP	128
	RET	NZ
	JP	COM_FLUSH_SEC

EMIT_WORD:
	; Input: HL = 16-bit little-endian word
	LD	A,L
	CALL	EMIT_BYTE
	LD	A,H
	JP	EMIT_BYTE

;==============================================================================
; Error Diagnostics Table (MAX_ERRORS x 32 bytes)
;==============================================================================
ADD_ERROR:
	; Input: HL = 1-based line number, DE = null-terminated error message
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A,(ERR_COUNT)
	CP	MAX_ERRORS
	JR	NC,AE_DONE
	PUSH	DE
	PUSH	HL
	; Compute slot address: ERR_TABLE + A * 32
	LD	L,A
	LD	H,0
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	LD	DE,ERR_TABLE
	ADD	HL,DE
	EX	DE,HL			; DE = slot ptr
	POP	HL			; HL = line_no
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A
	INC	DE
	POP	HL			; HL = msg ptr
	LD	B,29
AE_CPY:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	JR	Z,AE_INC
	INC	HL
	INC	DE
	DJNZ	AE_CPY
	XOR	A
	LD	(DE),A
AE_INC:
	LD	A,(ERR_COUNT)
	INC	A
	LD	(ERR_COUNT),A
AE_DONE:
	POP	HL
	POP	DE
	POP	BC
	RET

;==============================================================================
; Symbol Table (512-Slot Open-Addressing Hash Table, 16 B/entry)
; Entry layout: +0..+12 = uppercase name (null-term if <13), +13 = flags,
;               +14..+15 = 16-bit value
;==============================================================================
SYM_NORM_NAME:
	; Input: HL = source name -> copies up to 13 uppercase chars into
	;        SYM_KEY_BUF (null-padded to 13 bytes)
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	DE,SYM_KEY_BUF
	LD	B,13
SNN_LP:
	LD	A,(HL)
	OR	A
	JR	Z,SNN_PAD
	CALL	TO_UPPER
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	SNN_LP
	JR	SNN_DONE
SNN_PAD:
	XOR	A
SNN_P2:
	LD	(DE),A
	INC	DE
	DJNZ	SNN_P2
SNN_DONE:
	POP	HL
	POP	DE
	POP	BC
	RET

SYM_HASH:
	; Computes 9-bit hash (0..511) of SYM_KEY_BUF into HL
	PUSH	BC
	PUSH	DE
	LD	HL,0
	LD	DE,SYM_KEY_BUF
	LD	B,13
SH_LP:
	LD	A,(DE)
	OR	A
	JR	Z,SH_END
	; HL = HL * 5 + A
	PUSH	HL
	ADD	HL,HL
	ADD	HL,HL
	POP	BC
	ADD	HL,BC
	LD	C,A
	LD	B,0
	ADD	HL,BC
	INC	DE
	DJNZ	SH_LP
SH_END:
	LD	A,H
	AND	SYM_MASK_HI
	LD	H,A
	POP	DE
	POP	BC
	RET

SYM_SLOT_PTR:
	; Input: HL = slot index (0..511) -> Output: HL = SYM_TABLE + HL*16
	PUSH	DE
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	LD	DE,SYM_TABLE
	ADD	HL,DE
	POP	DE
	RET

SYM_FIND:
	; Input: HL = null-terminated symbol name
	; Output: CY = 0 if found, DE = 16-bit value, HL = entry ptr
	;         CY = 1 if not found, HL = first free entry ptr (or 0 if full)
	CALL	SYM_NORM_NAME
	CALL	SYM_HASH		; HL = slot (0..511)
	LD	BC,SYM_SLOTS		; Probe counter
SF_PROBE:
	PUSH	BC
	PUSH	HL
	CALL	SYM_SLOT_PTR		; HL = entry ptr
	LD	A,(HL)
	OR	A
	JR	Z,SF_EMPTY
	; Compare 13 bytes with SYM_KEY_BUF
	PUSH	HL
	LD	DE,SYM_KEY_BUF
	LD	B,13
SF_CMP:
	LD	A,(DE)
	CP	(HL)
	JR	NZ,SF_DIFF
	INC	HL
	INC	DE
	DJNZ	SF_CMP
	; Match!
	POP	HL			; HL = entry ptr
	POP	BC			; discard slot
	POP	BC			; discard probe count
	PUSH	HL
	LD	DE,14
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	POP	HL
	OR	A			; CY = 0 (Found)
	RET
SF_DIFF:
	POP	HL			; discard entry ptr
	POP	HL			; HL = slot
	INC	HL
	LD	A,H
	AND	SYM_MASK_HI
	LD	H,A
	POP	BC
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,SF_PROBE
	LD	HL,0
	SCF
	RET
SF_EMPTY:
	; HL = free entry ptr
	POP	BC
	POP	BC
	SCF				; CY = 1 (Not found)
	RET

SYM_DEFINE:
	; Input: HL = name ptr, DE = 16-bit value
	PUSH	DE
	CALL	SYM_FIND
	POP	DE			; DE = value
	JR	C,SD_INSERT
	; Already exists! If Pass 1, report duplicate symbol
	LD	A,(CUR_PASS)
	CP	1
	JR	NZ,SD_UPDATE
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_DUP_SYM
	JP	ADD_ERROR
SD_UPDATE:
	LD	BC,14
	ADD	HL,BC
	LD	(HL),E
	INC	HL
	LD	(HL),D
	RET
SD_INSERT:
	LD	A,H
	OR	L
	JR	NZ,SD_DO_INS
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_SYM_FULL
	JP	ADD_ERROR
SD_DO_INS:
	; HL = free slot ptr, DE = value
	PUSH	DE
	EX	DE,HL			; DE = slot ptr
	LD	HL,SYM_KEY_BUF
	LD	BC,13
	LDIR
	LD	A,1			; flags = defined
	LD	(DE),A
	INC	DE
	POP	HL			; HL = value
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A
	LD	HL,(SYM_COUNT)
	INC	HL
	LD	(SYM_COUNT),HL
	RET

;==============================================================================
; Character & String Helpers
;==============================================================================
TO_UPPER:
	CP	'a'
	RET	C
	CP	'z' + 1
	RET	NC
	SUB	20H
	RET

SKIP_WS:
	; Input/Output: HL = pointer past spaces/tabs/CR/LF
	LD	A,(HL)
	CP	' '
	JR	Z,SW_INC
	CP	9
	JR	Z,SW_INC
	CP	13
	JR	Z,SW_INC
	CP	10
	RET	NZ
SW_INC:
	INC	HL
	JR	SKIP_WS

IS_DIGIT:
	; Input: A -> CY = 0 if '0'..'9', CY = 1 otherwise
	CP	'0'
	RET	C
	CP	'9' + 1
	CCF
	RET

IS_ALPHA:
	; Input: A -> CY = 0 if A-Z/a-z, CY = 1 otherwise
	PUSH	AF
	CALL	TO_UPPER
	CP	'A'
	JR	C,IA_NO
	CP	'Z' + 1
	JR	NC,IA_NO
	POP	AF
	OR	A
	RET
IA_NO:
	POP	AF
	SCF
	RET

IS_IDENT_START:
	; CY = 0 if alpha, '_', '.', '@'
	CALL	IS_ALPHA
	RET	NC
	CP	'_'
	RET	Z
	CP	'.'
	RET	Z
	CP	'@'
	RET	Z
	SCF
	RET

IS_IDENT_CHAR:
	; CY = 0 if ident_start, digit, or '?'
	CALL	IS_IDENT_START
	RET	NC
	CALL	IS_DIGIT
	RET	NC
	CP	'?'
	RET	Z
	SCF
	RET

HEX_DIGIT:
	; Input: A -> CY = 0 and A = 0..15 if hex digit, CY = 1 otherwise
	CALL	IS_DIGIT
	JR	C,HD_ALPHA
	SUB	'0'
	OR	A
	RET
HD_ALPHA:
	CALL	TO_UPPER
	CP	'A'
	RET	C
	CP	'F' + 1
	CCF
	RET	C
	SUB	'A' - 10
	OR	A
	RET

STR_CMP_CI:
	; Compare null-terminated HL and DE case-insensitively. Z=1 if equal.
	PUSH	BC
	PUSH	DE
	PUSH	HL
SCC_LP:
	LD	A,(HL)
	CALL	TO_UPPER
	LD	B,A
	LD	A,(DE)
	CALL	TO_UPPER
	CP	B
	JR	NZ,SCC_END
	OR	A
	JR	Z,SCC_END
	INC	HL
	INC	DE
	JR	SCC_LP
SCC_END:
	POP	HL
	POP	DE
	POP	BC
	RET

STRIP_COMMENT:
	; Copy LINE_BUF -> CLEAN_BUF stopping at ';' outside quotes or CR/LF
	LD	HL,LINE_BUF
	LD	DE,CLEAN_BUF
	LD	C,0			; C = active quote char (0=none)
SC_LP:
	LD	A,(HL)
	OR	A
	JR	Z,SC_END
	CP	13
	JR	Z,SC_END
	CP	10
	JR	Z,SC_END
	LD	B,A
	LD	A,C
	OR	A
	JR	NZ,SC_INQ
	LD	A,B
	CP	';'
	JR	Z,SC_END
	CP	'"'
	JR	Z,SC_SETQ
	CP	'\''
	JR	NZ,SC_PUT
SC_SETQ:
	LD	C,A
	JR	SC_PUT
SC_INQ:
	LD	A,B
	CP	'\\'
	JR	NZ,SC_CHK_EQ
	LD	(DE),A
	INC	DE
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,SC_END
	LD	(DE),A
	INC	DE
	INC	HL
	JR	SC_LP
SC_CHK_EQ:
	CP	C
	JR	NZ,SC_PUT
	LD	C,0
SC_PUT:
	LD	A,B
	LD	(DE),A
	INC	DE
	INC	HL
	JR	SC_LP
SC_END:
	XOR	A
	LD	(DE),A
	RET

TRIM_STORE:
	; Trim leading/trailing spaces/tabs from HL..BC (BC=end ptr) -> DE
	; Null-terminates DE.
TS_LEAD:
	LD	A,H
	CP	B
	JR	NZ,TS_L1
	LD	A,L
	CP	C
	JR	Z,TS_END
TS_L1:
	LD	A,(HL)
	CP	' '
	JR	Z,TS_LINC
	CP	9
	JR	NZ,TS_TRAIL
TS_LINC:
	INC	HL
	JR	TS_LEAD
TS_TRAIL:
	LD	A,H
	CP	B
	JR	NZ,TS_T1
	LD	A,L
	CP	C
	JR	Z,TS_END
TS_T1:
	DEC	BC
	LD	A,(BC)
	CP	' '
	JR	Z,TS_TRAIL
	CP	9
	JR	Z,TS_TRAIL
	INC	BC
TS_CPY:
	LD	A,H
	CP	B
	JR	NZ,TS_C1
	LD	A,L
	CP	C
	JR	Z,TS_END
TS_C1:
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	JR	TS_CPY
TS_END:
	XOR	A
	LD	(DE),A
	RET

SPLIT_OPS:
	; Input: HL = operand string
	; Splits up to 8 comma-separated operands into OP_BUF_0..OP_BUF_7
	; (each 48 bytes). Output: A = operand count (also stored in NOPS).
	CALL	SKIP_WS
	XOR	A
	LD	(NOPS),A
	LD	A,(HL)
	OR	A
	RET	Z

	LD	DE,OP_BUFS
SO_NEXT:
	LD	A,(NOPS)
	CP	8
	RET	NC
	PUSH	DE			; Save current OP_BUF dest
	PUSH	HL			; Save start ptr
	LD	B,0			; B = paren depth
	LD	C,0			; C = quote char
SO_SCAN:
	LD	A,(HL)
	OR	A
	JR	Z,SO_CUT
	LD	E,A
	LD	A,C
	OR	A
	JR	NZ,SO_INQ
	LD	A,E
	CP	'"'
	JR	Z,SO_SQ
	CP	'\''
	JR	Z,SO_SQ
	CP	'('
	JR	NZ,SO_CHK_RP
	INC	B
	JR	SO_ADV
SO_CHK_RP:
	CP	')'
	JR	NZ,SO_CHK_CM
	LD	A,B
	OR	A
	JR	Z,SO_ADV
	DEC	B
	JR	SO_ADV
SO_CHK_CM:
	CP	','
	JR	NZ,SO_ADV
	LD	A,B
	OR	A
	JR	Z,SO_CUT
	JR	SO_ADV
SO_SQ:
	LD	C,A
	JR	SO_ADV
SO_INQ:
	LD	A,E
	CP	'\\'
	JR	NZ,SO_CHK_EQ
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,SO_CUT
	JR	SO_ADV
SO_CHK_EQ:
	CP	C
	JR	NZ,SO_ADV
	LD	C,0
SO_ADV:
	INC	HL
	JR	SO_SCAN

SO_CUT:
	LD	B,H
	LD	C,L			; BC = end ptr
	POP	HL			; HL = start ptr
	POP	DE			; DE = dest OP_BUF
	PUSH	BC			; Save end ptr
	PUSH	DE			; Save dest OP_BUF
	CALL	TRIM_STORE
	LD	A,(NOPS)
	INC	A
	LD	(NOPS),A
	POP	DE
	LD	HL,48
	ADD	HL,DE
	EX	DE,HL			; DE = next OP_BUF
	POP	HL			; HL = end ptr
	LD	A,(HL)
	CP	','
	JR	NZ,SO_DONE
	INC	HL
	CALL	SKIP_WS
	JR	SO_NEXT
SO_DONE:
	LD	A,(NOPS)
	RET

IS_OUTER_PAREN:
	; Input: HL = trimmed string -> CY = 0 if wholly wrapped in (...)
	PUSH	BC
	PUSH	HL
	LD	A,(HL)
	CP	'('
	JR	NZ,IOP_NO
	LD	B,0			; depth
	LD	C,0			; quote
IOP_LP:
	LD	A,(HL)
	OR	A
	JR	Z,IOP_NO
	LD	E,A
	LD	A,C
	OR	A
	JR	NZ,IOP_INQ
	LD	A,E
	CP	'"'
	JR	Z,IOP_SQ
	CP	'\''
	JR	Z,IOP_SQ
	CP	'('
	JR	NZ,IOP_RP
	INC	B
	JR	IOP_NXT
IOP_RP:
	CP	')'
	JR	NZ,IOP_NXT
	DEC	B
	JR	NZ,IOP_NXT
	; Depth reached 0: must be at last character!
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,IOP_YES
	JR	IOP_NO
IOP_SQ:
	LD	C,A
	JR	IOP_NXT
IOP_INQ:
	LD	A,E
	CP	C
	JR	NZ,IOP_NXT
	LD	C,0
IOP_NXT:
	INC	HL
	JR	IOP_LP
IOP_YES:
	POP	HL
	POP	BC
	OR	A			; CY = 0
	RET
IOP_NO:
	POP	HL
	POP	BC
	SCF
	RET

;==============================================================================
; 16-Bit Recursive-Descent Expression Evaluator
; Global ptr EXPR_PTR; outputs HL = 16-bit value, CY = 0 OK / CY = 1 syntax err
; Sets EXPR_UNRES = 1 if an undefined symbol was referenced.
;==============================================================================
EVAL_STR:
	; Input: HL = expression string
	; Output: HL = value, CY = 0 OK / CY = 1 error
	LD	(EXPR_PTR),HL
	XOR	A
	LD	(EXPR_UNRES),A
	LD	(EXPR_ERR),A
	CALL	EXPR_OR
	PUSH	HL
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	A,(HL)
	POP	HL
	OR	A
	JR	NZ,ES_FAIL
	LD	A,(EXPR_ERR)
	OR	A
	JR	NZ,ES_FAIL
	OR	A
	RET
ES_FAIL:
	SCF
	RET

EVAL_EXPR:
	; Input: HL = expression string (may have trailing tokens like ',')
	; Output: HL = value, (EXPR_PTR) updated, CY = 0 OK / CY = 1 error
	LD	(EXPR_PTR),HL
	XOR	A
	LD	(EXPR_UNRES),A
	LD	(EXPR_ERR),A
	CALL	EXPR_OR
	LD	A,(EXPR_ERR)
	OR	A
	RET	Z
	SCF
	RET

EXPR_OR:
	CALL	EXPR_XOR
EO_LP:
	PUSH	HL
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	(EXPR_PTR),HL
	LD	A,(HL)
	CP	'|'
	JR	NZ,EO_RET
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_XOR
	POP	DE
	LD	A,L
	OR	E
	LD	L,A
	LD	A,H
	OR	D
	LD	H,A
	JR	EO_LP
EO_RET:
	POP	HL
	RET

EXPR_XOR:
	CALL	EXPR_AND
EX_LP:
	PUSH	HL
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	(EXPR_PTR),HL
	LD	A,(HL)
	CP	'^'
	JR	NZ,EX_RET
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_AND
	POP	DE
	LD	A,L
	XOR	E
	LD	L,A
	LD	A,H
	XOR	D
	LD	H,A
	JR	EX_LP
EX_RET:
	POP	HL
	RET

EXPR_AND:
	CALL	EXPR_SHIFT
EA_LP:
	PUSH	HL
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	(EXPR_PTR),HL
	LD	A,(HL)
	CP	'&'
	JR	NZ,EA_RET
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_SHIFT
	POP	DE
	LD	A,L
	AND	E
	LD	L,A
	LD	A,H
	AND	D
	LD	H,A
	JR	EA_LP
EA_RET:
	POP	HL
	RET

EXPR_SHIFT:
	CALL	EXPR_ADD
ESH_LP:
	PUSH	HL
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	(EXPR_PTR),HL
	LD	A,(HL)
	CP	'<'
	JR	Z,ESH_SHL
	CP	'>'
	JR	Z,ESH_SHR
	POP	HL
	RET
ESH_SHL:
	INC	HL
	LD	A,(HL)
	CP	'<'
	JR	NZ,ESH_NO
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_ADD
	LD	B,L
	POP	HL
	LD	A,B
	OR	A
	JR	Z,ESH_LP
ESH_L1:
	ADD	HL,HL
	DJNZ	ESH_L1
	JR	ESH_LP
ESH_SHR:
	INC	HL
	LD	A,(HL)
	CP	'>'
	JR	NZ,ESH_NO
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_ADD
	LD	B,L
	POP	HL
	LD	A,B
	OR	A
	JR	Z,ESH_LP
ESH_R1:
	SRL	H
	RR	L
	DJNZ	ESH_R1
	JR	ESH_LP
ESH_NO:
	POP	HL
	RET

EXPR_ADD:
	CALL	EXPR_MUL
EAD_LP:
	PUSH	HL
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	(EXPR_PTR),HL
	LD	A,(HL)
	CP	'+'
	JR	Z,EAD_PLUS
	CP	'-'
	JR	Z,EAD_MINUS
	POP	HL
	RET
EAD_PLUS:
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_MUL
	POP	DE
	ADD	HL,DE
	JR	EAD_LP
EAD_MINUS:
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_MUL
	EX	DE,HL
	POP	HL
	OR	A
	SBC	HL,DE
	JR	EAD_LP

EXPR_MUL:
	CALL	EXPR_UNARY
EM_LP:
	PUSH	HL
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	(EXPR_PTR),HL
	LD	A,(HL)
	CP	'*'
	JR	Z,EM_STAR
	CP	'/'
	JR	Z,EM_DIV
	CP	'%'
	JR	Z,EM_MOD
	POP	HL
	RET
EM_STAR:
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_UNARY
	POP	DE
	CALL	MUL16
	JR	EM_LP
EM_DIV:
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_UNARY
	EX	DE,HL			; DE = divisor
	POP	HL			; HL = dividend
	CALL	DIVMOD16		; HL = quotient
	JR	EM_LP
EM_MOD:
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_UNARY
	EX	DE,HL			; DE = divisor
	POP	HL			; HL = dividend
	CALL	DIVMOD16		; DE = remainder
	EX	DE,HL
	JR	EM_LP

EXPR_UNARY:
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	(EXPR_PTR),HL
	LD	A,(HL)
	CP	'+'
	JR	NZ,EU_NEG
	INC	HL
	LD	(EXPR_PTR),HL
	JR	EXPR_UNARY
EU_NEG:
	CP	'-'
	JR	NZ,EU_NOT
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_UNARY
	EX	DE,HL
	LD	HL,0
	OR	A
	SBC	HL,DE
	RET
EU_NOT:
	CP	'~'
	JR	NZ,EXPR_PRIM
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_UNARY
	LD	A,L
	CPL
	LD	L,A
	LD	A,H
	CPL
	LD	H,A
	RET

EXPR_PRIM:
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	(EXPR_PTR),HL
	LD	A,(HL)

	; Parenthesized sub-expression
	CP	'('
	JR	NZ,EP_DOLLAR
	INC	HL
	LD	(EXPR_PTR),HL
	CALL	EXPR_OR
	PUSH	HL
	LD	HL,(EXPR_PTR)
	CALL	SKIP_WS
	LD	A,(HL)
	CP	')'
	JR	NZ,EP_PAREN_ERR
	INC	HL
	LD	(EXPR_PTR),HL
	POP	HL
	RET
EP_PAREN_ERR:
	POP	HL
	LD	A,1
	LD	(EXPR_ERR),A
	LD	HL,0
	RET

EP_DOLLAR:
	CP	'$'
	JR	NZ,EP_CHAR
	INC	HL
	LD	A,(HL)
	CALL	HEX_DIGIT
	JR	C,EP_CUR_PC
	; $hex literal
	LD	DE,0
EP_DHEX:
	LD	A,(HL)
	CALL	HEX_DIGIT
	JR	C,EP_DHEX_DONE
	EX	DE,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	OR	L
	LD	L,A
	EX	DE,HL
	INC	HL
	JR	EP_DHEX
EP_DHEX_DONE:
	LD	(EXPR_PTR),HL
	EX	DE,HL
	RET
EP_CUR_PC:
	LD	(EXPR_PTR),HL
	LD	HL,(CUR_PC)
	RET

EP_CHAR:
	CP	'\''
	JR	NZ,EP_NUM
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,EP_SYN_ERR
	LD	E,A
	LD	D,0
	INC	HL
	LD	A,(HL)
	CP	'\''
	JR	NZ,EP_SYN_ERR
	INC	HL
	LD	(EXPR_PTR),HL
	EX	DE,HL
	RET

EP_NUM:
	CALL	IS_DIGIT
	JP	NC,PARSE_NUMBER

	CALL	IS_IDENT_START
	JR	C,EP_SYN_ERR

	; Read identifier into TOK_BUF
	LD	DE,TOK_BUF
	LD	B,30
EP_ID_LP:
	LD	A,(HL)
	CALL	IS_IDENT_CHAR
	JR	C,EP_ID_END
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	EP_ID_LP
EP_ID_END:
	XOR	A
	LD	(DE),A
	LD	(EXPR_PTR),HL

	; Check LOW / HIGH unary keywords
	LD	HL,TOK_BUF
	LD	DE,KW_LOW
	CALL	STR_CMP_CI
	JR	NZ,EP_CHK_HI
	CALL	EXPR_PRIM
	LD	H,0
	RET
EP_CHK_HI:
	LD	HL,TOK_BUF
	LD	DE,KW_HIGH
	CALL	STR_CMP_CI
	JR	NZ,EP_SYM
	CALL	EXPR_PRIM
	LD	L,H
	LD	H,0
	RET

EP_SYM:
	LD	HL,TOK_BUF
	CALL	SYM_FIND
	JR	C,EP_UNDEF
	EX	DE,HL			; HL = symbol value
	RET
EP_UNDEF:
	LD	A,1
	LD	(EXPR_UNRES),A
	LD	A,(CUR_PASS)
	CP	2
	JR	NZ,EP_UNDEF_RET
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_UNDEF_SYM
	CALL	ADD_ERROR
EP_UNDEF_RET:
	LD	HL,0
	RET

EP_SYN_ERR:
	LD	A,1
	LD	(EXPR_ERR),A
	LD	HL,0
	RET

;------------------------------------------------------------------------------
; PARSE_NUMBER: Parses 0x.., 0b.., ..H, ..B, ..O/..Q, or decimal from EXPR_PTR
;------------------------------------------------------------------------------
PARSE_NUMBER:
	LD	HL,(EXPR_PTR)
	LD	A,(HL)
	CP	'0'
	JR	NZ,PN_SUFFIX
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'X'
	JR	NZ,PN_CHK_0B
	; 0xHEX
	INC	HL
	LD	A,(HL)
	CALL	HEX_DIGIT
	JR	C,EP_SYN_ERR
	LD	DE,0
PN_0X_LP:
	LD	A,(HL)
	CALL	HEX_DIGIT
	JR	C,PN_0X_END
	EX	DE,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	OR	L
	LD	L,A
	EX	DE,HL
	INC	HL
	JR	PN_0X_LP
PN_0X_END:
	LD	(EXPR_PTR),HL
	EX	DE,HL
	RET

PN_CHK_0B:
	; Distinguish 0b1010 vs 0BH/0BEEFH/0B8H (suffix hex!)
	CP	'B'
	JR	NZ,PN_SUFFIX
	INC	HL
	LD	A,(HL)
	CP	'0'
	JR	Z,PN_0B_GO
	CP	'1'
	JR	NZ,PN_SUFFIX		; Non-binary char -> suffix hex!
PN_0B_GO:
	PUSH	HL
PN_0B_SK:
	LD	A,(HL)
	CP	'0'
	JR	Z,PN_0B_S1
	CP	'1'
	JR	NZ,PN_0B_S2
PN_0B_S1:
	INC	HL
	JR	PN_0B_SK
PN_0B_S2:
	CALL	IS_IDENT_CHAR
	POP	HL
	JR	NC,PN_SUFFIX		; Followed by H/hex digit -> suffix hex!
	; Parse binary 0b...
	LD	DE,0
PN_0B_LP:
	LD	A,(HL)
	CP	'0'
	JR	Z,PN_0B_BIT
	CP	'1'
	JR	NZ,PN_0B_END
PN_0B_BIT:
	SUB	'0'
	EX	DE,HL
	ADD	HL,HL
	OR	L
	LD	L,A
	EX	DE,HL
	INC	HL
	JR	PN_0B_LP
PN_0B_END:
	LD	(EXPR_PTR),HL
	EX	DE,HL
	RET

PN_SUFFIX:
	; Scan alphanumeric token to find optional suffix H/B/O/Q/D
	LD	HL,(EXPR_PTR)
	PUSH	HL			; Save start
PN_SK:
	LD	A,(HL)
	CALL	IS_ALPHA
	JR	NC,PN_SK1
	CALL	IS_DIGIT
	JR	C,PN_SK_END
PN_SK1:
	INC	HL
	JR	PN_SK
PN_SK_END:
	LD	(EXPR_PTR),HL		; Next char after token
	DEC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	B,10			; Default base 10
	LD	C,0			; C = 1 if suffix stripped
	CP	'H'
	JR	NZ,PN_SB
	LD	B,16
	LD	C,1
	JR	PN_PARSE
PN_SB:
	CP	'B'
	JR	NZ,PN_SO
	LD	B,2
	LD	C,1
	JR	PN_PARSE
PN_SO:
	CP	'O'
	JR	Z,PN_ISO
	CP	'Q'
	JR	NZ,PN_SD
PN_ISO:
	LD	B,8
	LD	C,1
	JR	PN_PARSE
PN_SD:
	CP	'D'
	JR	NZ,PN_PARSE
	LD	B,10
	LD	C,1
PN_PARSE:
	; HL = last char; if C == 0, end = HL+1; else end = HL
	LD	A,C
	OR	A
	JR	NZ,PN_P1
	INC	HL
PN_P1:
	EX	DE,HL			; DE = end ptr
	POP	HL			; HL = start ptr
	LD	(PN_END_PTR),DE
	LD	A,B
	LD	(PN_BASE),A
	LD	DE,0			; Accumulator
PN_ACC_LP:
	LD	A,(PN_END_PTR)
	CP	L
	JR	NZ,PN_ACC1
	LD	A,(PN_END_PTR+1)
	CP	H
	JR	Z,PN_ACC_DONE
PN_ACC1:
	LD	A,(HL)
	CALL	HEX_DIGIT
	JP	C,EP_SYN_ERR
	LD	C,A
	LD	A,(PN_BASE)
	CP	C
	JP	C,EP_SYN_ERR
	JP	Z,EP_SYN_ERR
	; DE = DE * PN_BASE + C
	PUSH	HL
	PUSH	BC
	LD	L,A
	LD	H,0
	CALL	MUL16			; HL = DE * base
	POP	BC
	LD	E,C
	LD	D,0
	ADD	HL,DE
	EX	DE,HL
	POP	HL
	INC	HL
	JR	PN_ACC_LP
PN_ACC_DONE:
	EX	DE,HL
	RET

;------------------------------------------------------------------------------
; 16-bit Unsigned Multiply (HL = DE * HL) & Divide (HL = HL / DE, DE = mod)
;------------------------------------------------------------------------------
MUL16:
	PUSH	BC
	LD	B,H
	LD	C,L
	LD	HL,0
	LD	A,16
M16_LP:
	ADD	HL,HL
	SLA	E
	RL	D
	JR	NC,M16_NC
	ADD	HL,BC
M16_NC:
	DEC	A
	JR	NZ,M16_LP
	POP	BC
	RET

DIVMOD16:
	; Input: HL = dividend, DE = divisor -> Output: HL = quot, DE = rem
	LD	A,D
	OR	E
	JR	NZ,DM16_GO
	LD	HL,0
	LD	DE,0
	RET
DM16_GO:
	PUSH	BC
	LD	B,H
	LD	C,L			; BC = dividend
	LD	HL,0			; HL = remainder
	LD	A,16
DM16_LP:
	SLA	C
	RL	B
	ADC	HL,HL
	OR	A
	SBC	HL,DE
	JR	NC,DM16_ONE
	ADD	HL,DE
	JR	DM16_NXT
DM16_ONE:
	INC	C
DM16_NXT:
	DEC	A
	JR	NZ,DM16_LP
	EX	DE,HL			; DE = remainder
	LD	H,B
	LD	L,C			; HL = quotient
	POP	BC
	RET

;==============================================================================
; Operand Classifier (PARSE_OP)
; Operand descriptor (4 bytes): +0=kind, +1=reg, +2..+3=val
;==============================================================================
PARSE_OP:
	; Input: HL = operand string, DE = 4-byte descriptor dest
	; Output: CY = 0 OK, CY = 1 invalid
	PUSH	DE
	LD	(PO_STR),HL
	LD	(PO_DST),DE
	XOR	A
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	LD	(DE),A

	CALL	IS_OUTER_PAREN
	JP	C,PO_NOT_IND

	; Copy inner text (excluding outer '(' and ')') into INNER_BUF
	LD	HL,(PO_STR)
	INC	HL			; skip '('
	PUSH	HL
PO_FINDRP:
	LD	A,(HL)
	OR	A
	JR	Z,PO_GOTRP
	INC	HL
	JR	PO_FINDRP
PO_GOTRP:
	DEC	HL			; point to ')'
	LD	B,H
	LD	C,L
	POP	HL
	LD	DE,INNER_BUF
	CALL	TRIM_STORE

	; Check (HL), (BC), (DE), (SP), (C)
	LD	HL,INNER_BUF
	LD	DE,KW_HL
	CALL	STR_CMP_CI
	JR	NZ,PO_IBC
	LD	A,OPK_IND_HL
	LD	B,6
	JP	PO_SET_KR
PO_IBC:
	LD	DE,KW_BC
	CALL	STR_CMP_CI
	JR	NZ,PO_IDE
	LD	A,OPK_IND_BC
	LD	B,0
	JP	PO_SET_KR
PO_IDE:
	LD	DE,KW_DE
	CALL	STR_CMP_CI
	JR	NZ,PO_ISP
	LD	A,OPK_IND_DE
	LD	B,0
	JP	PO_SET_KR
PO_ISP:
	LD	DE,KW_SP
	CALL	STR_CMP_CI
	JR	NZ,PO_IC
	LD	A,OPK_IND_SP
	LD	B,0
	JP	PO_SET_KR
PO_IC:
	LD	DE,KW_C
	CALL	STR_CMP_CI
	JR	NZ,PO_IIXY
	LD	A,OPK_IND_C
	LD	B,0
	JP	PO_SET_KR

PO_IIXY:
	; Check (IX), (IX+d), (IX-d), (IY), (IY+d), (IY-d)
	LD	HL,INNER_BUF
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'I'
	JR	NZ,PO_IEXPR
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'X'
	JR	Z,PO_IS_IX
	CP	'Y'
	JR	NZ,PO_IEXPR
	LD	C,OPK_IND_IY
	JR	PO_IXY_CHK
PO_IS_IX:
	LD	C,OPK_IND_IX
PO_IXY_CHK:
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,PO_IXY_ZERO
	CP	'+'
	JR	Z,PO_IXY_DISP
	CP	'-'
	JR	Z,PO_IXY_DISP
	CP	' '
	JR	Z,PO_IXY_DISP
	CP	9
	JR	NZ,PO_IEXPR
PO_IXY_DISP:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JR	Z,PO_IXY_ZERO
	CP	'+'
	JR	Z,PO_IXY_EV
	CP	'-'
	JP	NZ,PO_FAIL
PO_IXY_EV:
	PUSH	BC
	CALL	EVAL_STR
	POP	BC
	JP	C,PO_FAIL
	; Validate signed 8-bit range (-128..+127) in Pass 2
	LD	A,(CUR_PASS)
	CP	2
	JR	NZ,PO_IXY_ST
	LD	A,(EXPR_UNRES)
	OR	A
	JR	NZ,PO_IXY_ST
	PUSH	HL
	LD	DE,128
	ADD	HL,DE			; Valid iff 0 <= HL+128 <= 255 -> H==0
	LD	A,H
	POP	HL
	OR	A
	JR	Z,PO_IXY_ST
	PUSH	HL
	PUSH	BC
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_IDX_RNG
	CALL	ADD_ERROR
	POP	BC
	POP	HL
	JR	PO_IXY_ST
PO_IXY_ZERO:
	LD	HL,0
PO_IXY_ST:
	LD	A,C
	LD	B,0
	JP	PO_SET_KRV

PO_IEXPR:
	LD	HL,INNER_BUF
	CALL	EVAL_STR
	JP	C,PO_FAIL
	LD	A,OPK_IND_EXPR
	LD	B,0
	JP	PO_SET_KRV

PO_NOT_IND:
	; Check register names against K_REG_TBL
	LD	HL,(PO_STR)
	LD	DE,K_REG_TBL
PO_RT_LP:
	LD	A,(DE)
	OR	A
	JR	Z,PO_DO_EXPR
	CALL	STR_CMP_CI
	JR	Z,PO_RT_HIT
	; Skip string + kind + reg
PO_RT_SK:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,PO_RT_SK
	INC	DE
	INC	DE
	JR	PO_RT_LP
PO_RT_HIT:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,PO_RT_HIT
	LD	A,(DE)			; kind
	INC	DE
	LD	B,(DE)			; reg
	JR	PO_SET_KR

PO_DO_EXPR:
	LD	HL,(PO_STR)
	CALL	EVAL_STR
	JR	C,PO_FAIL
	LD	A,OPK_EXPR
	LD	B,0
	JR	PO_SET_KRV

PO_SET_KR:
	LD	HL,0
PO_SET_KRV:
	POP	DE			; DE = descriptor ptr
	LD	(DE),A
	INC	DE
	LD	A,B
	LD	(DE),A
	INC	DE
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A
	OR	A
	RET

PO_FAIL:
	POP	DE
	SCF
	RET

PARSE_COND:
	; Input: HL = string -> Output: CY=0 and A=0..7 (NZ..M), or CY=1
	LD	DE,K_COND_TBL
	LD	B,0
PC_LP:
	LD	A,(DE)
	OR	A
	JR	Z,PC_NO
	CALL	STR_CMP_CI
	JR	Z,PC_YES
PC_SK:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,PC_SK
	INC	B
	JR	PC_LP
PC_YES:
	LD	A,B
	OR	A
	RET
PC_NO:
	SCF
	RET

; Helpers for OP1 / OP2 descriptors
IS_REG8_HL_OP1:
	LD	A,(OP1_K)
	CP	OPK_REG8
	RET	Z
	CP	OPK_IND_HL
	RET

IS_REG8_HL_OP2:
	LD	A,(OP2_K)
	CP	OPK_REG8
	RET	Z
	CP	OPK_IND_HL
	RET

IS_IDX_OP1:
	LD	A,(OP1_K)
	CP	OPK_IND_IX
	RET	Z
	CP	OPK_IND_IY
	RET

IS_IDX_OP2:
	LD	A,(OP2_K)
	CP	OPK_IND_IX
	RET	Z
	CP	OPK_IND_IY
	RET

EMIT_IDX_PFX_A:
	; Input: A = OPK_IND_IX or OPK_IND_IY -> emits DD or FD
	CP	OPK_IND_IX
	LD	A,0DDH
	JR	Z,EIP_GO
	LD	A,0FDH
EIP_GO:
	JP	EMIT_BYTE

;==============================================================================
; Instruction Encoders
;==============================================================================
ENC_LD:
	LD	A,(NOPS)
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	LD	HL,OP_BUFS + 48
	LD	DE,OP2_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP

	; 1. LD r/(HL), r'/(HL)
	CALL	IS_REG8_HL_OP1
	JR	NZ,LD_CHK2
	CALL	IS_REG8_HL_OP2
	JR	NZ,LD_CHK2
	LD	A,(OP1_K)
	CP	OPK_IND_HL
	JR	NZ,LD_RR_OK
	LD	A,(OP2_K)
	CP	OPK_IND_HL
	JP	Z,ENC_BAD_OP		; LD (HL),(HL) invalid
LD_RR_OK:
	LD	A,(OP1_R)
	RLCA
	RLCA
	RLCA
	OR	40H
	LD	B,A
	LD	A,(OP2_R)
	OR	B
	JP	EMIT_BYTE

LD_CHK2:
	; 2. LD r, (IX+d)/(IY+d)
	LD	A,(OP1_K)
	CP	OPK_REG8
	JR	NZ,LD_CHK3
	CALL	IS_IDX_OP2
	JR	NZ,LD_CHK3
	LD	A,(OP2_K)
	CALL	EMIT_IDX_PFX_A
	LD	A,(OP1_R)
	RLCA
	RLCA
	RLCA
	OR	46H
	CALL	EMIT_BYTE
	LD	A,(OP2_V)
	JP	EMIT_BYTE

LD_CHK3:
	; 3. LD (IX+d)/(IY+d), r
	CALL	IS_IDX_OP1
	JR	NZ,LD_CHK4
	LD	A,(OP2_K)
	CP	OPK_REG8
	JR	NZ,LD_CHK4
	LD	A,(OP1_K)
	CALL	EMIT_IDX_PFX_A
	LD	A,(OP2_R)
	OR	70H
	CALL	EMIT_BYTE
	LD	A,(OP1_V)
	JP	EMIT_BYTE

LD_CHK4:
	; 4. LD r/(HL), n
	CALL	IS_REG8_HL_OP1
	JR	NZ,LD_CHK5
	LD	A,(OP2_K)
	CP	OPK_EXPR
	JR	NZ,LD_CHK5
	LD	A,(OP1_R)
	RLCA
	RLCA
	RLCA
	OR	06H
	CALL	EMIT_BYTE
	LD	A,(OP2_V)
	JP	EMIT_BYTE

LD_CHK5:
	; 5. LD (IX+d)/(IY+d), n
	CALL	IS_IDX_OP1
	JR	NZ,LD_CHK6
	LD	A,(OP2_K)
	CP	OPK_EXPR
	JR	NZ,LD_CHK6
	LD	A,(OP1_K)
	CALL	EMIT_IDX_PFX_A
	LD	A,36H
	CALL	EMIT_BYTE
	LD	A,(OP1_V)
	CALL	EMIT_BYTE
	LD	A,(OP2_V)
	JP	EMIT_BYTE

LD_CHK6:
	; 6. LD A, (BC)/(DE)/(nn)/I/R
	LD	A,(OP1_K)
	CP	OPK_REG8
	JR	NZ,LD_CHK7
	LD	A,(OP1_R)
	CP	7
	JR	NZ,LD_CHK7
	LD	A,(OP2_K)
	CP	OPK_IND_BC
	JR	NZ,LD6_DE
	LD	A,0AH
	JP	EMIT_BYTE
LD6_DE:
	CP	OPK_IND_DE
	JR	NZ,LD6_NN
	LD	A,1AH
	JP	EMIT_BYTE
LD6_NN:
	CP	OPK_IND_EXPR
	JR	NZ,LD6_I
	LD	A,3AH
	CALL	EMIT_BYTE
	LD	HL,(OP2_V)
	JP	EMIT_WORD
LD6_I:
	CP	OPK_REG_I
	JR	NZ,LD6_R
	LD	A,0EDH
	CALL	EMIT_BYTE
	LD	A,57H
	JP	EMIT_BYTE
LD6_R:
	CP	OPK_REG_R
	JR	NZ,LD_CHK7
	LD	A,0EDH
	CALL	EMIT_BYTE
	LD	A,5FH
	JP	EMIT_BYTE

LD_CHK7:
	; 7. LD (BC)/(DE)/(nn)/I/R, A
	LD	A,(OP2_K)
	CP	OPK_REG8
	JR	NZ,LD_CHK8
	LD	A,(OP2_R)
	CP	7
	JR	NZ,LD_CHK8
	LD	A,(OP1_K)
	CP	OPK_IND_BC
	JR	NZ,LD7_DE
	LD	A,02H
	JP	EMIT_BYTE
LD7_DE:
	CP	OPK_IND_DE
	JR	NZ,LD7_NN
	LD	A,12H
	JP	EMIT_BYTE
LD7_NN:
	CP	OPK_IND_EXPR
	JR	NZ,LD7_I
	LD	A,32H
	CALL	EMIT_BYTE
	LD	HL,(OP1_V)
	JP	EMIT_WORD
LD7_I:
	CP	OPK_REG_I
	JR	NZ,LD7_R
	LD	A,0EDH
	CALL	EMIT_BYTE
	LD	A,47H
	JP	EMIT_BYTE
LD7_R:
	CP	OPK_REG_R
	JR	NZ,LD_CHK8
	LD	A,0EDH
	CALL	EMIT_BYTE
	LD	A,4FH
	JP	EMIT_BYTE

LD_CHK8:
	; 8. LD dd/IX/IY, nn
	LD	A,(OP1_K)
	CP	OPK_REG16
	JR	NZ,LD_CHK9
	LD	A,(OP2_K)
	CP	OPK_EXPR
	JR	NZ,LD_CHK9
	LD	A,(OP1_R)
	CP	4
	JR	C,LD8_DD
	CP	5
	JR	Z,LD8_IX
	CP	6
	JR	NZ,LD_CHK9
	LD	A,0FDH
	JR	LD8_XY
LD8_IX:
	LD	A,0DDH
LD8_XY:
	CALL	EMIT_BYTE
	LD	A,21H
	CALL	EMIT_BYTE
	LD	HL,(OP2_V)
	JP	EMIT_WORD
LD8_DD:
	RLCA
	RLCA
	RLCA
	RLCA
	OR	01H
	CALL	EMIT_BYTE
	LD	HL,(OP2_V)
	JP	EMIT_WORD

LD_CHK9:
	; 9. LD dd/IX/IY, (nn)
	LD	A,(OP1_K)
	CP	OPK_REG16
	JR	NZ,LD_CHK10
	LD	A,(OP2_K)
	CP	OPK_IND_EXPR
	JR	NZ,LD_CHK10
	LD	A,(OP1_R)
	CP	2
	JR	NZ,LD9_XY
	LD	A,2AH
	CALL	EMIT_BYTE
	LD	HL,(OP2_V)
	JP	EMIT_WORD
LD9_XY:
	CP	5
	JR	Z,LD9_IX
	CP	6
	JR	NZ,LD9_ED
	LD	A,0FDH
	JR	LD9_XY2
LD9_IX:
	LD	A,0DDH
LD9_XY2:
	CALL	EMIT_BYTE
	LD	A,2AH
	CALL	EMIT_BYTE
	LD	HL,(OP2_V)
	JP	EMIT_WORD
LD9_ED:
	CP	4
	JR	NC,LD_CHK10
	PUSH	AF
	LD	A,0EDH
	CALL	EMIT_BYTE
	POP	AF
	RLCA
	RLCA
	RLCA
	RLCA
	OR	4BH
	CALL	EMIT_BYTE
	LD	HL,(OP2_V)
	JP	EMIT_WORD

LD_CHK10:
	; 10. LD (nn), dd/IX/IY
	LD	A,(OP1_K)
	CP	OPK_IND_EXPR
	JR	NZ,LD_CHK11
	LD	A,(OP2_K)
	CP	OPK_REG16
	JR	NZ,LD_CHK11
	LD	A,(OP2_R)
	CP	2
	JR	NZ,LD10_XY
	LD	A,22H
	CALL	EMIT_BYTE
	LD	HL,(OP1_V)
	JP	EMIT_WORD
LD10_XY:
	CP	5
	JR	Z,LD10_IX
	CP	6
	JR	NZ,LD10_ED
	LD	A,0FDH
	JR	LD10_XY2
LD10_IX:
	LD	A,0DDH
LD10_XY2:
	CALL	EMIT_BYTE
	LD	A,22H
	CALL	EMIT_BYTE
	LD	HL,(OP1_V)
	JP	EMIT_WORD
LD10_ED:
	CP	4
	JR	NC,LD_CHK11
	PUSH	AF
	LD	A,0EDH
	CALL	EMIT_BYTE
	POP	AF
	RLCA
	RLCA
	RLCA
	RLCA
	OR	43H
	CALL	EMIT_BYTE
	LD	HL,(OP1_V)
	JP	EMIT_WORD

LD_CHK11:
	; 11. LD SP, HL/IX/IY
	LD	A,(OP1_K)
	CP	OPK_REG16
	JP	NZ,ENC_BAD_OP
	LD	A,(OP1_R)
	CP	3
	JP	NZ,ENC_BAD_OP
	LD	A,(OP2_K)
	CP	OPK_REG16
	JP	NZ,ENC_BAD_OP
	LD	A,(OP2_R)
	CP	2
	JR	NZ,LD11_XY
	LD	A,0F9H
	JP	EMIT_BYTE
LD11_XY:
	CP	5
	JR	Z,LD11_IX
	CP	6
	JP	NZ,ENC_BAD_OP
	LD	A,0FDH
	JR	LD11_GO
LD11_IX:
	LD	A,0DDH
LD11_GO:
	CALL	EMIT_BYTE
	LD	A,0F9H
	JP	EMIT_BYTE

;------------------------------------------------------------------------------
; ENC_ALU: Input A = alu_op (0=ADD..7=CP)
;------------------------------------------------------------------------------
ENC_ALU:
	LD	(CUR_SUBOP),A
	LD	A,(NOPS)
	CP	1
	JR	Z,ALU_1OP
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	LD	HL,OP_BUFS + 48
	LD	DE,OP2_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	; If OP1 is A -> 8-bit ALU on OP2
	LD	A,(OP1_K)
	CP	OPK_REG8
	JR	NZ,ALU_16
	LD	A,(OP1_R)
	CP	7
	JR	NZ,ALU_16
	; Copy OP2 -> OP1 and fall through to ALU8_OP1
	LD	HL,OP2_K
	LD	DE,OP1_K
	LD	BC,4
	LDIR
	JR	ALU8_OP1

ALU_1OP:
	LD	HL,OP_BUFS
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
ALU8_OP1:
	CALL	IS_REG8_HL_OP1
	JR	NZ,ALU8_IDX
	LD	A,(CUR_SUBOP)
	RLCA
	RLCA
	RLCA
	OR	80H
	LD	B,A
	LD	A,(OP1_R)
	OR	B
	JP	EMIT_BYTE
ALU8_IDX:
	CALL	IS_IDX_OP1
	JR	NZ,ALU8_IMM
	LD	A,(OP1_K)
	CALL	EMIT_IDX_PFX_A
	LD	A,(CUR_SUBOP)
	RLCA
	RLCA
	RLCA
	OR	86H
	CALL	EMIT_BYTE
	LD	A,(OP1_V)
	JP	EMIT_BYTE
ALU8_IMM:
	LD	A,(OP1_K)
	CP	OPK_EXPR
	JP	NZ,ENC_BAD_OP
	LD	A,(CUR_SUBOP)
	RLCA
	RLCA
	RLCA
	OR	0C6H
	CALL	EMIT_BYTE
	LD	A,(OP1_V)
	JP	EMIT_BYTE

ALU_16:
	; 16-bit ADD HL/IX/IY, rr and ADC/SBC HL, rr
	LD	A,(OP1_K)
	CP	OPK_REG16
	JP	NZ,ENC_BAD_OP
	LD	A,(OP2_K)
	CP	OPK_REG16
	JP	NZ,ENC_BAD_OP
	; Determine rr (0=BC, 1=DE, 2=self, 3=SP)
	LD	A,(OP2_R)
	CP	0
	JR	Z,A16_RR
	CP	1
	JR	Z,A16_RR
	CP	3
	JR	Z,A16_RR
	LD	B,A
	LD	A,(OP1_R)
	CP	B
	JP	NZ,ENC_BAD_OP
	LD	A,2
A16_RR:
	LD	B,A			; B = rr
	LD	A,(CUR_SUBOP)
	OR	A
	JR	NZ,A16_AS
	; ADD HL/IX/IY, rr
	LD	A,(OP1_R)
	CP	2
	JR	Z,A16_HL
	CP	5
	JR	Z,A16_IX
	CP	6
	JP	NZ,ENC_BAD_OP
	LD	A,0FDH
	JR	A16_XY
A16_IX:
	LD	A,0DDH
A16_XY:
	CALL	EMIT_BYTE
A16_HL:
	LD	A,B
	RLCA
	RLCA
	RLCA
	RLCA
	OR	09H
	JP	EMIT_BYTE
A16_AS:
	; ADC (1) / SBC (3) HL, rr
	LD	A,(OP1_R)
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	A,(CUR_SUBOP)
	CP	1
	LD	C,4AH
	JR	Z,A16_ED
	CP	3
	JP	NZ,ENC_BAD_OP
	LD	C,42H
A16_ED:
	LD	A,0EDH
	CALL	EMIT_BYTE
	LD	A,B
	RLCA
	RLCA
	RLCA
	RLCA
	OR	C
	JP	EMIT_BYTE

;------------------------------------------------------------------------------
; ENC_INC_DEC: Input A = 0 (INC) or 1 (DEC)
;------------------------------------------------------------------------------
ENC_INC_DEC:
	LD	(CUR_SUBOP),A
	LD	A,(NOPS)
	CP	1
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	CALL	IS_REG8_HL_OP1
	JR	NZ,ID_IDX
	LD	A,(OP1_R)
	RLCA
	RLCA
	RLCA
	LD	B,A
	LD	A,(CUR_SUBOP)
	OR	04H
	OR	B
	JP	EMIT_BYTE
ID_IDX:
	CALL	IS_IDX_OP1
	JR	NZ,ID_16
	LD	A,(OP1_K)
	CALL	EMIT_IDX_PFX_A
	LD	A,(CUR_SUBOP)
	OR	34H
	CALL	EMIT_BYTE
	LD	A,(OP1_V)
	JP	EMIT_BYTE
ID_16:
	LD	A,(OP1_K)
	CP	OPK_REG16
	JP	NZ,ENC_BAD_OP
	LD	A,(OP1_R)
	CP	4
	JR	C,ID_DD
	CP	5
	JR	Z,ID_IX
	CP	6
	JP	NZ,ENC_BAD_OP
	LD	A,0FDH
	JR	ID_XY
ID_IX:
	LD	A,0DDH
ID_XY:
	CALL	EMIT_BYTE
	LD	A,(CUR_SUBOP)
	OR	A
	LD	A,23H
	JR	Z,ID_E
	LD	A,2BH
ID_E:
	JP	EMIT_BYTE
ID_DD:
	RLCA
	RLCA
	RLCA
	RLCA
	LD	B,A
	LD	A,(CUR_SUBOP)
	OR	A
	LD	A,03H
	JR	Z,ID_D2
	LD	A,0BH
ID_D2:
	OR	B
	JP	EMIT_BYTE

;------------------------------------------------------------------------------
; ENC_PUSH_POP: Input A = 0 (PUSH) or 1 (POP)
;------------------------------------------------------------------------------
ENC_PUSH_POP:
	LD	(CUR_SUBOP),A
	LD	A,(NOPS)
	CP	1
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	LD	A,(OP1_K)
	CP	OPK_REG16
	JP	NZ,ENC_BAD_OP
	LD	A,(OP1_R)
	CP	3
	JR	C,PP_QQ
	CP	4
	JR	NZ,PP_XY
	LD	A,3
PP_QQ:
	RLCA
	RLCA
	RLCA
	RLCA
	LD	B,A
	LD	A,(CUR_SUBOP)
	OR	A
	LD	A,0C5H
	JR	Z,PP_E
	LD	A,0C1H
PP_E:
	OR	B
	JP	EMIT_BYTE
PP_XY:
	CP	5
	JR	Z,PP_IX
	CP	6
	JP	NZ,ENC_BAD_OP
	LD	A,0FDH
	JR	PP_XY2
PP_IX:
	LD	A,0DDH
PP_XY2:
	CALL	EMIT_BYTE
	LD	A,(CUR_SUBOP)
	OR	A
	LD	A,0E5H
	JR	Z,PP_XY3
	LD	A,0E1H
PP_XY3:
	JP	EMIT_BYTE

;------------------------------------------------------------------------------
; ENC_EX, ENC_ROT, ENC_BITOP
;------------------------------------------------------------------------------
ENC_EX:
	LD	A,(NOPS)
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	LD	HL,OP_BUFS + 48
	LD	DE,OP2_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	LD	A,(OP1_K)
	CP	OPK_REG16
	JR	NZ,EX_SP
	LD	A,(OP2_K)
	CP	OPK_REG16
	JP	NZ,ENC_BAD_OP
	LD	A,(OP1_R)
	CP	1
	JR	NZ,EX_AF
	LD	A,(OP2_R)
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	A,0EBH
	JP	EMIT_BYTE
EX_AF:
	CP	4
	JP	NZ,ENC_BAD_OP
	LD	A,(OP2_R)
	CP	7
	JP	NZ,ENC_BAD_OP
	LD	A,08H
	JP	EMIT_BYTE
EX_SP:
	CP	OPK_IND_SP
	JP	NZ,ENC_BAD_OP
	LD	A,(OP2_K)
	CP	OPK_REG16
	JP	NZ,ENC_BAD_OP
	LD	A,(OP2_R)
	CP	2
	JR	NZ,EX_XY
	LD	A,0E3H
	JP	EMIT_BYTE
EX_XY:
	CP	5
	JR	Z,EX_IX
	CP	6
	JP	NZ,ENC_BAD_OP
	LD	A,0FDH
	JR	EX_XY2
EX_IX:
	LD	A,0DDH
EX_XY2:
	CALL	EMIT_BYTE
	LD	A,0E3H
	JP	EMIT_BYTE

ENC_ROT:
	; Input: A = rot_op (0=RLC..5=SRA, 7=SRL)
	LD	(CUR_SUBOP),A
	LD	A,(NOPS)
	CP	1
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	CALL	IS_REG8_HL_OP1
	JR	NZ,ROT_IDX
	LD	A,0CBH
	CALL	EMIT_BYTE
	LD	A,(CUR_SUBOP)
	RLCA
	RLCA
	RLCA
	LD	B,A
	LD	A,(OP1_R)
	OR	B
	JP	EMIT_BYTE
ROT_IDX:
	CALL	IS_IDX_OP1
	JP	NZ,ENC_BAD_OP
	LD	A,(OP1_K)
	CALL	EMIT_IDX_PFX_A
	LD	A,0CBH
	CALL	EMIT_BYTE
	LD	A,(OP1_V)
	CALL	EMIT_BYTE
	LD	A,(CUR_SUBOP)
	RLCA
	RLCA
	RLCA
	OR	6
	JP	EMIT_BYTE

ENC_BITOP:
	; Input: A = base (40H=BIT, 80H=RES, C0H=SET)
	LD	(CUR_SUBOP),A
	LD	A,(NOPS)
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,L
	AND	7
	RLCA
	RLCA
	RLCA
	LD	B,A
	LD	A,(CUR_SUBOP)
	OR	B
	LD	(CUR_SUBOP),A
	LD	HL,OP_BUFS + 48
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	CALL	IS_REG8_HL_OP1
	JR	NZ,BIT_IDX
	LD	A,0CBH
	CALL	EMIT_BYTE
	LD	A,(CUR_SUBOP)
	LD	B,A
	LD	A,(OP1_R)
	OR	B
	JP	EMIT_BYTE
BIT_IDX:
	CALL	IS_IDX_OP1
	JP	NZ,ENC_BAD_OP
	LD	A,(OP1_K)
	CALL	EMIT_IDX_PFX_A
	LD	A,0CBH
	CALL	EMIT_BYTE
	LD	A,(OP1_V)
	CALL	EMIT_BYTE
	LD	A,(CUR_SUBOP)
	OR	6
	JP	EMIT_BYTE

;------------------------------------------------------------------------------
; Control Flow & I/O: JP, JR, DJNZ, CALL, RET, IN, OUT, RST, IM
;------------------------------------------------------------------------------
ENC_JP:
	LD	A,(NOPS)
	CP	1
	JR	Z,JP_1
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	CALL	PARSE_COND
	JP	C,ENC_BAD_OP
	PUSH	AF
	LD	HL,OP_BUFS + 48
	CALL	EVAL_STR
	POP	BC
	JP	C,ENC_BAD_OP
	LD	A,B
	RLCA
	RLCA
	RLCA
	OR	0C2H
	CALL	EMIT_BYTE
	JP	EMIT_WORD
JP_1:
	LD	HL,OP_BUFS
	LD	DE,KW_IND_HL
	CALL	STR_CMP_CI
	JR	NZ,JP_IX
	LD	A,0E9H
	JP	EMIT_BYTE
JP_IX:
	LD	DE,KW_IND_IX
	CALL	STR_CMP_CI
	JR	NZ,JP_IY
	LD	A,0DDH
	CALL	EMIT_BYTE
	LD	A,0E9H
	JP	EMIT_BYTE
JP_IY:
	LD	DE,KW_IND_IY
	CALL	STR_CMP_CI
	JR	NZ,JP_NN
	LD	A,0FDH
	CALL	EMIT_BYTE
	LD	A,0E9H
	JP	EMIT_BYTE
JP_NN:
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,0C3H
	CALL	EMIT_BYTE
	JP	EMIT_WORD

ENC_JR_DJNZ:
	; Input: A = 0 (JR), 1 (DJNZ)
	LD	(CUR_SUBOP),A
	OR	A
	JR	NZ,EJD_DJ
	LD	A,(NOPS)
	CP	1
	JR	Z,EJD_UJR
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	CALL	PARSE_COND
	JP	C,ENC_BAD_OP
	CP	4
	JP	NC,ENC_BAD_OP		; JR only allows NZ, Z, NC, C
	RLCA
	RLCA
	RLCA
	OR	20H
	LD	(CUR_SUBOP),A
	LD	HL,OP_BUFS + 48
	JR	EJD_EV
EJD_DJ:
	LD	A,(NOPS)
	CP	1
	JP	NZ,ENC_BAD_OP
	LD	A,10H
	LD	(CUR_SUBOP),A
	LD	HL,OP_BUFS
	JR	EJD_EV
EJD_UJR:
	LD	A,18H
	LD	(CUR_SUBOP),A
	LD	HL,OP_BUFS
EJD_EV:
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,(CUR_PASS)
	CP	2
	JR	NZ,EJD_EMIT
	LD	A,(EXPR_UNRES)
	OR	A
	JR	NZ,EJD_EMIT
	; rel = target - (CUR_PC + 2)
	LD	DE,(CUR_PC)
	INC	DE
	INC	DE
	OR	A
	SBC	HL,DE
	PUSH	HL
	LD	DE,128
	ADD	HL,DE
	LD	A,H
	POP	HL
	OR	A
	JR	Z,EJD_EMIT
	PUSH	HL
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_JR_RNG
	CALL	ADD_ERROR
	POP	HL
EJD_EMIT:
	LD	A,(CUR_SUBOP)
	CALL	EMIT_BYTE
	LD	A,L
	JP	EMIT_BYTE

ENC_CALL:
	LD	A,(NOPS)
	CP	1
	JR	Z,CL_1
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	CALL	PARSE_COND
	JP	C,ENC_BAD_OP
	PUSH	AF
	LD	HL,OP_BUFS + 48
	CALL	EVAL_STR
	POP	BC
	JP	C,ENC_BAD_OP
	LD	A,B
	RLCA
	RLCA
	RLCA
	OR	0C4H
	CALL	EMIT_BYTE
	JP	EMIT_WORD
CL_1:
	LD	HL,OP_BUFS
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,0CDH
	CALL	EMIT_BYTE
	JP	EMIT_WORD

ENC_RET:
	LD	A,(NOPS)
	OR	A
	JR	NZ,RT_CC
	LD	A,0C9H
	JP	EMIT_BYTE
RT_CC:
	CP	1
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	CALL	PARSE_COND
	JP	C,ENC_BAD_OP
	RLCA
	RLCA
	RLCA
	OR	0C0H
	JP	EMIT_BYTE

ENC_IN_OUT:
	; Input: A = 0 (IN), 1 (OUT)
	LD	(CUR_SUBOP),A
	LD	A,(NOPS)
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	LD	DE,OP1_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	LD	HL,OP_BUFS + 48
	LD	DE,OP2_K
	CALL	PARSE_OP
	JP	C,ENC_BAD_OP
	LD	A,(CUR_SUBOP)
	OR	A
	JR	NZ,IO_OUT
	; IN A,(n) or IN r,(C)
	LD	A,(OP1_K)
	CP	OPK_REG8
	JP	NZ,ENC_BAD_OP
	LD	A,(OP2_K)
	CP	OPK_IND_EXPR
	JR	NZ,IO_IN_C
	LD	A,(OP1_R)
	CP	7
	JP	NZ,ENC_BAD_OP
	LD	A,0DBH
	CALL	EMIT_BYTE
	LD	A,(OP2_V)
	JP	EMIT_BYTE
IO_IN_C:
	CP	OPK_IND_C
	JP	NZ,ENC_BAD_OP
	LD	A,0EDH
	CALL	EMIT_BYTE
	LD	A,(OP1_R)
	RLCA
	RLCA
	RLCA
	OR	40H
	JP	EMIT_BYTE
IO_OUT:
	; OUT (n),A or OUT (C),r
	LD	A,(OP2_K)
	CP	OPK_REG8
	JP	NZ,ENC_BAD_OP
	LD	A,(OP1_K)
	CP	OPK_IND_EXPR
	JR	NZ,IO_OUT_C
	LD	A,(OP2_R)
	CP	7
	JP	NZ,ENC_BAD_OP
	LD	A,0D3H
	CALL	EMIT_BYTE
	LD	A,(OP1_V)
	JP	EMIT_BYTE
IO_OUT_C:
	CP	OPK_IND_C
	JP	NZ,ENC_BAD_OP
	LD	A,0EDH
	CALL	EMIT_BYTE
	LD	A,(OP2_R)
	RLCA
	RLCA
	RLCA
	OR	41H
	JP	EMIT_BYTE

ENC_RST:
	LD	A,(NOPS)
	CP	1
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,L
	AND	0C7H
	OR	H
	JR	Z,RST_OK
	LD	A,(CUR_PASS)
	CP	2
	JR	NZ,RST_OK
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_BAD_OP
	JP	ADD_ERROR
RST_OK:
	LD	A,L
	AND	38H
	OR	0C7H
	JP	EMIT_BYTE

ENC_IM:
	LD	A,(NOPS)
	CP	1
	JP	NZ,ENC_BAD_OP
	LD	HL,OP_BUFS
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,0EDH
	CALL	EMIT_BYTE
	LD	A,L
	OR	A
	JR	NZ,IM_1
	LD	A,46H
	JP	EMIT_BYTE
IM_1:
	CP	1
	JR	NZ,IM_2
	LD	A,56H
	JP	EMIT_BYTE
IM_2:
	CP	2
	JP	NZ,ENC_BAD_OP
	LD	A,5EH
	JP	EMIT_BYTE

ENC_BAD_OP:
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_BAD_OP
	JP	ADD_ERROR

;==============================================================================
; Directives: DB/DEFB/DEFM, DW/DEFW, DS/DEFS
;==============================================================================
DIR_DB:
	; Input: HL = raw argument string
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	JP	Z,ENC_BAD_OP
DB_LP:
	CALL	SKIP_WS
	LD	A,(HL)
	CP	'"'
	JR	Z,DB_STR
	CP	'\''
	JR	NZ,DB_EXPR
	; Check if char literal ('X') vs multi-char string ('HELLO')
	PUSH	HL
	INC	HL
	LD	A,(HL)
	OR	A
	JR	Z,DB_STR_POP
	INC	HL
	LD	A,(HL)
	CP	'\''
	POP	HL
	JR	Z,DB_EXPR		; Single-char literal -> expr
	JR	DB_STR
DB_STR_POP:
	POP	HL
DB_STR:
	LD	B,(HL)			; B = quote char
	INC	HL
DB_S1:
	LD	A,(HL)
	OR	A
	JP	Z,ENC_BAD_OP
	CP	B
	JR	Z,DB_S_END
	CALL	EMIT_BYTE
	INC	HL
	JR	DB_S1
DB_S_END:
	INC	HL
	JR	DB_NXT
DB_EXPR:
	CALL	EVAL_EXPR
	JP	C,ENC_BAD_OP
	LD	A,L
	CALL	EMIT_BYTE
	LD	HL,(EXPR_PTR)
DB_NXT:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z
	CP	','
	JP	NZ,ENC_BAD_OP
	INC	HL
	JR	DB_LP

DIR_DW:
	LD	A,(NOPS)
	OR	A
	JP	Z,ENC_BAD_OP
	LD	B,A
	LD	HL,OP_BUFS
DW_LP:
	PUSH	BC
	PUSH	HL
	CALL	EVAL_STR
	JR	C,DW_ERR
	CALL	EMIT_WORD
	POP	HL
	LD	DE,48
	ADD	HL,DE
	POP	BC
	DJNZ	DW_LP
	RET
DW_ERR:
	POP	HL
	POP	BC
	JP	ENC_BAD_OP

DIR_DS:
	LD	A,(NOPS)
	CP	1
	JR	Z,DS_1
	CP	2
	JP	NZ,ENC_BAD_OP
DS_1:
	LD	HL,OP_BUFS
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	(DS_CNT),HL
	XOR	A
	LD	(DS_FILL),A
	LD	A,(NOPS)
	CP	2
	JR	NZ,DS_EMIT
	LD	HL,OP_BUFS + 48
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,L
	LD	(DS_FILL),A
DS_EMIT:
	LD	BC,(DS_CNT)
DS_LP:
	LD	A,B
	OR	C
	RET	Z
	LD	A,(DS_FILL)
	CALL	EMIT_BYTE
	DEC	BC
	JR	DS_LP

;==============================================================================
; ASSEMBLE_LINE: Parse Optional Label, EQU/=, Directives & Z80 Mnemonics
;==============================================================================
READ_TOKEN:
	; Input: HL = src ptr, DE = dest buf (max 30 chars)
	; Output: HL = ptr after token
	CALL	SKIP_WS
	LD	B,30
RT_LP:
	LD	A,(HL)
	OR	A
	JR	Z,RT_END
	CP	' '
	JR	Z,RT_END
	CP	9
	JR	Z,RT_END
	CP	':'
	JR	Z,RT_END
	CP	','
	JR	Z,RT_END
	CP	'='
	JR	Z,RT_END
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	RT_LP
RT_END:
	XOR	A
	LD	(DE),A
	RET

IS_MNEM_OR_KW:
	; Input: HL = token -> Z=1 if keyword/mnemonic, NZ=1 otherwise
	LD	DE,K_DISPATCH
IMK_LP:
	LD	A,(DE)
	OR	A
	JR	Z,IMK_CHK_IMP
	CALL	STR_CMP_CI
	RET	Z
IMK_SK:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,IMK_SK
	INC	DE			; skip handler addr (2B) + subop (1B)
	INC	DE
	INC	DE
	JR	IMK_LP
IMK_CHK_IMP:
	LD	DE,K_IMPLIED
IMK_ILP:
	LD	A,(DE)
	OR	A
	JR	Z,IMK_NO
	CALL	STR_CMP_CI
	RET	Z
IMK_ISK:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,IMK_ISK
	INC	DE			; skip prefix + opcode
	INC	DE
	JR	IMK_ILP
IMK_NO:
	LD	A,1
	OR	A			; NZ
	RET

;==============================================================================
; Phase 3: Conditional Assembly (IF/IFDEF/IFNDEF/ELSE/ENDIF) & INCLUDE
;==============================================================================
COND_IS_ACTIVE:
	; Output: Z=1 if active, NZ=1 if inactive
	LD	A,(COND_SP)
	OR	A
	RET	Z			; Depth 0 -> active (Z=1)
	DEC	A
	LD	E,A
	LD	D,0
	LD	HL,COND_ACT
	ADD	HL,DE
	LD	A,(HL)
	XOR	1			; 1->0 (Z=1 active), 0->1 (NZ inactive)
	RET

HANDLE_COND_DIR:
	; Input: TOK1_BUF = directive, AL_AFTER1 = args ptr
	; Output: CY=0 if handled as conditional, CY=1 if not a conditional
	LD	HL,TOK1_BUF
	LD	DE,KW_IF
	CALL	STR_CMP_CI
	JR	Z,HCD_IF
	LD	DE,KW_IFDEF
	CALL	STR_CMP_CI
	JR	Z,HCD_IFDEF
	LD	DE,KW_IFNDEF
	CALL	STR_CMP_CI
	JR	Z,HCD_IFNDEF
	LD	DE,KW_ELSE
	CALL	STR_CMP_CI
	JP	Z,HCD_ELSE
	LD	DE,KW_ENDIF
	CALL	STR_CMP_CI
	JP	Z,HCD_ENDIF
	SCF
	RET

HCD_IF:
	LD	C,0			; 0=IF, 1=IFDEF, 2=IFNDEF
	JR	HCD_PUSH_IF
HCD_IFDEF:
	LD	C,1
	JR	HCD_PUSH_IF
HCD_IFNDEF:
	LD	C,2
HCD_PUSH_IF:
	LD	A,(COND_SP)
	CP	COND_MAX
	JR	C,HCD_P1
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_IF_NEST
	CALL	ADD_ERROR
	OR	A
	RET
HCD_P1:
	PUSH	BC
	CALL	COND_IS_ACTIVE
	POP	BC
	LD	B,1			; B = parent_active
	JR	Z,HCD_PAR_OK
	LD	B,0
	LD	A,0			; val_true = 0 when parent inactive
	JR	HCD_STORE_IF
HCD_PAR_OK:
	LD	A,C
	OR	A
	JR	NZ,HCD_DEF_CHK
	; IF expr
	PUSH	BC
	LD	HL,(AL_AFTER1)
	CALL	EVAL_STR
	POP	BC
	LD	A,H
	OR	L
	JR	Z,HCD_STORE_IF
	LD	A,1
	JR	HCD_STORE_IF
HCD_DEF_CHK:
	PUSH	BC
	LD	HL,(AL_AFTER1)
	LD	DE,TOK2_BUF
	CALL	READ_TOKEN
	LD	HL,TOK2_BUF
	CALL	SYM_FIND		; CY=0 found, CY=1 not found
	POP	BC
	LD	A,1
	JR	NC,HCD_DC2
	XOR	A
HCD_DC2:
	; A = found (0 or 1); if C == 2 (IFNDEF), invert A
	LD	D,A
	LD	A,C
	CP	2
	LD	A,D
	JR	NZ,HCD_STORE_IF
	XOR	1
HCD_STORE_IF:
	; A = val_true (0/1), B = parent_active (0/1)
	AND	B			; active = parent_active && val_true
	LD	C,A
	LD	A,(COND_SP)
	LD	E,A
	LD	D,0
	LD	HL,COND_PAR
	ADD	HL,DE
	LD	(HL),B
	LD	HL,COND_ACT
	ADD	HL,DE
	LD	(HL),C
	LD	HL,COND_ELSE
	ADD	HL,DE
	LD	(HL),0
	LD	A,(COND_SP)
	INC	A
	LD	(COND_SP),A
	OR	A
	RET

HCD_ELSE:
	LD	A,(COND_SP)
	OR	A
	JR	Z,HCD_BAD_IF
	DEC	A
	LD	E,A
	LD	D,0
	LD	HL,COND_ELSE
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	JR	NZ,HCD_BAD_IF
	LD	(HL),1
	LD	HL,COND_PAR
	ADD	HL,DE
	LD	B,(HL)			; B = parent_active
	LD	HL,COND_ACT
	ADD	HL,DE
	LD	A,(HL)
	XOR	1
	AND	B
	LD	(HL),A
	OR	A
	RET

HCD_ENDIF:
	LD	A,(COND_SP)
	OR	A
	JR	Z,HCD_BAD_IF
	DEC	A
	LD	(COND_SP),A
	OR	A
	RET

HCD_BAD_IF:
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_BAD_IF
	CALL	ADD_ERROR
	OR	A
	RET

;------------------------------------------------------------------------------
; DIR_INCLUDE: Nested CP/M INCLUDE "FILE.INC" (up to INC_MAX=3 levels)
; Preserves Pass 2 OUT_FCB across BDOS 15/20 reads.
;------------------------------------------------------------------------------
GET_INC_FRAME:
	; Input: A = depth (0..2) -> Output: HL = INC_STACK + A * 168
	LD	HL,INC_STACK
	OR	A
	RET	Z
	LD	DE,INC_FRAME_SIZE
	LD	B,A
GIF_LP:
	ADD	HL,DE
	DJNZ	GIF_LP
	RET

DIR_INCLUDE:
	; Input: HL = raw args ("FILE.INC")
	LD	A,(INC_DEPTH)
	CP	INC_MAX
	JR	C,DI_PARSE
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_INC_NEST
	JP	ADD_ERROR

DI_PARSE:
	CALL	SKIP_WS
	LD	A,(HL)
	CP	'"'
	JR	Z,DI_Q
	CP	'\''
	JR	NZ,DI_NOQ
DI_Q:
	INC	HL
DI_NOQ:
	PUSH	HL			; Save filename ptr
	LD	A,(INC_DEPTH)
	CALL	GET_INC_FRAME		; HL = frame base (36B FCB at +0)
	LD	(INC_CUR_FRM),HL
	; Zero 36B FCB, fill bytes 1..11 with spaces
	PUSH	HL
	LD	(HL),0
	INC	HL
	LD	B,11
DI_SP:
	LD	(HL),' '
	INC	HL
	DJNZ	DI_SP
	LD	B,24
	XOR	A
DI_ZR:
	LD	(HL),A
	INC	HL
	DJNZ	DI_ZR
	POP	DE			; DE = frame FCB
	POP	HL			; HL = filename ptr

	; Parse 8.3 name into frame FCB+1..11
	INC	DE			; DE = FCB+1
	LD	B,8
DI_NM:
	LD	A,(HL)
	OR	A
	JR	Z,DI_OPEN
	CP	'"'
	JR	Z,DI_OPEN
	CP	'\''
	JR	Z,DI_OPEN
	CP	' '
	JR	Z,DI_OPEN
	CP	'.'
	JR	Z,DI_DOT
	CALL	TO_UPPER
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	DI_NM
DI_SKDOT:
	LD	A,(HL)
	OR	A
	JR	Z,DI_OPEN
	CP	'.'
	JR	Z,DI_DOT
	INC	HL
	JR	DI_SKDOT
DI_DOT:
	INC	HL
	LD	DE,(INC_CUR_FRM)
	LD	BC,9
	EX	DE,HL
	ADD	HL,BC
	EX	DE,HL			; DE = FCB+9
	LD	B,3
DI_EX:
	LD	A,(HL)
	OR	A
	JR	Z,DI_OPEN
	CP	'"'
	JR	Z,DI_OPEN
	CP	'\''
	JR	Z,DI_OPEN
	CP	' '
	JR	Z,DI_OPEN
	CALL	TO_UPPER
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	DI_EX

DI_OPEN:
	; Save active FAR_FCB_PTR (Pass 2 .COM FCB) into OUT_FCB_SAV
	LD	HL,(FAR_FCB_PTR)
	LD	DE,OUT_FCB_SAV
	LD	BC,36
	LDIR
	; Copy frame FCB -> FAR_FCB_PTR and call BDOS 15 (Open File)
	LD	HL,(INC_CUR_FRM)
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,15
	CALL	HOST_BDOS
	PUSH	AF
	; Copy updated FCB back to frame and restore Pass 2 FAR_FCB_PTR
	LD	HL,(FAR_FCB_PTR)
	LD	DE,(INC_CUR_FRM)
	LD	BC,36
	LDIR
	LD	HL,OUT_FCB_SAV
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	POP	AF
	CP	0FFH
	JR	NZ,DI_OPEN_OK
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_INC_OPEN
	JP	ADD_ERROR

DI_OPEN_OK:
	; Initialize frame metadata: sec_pos=128 (force read), eof=0, line_no
	LD	HL,(INC_CUR_FRM)
	LD	DE,164
	ADD	HL,DE
	LD	(HL),128		; +164: sec_pos = 128
	INC	HL
	LD	(HL),0			; +165: eof = 0
	INC	HL
	LD	DE,(CUR_LINE_NO)
	LD	(HL),E			; +166..167: saved_line_no
	INC	HL
	LD	(HL),D

	LD	A,(INC_DEPTH)
	INC	A
	LD	(INC_DEPTH),A

DI_LINE_LP:
	LD	A,(END_SEEN)
	OR	A
	JR	NZ,DI_DONE
	; Read one line from top INCLUDE frame into LINE_BUF
	LD	A,(INC_DEPTH)
	DEC	A
	CALL	GET_INC_FRAME
	LD	(INC_CUR_FRM),HL
	LD	DE,LINE_BUF
	LD	B,250
DI_CH_LP:
	PUSH	BC
	PUSH	DE
	CALL	INC_GET_BYTE		; CY=1 on EOF, else A=byte
	POP	DE
	POP	BC
	JR	C,DI_CH_EOF
	CP	1AH
	JR	Z,DI_CH_EOF
	CP	10
	JR	Z,DI_GOT_LINE
	CP	13
	JR	Z,DI_CH_LP
	LD	(DE),A
	INC	DE
	DJNZ	DI_CH_LP
	JR	DI_GOT_LINE
DI_CH_EOF:
	; If any chars accumulated, assemble final line before exiting
	LD	A,B
	CP	250
	JR	Z,DI_DONE
	XOR	A
	LD	(DE),A
	CALL	ASSEMBLE_LINE
	JR	DI_DONE
DI_GOT_LINE:
	XOR	A
	LD	(DE),A
	CALL	ASSEMBLE_LINE
	JR	DI_LINE_LP

DI_DONE:
	LD	A,(INC_DEPTH)
	DEC	A
	LD	(INC_DEPTH),A
	CALL	GET_INC_FRAME
	LD	DE,166
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(CUR_LINE_NO),DE
	RET

INC_GET_BYTE:
	; Reads next byte from (INC_CUR_FRM); CY=1 on EOF, CY=0 + A=byte
	LD	HL,(INC_CUR_FRM)
	LD	DE,165
	ADD	HL,DE
	LD	A,(HL)			; eof flag
	OR	A
	JP	NZ,IGB_EOF
	DEC	HL			; +164: sec_pos
	LD	A,(HL)
	CP	128
	JR	C,IGB_FETCH
	; Read next 128B sector via BDOS 20 (saving/restoring FAR_FCB_PTR)
	LD	HL,(FAR_FCB_PTR)
	LD	DE,OUT_FCB_SAV
	LD	BC,36
	LDIR
	LD	HL,(INC_CUR_FRM)
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	CALL	HOST_BDOS
	LD	DE,(FAR_FCB_PTR)
	LD	C,20			; BDOS Read Sequential
	CALL	HOST_BDOS
	PUSH	AF
	LD	HL,(FAR_FCB_PTR)
	LD	DE,(INC_CUR_FRM)
	LD	BC,36
	LDIR
	LD	HL,OUT_FCB_SAV
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	POP	AF
	OR	A
	JR	Z,IGB_CPY_SEC
	; EOF
	LD	HL,(INC_CUR_FRM)
	LD	DE,165
	ADD	HL,DE
	LD	(HL),1
	JR	IGB_EOF
IGB_CPY_SEC:
	LD	HL,(FAR_DMA_PTR)
	LD	DE,(INC_CUR_FRM)
	LD	BC,36
	EX	DE,HL
	ADD	HL,BC
	EX	DE,HL			; DE = frame + 36 (128B sec buf)
	LD	BC,128
	LDIR
	LD	HL,(INC_CUR_FRM)
	LD	DE,164
	ADD	HL,DE
	LD	(HL),0			; sec_pos = 0
IGB_FETCH:
	LD	HL,(INC_CUR_FRM)
	LD	DE,164
	ADD	HL,DE
	LD	A,(HL)
	INC	(HL)
	LD	E,A
	LD	D,0
	LD	HL,(INC_CUR_FRM)
	LD	BC,36
	ADD	HL,BC
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	RET
IGB_EOF:
	SCF
	RET

ASSEMBLE_LINE:
	CALL	STRIP_COMMENT
	LD	HL,CLEAN_BUF
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z

	LD	(AL_START),HL
	LD	DE,TOK1_BUF
	CALL	READ_TOKEN
	LD	(AL_AFTER1),HL

	; Check conditional directives before skipping inactive blocks
	CALL	HANDLE_COND_DIR
	RET	NC
	CALL	COND_IS_ACTIVE
	RET	NZ

	LD	HL,(AL_AFTER1)

	; Case 1: Explicit label ending with ':'
	LD	A,(HL)
	CP	':'
	JR	NZ,AL_CHK_EQ
	INC	HL
	LD	(AL_CUR_P),HL
	LD	HL,TOK1_BUF
	LD	DE,(CUR_PC)
	CALL	SYM_DEFINE
	LD	HL,(AL_CUR_P)
	JP	AL_MNEM

AL_CHK_EQ:
	; Case 2: "SYM = expr" or "SYM EQU expr"
	CALL	SKIP_WS
	LD	A,(HL)
	CP	'='
	JR	NZ,AL_CHK_EQU
	INC	HL
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,(EXPR_UNRES)
	OR	A
	RET	NZ
	EX	DE,HL
	LD	HL,TOK1_BUF
	JP	SYM_DEFINE

AL_CHK_EQU:
	OR	A
	JR	Z,AL_CHK_COL0
	PUSH	HL
	LD	DE,TOK2_BUF
	CALL	READ_TOKEN
	LD	(AL_AFTER2),HL
	LD	HL,TOK2_BUF
	LD	DE,KW_EQU
	CALL	STR_CMP_CI
	POP	HL
	JR	NZ,AL_CHK_COL0
	LD	HL,(AL_AFTER2)
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	LD	A,(EXPR_UNRES)
	OR	A
	RET	NZ
	EX	DE,HL
	LD	HL,TOK1_BUF
	JP	SYM_DEFINE

AL_CHK_COL0:
	; Case 3: Uncoloned label at column 0 (if not a mnemonic/directive)
	LD	HL,(AL_START)
	LD	DE,CLEAN_BUF
	OR	A
	SBC	HL,DE
	JR	NZ,AL_USE_TOK1
	LD	HL,TOK1_BUF
	CALL	IS_MNEM_OR_KW
	JR	Z,AL_USE_TOK1
	LD	HL,TOK1_BUF
	LD	DE,(CUR_PC)
	CALL	SYM_DEFINE
	LD	HL,(AL_AFTER1)
	JR	AL_MNEM

AL_USE_TOK1:
	LD	HL,(AL_AFTER1)
	JR	AL_DISPATCH

AL_MNEM:
	CALL	SKIP_WS
	LD	A,(HL)
	OR	A
	RET	Z
	LD	DE,TOK1_BUF
	CALL	READ_TOKEN

AL_DISPATCH:
	; HL = operand string, TOK1_BUF = mnemonic/directive
	CALL	SKIP_WS
	LD	(AL_ARGS_P),HL

	; Check special raw-arg directives: INCLUDE, ORG, END, DB/DEFB/DEFM
	LD	HL,TOK1_BUF
	LD	DE,KW_INCLUDE
	CALL	STR_CMP_CI
	JR	NZ,AD_ORG
	LD	HL,(AL_ARGS_P)
	JP	DIR_INCLUDE

AD_ORG:
	LD	HL,TOK1_BUF
	LD	DE,KW_ORG
	CALL	STR_CMP_CI
	JR	NZ,AD_END
	LD	HL,(AL_ARGS_P)
	CALL	EVAL_STR
	JP	C,ENC_BAD_OP
	; Reject ORG < 0100H
	LD	A,H
	OR	A
	JR	NZ,AD_ORG_OK
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_BELOW_ORG
	JP	ADD_ERROR
AD_ORG_OK:
	LD	(CUR_PC),HL
	RET

AD_END:
	LD	DE,KW_END
	CALL	STR_CMP_CI
	JR	NZ,AD_DB
	LD	A,1
	LD	(END_SEEN),A
	RET

AD_DB:
	LD	DE,KW_DB
	CALL	STR_CMP_CI
	JR	Z,AD_DO_DB
	LD	DE,KW_DEFB
	CALL	STR_CMP_CI
	JR	Z,AD_DO_DB
	LD	DE,KW_DEFM
	CALL	STR_CMP_CI
	JR	NZ,AD_SPLIT
AD_DO_DB:
	LD	HL,(AL_ARGS_P)
	JP	DIR_DB

AD_SPLIT:
	LD	HL,(AL_ARGS_P)
	CALL	SPLIT_OPS

	; Search K_IMPLIED (0-operand table)
	LD	HL,TOK1_BUF
	LD	DE,K_IMPLIED
AD_IMP_LP:
	LD	A,(DE)
	OR	A
	JR	Z,AD_TBL
	CALL	STR_CMP_CI
	JR	Z,AD_IMP_HIT
AD_IMP_SK:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,AD_IMP_SK
	INC	DE
	INC	DE
	JR	AD_IMP_LP
AD_IMP_HIT:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,AD_IMP_HIT
	LD	A,(NOPS)
	OR	A
	JP	NZ,ENC_BAD_OP
	LD	A,(DE)			; prefix
	INC	DE
	OR	A
	JR	Z,AD_IMP_OP
	CALL	EMIT_BYTE
AD_IMP_OP:
	LD	A,(DE)			; opcode
	JP	EMIT_BYTE

AD_TBL:
	; Search K_DISPATCH (name, 0, handler_lo, handler_hi, subop)
	LD	HL,TOK1_BUF
	LD	DE,K_DISPATCH
AD_DT_LP:
	LD	A,(DE)
	OR	A
	JR	Z,AD_UNK
	CALL	STR_CMP_CI
	JR	Z,AD_DT_HIT
AD_DT_SK:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,AD_DT_SK
	INC	DE
	INC	DE
	INC	DE
	JR	AD_DT_LP
AD_DT_HIT:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	NZ,AD_DT_HIT
	LD	L,(DE)
	INC	DE
	LD	H,(DE)
	INC	DE
	LD	A,(DE)			; subop in A
	JP	(HL)

AD_UNK:
	LD	HL,(CUR_LINE_NO)
	LD	DE,ERR_UNK_MNEM
	JP	ADD_ERROR

;==============================================================================
; Tier 2 Centered 7-Bit ASCII Modals (80x24 & 120x40)
;==============================================================================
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
	; Measure text length (clamped to URT_INNER)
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
	; Compute left pad if centered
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

;------------------------------------------------------------------------------
; Formatting Helpers: FMT_STR, FMT_DEC16, FMT_HEX16 -> append to (DE)
;------------------------------------------------------------------------------
FMT_STR:
	; Copy null-terminated HL to DE; returns DE at null terminator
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
	; Format HL as 4 uppercase hex digits at DE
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
	CP	'9' + 1
	JR	C,FH4_ST
	ADD	A,7
FH4_ST:
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	RET

FMT_DEC16:
	; Format unsigned 16-bit HL as decimal string at DE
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
	LD	A,'0' - 1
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
; SHOW_WAIT_MODAL: Centered 50x7 Non-Blocking Processing Wait Modal
;------------------------------------------------------------------------------
SHOW_WAIT_MODAL:
	LD	A,(HOST_ROWS)
	SUB	7
	SRL	A
	LD	(MOD_TOP),A
	LD	A,(HOST_COLS)
	SUB	50
	SRL	A
	INC	A
	LD	(MOD_LEFT),A

	LD	A,(MOD_TOP)
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	LD	B,50
	LD	C,'='
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_WAIT_HDR
	LD	A,3			; inv + center
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER

	; Row 3: "Assembling <SRC> -> <OUT>"
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_WAIT_PRE
	CALL	FMT_STR
	LD	HL,SRC_NAME_STR
	CALL	FMT_STR
	LD	HL,STR_WAIT_ARR
	CALL	FMT_STR
	LD	HL,OUT_NAME_STR
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	LD	A,2			; center
	CALL	UI_ROW_TEXT

	; Row 4: "Pass 1: Collecting symbols..."
	INC	H
	LD	DE,STR_WAIT_P1
	LD	A,2
	CALL	UI_ROW_TEXT

	; Row 5: "Please wait..."
	INC	H
	LD	DE,STR_WAIT_MSG
	LD	A,2
	CALL	UI_ROW_TEXT

	; Row 6: Bottom border
	INC	H
	LD	C,'='
	CALL	UI_BORDER
	RET

;------------------------------------------------------------------------------
; UPDATE_WAIT_PASS2: Update Pass status row in-place before Pass 2 begins
;------------------------------------------------------------------------------
UPDATE_WAIT_PASS2:
	LD	A,(MOD_TOP)
	ADD	A,4
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	LD	B,50
	LD	DE,STR_WAIT_P2
	LD	A,2
	CALL	UI_ROW_TEXT
	RET

;------------------------------------------------------------------------------
; SHOW_SUCCESS_MODAL: Centered 60x11 Build Report Modal
;------------------------------------------------------------------------------
SHOW_SUCCESS_MODAL:
	; Compute top = (HOST_ROWS - 11) / 2, left = (HOST_COLS - 60) / 2 + 1
	LD	A,(HOST_ROWS)
	SUB	11
	SRL	A
	LD	(MOD_TOP),A
	LD	A,(HOST_COLS)
	SUB	60
	SRL	A
	INC	A
	LD	(MOD_LEFT),A

	LD	A,(MOD_TOP)
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	LD	B,60
	LD	C,'='
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_REP_HDR
	LD	A,3			; inv + center
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'-'
	CALL	UI_BORDER

	; Row 3: Source  : <SRC_NAME_STR> (<TOTAL_LINES> lines)
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_LBL_SRC
	CALL	FMT_STR
	LD	HL,SRC_NAME_STR
	CALL	FMT_STR
	LD	HL,STR_LPAREN
	CALL	FMT_STR
	LD	HL,(TOTAL_LINES)
	CALL	FMT_DEC16
	LD	HL,STR_LINES_END
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; Row 4: Output  : <OUT_NAME_STR> (OK)
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_LBL_OUT
	CALL	FMT_STR
	LD	HL,OUT_NAME_STR
	CALL	FMT_STR
	LD	HL,STR_OK_TAG
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; Row 5: Origin  : 0100H .. <END>H
	INC	H
	PUSH	BC
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_LBL_ORG
	CALL	FMT_STR
	LD	HL,(OUT_TOTAL_BYTES)
	LD	A,H
	OR	L
	JR	Z,SSM_END0
	DEC	HL
SSM_END0:
	LD	BC,COM_ORIGIN
	ADD	HL,BC
	CALL	FMT_HEX16
	LD	A,'H'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	POP	HL
	POP	BC
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; Row 6: Size    : <BYTES> bytes (<RECS> CP/M records)
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_LBL_SIZE
	CALL	FMT_STR
	LD	HL,(OUT_TOTAL_BYTES)
	CALL	FMT_DEC16
	LD	HL,STR_BYTES_L
	CALL	FMT_STR
	LD	HL,(OUT_REC_NUM)
	CALL	FMT_DEC16
	LD	HL,STR_RECS_END
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	; Row 7: Symbols : <SYM_COUNT> defined   Errors : 0
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_LBL_SYMS
	CALL	FMT_STR
	LD	HL,(SYM_COUNT)
	CALL	FMT_DEC16
	LD	HL,STR_ERR0_END
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	XOR	A
	CALL	UI_ROW_TEXT

	INC	H
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	(MOD_FTR_ROW),HL
	LD	DE,STR_REP_FTR
	LD	A,2			; center
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'='
	CALL	UI_BORDER

SSM_WAIT:
	CALL	READ_NAV_KEY
	CP	'r'
	JR	Z,SSM_RUN
	CP	'R'
	JR	Z,SSM_RUN
	CP	'd'
	JR	Z,SSM_DBG
	CP	'D'
	JR	Z,SSM_DBG
	CP	's'
	JR	Z,SSM_SYM
	CP	'S'
	JR	Z,SSM_SYM
	CP	27
	JR	Z,SSM_CLOSE
	CP	13
	JR	Z,SSM_CLOSE
	CP	10
	JR	Z,SSM_CLOSE
	CP	' '
	JR	Z,SSM_CLOSE
	CP	'q'
	JR	Z,SSM_CLOSE
	CP	'Q'
	JR	Z,SSM_CLOSE
	JR	SSM_WAIT
SSM_CLOSE:
	XOR	A
	RET
SSM_RUN:
	LD	A,1
	RET
SSM_DBG:
	LD	A,2
	RET

SSM_SYM:
	CALL	EXPORT_SYM_FILE
	LD	HL,(MOD_FTR_ROW)
	LD	B,60
	LD	DE,STR_SYM_OK
	JR	NC,SSM_S_SHOW
	LD	DE,STR_SYM_ERR
SSM_S_SHOW:
	LD	A,2
	CALL	UI_ROW_TEXT
	JR	SSM_WAIT

;------------------------------------------------------------------------------
; EXPORT_SYM_FILE: Write <STEM>.SYM (NAME = XXXXH) via BDOS 22/34/16
;------------------------------------------------------------------------------
EXPORT_SYM_FILE:
	; Build <STEM>.SYM in OUT_FCB_SAV (copying drive + 8B stem from OUT_FCB)
	LD	HL,OUT_FCB
	LD	DE,OUT_FCB_SAV
	LD	BC,9
	LDIR
	LD	HL,OUT_FCB_SAV + 9
	LD	(HL),'S'
	INC	HL
	LD	(HL),'Y'
	INC	HL
	LD	(HL),'M'
	INC	HL
	LD	B,24
	XOR	A
ESF_Z:
	LD	(HL),A
	INC	HL
	DJNZ	ESF_Z
	; Delete existing .SYM, create new .SYM
	LD	HL,OUT_FCB_SAV
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,19
	CALL	HOST_BDOS
	LD	HL,OUT_FCB_SAV
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	LD	DE,(FAR_FCB_PTR)
	LD	C,22
	CALL	HOST_BDOS
	CP	0FFH
	JR	Z,ESF_FAIL

	CALL	ZERO_SEC_BUF
	XOR	A
	LD	(OUT_SEC_POS),A
	LD	HL,0
	LD	(OUT_REC_NUM),HL

	; Iterate all SYM_SLOTS (512) entries in SYM_TABLE
	LD	HL,SYM_TABLE
	LD	BC,SYM_SLOTS
ESF_LP:
	PUSH	BC
	PUSH	HL
	LD	A,(HL)
	OR	A
	JR	Z,ESF_NXT
	; Format "NAME         = XXXXH\r\n" into UI_LINE_BUF
	LD	DE,UI_LINE_BUF
	LD	B,13
ESF_NM:
	LD	A,(HL)
	OR	A
	JR	Z,ESF_PAD
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	ESF_NM
	JR	ESF_EQ
ESF_PAD:
	LD	A,' '
	LD	(DE),A
	INC	DE
	DJNZ	ESF_PAD
ESF_EQ:
	LD	A,' '
	LD	(DE),A
	INC	DE
	LD	A,'='
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE
	POP	HL
	PUSH	HL
	LD	BC,14
	ADD	HL,BC
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	LD	H,B
	LD	L,C
	CALL	FMT_HEX16
	LD	A,'H'
	LD	(DE),A
	INC	DE
	LD	A,13
	LD	(DE),A
	INC	DE
	LD	A,10
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	; Stream UI_LINE_BUF bytes via EMIT_RAW_PASS2
	LD	HL,UI_LINE_BUF
ESF_WR:
	LD	A,(HL)
	OR	A
	JR	Z,ESF_NXT
	PUSH	HL
	CALL	EMIT_RAW_PASS2
	POP	HL
	INC	HL
	JR	ESF_WR
ESF_NXT:
	POP	HL
	LD	DE,SYM_ENT_SIZE
	ADD	HL,DE
	POP	BC
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,ESF_LP

	LD	A,1AH			; CP/M text EOF marker
	CALL	EMIT_RAW_PASS2
	CALL	COM_CLOSE
	OR	A
	RET
ESF_FAIL:
	SCF
	RET

;------------------------------------------------------------------------------
; SHOW_ERROR_MODAL: Scrollable Error List; returns HL = jump line (or 0)
;------------------------------------------------------------------------------
SHOW_ERROR_MODAL:
	XOR	A
	LD	(ERR_CUR),A
	LD	(ERR_TOP),A

	LD	A,(HOST_ROWS)
	SUB	14
	SRL	A
	LD	(MOD_TOP),A
	LD	A,(HOST_COLS)
	SUB	60
	SRL	A
	INC	A
	LD	(MOD_LEFT),A

SEM_REDRAW:
	; Clamp scroll window (8 visible rows)
	LD	A,(ERR_CUR)
	LD	B,A
	LD	A,(ERR_TOP)
	CP	B
	JR	C,SEM_CHK_BOT
	JR	Z,SEM_DRAW
	LD	A,B
	LD	(ERR_TOP),A
	JR	SEM_DRAW
SEM_CHK_BOT:
	ADD	A,8
	DEC	A
	CP	B
	JR	NC,SEM_DRAW
	LD	A,B
	SUB	7
	LD	(ERR_TOP),A

SEM_DRAW:
	LD	A,(MOD_TOP)
	LD	H,A
	LD	A,(MOD_LEFT)
	LD	L,A
	LD	B,60
	LD	C,'='
	CALL	UI_BORDER

	; Header: "Z80 ASSEMBLER - N ERROR(S)"
	INC	H
	PUSH	HL
	LD	DE,UI_LINE_BUF
	LD	HL,STR_ERR_HDR1
	CALL	FMT_STR
	LD	A,(ERR_COUNT)
	LD	L,A
	LD	H,0
	CALL	FMT_DEC16
	LD	HL,STR_ERR_HDR2
	CALL	FMT_STR
	POP	HL
	LD	DE,UI_LINE_BUF
	LD	A,3			; inv + center
	CALL	UI_ROW_TEXT

	INC	H
	LD	C,'-'
	CALL	UI_BORDER

	; Draw 8 error rows
	LD	C,0			; C = visual row 0..7
SEM_RLP:
	INC	H
	PUSH	BC
	PUSH	HL
	LD	A,(ERR_TOP)
	ADD	A,C
	LD	B,A			; B = error index
	LD	A,(ERR_COUNT)
	CP	B
	JR	Z,SEM_EMPTY_ROW
	JR	C,SEM_EMPTY_ROW

	; Format ">Line NNNN: <msg>"
	PUSH	BC
	LD	DE,UI_LINE_BUF
	LD	A,(ERR_CUR)
	CP	B
	LD	A,' '
	JR	NZ,SEM_NSEL
	LD	A,'>'
SEM_NSEL:
	LD	(DE),A
	INC	DE
	LD	HL,STR_LINE_PFX
	CALL	FMT_STR
	; Locate ERR_TABLE + B * 32
	LD	L,B
	LD	H,0
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	LD	BC,ERR_TABLE
	ADD	HL,BC
	LD	C,(HL)
	INC	HL
	LD	B,(HL)			; BC = line_no
	INC	HL			; HL = msg ptr
	PUSH	HL
	LD	H,B
	LD	L,C
	CALL	FMT_DEC16
	LD	A,':'
	LD	(DE),A
	INC	DE
	LD	A,' '
	LD	(DE),A
	INC	DE
	POP	HL
	CALL	FMT_STR
	POP	BC			; B = error index
	POP	HL			; H = row, L = col
	LD	A,(ERR_CUR)
	CP	B
	LD	A,0
	JR	NZ,SEM_EMROW
	LD	A,1			; inverse highlight
SEM_EMROW:
	LD	B,60
	LD	DE,UI_LINE_BUF
	CALL	UI_ROW_TEXT
	JR	SEM_NEXT_R

SEM_EMPTY_ROW:
	POP	HL
	LD	B,60
	LD	DE,STR_EMPTY
	XOR	A
	CALL	UI_ROW_TEXT

SEM_NEXT_R:
	POP	BC
	INC	C
	LD	A,C
	CP	8
	JR	NZ,SEM_RLP

	INC	H
	LD	B,60
	LD	C,'-'
	CALL	UI_BORDER
	INC	H
	LD	DE,STR_ERR_FTR
	LD	A,2			; center
	CALL	UI_ROW_TEXT
	INC	H
	LD	C,'='
	CALL	UI_BORDER

SEM_KEY:
	CALL	READ_NAV_KEY
	CP	13
	JR	Z,SEM_ENTER
	CP	10
	JR	Z,SEM_ENTER
	CP	'q'
	JR	Z,SEM_CANCEL
	CP	'Q'
	JR	Z,SEM_CANCEL
	CP	27
	JR	Z,SEM_CANCEL
	CP	80H
	JR	Z,SEM_UP
	CP	81H
	JR	Z,SEM_DOWN
	JR	SEM_KEY

SEM_UP:
	LD	A,(ERR_CUR)
	OR	A
	JR	Z,SEM_KEY
	DEC	A
	LD	(ERR_CUR),A
	JP	SEM_REDRAW

SEM_DOWN:
	LD	A,(ERR_CUR)
	INC	A
	LD	B,A
	LD	A,(ERR_COUNT)
	CP	B
	JR	Z,SEM_KEY
	JR	C,SEM_KEY
	LD	A,B
	LD	(ERR_CUR),A
	JP	SEM_REDRAW

SEM_ENTER:
	LD	A,(ERR_CUR)
	LD	L,A
	LD	H,0
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	LD	DE,ERR_TABLE
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	EX	DE,HL			; HL = selected 1-based line_no
	RET

SEM_CANCEL:
	LD	HL,0
	RET

;==============================================================================
; Action 1: About Modal
;==============================================================================
DO_Z80ASM_ABOUT:
	CALL	INIT_HOST_API
	JP	C,ZA_INIT_ERR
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
	CALL	READ_NAV_KEY
	CP	27
	JR	Z,ABT_DONE
	CP	13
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
	CALL	HOST_CHECK_KEY
	OR	A
	RET	NZ
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,WEF_LP
	RET

; Read key and decode Up (80H) / Down (81H), draining full CSI/SS3 tails.
READ_NAV_KEY:
	CALL	HOST_GET_KEY
	CP	27
	RET	NZ
	CALL	WAIT_ESC_FOLLOW
	JR	NZ,RNK_SEQ
	LD	A,27
	RET
RNK_SEQ:
	CALL	HOST_GET_KEY
	CP	'['
	JR	Z,RNK_CSI
	CP	'O'
	JR	Z,RNK_SS3
	XOR	A
	RET
RNK_SS3:
	CALL	WAIT_ESC_FOLLOW
	JR	Z,RNK_IGN
	CALL	HOST_GET_KEY
	JR	RNK_FIN
RNK_CSI:
	CALL	WAIT_ESC_FOLLOW
	JR	Z,RNK_IGN
	CALL	HOST_GET_KEY
	CP	40H
	JR	C,RNK_CSI
	CP	7FH
	JR	NC,RNK_CSI
RNK_FIN:
	CP	'A'
	JR	NZ,RNK_CHK_B
	LD	A,80H
	RET
RNK_CHK_B:
	CP	'B'
	JR	NZ,RNK_IGN
	LD	A,81H
	RET
RNK_IGN:
	XOR	A
	RET

;==============================================================================
; Lookup Tables
;==============================================================================
K_REG_TBL:
	DB	"B",0,   OPK_REG8,  0
	DB	"C",0,   OPK_REG8,  1
	DB	"D",0,   OPK_REG8,  2
	DB	"E",0,   OPK_REG8,  3
	DB	"H",0,   OPK_REG8,  4
	DB	"L",0,   OPK_REG8,  5
	DB	"A",0,   OPK_REG8,  7
	DB	"I",0,   OPK_REG_I, 0
	DB	"R",0,   OPK_REG_R, 0
	DB	"BC",0,  OPK_REG16, 0
	DB	"DE",0,  OPK_REG16, 1
	DB	"HL",0,  OPK_REG16, 2
	DB	"SP",0,  OPK_REG16, 3
	DB	"AF",0,  OPK_REG16, 4
	DB	"IX",0,  OPK_REG16, 5
	DB	"IY",0,  OPK_REG16, 6
	DB	"AF'",0, OPK_REG16, 7
	DB	0

K_COND_TBL:
	DB	"NZ",0, "Z",0, "NC",0, "C",0
	DB	"PO",0, "PE",0, "P",0, "M",0
	DB	0

K_IMPLIED:
	DB	"NOP",0,  000H, 000H
	DB	"RLCA",0, 000H, 007H
	DB	"RRCA",0, 000H, 00FH
	DB	"RLA",0,  000H, 017H
	DB	"RRA",0,  000H, 01FH
	DB	"DAA",0,  000H, 027H
	DB	"CPL",0,  000H, 02FH
	DB	"SCF",0,  000H, 037H
	DB	"CCF",0,  000H, 03FH
	DB	"HALT",0, 000H, 076H
	DB	"EXX",0,  000H, 0D9H
	DB	"DI",0,   000H, 0F3H
	DB	"EI",0,   000H, 0FBH
	DB	"NEG",0,  0EDH, 044H
	DB	"RETN",0, 0EDH, 045H
	DB	"RETI",0, 0EDH, 04DH
	DB	"RRD",0,  0EDH, 067H
	DB	"RLD",0,  0EDH, 06FH
	DB	"LDI",0,  0EDH, 0A0H
	DB	"CPI",0,  0EDH, 0A1H
	DB	"INI",0,  0EDH, 0A2H
	DB	"OUTI",0, 0EDH, 0A3H
	DB	"LDD",0,  0EDH, 0A8H
	DB	"CPD",0,  0EDH, 0A9H
	DB	"IND",0,  0EDH, 0AAH
	DB	"OUTD",0, 0EDH, 0ABH
	DB	"LDIR",0, 0EDH, 0B0H
	DB	"CPIR",0, 0EDH, 0B1H
	DB	"INIR",0, 0EDH, 0B2H
	DB	"OTIR",0, 0EDH, 0B3H
	DB	"LDDR",0, 0EDH, 0B8H
	DB	"CPDR",0, 0EDH, 0B9H
	DB	"INDR",0, 0EDH, 0BAH
	DB	"OTDR",0, 0EDH, 0BBH
	DB	0

K_DISPATCH:
	DB	"LD",0
	DW	ENC_LD
	DB	0
	DB	"ADD",0
	DW	ENC_ALU
	DB	0
	DB	"ADC",0
	DW	ENC_ALU
	DB	1
	DB	"SUB",0
	DW	ENC_ALU
	DB	2
	DB	"SBC",0
	DW	ENC_ALU
	DB	3
	DB	"AND",0
	DW	ENC_ALU
	DB	4
	DB	"XOR",0
	DW	ENC_ALU
	DB	5
	DB	"OR",0
	DW	ENC_ALU
	DB	6
	DB	"CP",0
	DW	ENC_ALU
	DB	7
	DB	"INC",0
	DW	ENC_INC_DEC
	DB	0
	DB	"DEC",0
	DW	ENC_INC_DEC
	DB	1
	DB	"PUSH",0
	DW	ENC_PUSH_POP
	DB	0
	DB	"POP",0
	DW	ENC_PUSH_POP
	DB	1
	DB	"EX",0
	DW	ENC_EX
	DB	0
	DB	"RLC",0
	DW	ENC_ROT
	DB	0
	DB	"RRC",0
	DW	ENC_ROT
	DB	1
	DB	"RL",0
	DW	ENC_ROT
	DB	2
	DB	"RR",0
	DW	ENC_ROT
	DB	3
	DB	"SLA",0
	DW	ENC_ROT
	DB	4
	DB	"SRA",0
	DW	ENC_ROT
	DB	5
	DB	"SRL",0
	DW	ENC_ROT
	DB	7
	DB	"BIT",0
	DW	ENC_BITOP
	DB	40H
	DB	"RES",0
	DW	ENC_BITOP
	DB	80H
	DB	"SET",0
	DW	ENC_BITOP
	DB	0C0H
	DB	"JP",0
	DW	ENC_JP
	DB	0
	DB	"JR",0
	DW	ENC_JR_DJNZ
	DB	0
	DB	"DJNZ",0
	DW	ENC_JR_DJNZ
	DB	1
	DB	"CALL",0
	DW	ENC_CALL
	DB	0
	DB	"RET",0
	DW	ENC_RET
	DB	0
	DB	"IN",0
	DW	ENC_IN_OUT
	DB	0
	DB	"OUT",0
	DW	ENC_IN_OUT
	DB	1
	DB	"RST",0
	DW	ENC_RST
	DB	0
	DB	"IM",0
	DW	ENC_IM
	DB	0
	DB	"DW",0
	DW	DIR_DW
	DB	0
	DB	"DEFW",0
	DW	DIR_DW
	DB	0
	DB	"DS",0
	DW	DIR_DS
	DB	0
	DB	"DEFS",0
	DW	DIR_DS
	DB	0
	DB	0

;==============================================================================
; Strings & Keywords
;==============================================================================
KW_ORG:		DB	"ORG",0
KW_EQU:		DB	"EQU",0
KW_END:		DB	"END",0
KW_INCLUDE:	DB	"INCLUDE",0
KW_IF:		DB	"IF",0
KW_IFDEF:	DB	"IFDEF",0
KW_IFNDEF:	DB	"IFNDEF",0
KW_ELSE:	DB	"ELSE",0
KW_ENDIF:	DB	"ENDIF",0
KW_DB:		DB	"DB",0
KW_DEFB:	DB	"DEFB",0
KW_DEFM:	DB	"DEFM",0
KW_LOW:		DB	"LOW",0
KW_HIGH:	DB	"HIGH",0
KW_HL:		DB	"HL",0
KW_BC:		DB	"BC",0
KW_DE:		DB	"DE",0
KW_SP:		DB	"SP",0
KW_C:		DB	"C",0
KW_IND_HL:	DB	"(HL)",0
KW_IND_IX:	DB	"(IX)",0
KW_IND_IY:	DB	"(IY)",0

STR_DEF_NAME:	DB	"OUT     "
STR_UNTITLED:	DB	"(Untitled)",0
STR_EMPTY:	DB	0
ANSI_INV_ON:	DB	27,"[7m",0
ANSI_INV_OFF:	DB	27,"[0m",0

STR_WAIT_HDR:	DB	"Z80 ASSEMBLER (Z80ASM)",0
STR_WAIT_PRE:	DB	"Assembling ",0
STR_WAIT_ARR:	DB	" -> ",0
STR_WAIT_P1:	DB	"Pass 1: Collecting symbols...",0
STR_WAIT_P2:	DB	"Pass 2: Generating binary...",0
STR_WAIT_MSG:	DB	"Please wait...",0

STR_REP_HDR:	DB	"Z80 ASSEMBLER REPORT",0
STR_LBL_SRC:	DB	"  Source  : ",0
STR_LPAREN:	DB	" (",0
STR_LINES_END:	DB	" lines)",0
STR_LBL_OUT:	DB	"  Output  : ",0
STR_OK_TAG:	DB	" (OK)",0
STR_LBL_ORG:	DB	"  Origin  : 0100H .. ",0
STR_LBL_SIZE:	DB	"  Size    : ",0
STR_BYTES_L:	DB	" bytes (",0
STR_RECS_END:	DB	" CP/M records)",0
STR_LBL_SYMS:	DB	"  Symbols : ",0
STR_ERR0_END:	DB	" defined   Errors : 0",0
STR_REP_FTR:	DB	"[R] Run  [D] Debug  [S] Write .SYM  [ESC] Close",0
STR_SYM_OK:	DB	"Wrote .SYM   [R] Run  [D] Debug  [ESC] Close",0
STR_SYM_ERR:	DB	"Failed .SYM  [R] Run  [D] Debug  [ESC] Close",0

STR_ERR_HDR1:	DB	"Z80 ASSEMBLER - ",0
STR_ERR_HDR2:	DB	" ERROR(S)",0
STR_LINE_PFX:	DB	"Line ",0
STR_ERR_FTR:	DB	"[Up/Dn] Select  [Enter] Jump  [ESC] Close",0

STR_ABT_HDR:	DB	"ABOUT Z80ASM.PRL",0
STR_ABT_L1:
	DB	"  Z80ASM.PRL v"
	INCLUDE	"ver_gen/ver_z80asm_raw.inc"
	DB	" - 2-Pass Zilog Z80 Assembler", 0
STR_ABT_L2:	DB	"  Target : CP/M .COM (0100H) via BDOS 34",0
STR_ABT_L3:	DB	"  Memory : 32KB Far RAM Class (DYNAMIC)",0
STR_ABT_FTR:	DB	"[Enter] / [ESC] Close",0

STAT_OK_MSG:	DB	"Z80ASM: Build succeeded (.COM)",0
STAT_ERR_MSG:	DB	"Z80ASM: Assembly errors found",0

ERR_DISK_FULL:	DB	"Cannot create .COM file",0
ERR_WRITE_FAIL:	DB	"Disk write error",0
ERR_BELOW_ORG:	DB	"ORG below COM origin 0100H",0
ERR_DUP_SYM:	DB	"Duplicate symbol",0
ERR_SYM_FULL:	DB	"Symbol table full",0
ERR_UNDEF_SYM:	DB	"Undefined symbol",0
ERR_IDX_RNG:	DB	"Index disp out of range",0
ERR_JR_RNG:	DB	"Relative jump out of range",0
ERR_BAD_OP:	DB	"Invalid operand(s)",0
ERR_UNK_MNEM:	DB	"Unknown instruction",0
ERR_UNCL_IF:	DB	"Unclosed IF block",0
ERR_IF_NEST:	DB	"IF nesting too deep",0
ERR_BAD_IF:	DB	"Misplaced ELSE/ENDIF",0
ERR_INC_NEST:	DB	"INCLUDE nesting too deep",0
ERR_INC_OPEN:	DB	"Cannot open INCLUDE file",0

;==============================================================================
; Variables & Far RAM BSS Workspace
;==============================================================================
HOST_API_PTR:	DW	0
ACTIVE_LINE_PTR: DW	0
PTR_CUR_ROW:	DW	0
PTR_TOTAL_LINES: DW	0
WORK_FCB_PTR:	DW	0
FAR_DMA_PTR:	DW	0
FAR_FCB_PTR:	DW	0
HOST_COLS:	DB	80
HOST_ROWS:	DB	24
HCV_TMP:	DW	0
PUTC_SAV:	DB	0
LOC_ARG:	DW	0
BDOS_DE_SAV:	DW	0
BDOS_C_SAV:	DB	0

CUR_PASS:	DB	1
END_SEEN:	DB	0
ERR_COUNT:	DB	0
TOTAL_LINES:	DW	0
ORIG_CUR_ROW:	DW	0
CUR_ROW_IDX:	DW	0
CUR_LINE_NO:	DW	0
CUR_PC:		DW	0100H
NEXT_EMIT_PC:	DW	0100H
SYM_COUNT:	DW	0
OUT_REC_NUM:	DW	0
OUT_TOTAL_BYTES: DW	0
OUT_SEC_POS:	DB	0
EMIT_SAV:	DB	0

EXPR_PTR:	DW	0
EXPR_UNRES:	DB	0
EXPR_ERR:	DB	0
PN_END_PTR:	DW	0
PN_BASE:	DB	10

PO_STR:		DW	0
PO_DST:		DW	0
OP1_K:		DB	0
OP1_R:		DB	0
OP1_V:		DW	0
OP2_K:		DB	0
OP2_R:		DB	0
OP2_V:		DW	0
CUR_SUBOP:	DB	0
NOPS:		DB	0
DS_CNT:		DW	0
DS_FILL:	DB	0
AL_START:	DW	0
AL_AFTER1:	DW	0
AL_AFTER2:	DW	0
AL_CUR_P:	DW	0
AL_ARGS_P:	DW	0

MOD_TOP:	DB	0
MOD_LEFT:	DB	0
MOD_FTR_ROW:	DW	0
COND_SP:	DB	0
COND_ACT:	DS	COND_MAX
COND_PAR:	DS	COND_MAX
COND_ELSE:	DS	COND_MAX
INC_DEPTH:	DB	0
INC_CUR_FRM:	DW	0
URT_FLG:	DB	0
URT_TXT:	DW	0
URT_INNER:	DB	0
URT_TLEN:	DB	0
URT_PADL:	DB	0
FD_OUT:		DW	0
FD_LEAD:	DB	0
ERR_CUR:	DB	0
ERR_TOP:	DB	0

OUT_FCB:	DS	36
OUT_FCB_SAV:	DS	36
OUT_NAME_STR:	DS	16
SRC_NAME_STR:	DS	16
SYM_KEY_BUF:	DS	14

; Uninitialized Far RAM BSS (accounted via mkprl.py --bss 11200)
ZA_BSS_BASE:
SYM_TABLE	EQU	ZA_BSS_BASE			; 8,192 B (512 * 16)
ERR_TABLE	EQU	SYM_TABLE + 8192		; 1,024 B (32 * 32)
OUT_SEC_BUF	EQU	ERR_TABLE + 1024		;   128 B
LINE_BUF	EQU	OUT_SEC_BUF + 128		;   256 B
CLEAN_BUF	EQU	LINE_BUF + 256			;   256 B
OP_BUFS		EQU	CLEAN_BUF + 256			;   384 B (8 * 48)
INNER_BUF	EQU	OP_BUFS + 384			;    64 B
TOK_BUF		EQU	INNER_BUF + 64			;    32 B
TOK1_BUF	EQU	TOK_BUF + 32			;    32 B
TOK2_BUF	EQU	TOK1_BUF + 32			;    32 B
UI_LINE_BUF	EQU	TOK2_BUF + 32			;    80 B
INC_STACK	EQU	UI_LINE_BUF + 80		;   504 B (3 * 168)
ZA_BSS_END	EQU	INC_STACK + (INC_MAX * INC_FRAME_SIZE)
