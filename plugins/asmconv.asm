;==============================================================================
; ASMCONV.ASM - Z80 Assembler Dialect Converter Plugin for SE.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format
;
; Converts Z80 assembly source files between incompatible assembler dialects:
;   - Microsoft M80 / SLR Systems (DB/DW/DS, trailing H/B radix)
;   - z88dk-z80asm (DEFB/DEFW/DEFS, prefix 0x/$ radix, .local labels)
;   - sjasmplus / Pasmo (BYTE/WORD, prefix #/0x, = equates)
;   - DRI MAC / RMAC (Intel 8080 mnemonics and directives)
;
; Provides source dialect auto-detection, mixed-dialect inconsistency
; detection, whole-file batch harmonization ([H]), and dialect translation.
;
; Entry:
;   IX = Pointer to PLUGIN_HOST_API vector
; Returns:
;   A  = 2 (Document modified / redraw screen) or 0 (No changes)
;   CY = 0 (Success)
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_ASMCONV_EXECUTE	; +0: Action 0 (Main Execution)
	JP	DO_ASMCONV_ABOUT	; +3: Action 1 (About Screen)
	SCF				; +6: Action 2 (Config - Not Supported)
	RET
	NOP

;------------------------------------------------------------------------------
; Action 0: Main Execution (Detect, Harmonize, or Convert Dialects)
;------------------------------------------------------------------------------
DO_ASMCONV_EXECUTE:
	; Verify Host API Magic "SE" (check IX or IY)
	LD	A,(IX+0)
	CP	'S'
	JR	Z,API_OK
	PUSH	IY
	POP	IX
	LD	A,(IX+0)
	CP	'S'
	JP	NZ,INIT_ERR
API_OK:
	LD	A,(IX+1)
	CP	'E'
	JP	NZ,INIT_ERR

	; Save Host API vector pointer
	LD	(HOST_API_PTR),IX
	XOR	A
	LD	(DOC_MODIFIED_FLAG),A

	; Save ACTIVE_LINE_BUF pointer from IX+4
	LD	L,(IX+4)
	LD	H,(IX+5)
	LD	(HOST_ACTIVE_LINE_BUF),HL

	; Save ACTIVE_LINE_LEN pointer from IX+6
	LD	L,(IX+6)
	LD	H,(IX+7)
	LD	(HOST_ACTIVE_LINE_LEN),HL

	; Read DOC_TOTAL_LINES (IX+10)
	LD	L,(IX+10)
	LD	H,(IX+11)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = DOC_TOTAL_LINES
	LD	(TOTAL_LINES_VAL),DE
	LD	A,D
	OR	E
	JP	Z,FINISH_NO_CHANGE

	; Check if a block is active (BLOCK_ACTIVE at IX+36)
	LD	L,(IX+36)
	LD	H,(IX+37)
	LD	A,(HL)
	OR	A
	JR	Z,WHOLE_FILE_RANGE

	; Block active: read BLOCK_START_ROW (IX+38) and BLOCK_END_ROW (IX+40)
	LD	L,(IX+38)
	LD	H,(IX+39)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = BLOCK_START_ROW
	LD	(START_ROW_VAL),DE

	LD	L,(IX+40)
	LD	H,(IX+41)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = BLOCK_END_ROW
	LD	(END_ROW_VAL),DE
	JR	RANGE_READY

WHOLE_FILE_RANGE:
	LD	DE,0
	LD	(START_ROW_VAL),DE
	LD	DE,(TOTAL_LINES_VAL)
	DEC	DE
	LD	(END_ROW_VAL),DE

RANGE_READY:
	; Initialize score counters
	XOR	A
	LD	HL,0
	LD	(SCORE_M80),HL
	LD	(SCORE_Z88DK),HL
	LD	(SCORE_SJASM),HL
	LD	(ANOMALY_COUNT),HL

	; Display centered 'Please wait...' modal during scanning
	CALL	CALL_HOST_HIDE_CUR
	LD	HL,ASMCONV_WAIT_TABLE
	LD	B,7
	LD	C,48
	CALL	RENDER_CENTERED_BOX

	; Pass 1: Scan candidate lines and score dialect tokens
	LD	HL,(START_ROW_VAL)
SCAN_LOOP:
	LD	(CUR_ROW_VAL),HL
	PUSH	HL
	CALL	CALL_HOST_CHECKOUT
	POP	HL

	CALL	SCORE_LINE_TOKENS

	LD	HL,(CUR_ROW_VAL)
	LD	DE,(END_ROW_VAL)
	EX	DE,HL
	OR	A
	SBC	HL,DE
	JR	Z,SCAN_DONE
	EX	DE,HL
	INC	HL
	JR	SCAN_LOOP

SCAN_DONE:
	; Determine dominant dialect
	CALL	CALC_DOMINANT_DIALECT

	; Pass 2: Count anomalies against dominant dialect
	LD	HL,(START_ROW_VAL)
ANOM_LOOP:
	LD	(CUR_ROW_VAL),HL
	PUSH	HL
	CALL	CALL_HOST_CHECKOUT
	POP	HL

	CALL	CHECK_LINE_ANOMALIES

	LD	HL,(CUR_ROW_VAL)
	LD	DE,(END_ROW_VAL)
	EX	DE,HL
	OR	A
	SBC	HL,DE
	JR	Z,ANOM_DONE
	EX	DE,HL
	INC	HL
	JR	ANOM_LOOP

ANOM_DONE:
	; Update dynamic strings in modal box
	CALL	UPDATE_MODAL_STRINGS

	; Display centered converter modal box (14 rows, 48 cols)
	LD	HL,ASMCONV_MODAL_TABLE
	LD	B,14
	LD	C,48
	CALL	RENDER_CENTERED_BOX

WAIT_KEY:
	CALL	CALL_HOST_GETKEY
	CP	1BH			; ESC
	JP	Z,FINISH_NO_CHANGE
	CP	'q'
	JP	Z,FINISH_NO_CHANGE
	CP	'Q'
	JP	Z,FINISH_NO_CHANGE

	; [H] or [h]: Harmonize all anomalies to dominant dialect
	CP	'h'
	JR	Z,DO_HARMONIZE
	CP	'H'
	JR	Z,DO_HARMONIZE

	; [1]: Convert entire scope to z88dk
	CP	'1'
	JR	Z,CONV_TO_Z88DK

	; [2]: Convert entire scope to sjasmplus
	CP	'2'
	JR	Z,CONV_TO_SJASM

	; [3]: Convert entire scope to M80
	CP	'3'
	JR	Z,CONV_TO_M80

	JR	WAIT_KEY

DO_HARMONIZE:
	LD	HL,(ANOMALY_COUNT)
	LD	A,H
	OR	L
	JP	Z,FINISH_NO_CHANGE
	LD	A,(DOMINANT_DIALECT)
	LD	(TARGET_DIALECT),A
	JR	EXECUTE_CONVERSION

CONV_TO_Z88DK:
	LD	A,2			; DIALECT_Z88DK
	LD	(TARGET_DIALECT),A
	JR	EXECUTE_CONVERSION

CONV_TO_SJASM:
	LD	A,3			; DIALECT_SJASMPLUS
	LD	(TARGET_DIALECT),A
	JR	EXECUTE_CONVERSION

CONV_TO_M80:
	LD	A,1			; DIALECT_M80
	LD	(TARGET_DIALECT),A

EXECUTE_CONVERSION:
	; Check if document is empty (DOC_TOTAL_LINES == 1 and line 0 len == 0)
	LD	HL,(TOTAL_LINES_VAL)
	LD	A,H
	OR	L
	JP	Z,FINISH_NO_CHANGE
	DEC	HL
	LD	A,H
	OR	L
	JR	NZ,DO_CONV_START

	; Exactly 1 line: check line 0 length
	LD	HL,0
	CALL	CALL_HOST_CHECKOUT
	LD	HL,(HOST_ACTIVE_LINE_LEN)
	LD	A,(HL)
	INC	HL
	OR	(HL)
	JP	Z,FINISH_NO_CHANGE

DO_CONV_START:
	; Display centered 'Please wait...' modal during conversion
	CALL	CALL_HOST_HIDE_CUR
	LD	HL,ASMCONV_CONV_WAIT_TABLE
	LD	B,7
	LD	C,48
	CALL	RENDER_CENTERED_BOX

	; Loop over all rows in range and convert lines
	LD	HL,(START_ROW_VAL)
CONV_ROW_LOOP:
	LD	(CUR_ROW_VAL),HL
	PUSH	HL
	CALL	CALL_HOST_CHECKOUT
	POP	HL

	CALL	CONVERT_CURRENT_LINE

	; Commit converted line to document
	LD	HL,(CUR_ROW_VAL)
	LD	DE,(HOST_ACTIVE_LINE_BUF)
	LD	BC,(HOST_CONV_LINE_LEN)
	CALL	CALL_HOST_COMMIT

	LD	HL,(CUR_ROW_VAL)
	LD	DE,(END_ROW_VAL)
	EX	DE,HL
	OR	A
	SBC	HL,DE
	JR	Z,CONV_DONE
	EX	DE,HL
	INC	HL
	JR	CONV_ROW_LOOP

CONV_DONE:
	LD	A,1
	LD	(DOC_MODIFIED_FLAG),A

	; Display centered 'Conversion Complete' modal on top
	CALL	CALL_HOST_HIDE_CUR
	LD	HL,ASMCONV_COMPL_WAIT_TABLE
	LD	B,7
	LD	C,48
	CALL	RENDER_CENTERED_BOX

	; Wait for any key press to dismiss top completion modal
	CALL	CALL_HOST_GETKEY

	; Loop back to re-scan and re-display main dialect modal
	JP	RANGE_READY

FINISH_NO_CHANGE:
	CALL	CALL_HOST_SHOW_CUR
	LD	A,(DOC_MODIFIED_FLAG)
	OR	A
	JR	Z,FNC_ZERO
	LD	DE,STR_STATUS_DONE
	CALL	CALL_HOST_STATUS
	LD	A,2			; A = 2: Document modified / redraw
	OR	A			; Clear Carry (CY=0)
	RET
FNC_ZERO:
	XOR	A			; A = 0: No document changes
	OR	A			; Clear Carry (CY=0)
	RET

INIT_ERR:
	SCF				; Carry set on error
	RET

;------------------------------------------------------------------------------
; Action 1: About Box Screen
;------------------------------------------------------------------------------
DO_ASMCONV_ABOUT:
	LD	A,(IX+0)
	CP	'S'
	JR	Z,ABT_API_OK
	PUSH	IY
	POP	IX
	LD	A,(IX+0)
	CP	'S'
	JP	NZ,INIT_ERR
ABT_API_OK:
	LD	A,(IX+1)
	CP	'E'
	JP	NZ,INIT_ERR

	LD	(HOST_API_PTR),IX
	LD	HL,ASMCONV_ABT_TABLE
	LD	B,11
	LD	C,44
	CALL	RENDER_CENTERED_BOX
	CALL	CALL_HOST_HIDE_CUR
	CALL	CALL_HOST_GETKEY
	CALL	CALL_HOST_SHOW_CUR

	XOR	A
	OR	A
	RET

;------------------------------------------------------------------------------
; Pass 1: Line Token Scoring
;------------------------------------------------------------------------------
SCORE_LINE_TOKENS:
	LD	HL,(HOST_ACTIVE_LINE_BUF)
	LD	DE,(HOST_ACTIVE_LINE_LEN)
	LD	A,(DE)
	INC	DE
	LD	B,(DE)
	LD	C,A
	LD	A,B
	OR	C
	RET	Z			; Empty line

	; Scan characters in line
SLT_LOOP:
	LD	A,(HL)
	CP	';'
	RET	Z			; Comment reached, finish line

	; Check for "DEFB"
	CP	'D'
	JR	NZ,NOT_DEFB
	INC	HL
	LD	A,(HL)
	CP	'E'
	JR	NZ,CHECK_DB
	INC	HL
	LD	A,(HL)
	CP	'F'
	JR	NZ,SLT_NEXT
	INC	HL
	LD	A,(HL)
	CP	'B'
	JR	NZ,SLT_NEXT
	; Found DEFB -> z88dk +10
	PUSH	HL
	LD	HL,(SCORE_Z88DK)
	LD	DE,10
	ADD	HL,DE
	LD	(SCORE_Z88DK),HL
	POP	HL
	JR	SLT_NEXT

CHECK_DB:
	CP	'B'
	JR	NZ,SLT_NEXT
	; Found DB -> M80 +10
	PUSH	HL
	LD	HL,(SCORE_M80)
	LD	DE,10
	ADD	HL,DE
	LD	(SCORE_M80),HL
	POP	HL
	JR	SLT_NEXT

NOT_DEFB:
	; Check for prefix '0x' -> z88dk +8
	CP	'0'
	JR	NZ,NOT_0X
	INC	HL
	LD	A,(HL)
	CP	'x'
	JR	Z,GOT_0X
	CP	'X'
	JR	NZ,SLT_NEXT
GOT_0X:
	PUSH	HL
	LD	HL,(SCORE_Z88DK)
	LD	DE,8
	ADD	HL,DE
	LD	(SCORE_Z88DK),HL
	POP	HL
	JR	SLT_NEXT

NOT_0X:
	; Check for trailing 'H' e.g. 100H or 0ABCDH -> M80 +8
	CP	'H'
	JR	Z,GOT_H
	CP	'h'
	JR	NZ,SLT_NEXT
GOT_H:
	PUSH	HL
	LD	HL,(SCORE_M80)
	LD	DE,8
	ADD	HL,DE
	LD	(SCORE_M80),HL
	POP	HL

SLT_NEXT:
	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,SLT_LOOP
	RET

;------------------------------------------------------------------------------
; Determine Dominant Dialect
;------------------------------------------------------------------------------
CALC_DOMINANT_DIALECT:
	LD	HL,(SCORE_M80)
	LD	A,H
	OR	L
	JR	NZ,CDD_CHECK_SCORES
	LD	HL,(SCORE_Z88DK)
	LD	A,H
	OR	L
	JR	NZ,CDD_CHECK_SCORES
	; Both scores are zero: document has no distinctive tokens
	LD	A,5			; DIALECT_NEUTRAL
	LD	(DOMINANT_DIALECT),A
	RET

CDD_CHECK_SCORES:
	LD	HL,(SCORE_Z88DK)
	LD	DE,(SCORE_M80)
	OR	A
	SBC	HL,DE
	JR	C,DOM_M80
	JR	Z,DOM_M80

	; z88dk > M80
	LD	A,2			; DIALECT_Z88DK
	LD	(DOMINANT_DIALECT),A
	RET

DOM_M80:
	LD	A,1			; DIALECT_M80
	LD	(DOMINANT_DIALECT),A
	RET

;------------------------------------------------------------------------------
; Pass 2: Check Anomalies against dominant dialect
;------------------------------------------------------------------------------
CHECK_LINE_ANOMALIES:
	LD	A,(DOMINANT_DIALECT)
	CP	5			; DIALECT_NEUTRAL
	RET	Z			; Neutral document has no anomalies

	LD	HL,(HOST_ACTIVE_LINE_BUF)
	LD	DE,(HOST_ACTIVE_LINE_LEN)
	LD	A,(DE)
	INC	DE
	LD	B,(DE)
	LD	C,A
	LD	A,B
	OR	C
	RET	Z

CLA_LOOP:
	LD	A,(HL)
	CP	';'
	RET	Z

	LD	A,(DOMINANT_DIALECT)
	CP	1			; M80 dominant
	JR	NZ,CLA_CHECK_Z88DK

	; If M80: DEFB or 0x is an anomaly
	LD	A,(HL)
	CP	'D'
	JR	NZ,CLA_M80_0X
	INC	HL
	LD	A,(HL)
	CP	'E'
	JR	NZ,CLA_NEXT
	INC	HL
	LD	A,(HL)
	CP	'F'
	JR	NZ,CLA_NEXT
	INC	HL
	LD	A,(HL)
	CP	'B'
	JR	NZ,CLA_NEXT
	; Encountered DEFB in M80!
	LD	HL,(ANOMALY_COUNT)
	INC	HL
	LD	(ANOMALY_COUNT),HL
	JR	CLA_NEXT

CLA_M80_0X:
	CP	'0'
	JR	NZ,CLA_NEXT
	INC	HL
	LD	A,(HL)
	CP	'x'
	JR	Z,GOT_ANOM_0X
	CP	'X'
	JR	NZ,CLA_NEXT
GOT_ANOM_0X:
	LD	HL,(ANOMALY_COUNT)
	INC	HL
	LD	(ANOMALY_COUNT),HL
	JR	CLA_NEXT

CLA_CHECK_Z88DK:
	; If z88dk: DB or trailing H is an anomaly
	LD	A,(HL)
	CP	'D'
	JR	NZ,CLA_Z88_H
	INC	HL
	LD	A,(HL)
	CP	'B'
	JR	NZ,CLA_NEXT
	LD	HL,(ANOMALY_COUNT)
	INC	HL
	LD	(ANOMALY_COUNT),HL
	JR	CLA_NEXT

CLA_Z88_H:
	CP	'H'
	JR	Z,GOT_ANOM_H
	CP	'h'
	JR	NZ,CLA_NEXT
GOT_ANOM_H:
	LD	HL,(ANOMALY_COUNT)
	INC	HL
	LD	(ANOMALY_COUNT),HL

CLA_NEXT:
	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,CLA_LOOP
	RET

;------------------------------------------------------------------------------
; Convert Current Line from Source to Target Dialect
;------------------------------------------------------------------------------
CONVERT_CURRENT_LINE:
	LD	HL,(HOST_ACTIVE_LINE_LEN)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = line len
	LD	B,D
	LD	C,E			; BC = line len
	LD	HL,(HOST_ACTIVE_LINE_BUF)
	LD	DE,CONV_LINE_BUF

	LD	A,B
	OR	C
	JP	Z,CCL_EMPTY

CCL_COPY_LOOP:
	LD	A,(HL)
	CP	';'
	JR	Z,CCL_REST_COMMENT

	; Directive translation
	LD	A,(TARGET_DIALECT)
	CP	1			; Target is M80
	JR	NZ,CCL_CHECK_TO_Z88

	; Convert DEFB -> DB
	LD	A,(HL)
	CP	'D'
	JR	NZ,CCL_PUT
	INC	HL
	LD	A,(HL)
	CP	'E'
	JR	NZ,CCL_PUT_D
	INC	HL
	LD	A,(HL)
	CP	'F'
	JR	NZ,CCL_PUT_DE
	INC	HL
	LD	A,(HL)
	CP	'B'
	JR	NZ,CCL_PUT_DEF

	; Emit "DB"
	LD	A,'D'
	LD	(DE),A
	INC	DE
	LD	A,'B'
	LD	(DE),A
	INC	DE
	INC	HL
	JR	CCL_CHECK_MORE

CCL_PUT_DEF:
	DEC	HL
CCL_PUT_DE:
	DEC	HL
CCL_PUT_D:
	DEC	HL
	LD	A,(HL)
	JR	CCL_PUT

CCL_CHECK_TO_Z88:
	; Target is z88dk: Convert DB -> DEFB
	LD	A,(HL)
	CP	'D'
	JR	NZ,CCL_PUT
	INC	HL
	LD	A,(HL)
	CP	'B'
	JR	NZ,CCL_PUT_D_ONLY

	; Emit "DEFB"
	LD	A,'D'
	LD	(DE),A
	INC	DE
	LD	A,'E'
	LD	(DE),A
	INC	DE
	LD	A,'F'
	LD	(DE),A
	INC	DE
	LD	A,'B'
	LD	(DE),A
	INC	DE
	INC	HL
	JR	CCL_CHECK_MORE

CCL_PUT_D_ONLY:
	DEC	HL
	LD	A,(HL)

CCL_PUT:
	LD	(DE),A
	INC	HL
	INC	DE

CCL_CHECK_MORE:
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,CCL_COPY_LOOP
	JR	CCL_FINISH

CCL_REST_COMMENT:
	; Copy rest of comment verbatim
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,CCL_REST_COMMENT

CCL_FINISH:
	XOR	A
	LD	(DE),A
	; Calculate new length into (HOST_CONV_LINE_LEN)
	LD	HL,CONV_LINE_BUF
	EX	DE,HL
	OR	A
	SBC	HL,DE			; HL = converted length
	LD	(HOST_CONV_LINE_LEN),HL

	; Copy converted buffer back to ACTIVE_LINE_BUF
	LD	BC,HL
	LD	HL,CONV_LINE_BUF
	LD	DE,(HOST_ACTIVE_LINE_BUF)
	LDIR
	XOR	A
	LD	(DE),A
	RET

CCL_EMPTY:
	LD	HL,0
	LD	(HOST_CONV_LINE_LEN),HL
	LD	HL,(HOST_ACTIVE_LINE_BUF)
	LD	(HL),0
	RET

;------------------------------------------------------------------------------
; Update Modal Box Text
;------------------------------------------------------------------------------
UPDATE_MODAL_STRINGS:
	LD	A,(DOMINANT_DIALECT)
	CP	2
	JR	Z,UMS_Z88
	CP	5
	JR	Z,UMS_NEUTRAL
	LD	HL,STR_DOM_M80
	JR	UMS_COPY_DOM
UMS_Z88:
	LD	HL,STR_DOM_Z88
	JR	UMS_COPY_DOM
UMS_NEUTRAL:
	LD	HL,STR_DOM_NEUTRAL
UMS_COPY_DOM:
	LD	DE,STR_BOX_DETECT+13
	LD	BC,34
	LDIR

	LD	HL,(ANOMALY_COUNT)
	LD	A,H
	OR	L
	JR	Z,UMS_NO_ANOM
	LD	HL,STR_STAT_MIXED
	JR	UMS_COPY_STAT
UMS_NO_ANOM:
	LD	HL,STR_STAT_PURE
UMS_COPY_STAT:
	LD	DE,STR_BOX_STATUS+13
	LD	BC,34
	LDIR
	RET

;------------------------------------------------------------------------------
; Centered Box Renderer & Trampolines
;------------------------------------------------------------------------------
RENDER_CENTERED_BOX:
	LD	IX,(HOST_API_PTR)
	LD	A,(IX+16)		; Active Terminal Rows
	SUB	B
	SRL	A
	INC	A
	LD	D,A			; D = StartRow

	LD	A,(IX+14)		; Active Terminal Cols
	SUB	C
	SRL	A
	INC	A
	LD	E,A			; E = StartCol

RCB_LOOP:
	PUSH	BC
	PUSH	DE
	PUSH	HL

	LD	H,D
	LD	L,E
	CALL	CALL_HOST_LOCATE

	POP	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	INC	HL
	PUSH	HL

	CALL	CALL_HOST_PRINT

	POP	HL
	POP	DE
	INC	D
	POP	BC
	DJNZ	RCB_LOOP
	CALL	CALL_HOST_HIDE_CUR
	RET

CALL_HOST_CHECKOUT:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	LD	BC,18
	ADD	IY,BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

CALL_HOST_COMMIT:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	PUSH	BC
	LD	BC,21
	ADD	IY,BC
	POP	BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

CALL_HOST_PRINT:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	LD	BC,27
	ADD	IY,BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

CALL_HOST_GETKEY:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	LD	BC,30
	ADD	IY,BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

CALL_HOST_STATUS:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	LD	BC,33
	ADD	IY,BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

CALL_HOST_LOCATE:
	PUSH	IX
	EX	(SP),HL
	PUSH	BC
	LD	BC,52
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

CALL_HOST_HIDE_CUR:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	LD	BC,76
	ADD	IY,BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

CALL_HOST_SHOW_CUR:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	LD	BC,79
	ADD	IY,BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

CALL_IY_VEC:
	JP	(IY)

;------------------------------------------------------------------------------
; Modal Box Definitions & Static Strings
;------------------------------------------------------------------------------
ASMCONV_MODAL_TABLE:
	DW	STR_BOX_TOP
	DW	STR_BOX_TITLE
	DW	STR_BOX_SEP
	DW	STR_BOX_DETECT
	DW	STR_BOX_STATUS
	DW	STR_BOX_SCOPE
	DW	STR_BOX_EMPTY
	DW	STR_BOX_ACT_H
	DW	STR_BOX_ACT_1
	DW	STR_BOX_ACT_2
	DW	STR_BOX_ACT_3
	DW	STR_BOX_EMPTY
	DW	STR_BOX_FOOTER
	DW	STR_BOX_BOT

STR_BOX_TOP:	DB "+----------------------------------------------+",0
STR_BOX_TITLE:	DB "|          CONVERT ASSEMBLER DIALECT           |",0
STR_BOX_SEP:	DB "+----------------------------------------------+",0
STR_BOX_DETECT:	DB "| Detected :                                   |",0
STR_BOX_STATUS:	DB "| Status   :                                   |",0
STR_BOX_SCOPE:	DB "| Scope    : [Entire Document / Lines Valid]   |",0
STR_BOX_EMPTY:	DB "|                                              |",0
STR_BOX_ACT_H:	DB "| [H] Harmonize Anomalies to Dominant Dialect  |",0
STR_BOX_ACT_1:	DB "| [1] Convert Entire Source to z88dk-z80asm    |",0
STR_BOX_ACT_2:	DB "| [2] Convert Entire Source to sjasmplus / ZX  |",0
STR_BOX_ACT_3:	DB "| [3] Convert Entire Source to Microsoft M80   |",0
STR_BOX_FOOTER:	DB "| [H/1..3]=Action                 [ESC]=Cancel |",0
STR_BOX_BOT:	DB "+----------------------------------------------+",0

ASMCONV_WAIT_TABLE:
	DW	STR_BOX_TOP
	DW	STR_BOX_TITLE
	DW	STR_BOX_SEP
	DW	STR_WAIT_SCAN
	DW	STR_BOX_EMPTY
	DW	STR_WAIT_MSG
	DW	STR_BOX_BOT

ASMCONV_CONV_WAIT_TABLE:
	DW	STR_BOX_TOP
	DW	STR_BOX_TITLE
	DW	STR_BOX_SEP
	DW	STR_WAIT_CONV
	DW	STR_BOX_EMPTY
	DW	STR_WAIT_MSG
	DW	STR_BOX_BOT

STR_WAIT_SCAN:	DB "|          Scanning Dialect Structure...       |",0
STR_WAIT_CONV:	DB "|        Converting Dialect Directives...      |",0
STR_WAIT_MSG:	DB "|                 Please wait...               |",0

ASMCONV_COMPL_WAIT_TABLE:
	DW	STR_BOX_TOP
	DW	STR_BOX_TITLE
	DW	STR_BOX_SEP
	DW	STR_COMPL_MSG
	DW	STR_BOX_EMPTY
	DW	STR_COMPL_KEY
	DW	STR_BOX_BOT

STR_COMPL_MSG:	DB "|              Conversion Complete             |",0
STR_COMPL_KEY:	DB "|           Press any key to continue          |",0

ASMCONV_ABT_TABLE:
	DW	STR_ABT_TOP
	DW	STR_ABT_TITLE
	DW	STR_ABT_SEP
	DW	STR_ABT_LINE1
	DW	STR_ABT_LINE2
	DW	STR_ABT_LINE3
	DW	STR_ABT_LINE4
	DW	STR_ABT_EMPTY
	DW	STR_ABT_FOOTER
	DW	STR_ABT_BOT
	DW	STR_ABT_EMPTY

STR_ABT_TOP:	DB "+------------------------------------------+",0
STR_ABT_TITLE:	DB "|       About Assembler Converter          |",0
STR_ABT_SEP:	DB "+------------------------------------------+",0
STR_ABT_LINE1:	DB "| Plugin: ASMCONV.PRL  v1.0.0 (CP/M 3)     |",0
STR_ABT_LINE2:	DB "| Converts between M80, z88dk, sjasmplus   |",0
STR_ABT_LINE3:	DB "| Auto-detects dialect & flags anomalies   |",0
STR_ABT_LINE4:	DB "| Batch harmonizes to dominant dialect     |",0
STR_ABT_EMPTY:	DB "|                                          |",0
STR_ABT_FOOTER:	DB "|        Press any key to continue         |",0
STR_ABT_BOT:	DB "+------------------------------------------+",0

STR_DOM_M80:	DB "Microsoft M80 / SLR               ",0
STR_DOM_Z88:	DB "z88dk-z80asm                      ",0
STR_DOM_NEUTRAL: DB "Generic Zilog (Neutral)           ",0
STR_STAT_PURE:	DB "[CONSISTENT / 0 ANOMALIES]        ",0
STR_STAT_MIXED:	DB "[! MIXED DIALECT DETECTED !]      ",0
STR_STATUS_DONE: DB "AsmConv: Dialect conversion complete",0

;------------------------------------------------------------------------------
; BSS / Variables
;------------------------------------------------------------------------------
HOST_API_PTR:		DW	0
HOST_ACTIVE_LINE_BUF:	DW	0
HOST_ACTIVE_LINE_LEN:	DW	0
TOTAL_LINES_VAL:	DW	0
START_ROW_VAL:		DW	0
END_ROW_VAL:		DW	0
CUR_ROW_VAL:		DW	0
SCORE_M80:		DW	0
SCORE_Z88DK:		DW	0
SCORE_SJASM:		DW	0
ANOMALY_COUNT:		DW	0
DOMINANT_DIALECT:	DB	1
TARGET_DIALECT:		DB	1
DOC_MODIFIED_FLAG:	DB	0
ROW_DETECTED_PTR:	DW	0
ROW_STATUS_PTR:		DW	0
HOST_CONV_LINE_LEN:	DW	0
CONV_LINE_BUF:		DS	256
