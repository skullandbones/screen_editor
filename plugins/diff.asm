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
OFF_CHECK_KEY		EQU	46
OFF_CLEAR_DOC		EQU	49
OFF_LOCATE_RC		EQU	52
OFF_REDRAW_BASE		EQU	61
OFF_HIDE_CURSOR		EQU	76
OFF_SHOW_CURSOR		EQU	79
OFF_WORK_FCB		EQU	89
OFF_BDOS		EQU	91
OFF_FAR_BDOS_DMA	EQU	94
OFF_FAR_BDOS_FCB	EQU	96
OFF_COMPARE_UI		EQU	110
OFF_SAVE_FILE		EQU	113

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
	LD	A,(HOST_COLS)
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

	; Calculate DOC_A_DIFF_LINES = MIN(DOC_A_TOTAL_LINES, MAX_DIFF_LINES)
	LD	DE,(DOC_A_TOTAL_LINES)
	LD	HL,MAX_DIFF_LINES
	OR	A
	SBC	HL,DE
	JR	NC,DOC_A_BELOW_MAX
	LD	DE,MAX_DIFF_LINES
DOC_A_BELOW_MAX:
	LD	(DOC_A_DIFF_LINES),DE

	; Prompt for comparison filename (Document B) via Tier 2 modal
	CALL	PROMPT_DOC_B_FILENAME
	JP	C,FINISH_NO_CHANGES	; User pressed ESC -> abort cleanly

	; Read and ingest Document B from CP/M disk
	CALL	INGEST_DOC_B_FILE
	JP	C,FINISH_NO_CHANGES	; File not found / read error -> abort

	; Format Document A filename into DOC_A_NAME_BUF
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_WORK_FCB)
	LD	H,(IX+OFF_WORK_FCB+1)
	LD	DE,DOC_A_NAME_BUF
	CALL	FORMAT_FCB_FILENAME

	; Format Document B filename into DOC_B_NAME_BUF
	LD	HL,(COMMON_FCB_PTR)
	LD	DE,DOC_B_NAME_BUF
	CALL	FORMAT_FCB_FILENAME

	; Save 12-byte drive+filename FCB header for Document B direct save
	LD	HL,(COMMON_FCB_PTR)
	LD	DE,DOC_B_FCB_COPY
	LD	BC,12
	LDIR
	XOR	A
	LD	(DOC_B_MUTATED_FLAG),A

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
	LD	DE,STR_EMPTY_ALERT_2
	CALL	SHOW_3LINE_BOX
	CALL	HOST_GETKEY
	RET

STR_EMPTY_ALERT_2:
	DB	"| Active document is empty! Compare requires text. |", '$'

;------------------------------------------------------------------------------
; Prompt Document B Filename via Open File Screen (Compare Mode)
; Output: CY = 0 on accept, CY = 1 on cancel (ESC)
;------------------------------------------------------------------------------
PROMPT_DOC_B_FILENAME:
	; Fetch Common RAM DMA and FCB pointers from Host API
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_FAR_BDOS_DMA)
	LD	H,(IX+OFF_FAR_BDOS_DMA+1)
	LD	(COMMON_DMA_PTR),HL

	LD	L,(IX+OFF_FAR_BDOS_FCB)
	LD	H,(IX+OFF_FAR_BDOS_FCB+1)
	LD	(COMMON_FCB_PTR),HL

	; Clear FAR_BDOS_DMA so compare UI uses standard open file default
	; prefix (e.g. J0:)
	LD	HL,(COMMON_DMA_PTR)
	LD	(HL),0

	; Invoke Host API +110 (TRAMP_COMPARE_PLUGIN_UI)
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	DE,OFF_COMPARE_UI
	ADD	IX,DE
	CALL	CALL_IX_VECTOR
	POP	IX
	RET

;------------------------------------------------------------------------------
; Ingest Document B from CP/M Disk into Far RAM Storage
; Output: CY = 0 on success, CY = 1 on error
;------------------------------------------------------------------------------
INGEST_DOC_B_FILE:
	; Zero out record counter (cr = byte 32) of FCB
	LD	HL,(COMMON_FCB_PTR)
	LD	DE,32
	ADD	HL,DE
	LD	(HL),0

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
	XOR	A
	LD	(DOC_B_TRUNCATED),A
	LD	HL,0
	LD	(DOC_B_TOTAL_LINES),HL
	LD	(DOC_B_STORAGE_USED),HL
	LD	(DOC_B_CUR_LINE_LEN),HL

READ_SECTOR_LOOP:
	; Stop reading sectors if truncated or Document B reached MAX_DIFF_LINES
	LD	A,(DOC_B_TRUNCATED)
	OR	A
	JR	NZ,READ_DOC_B_EOF
	LD	HL,(DOC_B_TOTAL_LINES)
	LD	BC,MAX_DIFF_LINES
	OR	A
	SBC	HL,BC
	JR	C,READ_NEXT_SECTOR
	LD	A,1
	LD	(DOC_B_TRUNCATED),A
	JR	READ_DOC_B_EOF

READ_NEXT_SECTOR:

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

	; Check EOF: Ctrl+Z (1AH) or NUL (00H)
	OR	A
	JR	Z,READ_DOC_B_EOF
	CP	1AH
	JR	Z,READ_DOC_B_EOF

	; Check newline: CR (13) or LF (10)
	CP	13
	JR	Z,PROCESS_CR
	CP	10
	JR	Z,PROCESS_LF

	; Regular character -> append to DOC_B_STORAGE (reserve 1B for NUL)
	PUSH	HL
	PUSH	BC
	LD	HL,(DOC_B_STORAGE_USED)
	LD	BC,MAX_DOC_B_STORAGE - 1
	OR	A
	SBC	HL,BC
	JR	C,STORAGE_OK		; Space available
	LD	A,1
	LD	(DOC_B_TRUNCATED),A
	JR	STORAGE_FULL		; Storage ceiling reached

STORAGE_OK:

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

PROCESS_CR:
	; CR finalizes the line
	PUSH	HL
	PUSH	BC
	CALL	FINALIZE_DOC_B_LINE
	POP	BC
	POP	HL
	DJNZ	PROCESS_BYTE_LOOP
	JR	READ_SECTOR_LOOP

PROCESS_LF:
	; Ignore LF immediately following CR or if line empty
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

	; Guard against overflowing DOC_B_STORAGE on NUL write
	LD	HL,(DOC_B_STORAGE_USED)
	LD	BC,MAX_DOC_B_STORAGE
	OR	A
	SBC	HL,BC
	JR	C,FDBL_SPACE_OK
	LD	A,1
	LD	(DOC_B_TRUNCATED),A
	LD	HL,0
	LD	(DOC_B_CUR_LINE_LEN),HL
	RET
FDBL_SPACE_OK:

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
	PUSH	DE			; Preserve start offset
	LD	HL,(DOC_B_TOTAL_LINES)
	LD	BC,DOC_B_LINE_LENS
	ADD	HL,BC
	LD	A,(DOC_B_CUR_LINE_LEN)
	LD	(HL),A
	POP	DE			; Restore start offset

	; Compute 16-bit djb2 hash for Doc B line
	; DE contains start offset!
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
	LD	DE,STR_FNF_2
	CALL	SHOW_3LINE_BOX
	CALL	HOST_GETKEY
	RET

SHOW_3LINE_BOX:
	; DE = message line text
	PUSH	DE
	LD	H,10
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_BOX_BORDER
	CALL	HOST_PRINT
	LD	H,11
	LD	L,16
	CALL	HOST_LOCATE
	POP	DE
	CALL	HOST_PRINT
	LD	H,12
	LD	L,16
	CALL	HOST_LOCATE
	LD	DE,STR_BOX_BORDER
	CALL	HOST_PRINT
	RET

STR_BOX_BORDER:
	DB	"+------------------------------------------------+", '$'
STR_FNF_2:
	DB	"| Error: Comparison file not found on disk!      |", '$'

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
	LD	DE,(DOC_A_DIFF_LINES)
	OR	A
	SBC	HL,DE
	RET	NC			; All diffable lines hashed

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
	; Check if alignment table is full
	LD	HL,(DIFF_TOTAL_ROWS)
	LD	DE,MAX_DIFF_ROWS
	OR	A
	SBC	HL,DE
	RET	NC			; Alignment table full

	; Check if both A and B are exhausted
	LD	HL,(DIFF_PTR_A)
	LD	DE,(DOC_A_DIFF_LINES)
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
	LD	A,(HL)
	INC	HL
	LD	H,(HL)
	LD	L,A
	RET

; Helper: Get Hash B for DIFF_PTR_B
GET_HASH_B:
	LD	BC,(DIFF_PTR_B)
	SLA	C
	RL	B
	LD	HL,DOC_B_HASHES
	ADD	HL,BC
	LD	A,(HL)
	INC	HL
	LD	H,(HL)
	LD	L,A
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
	LD	DE,(DOC_A_DIFF_LINES)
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
	LD	(VIEW_LEFT_COL),HL
	XOR	A
	LD	(ACTIVE_PANE),A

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
	CALL	WAIT_AND_GET_KEY	; Check if sequence follows
	JP	C,DO_ESC_EXIT		; Standalone ESC -> prompt if dirty
	JP	PARSE_VT100_ESC_BYTE	; Second byte already in A

CHECK_Q_EXIT:
	CP	'q'
	JP	Z,DO_Q_EXIT
	CP	'Q'
	JP	Z,DO_Q_EXIT
	CP	3			; Ctrl+C (3)
	JP	Z,DO_Q_EXIT

	; Up navigation: 'k', 'K', Ctrl+E (5)
	CP	'k'
	JP	Z,DO_NAV_UP
	CP	'K'
	JP	Z,DO_NAV_UP
	CP	5
	JP	Z,DO_NAV_UP

	; Down navigation: 'j', 'J', Ctrl+X (24)
	CP	'j'
	JP	Z,DO_NAV_DOWN
	CP	'J'
	JP	Z,DO_NAV_DOWN
	CP	24
	JP	Z,DO_NAV_DOWN

	; Enter / Return (13, 10): Trigger copy / delete action
	CP	13
	JP	Z,DO_MERGE_HUNK
	CP	10
	JP	Z,DO_MERGE_HUNK

	; Page Up: Ctrl+B (2)
	CP	2
	JP	Z,DO_PAGE_UP

	; Page Down: Ctrl+F (6), Ctrl+V (22), Space (32)
	CP	6
	JP	Z,DO_PAGE_DOWN
	CP	22
	JP	Z,DO_PAGE_DOWN
	CP	' '
	JP	Z,DO_PAGE_DOWN

	; Home / Top: Ctrl+T (20), '<', 'g'
	CP	20
	JP	Z,DO_NAV_TOP
	CP	'<'
	JP	Z,DO_NAV_TOP
	CP	'g'
	JP	Z,DO_NAV_TOP

	; End / Bottom: Ctrl+G (7), '>', 'G'
	CP	7
	JP	Z,DO_NAV_BOTTOM
	CP	'>'
	JP	Z,DO_NAV_BOTTOM
	CP	'G'
	JP	Z,DO_NAV_BOTTOM

	; Next Hunk: 'n', 'N', Ctrl+N (14)
	CP	'n'
	JP	Z,DO_NEXT_HUNK
	CP	'N'
	JP	Z,DO_NEXT_HUNK
	CP	14
	JP	Z,DO_NEXT_HUNK

	; Previous Hunk: 'p', 'P', Ctrl+P (16)
	CP	'p'
	JP	Z,DO_PREV_HUNK
	CP	'P'
	JP	Z,DO_PREV_HUNK
	CP	16
	JP	Z,DO_PREV_HUNK

	; Merge Hunk to Doc A: 'c', 'C', 'm', 'M'
	CP	'c'
	JP	Z,DO_MERGE_HUNK
	CP	'C'
	JP	Z,DO_MERGE_HUNK
	CP	'm'
	JP	Z,DO_MERGE_HUNK
	CP	'M'
	JP	Z,DO_MERGE_HUNK

	; Toggle Active Pane: Tab (9)
	CP	9
	JP	Z,DO_TOGGLE_PANE

	; Diff Keys Help Screen: Ctrl+K (11)
	CP	11
	JP	Z,DO_DIFF_HELP

	; Save Document A: 's', 'S'
	CP	's'
	JP	Z,DO_SAVE_DOC_A
	CP	'S'
	JP	Z,DO_SAVE_DOC_A

	; Left Pane: 'h', 'H', Ctrl+S (19)
	CP	'h'
	JP	Z,DO_PANE_LEFT
	CP	'H'
	JP	Z,DO_PANE_LEFT
	CP	19
	JP	Z,DO_PANE_LEFT

	; Right Pane: 'l', 'L', Ctrl+D (4)
	CP	'l'
	JP	Z,DO_PANE_RIGHT
	CP	'L'
	JP	Z,DO_PANE_RIGHT
	CP	4
	JP	Z,DO_PANE_RIGHT

	JP	VIEWPORT_KEY_LOOP

DO_Q_EXIT:
	; Guard unsaved Doc B modifications (not retained in host editor)
	LD	A,(DOC_B_MUTATED_FLAG)
	OR	A
	RET	Z			; Doc B clean -> exit to editor
	; Fall through to DO_ESC_EXIT -> Unsaved Modifications modal

DO_ESC_EXIT:
	CALL	CHECK_UNSAVED_BEFORE_ACTION
	JP	C,VIEWPORT_REDRAW
	RET

DO_TOGGLE_PANE:
	CALL	CHECK_UNSAVED_BEFORE_ACTION
	JP	C,VIEWPORT_REDRAW
	LD	A,(ACTIVE_PANE)
	XOR	1
	LD	(ACTIVE_PANE),A
	JP	MF_CLAMP_CUR

DO_PANE_RIGHT:
	LD	A,(ACTIVE_PANE)
	OR	A
	JP	NZ,VIEWPORT_KEY_LOOP
	CALL	CHECK_UNSAVED_BEFORE_ACTION
	JP	C,VIEWPORT_REDRAW
	LD	A,1
	LD	(ACTIVE_PANE),A
	JP	MF_CLAMP_CUR

DO_PANE_LEFT:
	LD	A,(ACTIVE_PANE)
	OR	A
	JP	Z,VIEWPORT_KEY_LOOP
	CALL	CHECK_UNSAVED_BEFORE_ACTION
	JP	C,VIEWPORT_REDRAW
	XOR	A
	LD	(ACTIVE_PANE),A
	JP	MF_CLAMP_CUR

DO_SCROLL_LEFT:
	LD	HL,(VIEW_LEFT_COL)
	LD	A,H
	OR	L
	JP	Z,VIEWPORT_KEY_LOOP
	DEC	HL
	LD	(VIEW_LEFT_COL),HL
	JP	VIEWPORT_REDRAW

DO_SCROLL_RIGHT:
	LD	HL,(VIEW_LEFT_COL)
	LD	DE,255
	OR	A
	SBC	HL,DE
	JP	NC,VIEWPORT_KEY_LOOP
	LD	HL,(VIEW_LEFT_COL)
	INC	HL
	LD	(VIEW_LEFT_COL),HL
	JP	VIEWPORT_REDRAW

DO_SCROLL_HOME:
	LD	HL,(VIEW_LEFT_COL)
	LD	A,H
	OR	L
	JP	Z,VIEWPORT_KEY_LOOP
	LD	HL,0
	LD	(VIEW_LEFT_COL),HL
	JP	VIEWPORT_REDRAW

DO_SCROLL_END:
	; Move active line so its last column is visible
	LD	HL,(CUR_ALIGN_ROW)
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JP	NC,DO_SCROLL_HOME
	LD	HL,(CUR_ALIGN_ROW)
	CALL	GET_ALIGN_ENTRY_PTR
	INC	HL			; Skip status
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,DSE_DOC_B
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line A
	LD	A,D
	AND	E
	CP	0FFH
	JP	Z,DO_SCROLL_HOME
	EX	DE,HL
	CALL	HOST_CHECKOUT_LINE	; BC = len A
	JR	DSE_CALC_COL
DSE_DOC_B:
	INC	HL
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line B
	LD	A,D
	AND	E
	CP	0FFH
	JP	Z,DO_SCROLL_HOME
	EX	DE,HL
	CALL	GET_DOC_B_LINE_PTR	; BC = len B
DSE_CALC_COL:
	LD	A,(PANE_WIDTH)
	SUB	2			; Visible text columns W
	LD	E,A
	LD	D,0
	LD	H,B
	LD	L,C			; HL = active line length
	OR	A
	SBC	HL,DE			; HL = len - W
	JR	NC,DSE_SET_COL
	LD	HL,0
DSE_SET_COL:
	LD	(VIEW_LEFT_COL),HL
	JP	VIEWPORT_REDRAW

DO_SAVE_DOC_A:
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,DO_SAVE_DOC_B

	; Save Document A if mutated
	LD	A,(DOC_MUTATED_FLAG)
	OR	A
	JP	Z,VIEWPORT_KEY_LOOP

	CALL	HOST_SAVE_FILE
	JR	C,SAVE_DOC_A_FAIL

	; Save succeeded: clear mutated flag
	XOR	A
	LD	(DOC_MUTATED_FLAG),A
	JP	VIEWPORT_REDRAW

DO_SAVE_DOC_B:
	; Save Document B if mutated and not truncated
	LD	A,(DOC_B_MUTATED_FLAG)
	OR	A
	JP	Z,VIEWPORT_KEY_LOOP
	LD	A,(DOC_B_TRUNCATED)
	OR	A
	JP	NZ,VIEWPORT_KEY_LOOP

	CALL	SAVE_DOC_B_FILE
	JR	C,SAVE_DOC_A_FAIL

	XOR	A
	LD	(DOC_B_MUTATED_FLAG),A

SAVE_DOC_A_FAIL:
	JP	VIEWPORT_REDRAW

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
	PUSH	HL
	OR	A
	SBC	HL,DE
	POP	HL
	JP	NC,VIEWPORT_KEY_LOOP	; Reached end of diff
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
	PUSH	HL
	OR	A
	SBC	HL,DE
	POP	HL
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

; Interactive Merge: Copy/Delete hunk/line between Doc B and Doc A
DO_MERGE_HUNK:
	; Get aligned entry at CUR_ALIGN_ROW
	LD	HL,(CUR_ALIGN_ROW)
	CALL	GET_ALIGN_ENTRY_PTR	; Returns HL = pointer to entry
	LD	A,(HL)			; Status
	LD	(CURRENT_ROW_STATUS),A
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

	; Check active pane: 0 = edit Doc A, 1 = edit Doc B
	LD	A,(ACTIVE_PANE)
	OR	A
	JP	NZ,DO_MERGE_TO_DOC_B

	; Dispatch by Status:
	; Status 1: MODIFIED (overwrite Line A with Line B)
	; Status 2: DELETED (Doc A has line, Doc B is '~' -> delete Line A)
	; Status 3: INSERTED (Doc A has '~', Doc B has line -> insert into A)
	LD	A,(CURRENT_ROW_STATUS)
	CP	2
	JR	Z,MERGE_DELETE_LINE
	CP	3
	JR	Z,MERGE_INSERT_LINE

	; Otherwise Status 1 (MODIFIED): Overwrite Line A
	LD	A,D
	AND	E
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP
	LD	A,B
	AND	C
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP

	PUSH	DE			; Save Line A
	LD	H,B
	LD	L,C			; HL = Line B
	CALL	COPY_DOC_B_LINE_TO_BUF	; BC = len
	POP	HL			; HL = Line A
	LD	IX,(HOST_API_PTR)
	LD	E,(IX+OFF_ACTIVE_LINE_BUF)
	LD	D,(IX+OFF_ACTIVE_LINE_BUF+1)
	CALL	HOST_COMMIT_LINE
	JP	MERGE_FINISH

MERGE_DELETE_LINE:
	LD	A,D
	AND	E
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP
	EX	DE,HL			; HL = Line A
	CALL	DO_DELETE_LINE_DOC_A
	JP	MERGE_FINISH

MERGE_INSERT_LINE:
	LD	A,B
	AND	C
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP

	CALL	FIND_INSERT_LINE_A	; Returns HL = target Line A
	CALL	DO_INSERT_LINE_DOC_A
	JP	MERGE_FINISH

DO_INSERT_LINE_DOC_A:
	LD	(SHIFT_B),BC		; Save Line B
	LD	(SHIFT_P),HL		; Save Target Line A (P)
	LD	DE,(DOC_A_TOTAL_LINES)
	OR	A
	SBC	HL,DE
	JR	NC,DIL_APPEND_ONLY	; P >= N -> just append!

	; P < N: Need to shift lines from N-1 down to P
	; k goes from N-1 down to P
	LD	HL,(DOC_A_TOTAL_LINES)
	DEC	HL
	LD	(SHIFT_K),HL		; k = N - 1

DIL_SHIFT_LOOP:
	; Checkout line k
	LD	HL,(SHIFT_K)
	CALL	HOST_CHECKOUT_LINE

	; Commit as line k + 1
	LD	HL,(SHIFT_K)
	INC	HL			; HL = k + 1
	LD	IX,(HOST_API_PTR)
	LD	E,(IX+OFF_ACTIVE_LINE_BUF)
	LD	D,(IX+OFF_ACTIVE_LINE_BUF+1)
	LD	C,(IX+OFF_ACTIVE_LINE_LEN)
	LD	B,(IX+OFF_ACTIVE_LINE_LEN+1)
	CALL	HOST_COMMIT_LINE

	; Check if k == P
	LD	HL,(SHIFT_K)
	LD	DE,(SHIFT_P)
	OR	A
	SBC	HL,DE
	JR	Z,DIL_SHIFT_DONE

	; k = k - 1
	LD	HL,(SHIFT_K)
	DEC	HL
	LD	(SHIFT_K),HL
	JR	DIL_SHIFT_LOOP

DIL_SHIFT_DONE:
DIL_APPEND_ONLY:
	; Copy Line B into ACTIVE_LINE_BUF
	LD	HL,(SHIFT_B)
	CALL	COPY_DOC_B_LINE_TO_BUF

	; Commit into line P
	LD	HL,(SHIFT_P)
	LD	IX,(HOST_API_PTR)
	LD	E,(IX+OFF_ACTIVE_LINE_BUF)
	LD	D,(IX+OFF_ACTIVE_LINE_BUF+1)
	LD	C,(IX+OFF_ACTIVE_LINE_LEN)
	LD	B,(IX+OFF_ACTIVE_LINE_LEN+1)
	CALL	HOST_COMMIT_LINE
	RET

DO_DELETE_LINE_DOC_A:
	LD	(SHIFT_P),HL		; Target Line A to delete
	LD	DE,(DOC_A_TOTAL_LINES)
	LD	A,D
	OR	A
	JR	NZ,DDL_COUNT_OK
	LD	A,E
	CP	2
	JR	C,DDL_SINGLE_LINE

DDL_COUNT_OK:
	; k goes from P up to N - 2
	LD	HL,(SHIFT_P)
	LD	(SHIFT_K),HL

DDL_SHIFT_LOOP:
	; Check if k == N - 1
	LD	HL,(SHIFT_K)
	LD	DE,(DOC_A_TOTAL_LINES)
	DEC	DE			; DE = N - 1
	OR	A
	SBC	HL,DE
	JR	Z,DDL_SHIFT_DONE
	JR	NC,DDL_SHIFT_DONE

	; Checkout line k + 1
	LD	HL,(SHIFT_K)
	INC	HL
	CALL	HOST_CHECKOUT_LINE

	; Commit as line k
	LD	HL,(SHIFT_K)
	LD	IX,(HOST_API_PTR)
	LD	E,(IX+OFF_ACTIVE_LINE_BUF)
	LD	D,(IX+OFF_ACTIVE_LINE_BUF+1)
	LD	C,(IX+OFF_ACTIVE_LINE_LEN)
	LD	B,(IX+OFF_ACTIVE_LINE_LEN+1)
	CALL	HOST_COMMIT_LINE

	; k = k + 1
	LD	HL,(SHIFT_K)
	INC	HL
	LD	(SHIFT_K),HL
	JR	DDL_SHIFT_LOOP

DDL_SHIFT_DONE:
	; Decrement DOC_TOTAL_LINES
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_TOTAL_LINES)
	LD	H,(IX+OFF_TOTAL_LINES+1)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	DEC	DE
	LD	(HL),D
	DEC	HL
	LD	(HL),E
	RET

DDL_SINGLE_LINE:
	LD	HL,0
	CALL	HOST_CHECKOUT_LINE
	LD	IX,(HOST_API_PTR)
	LD	E,(IX+OFF_ACTIVE_LINE_BUF)
	LD	D,(IX+OFF_ACTIVE_LINE_BUF+1)
	XOR	A
	LD	(DE),A
	LD	BC,0
	CALL	HOST_COMMIT_LINE
	RET

FIND_INSERT_LINE_A:
	; Scans backwards from CUR_ALIGN_ROW - 1 down to 0
	; Returns: HL = target Line A
	LD	HL,(CUR_ALIGN_ROW)
	LD	A,H
	OR	L
	RET	Z			; At row 0 -> 0

FILA_LOOP:
	DEC	HL
	PUSH	HL
	CALL	GET_ALIGN_ENTRY_PTR
	INC	HL			; Skip status
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line A
	POP	HL
	LD	A,D
	AND	E
	CP	0FFH
	JR	NZ,FILA_FOUND

	LD	A,H
	OR	L
	JR	NZ,FILA_LOOP

	LD	HL,0
	RET

FILA_FOUND:
	EX	DE,HL
	INC	HL
	RET

COPY_DOC_B_LINE_TO_BUF:
	CALL	GET_DOC_B_LINE_PTR	; DE = line text, BC = len
	PUSH	BC
	PUSH	DE
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	POP	DE
	EX	DE,HL			; HL = source (B), DE = dest (A)
	POP	BC
	PUSH	BC
	LD	A,B
	OR	C
	JR	Z,CDBL_DONE
	LDIR
CDBL_DONE:
	XOR	A
	LD	(DE),A			; Null terminate
	POP	BC
	PUSH	BC
	LD	L,(IX+OFF_ACTIVE_LINE_LEN)
	LD	H,(IX+OFF_ACTIVE_LINE_LEN+1)
	LD	(HL),C
	INC	HL
	LD	(HL),B
	POP	BC
	RET

MERGE_FINISH:
	; Mark document mutated
	LD	A,1
	LD	(DOC_MUTATED_FLAG),A

	; Read updated DOC_A_TOTAL_LINES from Host API
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_TOTAL_LINES)
	LD	H,(IX+OFF_TOTAL_LINES+1)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = DOC_A_TOTAL_LINES
	LD	(DOC_A_TOTAL_LINES),DE

	; Recalculate DOC_A_DIFF_LINES = MIN(DOC_A_TOTAL_LINES, MAX_DIFF_LINES)
	LD	HL,MAX_DIFF_LINES
	OR	A
	SBC	HL,DE
	JR	NC,MF_DOC_A_OK
	LD	DE,MAX_DIFF_LINES
MF_DOC_A_OK:
	LD	(DOC_A_DIFF_LINES),DE

	; Recompute hashes for Document A lines
	CALL	HASH_DOC_A_LINES

	; Recompute diff alignment matrix
	CALL	COMPUTE_DIFF_ALIGNMENT

MF_CLAMP_CUR:
	; Ensure CUR_ALIGN_ROW < DIFF_TOTAL_ROWS
	LD	HL,(CUR_ALIGN_ROW)
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JR	C,MF_VIEW_CHECK
	LD	A,D
	OR	E
	JR	Z,MF_ZERO
	DEC	DE
	LD	(CUR_ALIGN_ROW),DE
	JR	MF_VIEW_CHECK
MF_ZERO:
	LD	HL,0
	LD	(CUR_ALIGN_ROW),HL

MF_VIEW_CHECK:
	; Ensure VIEW_TOP_ROW <= CUR_ALIGN_ROW
	LD	HL,(VIEW_TOP_ROW)
	LD	DE,(CUR_ALIGN_ROW)
	OR	A
	SBC	HL,DE
	JR	C,MF_REDRAW
	JR	Z,MF_REDRAW
	LD	(VIEW_TOP_ROW),DE

MF_REDRAW:
	JP	VIEWPORT_REDRAW

;------------------------------------------------------------------------------
; Phase 2C: Interactive Merge into Document B & Direct Save to CP/M Disk
;------------------------------------------------------------------------------
DO_MERGE_TO_DOC_B:
	; Refuse mutation if Document B was truncated on ingest
	LD	A,(DOC_B_TRUNCATED)
	OR	A
	JP	NZ,VIEWPORT_KEY_LOOP

	; Dispatch by Status (DE = Line A, BC = Line B):
	; Status 1: MODIFIED (overwrite Line B with Line A)
	; Status 2: ONLY IN A, '~' in B (insert Line A into Doc B)
	; Status 3: ONLY IN B, '~' in A (delete Line B from Doc B)
	LD	A,(CURRENT_ROW_STATUS)
	CP	2
	JR	Z,MERGE_B_INSERT
	CP	3
	JR	Z,MERGE_B_DELETE

	; Status 1 (MODIFIED): Overwrite Line B with Line A
	LD	A,D
	AND	E
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP
	LD	A,B
	AND	C
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP

	LD	(SHIFT_B),BC		; Save target Line B
	EX	DE,HL			; HL = Line A
	CALL	STORE_DOC_A_LINE_TO_B_POOL
	JP	C,VIEWPORT_KEY_LOOP
	LD	HL,(SHIFT_B)
	CALL	SET_DOC_B_ENTRY
	JR	MERGE_B_FINISH

MERGE_B_INSERT:
	LD	A,D
	AND	E
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP
	LD	HL,(DOC_B_TOTAL_LINES)
	LD	BC,MAX_DIFF_LINES
	OR	A
	SBC	HL,BC
	JP	NC,VIEWPORT_KEY_LOOP	; Max lines reached

	EX	DE,HL			; HL = Line A
	CALL	STORE_DOC_A_LINE_TO_B_POOL
	JP	C,VIEWPORT_KEY_LOOP
	CALL	FIND_INSERT_LINE_B	; Returns HL = target Line B (P)
	CALL	DO_INSERT_LINE_DOC_B
	JR	MERGE_B_FINISH

MERGE_B_DELETE:
	LD	A,B
	AND	C
	CP	0FFH
	JP	Z,VIEWPORT_KEY_LOOP
	LD	H,B
	LD	L,C			; HL = target Line B to delete
	CALL	DO_DELETE_LINE_DOC_B

MERGE_B_FINISH:
	LD	A,1
	LD	(DOC_B_MUTATED_FLAG),A
	CALL	COMPUTE_DIFF_ALIGNMENT
	JP	MF_CLAMP_CUR

STORE_DOC_A_LINE_TO_B_POOL:
	; Input: HL = Line A index
	; Output: CY = 0 on success (NEW_LINE_OFF/LEN/HASH set), CY = 1 full
	CALL	HOST_CHECKOUT_LINE	; BC = length
	LD	A,B
	OR	A
	JR	Z,SDAL_LEN_OK
	LD	BC,255
SDAL_LEN_OK:
	LD	HL,(DOC_B_STORAGE_USED)
	LD	(NEW_LINE_OFF),HL
	ADD	HL,BC
	INC	HL			; Include NUL terminator
	EX	DE,HL			; DE = new used bytes
	LD	HL,MAX_DOC_B_STORAGE
	OR	A
	SBC	HL,DE
	RET	C			; Storage full -> CY = 1

	LD	A,C
	LD	(NEW_LINE_LEN),A
	PUSH	BC
	LD	HL,DOC_B_STORAGE
	LD	DE,(NEW_LINE_OFF)
	ADD	HL,DE
	EX	DE,HL			; DE = dest in DOC_B_STORAGE
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	POP	IX			; HL = src
	LD	A,B
	OR	C
	JR	Z,SDAL_ZERO
	LDIR
SDAL_ZERO:
	XOR	A
	LD	(DE),A
	POP	BC
	LD	HL,(NEW_LINE_OFF)
	ADD	HL,BC
	INC	HL
	LD	(DOC_B_STORAGE_USED),HL

	LD	HL,DOC_B_STORAGE
	LD	DE,(NEW_LINE_OFF)
	ADD	HL,DE
	CALL	CALC_DJB2_HASH		; Returns DE = hash
	LD	(NEW_LINE_HASH),DE
	AND	A
	RET

SET_DOC_B_ENTRY:
	; Input: HL = line index (0..255)
	PUSH	HL
	LD	BC,DOC_B_LINE_LENS
	ADD	HL,BC
	LD	A,(NEW_LINE_LEN)
	LD	(HL),A
	POP	HL

	ADD	HL,HL
	PUSH	HL
	LD	BC,DOC_B_LINE_OFFS
	ADD	HL,BC
	LD	DE,(NEW_LINE_OFF)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	POP	HL

	LD	BC,DOC_B_HASHES
	ADD	HL,BC
	LD	DE,(NEW_LINE_HASH)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	RET

FIND_INSERT_LINE_B:
	; Scans backwards from CUR_ALIGN_ROW - 1 down to 0
	; Returns: HL = target Line B
	LD	HL,(CUR_ALIGN_ROW)
	LD	A,H
	OR	L
	RET	Z
FILB_LOOP:
	DEC	HL
	PUSH	HL
	CALL	GET_ALIGN_ENTRY_PTR
	INC	HL			; Skip status
	INC	HL			; Skip Line A low
	INC	HL			; Skip Line A high
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line B
	POP	HL
	LD	A,D
	AND	E
	CP	0FFH
	JR	NZ,FILB_FOUND
	LD	A,H
	OR	L
	JR	NZ,FILB_LOOP
	LD	HL,0
	RET
FILB_FOUND:
	EX	DE,HL
	INC	HL
	RET

DO_INSERT_LINE_DOC_B:
	; Input: HL = insertion index P (NEW_LINE_OFF/LEN/HASH ready)
	LD	(SHIFT_P),HL
	LD	DE,(DOC_B_TOTAL_LINES)
	EX	DE,HL			; HL = N, DE = P
	OR	A
	SBC	HL,DE			; HL = N - P
	JR	Z,DILB_WRITE_NEW
	JR	C,DILB_WRITE_NEW
	LD	(SHIFT_K),HL		; SHIFT_K = count = N - P

	; Shift DOC_B_LINE_LENS[P..N-1] -> [P+1..N]
	LD	BC,(SHIFT_K)
	LD	HL,DOC_B_LINE_LENS
	LD	DE,(DOC_B_TOTAL_LINES)
	ADD	HL,DE			; HL = base + N
	LD	E,L
	LD	D,H			; DE = base + N
	DEC	HL			; HL = base + N - 1
	LDDR

	; Shift DOC_B_LINE_OFFS[P..N-1] -> [P+1..N] (2 bytes each)
	LD	HL,DOC_B_LINE_OFFS
	CALL	SHIFT_B_WORD_TABLE_UP

	; Shift DOC_B_HASHES[P..N-1] -> [P+1..N] (2 bytes each)
	LD	HL,DOC_B_HASHES
	CALL	SHIFT_B_WORD_TABLE_UP

DILB_WRITE_NEW:
	LD	HL,(SHIFT_P)
	CALL	SET_DOC_B_ENTRY
	LD	HL,(DOC_B_TOTAL_LINES)
	INC	HL
	LD	(DOC_B_TOTAL_LINES),HL
	RET

SHIFT_B_WORD_TABLE_UP:
	; Input: HL = base of 2-byte table, SHIFT_K = count, DOC_B_TOTAL_LINES
	LD	DE,(DOC_B_TOTAL_LINES)
	EX	DE,HL
	ADD	HL,HL			; N * 2
	ADD	HL,DE			; HL = base + N*2
	LD	E,L
	LD	D,H
	INC	DE			; DE = base + N*2 + 1
	DEC	HL			; HL = base + N*2 - 1
	PUSH	HL
	LD	HL,(SHIFT_K)
	ADD	HL,HL			; count * 2
	LD	B,H
	LD	C,L
	POP	HL
	LDDR
	RET

DO_DELETE_LINE_DOC_B:
	; Input: HL = target Line B index P to delete
	LD	(SHIFT_P),HL
	LD	DE,(DOC_B_TOTAL_LINES)
	LD	A,D
	OR	A
	JR	NZ,DDLB_MULTI
	LD	A,E
	CP	2
	JR	C,DDLB_SINGLE

DDLB_MULTI:
	; count = (N - 1) - P
	LD	HL,(DOC_B_TOTAL_LINES)
	DEC	HL
	LD	DE,(SHIFT_P)
	OR	A
	SBC	HL,DE
	JR	Z,DDLB_DEC_TOTAL
	JR	C,DDLB_DEC_TOTAL
	LD	(SHIFT_K),HL		; SHIFT_K = count

	; Shift DOC_B_LINE_LENS[P+1..N-1] -> [P..N-2]
	LD	BC,(SHIFT_K)
	LD	HL,DOC_B_LINE_LENS
	LD	DE,(SHIFT_P)
	ADD	HL,DE			; HL = base + P
	LD	E,L
	LD	D,H			; DE = base + P
	INC	HL			; HL = base + P + 1
	LDIR

	; Shift DOC_B_LINE_OFFS and DOC_B_HASHES down
	LD	HL,DOC_B_LINE_OFFS
	CALL	SHIFT_B_WORD_TABLE_DN
	LD	HL,DOC_B_HASHES
	CALL	SHIFT_B_WORD_TABLE_DN

DDLB_DEC_TOTAL:
	LD	HL,(DOC_B_TOTAL_LINES)
	DEC	HL
	LD	(DOC_B_TOTAL_LINES),HL
	RET

DDLB_SINGLE:
	; Last remaining line: clear to empty string
	XOR	A
	LD	(DOC_B_LINE_LENS),A
	LD	HL,5381			; djb2 hash of empty string
	LD	(DOC_B_HASHES),HL
	RET

SHIFT_B_WORD_TABLE_DN:
	; Input: HL = base of 2-byte table, SHIFT_P = P, SHIFT_K = count
	LD	DE,(SHIFT_P)
	EX	DE,HL
	ADD	HL,HL			; P * 2
	ADD	HL,DE			; HL = base + P*2
	LD	E,L
	LD	D,H			; DE = base + P*2
	INC	HL
	INC	HL			; HL = base + (P+1)*2
	PUSH	HL
	LD	HL,(SHIFT_K)
	ADD	HL,HL			; count * 2
	LD	B,H
	LD	C,L
	POP	HL
	LDIR
	RET

;------------------------------------------------------------------------------
; SAVE_DOC_B_FILE: Write Document B directly to CP/M Disk via BDOS Call 34
; Output: CY = 0 on success, CY = 1 on error
;------------------------------------------------------------------------------
SAVE_DOC_B_FILE:
	; Set CP/M DMA to Common RAM DMA buffer
	LD	DE,(COMMON_DMA_PTR)
	LD	C,26			; BDOS Set DMA
	CALL	HOST_BDOS

	; Copy saved 12-byte drive+filename FCB header into COMMON_FCB_PTR
	LD	HL,DOC_B_FCB_COPY
	LD	DE,(COMMON_FCB_PTR)
	LD	BC,12
	LDIR
	CALL	ZERO_COMMON_FCB_TAIL

	; Delete existing file via BDOS Call 19
	LD	DE,(COMMON_FCB_PTR)
	LD	C,19			; BDOS Delete File
	CALL	HOST_BDOS
	CALL	ZERO_COMMON_FCB_TAIL

	; Create new file via BDOS Call 22
	LD	DE,(COMMON_FCB_PTR)
	LD	C,22			; BDOS Make File
	CALL	HOST_BDOS
	CP	0FFH
	JR	NZ,SDBF_MAKE_OK
	SCF
	RET

SDBF_MAKE_OK:
	LD	HL,0
	LD	(SAVE_REC_NUM),HL
	LD	(SHIFT_K),HL		; Line index = 0
	XOR	A
	LD	(SAVE_DMA_POS),A

SDBF_LINE_LOOP:
	LD	HL,(SHIFT_K)
	LD	DE,(DOC_B_TOTAL_LINES)
	OR	A
	SBC	HL,DE
	JR	NC,SDBF_EOF_PAD

	LD	HL,(SHIFT_K)
	CALL	GET_DOC_B_LINE_PTR	; DE = ptr, BC = len
SDBF_CHAR_LOOP:
	LD	A,B
	OR	C
	JR	Z,SDBF_LINE_CRLF
	LD	A,(DE)
	CALL	WRITE_DOC_B_BYTE
	RET	C
	INC	DE
	DEC	BC
	JR	SDBF_CHAR_LOOP

SDBF_LINE_CRLF:
	LD	A,13			; CR
	CALL	WRITE_DOC_B_BYTE
	RET	C
	LD	A,10			; LF
	CALL	WRITE_DOC_B_BYTE
	RET	C

	LD	HL,(SHIFT_K)
	INC	HL
	LD	(SHIFT_K),HL
	JR	SDBF_LINE_LOOP

SDBF_EOF_PAD:
	LD	A,(SAVE_DMA_POS)
	OR	A
	JR	Z,SDBF_CLOSE
	; Pad remaining bytes of partial sector with Ctrl+Z (1AH)
	LD	B,A
	LD	A,128
	SUB	B
	LD	B,A
SDBF_PAD_LOOP:
	LD	A,1AH
	CALL	WRITE_DOC_B_BYTE
	RET	C
	DJNZ	SDBF_PAD_LOOP

SDBF_CLOSE:
	LD	DE,(COMMON_FCB_PTR)
	LD	C,16			; BDOS Close File
	CALL	HOST_BDOS
	AND	A			; CY = 0
	RET

ZERO_COMMON_FCB_TAIL:
	LD	HL,(COMMON_FCB_PTR)
	LD	DE,12
	ADD	HL,DE
	LD	B,24
ZCF_LOOP:
	LD	(HL),0
	INC	HL
	DJNZ	ZCF_LOOP
	RET

WRITE_DOC_B_BYTE:
	; Input: A = byte to write (preserves DE, BC, HL)
	PUSH	HL
	PUSH	DE
	PUSH	BC
	LD	E,A
	LD	A,(SAVE_DMA_POS)
	LD	L,A
	LD	H,0
	LD	BC,(COMMON_DMA_PTR)
	ADD	HL,BC
	LD	(HL),E
	INC	A
	LD	(SAVE_DMA_POS),A
	CP	128
	JR	NZ,WDBB_OK
	CALL	FLUSH_DOC_B_SECTOR
	JR	C,WDBB_ERR
WDBB_OK:
	POP	BC
	POP	DE
	POP	HL
	AND	A
	RET
WDBB_ERR:
	POP	BC
	POP	DE
	POP	HL
	SCF
	RET

FLUSH_DOC_B_SECTOR:
	; Write SAVE_REC_NUM to COMMON_FCB_PTR + 33..35 (r0, r1, r2)
	LD	HL,(COMMON_FCB_PTR)
	LD	DE,33
	ADD	HL,DE
	LD	DE,(SAVE_REC_NUM)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	INC	HL
	LD	(HL),0
	LD	DE,(COMMON_FCB_PTR)
	LD	C,34			; BDOS Write Random
	CALL	HOST_BDOS
	OR	A
	JR	NZ,FDBS_ERR
	LD	HL,(SAVE_REC_NUM)
	INC	HL
	LD	(SAVE_REC_NUM),HL
	XOR	A
	LD	(SAVE_DMA_POS),A
	AND	A
	RET
FDBS_ERR:
	SCF
	RET

;------------------------------------------------------------------------------
; Phase 2D: Unsaved Changes Guard Modal (Tier 2 Archetype B) & Disk Reload
;------------------------------------------------------------------------------
CHECK_UNSAVED_BEFORE_ACTION:
	; Output: CY = 0 proceed (clean, saved, or reloaded), CY = 1 cancel
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,CUBA_CHK_B
	LD	A,(DOC_MUTATED_FLAG)
	JR	CUBA_CHK_FLAG
CUBA_CHK_B:
	LD	A,(DOC_B_MUTATED_FLAG)
CUBA_CHK_FLAG:
	OR	A
	RET	Z			; Clean -> CY = 0

	CALL	PROMPT_UNSAVED_MODAL	; A = 0(Cancel), 1(Save), 2(No)
	OR	A
	JR	Z,CUBA_CANCEL
	CP	1
	JR	Z,CUBA_DO_SAVE

	; Option [N]o: reload active file from disk & discard changes
	CALL	RELOAD_ACTIVE_FROM_DISK
	AND	A			; CY = 0 -> proceed
	RET

CUBA_DO_SAVE:
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,CUBA_SAVE_B
	CALL	HOST_SAVE_FILE
	RET	C
	XOR	A
	LD	(DOC_MUTATED_FLAG),A
	AND	A
	RET
CUBA_SAVE_B:
	LD	A,(DOC_B_TRUNCATED)
	OR	A
	JR	NZ,CUBA_CANCEL
	CALL	SAVE_DOC_B_FILE
	RET	C
	XOR	A
	LD	(DOC_B_MUTATED_FLAG),A
	AND	A
	RET

CUBA_CANCEL:
	SCF				; CY = 1 -> cancel action
	RET

PROMPT_UNSAVED_MODAL:
	; Renders centered 52x8 Tier 2 Archetype B Unsaved Modifications box
	; Output: A = 0 (ESC Cancel), 1 (Yes Save), 2 (No Discard)
	CALL	HOST_HIDE_CURSOR
	CALL	SET_INV_OFF
	LD	A,(HOST_ROWS)
	SUB	8
	SRL	A
	INC	A
	LD	H,A			; H = top_row
	LD	A,(HOST_COLS)
	SUB	52
	SRL	A
	INC	A
	LD	L,A			; L = left_col
	LD	B,8
	LD	IX,STR_UNSAVED_TBL
PUM_DRAW_LOOP:
	PUSH	BC
	PUSH	HL
	CALL	HOST_LOCATE
	LD	E,(IX+0)
	LD	D,(IX+1)
	CALL	HOST_PRINT
	INC	IX
	INC	IX
	POP	HL
	INC	H
	POP	BC
	DJNZ	PUM_DRAW_LOOP

PUM_KEY_LOOP:
	CALL	HOST_GETKEY
	CP	27			; ESC = Cancel
	JR	Z,PUM_RET_CANCEL
	CP	'Y'
	JR	Z,PUM_RET_YES
	CP	'y'
	JR	Z,PUM_RET_YES
	CP	'N'
	JR	Z,PUM_RET_NO
	CP	'n'
	JR	Z,PUM_RET_NO
	JR	PUM_KEY_LOOP

PUM_RET_CANCEL:
	XOR	A
	RET
PUM_RET_YES:
	LD	A,1
	RET
PUM_RET_NO:
	LD	A,2
	RET

RELOAD_ACTIVE_FROM_DISK:
	LD	A,(ACTIVE_PANE)
	OR	A
	JP	NZ,RELOAD_DOC_B_FROM_DISK

	; Reload Document A from CP/M disk via WORK_FCB
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_WORK_FCB)
	LD	H,(IX+OFF_WORK_FCB+1)
	LD	DE,(COMMON_FCB_PTR)
	LD	BC,12
	LDIR
	CALL	ZERO_COMMON_FCB_TAIL

	LD	DE,(COMMON_DMA_PTR)
	LD	C,26			; BDOS Set DMA
	CALL	HOST_BDOS

	LD	DE,(COMMON_FCB_PTR)
	LD	C,15			; BDOS Open File
	CALL	HOST_BDOS
	CP	0FFH
	JP	Z,RDA_CLEAN_EXIT

	CALL	HOST_CLEAR_DOCUMENT
	LD	HL,0
	LD	(SHIFT_K),HL		; Line index = 0
	LD	(SHIFT_P),HL		; Current line length = 0

RDA_SEC_LOOP:
	LD	DE,(COMMON_FCB_PTR)
	LD	C,20			; BDOS Read Sequential
	CALL	HOST_BDOS
	OR	A
	JR	NZ,RDA_EOF

	LD	HL,(COMMON_DMA_PTR)
	LD	B,128
RDA_BYTE_LOOP:
	LD	A,(HL)
	INC	HL
	OR	A
	JR	Z,RDA_EOF
	CP	1AH
	JR	Z,RDA_EOF
	CP	13
	JR	Z,RDA_CR
	CP	10
	JR	Z,RDA_NEXT_BYTE

	; Append char (in A) to ACTIVE_LINE_BUF if len < 255
	LD	C,A
	PUSH	HL
	PUSH	BC
	LD	DE,(SHIFT_P)
	LD	A,D
	OR	A
	JR	NZ,RDA_CHAR_FULL
	LD	A,E
	CP	255
	JR	NC,RDA_CHAR_FULL
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	ADD	HL,DE
	LD	(HL),C
	INC	DE
	LD	(SHIFT_P),DE
RDA_CHAR_FULL:
	POP	BC
	POP	HL
RDA_NEXT_BYTE:
	DJNZ	RDA_BYTE_LOOP
	JR	RDA_SEC_LOOP

RDA_CR:
	PUSH	HL
	PUSH	BC
	CALL	RDA_COMMIT_CUR_LINE
	POP	BC
	POP	HL
	DJNZ	RDA_BYTE_LOOP
	JR	RDA_SEC_LOOP

RDA_EOF:
	LD	HL,(SHIFT_P)
	LD	A,H
	OR	L
	JR	NZ,RDA_COMMIT_LAST
	LD	HL,(SHIFT_K)
	LD	A,H
	OR	L
	JR	NZ,RDA_CLOSE
RDA_COMMIT_LAST:
	CALL	RDA_COMMIT_CUR_LINE

RDA_CLOSE:
	LD	DE,(COMMON_FCB_PTR)
	LD	C,16			; BDOS Close File
	CALL	HOST_BDOS

	; Sync DOC_A_TOTAL_LINES and DOC_A_DIFF_LINES
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_TOTAL_LINES)
	LD	H,(IX+OFF_TOTAL_LINES+1)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(DOC_A_TOTAL_LINES),DE
	LD	HL,MAX_DIFF_LINES
	OR	A
	SBC	HL,DE
	JR	NC,RDA_DIFF_OK
	LD	DE,MAX_DIFF_LINES
RDA_DIFF_OK:
	LD	(DOC_A_DIFF_LINES),DE
	CALL	HASH_DOC_A_LINES

RDA_CLEAN_EXIT:
	XOR	A
	LD	(DOC_MUTATED_FLAG),A
	CALL	COMPUTE_DIFF_ALIGNMENT
	RET

RDA_COMMIT_CUR_LINE:
	LD	IX,(HOST_API_PTR)
	LD	E,(IX+OFF_ACTIVE_LINE_BUF)
	LD	D,(IX+OFF_ACTIVE_LINE_BUF+1)
	LD	BC,(SHIFT_P)
	LD	L,E
	LD	H,D
	ADD	HL,BC
	LD	(HL),0			; NUL terminate
	LD	HL,(SHIFT_K)
	CALL	HOST_COMMIT_LINE
	LD	HL,(SHIFT_K)
	INC	HL
	LD	(SHIFT_K),HL
	LD	HL,0
	LD	(SHIFT_P),HL
	RET

RELOAD_DOC_B_FROM_DISK:
	LD	HL,DOC_B_FCB_COPY
	LD	DE,(COMMON_FCB_PTR)
	LD	BC,12
	LDIR
	CALL	ZERO_COMMON_FCB_TAIL
	CALL	INGEST_DOC_B_FILE
	XOR	A
	LD	(DOC_B_MUTATED_FLAG),A
	CALL	COMPUTE_DIFF_ALIGNMENT
	RET

HOST_CLEAR_DOCUMENT:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	DE,OFF_CLEAR_DOC
	ADD	IX,DE
	CALL	CALL_IX_VECTOR
	POP	IX
	RET

STR_UNSAVED_TBL:
	DW	STR_UM_BORDER
	DW	STR_UM_TITLE
	DW	STR_UM_BORDER
	DW	STR_UM_MSG1
	DW	STR_UM_MSG2
	DW	STR_UM_BLANK
	DW	STR_UM_OPTS
	DW	STR_UM_BORDER

STR_UM_BORDER:
	DB	"+--------------------------------------------------+", '$'
STR_UM_TITLE:
	DB	"|               Unsaved Modifications              |", '$'
STR_UM_MSG1:
	DB	"|   Any unsaved edits will be lost if discarded.   |", '$'
STR_UM_MSG2:
	DB	"|                  Save changes?                   |", '$'
STR_UM_BLANK:
	DB	"|                                                  |", '$'
STR_UM_OPTS:
	DB	"|           [Y]es      [N]o      [ESC]=Cancel      |", '$'

;------------------------------------------------------------------------------
; Parse VT100 Escape Sequences for Arrow and Function Keys
; Inputs: A = second byte of escape sequence ('[' or 'O')
;------------------------------------------------------------------------------
PARSE_VT100_ESC_BYTE:
	CP	'['
	JR	Z,PARSE_CSI
	CP	'O'
	JR	Z,PARSE_SS3
	; Non-escape sequence following ESC -> exit diff mode
	RET

PARSE_CSI:
	CALL	WAIT_AND_GET_KEY
	JP	C,VIEWPORT_KEY_LOOP	; Timeout waiting for 3rd byte
	CP	'A'			; Up Arrow
	JP	Z,DO_NAV_UP
	CP	'B'			; Down Arrow
	JP	Z,DO_NAV_DOWN
	CP	'C'			; Right Arrow -> Scroll Right
	JP	Z,DO_SCROLL_RIGHT
	CP	'D'			; Left Arrow -> Scroll Left
	JP	Z,DO_SCROLL_LEFT
	CP	'H'			; Home -> First Column
	JP	Z,DO_SCROLL_HOME
	CP	'F'			; End -> Last Column
	JP	Z,DO_SCROLL_END
	CP	'5'			; Page Up prefix (5~)
	JR	Z,CONSUME_TILDE_PGUP
	CP	'6'			; Page Down prefix (6~)
	JR	Z,CONSUME_TILDE_PGDN
	CP	'1'			; Home prefix (1~)
	JR	Z,CONSUME_TILDE_HOME
	CP	'4'			; End prefix (4~)
	JR	Z,CONSUME_TILDE_END
	JP	VIEWPORT_KEY_LOOP

CONSUME_TILDE_PGUP:
	CALL	WAIT_AND_GET_KEY	; Consume '~'
	JP	DO_PAGE_UP

CONSUME_TILDE_PGDN:
	CALL	WAIT_AND_GET_KEY
	JP	DO_PAGE_DOWN

CONSUME_TILDE_HOME:
	CALL	WAIT_AND_GET_KEY
	JP	DO_SCROLL_HOME

CONSUME_TILDE_END:
	CALL	WAIT_AND_GET_KEY
	JP	DO_SCROLL_END

PARSE_SS3:
	CALL	WAIT_AND_GET_KEY
	JP	C,VIEWPORT_KEY_LOOP
	CP	'A'
	JP	Z,DO_NAV_UP
	CP	'B'
	JP	Z,DO_NAV_DOWN
	CP	'C'
	JP	Z,DO_SCROLL_RIGHT
	CP	'D'
	JP	Z,DO_SCROLL_LEFT
	CP	'H'
	JP	Z,DO_SCROLL_HOME
	CP	'F'
	JP	Z,DO_SCROLL_END
	JP	VIEWPORT_KEY_LOOP

; Helper: Wait with timeout for next character via HOST_CHECK_KEY
; Outputs: Carry = 0 and char in A on success; Carry = 1 on timeout
WAIT_AND_GET_KEY:
	PUSH	BC
	; Debounce loop (~15-20ms with Far RAM banking)
	LD	BC,5000
WGK_LOOP:
	CALL	HOST_CHECK_KEY
	JR	NZ,WGK_READY
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,WGK_LOOP
	POP	BC
	SCF
	RET
WGK_READY:
	CALL	HOST_GETKEY
	POP	BC
	OR	A			; Carry = 0
	RET

;------------------------------------------------------------------------------
; Viewport Rendering Routines
;------------------------------------------------------------------------------
RENDER_DIFF_HEADER:
	LD	H,1
	LD	L,1
	CALL	HOST_LOCATE
	; Load cursor's file row indices (Line A & Line B) for header
	LD	HL,0FFFFH
	LD	(DIFF_ROW_LINE_A),HL
	LD	(DIFF_ROW_LINE_B),HL
	LD	HL,(CUR_ALIGN_ROW)
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JR	NC,RDH_ROWS_READY
	LD	HL,(CUR_ALIGN_ROW)
	CALL	GET_ALIGN_ENTRY_PTR
	INC	HL			; Skip status byte
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(DIFF_ROW_LINE_A),DE
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(DIFF_ROW_LINE_B),DE
RDH_ROWS_READY:
	LD	DE,STR_INV_ON
	CALL	HOST_PRINT

	; Initialize strict header column budget (HOST_COLS) to prevent wrap
	LD	A,(HOST_COLS)
	LD	(HDR_COLS_LEFT),A

	; Prefix: " [DIFF] "
	LD	DE,STR_DIFF_TITLE_PREFIX
	CALL	HDR_PRINT

	; Document A filename
	LD	DE,DOC_A_NAME_BUF
	CALL	HDR_PRINT_NULL

	; Asterisk if Document A modified
	LD	A,(DOC_MUTATED_FLAG)
	OR	A
	JR	Z,RDH_NO_AST
	LD	A,'*'
	CALL	HDR_PUTC
RDH_NO_AST:
	; Active / Target label for Doc A
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,RDH_A_TGT
	LD	DE,STR_LBL_ACTIVE
	CALL	HDR_PRINT
	JR	RDH_A_LINES
RDH_A_TGT:
	LD	DE,STR_LBL_TARGET
	CALL	HDR_PRINT

RDH_A_LINES:
	LD	HL,(DIFF_ROW_LINE_A)
	LD	DE,(DOC_A_TOTAL_LINES)
	CALL	HDR_PRINT_ROW_TOTAL
	LD	DE,STR_MID_SEP
	CALL	HDR_PRINT

	; Document B filename
	LD	DE,DOC_B_NAME_BUF
	CALL	HDR_PRINT_NULL

	; Asterisk if Document B modified
	LD	A,(DOC_B_MUTATED_FLAG)
	OR	A
	JR	Z,RDH_B_NO_AST
	LD	A,'*'
	CALL	HDR_PUTC
RDH_B_NO_AST:

	; Comparison / Active label for Doc B
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,RDH_B_ACT
	LD	DE,STR_LBL_COMPARE
	CALL	HDR_PRINT
	JR	RDH_B_LINES
RDH_B_ACT:
	LD	DE,STR_LBL_ACTIVE
	CALL	HDR_PRINT

RDH_B_LINES:
	LD	HL,(DIFF_ROW_LINE_B)
	LD	DE,(DOC_B_TOTAL_LINES)
	CALL	HDR_PRINT_ROW_TOTAL
	LD	DE,STR_HEADER_END
	CALL	HDR_PRINT
	; Fill remaining header columns with reverse-video spaces (no wrap)
	LD	A,(HDR_COLS_LEFT)
	CALL	EMIT_N_SPACES
	LD	DE,STR_INV_OFF
	CALL	HOST_PRINT
	RET

HDR_PUTC:
	PUSH	AF
	LD	A,(HDR_COLS_LEFT)
	OR	A
	JR	Z,HDR_PUTC_SKIP
	DEC	A
	LD	(HDR_COLS_LEFT),A
	POP	AF
	JP	HOST_PUTC
HDR_PUTC_SKIP:
	POP	AF
	RET

HDR_PRINT:
	LD	A,(DE)
	CP	'$'
	RET	Z
	CALL	HDR_PUTC
	INC	DE
	JR	HDR_PRINT

HDR_PRINT_NULL:
	LD	A,(DE)
	OR	A
	RET	Z
	CALL	HDR_PUTC
	INC	DE
	JR	HDR_PRINT_NULL

HDR_PRINT_ROW_TOTAL:
	PUSH	DE
	LD	A,H
	AND	L
	CP	0FFH
	JR	NZ,HPRT_HAS_ROW
	LD	A,'-'
	CALL	HDR_PUTC
	JR	HPRT_SLASH
HPRT_HAS_ROW:
	INC	HL
	CALL	HDR_PRINT_DEC_HL
HPRT_SLASH:
	LD	A,'/'
	CALL	HDR_PUTC
	POP	HL
	CALL	HDR_PRINT_DEC_HL
	RET

HDR_PRINT_DEC_HL:
	LD	E,0
	LD	BC,-10000
	CALL	HDR_DEC_DIGIT
	LD	BC,-1000
	CALL	HDR_DEC_DIGIT
	LD	BC,-100
	CALL	HDR_DEC_DIGIT
	LD	BC,-10
	CALL	HDR_DEC_DIGIT
	LD	A,L
	ADD	A,'0'
	JP	HDR_PUTC

HDR_DEC_DIGIT:
	LD	A,'0'-1
HDD_LOOP:
	INC	A
	ADD	HL,BC
	JR	C,HDD_LOOP
	SBC	HL,BC
	CP	'0'
	JR	NZ,HDD_EMIT
	LD	A,E
	OR	A
	RET	Z
	LD	A,'0'
HDD_EMIT:
	LD	E,1
	JP	HDR_PUTC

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
	LD	DE,STR_CLR_EOL
	CALL	HOST_PRINT
	RET

RENDER_DIFF_DATA_ROWS:
	CALL	SET_INV_OFF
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

	; Beyond document -> emit '~' on both panes with separator '|'
	CALL	SET_INV_OFF
	LD	A,'~'
	CALL	HOST_PUTC
	LD	A,(PANE_WIDTH)
	DEC	A
	LD	B,A
PAD_BEYOND_L:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PAD_BEYOND_L
	CALL	RENDER_DIVIDER
	LD	A,'~'
	CALL	HOST_PUTC
	LD	A,(PANE_WIDTH)
	DEC	A
	LD	B,A
PAD_BEYOND_R:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PAD_BEYOND_R
	JR	FINISH_DATA_ROW

RENDER_ALIGNED_ROW:
	; Get aligned entry pointer
	LD	HL,(CURRENT_RENDER_ROW)
	CALL	GET_ALIGN_ENTRY_PTR
	LD	A,(HL)			; Status: 0=UNC, 1=MOD, 2=DEL, 3=INS
	LD	(CURRENT_ROW_STATUS),A
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line A index
	LD	(DIFF_ROW_LINE_A),DE
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Line B index
	LD	(DIFF_ROW_LINE_B),DE

	; If status is MODIFIED (1), pre-setup both Doc A and Doc B pointers
	LD	A,(CURRENT_ROW_STATUS)
	CP	1
	JR	NZ,RAR_SETUP_DONE
	LD	HL,(DIFF_ROW_LINE_A)
	CALL	HOST_CHECKOUT_LINE	; BC = len A
	LD	(DOC_A_LINE_LEN),BC
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	POP	IX
	LD	(DOC_A_LINE_PTR),HL

	LD	HL,(DIFF_ROW_LINE_B)
	CALL	GET_DOC_B_LINE_PTR	; DE = ptr B, BC = len B
	LD	(DOC_B_LINE_PTR),DE
	LD	(DOC_B_LINE_LEN),BC
RAR_SETUP_DONE:
	XOR	A
	LD	(CUR_INV_STATE),A

	; Render Left Pane (Document A)
	CALL	RENDER_LEFT_PANE

	; Column divider (highlighted cursor or normal separator)
	CALL	RENDER_DIVIDER

	; Render Right Pane (Document B)
	CALL	RENDER_RIGHT_PANE

	; Ensure video attributes reset and clear trailing col (80 / 120)
	CALL	SET_INV_OFF

FINISH_DATA_ROW:
	LD	DE,STR_CLR_EOL
	CALL	HOST_PRINT
	POP	BC
	INC	C			; Advance screen row
	DEC	B
	JP	NZ,DATA_ROW_LOOP
	RET

;------------------------------------------------------------------------------
; RENDER_DIVIDER: Render Pane Separator Column with Active Row Highlighter
;
; Rules:
; - If CURRENT_RENDER_ROW != CUR_ALIGN_ROW: emit normal '|' (non-inverted).
; - If CURRENT_RENDER_ROW == CUR_ALIGN_ROW (cursor row):
;   * If line has '+' in B (status 3) or '~' in B (status 2):
;     emit highlighted '<' in inverse video (\x1b[7m<\x1b[0m).
;   * Otherwise (matching line, modified line, or beyond doc):
;     emit highlighted '|' in inverse video (\x1b[7m|\x1b[0m).
;------------------------------------------------------------------------------
RENDER_DIVIDER:
	LD	HL,(CURRENT_RENDER_ROW)
	LD	DE,(CUR_ALIGN_ROW)
	OR	A
	SBC	HL,DE
	JR	NZ,DIVIDER_NORMAL

	; Cursor is on this row: ALWAYS highlighted in inverse video
	CALL	SET_INV_ON

	; Check if beyond document
	LD	HL,(CURRENT_RENDER_ROW)
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JR	NC,DIVIDER_CURSOR_BAR	; Beyond document -> highlighted '|'

	; Inside document: check status of this line
	LD	A,(CURRENT_ROW_STATUS)
	OR	A
	JR	NZ,DIVIDER_CURSOR_ARROW	; Differs (Status 1, 2, 3) -> '<'

DIVIDER_CURSOR_BAR:
	LD	A,'|'
	CALL	HOST_PUTC
	CALL	SET_INV_OFF
	RET

DIVIDER_CURSOR_ARROW:
	LD	A,(ACTIVE_PANE)
	OR	A
	LD	A,'<'
	JR	Z,DIVIDER_EMIT_ARROW
	LD	A,'>'
DIVIDER_EMIT_ARROW:
	CALL	HOST_PUTC
	CALL	SET_INV_OFF
	RET

GET_LEFT_DIFF_CHAR:
	LD	A,(ACTIVE_PANE)
	OR	A
	LD	A,'-'
	RET	Z
	LD	A,'+'
	RET

GET_RIGHT_DIFF_CHAR:
	LD	A,(ACTIVE_PANE)
	OR	A
	LD	A,'+'
	RET	Z
	LD	A,'-'
	RET

DIVIDER_NORMAL:
	CALL	SET_INV_OFF
	LD	A,'|'
	CALL	HOST_PUTC
	RET

; Render Left Pane (Document A line)
RENDER_LEFT_PANE:
	LD	A,(CURRENT_ROW_STATUS)
	CP	1
	JP	Z,RENDER_LEFT_MOD
	CP	2
	JP	Z,RENDER_LEFT_ADD
	CP	3
	JP	Z,RENDER_LEFT_MISSING

	; Status 0: UNCHANGED (matching lines)
	; Non-highlight '=' in col 0, space in col 1, line text in normal video
RENDER_LEFT_MATCH:
	CALL	SET_INV_OFF
	LD	A,'='
	CALL	HOST_PUTC
	LD	A,' '
	CALL	HOST_PUTC
	LD	HL,(DIFF_ROW_LINE_A)
	CALL	HOST_CHECKOUT_LINE	; BC = len
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	POP	IX			; HL = line text
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	D,A			; D = remaining cols
	CALL	EMIT_PLAIN_TEXT
	RET

RENDER_LEFT_MISSING:
	; Status 3: missing in Doc A (other pane B has '+')
	; Col 0: highlighted '~', Col 1: space, remaining: normal spaces
	CALL	SET_INV_ON
	LD	A,'~'
	CALL	HOST_PUTC
	CALL	SET_INV_OFF
	LD	A,' '
	CALL	HOST_PUTC
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	B,A
RLM_PAD_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	RLM_PAD_LOOP
	RET

RENDER_LEFT_ADD:
	; Status 2: line in Doc A, missing in Doc B
	; Highlight whole line: col 0 '-'/'+', col 1 space, text in inverse
	CALL	SET_INV_ON
	CALL	GET_LEFT_DIFF_CHAR
	CALL	HOST_PUTC
	LD	A,' '
	CALL	HOST_PUTC
	LD	HL,(DIFF_ROW_LINE_A)
	CALL	HOST_CHECKOUT_LINE	; BC = len
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_ACTIVE_LINE_BUF)
	LD	H,(IX+OFF_ACTIVE_LINE_BUF+1)
	POP	IX			; HL = line text
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	D,A
	CALL	APPLY_HORIZ_OFFSET
RLA_TEXT_LOOP:
	LD	A,B
	OR	C
	JR	Z,RLA_PAD_SPACES
	LD	A,D
	OR	A
	JR	Z,RLA_DONE
	LD	A,(HL)
	CALL	PUTC_DIFF_CHAR
	INC	HL
	DEC	BC
	DEC	D
	JR	RLA_TEXT_LOOP
RLA_PAD_SPACES:
	CALL	SET_INV_OFF
	LD	A,D
	OR	A
	RET	Z
	LD	B,D
RLA_PAD_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	RLA_PAD_LOOP
	RET
RLA_DONE:
	CALL	SET_INV_OFF
	RET

RENDER_LEFT_MOD:
	; Status 1: modified line ('-' when A active, '+' when B active)
	; Col 0: highlighted '-'/'+', Col 1: normal space
	CALL	SET_INV_ON
	CALL	GET_LEFT_DIFF_CHAR
	CALL	HOST_PUTC
	CALL	SET_INV_OFF
	LD	A,' '
	CALL	HOST_PUTC
	; Character-by-character comparison with Doc B
	LD	HL,(VIEW_LEFT_COL)
	LD	(DIFF_CHAR_IDX),HL
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	(PANE_COLS_LEFT),A
RLM_CHAR_LOOP:
	LD	A,(PANE_COLS_LEFT)
	OR	A
	JR	Z,RLM_DONE

	LD	HL,(DIFF_CHAR_IDX)
	LD	DE,(DOC_A_LINE_LEN)
	OR	A
	SBC	HL,DE
	JR	NC,RLM_PAD_REST		; i >= len_A -> text done

	LD	HL,(DIFF_CHAR_IDX)
	LD	DE,(DOC_B_LINE_LEN)
	OR	A
	SBC	HL,DE
	JR	NC,RLM_CHAR_DIFF	; i >= len_B -> changed!

	LD	HL,(DOC_A_LINE_PTR)
	LD	DE,(DIFF_CHAR_IDX)
	ADD	HL,DE
	LD	A,(HL)			; A = char A
	LD	HL,(DOC_B_LINE_PTR)
	ADD	HL,DE
	CP	(HL)			; Compare char A with char B
	JR	NZ,RLM_CHAR_DIFF

	CALL	SET_INV_OFF
	JR	RLM_PRINT_CHAR
RLM_CHAR_DIFF:
	CALL	SET_INV_ON
RLM_PRINT_CHAR:
	LD	HL,(DOC_A_LINE_PTR)
	LD	DE,(DIFF_CHAR_IDX)
	ADD	HL,DE
	LD	A,(HL)
	CALL	PUTC_DIFF_CHAR

	LD	HL,(DIFF_CHAR_IDX)
	INC	HL
	LD	(DIFF_CHAR_IDX),HL

	LD	HL,PANE_COLS_LEFT
	DEC	(HL)
	JR	RLM_CHAR_LOOP
RLM_PAD_REST:
	CALL	SET_INV_OFF
	LD	A,(PANE_COLS_LEFT)
	OR	A
	RET	Z
	LD	B,A
RLM_REST_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	RLM_REST_LOOP
	RET
RLM_DONE:
	CALL	SET_INV_OFF
	RET

; Render Right Pane (Document B line)
RENDER_RIGHT_PANE:
	LD	A,(CURRENT_ROW_STATUS)
	CP	1
	JP	Z,RENDER_RIGHT_MOD
	CP	3
	JP	Z,RENDER_RIGHT_ADD
	CP	2
	JP	Z,RENDER_RIGHT_MISSING

	; Status 0: UNCHANGED
	; Non-highlight '=' in col 0, space in col 1, line text in normal video
RENDER_RIGHT_MATCH:
	CALL	SET_INV_OFF
	LD	A,'='
	CALL	HOST_PUTC
	LD	A,' '
	CALL	HOST_PUTC
	LD	HL,(DIFF_ROW_LINE_B)
	CALL	GET_DOC_B_LINE_PTR	; DE = ptr, BC = len
	EX	DE,HL			; HL = line text
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	D,A
	CALL	EMIT_PLAIN_TEXT
	RET

RENDER_RIGHT_MISSING:
	; Status 2: missing in Doc B (other pane A has '-')
	; Col 0: highlighted '~', Col 1: space, remaining: normal spaces
	CALL	SET_INV_ON
	LD	A,'~'
	CALL	HOST_PUTC
	CALL	SET_INV_OFF
	LD	A,' '
	CALL	HOST_PUTC
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	B,A
RRM_PAD_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	RRM_PAD_LOOP
	RET

RENDER_RIGHT_ADD:
	; Status 3: whole line additional in Doc B, missing in Doc A
	; Highlight whole line: col 0 '+'/'-', col 1 space, text in inverse
	CALL	SET_INV_ON
	CALL	GET_RIGHT_DIFF_CHAR
	CALL	HOST_PUTC
	LD	A,' '
	CALL	HOST_PUTC
	LD	HL,(DIFF_ROW_LINE_B)
	CALL	GET_DOC_B_LINE_PTR	; DE = ptr, BC = len
	EX	DE,HL			; HL = line text
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	D,A
	CALL	APPLY_HORIZ_OFFSET
RRA_TEXT_LOOP:
	LD	A,B
	OR	C
	JR	Z,RRA_PAD_SPACES
	LD	A,D
	OR	A
	JR	Z,RRA_DONE
	LD	A,(HL)
	CALL	PUTC_DIFF_CHAR
	INC	HL
	DEC	BC
	DEC	D
	JR	RRA_TEXT_LOOP
RRA_PAD_SPACES:
	CALL	SET_INV_OFF
	LD	A,D
	OR	A
	RET	Z
	LD	B,D
RRA_PAD_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	RRA_PAD_LOOP
	RET
RRA_DONE:
	CALL	SET_INV_OFF
	RET

RENDER_RIGHT_MOD:
	; Status 1: modified line ('+' when A active, '-' when B active)
	; Col 0: highlighted '+'/'-', Col 1: normal space
	CALL	SET_INV_ON
	CALL	GET_RIGHT_DIFF_CHAR
	CALL	HOST_PUTC
	CALL	SET_INV_OFF
	LD	A,' '
	CALL	HOST_PUTC
	; Character-by-character comparison with Doc A
	LD	HL,(VIEW_LEFT_COL)
	LD	(DIFF_CHAR_IDX),HL
	LD	A,(PANE_WIDTH)
	SUB	2
	LD	(PANE_COLS_LEFT),A
RRM_CHAR_LOOP:
	LD	A,(PANE_COLS_LEFT)
	OR	A
	JR	Z,RRM_DONE

	LD	HL,(DIFF_CHAR_IDX)
	LD	DE,(DOC_B_LINE_LEN)
	OR	A
	SBC	HL,DE
	JR	NC,RRM_PAD_REST		; i >= len_B -> text done

	LD	HL,(DIFF_CHAR_IDX)
	LD	DE,(DOC_A_LINE_LEN)
	OR	A
	SBC	HL,DE
	JR	NC,RRM_CHAR_DIFF	; i >= len_A -> changed!

	LD	HL,(DOC_B_LINE_PTR)
	LD	DE,(DIFF_CHAR_IDX)
	ADD	HL,DE
	LD	A,(HL)			; A = char B
	LD	HL,(DOC_A_LINE_PTR)
	ADD	HL,DE
	CP	(HL)			; Compare char B with char A
	JR	NZ,RRM_CHAR_DIFF

	CALL	SET_INV_OFF
	JR	RRM_PRINT_CHAR
RRM_CHAR_DIFF:
	CALL	SET_INV_ON
RRM_PRINT_CHAR:
	LD	HL,(DOC_B_LINE_PTR)
	LD	DE,(DIFF_CHAR_IDX)
	ADD	HL,DE
	LD	A,(HL)
	CALL	PUTC_DIFF_CHAR

	LD	HL,(DIFF_CHAR_IDX)
	INC	HL
	LD	(DIFF_CHAR_IDX),HL

	LD	HL,PANE_COLS_LEFT
	DEC	(HL)
	JR	RRM_CHAR_LOOP
RRM_PAD_REST:
	CALL	SET_INV_OFF
	LD	A,(PANE_COLS_LEFT)
	OR	A
	RET	Z
	LD	B,A
RRM_REST_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	RRM_REST_LOOP
	RET
RRM_DONE:
	CALL	SET_INV_OFF
	RET

; Helper: Advance HL by min(VIEW_LEFT_COL, BC) and reduce BC (preserves D)
APPLY_HORIZ_OFFSET:
	PUSH	DE
	LD	DE,(VIEW_LEFT_COL)
	PUSH	HL
	LD	H,B
	LD	L,C
	OR	A
	SBC	HL,DE
	JR	NC,AHO_HAS_REM
	POP	HL
	LD	BC,0
	POP	DE
	RET
AHO_HAS_REM:
	LD	B,H
	LD	C,L
	POP	HL
	ADD	HL,DE
	POP	DE
	RET

; Helper: Emit text from HL (BC chars) up to D cols, then pad with normal spaces
EMIT_PLAIN_TEXT:
	CALL	SET_INV_OFF
	CALL	APPLY_HORIZ_OFFSET
EPT_LOOP:
	LD	A,B
	OR	C
	JR	Z,EPT_PAD_SPACES
	LD	A,D
	OR	A
	RET	Z
	LD	A,(HL)
	CALL	PUTC_DIFF_CHAR
	INC	HL
	DEC	BC
	DEC	D
	JR	EPT_LOOP
EPT_PAD_SPACES:
	LD	A,D
	OR	A
	RET	Z
	LD	B,D
EPT_PAD_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	EPT_PAD_LOOP
	RET

;------------------------------------------------------------------------------
; PUTC_DIFF_CHAR: Emit a single sanitized document character (strictly 1 col)
;   - 0x09 (TAB)           -> ' ' (preserves 1-col byte-aligned diff grid)
;   - 0x00..0x1F, 0x7F..FF -> '.' (prevents BS/control cursor shifts)
;   - 0x20..0x7E           -> emitted as-is
;------------------------------------------------------------------------------
PUTC_DIFF_CHAR:
	CP	09H
	JR	NZ,PDC_NOT_TAB
	LD	A,' '
	JP	HOST_PUTC
PDC_NOT_TAB:
	CP	20H
	JR	C,PDC_NONPRINT
	CP	7FH
	JR	C,PDC_EMIT
PDC_NONPRINT:
	LD	A,'.'
PDC_EMIT:
	JP	HOST_PUTC

; Inverse video state managers
SET_INV_ON:
	PUSH	AF
	LD	A,(CUR_INV_STATE)
	OR	A
	JR	NZ,SIO_DONE
	LD	A,1
	LD	(CUR_INV_STATE),A
	PUSH	DE
	LD	DE,STR_INV_ON
	CALL	HOST_PRINT
	POP	DE
SIO_DONE:
	POP	AF
	RET

SET_INV_OFF:
	PUSH	AF
	LD	A,(CUR_INV_STATE)
	OR	A
	JR	Z,SIF_DONE
	XOR	A
	LD	(CUR_INV_STATE),A
	PUSH	DE
	LD	DE,STR_INV_OFF
	CALL	HOST_PRINT
	POP	DE
SIF_DONE:
	POP	AF
	RET

RENDER_DIFF_FOOTER:
	; Restored 5-field SE.COM status bar (78 enclosed chars, centered)
	LD	A,(HOST_ROWS)
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE
	LD	DE,STR_INV_ON
	CALL	HOST_PRINT

	; Symmetrical LeftPad = (HOST_COLS - 78) / 2
	LD	A,(HOST_COLS)
	SUB	78
	JR	C,RDF_NO_LPAD
	JR	Z,RDF_NO_LPAD
	SRL	A
	CALL	EMIT_N_SPACES
RDF_NO_LPAD:
	; Extreme left enclosure: "| "
	LD	DE,STR_SB_LEFT
	CALL	HOST_PRINT

	; Field 1: Active filename + optional '*' padded/truncated to 14 chars
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,RDF_F1_B
	LD	HL,DOC_A_NAME_BUF
	LD	A,(DOC_MUTATED_FLAG)
	JR	RDF_F1_PRINT
RDF_F1_B:
	LD	HL,DOC_B_NAME_BUF
	LD	A,(DOC_B_MUTATED_FLAG)
RDF_F1_PRINT:
	LD	C,A			; C = dirty flag
	LD	B,14			; 14-char budget
RDF_F1_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,RDF_F1_AST
	CALL	HOST_PUTC
	INC	HL
	DJNZ	RDF_F1_LOOP
	JR	RDF_F1_DONE
RDF_F1_AST:
	LD	A,C
	OR	A
	JR	Z,RDF_F1_PAD
	LD	A,'*'
	CALL	HOST_PUTC
	DEC	B
	JR	Z,RDF_F1_DONE
RDF_F1_PAD:
	LD	A,B
	CALL	EMIT_N_SPACES
RDF_F1_DONE:
	LD	DE,STR_SB_SEP
	CALL	HOST_PRINT

	; Field 2: Geometry (" 80x24 | " or "120x40 | ")
	LD	A,(HOST_COLS)
	CP	120
	JR	Z,RDF_F2_120
	LD	DE,STR_SB_80
	JR	RDF_F2_PRINT
RDF_F2_120:
	LD	DE,STR_SB_120
RDF_F2_PRINT:
	CALL	HOST_PRINT

	; Field 3: Environment ("CP/M  | ")
	LD	DE,STR_SB_CPM
	CALL	HOST_PRINT

	; Field 4: 15-char contextual slot ("^K: Diff keys  " or "[Pan +N]")
	LD	HL,(VIEW_LEFT_COL)
	LD	A,H
	OR	L
	JR	NZ,RDF_F4_PAN
	LD	DE,STR_SB_HINT
	CALL	HOST_PRINT
	JR	RDF_F5
RDF_F4_PAN:
	LD	DE,STR_SB_PAN
	CALL	HOST_PRINT		; "[Pan +" (6 chars)
	LD	HL,(VIEW_LEFT_COL)
	CALL	PRINT_DEC_HL_CNT	; Returns A = digits emitted
	PUSH	AF
	LD	A,']'
	CALL	HOST_PUTC		; +1 char (total 7 + digits)
	POP	AF
	LD	B,A
	LD	A,8			; 15 - 7 = 8
	SUB	B
	JR	C,RDF_F4_SEP
	CALL	EMIT_N_SPACES
RDF_F4_SEP:
	LD	DE,STR_SB_SEP
	CALL	HOST_PRINT

	; Field 5: "Line <cur:4>/<tot:4> Col <col:3> |" (22 chars + " |")
RDF_F5:
	LD	DE,STR_SB_LINE
	CALL	HOST_PRINT

	; Lookup active pane's cursor row & total lines
	LD	HL,0FFFFH
	LD	(DIFF_ROW_LINE_A),HL
	LD	(DIFF_ROW_LINE_B),HL
	LD	HL,(CUR_ALIGN_ROW)
	LD	DE,(DIFF_TOTAL_ROWS)
	OR	A
	SBC	HL,DE
	JR	NC,RDF_F5_GOT
	LD	HL,(CUR_ALIGN_ROW)
	CALL	GET_ALIGN_ENTRY_PTR
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(DIFF_ROW_LINE_A),DE
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(DIFF_ROW_LINE_B),DE
RDF_F5_GOT:
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,RDF_F5_B
	LD	HL,(DIFF_ROW_LINE_A)
	LD	DE,(DOC_A_TOTAL_LINES)
	JR	RDF_F5_EMIT
RDF_F5_B:
	LD	HL,(DIFF_ROW_LINE_B)
	LD	DE,(DOC_B_TOTAL_LINES)
RDF_F5_EMIT:
	PUSH	DE			; Save total lines
	LD	A,H
	AND	L
	CP	0FFH
	JR	NZ,RDF_F5_ROW
	LD	DE,STR_SB_DASH4
	CALL	HOST_PRINT		; "   -" (4 chars)
	JR	RDF_F5_SLASH
RDF_F5_ROW:
	INC	HL			; 1-based row
	CALL	PRINT_DEC_HL_R4		; Right-justified in 4 chars
RDF_F5_SLASH:
	LD	A,'/'
	CALL	HOST_PUTC
	POP	HL			; HL = total lines
	CALL	PRINT_DEC_HL_CNT	; Left-justified in 4 chars
	LD	B,A
	LD	A,4
	SUB	B
	JR	C,RDF_F5_COL
	CALL	EMIT_N_SPACES
RDF_F5_COL:
	LD	DE,STR_SB_COL
	CALL	HOST_PRINT		; " Col " (5 chars)
	LD	HL,(VIEW_LEFT_COL)
	CALL	PRINT_DEC_HL_CNT	; Left-justified in 3 chars
	LD	B,A
	LD	A,3
	SUB	B
	JR	C,RDF_F5_END
	CALL	EMIT_N_SPACES
RDF_F5_END:
	LD	DE,STR_SB_RIGHT
	CALL	HOST_PRINT		; " |"
	; Symmetrical Right Margin: (HOST_COLS - 78) / 2 in inverse video
	LD	A,(HOST_COLS)
	SUB	78
	JR	C,RDF_NO_RPAD
	JR	Z,RDF_NO_RPAD
	SRL	A			; 1 (80x24) or 21 (120x40)
	CALL	EMIT_N_SPACES
RDF_NO_RPAD:
	LD	DE,STR_INV_OFF
	CALL	HOST_PRINT
	RET

EMIT_N_SPACES:
	OR	A
	RET	Z
	PUSH	BC
	LD	B,A
ENS_LOOP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	ENS_LOOP
	POP	BC
	RET

PRINT_DEC_HL_R4:
	; Print HL right-justified in 4 characters
	PUSH	HL
	CALL	COUNT_DEC_DIGITS	; Returns A = 1..5
	LD	B,A
	LD	A,4
	SUB	B
	JR	C,PDHR4_NUM
	CALL	EMIT_N_SPACES
PDHR4_NUM:
	POP	HL
	JP	PRINT_DEC_HL

COUNT_DEC_DIGITS:
	; Input: HL = unsigned 16-bit value, Output: A = digit count (1..5)
	LD	DE,10000
	OR	A
	SBC	HL,DE
	JR	NC,CDD_5
	ADD	HL,DE
	LD	DE,1000
	OR	A
	SBC	HL,DE
	JR	NC,CDD_4
	ADD	HL,DE
	LD	DE,100
	OR	A
	SBC	HL,DE
	JR	NC,CDD_3
	ADD	HL,DE
	LD	DE,10
	OR	A
	SBC	HL,DE
	JR	NC,CDD_2
	LD	A,1
	RET
CDD_5:	LD	A,5
	RET
CDD_4:	LD	A,4
	RET
CDD_3:	LD	A,3
	RET
CDD_2:	LD	A,2
	RET

PRINT_DEC_HL_CNT:
	; Print HL unpadded decimal and return digit count in A
	PUSH	HL
	CALL	COUNT_DEC_DIGITS
	POP	HL
	PUSH	AF
	CALL	PRINT_DEC_HL
	POP	AF
	RET

;------------------------------------------------------------------------------
; Phase 2G: Full-Screen Diff Keys Help Screen (Ctrl+K, mirrors HELP.OVL)
;------------------------------------------------------------------------------
DIFF_HELP_LINES		EQU	21

DO_DIFF_HELP:
	CALL	HOST_HIDE_CURSOR
	CALL	SET_INV_OFF
	LD	DE,STR_CLS_HOME
	CALL	HOST_PRINT

	; Vertical top padding: ((HOST_ROWS - 1) - DIFF_HELP_LINES) / 2
	LD	A,(HOST_ROWS)
	DEC	A
	SUB	DIFF_HELP_LINES
	JR	C,DDH_NO_TPAD
	JR	Z,DDH_NO_TPAD
	SRL	A
	JR	DDH_SET_TPAD
DDH_NO_TPAD:
	XOR	A
DDH_SET_TPAD:
	LD	(HELP_TOP_PAD),A

	; Horizontal left padding: (HOST_COLS - 80) / 2
	LD	A,(HOST_COLS)
	SUB	80
	JR	C,DDH_NO_LPAD
	JR	Z,DDH_NO_LPAD
	SRL	A
	JR	DDH_SET_LPAD
DDH_NO_LPAD:
	XOR	A
DDH_SET_LPAD:
	LD	(HELP_LEFT_PAD),A

	; 1. Top margin tilde lines
	LD	A,(HELP_TOP_PAD)
	OR	A
	JR	Z,DDH_TOP_DONE
	LD	B,A
DDH_TOP_LOOP:
	CALL	HELP_TILDE_CRLF
	DJNZ	DDH_TOP_LOOP
DDH_TOP_DONE:
	; 2. Top '=' rule, centered title, '=' rule
	LD	A,'='
	CALL	HELP_HR_CHAR
	LD	DE,STR_HELP_TITLE
	LD	C,47
	CALL	HELP_CENTER_LINE
	LD	A,'='
	CALL	HELP_HR_CHAR

	; 3. 16-line keybinding reference body
	LD	HL,STR_HELP_BODY
DDH_BODY_LINE:
	LD	A,(HL)
	CP	'$'
	JR	Z,DDH_BODY_DONE
	LD	A,'~'
	CALL	HOST_PUTC
	LD	A,(HELP_LEFT_PAD)
	CALL	EMIT_N_SPACES
DDH_BODY_CHAR:
	LD	A,(HL)
	INC	HL
	CALL	HOST_PUTC
	CP	10
	JR	NZ,DDH_BODY_CHAR
	JR	DDH_BODY_LINE

DDH_BODY_DONE:
	; 4. Bottom '-' rule & centered return prompt
	LD	A,'-'
	CALL	HELP_HR_CHAR
	LD	DE,STR_HELP_RET
	LD	C,34
	CALL	HELP_CENTER_LINE

	; 5. Bottom margin tilde lines
	LD	A,(HOST_ROWS)
	DEC	A
	LD	HL,HELP_TOP_PAD
	SUB	(HL)
	SUB	DIFF_HELP_LINES
	JR	C,DDH_BOT_DONE
	JR	Z,DDH_BOT_DONE
	LD	B,A
DDH_BOT_LOOP:
	CALL	HELP_TILDE_CRLF
	DJNZ	DDH_BOT_LOOP
DDH_BOT_DONE:
	; 6. Render restored Diff Status Bar on bottom row
	CALL	RENDER_DIFF_FOOTER

	; Wait for any key (drain multi-byte ESC sequences)
	CALL	HOST_GETKEY
	CP	27
	JR	NZ,DDH_EXIT
DDH_DRAIN_ESC:
	CALL	WAIT_AND_GET_KEY
	JR	NC,DDH_DRAIN_ESC
DDH_EXIT:
	CALL	SET_INV_OFF
	LD	DE,STR_CLS_HOME
	CALL	HOST_PRINT
	JP	VIEWPORT_REDRAW

HELP_TILDE_CRLF:
	LD	A,'~'
	CALL	HOST_PUTC
	LD	A,13
	CALL	HOST_PUTC
	LD	A,10
	CALL	HOST_PUTC
	RET

HELP_HR_CHAR:
	; Input: A = rule char ('=' or '-')
	PUSH	AF
	LD	A,'~'
	CALL	HOST_PUTC
	POP	AF
	LD	C,A
	LD	A,(HOST_COLS)
	DEC	A
	LD	B,A
HHC_LOOP:
	LD	A,C
	CALL	HOST_PUTC
	DJNZ	HHC_LOOP
	LD	A,13
	CALL	HOST_PUTC
	LD	A,10
	CALL	HOST_PUTC
	RET

HELP_CENTER_LINE:
	; Inputs: DE = '$'-terminated string, C = visible length
	LD	A,'~'
	CALL	HOST_PUTC
	LD	A,(HOST_COLS)
	DEC	A			; Exclude col 0 '~'
	SUB	C
	JR	C,HCL_PRINT
	SRL	A
	CALL	EMIT_N_SPACES
HCL_PRINT:
	CALL	HOST_PRINT
	LD	A,13
	CALL	HOST_PUTC
	LD	A,10
	CALL	HOST_PUTC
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
	LD	B,6
	LD	H,8
	LD	IX,STR_ABOUT_TBL
ABT_PRINT_LOOP:
	PUSH	BC
	LD	L,16
	CALL	HOST_LOCATE
	LD	E,(IX+0)
	LD	D,(IX+1)
	CALL	HOST_PRINT
	INC	IX
	INC	IX
	INC	H
	POP	BC
	DJNZ	ABT_PRINT_LOOP
	CALL	HOST_GETKEY		; Wait for key to dismiss
	CALL	HOST_REDRAW_BASE
	XOR	A			; A = 0 (Clean)
	AND	A			; CY = 0
	RET

STR_ABOUT_TBL:
	DW	STR_BOX_BORDER
	DW	STR_ABOUT_2
	DW	STR_BOX_BORDER
	DW	STR_ABOUT_4
	DW	STR_ABOUT_5
	DW	STR_BOX_BORDER

STR_ABOUT_2:
	DB	"|             ABOUT DIFF & MERGE PLUGIN          |", '$'
STR_ABOUT_4:
	DB	"| SE.COM Visual Diff & Interactive Merge v"
	INCLUDE	"ver_gen/ver_diff.inc"
	DB	" |", '$'
STR_ABOUT_5:
	DB	"| Press [C] in diff mode to copy hunk to Doc A.  |", '$'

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
	; Output: A = status byte (preserves HL)
	PUSH	HL
	CALL	GET_ALIGN_ENTRY_PTR
	LD	A,(HL)
	POP	HL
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

PRINT_CURSOR_ROW_AND_TOTAL:
	; Inputs: HL = 0-based cursor line index (or 0xFFFF if missing '~')
	;         DE = total lines in document
	PUSH	DE
	LD	A,H
	AND	L
	CP	0FFH
	JR	NZ,PCRAT_HAS_ROW
	LD	A,'-'
	CALL	HOST_PUTC
	JR	PCRAT_SLASH
PCRAT_HAS_ROW:
	INC	HL			; 1-based file row number
	CALL	PRINT_DEC_HL
PCRAT_SLASH:
	LD	A,'/'
	CALL	HOST_PUTC
	POP	HL			; HL = total lines
	CALL	PRINT_DEC_HL
	RET

PRINT_DEC_HL:
	; Print unpadded decimal number in HL (0..65535)
	LD	E,0			; Leading-zero suppression flag
	LD	BC,-10000
	CALL	PRINT_DEC_DIGIT
	LD	BC,-1000
	CALL	PRINT_DEC_DIGIT
	LD	BC,-100
	CALL	PRINT_DEC_DIGIT
	LD	BC,-10
	CALL	PRINT_DEC_DIGIT
	LD	A,L
	ADD	A,'0'
	CALL	HOST_PUTC
	RET

PRINT_DEC_DIGIT:
	LD	A,'0'-1
PDD_LOOP:
	INC	A
	ADD	HL,BC
	JR	C,PDD_LOOP
	SBC	HL,BC
	CP	'0'
	JR	NZ,PDD_EMIT
	LD	A,E
	OR	A
	RET	Z			; Suppress leading zero
	LD	A,'0'
PDD_EMIT:
	LD	E,1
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

HOST_CHECK_KEY:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_CHECK_KEY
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

HOST_SAVE_FILE:
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	PUSH	DE
	LD	DE,OFF_SAVE_FILE
	ADD	IX,DE
	POP	DE
	CALL	CALL_IX_VECTOR
	POP	IX
	RET

FORMAT_FCB_FILENAME:
	; Inputs: HL = Pointer to 36-byte CP/M FCB
	;         DE = Destination buffer for null-terminated string
	PUSH	HL
	INC	HL
	LD	A,(HL)
	POP	HL
	CP	' '
	JR	Z,FFF_UNTITLED
	OR	A
	JR	Z,FFF_UNTITLED

	; Check if byte 0 (drive) is specified (> 0)
	LD	A,(HL)
	OR	A
	JR	Z,FFF_NAME
	ADD	A,'A'-1
	LD	(DE),A
	INC	DE
	LD	A,':'
	LD	(DE),A
	INC	DE

FFF_NAME:
	PUSH	HL
	INC	HL
	LD	B,8
FFF_NAME_LOOP:
	LD	A,(HL)
	CP	' '
	JR	Z,FFF_EXT
	OR	A
	JR	Z,FFF_EXT
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	FFF_NAME_LOOP

FFF_EXT:
	POP	HL
	PUSH	HL
	LD	BC,9
	ADD	HL,BC
	LD	A,(HL)
	CP	' '
	JR	Z,FFF_DONE
	OR	A
	JR	Z,FFF_DONE

	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	B,3
FFF_EXT_LOOP:
	LD	A,(HL)
	CP	' '
	JR	Z,FFF_DONE
	OR	A
	JR	Z,FFF_DONE
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	FFF_EXT_LOOP

FFF_DONE:
	POP	HL
	XOR	A
	LD	(DE),A
	RET

FFF_UNTITLED:
	LD	HL,STR_UNTITLED
	CALL	STRCPY_DE_HL
	RET

STRCPY_DE_HL:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	RET	Z
	INC	HL
	INC	DE
	JR	STRCPY_DE_HL

PRINT_NULL_STR:
	LD	A,(DE)
	OR	A
	RET	Z
	CALL	HOST_PUTC
	INC	DE
	JR	PRINT_NULL_STR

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
STR_DIFF_TITLE_PREFIX:	DB	" [DIFF] ", '$'
STR_LBL_ACTIVE:		DB	": (Active, ", '$'
STR_LBL_TARGET:		DB	": (Target, ", '$'
STR_MID_SEP:		DB	"L) | ", '$'
STR_LBL_COMPARE:	DB	": (Comparison, ", '$'
STR_HEADER_END:		DB	"L) ", '$'
STR_UNTITLED:		DB	"(Untitled)", 0
STR_INS_FILLER:		DB	"+ ---", '$'
STR_DEL_FILLER:		DB	"- ---", '$'
STR_CLS_HOME:		DB	1BH, "[2J", 1BH, "[H", '$'
STR_SB_LEFT:		DB	"| ", '$'
STR_SB_SEP:		DB	" | ", '$'
STR_SB_80:		DB	" 80x24 | ", '$'
STR_SB_120:		DB	"120x40 | ", '$'
STR_SB_CPM:		DB	"CP/M  | ", '$'
STR_SB_HINT:		DB	"^K: Diff keys   | ", '$'
STR_SB_PAN:		DB	"[Pan +", '$'
STR_SB_LINE:		DB	"Line ", '$'
STR_SB_DASH4:		DB	"   -", '$'
STR_SB_COL:		DB	" Col ", '$'
STR_SB_RIGHT:		DB	" |", '$'
STR_HELP_TITLE:
	DB "SE.COM VISUAL DIFF & MERGE - KEYBOARD REFERENCE", '$'
STR_HELP_RET:
	DB "Press any key to return to diff...", '$'
STR_HELP_BODY:
	DB "  NAVIGATION                            "
	DB "HORIZONTAL SCROLL", 13, 10
	DB "  Up / Down, k / j : Move cursor row    "
	DB "Left / Right  : Pan viewport", 13, 10
	DB "  PgUp / PgDn      : Page up / down     "
	DB "Home          : First column", 13, 10
	DB "  ^B / ^F / Space  : Page up / down     "
	DB "End           : Last column", 13, 10
	DB "  ^T / g, ^G / G   : Top / Bottom       ", 13, 10
	DB "  n / ^N, p / ^P   : Next / Prev hunk   ", 13, 10
	DB 13, 10
	DB "  PANE & MERGE ACTIONS                  "
	DB "FILE & EXIT", 13, 10
	DB "  Tab, h / l       : Swap active pane   "
	DB "s / S         : Save active file", 13, 10
	DB "  Enter, c / m     : Copy/Del hunk      "
	DB "^K            : This help screen", 13, 10
	DB "                     into active pane   "
	DB "ESC           : Exit (save prompt)", 13, 10
	DB "                                        "
	DB "q / Q / ^C    : Quick exit", 13, 10
	DB 13, 10
	DB "  VISUAL INDICATORS", 13, 10
	DB "  =  Identical line   -  Active diff    "
	DB "+  Comparison diff", 13, 10
	DB "  ~  Missing line     <  Copy into A    "
	DB ">  Copy into B", 13, 10, '$'

;------------------------------------------------------------------------------
; Static Buffer & Variable Allocations
;------------------------------------------------------------------------------
HOST_API_PTR:		DW	0
HOST_COLS:		DB	80
HOST_ROWS:		DB	24
PANE_WIDTH:		DB	39
DOC_A_TOTAL_LINES:	DW	0
DOC_A_DIFF_LINES:	DW	0
DOC_B_TOTAL_LINES:	DW	0
DOC_B_STORAGE_USED:	DW	0
DOC_B_CUR_LINE_LEN:	DW	0
HASH_DOC_A_IDX:		DW	0
DIFF_ROW_LINE_A:	DW	0
DIFF_ROW_LINE_B:	DW	0
DOC_A_LINE_PTR:		DW	0
DOC_A_LINE_LEN:		DW	0
DOC_B_LINE_PTR:		DW	0
DOC_B_LINE_LEN:		DW	0
DIFF_CHAR_IDX:		DW	0
PANE_COLS_LEFT:		DB	0
CUR_INV_STATE:		DB	0
DIFF_TOTAL_ROWS:	DW	0
DIFF_HUNK_COUNT:	DW	0
DIFF_PTR_A:		DW	0
DIFF_PTR_B:		DW	0
LOOKAHEAD_CNT:		DW	0
TARGET_HASH:		DW	0
VIEW_TOP_ROW:		DW	0
VIEW_LEFT_COL:		DW	0
CUR_ALIGN_ROW:		DW	0
CURRENT_RENDER_ROW:	DW	0
CURRENT_ROW_STATUS:	DB	0
ACTIVE_PANE:		DB	0
DOC_MUTATED_FLAG:	DB	0
DOC_B_MUTATED_FLAG:	DB	0
DOC_B_TRUNCATED:	DB	0

; Upper Common RAM BDOS Pointers
COMMON_FCB_PTR:		DW	0
COMMON_DMA_PTR:		DW	0
SHIFT_P:		DW	0
SHIFT_K:		DW	0
SHIFT_B:		DW	0
NEW_LINE_OFF:		DW	0
NEW_LINE_LEN:		DB	0
NEW_LINE_HASH:		DW	0
SAVE_REC_NUM:		DW	0
SAVE_DMA_POS:		DB	0
HELP_TOP_PAD:		DB	0
HELP_LEFT_PAD:		DB	0
HDR_COLS_LEFT:		DB	0
DOC_B_FCB_COPY:		DS	12, 0
DOC_A_NAME_BUF:		DS	16, 0
DOC_B_NAME_BUF:		DS	16, 0

; Limits
MAX_DIFF_LINES		EQU	256	; Up to 256 lines per document
MAX_DIFF_ROWS		EQU	512	; Up to 512 aligned display rows
MAX_DOC_B_STORAGE	EQU	12288	; 12 KB storage for Document B lines

; Tables
DOC_A_HASHES:		DS	MAX_DIFF_LINES * 2, 0
DOC_B_HASHES:		DS	MAX_DIFF_LINES * 2, 0
DOC_B_LINE_OFFS:	DS	MAX_DIFF_LINES * 2, 0
DOC_B_LINE_LENS:	DS	MAX_DIFF_LINES, 0
DIFF_ALIGN_TABLE:	DS	MAX_DIFF_ROWS * 5, 0
DOC_B_STORAGE:		DS	MAX_DOC_B_STORAGE, 0
