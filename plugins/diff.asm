;==============================================================================
; DIFF.ASM - Graphical Split-Screen File Comparison & Merge Plugin for SE.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format - 16KB Far RAM Class
;
; Provides visual side-by-side file comparison and interactive hunk merging:
;   - Reads active editor buffer (Doc A) via Host API CALL_CHECKOUT_LINE
;   - Prompts for comparison file (Doc B) via Tier 2 centered modal dialog
;   - Ingests Doc B via CP/M BDOS sequential reads into Far RAM buffers
;   - Computes fast line-hash difference alignment across both documents
;   - Renders 80x24 / 120x40 synchronized side-by-side graphical diff panes
;   - Highlights modifications, additions, and deletions with ANSI attributes
;   - Interactive merging: press 'C' to copy hunk from Doc B into Doc A
;   - Navigation: Up/Down/PgUp/PgDn/Home/End, Next/Prev hunk (N/P), Exit (Q)
;
; Entry:
;   IX = Pointer to PLUGIN_HOST_API vector (Upper Common RAM)
; Returns:
;   A  = 2 (Document mutated) or 0 (Clean / unmodified)
;   CY = 0 (Success)
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Plugin Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_DIFF_EXECUTE		; +0: Action 0 (Main Execution)
	JP	DO_DIFF_ABOUT		; +3: Action 1 (About Screen)
	SCF				; +6: Action 2 (Config - Not Supported)
	RET
	NOP

;------------------------------------------------------------------------------
; Host API Vector Offsets (Base = HOST_API_PTR in Upper Common RAM)
;------------------------------------------------------------------------------
OFF_MAGIC		EQU	0
OFF_VERSION		EQU	2
OFF_ACTIVE_LINE_BUF	EQU	4
OFF_ACTIVE_LINE_LEN	EQU	6
OFF_CUR_ROW		EQU	8
OFF_TOTAL_LINES		EQU	10
OFF_CUR_COL		EQU	12
OFF_COLS		EQU	14
OFF_CONTEXT		EQU	15
OFF_ROWS		EQU	16
OFF_CHECKOUT_LINE	EQU	18
OFF_COMMIT_LINE		EQU	21
OFF_PUTC		EQU	24
OFF_PRINT_STR		EQU	27
OFF_GET_KEY		EQU	30
OFF_SET_STATUS		EQU	33
OFF_LOCATE_RC		EQU	52
OFF_REDRAW_BASE		EQU	61
OFF_HIDE_CURSOR		EQU	76
OFF_SHOW_CURSOR		EQU	79
OFF_WORK_FCB		EQU	89
OFF_BDOS		EQU	91
OFF_FAR_BDOS_DMA	EQU	94
OFF_FAR_BDOS_FCB	EQU	96

;------------------------------------------------------------------------------
; Action 0: Main Execution - File Comparison & Merge Viewport
;------------------------------------------------------------------------------
DO_DIFF_EXECUTE:
	; Verify Host API signature 'SE'
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JR	Z,API_SIG_OK
	PUSH	IY
	POP	IX
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JP	NZ,DIFF_INIT_ERR
API_SIG_OK:
	LD	A,(IX+OFF_MAGIC+1)
	CP	'E'
	JP	NZ,DIFF_INIT_ERR

	; Cache Host API vector pointer
	PUSH	IX
	POP	HL
	LD	(HOST_API_PTR),HL

	; Read Screen Geometry (+14 cols, +16 rows)
	LD	A,(IX+OFF_COLS)
	OR	A
	JR	NZ,COLS_DETECTED
	LD	A,80
COLS_DETECTED:
	LD	(HOST_COLS),A

	LD	A,(IX+OFF_ROWS)
	OR	A
	JR	NZ,ROWS_DETECTED
	LD	A,24
ROWS_DETECTED:
	LD	(HOST_ROWS),A

	; Compute Pane Width: (HOST_COLS - 2) / 2
	DEC	A
	DEC	A
	SRL	A
	LD	(PANE_WIDTH),A

	; Read active document total lines (pointer at IX+10)
	LD	L,(IX+OFF_TOTAL_LINES)
	LD	H,(IX+OFF_TOTAL_LINES+1)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = DOC_A_TOTAL_LINES
	LD	(DOC_A_TOTAL_LINES),DE

	; Check if active document is empty
	LD	A,D
	OR	E
	JR	NZ,DOC_A_NOT_EMPTY
	CALL	SHOW_EMPTY_DOC_ALERT
	JP	FINISH_NO_CHANGES

DOC_A_NOT_EMPTY:
	; Reset modified flag
	XOR	A
	LD	(DOC_MUTATED_FLAG),A

	; Prompt for comparison filename (Document B) via Tier 2 modal
	CALL	PROMPT_DOC_B_FILENAME
	JP	C,FINISH_NO_CHANGES	; User pressed ESC -> abort cleanly

	; Read and ingest Document B from CP/M disk
	CALL	INGEST_DOC_B_FILE
	JP	C,FINISH_NO_CHANGES	; File not found / read error -> abort

	; Compute hashes for Document A lines
	CALL	HASH_DOC_A_LINES

	; Compute diff alignment matrix
	CALL	COMPUTE_DIFF_ALIGNMENT

	; Enter interactive split-screen diff viewport loop
	CALL	RUN_DIFF_VIEWPORT_LOOP

	; Check if document was modified by interactive merge
	LD	A,(DOC_MUTATED_FLAG)
	OR	A
	JR	Z,FINISH_NO_CHANGES

	; Return A = 2 (Document mutated), CY = 0 (Success)
	CALL	HOST_REDRAW_BASE
	LD	A,2
	AND	A
	RET

FINISH_NO_CHANGES:
	CALL	HOST_REDRAW_BASE
	XOR	A			; A = 0 (Clean)
	AND	A			; CY = 0
	RET

DIFF_INIT_ERR:
	SCF				; CY = 1 (Error)
	LD	A,0FFH
	RET

;------------------------------------------------------------------------------
; Modal Alert: Active Document Empty
;------------------------------------------------------------------------------
SHOW_EMPTY_DOC_ALERT:
	CALL	HOST_HIDE_CURSOR
	LD	H,10
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_EMPTY_ALERT_1
	CALL	HOST_PRINT
	LD	H,11
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_EMPTY_ALERT_2
	CALL	HOST_PRINT
	LD	H,12
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_EMPTY_ALERT_3
	CALL	HOST_PRINT
	CALL	HOST_GETKEY
	RET

STR_EMPTY_ALERT_1:
	DB	"+------------------------------------------------+", '$'
STR_EMPTY_ALERT_2:
	DB	"| Active document is empty! Compare requires text. |", '$'
STR_EMPTY_ALERT_3:
	DB	"+------------------------------------------------+", '$'

;------------------------------------------------------------------------------
; Prompt Document B Filename (Tier 2 Centered Modal Dialog)
; Output: CY = 0 on accept, CY = 1 on cancel (ESC)
;------------------------------------------------------------------------------
PROMPT_DOC_B_FILENAME:
	CALL	HOST_HIDE_CURSOR

	; Calculate Centered Row: (HOST_ROWS - 8) / 2 + 1
	LD	A,(HOST_ROWS)
	SUB	8
	SRL	A
	INC	A
	LD	(PROMPT_START_ROW),A

	; Initialize filename buffer with default 'OTHER.TXT'
	LD	HL,STR_DEFAULT_FN
	LD	DE,DOC_B_FILENAME
	LD	BC,10
	LDIR
	XOR	A
	LD	(DE),A
	LD	A,9
	LD	(DOC_B_FN_LEN),A

REDRAW_PROMPT_BOX:
	LD	A,(PROMPT_START_ROW)
	LD	H,A
	LD	L,16			; Centered 50-col box on 80-col screen
	CALL	HOST_LOCATE
	LD	DE,STR_PBOX_R1
	CALL	HOST_PRINT

	INC	H
	CALL	HOST_LOCATE
	LD	DE,STR_PBOX_R2
	CALL	HOST_PRINT

	INC	H
	CALL	HOST_LOCATE
	LD	DE,STR_PBOX_R3
	CALL	HOST_PRINT

	INC	H
	CALL	HOST_LOCATE
	LD	DE,STR_PBOX_R4
	CALL	HOST_PRINT

	INC	H
	CALL	HOST_LOCATE
	LD	DE,STR_PBOX_R5_PRE
	CALL	HOST_PRINT

	; Print current filename buffer padded with spaces
	LD	B,20
	LD	HL,DOC_B_FILENAME
PRINT_FN_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,PRINT_PAD_SPACES
	CALL	HOST_PUTC
	INC	HL
	DJNZ	PRINT_FN_LOOP
	JR	PRINT_FN_DONE

PRINT_PAD_SPACES:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PRINT_PAD_SPACES

PRINT_FN_DONE:
	LD	DE,STR_PBOX_R5_POST
	CALL	HOST_PRINT

	LD	A,(PROMPT_START_ROW)
	ADD	A,5
	LD	H,A
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_PBOX_R6
	CALL	HOST_PRINT

	INC	H
	CALL	HOST_LOCATE
	LD	DE,STR_PBOX_R7
	CALL	HOST_PRINT

	INC	H
	CALL	HOST_LOCATE
	LD	DE,STR_PBOX_R8
	CALL	HOST_PRINT

; Filename input loop
PROMPT_INPUT_LOOP:
	; Position cursor at current input position inside [ ... ]
	LD	A,(PROMPT_START_ROW)
	ADD	A,4
	LD	H,A
	LD	A,(DOC_B_FN_LEN)
	ADD	A,19			; 16 + 3 = col 19
	LD	L,A
	CALL	HOST_LOCATE
	CALL	HOST_SHOW_CURSOR

	CALL	HOST_GETKEY
	PUSH	AF
	CALL	HOST_HIDE_CURSOR
	POP	AF

	; ESC (27): Cancel
	CP	27
	JR	Z,PROMPT_CANCEL

	; Enter (13): Accept
	CP	13
	JR	Z,PROMPT_ACCEPT

	; Backspace (8 or 127): Delete character
	CP	8
	JR	Z,PROMPT_BACKSPACE
	CP	127
	JR	Z,PROMPT_BACKSPACE

	; Printable ASCII (0x20..0x7E)
	CP	' '
	JR	C,PROMPT_INPUT_LOOP
	CP	7FH
	JR	NC,PROMPT_INPUT_LOOP

	; Check maximum length (14 characters for CP/M filename)
	LD	B,A
	LD	A,(DOC_B_FN_LEN)
	CP	14
	JR	NC,PROMPT_INPUT_LOOP	; Buffer full

	; Convert lowercase to uppercase
	LD	A,B
	CP	'a'
	JR	C,STORE_FN_CHAR
	CP	'z'+1
	JR	NC,STORE_FN_CHAR
	AND	5FH			; Force uppercase

STORE_FN_CHAR:
	LD	E,A
	LD	A,(DOC_B_FN_LEN)
	LD	C,A
	LD	B,0
	LD	HL,DOC_B_FILENAME
	ADD	HL,BC
	LD	(HL),E
	INC	HL
	LD	(HL),0
	LD	A,(DOC_B_FN_LEN)
	INC	A
	LD	(DOC_B_FN_LEN),A
	JP	REDRAW_PROMPT_BOX

PROMPT_BACKSPACE:
	LD	A,(DOC_B_FN_LEN)
	OR	A
	JP	Z,PROMPT_INPUT_LOOP	; Already empty
	DEC	A
	LD	(DOC_B_FN_LEN),A
	LD	C,A
	LD	B,0
	LD	HL,DOC_B_FILENAME
	ADD	HL,BC
	LD	(HL),0
	JP	REDRAW_PROMPT_BOX

PROMPT_CANCEL:
	SCF				; CY = 1 (Cancel)
	RET

PROMPT_ACCEPT:
	; Assert non-empty filename
	LD	A,(DOC_B_FN_LEN)
	OR	A
	JP	Z,PROMPT_INPUT_LOOP
	AND	A			; CY = 0 (Accepted)
	RET

STR_DEFAULT_FN:		DB	"OTHER.TXT", 0
STR_PBOX_R1:
	DB	"+------------------------------------------------+", '$'
STR_PBOX_R2:
	DB	"|          COMPARE & MERGE FILES (DIFF)          |", '$'
STR_PBOX_R3:
	DB	"+------------------------------------------------+", '$'
STR_PBOX_R4:
	DB	"| Enter comparison filename (Doc B):             |", '$'
STR_PBOX_R5_PRE:	DB	"| [ ", '$'
STR_PBOX_R5_POST:	DB	"          ] |", '$'
STR_PBOX_R6:
	DB	"|                                                |", '$'
STR_PBOX_R7:
	DB	"| [Enter]=Compare File              [ESC]=Cancel |", '$'
STR_PBOX_R8:
	DB	"+------------------------------------------------+", '$'

;------------------------------------------------------------------------------
; Ingest Document B from CP/M Disk into Far RAM Storage
; Output: CY = 0 on success, CY = 1 on error
;------------------------------------------------------------------------------
INGEST_DOC_B_FILE:
	; Fetch Upper Common RAM FCB and DMA buffer pointers from Host API
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_FAR_BDOS_FCB)
	LD	H,(IX+OFF_FAR_BDOS_FCB+1)
	LD	(COMMON_FCB_PTR),HL

	LD	L,(IX+OFF_FAR_BDOS_DMA)
	LD	H,(IX+OFF_FAR_BDOS_DMA+1)
	LD	(COMMON_DMA_PTR),HL

	; Initialize Common RAM FCB for Document B
	LD	HL,(COMMON_FCB_PTR)
	LD	(HL),0			; Default drive code (0)
	INC	HL
	LD	B,11			; Fill 8 name + 3 ext with spaces
INIT_FCB_SPACES:
	LD	(HL),' '
	INC	HL
	DJNZ	INIT_FCB_SPACES
	LD	B,24			; Clear remaining 24 bytes to 0
INIT_FCB_ZEROS:
	LD	(HL),0
	INC	HL
	DJNZ	INIT_FCB_ZEROS

	; Parse DOC_B_FILENAME into Common RAM FCB
	LD	HL,DOC_B_FILENAME
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	':'
	JR	NZ,NO_DRV_PRE
	LD	A,(HL)
	AND	1FH			; 'A'->1, 'B'->2, 'C'->3...
	LD	DE,(COMMON_FCB_PTR)
	LD	(DE),A
	INC	HL
	INC	HL			; Skip 'X:'
NO_DRV_PRE:
	LD	DE,(COMMON_FCB_PTR)
	INC	DE
	LD	B,8			; Up to 8 chars name
PARSE_NAME_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,PARSE_FCB_DONE
	CP	'.'
	JR	Z,PARSE_EXT_START
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	PARSE_NAME_LOOP

FIND_DOT_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,PARSE_FCB_DONE
	CP	'.'
	JR	Z,PARSE_EXT_START
	INC	HL
	JR	FIND_DOT_LOOP

PARSE_EXT_START:
	INC	HL			; Skip '.'
	LD	DE,(COMMON_FCB_PTR)
	PUSH	HL
	LD	HL,9
	ADD	HL,DE
	EX	DE,HL			; DE = FCB + 9
	POP	HL
	LD	B,3
PARSE_EXT_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,PARSE_FCB_DONE
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	PARSE_EXT_LOOP

PARSE_FCB_DONE:
	; Set CP/M DMA buffer to Common RAM DMA
	LD	DE,(COMMON_DMA_PTR)
	LD	C,26			; BDOS Set DMA
	CALL	HOST_BDOS

	; Open File via BDOS Call 15
	LD	DE,(COMMON_FCB_PTR)
	LD	C,15			; BDOS Open File
	CALL	HOST_BDOS
	CP	0FFH
	JR	NZ,DOC_B_OPEN_OK

	; File open error -> show alert
	CALL	SHOW_FILE_NOT_FOUND
	SCF				; CY = 1
	RET

DOC_B_OPEN_OK:
	; Reset storage counters
	LD	HL,0
	LD	(DOC_B_TOTAL_LINES),HL
	LD	(DOC_B_STORAGE_USED),HL
	LD	(DOC_B_CUR_LINE_LEN),HL

READ_SECTOR_LOOP:
	; Read next 128-byte sector via BDOS Call 20
	LD	DE,(COMMON_FCB_PTR)
	LD	C,20			; BDOS Read Sequential
	CALL	HOST_BDOS
	OR	A
	JR	NZ,READ_DOC_B_EOF	; Non-zero -> EOF

	; Process 128 bytes in Common RAM DMA buffer
	LD	HL,(COMMON_DMA_PTR)
	LD	B,128
PROCESS_BYTE_LOOP:
	LD	A,(HL)
	INC	HL

	; Check Ctrl+Z (EOF)
	CP	1AH
	JR	Z,READ_DOC_B_EOF

	; Check newline: CR (13) or LF (10)
	CP	13
	JR	Z,PROCESS_EOL
	CP	10
	JR	Z,PROCESS_EOL

	; Regular character -> append to DOC_B_STORAGE
	PUSH	HL
	PUSH	BC
	LD	HL,(DOC_B_STORAGE_USED)
	LD	BC,MAX_DOC_B_STORAGE
	OR	A
	SBC	HL,BC
	JR	NC,STORAGE_FULL	; Storage ceiling reached

	LD	HL,DOC_B_STORAGE
	LD	BC,(DOC_B_STORAGE_USED)
	ADD	HL,BC
	LD	(HL),A			; Store byte
	LD	HL,(DOC_B_STORAGE_USED)
	INC	HL
	LD	(DOC_B_STORAGE_USED),HL
	LD	HL,(DOC_B_CUR_LINE_LEN)
	INC	HL
	LD	(DOC_B_CUR_LINE_LEN),HL

STORAGE_FULL:
	POP	BC
	POP	HL
	DJNZ	PROCESS_BYTE_LOOP
	JR	READ_SECTOR_LOOP

PROCESS_EOL:
	; Finalize line if length > 0 or previous char was not newline
	PUSH	HL
	PUSH	BC
	LD	HL,(DOC_B_CUR_LINE_LEN)
	LD	A,H
	OR	L
	CALL	NZ,FINALIZE_DOC_B_LINE
	POP	BC
	POP	HL
	DJNZ	PROCESS_BYTE_LOOP
	JR	READ_SECTOR_LOOP

READ_DOC_B_EOF:
	; Finalize trailing line if any
	LD	HL,(DOC_B_CUR_LINE_LEN)
	LD	A,H
	OR	L
	CALL	NZ,FINALIZE_DOC_B_LINE

	; Ingest completed successfully
	AND	A			; CY = 0 (Success)
	RET

; Finalize current Document B line record
FINALIZE_DOC_B_LINE:
	LD	HL,(DOC_B_TOTAL_LINES)
	LD	BC,MAX_DIFF_LINES
	OR	A
	SBC	HL,BC
	RET	NC			; Max lines reached

	; Null-terminate line in storage
	LD	HL,DOC_B_STORAGE
	LD	BC,(DOC_B_STORAGE_USED)
	ADD	HL,BC
	LD	(HL),0
	LD	HL,(DOC_B_STORAGE_USED)
	INC	HL
	LD	(DOC_B_STORAGE_USED),HL

	; Calculate line offset in storage
	LD	DE,(DOC_B_STORAGE_USED)
	LD	HL,(DOC_B_CUR_LINE_LEN)
	INC	HL			; Include null
	EX	DE,HL
	OR	A
	SBC	HL,DE			; HL = start offset

	; Record line offset in DOC_B_LINE_OFFS
	PUSH	HL			; Preserve start offset
	LD	HL,(DOC_B_TOTAL_LINES)
	ADD	HL,HL			; HL = index * 2
	LD	DE,DOC_B_LINE_OFFS
	ADD	HL,DE			; HL = destination in table
	POP	DE			; DE = start offset
	LD	(HL),E
	INC	HL
	LD	(HL),D

	; Record line length in DOC_B_LINE_LENS
	LD	HL,(DOC_B_TOTAL_LINES)
	LD	BC,DOC_B_LINE_LENS
	ADD	HL,BC
	LD	A,(DOC_B_CUR_LINE_LEN)
	LD	(HL),A

	; Compute 16-bit djb2 hash for Doc B line
	; DE still contains start offset!
	LD	HL,DOC_B_STORAGE
	ADD	HL,DE			; HL = string pointer
	LD	BC,(DOC_B_CUR_LINE_LEN)
	CALL	CALC_DJB2_HASH		; Returns DE = hash

	; Store hash in DOC_B_HASHES
	LD	HL,(DOC_B_TOTAL_LINES)
	ADD	HL,HL
	LD	BC,DOC_B_HASHES
	ADD	HL,BC
	LD	(HL),E
	INC	HL
	LD	(HL),D

	; Advance total lines and reset line length
	LD	HL,(DOC_B_TOTAL_LINES)
	INC	HL
	LD	(DOC_B_TOTAL_LINES),HL
	LD	HL,0
	LD	(DOC_B_CUR_LINE_LEN),HL
	RET

; Modal Alert: File Not Found
SHOW_FILE_NOT_FOUND:
	CALL	HOST_HIDE_CURSOR
	LD	H,10
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_FNF_1
	CALL	HOST_PRINT
	LD	H,11
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_FNF_2
	CALL	HOST_PRINT
	LD	H,12
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_FNF_3
	CALL	HOST_PRINT
	CALL	HOST_GETKEY
	RET

STR_FNF_1:
	DB	"+------------------------------------------------+", '$'
STR_FNF_2:
	DB	"| Error: Comparison file not found on disk!      |", '$'
STR_FNF_3:
	DB	"+------------------------------------------------+", '$'

;------------------------------------------------------------------------------
; Compute 16-Bit djb2 Hash for Buffer
; Inputs: HL = buffer pointer, BC = length
; Output: DE = 16-bit hash
; Formula: hash = ((hash << 5) + hash) + char
;------------------------------------------------------------------------------
CALC_DJB2_HASH:
	LD	DE,5381			; djb2 initial hash
	LD	A,B
	OR	C
	RET	Z			; Empty buffer -> return 5381

DJB2_LOOP:
	LD	A,(HL)
	INC	HL

	; Calculate DE * 33: (DE << 5) + DE
	PUSH	HL
	PUSH	BC
	LD	H,D
	LD	L,E			; HL = hash
	SLA	E
	RL	D
	SLA	E
	RL	D
	SLA	E
	RL	D
	SLA	E
	RL	D
	SLA	E
	RL	D			; DE = hash * 32
	ADD	HL,DE			; HL = hash * 33
	LD	E,A
	LD	D,0
	ADD	HL,DE			; HL = (hash * 33) + char
	EX	DE,HL			; DE = new hash
	POP	BC
	POP	HL

	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,DJB2_LOOP
	RET

;------------------------------------------------------------------------------
; Compute Hashes for all Document A Lines
;------------------------------------------------------------------------------
HASH_DOC_A_LINES:
	LD	HL,0			; Line index = 0
HASH_DOC_A_LOOP:
	LD	(HASH_DOC_A_IDX),HL
	LD	DE,(DOC_A_TOTAL_LINES)
	OR	A
	SBC	HL,DE
	RET	NC			; All lines hashed

	; Checkout line into ACTIVE_LINE_BUF
	LD	HL,(HASH_DOC_A_IDX)
	CALL	HOST_CHECKOUT_LINE	; Returns BC = line length

	; Read pointer to ACTIVE_LINE_BUF from HOST_API + 4
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	POP	IX

	; Compute hash for Doc A line
	CALL	CALC_DJB2_HASH		; Returns DE = hash

	; Store in DOC_A_HASHES table
	LD	BC,(HASH_DOC_A_IDX)
	SLA	C
	RL	B
	LD	HL,DOC_A_HASHES
	ADD	HL,BC
	LD	(HL),E
	INC	HL
	LD	(HL),D

	LD	HL,(HASH_DOC_A_IDX)
	INC	HL
	JR	HASH_DOC_A_LOOP

;------------------------------------------------------------------------------
; Compute Diff Alignment Matrix between Document A and Document B
; Generates DIFF_ALIGN_TABLE with UNCHANGED (0), MODIFIED (1),
; DELETED (2), and INSERTED (3) entries.
;------------------------------------------------------------------------------
COMPUTE_DIFF_ALIGNMENT:
	LD	HL,0
	LD	(DIFF_TOTAL_ROWS),HL
	LD	(DIFF_HUNK_COUNT),HL
	LD	(DIFF_PTR_A),HL		; Index A = 0
	LD	(DIFF_PTR_B),HL		; Index B = 0

DIFF_ALIGN_LOOP:
	; Check if both A and B are exhausted
	LD	HL,(DIFF_PTR_A)
	LD	DE,(DOC_A_TOTAL_LINES)
	OR	A
	SBC	HL,DE
	JR	C,DOC_A_HAS_MORE

	; Doc A exhausted -> check Doc B
	LD	HL,(DIFF_PTR_B)
	LD	DE,(DOC_B_TOTAL_LINES)
	OR	A
	SBC	HL,DE
	RET	NC			; Both exhausted -> done!

	; Doc A exhausted, but Doc B has lines -> INSERT (Status 3)
	LD	HL,0FFFFH		; Doc A line = None
	LD	DE,(DIFF_PTR_B)
	LD	A,3			; STATUS = INSERTED
	CALL	APPEND_ALIGN_ENTRY
	LD	HL,(DIFF_PTR_B)
	INC	HL
	LD	(DIFF_PTR_B),HL
	JR	DIFF_ALIGN_LOOP

DOC_A_HAS_MORE:
	; Check if Doc B is exhausted
	LD	HL,(DIFF_PTR_B)
	LD	DE,(DOC_B_TOTAL_LINES)
	OR	A
	SBC	HL,DE
	JR	C,BOTH_HAVE_MORE

	; Doc B exhausted, but Doc A has remaining lines -> DELETIONS (Status 2)
	LD	HL,(DIFF_PTR_A)
	LD	DE,0FFFFH		; Doc B line = None
	LD	A,2			; STATUS = DELETED
	CALL	APPEND_ALIGN_ENTRY
	LD	HL,(DIFF_PTR_A)
	INC	HL
	LD	(DIFF_PTR_A),HL
	JR	DIFF_ALIGN_LOOP

BOTH_HAVE_MORE:
	; Compare Hash A[idxA] and Hash B[idxB]
	CALL	GET_HASH_A		; Returns HL = Hash A
	EX	DE,HL			; DE = Hash A
	CALL	GET_HASH_B		; Returns HL = Hash B
	OR	A
	SBC	HL,DE			; Compare HL - DE
	JR	NZ,DIFF_HASH_MISMATCH

	; Identical hashes -> UNCHANGED (Status 0)
	LD	HL,(DIFF_PTR_A)
	LD	DE,(DIFF_PTR_B)
	XOR	A			; STATUS = 0 (UNCHANGED)
	CALL	APPEND_ALIGN_ENTRY
	LD	HL,(DIFF_PTR_A)
	INC	HL
	LD	(DIFF_PTR_A),HL
	LD	HL,(DIFF_PTR_B)
	INC	HL
	LD	(DIFF_PTR_B),HL
	JP	DIFF_ALIGN_LOOP

DIFF_HASH_MISMATCH:
	; Difference detected! Advance hunk counter
	LD	HL,(DIFF_HUNK_COUNT)
	INC	HL
	LD	(DIFF_HUNK_COUNT),HL

	; Lookahead in B for Hash A (detection of insertions in B)
	CALL	LOOKAHEAD_IN_B		; Returns NZ if found, BC = offset
	JR	Z,CHECK_LOOKAHEAD_A

	; Found Hash A ahead in B -> emit INSERTIONS for preceding B lines
	LD	(LOOKAHEAD_CNT),BC
EMIT_INSERT_LOOP:
	LD	HL,0FFFFH
	LD	DE,(DIFF_PTR_B)
	LD	A,3			; STATUS = INSERTED
	CALL	APPEND_ALIGN_ENTRY
	LD	HL,(DIFF_PTR_B)
	INC	HL
	LD	(DIFF_PTR_B),HL
	LD	HL,(LOOKAHEAD_CNT)
	DEC	HL
	LD	(LOOKAHEAD_CNT),HL
	LD	A,H
	OR	L
	JR	NZ,EMIT_INSERT_LOOP
	JP	DIFF_ALIGN_LOOP

CHECK_LOOKAHEAD_A:
	; Lookahead in A for Hash B (detection of deletions from A)
	CALL	LOOKAHEAD_IN_A		; Returns NZ if found, BC = offset
	JR	Z,TREAT_AS_MODIFIED

	; Found Hash B ahead in A -> emit DELETIONS for preceding A lines
	LD	(LOOKAHEAD_CNT),BC
EMIT_DELETE_LOOP:
	LD	HL,(DIFF_PTR_A)
	LD	DE,0FFFFH
	LD	A,2			; STATUS = DELETED
	CALL	APPEND_ALIGN_ENTRY
	LD	HL,(DIFF_PTR_A)
	INC	HL
	LD	(DIFF_PTR_A),HL
	LD	HL,(LOOKAHEAD_CNT)
	DEC	HL
	LD	(LOOKAHEAD_CNT),HL
	LD	A,H
	OR	L
	JR	NZ,EMIT_DELETE_LOOP
	JP	DIFF_ALIGN_LOOP

TREAT_AS_MODIFIED:
	; Both modified at this position -> MODIFIED (Status 1)
	LD	HL,(DIFF_PTR_A)
	LD	DE,(DIFF_PTR_B)
	LD	A,1			; STATUS = MODIFIED
	CALL	APPEND_ALIGN_ENTRY
	LD	HL,(DIFF_PTR_A)
	INC	HL
	LD	(DIFF_PTR_A),HL
	LD	HL,(DIFF_PTR_B)
	INC	HL
	LD	(DIFF_PTR_B),HL
	JP	DIFF_ALIGN_LOOP

; Helper: Append alignment entry (HL = Line A, DE = Line B, A = Status)
APPEND_ALIGN_ENTRY:
	PUSH	HL
	PUSH	DE
	PUSH	AF
	LD	HL,(DIFF_TOTAL_ROWS)
	LD	BC,MAX_DIFF_ROWS
	OR	A
	SBC	HL,BC
	JR	NC,ALIGN_FULL		; Alignment table limit reached

	; Calculate entry destination address: DIFF_ALIGN_TABLE + index * 5
	LD	HL,(DIFF_TOTAL_ROWS)
	LD	E,L
	LD	D,H			; DE = index
	ADD	HL,HL			; * 2
	ADD	HL,HL			; * 4
	ADD	HL,DE			; * 5
	LD	DE,DIFF_ALIGN_TABLE
	ADD	HL,DE			; HL = entry address

	; Store Line A (Word)
	EX	DE,HL
	POP	AF			; Restore Status in A
	POP	BC			; Restore Line B in BC
	POP	HL			; Restore Line A in HL
	LD	(DE),A			; Save status temporarily
	INC	DE
	LD	A,L
	LD	(DE),A
	INC	DE
	LD	A,H
	LD	(DE),A
	INC	DE
	LD	A,C
	LD	(DE),A
	INC	DE
	LD	A,B
	LD	(DE),A
	DEC	DE
	DEC	DE
	DEC	DE
	DEC	DE
	; Slot status is at (DE)
	; Increment DIFF_TOTAL_ROWS
	LD	HL,(DIFF_TOTAL_ROWS)
	INC	HL
	LD	(DIFF_TOTAL_ROWS),HL
	RET

ALIGN_FULL:
	POP	AF
	POP	DE
	POP	HL
	RET

; Helper: Get Hash A for DIFF_PTR_A
GET_HASH_A:
	LD	BC,(DIFF_PTR_A)
	SLA	C
	RL	B
	LD	HL,DOC_A_HASHES
	ADD	HL,BC
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	EX	DE,HL
	RET

; Helper: Get Hash B for DIFF_PTR_B
GET_HASH_B:
	LD	BC,(DIFF_PTR_B)
	SLA	C
	RL	B
	LD	HL,DOC_B_HASHES
	ADD	HL,BC
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	EX	DE,HL
	RET

; Lookahead up to 8 lines in B for Hash A
LOOKAHEAD_IN_B:
	CALL	GET_HASH_A
	LD	(TARGET_HASH),HL
	LD	BC,1			; Offset = 1
LKB_LOOP:
	PUSH	BC
	LD	HL,(DIFF_PTR_B)
	ADD	HL,BC
	LD	DE,(DOC_B_TOTAL_LINES)
	OR	A
	SBC	HL,DE
	JR	NC,LKB_NOT_FOUND

	; Read hash at (DIFF_PTR_B + BC)
	LD	HL,(DIFF_PTR_B)
	POP	BC
	PUSH	BC
	ADD	HL,BC
	SLA	L
	RL	H
	LD	DE,DOC_B_HASHES
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	HL,(TARGET_HASH)
	OR	A
	SBC	HL,DE
	JR	Z,LKB_FOUND

	POP	BC
	INC	BC
	LD	A,C
	CP	8			; Window limit = 8
	JR	C,LKB_LOOP
	XOR	A			; Z flag = not found
	RET

LKB_FOUND:
	POP	BC			; BC = match offset
	OR	1			; NZ flag = found
	RET

LKB_NOT_FOUND:
	POP	BC
	XOR	A
	RET

; Lookahead up to 8 lines in A for Hash B
LOOKAHEAD_IN_A:
	CALL	GET_HASH_B
	LD	(TARGET_HASH),HL
	LD	BC,1
LKA_LOOP:
	PUSH	BC
	LD	HL,(DIFF_PTR_A)
	ADD	HL,BC
	LD	DE,(DOC_A_TOTAL_LINES)
	OR	A
	SBC	HL,DE
	JR	NC,LKA_NOT_FOUND

	LD	HL,(DIFF_PTR_A)
	POP	BC
	PUSH	BC
	ADD	HL,BC
	SLA	L
	RL	H
	LD	DE,DOC_A_HASHES
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	HL,(TARGET_HASH)
	OR	A
	SBC	HL,DE
	JR	Z,LKA_FOUND

	POP	BC
	INC	BC
	LD	A,C
	CP	8
	JR	C,LKA_LOOP
	XOR	A
	RET

LKA_FOUND:
	POP	BC
	OR	1
	RET

LKA_NOT_FOUND:
	POP	BC
	XOR	A
	RET

;------------------------------------------------------------------------------
; Split-Screen Diff Viewport Main Interactive Loop
;------------------------------------------------------------------------------
RUN_DIFF_VIEWPORT_LOOP:
	LD	HL,0
	LD	(VIEW_TOP_ROW),HL
	LD	(CUR_ALIGN_ROW),HL

VIEWPORT_REDRAW:
	CALL	HOST_HIDE_CURSOR
	CALL	RENDER_DIFF_HEADER
	CALL	RENDER_DIFF_SEPARATOR
	CALL	RENDER_DIFF_DATA_ROWS
	CALL	RENDER_DIFF_FOOTER

VIEWPORT_KEY_LOOP:
	CALL	HOST_GETKEY		; Returns key in A

	; ESC (27): check for escape sequence or standalone exit
	CP	27
	JR	NZ,CHECK_Q_EXIT
	CALL	PARSE_VT100_ESC_SEQ
	JP	VIEWPORT_REDRAW

CHECK_Q_EXIT:
	CP	'q'
	RET	Z			; Exit diff mode
	CP	'Q'
	RET	Z

	; Up navigation: 'k' or Ctrl+E (5)
	CP	'k'
	JP	Z,DO_NAV_UP
	CP	5
	JP	Z,DO_NAV_UP

	; Down navigation: 'j' or Ctrl+X (24)
	CP	'j'
	JP	Z,DO_NAV_DOWN
	CP	24
	JP	Z,DO_NAV_DOWN

	; Page Up: Ctrl+B (2)
	CP	2
	JP	Z,DO_PAGE_UP

	; Page Down: Ctrl+F (6) or Ctrl+V (22)
	CP	6
	JP	Z,DO_PAGE_DOWN
	CP	22
	JP	Z,DO_PAGE_DOWN

	; Home / Top: Ctrl+T (20)
	CP	20
	JP	Z,DO_NAV_TOP

	; End / Bottom: Ctrl+G (7)
	CP	7
	JP	Z,DO_NAV_BOTTOM

	; Next Hunk: 'n' or 'N'
	CP	'n'
	JP	Z,DO_NEXT_HUNK
	CP	'N'
	JP	Z,DO_NEXT_HUNK

	; Previous Hunk: 'p' or 'P'
	CP	'p'
	JP	Z,DO_PREV_HUNK
	CP	'P'
	JP	Z,DO_PREV_HUNK

	; Merge Hunk to Doc A: 'c' or 'C' (Interactive Merge Choice 1B)
	CP	'c'
	JP	Z,DO_MERGE_HUNK
	CP	'C'
	JP	Z,DO_MERGE_HUNK

	JP	VIEWPORT_KEY_LOOP

DO_NAV_UP:
	LD	HL,(CUR_ALIGN_ROW)
	LD	A,H
	OR	L
	JP	Z,VIEWPORT_KEY_LOOP	; Already at row 0
	DEC	HL
	LD	(CUR_ALIGN_ROW),HL
	LD	DE,(VIEW_TOP_ROW)
	OR	A
	SBC	HL,DE
	JP	NC,VIEWPORT_REDRAW
	LD	HL,(CUR_ALIGN_ROW)
	LD	(VIEW_TOP_ROW),HL
	JP	VIEWPORT_REDRAW

DO_NAV_DOWN:
	LD	HL,(CUR_ALIGN_ROW)
	INC	HL
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JP	NC,VIEWPORT_KEY_LOOP	; Reached end of diff
	LD	HL,(CUR_ALIGN_ROW)
	INC	HL
	LD	(CUR_ALIGN_ROW),HL
	; Check if scrolled past bottom visible row
	LD	A,(HOST_ROWS)
	SUB	3			; Visible data rows
	LD	E,A
	LD	D,0
	LD	HL,(VIEW_TOP_ROW)
	ADD	HL,DE
	EX	DE,HL			; DE = VIEW_TOP_ROW + DATA_ROWS
	LD	HL,(CUR_ALIGN_ROW)
	OR	A
	SBC	HL,DE
	JP	C,VIEWPORT_REDRAW
	LD	HL,(VIEW_TOP_ROW)
	INC	HL
	LD	(VIEW_TOP_ROW),HL
	JP	VIEWPORT_REDRAW

DO_PAGE_UP:
	LD	A,(HOST_ROWS)
	SUB	3
	LD	E,A
	LD	D,0
	LD	HL,(VIEW_TOP_ROW)
	OR	A
	SBC	HL,DE
	JR	NC,PAGE_UP_SET
	LD	HL,0
PAGE_UP_SET:
	LD	(VIEW_TOP_ROW),HL
	LD	(CUR_ALIGN_ROW),HL
	JP	VIEWPORT_REDRAW

DO_PAGE_DOWN:
	LD	A,(HOST_ROWS)
	SUB	3
	LD	E,A
	LD	D,0
	LD	HL,(VIEW_TOP_ROW)
	ADD	HL,DE
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JR	C,PAGE_DOWN_SET
	LD	HL,(DIFF_TOTAL_ROWS)
	DEC	HL
PAGE_DOWN_SET:
	LD	(VIEW_TOP_ROW),HL
	LD	(CUR_ALIGN_ROW),HL
	JP	VIEWPORT_REDRAW

DO_NAV_TOP:
	LD	HL,0
	LD	(VIEW_TOP_ROW),HL
	LD	(CUR_ALIGN_ROW),HL
	JP	VIEWPORT_REDRAW

DO_NAV_BOTTOM:
	LD	HL,(DIFF_TOTAL_ROWS)
	LD	A,H
	OR	L
	JP	Z,VIEWPORT_KEY_LOOP
	DEC	HL
	LD	(CUR_ALIGN_ROW),HL
	LD	(VIEW_TOP_ROW),HL
	JP	VIEWPORT_REDRAW

DO_NEXT_HUNK:
	; Scan forward from CUR_ALIGN_ROW + 1 for STATUS != 0
	LD	HL,(CUR_ALIGN_ROW)
	INC	HL
NEXT_HUNK_LOOP:
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JP	NC,VIEWPORT_KEY_LOOP	; No further hunks
	ADD	HL,DE			; Restore index
	CALL	GET_ALIGN_STATUS	; Returns status in A
	OR	A
	JR	NZ,HUNK_TARGET_FOUND
	INC	HL
	JR	NEXT_HUNK_LOOP

DO_PREV_HUNK:
	; Scan backward from CUR_ALIGN_ROW - 1 for STATUS != 0
	LD	HL,(CUR_ALIGN_ROW)
	LD	A,H
	OR	L
	JP	Z,VIEWPORT_KEY_LOOP	; Already at row 0
	DEC	HL
PREV_HUNK_LOOP:
	CALL	GET_ALIGN_STATUS
	OR	A
	JR	NZ,HUNK_TARGET_FOUND
	LD	A,H
	OR	L
	JP	Z,VIEWPORT_KEY_LOOP	; No previous hunk
	DEC	HL
	JR	PREV_HUNK_LOOP

HUNK_TARGET_FOUND:
	LD	(CUR_ALIGN_ROW),HL
	LD	(VIEW_TOP_ROW),HL
	JP	VIEWPORT_REDRAW

; Interactive Merge (Choice 1B): Copy hunk/line from Doc B to Doc A
DO_MERGE_HUNK:
	; Get aligned entry at CUR_ALIGN_ROW
	LD	HL,(CUR_ALIGN_ROW)
	CALL	GET_ALIGN_ENTRY_PTR	; Returns HL = pointer to entry
	LD	A,(HL)			; Status
	OR	A
	JP	Z,VIEWPORT_KEY_LOOP	; Already identical

	; Read Doc A line number (+1) and Doc B line number (+3)
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line A
	INC	HL
	LD	C,(HL)
	INC	HL
	LD	B,(HL)			; BC = Line B

	; Check if Doc B has a valid line
	LD	A,B
	AND	C
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP	; No line in B to copy

	; Check if Doc A has a valid line
	LD	A,D
	AND	E
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP	; No line in A to overwrite

	; Checkout Line A to set ACTIVE_LINE_ROW and load ACTIVE_LINE_BUF
	PUSH	BC			; Save Line B
	EX	DE,HL			; HL = Line A
	PUSH	HL			; Save Line A
	CALL	HOST_CHECKOUT_LINE
	POP	HL			; HL = Line A
	POP	BC			; BC = Line B

	; Fetch Doc B line text pointer and length
	PUSH	HL			; Save Line A
	LD	H,B
	LD	L,C			; HL = Line B
	CALL	GET_DOC_B_LINE_PTR	; DE = line text, BC = len
	POP	HL			; HL = Line A

	; Copy Doc B line text to ACTIVE_LINE_BUF in Common RAM
	PUSH	HL			; Save Line A
	PUSH	BC			; Save length
	PUSH	DE			; Save Doc B text ptr
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	POP	DE			; DE = Doc B text ptr
	EX	DE,HL			; HL = source (B), DE = dest (A)
	POP	BC			; BC = length
	PUSH	BC			; Save length
	LD	A,B
	OR	C
	JR	Z,MERGE_COPY_DONE
	LDIR
MERGE_COPY_DONE:
	XOR	A
	LD	(DE),A			; Ensure null termination
	POP	BC			; BC = length
	PUSH	BC			; Save length

	; Update length in ACTIVE_LINE_LEN
	LD	L,(IX+OFF_ACTIVE_LINE_LEN)
	LD	H,(IX+OFF_ACTIVE_LINE_LEN+1)
	LD	(HL),C
	INC	HL
	LD	(HL),B
	POP	BC			; BC = length
	POP	HL			; HL = Line A
	LD	E,(IX+OFF_ACTIVE_LINE_BUF)
	LD	D,(IX+OFF_ACTIVE_LINE_BUF+1)	; DE = ACTIVE_LINE_BUF

	; Commit line to Document A via Host API (+21)
	CALL	HOST_COMMIT_LINE

	; Update alignment status to 0 (UNCHANGED)
	LD	HL,(CUR_ALIGN_ROW)
	CALL	GET_ALIGN_ENTRY_PTR
	LD	(HL),0			; Mark UNCHANGED

	; Mark document mutated
	LD	A,1
	LD	(DOC_MUTATED_FLAG),A
	JP	VIEWPORT_REDRAW

;------------------------------------------------------------------------------
; Parse VT100 Escape Sequences for Arrow and Function Keys
;------------------------------------------------------------------------------
PARSE_VT100_ESC_SEQ:
	CALL	HOST_GETKEY		; Read second byte
	CP	'['
	JR	Z,PARSE_CSI
	CP	'O'
	JR	Z,PARSE_SS3
	RET

PARSE_CSI:
	CALL	HOST_GETKEY
	CP	'A'			; Up Arrow
	JP	Z,DO_NAV_UP
	CP	'B'			; Down Arrow
	JP	Z,DO_NAV_DOWN
	CP	'5'			; Page Up prefix (5~)
	JR	Z,CONSUME_TILDE_PGUP
	CP	'6'			; Page Down prefix (6~)
	JR	Z,CONSUME_TILDE_PGDN
	CP	'1'			; Home prefix (1~)
	JR	Z,CONSUME_TILDE_HOME
	CP	'4'			; End prefix (4~)
	JR	Z,CONSUME_TILDE_END
	RET

CONSUME_TILDE_PGUP:
	CALL	HOST_GETKEY		; Consume '~'
	JP	DO_PAGE_UP

CONSUME_TILDE_PGDN:
	CALL	HOST_GETKEY
	JP	DO_PAGE_DOWN

CONSUME_TILDE_HOME:
	CALL	HOST_GETKEY
	JP	DO_NAV_TOP

CONSUME_TILDE_END:
	CALL	HOST_GETKEY
	JP	DO_NAV_BOTTOM

PARSE_SS3:
	CALL	HOST_GETKEY
	CP	'A'
	JP	Z,DO_NAV_UP
	CP	'B'
	JP	Z,DO_NAV_DOWN
	RET

;------------------------------------------------------------------------------
; Viewport Rendering Routines
;------------------------------------------------------------------------------
RENDER_DIFF_HEADER:
	LD	H,1
	LD	L,1
	CALL	HOST_LOCATE
	LD	DE,STR_INV_ON
	CALL	HOST_PRINT
	LD	DE,STR_HEADER_A
	CALL	HOST_PRINT
	LD	HL,(DOC_A_TOTAL_LINES)
	CALL	PRINT_NUM_HL
	LD	DE,STR_HEADER_MID
	CALL	HOST_PRINT
	LD	HL,(DOC_B_TOTAL_LINES)
	CALL	PRINT_NUM_HL
	LD	DE,STR_HEADER_END
	CALL	HOST_PRINT
	LD	DE,STR_INV_OFF
	CALL	HOST_PRINT
	RET

RENDER_DIFF_SEPARATOR:
	LD	H,2
	LD	L,1
	CALL	HOST_LOCATE
	; Draw horizontal line with separator '+' at column (PANE_WIDTH + 1)
	LD	A,(PANE_WIDTH)
	LD	B,A
SEP_L_LOOP:
	LD	A,'-'
	CALL	HOST_PUTC
	DJNZ	SEP_L_LOOP
	LD	A,'+'
	CALL	HOST_PUTC
	LD	A,(PANE_WIDTH)
	LD	B,A
SEP_R_LOOP:
	LD	A,'-'
	CALL	HOST_PUTC
	DJNZ	SEP_R_LOOP
	RET

RENDER_DIFF_DATA_ROWS:
	LD	A,(HOST_ROWS)
	SUB	3			; Visible data rows
	LD	B,A
	LD	C,0			; Screen row offset = 0

DATA_ROW_LOOP:
	PUSH	BC
	; Determine aligned row index: VIEW_TOP_ROW + C
	LD	L,C
	LD	H,0
	LD	DE,(VIEW_TOP_ROW)
	ADD	HL,DE
	LD	(CURRENT_RENDER_ROW),HL

	; Position cursor at screen row: C + 3, col 1
	LD	A,C
	ADD	A,3
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE

	; Check if row is beyond DIFF_TOTAL_ROWS
	LD	HL,(CURRENT_RENDER_ROW)
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JR	C,RENDER_ALIGNED_ROW

	; Beyond document -> emit '~' and clear line
	LD	A,'~'
	CALL	HOST_PUTC
	LD	DE,STR_CLR_EOL
	CALL	HOST_PRINT
	JR	FINISH_DATA_ROW

RENDER_ALIGNED_ROW:
	; Get aligned entry pointer
	LD	HL,(CURRENT_RENDER_ROW)
	CALL	GET_ALIGN_ENTRY_PTR
	LD	A,(HL)			; Status: 0=UNC, 1=MOD, 2=DEL, 3=INS
	LD	(CURRENT_ROW_STATUS),A

	; If modified or cursor is on this row, turn on highlight
	LD	HL,(CURRENT_RENDER_ROW)
	LD	DE,(CUR_ALIGN_ROW)
	OR	A
	SBC	HL,DE
	JR	Z,ENGAGE_ROW_HIGHLIGHT
	LD	A,(CURRENT_ROW_STATUS)
	OR	A
	JR	Z,NO_ROW_HIGHLIGHT

ENGAGE_ROW_HIGHLIGHT:
	LD	DE,STR_INV_ON
	CALL	HOST_PRINT

NO_ROW_HIGHLIGHT:
	; Render Left Pane (Document A)
	CALL	RENDER_LEFT_PANE

	; Column divider '|'
	LD	A,'|'
	CALL	HOST_PUTC

	; Render Right Pane (Document B)
	CALL	RENDER_RIGHT_PANE

	; Reset video attributes
	LD	DE,STR_INV_OFF
	CALL	HOST_PRINT

FINISH_DATA_ROW:
	POP	BC
	INC	C			; Advance screen row
	DJNZ	DATA_ROW_LOOP
	RET

; Render Left Pane (Document A line)
RENDER_LEFT_PANE:
	LD	HL,(CURRENT_RENDER_ROW)
	CALL	GET_ALIGN_ENTRY_PTR
	INC	HL			; Point to Line A word
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line A

	; Check if Line A is 0xFFFF (inserted in B)
	LD	A,D
	AND	E
	CP	0FFH
	JR	NZ,DRAW_DOC_A_TEXT

	; Inserted in B -> filler in A
	LD	DE,STR_INS_FILLER
	CALL	HOST_PRINT
	LD	A,(PANE_WIDTH)
	SUB	4
	LD	B,A
PAD_FILLER_A:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PAD_FILLER_A
	RET

DRAW_DOC_A_TEXT:
	; Checkout line from Doc A
	EX	DE,HL			; HL = Line A
	CALL	HOST_CHECKOUT_LINE	; Populates ACTIVE_LINE_BUF, BC = len

	; Print margin indicator
	LD	A,(CURRENT_ROW_STATUS)
	CP	1
	JR	Z,INDICATOR_MOD
	CP	2
	JR	Z,INDICATOR_DEL
	LD	A,' '
	JR	EMIT_INDICATOR
INDICATOR_MOD:
	LD	A,'*'
	JR	EMIT_INDICATOR
INDICATOR_DEL:
	LD	A,'-'
EMIT_INDICATOR:
	CALL	HOST_PUTC
	LD	A,' '
	CALL	HOST_PUTC

	; Print line characters up to (PANE_WIDTH - 2)
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	POP	IX
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	D,A			; D = remaining cols in pane

EMIT_TEXT_A_LOOP:
	LD	A,B
	OR	C
	JR	Z,PAD_TEXT_A_SPACES	; Line exhausted
	LD	A,D
	OR	A
	RET	Z			; Pane full
	LD	A,(HL)
	CALL	HOST_PUTC
	INC	HL
	DEC	BC
	DEC	D
	JR	EMIT_TEXT_A_LOOP

PAD_TEXT_A_SPACES:
	LD	A,D
	OR	A
	RET	Z
	LD	B,D
PAD_A_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PAD_A_LOOP
	RET

; Render Right Pane (Document B line)
RENDER_RIGHT_PANE:
	LD	HL,(CURRENT_RENDER_ROW)
	CALL	GET_ALIGN_ENTRY_PTR
	INC	HL
	INC	HL
	INC	HL			; Point to Line B word
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line B

	; Check if Line B is 0xFFFF (deleted from A)
	LD	A,D
	AND	E
	CP	0FFH
	JR	NZ,DRAW_DOC_B_TEXT

	; Deleted from A -> filler in B
	LD	DE,STR_DEL_FILLER
	CALL	HOST_PRINT
	LD	A,(PANE_WIDTH)
	SUB	4
	LD	B,A
PAD_FILLER_B:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PAD_FILLER_B
	RET

DRAW_DOC_B_TEXT:
	; Print margin indicator
	LD	A,(CURRENT_ROW_STATUS)
	CP	1
	JR	Z,INDICATOR_B_MOD
	CP	3
	JR	Z,INDICATOR_B_INS
	LD	A,' '
	JR	EMIT_B_INDICATOR
INDICATOR_B_MOD:
	LD	A,'*'
	JR	EMIT_B_INDICATOR
INDICATOR_B_INS:
	LD	A,'+'
EMIT_B_INDICATOR:
	CALL	HOST_PUTC
	LD	A,' '
	CALL	HOST_PUTC

	; Fetch Doc B line text pointer and length
	EX	DE,HL			; HL = Line B index
	CALL	GET_DOC_B_LINE_PTR	; Returns DE = pointer, BC = length
	EX	DE,HL			; HL = pointer
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	D,A

EMIT_TEXT_B_LOOP:
	LD	A,B
	OR	C
	JR	Z,PAD_TEXT_B_SPACES
	LD	A,D
	OR	A
	RET	Z
	LD	A,(HL)
	CALL	HOST_PUTC
	INC	HL
	DEC	BC
	DEC	D
	JR	EMIT_TEXT_B_LOOP

PAD_TEXT_B_SPACES:
	LD	A,D
	OR	A
	RET	Z
	LD	B,D
PAD_B_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PAD_B_LOOP
	RET

RENDER_DIFF_FOOTER:
	LD	A,(HOST_ROWS)
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE
	LD	DE,STR_INV_ON
	CALL	HOST_PRINT
	LD	DE,STR_FOOTER_MSG
	CALL	HOST_PRINT
	LD	DE,STR_INV_OFF
	CALL	HOST_PRINT
	RET

;------------------------------------------------------------------------------
; Action 1: About Screen (Tier 2 Centered Modal Dialog)
;------------------------------------------------------------------------------
DO_DIFF_ABOUT:
	; Verify and cache Host API pointer
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JR	Z,ABT_SIG_OK
	PUSH	IY
	POP	IX
ABT_SIG_OK:
	PUSH	IX
	POP	HL
	LD	(HOST_API_PTR),HL
	CALL	HOST_HIDE_CURSOR
	LD	H,8
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_ABOUT_1
	CALL	HOST_PRINT
	LD	H,9
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_ABOUT_2
	CALL	HOST_PRINT
	LD	H,10
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_ABOUT_3
	CALL	HOST_PRINT
	LD	H,11
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_ABOUT_4
	CALL	HOST_PRINT
	LD	H,12
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_ABOUT_5
	CALL	HOST_PRINT
	LD	H,13
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_ABOUT_6
	CALL	HOST_PRINT
	CALL	HOST_GETKEY		; Wait for key to dismiss
	CALL	HOST_REDRAW_BASE
	XOR	A			; A = 0 (Clean)
	AND	A			; CY = 0
	RET

STR_ABOUT_1:
	DB	"+------------------------------------------------+", '$'
STR_ABOUT_2:
	DB	"|             ABOUT DIFF & MERGE PLUGIN          |", '$'
STR_ABOUT_3:
	DB	"+------------------------------------------------+", '$'
STR_ABOUT_4:
	DB	"| SE.COM Visual Diff & Interactive Merge v1.2.3  |", '$'
STR_ABOUT_5:
	DB	"| Press [C] in diff mode to copy hunk to Doc A.  |", '$'
STR_ABOUT_6:
	DB	"+------------------------------------------------+", '$'

;------------------------------------------------------------------------------
; Helper Functions: Buffer Lookups and Formatting
;------------------------------------------------------------------------------
GET_ALIGN_ENTRY_PTR:
	; Input: HL = aligned row index
	; Output: HL = pointer to 5-byte entry in DIFF_ALIGN_TABLE
	LD	E,L
	LD	D,H
	ADD	HL,HL			; * 2
	ADD	HL,HL			; * 4
	ADD	HL,DE			; * 5
	LD	DE,DIFF_ALIGN_TABLE
	ADD	HL,DE
	RET

GET_ALIGN_STATUS:
	; Input: HL = aligned row index
	; Output: A = status byte
	CALL	GET_ALIGN_ENTRY_PTR
	LD	A,(HL)
	RET

GET_DOC_B_LINE_PTR:
	; Input: HL = Doc B line index
	; Output: DE = pointer to line text, BC = line length
	PUSH	HL
	LD	B,H
	LD	C,L
	LD	HL,DOC_B_LINE_LENS
	ADD	HL,BC
	LD	C,(HL)
	LD	B,0			; BC = length
	POP	HL
	SLA	L
	RL	H
	LD	DE,DOC_B_LINE_OFFS
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = offset in storage
	LD	HL,DOC_B_STORAGE
	ADD	HL,DE
	EX	DE,HL			; DE = pointer to line
	RET

PRINT_NUM_HL:
	; Print decimal number in HL
	LD	BC,-10000
	CALL	PRINT_DIGIT
	LD	BC,-1000
	CALL	PRINT_DIGIT
	LD	BC,-100
	CALL	PRINT_DIGIT
	LD	C,-10
	CALL	PRINT_DIGIT
	LD	A,L
	ADD	A,'0'
	CALL	HOST_PUTC
	RET

PRINT_DIGIT:
	LD	A,'0'-1
DIGIT_LOOP:
	INC	A
	ADD	HL,BC
	JR	C,DIGIT_LOOP
	SBC	HL,BC
	CALL	HOST_PUTC
	RET

;------------------------------------------------------------------------------
; Host API Jump Vector Call Wrappers
;------------------------------------------------------------------------------
HOST_PUTC:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_PUTC
	ADD	HL,BC
	CALL	CALL_HL_VECTOR
	POP	DE
	POP	BC
	POP	HL
	RET

HOST_PRINT:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_PRINT_STR
	ADD	HL,BC
	CALL	CALL_HL_VECTOR
	POP	DE
	POP	BC
	POP	HL
	RET

HOST_GETKEY:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_GET_KEY
	ADD	HL,BC
	CALL	CALL_HL_VECTOR
	POP	DE
	POP	BC
	POP	HL
	RET

HOST_LOCATE:
	PUSH	BC
	PUSH	DE
	LD	DE,(HOST_API_PTR)
	PUSH	HL
	EX	DE,HL
	LD	DE,OFF_LOCATE_RC
	ADD	HL,DE
	EX	DE,HL			; DE = locate vector entry
	POP	HL			; HL = H:Row, L:Col
	CALL	CALL_DE_VECTOR
	POP	DE
	POP	BC
	RET

HOST_HIDE_CURSOR:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_HIDE_CURSOR
	ADD	HL,BC
	CALL	CALL_HL_VECTOR
	POP	DE
	POP	BC
	POP	HL
	RET

HOST_SHOW_CURSOR:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_SHOW_CURSOR
	ADD	HL,BC
	CALL	CALL_HL_VECTOR
	POP	DE
	POP	BC
	POP	HL
	RET

HOST_REDRAW_BASE:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_REDRAW_BASE
	ADD	HL,BC
	LD	A,0			; Context 0 = Editor
	CALL	CALL_HL_VECTOR
	POP	DE
	POP	BC
	POP	HL
	RET

HOST_CHECKOUT_LINE:
	PUSH	DE
	LD	DE,(HOST_API_PTR)
	PUSH	HL
	EX	DE,HL
	LD	DE,OFF_CHECKOUT_LINE
	ADD	HL,DE
	EX	DE,HL			; DE = vector entry
	POP	HL			; HL = line row
	CALL	CALL_DE_VECTOR		; Returns BC = length
	POP	DE
	RET

HOST_COMMIT_LINE:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	DE
	LD	DE,OFF_COMMIT_LINE
	ADD	IX,DE
	POP	DE
	CALL	CALL_IX_VECTOR
	POP	IX
	RET

HOST_BDOS:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	DE
	LD	DE,OFF_BDOS
	ADD	IX,DE
	POP	DE
	CALL	CALL_IX_VECTOR
	POP	IX
	RET

CALL_HL_VECTOR:
	JP	(HL)

CALL_DE_VECTOR:
	PUSH	DE
	RET

CALL_IY_VECTOR:
	JP	(IY)

CALL_IX_VECTOR:
	JP	(IX)

;------------------------------------------------------------------------------
; Constant String Literals
;------------------------------------------------------------------------------
STR_INV_ON:		DB	1BH, "[7m", '$'
STR_INV_OFF:		DB	1BH, "[0m", '$'
STR_CLR_EOL:		DB	1BH, "[K", '$'
STR_HEADER_A:		DB	" [DIFF] Doc A: (Active, ", '$'
STR_HEADER_MID:		DB	"L) | Doc B: (Comparison, ", '$'
STR_HEADER_END:		DB	"L) ", '$'
STR_INS_FILLER:		DB	"+ ---", '$'
STR_DEL_FILLER:		DB	"- ---", '$'
STR_FOOTER_MSG:
	DB " [^N] Next  [^P] Prev  [C] Copy to A  [Tab] Pane  [Q] Exit ", '$'

;------------------------------------------------------------------------------
; Static Buffer & Variable Allocations
;------------------------------------------------------------------------------
HOST_API_PTR:		DW	0
HOST_COLS:		DB	80
HOST_ROWS:		DB	24
PANE_WIDTH:		DB	39
PROMPT_START_ROW:	DB	9
DOC_A_TOTAL_LINES:	DW	0
DOC_B_TOTAL_LINES:	DW	0
DOC_B_FN_LEN:		DB	0
DOC_B_FILENAME:		DS	16, 0
DOC_B_STORAGE_USED:	DW	0
DOC_B_CUR_LINE_LEN:	DW	0
HASH_DOC_A_IDX:		DW	0
DIFF_TOTAL_ROWS:	DW	0
DIFF_HUNK_COUNT:	DW	0
DIFF_PTR_A:		DW	0
DIFF_PTR_B:		DW	0
LOOKAHEAD_CNT:		DW	0
TARGET_HASH:		DW	0
VIEW_TOP_ROW:		DW	0
CUR_ALIGN_ROW:		DW	0
CURRENT_RENDER_ROW:	DW	0
CURRENT_ROW_STATUS:	DB	0
DOC_MUTATED_FLAG:	DB	0

; Upper Common RAM BDOS Pointers
COMMON_FCB_PTR:		DW	0
COMMON_DMA_PTR:		DW	0

; Limits
MAX_DIFF_LINES		EQU	256	; Up to 256 lines per document
MAX_DIFF_ROWS		EQU	512	; Up to 512 aligned display rows
MAX_DOC_B_STORAGE	EQU	7168	; 7 KB storage for Document B lines

; Tables
DOC_A_HASHES:		DS	MAX_DIFF_LINES * 2, 0
DOC_B_HASHES:		DS	MAX_DIFF_LINES * 2, 0
DOC_B_LINE_OFFS:	DS	MAX_DIFF_LINES * 2, 0
DOC_B_LINE_LENS:	DS	MAX_DIFF_LINES, 0
DIFF_ALIGN_TABLE:	DS	MAX_DIFF_ROWS * 5, 0
DOC_B_STORAGE:		DS	MAX_DOC_B_STORAGE, 0
