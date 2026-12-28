;==============================================================================
; BEAUTIFY.ASM - Z80 Source Code Beautifier Plugin for SE.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) & Overlay (.OVL) Format
;
; Formats labels, mnemonics, operands, and comments into aligned columns.
; If BLOCK_ACTIVE != 0: beautifies only lines in selected block.
; If BLOCK_ACTIVE == 0: beautifies entire open document.
; If FMT_ANIMATE != 0: provides animated progress tracking on status bar.
;
; Entry:
;   IX = Pointer to PLUGIN_HOST_API vector
; Returns:
;   A  = 2 (Document modified / redraw screen)
;   CY = 0 (Success)
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_BEAUTIFY_EXECUTE	; +0: Action 0 (Main Execution)
	JP	DO_BEAUTIFY_ABOUT	; +3: Action 1 (About Screen)
	JP	DO_BEAUTIFY_CONFIG	; +6: Action 2 (Config Screen)

;------------------------------------------------------------------------------
; Action 0: Main Execution (Beautify Active Block or Document)
;------------------------------------------------------------------------------
DO_BEAUTIFY_EXECUTE:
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

	; Save ACTIVE_LINE_BUF pointer from IX+4
	LD	L,(IX+4)
	LD	H,(IX+5)
	LD	(HOST_ACTIVE_LINE_BUF),HL

	; Save ACTIVE_LINE_LEN pointer from IX+6
	LD	L,(IX+6)
	LD	H,(IX+7)
	LD	(HOST_ACTIVE_LINE_LEN),HL

	; Check if document is empty (DOC_TOTAL_LINES at IX+10)
	LD	L,(IX+10)
	LD	H,(IX+11)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = DOC_TOTAL_LINES
	LD	(TOTAL_LINES_VAL),DE
	LD	A,D
	OR	E
	JP	Z,FINISH_NO_CHANGE

	; Read Tab Width from IX+42 and calculate CFG_TAB_MASK
	LD	L,(IX+42)
	LD	H,(IX+43)
	LD	A,(HL)			; Tab width: 4 or 8
	DEC	A			; Mask: 3 or 7
	LD	(CFG_TAB_MASK),A

	; Load configuration from BEAUTIFY.CFG (or defaults)
	CALL	LOAD_PLUGIN_CFG
	LD	IX,(HOST_API_PTR)

	; Check if a block is active (BLOCK_ACTIVE at IX+36)
	LD	L,(IX+36)
	LD	H,(IX+37)
	LD	A,(HL)
	OR	A
	JR	Z,DO_WHOLE_FILE

	; Block is active: read BLOCK_START_ROW (IX+38) and BLOCK_END_ROW (IX+40)
	LD	L,(IX+38)
	LD	H,(IX+39)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = BLOCK_START_ROW

	LD	L,(IX+40)
	LD	H,(IX+41)
	LD	C,(HL)
	INC	HL
	LD	B,(HL)			; BC = BLOCK_END_ROW

	; Ensure StartRow (DE) <= EndRow (BC)
	LD	A,D
	CP	B
	JR	C,BLOCK_SORTED
	JR	NZ,BLOCK_SWAP
	LD	A,E
	CP	C
	JR	C,BLOCK_SORTED
	JR	Z,BLOCK_SORTED
BLOCK_SWAP:
	EX	DE,HL
	LD	D,B
	LD	E,C
	LD	B,H
	LD	C,L			; Now DE = min(Start, End), BC = max(Start, End)
BLOCK_SORTED:
	LD	(BEAUTIFY_START_ROW),DE

	; Ensure EndRow (BC) < DOC_TOTAL_LINES
	LD	HL,(TOTAL_LINES_VAL)
	LD	A,B
	CP	H
	JR	C,BLOCK_END_OK
	JR	NZ,BLOCK_CLIP
	LD	A,C
	CP	L
	JR	C,BLOCK_END_OK
BLOCK_CLIP:
	LD	BC,(TOTAL_LINES_VAL)
	DEC	BC
BLOCK_END_OK:
	LD	(BEAUTIFY_END_ROW),BC
	JR	START_LINE_LOOP

DO_WHOLE_FILE:
	LD	HL,0
	LD	(BEAUTIFY_START_ROW),HL
	LD	HL,(TOTAL_LINES_VAL)
	DEC	HL
	LD	(BEAUTIFY_END_ROW),HL

START_LINE_LOOP:
	XOR	A
	LD	(ANY_LINE_MODIFIED),A
	LD	HL,(BEAUTIFY_START_ROW)

BEAUTIFY_ROW_LOOP:
	LD	(CUR_ROW_VAL),HL
	PUSH	HL
	CALL	CALL_HOST_CHECKOUT
	POP	HL

	CALL	BEAUTIFY_LINE_BUFFER

	; Check animation
	LD	A,(FMT_ANIMATE)
	OR	A
	JR	Z,CHECK_ROW_END
	CALL	DO_ANIM_STEP
	JR	C,BEAUTIFY_CANCELLED

CHECK_ROW_END:
	LD	HL,(CUR_ROW_VAL)
	LD	DE,(BEAUTIFY_END_ROW)
	LD	A,H
	CP	D
	JR	NZ,BEAUTIFY_ROW_INC
	LD	A,L
	CP	E
	JR	Z,BEAUTIFY_FINISHED

BEAUTIFY_ROW_INC:
	INC	HL
	JR	BEAUTIFY_ROW_LOOP

BEAUTIFY_CANCELLED:
	LD	HL,BEAUTIFY_CANCEL_TABLE
	LD	B,7
	LD	C,38
	CALL	RENDER_CENTERED_BOX
	CALL	WAIT_KEY_HYGIENIC
	LD	A,(ANY_LINE_MODIFIED)
	OR	A
	JR	NZ,FINISH_MODIFIED
	JR	FINISH_NO_CHANGE

BEAUTIFY_FINISHED:
	LD	HL,BEAUTIFY_DONE_TABLE
	LD	B,7
	LD	C,38
	CALL	RENDER_CENTERED_BOX
	CALL	WAIT_KEY_HYGIENIC
	LD	A,2			; A = 2: Document modified / redraw screen
	OR	A			; Clear carry (CY=0)
	RET

FINISH_MODIFIED:
	LD	A,2
	OR	A
	RET

FINISH_NO_CHANGE:
	XOR	A			; A = 0: No changes
	RET

INIT_ERR:
	LD	A,0FFH
	SCF
	RET

;------------------------------------------------------------------------------
; Action 1: Modal About Screen
;------------------------------------------------------------------------------
DO_BEAUTIFY_ABOUT:
	; Verify Host API Magic "SE" (check IX or IY)
	LD	A,(IX+0)
	CP	'S'
	JR	Z,BT_ABT_API_OK
	PUSH	IY
	POP	IX
	LD	A,(IX+0)
	CP	'S'
	JP	NZ,INIT_ERR
BT_ABT_API_OK:
	LD	A,(IX+1)
	CP	'E'
	JP	NZ,INIT_ERR

	LD	(HOST_API_PTR),IX

	LD	HL,BEAUTIFY_ABT_TABLE
	LD	B,12
	LD	C,38
	CALL	RENDER_CENTERED_BOX
	CALL	WAIT_KEY_HYGIENIC

	XOR	A			; A = 0: Clean, document unmodified
	OR	A			; Clear Carry (CY=0)
	RET

;------------------------------------------------------------------------------
; Action 2: Interactive Configuration Screen
;------------------------------------------------------------------------------
DO_BEAUTIFY_CONFIG:
	; Verify Host API Magic "SE" (check IX or IY)
	LD	A,(IX+0)
	CP	'S'
	JR	Z,BT_CFG_API_OK
	PUSH	IY
	POP	IX
	LD	A,(IX+0)
	CP	'S'
	JP	NZ,INIT_ERR
BT_CFG_API_OK:
	LD	A,(IX+1)
	CP	'E'
	JP	NZ,INIT_ERR

	LD	(HOST_API_PTR),IX

	; Load configuration from BEAUTIFY.CFG (or defaults)
	CALL	LOAD_PLUGIN_CFG
	LD	IX,(HOST_API_PTR)

	; Save initial config state for ESC cancel
	LD	A,(CFG_PRESET_IDX)
	LD	(SAVED_PRESET_IDX),A
	LD	A,(FMT_CASE_MNEM)
	LD	(SAVED_CASE_MNEM),A
	LD	A,(FMT_CASE_OPER)
	LD	(SAVED_CASE_OPER),A
	LD	A,(FMT_ANIMATE)
	LD	(SAVED_ANIMATE),A

BT_CFG_LOOP:
	; 1. Format Preset
	LD	A,(CFG_PRESET_IDX)
	CP	1
	JR	Z,SET_PRESET_1
	CP	2
	JR	Z,SET_PRESET_2
	LD	HL,STR_PRESET_0
	JR	COPY_PRESET_STR
SET_PRESET_1:
	LD	HL,STR_PRESET_1
	JR	COPY_PRESET_STR
SET_PRESET_2:
	LD	HL,STR_PRESET_2
COPY_PRESET_STR:
	LD	DE,STR_CFG_COLS_VAL
	LD	BC,15
	LDIR

	; 2. Format Mnemonic Case
	LD	A,(FMT_CASE_MNEM)
	CP	1
	JR	Z,SET_MNEM_1
	CP	2
	JR	Z,SET_MNEM_2
	LD	HL,STR_CASE_0
	JR	COPY_MNEM_STR
SET_MNEM_1:
	LD	HL,STR_CASE_1
	JR	COPY_MNEM_STR
SET_MNEM_2:
	LD	HL,STR_CASE_2
COPY_MNEM_STR:
	LD	DE,STR_CFG_MNEM_VAL
	LD	BC,15
	LDIR

	; 3. Format Register Case
	LD	A,(FMT_CASE_OPER)
	CP	1
	JR	Z,SET_OPER_1
	CP	2
	JR	Z,SET_OPER_2
	LD	HL,STR_CASE_0
	JR	COPY_OPER_STR
SET_OPER_1:
	LD	HL,STR_CASE_1
	JR	COPY_OPER_STR
SET_OPER_2:
	LD	HL,STR_CASE_2
COPY_OPER_STR:
	LD	DE,STR_CFG_OPER_VAL
	LD	BC,15
	LDIR

	; 4. Format Animation
	LD	A,(FMT_ANIMATE)
	OR	A
	JR	Z,SET_ANIM_0
	LD	HL,STR_ANIM_1
	JR	COPY_ANIM_STR
SET_ANIM_0:
	LD	HL,STR_ANIM_0
COPY_ANIM_STR:
	LD	DE,STR_CFG_ANIM_VAL
	LD	BC,15
	LDIR

	; Print Config Screen
	LD	HL,BEAUTIFY_CFG_TABLE
	LD	B,11
	LD	C,38
	CALL	RENDER_CENTERED_BOX

	; Wait for input
	CALL	CALL_HOST_GETKEY

	CP	'1'
	JR	Z,BT_TOGGLE_COLS
	CP	'2'
	JR	Z,BT_TOGGLE_MNEM
	CP	'3'
	JR	Z,BT_TOGGLE_OPER
	CP	'4'
	JR	Z,BT_TOGGLE_ANIM
	CP	13			; Enter: Save & Exit
	JR	Z,BT_CFG_SAVE_EXIT
	CP	27			; ESC: Cancel (drain CSI/SS3 first)
	JR	NZ,BT_CFG_NEXT
	CALL	CHECK_STANDALONE_ESC
	JR	C,BT_CFG_CANCEL
BT_CFG_NEXT:
	JP	BT_CFG_LOOP

BT_TOGGLE_COLS:
	LD	A,(CFG_PRESET_IDX)
	INC	A
	CP	3
	JR	C,BT_COLS_OK
	XOR	A
BT_COLS_OK:
	CALL	APPLY_COL_PRESET
	JP	BT_CFG_LOOP

BT_TOGGLE_MNEM:
	LD	A,(FMT_CASE_MNEM)
	INC	A
	CP	3
	JR	C,BT_MNEM_OK
	XOR	A
BT_MNEM_OK:
	LD	(FMT_CASE_MNEM),A
	JP	BT_CFG_LOOP

BT_TOGGLE_OPER:
	LD	A,(FMT_CASE_OPER)
	INC	A
	CP	3
	JR	C,BT_OPER_OK
	XOR	A
BT_OPER_OK:
	LD	(FMT_CASE_OPER),A
	JP	BT_CFG_LOOP

BT_TOGGLE_ANIM:
	LD	A,(FMT_ANIMATE)
	XOR	1
	LD	(FMT_ANIMATE),A
	JP	BT_CFG_LOOP

BT_CFG_SAVE_EXIT:
	CALL	SAVE_PLUGIN_CFG
	JR	BT_CFG_DONE

BT_CFG_CANCEL:
	LD	A,(SAVED_PRESET_IDX)
	CALL	APPLY_COL_PRESET
	LD	A,(SAVED_CASE_MNEM)
	LD	(FMT_CASE_MNEM),A
	LD	A,(SAVED_CASE_OPER)
	LD	(FMT_CASE_OPER),A
	LD	A,(SAVED_ANIMATE)
	LD	(FMT_ANIMATE),A

BT_CFG_DONE:
	XOR	A			; A = 0: Clean, document unmodified
	OR	A			; Clear Carry
	RET

;------------------------------------------------------------------------------
; DO_ANIM_STEP: Check ESC cancel & update status bar ticker
; Returns Carry = 1 if ESC was pressed (abort), Carry = 0 otherwise
;------------------------------------------------------------------------------
DO_ANIM_STEP:
	; Check if key pressed via HOST_CHECK_KEY (IX+46)
	CALL	CALL_HOST_CHECKKEY
	JR	Z,ANIM_TICK_PROGRESS
	CALL	CALL_HOST_GETKEY
	CP	27			; ESC (ignore arrow/CSI sequences)
	JR	NZ,ANIM_TICK_PROGRESS
	CALL	CHECK_STANDALONE_ESC
	JR	C,ANIM_ESC_HIT

ANIM_TICK_PROGRESS:
	OR	A			; Carry = 0
	RET

ANIM_ESC_HIT:
	SCF				; Carry = 1
	RET

;==============================================================================
; BEAUTIFY_LINE_BUFFER: Realigns columns and normalizes case in ACTIVE_LINE_BUF
; Uses local LINE_OUTPUT_BUF
;==============================================================================
BEAUTIFY_LINE_BUFFER:
	PUSH	BC
	PUSH	DE
	PUSH	HL

	LD	HL,(HOST_ACTIVE_LINE_BUF)
	LD	DE,LINE_OUTPUT_BUF
	LD	C,1			; C = current 1-based column

	; 1. Check if line starts with whitespace
	LD	A,(HL)
	CP	' '
	JP	Z,BLB_NO_LABEL
	CP	9
	JP	Z,BLB_NO_LABEL
	CP	';'
	JP	Z,BLB_COL1_COMMENT
	OR	A
	JP	Z,BLB_BLANK_LINE

	; Line has a LABEL starting at col 1!
	LD	A,(FMT_LABEL_COL_CNT)
	CP	1
	JR	NZ,BLB_PAD_LABEL_COL
	LD	A,(FMT_LABEL_COL_MOD)
	CP	1
	JR	Z,BLB_LABEL_LOOP
BLB_PAD_LABEL_COL:
	PUSH	HL
	LD	IX,FMT_LABEL_COL_CNT
	CALL	EMIT_FIELD_SEP
	POP	HL

BLB_LABEL_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,BLB_LABEL_END
	CP	':'
	JR	Z,BLB_LABEL_END
	CP	' '
	JR	Z,BLB_LABEL_END
	CP	9
	JR	Z,BLB_LABEL_END
	CP	';'
	JR	Z,BLB_LABEL_END
	; Apply label casing
	LD	A,(FMT_CASE_LABL)
	LD	B,A
	LD	A,(HL)
	CALL	APPLY_CASE
	LD	(DE),A
	INC	HL
	INC	DE
	INC	C
	JR	BLB_LABEL_LOOP

BLB_LABEL_END:
	; Check if original label had a colon
	LD	A,(HL)
	CP	':'
	JR	NZ,BLB_LBL_NO_COLON
	INC	HL			; skip original colon
	LD	B,1			; original_has_colon = 1
	JR	BLB_LBL_CHECK_COLON_RULE
BLB_LBL_NO_COLON:
	LD	B,0			; original_has_colon = 0

BLB_LBL_CHECK_COLON_RULE:
	LD	A,(FMT_LABEL_COLON)
	CP	':'
	JR	Z,BLB_LBL_EMIT_COLON
	CP	'-'
	JR	Z,BLB_LBL_SKIP_COLON
	CP	'?'
	JR	NZ,BLB_LBL_EMIT_COLON
	; '?' rule: preserve original colon
	LD	A,B
	OR	A
	JR	Z,BLB_LBL_SKIP_COLON
BLB_LBL_EMIT_COLON:
	LD	A,':'
	LD	(DE),A
	INC	DE
	INC	C
BLB_LBL_SKIP_COLON:

	; Label is done. Skip any whitespace after label
BLB_SKIP_WS_AFTER_LABEL:
	LD	A,(HL)
	CP	' '
	JR	Z,BLB_SWAL_INC
	CP	9
	JR	NZ,BLB_CHECK_AFTER_LABEL
BLB_SWAL_INC:
	INC	HL
	JR	BLB_SKIP_WS_AFTER_LABEL

BLB_CHECK_AFTER_LABEL:
	LD	A,(HL)
	OR	A
	JP	Z,BLB_FINISH_LINE
	CP	';'
	JP	Z,BLB_DO_COMMENT

	; Mnemonic follows label: Emit Sep_Mnem
	PUSH	HL
	LD	IX,FMT_STMT_MNEM_CNT
	CALL	EMIT_FIELD_SEP
	POP	HL
	JR	BLB_DO_OPCODE_TOKEN

BLB_NO_LABEL:
	; Skip leading whitespace
BLB_SKIP_LEADING_WS:
	LD	A,(HL)
	CP	' '
	JR	Z,BLB_SLW_INC
	CP	9
	JR	NZ,BLB_CHECK_NO_LABEL
BLB_SLW_INC:
	INC	HL
	JR	BLB_SKIP_LEADING_WS

BLB_CHECK_NO_LABEL:
	LD	A,(HL)
	OR	A
	JP	Z,BLB_BLANK_LINE
	CP	';'
	JR	Z,BLB_INDENTED_COMMENT
	; Has mnemonic, no label:
	PUSH	HL
	LD	IX,FMT_STMT_MNEM_CNT
	CALL	EMIT_FIELD_SEP
	POP	HL
	JR	BLB_DO_OPCODE_TOKEN

BLB_COL1_COMMENT:
	LD	A,(FMT_COMM_COL1_MOD)
	OR	A
	JR	Z,BLB_COPY_ORIG_LINE
	; 1 = align to mnemonic column
	PUSH	HL
	LD	IX,FMT_STMT_MNEM_CNT
	CALL	EMIT_FIELD_SEP
	POP	HL
	JP	BLB_COMMENT_LOOP

BLB_INDENTED_COMMENT:
	LD	A,(FMT_COMM_IND_MOD)
	CP	'P'
	JR	Z,BLB_COPY_ORIG_LINE	; 'P' = preserve original
	; 'M' = align to mnemonic column
	PUSH	HL
	LD	IX,FMT_STMT_MNEM_CNT
	CALL	EMIT_FIELD_SEP
	POP	HL
	JP	BLB_COMMENT_LOOP

BLB_COPY_ORIG_LINE:
	LD	HL,(HOST_ACTIVE_LINE_BUF)
	LD	DE,LINE_OUTPUT_BUF
BLB_COPY_ORIG_LOOP:
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	OR	A
	JR	NZ,BLB_COPY_ORIG_LOOP
	JP	BLB_COMPARE_AND_RETURN

BLB_BLANK_LINE:
	XOR	A
	LD	(DE),A
	JP	BLB_COMPARE_AND_RETURN

BLB_DO_OPCODE_TOKEN:
	; Measure mnemonic length to check if directive
	PUSH	HL
	LD	B,0
BLB_MNEM_LEN_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,BLB_GOT_MNEM_LEN
	CP	' '
	JR	Z,BLB_GOT_MNEM_LEN
	CP	9
	JR	Z,BLB_GOT_MNEM_LEN
	CP	';'
	JR	Z,BLB_GOT_MNEM_LEN
	INC	HL
	INC	B
	JR	BLB_MNEM_LEN_LOOP

BLB_GOT_MNEM_LEN:
	POP	HL
	CALL	CHECK_IS_DIRECTIVE
	JR	C,BLB_IS_DIR
	LD	A,(FMT_CASE_MNEM)
	LD	(BLB_MNEM_CASE_TEMP),A
	JR	BLB_OPCODE_LOOP
BLB_IS_DIR:
	LD	A,(FMT_CASE_CNST)
	LD	(BLB_MNEM_CASE_TEMP),A

BLB_OPCODE_LOOP:
	LD	A,(HL)
	OR	A
	JP	Z,BLB_FINISH_LINE
	CP	';'
	JP	Z,BLB_DO_COMMENT
	CP	' '
	JR	Z,BLB_OPCODE_END
	CP	9
	JR	Z,BLB_OPCODE_END
	CALL	APPLY_CASE_CHAR
	LD	(DE),A
	INC	HL
	INC	DE
	INC	C
	JR	BLB_OPCODE_LOOP

BLB_OPCODE_END:
	; Skip whitespace between opcode and operands
BLB_SKIP_WS_AFTER_OPCODE:
	LD	A,(HL)
	CP	' '
	JR	Z,BLB_SWAO_INC
	CP	9
	JR	NZ,BLB_CHECK_AFTER_OPCODE
BLB_SWAO_INC:
	INC	HL
	JR	BLB_SKIP_WS_AFTER_OPCODE

BLB_CHECK_AFTER_OPCODE:
	LD	A,(HL)
	OR	A
	JP	Z,BLB_FINISH_LINE
	CP	';'
	JP	Z,BLB_DO_COMMENT

	; Operands follow! Emit Sep_Op1
	PUSH	HL
	LD	IX,FMT_STMT_OP1_CNT
	CALL	EMIT_FIELD_SEP
	POP	HL

	; Copy operands with quote tracking and comma separator
	LD	B,0			; B = quote char (0 = none)
	XOR	A
	LD	(PREV_WAS_ID_CHAR),A
BLB_OPERAND_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,BLB_OPERAND_TRIM
	; Check if ';' outside quotes
	LD	A,B
	OR	A
	LD	A,(HL)
	JR	NZ,BLB_OP_INSIDE_QUOTE
	CP	';'
	JR	Z,BLB_OPERAND_TRIM
	; Check for quote start
	CP	27H			; '\''
	JR	Z,BLB_OP_START_QUOTE
	CP	22H			; '\"'
	JR	Z,BLB_OP_START_QUOTE

	; Check for comma ','
	CP	','
	JR	Z,BLB_OP_COMMA

	; Outside quotes: check if register casing applies
	LD	A,(PREV_WAS_ID_CHAR)
	OR	A
	JR	NZ,BLB_OP_CHECK_CHAR_CASE
	LD	A,B
	LD	(BLB_QUOTE_TEMP),A
	CALL	BLB_UPPERCASE_REG
	JR	NC,BLB_OP_NOT_REG
	LD	A,(BLB_QUOTE_TEMP)
	LD	B,A
	LD	A,1
	LD	(PREV_WAS_ID_CHAR),A
	JR	BLB_OPERAND_LOOP

BLB_OP_NOT_REG:
	LD	A,(BLB_QUOTE_TEMP)
	LD	B,A
BLB_OP_CHECK_CHAR_CASE:
	LD	A,(HL)
	JR	BLB_OP_COPY_CHAR

BLB_OP_COMMA:
	CALL	BLB_TRIM_TRAILING_SPACES
	LD	A,','
	LD	(DE),A
	INC	DE
	INC	C
	INC	HL
	; Skip whitespace after comma in (HL)
BLB_SKIP_WS_AFTER_COMMA:
	LD	A,(HL)
	CP	' '
	JR	Z,BLB_SWAC_INC
	CP	9
	JR	NZ,BLB_COMMA_EMIT_SEP
BLB_SWAC_INC:
	INC	HL
	JR	BLB_SKIP_WS_AFTER_COMMA
BLB_COMMA_EMIT_SEP:
	; Emit Sep_Op2
	PUSH	BC
	PUSH	HL
	LD	IX,FMT_STMT_OP2_CNT
	CALL	EMIT_FIELD_SEP
	POP	HL
	POP	BC
	XOR	A
	LD	(PREV_WAS_ID_CHAR),A
	JR	BLB_OPERAND_LOOP

BLB_OP_START_QUOTE:
	LD	B,A			; Record quote char
	JR	BLB_OP_COPY_CHAR

BLB_OP_INSIDE_QUOTE:
	CP	B
	JR	NZ,BLB_OP_COPY_CHAR
	LD	B,0			; Quote closed

BLB_OP_COPY_CHAR:
	LD	(DE),A
	PUSH	AF
	CALL	IS_ID_CHAR_P
	LD	A,0
	JR	NC,BOC_NOT_ID
	INC	A
BOC_NOT_ID:
	LD	(PREV_WAS_ID_CHAR),A
	POP	AF
	INC	HL
	INC	DE
	INC	C
	JR	BLB_OPERAND_LOOP

BLB_OPERAND_TRIM:
	CALL	BLB_TRIM_TRAILING_SPACES

BLB_CHECK_AFTER_OPERAND:
	; Skip whitespace in HL to see if comment follows
BLB_SKIP_WS_AFTER_OPERAND:
	LD	A,(HL)
	CP	' '
	JR	Z,BLB_SWAOP_INC
	CP	9
	JR	NZ,BLB_CHECK_COMM_AFTER_OP
BLB_SWAOP_INC:
	INC	HL
	JR	BLB_SKIP_WS_AFTER_OPERAND

BLB_CHECK_COMM_AFTER_OP:
	LD	A,(HL)
	OR	A
	JP	Z,BLB_FINISH_LINE
	CP	';'
	JP	NZ,BLB_FINISH_LINE

BLB_DO_COMMENT:
	CALL	BLB_TRIM_TRAILING_SPACES
	; Pad to comment separator
	PUSH	HL
	LD	IX,FMT_STMT_COMM_CNT
	CALL	EMIT_FIELD_SEP
	POP	HL

	; Copy entire comment from (HL) to (DE)
BLB_COMMENT_LOOP:
	LD	A,(HL)
	OR	A
	JP	Z,BLB_FINISH_LINE
	CP	13
	JP	Z,BLB_FINISH_LINE
	CP	10
	JP	Z,BLB_FINISH_LINE
	LD	(DE),A
	INC	HL
	INC	DE
	JR	BLB_COMMENT_LOOP

BLB_FINISH_LINE:
	XOR	A
	LD	(DE),A

BLB_COMPARE_AND_RETURN:
	LD	HL,(HOST_ACTIVE_LINE_BUF)
	LD	DE,LINE_OUTPUT_BUF
BLB_CMP_LOOP:
	LD	A,(HL)
	LD	B,A
	LD	A,(DE)
	CP	B
	JR	NZ,BLB_IS_DIFFERENT
	OR	A
	JR	Z,BLB_IDENTICAL
	INC	HL
	INC	DE
	JR	BLB_CMP_LOOP

BLB_IS_DIFFERENT:
	; Copy formatted line back to ACTIVE_LINE_BUF
	LD	HL,LINE_OUTPUT_BUF
	LD	DE,(HOST_ACTIVE_LINE_BUF)
BLB_COPY_BACK:
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	OR	A
	JR	NZ,BLB_COPY_BACK

	; Update line length in HOST_ACTIVE_LINE_LEN
	DEC	DE
	LD	HL,(HOST_ACTIVE_LINE_BUF)
	EX	DE,HL
	AND	A
	SBC	HL,DE			; HL = line byte length
	LD	DE,(HOST_ACTIVE_LINE_LEN)
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A

	; Setup args for HOST_COMMIT_LINE:
	; HL = line number, DE = buffer pointer, BC = line length
	LD	B,H
	LD	C,L			; BC = line length
	LD	HL,(CUR_ROW_VAL)	; HL = line number
	LD	DE,(HOST_ACTIVE_LINE_BUF) ; DE = buffer pointer

	; Commit line back to document via HOST_COMMIT_LINE (IX+21)
	CALL	CALL_HOST_COMMIT

	LD	A,1
	LD	(ANY_LINE_MODIFIED),A
	SCF				; Carry = 1 (modified)
	JR	BLB_EXIT

BLB_IDENTICAL:
	OR	A			; Carry = 0 (unmodified)

BLB_EXIT:
	POP	HL
	POP	DE
	POP	BC
	RET

; BLB_TRIM_TRAILING_SPACES: Trims any trailing spaces or tabs before DE in LINE_OUTPUT_BUF
BLB_TRIM_TRAILING_SPACES:
BLB_TRIM_LOOP:
	LD	A,C
	CP	2
	RET	C
	DEC	DE
	LD	A,(DE)
	CP	' '
	JR	Z,BLB_TRIM_DEC
	CP	9
	JR	Z,BLB_TRIM_DEC
	INC	DE
	RET
BLB_TRIM_DEC:
	DEC	C
	JR	BLB_TRIM_LOOP

; GET_NEXT_TAB_STOP: Input C = col (1-based), Output A = next tab stop
GET_NEXT_TAB_STOP:
	LD	A,C
	DEC	A
	LD	HL,CFG_TAB_MASK
	OR	(HL)
	ADD	A,2
	RET

; EMIT_FIELD_SEP: Emits separator according to 3-byte FieldSep (Count, Unit, Mode)
EMIT_FIELD_SEP:
	LD	A,(IX+2)		; Mode (0=Relative, 1=Absolute)
	OR	A
	JR	NZ,EFS_ABSOLUTE
	; Relative Mode:
	LD	B,(IX+0)		; Count
	LD	A,B
	OR	A
	RET	Z			; Count = 0 -> nothing to emit
	LD	A,(IX+1)		; Unit (0=space, 1=tab)
	OR	A
	JR	NZ,EFS_REL_TAB
EFS_REL_SPACE:
	LD	A,' '
	LD	(DE),A
	INC	DE
	INC	C
	DJNZ	EFS_REL_SPACE
	RET
EFS_REL_TAB:
	LD	A,9			; '\t'
	LD	(DE),A
	INC	DE
	CALL	GET_NEXT_TAB_STOP
	LD	C,A
	DJNZ	EFS_REL_TAB
	RET

EFS_ABSOLUTE:
	; Absolute Mode:
	LD	B,(IX+0)		; B = TargetCol
	LD	A,C
	CP	B
	JR	NC,EFS_ABS_OVERFLOW	; CurrentCol >= TargetCol -> Overflow!
	; CurrentCol < TargetCol
	LD	A,(IX+1)		; Unit (0=space, 1=tab)
	OR	A
	JR	NZ,EFS_ABS_TAB
EFS_ABS_SPACE:
	LD	A,' '
	LD	(DE),A
	INC	DE
	INC	C
	LD	A,C
	CP	B
	JR	C,EFS_ABS_SPACE
	RET
EFS_ABS_TAB:
EFS_TAB_LOOP:
	LD	A,C
	CP	B
	RET	NC			; If C >= TargetCol (B), done
	LD	A,9			; '\t'
	LD	(DE),A
	INC	DE
	CALL	GET_NEXT_TAB_STOP
	LD	C,A
	JR	EFS_TAB_LOOP

EFS_ABS_OVERFLOW:
	LD	A,(IX+1)		; Unit (0=space, 1=tab)
	OR	A
	JR	NZ,EFS_OVR_TAB
	LD	A,' '
	LD	(DE),A
	INC	DE
	INC	C
	RET
EFS_OVR_TAB:
	LD	A,9
	LD	(DE),A
	INC	DE
	CALL	GET_NEXT_TAB_STOP
	LD	C,A
	RET

; CHECK_IS_DIRECTIVE: Checks if mnemonic at (HL), length B, is an assembler directive
CHECK_IS_DIRECTIVE:
	PUSH	HL
	PUSH	DE
	PUSH	BC
	LD	A,B
	CP	2
	JR	Z,CID_LEN2
	CP	3
	JR	Z,CID_LEN3
	CP	4
	JR	Z,CID_LEN4
	JR	CID_NO

CID_LEN2:
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'D'
	JR	NZ,CID_NO
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'B'
	JR	Z,CID_YES
	CP	'W'
	JR	Z,CID_YES
	CP	'S'
	JR	Z,CID_YES
	JR	CID_NO

CID_LEN3:
	LD	A,(HL)
	CALL	TO_UPPER
	LD	D,A
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	E,A
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'G'
	JR	NZ,CID_L3_CHK_EQU
	LD	A,D
	CP	'O'
	JR	NZ,CID_NO
	LD	A,E
	CP	'R'
	JR	Z,CID_YES
	JR	CID_NO

CID_L3_CHK_EQU:
	CP	'U'
	JR	NZ,CID_L3_CHK_SET
	LD	A,D
	CP	'E'
	JR	NZ,CID_NO
	LD	A,E
	CP	'Q'
	JR	Z,CID_YES
	JR	CID_NO

CID_L3_CHK_SET:
	CP	'T'
	JR	NZ,CID_L3_CHK_END
	LD	A,D
	CP	'S'
	JR	NZ,CID_NO
	LD	A,E
	CP	'E'
	JR	Z,CID_YES
	JR	CID_NO

CID_L3_CHK_END:
	CP	'D'
	JR	NZ,CID_NO
	LD	A,D
	CP	'E'
	JR	NZ,CID_NO
	LD	A,E
	CP	'N'
	JR	Z,CID_YES

CID_NO:
	POP	BC
	POP	DE
	POP	HL
	OR	A
	RET

CID_YES:
	POP	BC
	POP	DE
	POP	HL
	SCF
	RET

CID_LEN4:
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'D'
	JR	NZ,CID_NO
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'E'
	JR	NZ,CID_NO
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'F'
	JR	NZ,CID_NO
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'B'
	JR	Z,CID_YES
	CP	'W'
	JR	Z,CID_YES
	CP	'S'
	JR	Z,CID_YES
	CP	'L'
	JR	Z,CID_YES
	JR	CID_NO

; BUR_EMIT_CHAR: Emits register char with FMT_CASE_OPER
BUR_EMIT_CHAR:
	LD	A,(FMT_CASE_OPER)
	OR	A
	JR	Z,BEC_UPPER
	DEC	A
	JR	Z,BEC_LOWER
	LD	A,(HL)
	LD	(DE),A
	INC	DE
	INC	HL
	INC	C
	RET
BEC_UPPER:
	LD	A,(HL)
	CALL	TO_UPPER
	LD	(DE),A
	INC	DE
	INC	HL
	INC	C
	RET
BEC_LOWER:
	LD	A,(HL)
	CALL	TO_LOWER
	LD	(DE),A
	INC	DE
	INC	HL
	INC	C
	RET

; APPLY_CASE_CHAR: Converts char in A using case in BLB_MNEM_CASE_TEMP
APPLY_CASE_CHAR:
	PUSH	BC
	LD	B,A
	LD	A,(BLB_MNEM_CASE_TEMP)
	OR	A
	JR	Z,ACC_UPPER
	DEC	A
	JR	Z,ACC_LOWER
	LD	A,B
	POP	BC
	RET
ACC_UPPER:
	LD	A,B
	CALL	TO_UPPER
	POP	BC
	RET
ACC_LOWER:
	LD	A,B
	CALL	TO_LOWER
	POP	BC
	RET

; APPLY_CASE: Converts char in A using CaseOption in B (0=UPPER, 1=LOWER, 2=PRESERVE)
APPLY_CASE:
	PUSH	BC
	LD	C,A
	LD	A,B
	OR	A
	JR	Z,AC_UPPER
	DEC	A
	JR	Z,AC_LOWER
	LD	A,C
	POP	BC
	RET
AC_UPPER:
	LD	A,C
	CALL	TO_UPPER
	POP	BC
	RET
AC_LOWER:
	LD	A,C
	CALL	TO_LOWER
	POP	BC
	RET

TO_UPPER:
	CP	'a'
	RET	C
	CP	'z'+1
	RET	NC
	SUB	20H
	RET

TO_LOWER:
	CP	'A'
	RET	C
	CP	'Z'+1
	RET	NC
	ADD	A,20H
	RET

; BLB_UPPERCASE_REG: Checks if (HL) points to a register/condition identifier
BLB_UPPERCASE_REG:
	LD	A,(HL)
	CP	'A'
	JR	C,BUR_NOT_ALPHA
	CP	'Z'+1
	JR	C,BUR_IS_ALPHA
	CP	'a'
	JR	C,BUR_NOT_ALPHA
	CP	'z'+1
	JR	C,BUR_IS_ALPHA
BUR_NOT_ALPHA:
	OR	A
	RET

BUR_IS_ALPHA:
	PUSH	HL
	PUSH	BC
	LD	B,0
BUR_LEN_LOOP:
	INC	HL
	INC	B
	LD	A,(HL)
	CALL	IS_ID_CHAR_P
	JR	C,BUR_LEN_LOOP
	LD	A,B
	POP	BC
	POP	HL

	CP	1
	JR	Z,BUR_CHECK_LEN1
	CP	2
	JR	Z,BUR_CHECK_LEN2
	CP	3
	JR	Z,BUR_CHECK_LEN3
	OR	A
	RET

BUR_CHECK_LEN1:
	LD	A,(HL)
	CALL	TO_UPPER
	LD	(BUR_TEMP1),A
	PUSH	HL
	PUSH	BC
	LD	HL,TBL_BUR_REG1
	LD	B,13
BUR_L1_LOOP:
	LD	A,(BUR_TEMP1)
	CP	(HL)
	JR	Z,BUR_L1_MATCH
	INC	HL
	DJNZ	BUR_L1_LOOP
	POP	BC
	POP	HL
	OR	A
	RET

BUR_L1_MATCH:
	POP	BC
	POP	HL
	CALL	BUR_EMIT_CHAR
	SCF
	RET

BUR_CHECK_LEN2:
	LD	A,(HL)
	CALL	TO_UPPER
	LD	(BUR_TEMP1),A
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	(BUR_TEMP2),A
	DEC	HL

	PUSH	HL
	PUSH	BC
	LD	HL,TBL_BUR_REG2
	LD	B,11
BUR_L2_LOOP:
	LD	A,(BUR_TEMP1)
	CP	(HL)
	JR	NZ,BUR_L2_NEXT
	INC	HL
	LD	A,(BUR_TEMP2)
	CP	(HL)
	JR	Z,BUR_L2_MATCH
	DEC	HL
BUR_L2_NEXT:
	INC	HL
	INC	HL
	DJNZ	BUR_L2_LOOP
	POP	BC
	POP	HL
	OR	A
	RET

BUR_L2_MATCH:
	POP	BC
	POP	HL
	CALL	BUR_EMIT_CHAR
	CALL	BUR_EMIT_CHAR
	SCF
	RET

BUR_CHECK_LEN3:
	LD	A,(HL)
	CALL	TO_UPPER
	LD	(BUR_TEMP1),A
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	(BUR_TEMP2),A
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	LD	(BUR_TEMP3),A
	DEC	HL
	DEC	HL

	PUSH	HL
	PUSH	BC
	LD	HL,TBL_BUR_REG3
	LD	B,4
BUR_L3_LOOP:
	LD	A,(BUR_TEMP1)
	CP	(HL)
	JR	NZ,BUR_L3_NEXT
	INC	HL
	LD	A,(BUR_TEMP2)
	CP	(HL)
	JR	NZ,BUR_L3_NEXT1
	INC	HL
	LD	A,(BUR_TEMP3)
	CP	(HL)
	JR	Z,BUR_L3_MATCH
	DEC	HL
BUR_L3_NEXT1:
	DEC	HL
BUR_L3_NEXT:
	INC	HL
	INC	HL
	INC	HL
	DJNZ	BUR_L3_LOOP
	POP	BC
	POP	HL
	OR	A
	RET

BUR_L3_MATCH:
	POP	BC
	POP	HL
	CALL	BUR_EMIT_CHAR
	CALL	BUR_EMIT_CHAR
	CALL	BUR_EMIT_CHAR
	SCF
	RET

IS_ID_CHAR_P:
	CP	'_'
	JR	Z,IICP_YES
	CP	'0'
	JR	C,IICP_NO
	CP	'9'+1
	JR	C,IICP_YES
	CP	'A'
	JR	C,IICP_NO
	CP	'Z'+1
	JR	C,IICP_YES
	CP	'a'
	JR	C,IICP_NO
	CP	'z'+1
	JR	C,IICP_YES
IICP_NO:
	OR	A
	RET
IICP_YES:
	SCF
	RET

;------------------------------------------------------------------------------
; Host API Trampoline Wrappers (Vectors at HOST_API_PTR)
;------------------------------------------------------------------------------
CALL_HOST_CHECKOUT:
	LD	BC,18			; IX+18: Call HOST_CHECKOUT_LINE
	JR	CALL_HOST_VEC_BC

CALL_HOST_COMMIT:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	PUSH	BC
	LD	BC,21			; IX+21: Call HOST_COMMIT_LINE
	ADD	IY,BC
	POP	BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

CALL_HOST_PRINT:
	LD	BC,27			; IX+27: Call PRINT_STR
	JR	CALL_HOST_VEC_BC

CALL_HOST_GETKEY:
	LD	BC,30			; IX+30: Call GET_KEY
	JR	CALL_HOST_VEC_BC

CALL_HOST_STATUS:
	LD	BC,33			; IX+33: Call SET_STATUS_MSG
	JR	CALL_HOST_VEC_BC

CALL_HOST_CHECKKEY:
	LD	BC,46			; IX+46: Call CHECK_KEY_READY
CALL_HOST_VEC_BC:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	IX
	POP	IY
	ADD	IY,BC
	CALL	CALL_IY_VEC
	POP	IX
	RET

;------------------------------------------------------------------------------
; WAIT_KEY_HYGIENIC / CHECK_STANDALONE_ESC: Drain VT100 CSI/SS3 tails on ESC
;------------------------------------------------------------------------------
WAIT_ESC_SEQ:
	LD	BC,600
BT_WES_LP:
	PUSH	BC
	CALL	CALL_HOST_CHECKKEY
	POP	BC
	JR	NZ,BT_WES_GOT
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,BT_WES_LP
	SCF
	RET
BT_WES_GOT:
	CALL	CALL_HOST_GETKEY
	OR	A
	RET

CHECK_STANDALONE_ESC:
	CALL	WAIT_ESC_SEQ
	RET	C			; Timeout -> standalone ESC (CY=1)
	CP	'['
	JR	Z,BT_CSE_CSI
	CP	'O'
	JR	Z,BT_CSE_SS3
	OR	A
	RET
BT_CSE_SS3:
	CALL	WAIT_ESC_SEQ
	OR	A
	RET
BT_CSE_CSI:
	CALL	WAIT_ESC_SEQ
	JR	C,BT_CSE_DONE
	CP	20H
	JR	C,BT_CSE_DONE
	CP	40H
	JR	C,BT_CSE_CSI
BT_CSE_DONE:
	OR	A			; CY=0 -> drained CSI/SS3 sequence
	RET

WAIT_KEY_HYGIENIC:
	CALL	CALL_HOST_GETKEY
	CP	27
	RET	NZ
	JR	CHECK_STANDALONE_ESC

CALL_HOST_LOCATE:
	PUSH	IX
	EX	(SP),HL
	PUSH	BC
	LD	BC,52			; Offset +52: LOCATE_RC (H=Row, L=Col)
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

;------------------------------------------------------------------------------
; Centered Modal Box Renderer
;------------------------------------------------------------------------------
RENDER_CENTERED_BOX:
	; B = line count, C = box width, HL = table of line string addresses
	LD	IX,(HOST_API_PTR)
	LD	A,(IX+16)
	SUB	B
	SRL	A
	INC	A
	LD	D,A			; D = StartRow

	LD	A,(IX+14)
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
	RET

CALL_IY_VEC:
	JP	(IY)

; Local String Copy helper
COPY_STR_Z_LOCAL:
	LD	A,(HL)
	OR	A
	RET	Z
	LD	(DE),A
	INC	HL
	INC	DE
	JR	COPY_STR_Z_LOCAL

FORMAT_DEC_5_DE:
	PUSH	BC
	LD	BC,-10000
	CALL	FMT_DIGIT
	LD	BC,-1000
	CALL	FMT_DIGIT
	LD	BC,-100
	CALL	FMT_DIGIT
	LD	BC,-10
	CALL	FMT_DIGIT
	LD	A,L
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	POP	BC
	RET

FMT_DIGIT:
	LD	A,'0'-1
FMT_D_LOOP:
	INC	A
	ADD	HL,BC
	JR	C,FMT_D_LOOP
	SBC	HL,BC
	LD	(DE),A
	INC	DE
	RET

;------------------------------------------------------------------------------
; Static Tables & Strings
;------------------------------------------------------------------------------
TBL_BUR_REG1:
	DB	"ABCDEHLIRZCPM"
TBL_BUR_REG2:
	DB	"AF","BC","DE","HL","IX","IY","SP","NZ","NC","PO","PE"
TBL_BUR_REG3:
	DB	"IXH","IXL","IYH","IYL"

;------------------------------------------------------------------------------
; Working Storage & Schemas
;------------------------------------------------------------------------------
HOST_API_PTR:		DW	0
HOST_ACTIVE_LINE_BUF:	DW	0
HOST_ACTIVE_LINE_LEN:	DW	0
TOTAL_LINES_VAL:	DW	0
BEAUTIFY_START_ROW:	DW	0
BEAUTIFY_END_ROW:	DW	0
CUR_ROW_VAL:		DW	0
ANY_LINE_MODIFIED:	DB	0
CFG_TAB_MASK:		DB	7

; Schemas (24 bytes copied from host BEAUTIFIER_CONFIG)
FMT_ANIMATE:		DB	1
FMT_STMT_MNEM_CNT:	DB	9
FMT_STMT_MNEM_UNT:	DB	0
FMT_STMT_MNEM_MOD:	DB	1
FMT_STMT_OP1_CNT:	DB	17
FMT_STMT_OP1_UNT:	DB	0
FMT_STMT_OP1_MOD:	DB	1
FMT_STMT_OP2_CNT:	DB	0
FMT_STMT_OP2_UNT:	DB	0
FMT_STMT_OP2_MOD:	DB	0
FMT_STMT_COMM_CNT:	DB	41
FMT_STMT_COMM_UNT:	DB	0
FMT_STMT_COMM_MOD:	DB	1

FMT_LABEL_COL_CNT:	DB	1
FMT_LABEL_COL_UNT:	DB	0
FMT_LABEL_COL_MOD:	DB	1
FMT_LABEL_COLON:	DB	':'
FMT_LABEL_PLACE:	DB	'S'

FMT_COMM_COL1_MOD:	DB	0
FMT_COMM_IND_MOD:	DB	'M'

FMT_CASE_MNEM:		DB	0
FMT_CASE_OPER:		DB	0
FMT_CASE_LABL:		DB	2
FMT_CASE_CNST:		DB	0

BUR_TEMP1:		DB	0
BUR_TEMP2:		DB	0
BUR_TEMP3:		DB	0
BLB_QUOTE_TEMP:		DB	0
PREV_WAS_ID_CHAR:	DB	0
BLB_MNEM_CASE_TEMP:	DB	0

CFG_PRESET_IDX:		DB	0
SAVED_PRESET_IDX:	DB	0
SAVED_CASE_MNEM:	DB	0
SAVED_CASE_OPER:	DB	0
SAVED_ANIMATE:		DB	1

PRESET_COLUMNS:
	DB	9, 17, 41		; Preset 0: Standard
	DB	8, 16, 36		; Preset 1: Compact
	DB	10, 20, 48		; Preset 2: Wide

STR_PRESET_0:	DB	"Standard (9/17)"
STR_PRESET_1:	DB	"Compact  (8/16)"
STR_PRESET_2:	DB	"Wide    (10/20)"

STR_CASE_0:	DB	"UPPERCASE      "
STR_CASE_1:	DB	"lowercase      "
STR_CASE_2:	DB	"As-Is Preserved"

STR_ANIM_1:	DB	"ON (Real-Time) "
STR_ANIM_0:	DB	"OFF (Fast)     "

STR_BT_BORDER:		DB	"+------------------------------------+", 0

; Completion Dialog Table
BEAUTIFY_DONE_TABLE:
	DW	STR_BT_BORDER
	DW	STR_BTA_L2
	DW	STR_BT_BORDER
	DW	STR_BTD_MSG
	DW	STR_BT_BLANK
	DW	STR_BTD_KEY
	DW	STR_BT_BORDER

; Cancellation Dialog Table
BEAUTIFY_CANCEL_TABLE:
	DW	STR_BT_BORDER
	DW	STR_BTA_L2
	DW	STR_BT_BORDER
	DW	STR_BTC_MSG
	DW	STR_BT_BLANK
	DW	STR_BTD_KEY
	DW	STR_BT_BORDER

STR_BTD_MSG:		DB	"|      Beautification Complete       |", 0
STR_BTC_MSG:		DB	"|      Beautification Cancelled      |", 0
STR_BT_BLANK:		DB	"|                                    |", 0
STR_BTD_KEY:		DB	"|     Press any key to continue      |", 0

; About Dialog Table
BEAUTIFY_ABT_TABLE:
	DW	STR_BT_BORDER
	DW	STR_BTA_L2
	DW	STR_BT_BORDER
	DW	STR_BTA_L4
	DW	STR_BTA_L5
	DW	STR_BTA_L6
	DW	STR_BTA_L7
	DW	STR_BTA_L8
	DW	STR_BTA_L9
	DW	STR_BT_BORDER
	DW	STR_BTA_L11
	DW	STR_BT_BORDER

STR_BTA_L2:		DB	"|     Z80 Code Beautifier Plugin     |", 0
STR_BTA_L4:
	DB	"|    Version: v"
	INCLUDE	"ver_gen/ver_beautify.inc"
	DB	"("
	INCLUDE	"ver_gen/date_beautify.inc"
	DB	")    |", 0
STR_BTA_L5:		DB	"|  Compatible with SE.COM >= v0.9.7  |", 0
STR_BTA_L6:		DB	"|   Engine : Z80 Tokenizer & Lexer   |", 0
STR_BTA_L7:		DB	"|     Features: Column Alignment     |", 0
STR_BTA_L8:		DB	"|      Mnemonic/Register Casing      |", 0
STR_BTA_L9:		DB	"|        Block or Full Document      |", 0
STR_BTA_L11:		DB	"|     Press any key to continue      |", 0

; Configuration Dialog Table
BEAUTIFY_CFG_TABLE:
	DW	STR_BT_BORDER
	DW	STR_BTC_L2
	DW	STR_BT_BORDER
	DW	STR_BTC_L4
	DW	STR_BTC_L5
	DW	STR_BTC_L6
	DW	STR_BTC_L7
	DW	STR_BT_BORDER
	DW	STR_BTC_L8
	DW	STR_BTC_L9
	DW	STR_BT_BORDER

STR_BTC_L2:		DB	"|    Z80 Beautifier Configuration    |", 0
STR_BTC_L4:		DB	"| [1] Columns   : ["
STR_CFG_COLS_VAL:	DB	"Standard (9/17)"
			DB	"]  |", 0
STR_BTC_L5:		DB	"| [2] Mnemonics : ["
STR_CFG_MNEM_VAL:	DB	"UPPERCASE      "
			DB	"]  |", 0
STR_BTC_L6:		DB	"| [3] Registers : ["
STR_CFG_OPER_VAL:	DB	"UPPERCASE      "
			DB	"]  |", 0
STR_BTC_L7:		DB	"| [4] Animation : ["
STR_CFG_ANIM_VAL:	DB	"ON (Real-Time) "
			DB	"]  |", 0
STR_BTC_L8:		DB	"|        [1-4]=Toggle Option         |", 0
STR_BTC_L9:		DB	"| [Enter]=Save & Exit   [ESC]=Cancel |", 0

;==============================================================================
; Plugin Configuration File Subsystem (BEAUTIFY.CFG)
;==============================================================================

;------------------------------------------------------------------------------
; APPLY_COL_PRESET: Applies column preset in A (0=Standard, 1=Compact, 2=Wide)
;------------------------------------------------------------------------------
APPLY_COL_PRESET:
	PUSH	BC
	PUSH	HL
	LD	(CFG_PRESET_IDX),A
	LD	HL,PRESET_COLUMNS
	LD	C,A
	LD	B,0
	ADD	HL,BC
	ADD	HL,BC
	ADD	HL,BC			; HL = PRESET_COLUMNS + (A * 3)
	LD	A,(HL)
	LD	(FMT_STMT_MNEM_CNT),A
	INC	HL
	LD	A,(HL)
	LD	(FMT_STMT_OP1_CNT),A
	INC	HL
	LD	A,(HL)
	LD	(FMT_STMT_COMM_CNT),A
	POP	HL
	POP	BC
	RET

;------------------------------------------------------------------------------
; INIT_PLUGIN_FCB: Sets up PLUGIN_CFG_FCB for BEAUTIFY.CFG on default drive
;------------------------------------------------------------------------------
INIT_PLUGIN_FCB:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,PLUGIN_CFG_FCB
	LD	(HL),0			; 0 = Default drive
	INC	HL
	EX	DE,HL			; DE = PLUGIN_CFG_FCB + 1 (destination)
	LD	HL,STR_PLUGIN_CFG_NAME	; HL = STR_PLUGIN_CFG_NAME (source)
	LD	BC,11
	LDIR				; Copies 11 bytes to PLUGIN_CFG_FCB+1, DE ends at PLUGIN_CFG_FCB+12
	EX	DE,HL			; HL = PLUGIN_CFG_FCB + 12
	XOR	A
	LD	B,24			; Zero bytes 12..35
IPF_ZERO:
	LD	(HL),A
	INC	HL
	DJNZ	IPF_ZERO
	POP	HL
	POP	DE
	POP	BC
	RET

;------------------------------------------------------------------------------
; BDOS_CFG_FCB / CALL_HOST_BDOS: Invoke Host API +91 (TRAMP_BDOS) safely
;------------------------------------------------------------------------------
BDOS_CFG_FCB:
	LD	DE,PLUGIN_CFG_FCB
CALL_HOST_BDOS:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,91			; Offset +91: TRAMP_BDOS
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

;------------------------------------------------------------------------------
; RESTORE_DEFAULT_DMA: Restores standard CP/M DMA at 0080H
;------------------------------------------------------------------------------
RESTORE_DEFAULT_DMA:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	DE,0080H
	LD	C,26			; BDOS 26: Set DMA
	CALL	CALL_HOST_BDOS
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

;------------------------------------------------------------------------------
; LOAD_PLUGIN_CFG: Loads BEAUTIFY.CFG from default drive if present
;------------------------------------------------------------------------------
LOAD_PLUGIN_CFG:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	IX

	; Clear buffer to 1AH (EOF)
	LD	HL,PLUGIN_CFG_BUF
	LD	(HL),1AH
	LD	DE,PLUGIN_CFG_BUF+1
	LD	BC,255
	LDIR

	; Set DMA to PLUGIN_CFG_BUF
	LD	DE,PLUGIN_CFG_BUF
	LD	C,26
	CALL	CALL_HOST_BDOS

	; Initialize FCB
	CALL	INIT_PLUGIN_FCB

	; Open BEAUTIFY.CFG (BDOS 15)
	LD	C,15
	CALL	BDOS_CFG_FCB
	CP	0FFH
	JR	Z,LPC_EXIT_NOFILE

	; Read record 0 (BDOS 20)
	LD	C,20
	CALL	BDOS_CFG_FCB
	OR	A
	JR	NZ,LPC_CLOSE_EXIT

	; Set DMA to PLUGIN_CFG_BUF + 128
	LD	DE,PLUGIN_CFG_BUF + 128
	LD	C,26
	CALL	CALL_HOST_BDOS

	; Read record 1 (BDOS 20)
	LD	C,20
	CALL	BDOS_CFG_FCB

LPC_CLOSE_EXIT:
	; Close file (BDOS 16)
	LD	C,16
	CALL	BDOS_CFG_FCB

	CALL	PARSE_PLUGIN_CFG_BUFFER

LPC_EXIT_NOFILE:
	CALL	RESTORE_DEFAULT_DMA
	POP	IX
	POP	HL
	POP	DE
	POP	BC
	RET

;------------------------------------------------------------------------------
; PARSE_PLUGIN_CFG_BUFFER: Parses text in PLUGIN_CFG_BUF (up to 256 bytes)
;------------------------------------------------------------------------------
PARSE_PLUGIN_CFG_BUFFER:
	LD	HL,PLUGIN_CFG_BUF
	LD	DE,PLUGIN_CFG_BUF + 256

PPC_LINE_START:
	LD	A,H
	CP	D
	JR	NZ,PPC_NOT_BUF_END
	LD	A,L
	CP	E
	RET	Z
PPC_NOT_BUF_END:
	LD	A,(HL)
	CP	1AH			; Ctrl-Z (EOF)
	RET	Z
	OR	A			; Null (EOF)
	RET	Z
	CP	'#'
	JP	Z,PPC_SKIP_LINE
	CP	';'
	JP	Z,PPC_SKIP_LINE
	CP	13			; CR
	JP	Z,PPC_SKIP_LINE
	CP	10			; LF
	JP	Z,PPC_NEXT_CHAR
	CP	' '
	JP	Z,PPC_NEXT_CHAR
	CP	9
	JP	Z,PPC_NEXT_CHAR

	; Match Key Prefix
	CALL	TO_UPPER
	CP	'C'			; COLUMNS
	JR	Z,PPC_CHECK_COL
	CP	'M'			; MNEMONICS
	JR	Z,PPC_CHECK_MNEM
	CP	'R'			; REGISTERS
	JR	Z,PPC_CHECK_REG
	CP	'A'			; ANIMATE
	JR	Z,PPC_CHECK_ANIM
	JP	PPC_SKIP_LINE

PPC_CHECK_COL:
	CALL	PPC_FIND_VALUE
	JP	C,PPC_SKIP_LINE
	CALL	TO_UPPER
	CP	'C'			; COMPACT
	JR	Z,PPC_SET_COL_1
	CP	'W'			; WIDE
	JR	Z,PPC_SET_COL_2
	XOR	A			; STANDARD (0)
	JR	PPC_SET_COL_A
PPC_SET_COL_1:
	LD	A,1
	JR	PPC_SET_COL_A
PPC_SET_COL_2:
	LD	A,2
PPC_SET_COL_A:
	CALL	APPLY_COL_PRESET
	JP	PPC_SKIP_LINE

PPC_CHECK_MNEM:
	CALL	PPC_FIND_VALUE
	JP	C,PPC_SKIP_LINE
	CALL	PARSE_CASE_TOKEN
	LD	(FMT_CASE_MNEM),A
	JP	PPC_SKIP_LINE

PPC_CHECK_REG:
	CALL	PPC_FIND_VALUE
	JP	C,PPC_SKIP_LINE
	CALL	PARSE_CASE_TOKEN
	LD	(FMT_CASE_OPER),A
	JP	PPC_SKIP_LINE

PPC_CHECK_ANIM:
	CALL	PPC_FIND_VALUE
	JP	C,PPC_SKIP_LINE
	LD	A,(HL)
	CP	'0'
	JR	Z,PPC_SET_ANIM_0
	CALL	TO_UPPER
	CP	'F'			; FAST
	JR	Z,PPC_SET_ANIM_0
	CP	'N'			; NO
	JR	Z,PPC_SET_ANIM_0
	CP	'O'
	JR	NZ,PPC_SET_ANIM_1
	INC	HL
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'F'			; OF(F)
	JR	Z,PPC_SET_ANIM_0
PPC_SET_ANIM_1:
	LD	A,1
	LD	(FMT_ANIMATE),A
	JP	PPC_SKIP_LINE
PPC_SET_ANIM_0:
	XOR	A
	LD	(FMT_ANIMATE),A
	JP	PPC_SKIP_LINE

PPC_NEXT_CHAR:
	INC	HL
	JP	PPC_LINE_START

PPC_SKIP_LINE:
	LD	A,H
	CP	D
	JR	NZ,PPC_SL_NOT_END
	LD	A,L
	CP	E
	RET	Z
PPC_SL_NOT_END:
	LD	A,(HL)
	INC	HL
	CP	1AH
	RET	Z
	OR	A
	RET	Z
	CP	10			; LF
	JP	Z,PPC_LINE_START
	JR	PPC_SKIP_LINE

; PPC_FIND_VALUE: Advances HL to '=' and skips spaces
PPC_FIND_VALUE:
	LD	A,(HL)
	OR	A
	SCF
	RET	Z
	CP	1AH
	SCF
	RET	Z
	CP	10
	SCF
	RET	Z
	CP	13
	SCF
	RET	Z
	CP	'='
	JR	Z,PPC_GOT_EQ
	INC	HL
	JR	PPC_FIND_VALUE
PPC_GOT_EQ:
	INC	HL			; skip '='
PPC_SKIP_VAL_WS:
	LD	A,(HL)
	CP	' '
	JR	Z,PPC_SVW_INC
	CP	9
	JR	Z,PPC_SVW_INC
	OR	A			; Carry = 0
	RET
PPC_SVW_INC:
	INC	HL
	JR	PPC_SKIP_VAL_WS

; PARSE_CASE_TOKEN: Checks char at (HL)
PARSE_CASE_TOKEN:
	LD	A,(HL)
	CALL	TO_UPPER
	CP	'L'
	JR	Z,PCT_LOWER
	CP	'A'
	JR	Z,PCT_ASIS
	CP	'P'
	JR	Z,PCT_ASIS
	XOR	A			; 0 = UPPER
	RET
PCT_LOWER:
	LD	A,1
	RET
PCT_ASIS:
	LD	A,2
	RET

;------------------------------------------------------------------------------
; SAVE_PLUGIN_CFG: Writes BEAUTIFY.CFG to current default drive
;------------------------------------------------------------------------------
SAVE_PLUGIN_CFG:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	IX

	; Fill buffer with 1AH (EOF)
	LD	HL,PLUGIN_CFG_BUF
	LD	(HL),1AH
	LD	DE,PLUGIN_CFG_BUF+1
	LD	BC,255
	LDIR

	; Pointer to write into buffer
	LD	DE,PLUGIN_CFG_BUF

	; 1. Header: "# BEAUTIFY.CFG - Z80 Beautifier Config\r\n"
	LD	HL,STR_P_CFG_HDR
	CALL	APPEND_P_STR

	; 2. "COLUMNS="
	LD	HL,STR_P_KEY_COL
	CALL	APPEND_P_STR

	LD	A,(CFG_PRESET_IDX)
	CP	1
	JR	Z,SPC_COL_CMP
	CP	2
	JR	Z,SPC_COL_WIDE
	LD	HL,STR_P_VAL_STD
	JR	SPC_PUT_COL
SPC_COL_CMP:
	LD	HL,STR_P_VAL_CMP
	JR	SPC_PUT_COL
SPC_COL_WIDE:
	LD	HL,STR_P_VAL_WIDE
SPC_PUT_COL:
	CALL	APPEND_P_STR

	; 3. "MNEMONICS="
	LD	HL,STR_P_KEY_MNEM
	CALL	APPEND_P_STR

	LD	A,(FMT_CASE_MNEM)
	CALL	GET_CASE_STR_HL
	CALL	APPEND_P_STR

	; 4. "REGISTERS="
	LD	HL,STR_P_KEY_REG
	CALL	APPEND_P_STR

	LD	A,(FMT_CASE_OPER)
	CALL	GET_CASE_STR_HL
	CALL	APPEND_P_STR

	; 5. "ANIMATE="
	LD	HL,STR_P_KEY_ANIM
	CALL	APPEND_P_STR

	LD	A,(FMT_ANIMATE)
	OR	A
	JR	Z,SPC_ANIM_0
	LD	HL,STR_P_VAL_1
	JR	SPC_PUT_ANIM
SPC_ANIM_0:
	LD	HL,STR_P_VAL_0
SPC_PUT_ANIM:
	CALL	APPEND_P_STR

	; Save buffer end pointer
	PUSH	DE

	; Set DMA to record 0
	LD	DE,PLUGIN_CFG_BUF
	LD	C,26
	CALL	CALL_HOST_BDOS

	; Delete existing file (BDOS 19)
	CALL	INIT_PLUGIN_FCB
	LD	C,19
	CALL	BDOS_CFG_FCB

	; Make new file (BDOS 22)
	CALL	INIT_PLUGIN_FCB
	LD	C,22
	CALL	BDOS_CFG_FCB
	CP	0FFH
	JR	Z,SPC_EXIT_POP

	; Write record 0 (BDOS 21)
	LD	C,21
	CALL	BDOS_CFG_FCB
	OR	A
	JR	NZ,SPC_CLOSE_EXIT

	POP	DE			; Restore buffer end pointer
	PUSH	DE
	LD	HL,PLUGIN_CFG_BUF + 128
	LD	A,D
	CP	H
	JR	C,SPC_CLOSE_EXIT
	JR	NZ,SPC_WRITE_REC1
	LD	A,E
	CP	L
	JR	C,SPC_CLOSE_EXIT

SPC_WRITE_REC1:
	LD	DE,PLUGIN_CFG_BUF + 128
	LD	C,26
	CALL	CALL_HOST_BDOS

	LD	C,21
	CALL	BDOS_CFG_FCB

SPC_CLOSE_EXIT:
	POP	DE
	LD	C,16			; Close
	CALL	BDOS_CFG_FCB

SPC_EXIT:
	CALL	RESTORE_DEFAULT_DMA
	POP	IX
	POP	HL
	POP	DE
	POP	BC
	RET

SPC_EXIT_POP:
	POP	DE
	JR	SPC_EXIT

; APPEND_P_STR: Copies null-terminated string at HL to DE, advances DE
APPEND_P_STR:
	LD	A,(HL)
	OR	A
	RET	Z
	LD	(DE),A
	INC	HL
	INC	DE
	JR	APPEND_P_STR

; GET_CASE_STR_HL: A = 0..2, returns HL pointing to case value string
GET_CASE_STR_HL:
	CP	1
	JR	Z,GCS_LOWER
	CP	2
	JR	Z,GCS_ASIS
	LD	HL,STR_P_VAL_UPPER
	RET
GCS_LOWER:
	LD	HL,STR_P_VAL_LOWER
	RET
GCS_ASIS:
	LD	HL,STR_P_VAL_ASIS
	RET

STR_PLUGIN_CFG_NAME:	DB	"BEAUTIFYCFG"
STR_P_CFG_HDR:		DB	"# BEAUTIFY.CFG - Z80 Beautifier Config",13,10,0
STR_P_KEY_COL:		DB	"COLUMNS=",0
STR_P_VAL_STD:		DB	"STANDARD",13,10,0
STR_P_VAL_CMP:		DB	"COMPACT",13,10,0
STR_P_VAL_WIDE:		DB	"WIDE",13,10,0

STR_P_KEY_MNEM:		DB	"MNEMONICS=",0
STR_P_KEY_REG:		DB	"REGISTERS=",0
STR_P_VAL_UPPER:	DB	"UPPER",13,10,0
STR_P_VAL_LOWER:	DB	"LOWER",13,10,0
STR_P_VAL_ASIS:		DB	"ASIS",13,10,0

STR_P_KEY_ANIM:		DB	"ANIMATE=",0
STR_P_VAL_1:		DB	"1",13,10,0
STR_P_VAL_0:		DB	"0",13,10,0

;------------------------------------------------------------------------------
; Uninitialized Working Storage (BSS)
; Total required: LINE_OUTPUT_BUF / PLUGIN_CFG_BUF (256) + FCB (36) = 292 B
;------------------------------------------------------------------------------
BSS_START:
LINE_OUTPUT_BUF		EQU	BSS_START
PLUGIN_CFG_BUF		EQU	LINE_OUTPUT_BUF
PLUGIN_CFG_FCB		EQU	LINE_OUTPUT_BUF + 256
BSS_END			EQU	PLUGIN_CFG_FCB + 36
BSS_SIZE		EQU	BSS_END - BSS_START

