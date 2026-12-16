;==============================================================================
; MARKDOWN.ASM - Markdown Viewer Plugin for SE.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format
;
; Renders active document in Markdown format in read-only mode with VT100
; styled typography (H1 inverse video, H2 bold, horizontal rules, blockquotes,
; lists, and code blocks). Navigation via Up/Down/PgUp/PgDn/Top/Bottom.
; Pressing Ctrl+P, ESC, or 'q' exits viewer mode and returns to normal editor.
;
; Entry:
;   IX = Pointer to PLUGIN_HOST_API vector (Upper Common RAM)
; Returns:
;   A  = 0 (Clean return - document unmodified)
;   CY = 0 (Success)
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Jump Table (Plugin ABI Vector Table)
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_MD_EXECUTE		; +0: Action 0 (Main Execution)
	JP	DO_MD_ABOUT		; +3: Action 1 (About Screen)
	SCF				; +6: Action 2 (Config - Not Supported)
	RET
	NOP

;------------------------------------------------------------------------------
; Action 0: Main Execution - Markdown Reader Mode
;------------------------------------------------------------------------------
DO_MD_EXECUTE:
	; Verify Host API Magic "SE" (support either IX or IY)
	LD	A,(IX+0)
	CP	'S'
	JR	Z,EXEC_API_OK
	PUSH	IY
	POP	IX
	LD	A,(IX+0)
	CP	'S'
	JP	NZ,INIT_ERR
EXEC_API_OK:
	LD	A,(IX+1)
	CP	'E'
	JP	NZ,INIT_ERR

	; Cache pointer to Host API table
	PUSH	IX
	POP	HL
	LD	(HOST_API_PTR),HL

	; Cache pointer to ACTIVE_LINE_BUF (HOST_API + 4)
	LD	L,(IX+4)
	LD	H,(IX+5)
	LD	(HOST_LINE_BUF_PTR),HL

	; Screen geometry from Host API (+14 cols, +16 rows)
	LD	A,(IX+14)
	OR	A
	JR	NZ,COLS_OK
	LD	A,80			; Default 80 cols
COLS_OK:
	LD	(HOST_COLS),A

	LD	A,(IX+16)
	OR	A
	JR	NZ,ROWS_OK
	LD	A,24			; Default 24 rows
ROWS_OK:
	LD	(HOST_ROWS),A

	; Calculate derived geometry variables:
	; SEP_ROW = HOST_ROWS - 1 (blank separator row)
	; VIEWPORT_ROWS = HOST_ROWS - 2 (text display rows)
	; MAX_LINE_COLS = HOST_COLS - 1 (maximum characters per line)
	DEC	A
	LD	(SEP_ROW),A
	DEC	A
	LD	(VIEWPORT_ROWS),A

	LD	A,(HOST_COLS)
	DEC	A
	LD	(MAX_LINE_COLS),A

	; Hide cursor during viewer navigation
	CALL	CALL_HOST_HIDE_CUR

	; Initialize viewport state
	LD	HL,0
	LD	(TOP_VISIBLE_ROW),HL
	LD	(CACHE_FENCE_ROW),HL
	XOR	A
	LD	(CACHE_FENCE_STATE),A
	LD	(IS_SAVING_RENDERED),A

	; Read document filename from Host API (HOST_API + 89)
	CALL	INIT_DOCUMENT_FILENAME

	; Resolve Common RAM BDOS buffers from Host API (+94, +96)
	CALL	INIT_BDOS_HOST_BUFFERS

	; Reset horizontal viewport column and clipping flags
	XOR	A
	LD	(VIEW_LEFT_COL),A
	LD	(LINE_VIS_COL),A
	LD	(LINE_VIS_COL_DISABLE),A

	; Save current document row from host (IX+8) as start position
	LD	L,(IX+8)
	LD	H,(IX+9)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = current host document row
	LD	(ORIGINAL_DOC_ROW),DE
	LD	(TOP_VISIBLE_ROW),DE

MD_VIEW_LOOP:
	; Clamp TOP_VISIBLE_ROW <= (DOC_TOTAL_LINES - 1)
	CALL	CLAMP_VIEWPORT

	; Render visible rows of markdown
	CALL	RENDER_MD_VIEWPORT

	; Render custom markdown status bar on bottom row
	CALL	RENDER_MD_STATUS_BAR

MD_KEY_WAIT:
	; Get key via HOST_GET_KEY (IX+30)
	CALL	CALL_HOST_GETKEY

	; 1. Ctrl+P (16 / 0x10): Toggle Exit
	CP	16
	JP	Z,MD_EXIT_VIEWER

	; Ctrl+Q (17 / 0x11): Exit Editor
	CP	17
	JP	Z,MD_EXIT_QUIT

	; Ctrl+K (11 / 0x0B): Help Screen
	CP	11
	JP	Z,MD_SHOW_HELP

	; Ctrl+S (19 / 0x13): Save Rendered Text
	CP	19
	JP	Z,MD_DO_SAVE

	; 2. ESC (27 / 0x1B): Check for VT100 sequence or standalone exit
	CP	27
	JP	Z,MD_HANDLE_ESC

	; 3. 'q' or 'Q': Exit
	CP	'q'
	JP	Z,MD_EXIT_VIEWER
	CP	'Q'
	JP	Z,MD_EXIT_VIEWER

	; 4. Navigation: Enter (13 / 0x0D): Scroll down 1 line
	CP	13
	JP	Z,MD_NAV_DOWN

	; 5. Navigation: PgUp / Ctrl+U (21 / 0x15)
	CP	21
	JP	Z,MD_NAV_PGUP

	; 6. Navigation: PgDn / Ctrl+V (22 / 0x16)
	CP	22
	JP	Z,MD_NAV_PGDN

	; 7. Navigation: Start of line / Ctrl+A (1 / 0x01)
	CP	1
	JP	Z,MD_NAV_LINE_START

	; 8. Navigation: End of line / Ctrl+E (5 / 0x05)
	CP	5
	JP	Z,MD_NAV_LINE_END

	; 9. Navigation: Top of file / Ctrl+T (20 / 0x14)
	CP	20
	JP	Z,MD_NAV_TOP

	; 10. Navigation: Bottom of file / Ctrl+G (7 / 0x07)
	CP	7
	JP	Z,MD_NAV_BOTTOM

	; Unhandled key: loop back
	JP	MD_KEY_WAIT

;------------------------------------------------------------------------------
; ESC / VT100 Sequence Handler
;------------------------------------------------------------------------------
MD_HANDLE_ESC:
	; Wait for trailing byte with timeout loop (~15-20ms debounce)
	LD	BC,5000			; 5000 loops matches ESC_TIMEOUT_LOOPS
MD_WAIT_ESC_BYTE:
	CALL	CALL_HOST_CHECK_KEY
	JR	NZ,MD_GOT_ESC_BYTE
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,MD_WAIT_ESC_BYTE
	; Timeout: Standalone ESC key pressed -> exit viewer
	JP	MD_EXIT_VIEWER

MD_GOT_ESC_BYTE:
	CALL	CALL_HOST_GETKEY	; Read second byte ('[' or 'O')
	CP	'['
	JR	Z,MD_HANDLE_CSI
	CP	'O'
	JR	Z,MD_HANDLE_SS3
	JP	MD_EXIT_VIEWER		; Unrecognized escape -> exit

MD_HANDLE_SS3:
	CALL	CALL_HOST_GETKEY
	CP	'A'			; Up Arrow
	JP	Z,MD_NAV_UP
	CP	'B'			; Down Arrow
	JP	Z,MD_NAV_DOWN
	CP	'C'			; Right Arrow
	JP	Z,MD_NAV_RIGHT
	CP	'D'			; Left Arrow
	JP	Z,MD_NAV_LEFT
	CP	'H'			; SS3 H = Home (Start of line)
	JP	Z,MD_NAV_LINE_START
	CP	'F'			; SS3 F = End (End of line)
	JP	Z,MD_NAV_LINE_END
	JP	MD_KEY_WAIT

MD_HANDLE_CSI:
	CALL	CALL_HOST_GETKEY
	CP	'A'			; Up Arrow
	JP	Z,MD_NAV_UP
	CP	'B'			; Down Arrow
	JP	Z,MD_NAV_DOWN
	CP	'C'			; Right Arrow
	JP	Z,MD_NAV_RIGHT
	CP	'D'			; Left Arrow
	JP	Z,MD_NAV_LEFT
	CP	'H'			; Home (Start of line)
	JP	Z,MD_NAV_LINE_START
	CP	'F'			; End (End of line)
	JP	Z,MD_NAV_LINE_END
	CP	'5'			; PgUp prefix (ESC [ 5 ~)
	JR	Z,MD_READ_TILDE_PGUP
	CP	'6'			; PgDn prefix (ESC [ 6 ~)
	JR	Z,MD_READ_TILDE_PGDN
	CP	'1'			; Home / Ctrl+Home prefix
	JR	Z,MD_READ_CSI_1
	CP	'4'			; End / Ctrl+End prefix
	JR	Z,MD_READ_CSI_4
	CP	'7'			; rxvt Home / Ctrl+Home prefix
	JR	Z,MD_READ_CSI_7
	CP	'8'			; rxvt End / Ctrl+End prefix
	JR	Z,MD_READ_CSI_8
	JP	MD_KEY_WAIT

MD_READ_TILDE_PGUP:
	CALL	CALL_HOST_GETKEY	; Consume '~'
	JP	MD_NAV_PGUP

MD_READ_TILDE_PGDN:
	CALL	CALL_HOST_GETKEY	; Consume '~'
	JP	MD_NAV_PGDN

MD_READ_CSI_1:
	CALL	CALL_HOST_GETKEY
	CP	'~'
	JP	Z,MD_NAV_LINE_START	; ESC [ 1 ~ -> Home (Start of line)
	CP	';'
	JP	NZ,MD_KEY_WAIT
	CALL	CALL_HOST_GETKEY	; Modifier digit (e.g. '5')
	CALL	CALL_HOST_GETKEY	; Terminating char
	CP	'H'
	JP	Z,MD_NAV_TOP		; ESC [ 1 ; 5 H -> Ctrl+Home
	CP	'~'
	JP	Z,MD_NAV_TOP		; ESC [ 1 ; 5 ~ -> Ctrl+Home
	CP	'F'
	JP	Z,MD_NAV_BOTTOM		; ESC [ 1 ; 5 F -> Ctrl+End
	JP	MD_KEY_WAIT

MD_READ_CSI_4:
	CALL	CALL_HOST_GETKEY
	CP	'~'
	JP	Z,MD_NAV_LINE_END	; ESC [ 4 ~ -> End (End of line)
	CP	';'
	JP	NZ,MD_KEY_WAIT
	CALL	CALL_HOST_GETKEY	; Modifier digit (e.g. '5')
	CALL	CALL_HOST_GETKEY	; Terminating char
	CP	'F'
	JP	Z,MD_NAV_BOTTOM		; ESC [ 4 ; 5 F -> Ctrl+End
	CP	'~'
	JP	Z,MD_NAV_BOTTOM		; ESC [ 4 ; 5 ~ -> Ctrl+End
	CP	'H'
	JP	Z,MD_NAV_TOP		; ESC [ 4 ; 5 H -> Ctrl+Home
	JP	MD_KEY_WAIT

MD_READ_CSI_7:
	CALL	CALL_HOST_GETKEY
	CP	'~'
	JP	Z,MD_NAV_LINE_START	; ESC [ 7 ~ -> Home (Start of line)
	CP	'^'
	JP	Z,MD_NAV_TOP		; ESC [ 7 ^ -> rxvt Ctrl+Home
	JP	MD_KEY_WAIT

MD_READ_CSI_8:
	CALL	CALL_HOST_GETKEY
	CP	'~'
	JP	Z,MD_NAV_LINE_END	; ESC [ 8 ~ -> End (End of line)
	CP	'^'
	JP	Z,MD_NAV_BOTTOM		; ESC [ 8 ^ -> rxvt Ctrl+End
	JP	MD_KEY_WAIT

;------------------------------------------------------------------------------
; Viewport Navigation Handlers
;------------------------------------------------------------------------------
MD_NAV_UP:
	LD	HL,(TOP_VISIBLE_ROW)
	LD	A,H
	OR	L
	JP	Z,MD_KEY_WAIT		; Already at row 0
	DEC	HL
	LD	(TOP_VISIBLE_ROW),HL
	JP	MD_VIEW_LOOP

MD_NAV_DOWN:
	LD	HL,(TOP_VISIBLE_ROW)
	INC	HL
	LD	(TOP_VISIBLE_ROW),HL
	JP	MD_VIEW_LOOP

MD_NAV_PGUP:
	LD	HL,(TOP_VISIBLE_ROW)
	LD	A,(VIEWPORT_ROWS)
	LD	C,A
	LD	B,0
	OR	A
	SBC	HL,BC
	JR	NC,PGUP_STORE
	LD	HL,0
PGUP_STORE:
	LD	(TOP_VISIBLE_ROW),HL
	JP	MD_VIEW_LOOP

MD_NAV_PGDN:
	LD	HL,(TOP_VISIBLE_ROW)
	LD	A,(VIEWPORT_ROWS)
	LD	C,A
	LD	B,0
	ADD	HL,BC
	LD	(TOP_VISIBLE_ROW),HL
	JP	MD_VIEW_LOOP

MD_NAV_TOP:
	LD	HL,0
	LD	(TOP_VISIBLE_ROW),HL
	XOR	A
	LD	(VIEW_LEFT_COL),A
	JP	MD_VIEW_LOOP

MD_NAV_BOTTOM:
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	A,D
	OR	E
	JP	Z,MD_NAV_TOP
	LD	HL,DE
	LD	A,(VIEWPORT_ROWS)
	LD	C,A
	LD	B,0
	OR	A
	SBC	HL,BC
	JR	NC,BOTTOM_STORE
	LD	HL,0
BOTTOM_STORE:
	LD	(TOP_VISIBLE_ROW),HL
	XOR	A
	LD	(VIEW_LEFT_COL),A
	JP	MD_VIEW_LOOP

MD_NAV_LINE_START:
	LD	A,(VIEW_LEFT_COL)
	OR	A
	JP	Z,MD_KEY_WAIT		; Already at Col 0
	XOR	A
	LD	(VIEW_LEFT_COL),A
	JP	MD_VIEW_LOOP

MD_NAV_LINE_END:
	LD	A,(VIEW_LEFT_COL)
	CP	40
	JP	Z,MD_KEY_WAIT		; Already panned to Col 40
	LD	A,40
	LD	(VIEW_LEFT_COL),A
	JP	MD_VIEW_LOOP

MD_NAV_LEFT:
	LD	A,(VIEW_LEFT_COL)
	OR	A
	JP	Z,MD_KEY_WAIT		; Already at Col 0
	SUB	8
	JR	NC,MNL_STORE
	XOR	A
MNL_STORE:
	LD	(VIEW_LEFT_COL),A
	JP	MD_VIEW_LOOP

MD_NAV_RIGHT:
	LD	A,(VIEW_LEFT_COL)
	CP	80
	JP	NC,MD_KEY_WAIT		; Clamped at 80
	ADD	A,8
	LD	(VIEW_LEFT_COL),A
	JP	MD_VIEW_LOOP

;------------------------------------------------------------------------------
; CLAMP_VIEWPORT: Ensure TOP_VISIBLE_ROW is in valid bounds [0 .. MAX_TOP]
; Where MAX_TOP = max(0, DOC_TOTAL_LINES - VIEWPORT_ROWS)
;------------------------------------------------------------------------------
CLAMP_VIEWPORT:
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	A,D
	OR	E
	JR	Z,CLAMP_ZERO

	; Check if DE <= VIEWPORT_ROWS
	LD	A,(VIEWPORT_ROWS)
	LD	L,A
	LD	H,0
	CALL	CMP_DE_HL		; DE < VIEWPORT_ROWS?
	JR	C,CLAMP_ZERO
	JR	Z,CLAMP_ZERO

	; DE > VIEWPORT_ROWS: MAX_TOP = DE - VIEWPORT_ROWS
	EX	DE,HL			; HL = total lines, DE = VIEWPORT_ROWS
	OR	A
	SBC	HL,DE			; HL = MAX_TOP
	EX	DE,HL			; DE = MAX_TOP

	; Check if TOP_VISIBLE_ROW > MAX_TOP
	LD	HL,(TOP_VISIBLE_ROW)
	CALL	CMP_HL_DE		; HL <= MAX_TOP?
	RET	C
	RET	Z

	; TOP_VISIBLE_ROW > MAX_TOP: Clamp to MAX_TOP
	LD	(TOP_VISIBLE_ROW),DE
	RET

CLAMP_ZERO:
	LD	HL,0
	LD	(TOP_VISIBLE_ROW),HL
	RET

;------------------------------------------------------------------------------
; Exit Viewer Mode Cleanly
;------------------------------------------------------------------------------
MD_EXIT_VIEWER:
	CALL	CALL_HOST_SHOW_CUR
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	; Restore original document line in host
	LD	HL,(ORIGINAL_DOC_ROW)
	CALL	CALL_HOST_CHECKOUT
	XOR	A			; A = 0: Clean return (unmodified doc)
	RET

;------------------------------------------------------------------------------
; Exit SE Editor Directly (Ctrl+Q)
; Returns A = 17 (KEY_CTRL_Q) to trigger clean editor termination or save prompt
;------------------------------------------------------------------------------
MD_EXIT_QUIT:
	CALL	CALL_HOST_SHOW_CUR
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	LD	HL,(ORIGINAL_DOC_ROW)
	CALL	CALL_HOST_CHECKOUT
	LD	A,17			; Return code 17: KEY_CTRL_Q
	RET

INIT_ERR:
	LD	A,0FFH
	SCF
	RET

;------------------------------------------------------------------------------
; CHECK_LINE_IS_FENCE: Check if line in ACTIVE_LINE_BUF is a code fence (```)
; Input: BC = line length, HL = buffer pointer
; Output: CY = 1 if code fence, CY = 0 if not
; Preserves: HL, BC, DE
;------------------------------------------------------------------------------
CHECK_LINE_IS_FENCE:
	PUSH	HL
	PUSH	BC
	; Skip optional leading spaces (up to 3 spaces per markdown spec)
CLIF_SKIP_SPACE:
	LD	A,B
	OR	C
	JR	Z,CLIF_FAIL
	LD	A,(HL)
	CP	' '
	JR	NZ,CLIF_CHECK_BACKTICK
	INC	HL
	DEC	BC
	JR	CLIF_SKIP_SPACE

CLIF_CHECK_BACKTICK:
	; Require at least 3 characters remaining
	LD	A,B
	OR	A
	JR	NZ,CLIF_LEN_OK
	LD	A,C
	CP	3
	JR	C,CLIF_FAIL

CLIF_LEN_OK:
	LD	A,(HL)
	CP	'`'
	JR	NZ,CLIF_FAIL
	INC	HL
	LD	A,(HL)
	CP	'`'
	JR	NZ,CLIF_FAIL
	INC	HL
	LD	A,(HL)
	CP	'`'
	JR	NZ,CLIF_FAIL
	POP	BC
	POP	HL
	SCF
	RET

CLIF_FAIL:
	POP	BC
	POP	HL
	OR	A			; Clear Carry
	RET

;------------------------------------------------------------------------------
; SYNC_CODE_BLOCK_STATE: Synchronize IN_CODE_BLOCK for TOP_VISIBLE_ROW
; Uses CACHE_FENCE_ROW / CACHE_FENCE_STATE to minimize line checkouts.
;------------------------------------------------------------------------------
SYNC_CODE_BLOCK_STATE:
	LD	HL,(TOP_VISIBLE_ROW)
	LD	A,H
	OR	L
	JR	NZ,SCBS_CHECK_CACHE
	; TOP_VISIBLE_ROW == 0: always reset to outside
	LD	(CACHE_FENCE_ROW),HL
	XOR	A
	LD	(CACHE_FENCE_STATE),A
	LD	(IN_CODE_BLOCK),A
	RET

SCBS_CHECK_CACHE:
	; Compare TOP_VISIBLE_ROW with CACHE_FENCE_ROW
	LD	DE,(CACHE_FENCE_ROW)
	; Check if TOP_VISIBLE_ROW == CACHE_FENCE_ROW
	LD	A,H
	CP	D
	JR	NZ,SCBS_NOT_EQUAL
	LD	A,L
	CP	E
	JP	Z,SCBS_DONE

SCBS_NOT_EQUAL:
	; Check if TOP_VISIBLE_ROW == CACHE_FENCE_ROW - 1 (scrolled up 1 line)
	PUSH	DE			; Save CACHE_FENCE_ROW
	DEC	DE
	LD	A,H
	CP	D
	JR	NZ,SCBS_NOT_MINUS_ONE
	LD	A,L
	CP	E
	JR	NZ,SCBS_NOT_MINUS_ONE
	POP	DE			; Discard saved DE
	; Single line scrolled UP: check line TOP_VISIBLE_ROW
	CALL	CALL_HOST_CHECKOUT	; Checkout row HL (TOP_VISIBLE_ROW)
	LD	HL,(HOST_LINE_BUF_PTR)
	CALL	CHECK_LINE_IS_FENCE
	JR	NC,SCBS_STORE_DEC_CACHE
	; Toggle state
	LD	A,(CACHE_FENCE_STATE)
	XOR	1
	LD	(CACHE_FENCE_STATE),A
SCBS_STORE_DEC_CACHE:
	LD	HL,(TOP_VISIBLE_ROW)
	LD	(CACHE_FENCE_ROW),HL
	JP	SCBS_DONE

SCBS_NOT_MINUS_ONE:
	POP	DE			; Restore CACHE_FENCE_ROW
	; Check if TOP_VISIBLE_ROW < CACHE_FENCE_ROW (jumped backwards)
	CALL	CMP_HL_DE		; HL < DE?
	JR	NC,SCBS_SCAN_FORWARD
	; Jumped backwards: reset cache to 0 and scan forward from 0
	LD	DE,0
	LD	(CACHE_FENCE_ROW),DE
	XOR	A
	LD	(CACHE_FENCE_STATE),A

SCBS_SCAN_FORWARD:
	; Loop: scan from CACHE_FENCE_ROW up to TOP_VISIBLE_ROW - 1
	; DE = current scan row (starts at CACHE_FENCE_ROW)
	LD	DE,(CACHE_FENCE_ROW)
SCBS_FWD_LOOP:
	LD	HL,(TOP_VISIBLE_ROW)
	; Check if DE == TOP_VISIBLE_ROW
	LD	A,D
	CP	H
	JR	NZ,SCBS_DO_CHECKOUT
	LD	A,E
	CP	L
	JR	Z,SCBS_FWD_DONE

SCBS_DO_CHECKOUT:
	PUSH	DE
	EX	DE,HL			; HL = target scan row
	CALL	CALL_HOST_CHECKOUT	; Populates ACTIVE_LINE_BUF, BC = len
	LD	HL,(HOST_LINE_BUF_PTR)
	CALL	CHECK_LINE_IS_FENCE
	JR	NC,SCBS_ADVANCE_SCAN
	; Toggle fence state
	LD	A,(CACHE_FENCE_STATE)
	XOR	1
	LD	(CACHE_FENCE_STATE),A
SCBS_ADVANCE_SCAN:
	POP	DE
	INC	DE
	LD	(CACHE_FENCE_ROW),DE
	JR	SCBS_FWD_LOOP

SCBS_FWD_DONE:
SCBS_DONE:
	LD	A,(CACHE_FENCE_STATE)
	LD	(IN_CODE_BLOCK),A
	RET

;------------------------------------------------------------------------------
; RENDER_MD_VIEWPORT: Render display lines (Screen Rows 1..VIEWPORT_ROWS)
;------------------------------------------------------------------------------
RENDER_MD_VIEWPORT:
	CALL	SYNC_CODE_BLOCK_STATE
	LD	A,1
	LD	(CURRENT_SCREEN_ROW),A

VIEWPORT_ROW_LOOP:
	; doc row = TOP_VISIBLE_ROW + (CURRENT_SCREEN_ROW - 1)
	LD	A,(CURRENT_SCREEN_ROW)
	DEC	A
	LD	C,A
	LD	B,0
	LD	HL,(TOP_VISIBLE_ROW)
	ADD	HL,BC			; HL = target doc row
	LD	(CURRENT_DOC_ROW),HL

	; Locate cursor at start of line: Row = CURRENT_SCREEN_ROW, Col = 1
	LD	A,(CURRENT_SCREEN_ROW)
	LD	H,A
	LD	L,1
	CALL	CALL_HOST_LOCATE

	XOR	A
	LD	(LINE_VIS_COL),A	; Reset visual column counter for row

	; Check if CURRENT_DOC_ROW < DOC_TOTAL_LINES
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	HL,(CURRENT_DOC_ROW)
	CALL	CMP_HL_DE
	JR	C,RENDER_EXISTING_ROW

	; Beyond document end: render '~' and clear to EOL
	LD	A,'~'
	CALL	CALL_HOST_PUTC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	JR	VIEWPORT_NEXT_ROW

RENDER_EXISTING_ROW:
	; Checkout line into ACTIVE_LINE_BUF via HOST_CHECKOUT_LINE (IX+18)
	LD	HL,(CURRENT_DOC_ROW)
	CALL	CALL_HOST_CHECKOUT	; Returns BC = line length
	CALL	PARSE_AND_RENDER_MD_LINE

VIEWPORT_NEXT_ROW:
	; Advance to next screen row
	LD	A,(CURRENT_SCREEN_ROW)
	LD	HL,VIEWPORT_ROWS
	CP	(HL)
	JR	NC,VIEWPORT_ROWS_DONE
	INC	A
	LD	(CURRENT_SCREEN_ROW),A
	JP	VIEWPORT_ROW_LOOP

VIEWPORT_ROWS_DONE:
	; Clear separator row (row SEP_ROW)
	LD	A,(SEP_ROW)
	LD	H,A
	LD	L,1
	CALL	CALL_HOST_LOCATE
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

;------------------------------------------------------------------------------
; PARSE_AND_RENDER_MD_LINE: Format and print a single markdown line
; Entry:
;   ACTIVE_LINE_BUF contains line text, BC = length
;------------------------------------------------------------------------------
PARSE_AND_RENDER_MD_LINE:
	XOR	A
	LD	(BASE_STYLE_PTR),A
	LD	(BASE_STYLE_PTR+1),A
	; If line length is 0, output blank padded row
	LD	A,B
	OR	C
	JR	NZ,PML_NOT_EMPTY
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

PML_NOT_EMPTY:
	; Fetch pointer to ACTIVE_LINE_BUF
	LD	HL,(HOST_LINE_BUF_PTR)

	; 1. Check for Code Block Fence: ```
	CALL	CHECK_LINE_IS_FENCE
	JR	NC,CHECK_HEADING
	; Code fence detected! Toggle in_code state and render rule
	LD	A,(IN_CODE_BLOCK)
	XOR	1
	LD	(IN_CODE_BLOCK),A
	CALL	RENDER_CODE_FENCE_RULE
	RET

CHECK_HEADING:
	LD	HL,(HOST_LINE_BUF_PTR)
	; If inside code block, print raw with dim/indented style
	LD	A,(IN_CODE_BLOCK)
	OR	A
	JR	Z,NOT_IN_CODE
	; Inside code block: indent 2 spaces and print raw
	LD	DE,STR_CODE_INDENT
	CALL	EMIT_PREFIX_STR
	CALL	PRINT_ACTIVE_LINE_SAFE
	RET

NOT_IN_CODE:
	; 2. Check for Horizontal Rule: "---" or "***"
	LD	A,C
	CP	3
	JR	C,NOT_HRULE
	LD	A,(HL)
	CP	'-'
	JR	Z,TEST_HRULE_DASH
	CP	'*'
	JR	Z,TEST_HRULE_STAR
	JR	NOT_HRULE

TEST_HRULE_DASH:
	INC	HL
	LD	A,(HL)
	CP	'-'
	JR	NZ,NOT_HRULE_RESET
	INC	HL
	LD	A,(HL)
	CP	'-'
	JR	NZ,NOT_HRULE_RESET
	CALL	RENDER_HRULE
	RET

TEST_HRULE_STAR:
	INC	HL
	LD	A,(HL)
	CP	'*'
	JR	NZ,NOT_HRULE_RESET
	INC	HL
	LD	A,(HL)
	CP	'*'
	JR	NZ,NOT_HRULE_RESET
	CALL	RENDER_HRULE
	RET

NOT_HRULE_RESET:
	LD	HL,(HOST_LINE_BUF_PTR)

NOT_HRULE:
	; 3. Check for Headings: '#' (Levels 1 to 6)
	LD	A,(HL)
	CP	'#'
	JP	NZ,CHECK_QUOTE

	; Count and strip all leading '#' characters
	LD	D,0			; D = heading level
PML_COUNT_HASH:
	INC	D
	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JR	Z,PML_EMPTY_HEADING
	LD	A,(HL)
	CP	'#'
	JR	NZ,PML_HASH_COUNTED
	; Cap heading level counter at 6
	LD	A,D
	CP	6
	JR	NC,PML_SKIP_EXTRA_HASH
	JR	PML_COUNT_HASH

PML_SKIP_EXTRA_HASH:
	; More than 6 hashes: continue consuming extra hashes
	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JR	Z,PML_EMPTY_HEADING
	LD	A,(HL)
	CP	'#'
	JR	Z,PML_SKIP_EXTRA_HASH

PML_HASH_COUNTED:
	; Skip whitespace after '#' (spaces and tabs)
PML_SKIP_HASH_SPACES:
	LD	A,(HL)
	CP	' '
	JR	Z,PML_EAT_HASH_SPACE
	CP	9			; Tab
	JR	NZ,PML_RENDER_HEADING
PML_EAT_HASH_SPACE:
	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,PML_SKIP_HASH_SPACES

PML_EMPTY_HEADING:
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

PML_RENDER_HEADING:
	; Check if any characters remain after spaces
	LD	A,B
	OR	C
	JR	Z,PML_EMPTY_HEADING
	LD	A,(HL)
	CP	13
	JR	Z,PML_EMPTY_HEADING
	CP	10
	JR	Z,PML_EMPTY_HEADING

	; D = heading level (1 to 6)
	LD	A,D
	DEC	A
	JR	Z,PML_DO_H1		; Level 1: Inverse banner
	DEC	A
	JR	Z,PML_DO_H2		; Level 2: Bold Underline
	DEC	A
	JR	Z,PML_DO_H3		; Level 3: Bold
	DEC	A
	JR	Z,PML_DO_H4		; Level 4: Bold
	; Level 5 & 6: Underline
	LD	DE,STR_ANSI_UNDERLINE
	JR	PML_PRINT_WITH_DE

PML_DO_H3:
PML_DO_H4:
	LD	DE,STR_ANSI_BOLD
	JR	PML_PRINT_WITH_DE

PML_DO_H2:
	LD	DE,STR_ANSI_BOLD_UNDER

PML_PRINT_WITH_DE:
	LD	(BASE_STYLE_PTR),DE
	CALL	CALL_HOST_PRINT
	CALL	PRINT_STRING_BC
	XOR	A
	LD	(BASE_STYLE_PTR),A
	LD	(BASE_STYLE_PTR+1),A
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

PML_DO_H1:
	; Heading Level 1 (#) - Inverse Video Full Bar
	LD	DE,STR_ANSI_INVERSE
	LD	(BASE_STYLE_PTR),DE
	CALL	CALL_HOST_PRINT
	LD	A,' '
	CALL	CALL_HOST_PUTC
	CALL	PRINT_STRING_BC
	LD	A,' '
	CALL	CALL_HOST_PUTC
	XOR	A
	LD	(BASE_STYLE_PTR),A
	LD	(BASE_STYLE_PTR+1),A
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

CHECK_QUOTE:
	; 4. Check for Blockquote: '>'
	CP	'>'
	JR	NZ,CHECK_LIST
	INC	HL
	DEC	BC
	; Skip space if present
	LD	A,B
	OR	C
	JR	Z,CQ_PRINT
	LD	A,(HL)
	CP	' '
	JR	NZ,CQ_PRINT
	INC	HL
	DEC	BC
CQ_PRINT:
	LD	DE,STR_QUOTE_PREFIX
	CALL	EMIT_PREFIX_STR
	CALL	PRINT_STRING_BC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

CHECK_LIST:
	; 5. Check for List Item: '- ' or '* ' or '+ '
	LD	A,C
	CP	2
	JR	C,CHECK_TABLE_LINE
	LD	A,(HL)
	CP	'-'
	JR	Z,TEST_LIST_SPACE
	CP	'*'
	JR	Z,TEST_LIST_SPACE
	CP	'+'
	JR	Z,TEST_LIST_SPACE
	JP	CHECK_TABLE_LINE

TEST_LIST_SPACE:
	INC	HL
	LD	A,(HL)
	CP	' '
	JR	NZ,PRINT_RAW_LINE_RESET
	INC	HL
	DEC	BC
	DEC	BC
	; Output clean bullet dot '  * '
	LD	DE,STR_BULLET_PREFIX
	CALL	EMIT_PREFIX_STR
	CALL	PRINT_STRING_BC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

PRINT_RAW_LINE_RESET:
	LD	HL,(HOST_LINE_BUF_PTR)

;------------------------------------------------------------------------------
; Markdown Table Formatting Module (GFM Extension)
; Aligns columns into clean rectangular grids with headers and dividers.
;------------------------------------------------------------------------------
CHECK_TABLE_LINE:
	LD	HL,(HOST_LINE_BUF_PTR)
	PUSH	BC
CTL_SKIP_SP:
	LD	A,B
	OR	C
	JR	Z,CTL_NOT_TABLE
	LD	A,(HL)
	CP	' '
	JR	NZ,CTL_CHECK_PIPE
	INC	HL
	DEC	BC
	JR	CTL_SKIP_SP

CTL_CHECK_PIPE:
	CP	'|'
	JR	NZ,CTL_NOT_TABLE

	; Check if there is at least one more '|' in the line
	PUSH	HL
	PUSH	BC
	INC	HL
	DEC	BC
CTL_FIND_SECOND_PIPE:
	LD	A,B
	OR	C
	JR	Z,CTL_SECOND_FAIL
	LD	A,(HL)
	CP	'|'
	JR	Z,CTL_SECOND_FOUND
	INC	HL
	DEC	BC
	JR	CTL_FIND_SECOND_PIPE

CTL_SECOND_FAIL:
	POP	BC
	POP	HL
CTL_NOT_TABLE:
	POP	BC
	XOR	A
	LD	(LAST_LINE_WAS_TABLE),A
	JP	PRINT_RAW_LINE

CTL_SECOND_FOUND:
	POP	BC
	POP	HL
	POP	BC			; BC = original line length

	; Scan line to see if it is a delimiter row
	LD	HL,(HOST_LINE_BUF_PTR)
	PUSH	BC
	LD	D,0			; D = count of '-' characters
CTL_DELIM_SCAN:
	LD	A,B
	OR	C
	JR	Z,CTL_DELIM_END
	LD	A,(HL)
	CP	13
	JR	Z,CTL_DELIM_END
	CP	10
	JR	Z,CTL_DELIM_END
	OR	A
	JR	Z,CTL_DELIM_END
	CP	' '
	JR	Z,CTL_DELIM_NEXT
	CP	'|'
	JR	Z,CTL_DELIM_NEXT
	CP	':'
	JR	Z,CTL_DELIM_NEXT
	CP	'-'
	JR	NZ,CTL_NOT_DELIM
	INC	D			; Found '-'
CTL_DELIM_NEXT:
	INC	HL
	DEC	BC
	JR	CTL_DELIM_SCAN

CTL_NOT_DELIM:
	POP	BC
	JR	CTL_PROCESS_ROW

CTL_DELIM_END:
	POP	BC
	LD	A,D
	OR	A
	JR	Z,CTL_PROCESS_ROW	; No '-' found -> not a delimiter row
	LD	A,1
	LD	(LAST_LINE_WAS_TABLE),A
	JP	RENDER_TABLE_DELIMITER

CTL_PROCESS_ROW:
	; If LAST_LINE_WAS_TABLE == 0: this is a Header Row!
	; Else: this is a Data Row!
	LD	A,(LAST_LINE_WAS_TABLE)
	OR	A
	JR	NZ,CPR_IS_DATA
	LD	A,1
	LD	(IS_TABLE_HEADER),A
	LD	(LAST_LINE_WAS_TABLE),A
	JR	CPR_GO_RENDER
CPR_IS_DATA:
	XOR	A
	LD	(IS_TABLE_HEADER),A
CPR_GO_RENDER:
	JP	RENDER_TABLE_ROW

;------------------------------------------------------------------------------
; EMIT_N_SPACES: Output B spaces
; Preserves C, DE, HL
;------------------------------------------------------------------------------
EMIT_N_SPACES:
	LD	A,B
	OR	A
	RET	Z
ENS_LOOP:
	LD	A,' '
	CALL	CALL_HOST_PUTC
	DJNZ	ENS_LOOP
	RET

;------------------------------------------------------------------------------
; EMIT_N_HYPHENS: Output B hyphens
; Preserves C, DE, HL
;------------------------------------------------------------------------------
EMIT_N_HYPHENS:
	LD	A,B
	OR	A
	RET	Z
ENH_LOOP:
	LD	A,'-'
	CALL	CALL_HOST_PUTC
	DJNZ	ENH_LOOP
	RET

;------------------------------------------------------------------------------
; COUNT_TABLE_COLUMNS: Count columns in ACTIVE_LINE_BUF
; Returns: A = column count K (1..6), stored in (TABLE_COL_COUNT)
;------------------------------------------------------------------------------
COUNT_TABLE_COLUMNS:
	LD	HL,(HOST_LINE_BUF_PTR)
	LD	C,0			; Pipe counter
	LD	B,0			; Non-space after last pipe
CTC_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,CTC_END
	CP	13
	JR	Z,CTC_END
	CP	10
	JR	Z,CTC_END
	CP	'|'
	JR	NZ,CTC_NOT_PIPE
	INC	C
	LD	B,0			; Reset non-space flag
	INC	HL
	JR	CTC_LOOP

CTC_NOT_PIPE:
	CP	' '
	JR	Z,CTC_NEXT
	LD	B,1			; Seen non-space after last pipe
CTC_NEXT:
	INC	HL
	JR	CTC_LOOP

CTC_END:
	LD	A,C
	LD	C,B
	LD	B,0
	DEC	A
	JR	Z,CTC_MIN_ONE
	LD	D,A
	LD	A,C
	OR	A
	JR	Z,CTC_HAVE_K
	INC	D
CTC_HAVE_K:
	LD	A,D
	JR	CTC_CLAMP

CTC_MIN_ONE:
	LD	A,1

CTC_CLAMP:
	OR	A
	JR	NZ,CTC_NOT_ZERO
	INC	A
CTC_NOT_ZERO:
	CP	7
	JR	C,CTC_OK
	LD	A,6
CTC_OK:
	LD	(TABLE_COL_COUNT),A
	RET

;------------------------------------------------------------------------------
; CALC_TABLE_COL_WIDTHS: Calculate width for each column in TABLE_COL_COUNT
; Populates TABLE_COL_WIDTHS
;------------------------------------------------------------------------------
CALC_TABLE_COL_WIDTHS:
	LD	A,(TABLE_COL_COUNT)
	LD	B,A			; B = K
	LD	A,(MAX_LINE_COLS)
	SUB	B
	DEC	A
	LD	C,A			; C = W_avail

	LD	A,B
	CP	1
	JR	NZ,CTCW_CHECK_2
	LD	A,C
	LD	(TABLE_COL_WIDTHS),A
	RET

CTCW_CHECK_2:
	CP	2
	JR	NZ,CTCW_CHECK_3
	LD	A,(HOST_COLS)
	CP	100
	JR	NC,CTCW_2_WIDE
	; 80 columns: Col 1 = 28, Col 2 = C - 28
	LD	A,28
	LD	(TABLE_COL_WIDTHS),A
	LD	A,C
	SUB	28
	LD	(TABLE_COL_WIDTHS+1),A
	RET
CTCW_2_WIDE:
	; 120 columns: Col 1 = 34, Col 2 = C - 34
	LD	A,34
	LD	(TABLE_COL_WIDTHS),A
	LD	A,C
	SUB	34
	LD	(TABLE_COL_WIDTHS+1),A
	RET

CTCW_CHECK_3:
	CP	3
	JR	NZ,CTCW_GENERIC
	LD	A,(HOST_COLS)
	CP	100
	JR	NC,CTCW_3_WIDE
	; 80 columns: Col 1 = 20, Col 2 = 24, Col 3 = C - 44
	LD	A,20
	LD	(TABLE_COL_WIDTHS),A
	LD	A,24
	LD	(TABLE_COL_WIDTHS+1),A
	LD	A,C
	SUB	44
	LD	(TABLE_COL_WIDTHS+2),A
	RET
CTCW_3_WIDE:
	; 120 columns: Col 1 = 28, Col 2 = 36, Col 3 = C - 64
	LD	A,28
	LD	(TABLE_COL_WIDTHS),A
	LD	A,36
	LD	(TABLE_COL_WIDTHS+1),A
	LD	A,C
	SUB	64
	LD	(TABLE_COL_WIDTHS+2),A
	RET

CTCW_GENERIC:
	LD	E,0			; E = quotient
	LD	A,C
CTCW_DIV_LOOP:
	SUB	B
	JR	C,CTCW_DIV_DONE
	INC	E
	JR	CTCW_DIV_LOOP
CTCW_DIV_DONE:
	ADD	A,B			; A = remainder
	LD	D,A
	LD	HL,TABLE_COL_WIDTHS
	PUSH	BC
	DEC	B
CTCW_FILL_LOOP:
	LD	(HL),E
	INC	HL
	DJNZ	CTCW_FILL_LOOP
	LD	A,E
	ADD	A,D
	LD	(HL),A
	POP	BC
	RET

;------------------------------------------------------------------------------
; RENDER_TABLE_DELIMITER: Render horizontal table divider grid line
;------------------------------------------------------------------------------
RENDER_TABLE_DELIMITER:
	CALL	COUNT_TABLE_COLUMNS
	CALL	CALC_TABLE_COL_WIDTHS

	LD	A,(TABLE_COL_COUNT)
	LD	B,A
	LD	HL,TABLE_COL_WIDTHS
RTD_COL_LOOP:
	LD	A,'+'
	CALL	CALL_HOST_PUTC
	PUSH	BC
	LD	B,(HL)			; B = column width
	CALL	EMIT_N_HYPHENS
	POP	BC
	INC	HL
	DJNZ	RTD_COL_LOOP

	LD	A,'+'
	CALL	CALL_HOST_PUTC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

;------------------------------------------------------------------------------
; RENDER_TABLE_ROW: Render aligned table row with column padding & borders
;------------------------------------------------------------------------------
RENDER_TABLE_ROW:
	CALL	COUNT_TABLE_COLUMNS
	CALL	CALC_TABLE_COL_WIDTHS

	LD	HL,TABLE_COL_WIDTHS
	LD	(TABLE_WIDTH_PTR),HL
	LD	A,(TABLE_COL_COUNT)
	LD	(TABLE_COL_REMAIN),A

	LD	HL,(HOST_LINE_BUF_PTR)
RTR_SEEK_FIRST_PIPE:
	LD	A,(HL)
	CP	'|'
	JR	Z,RTR_FOUND_P1
	INC	HL
	JR	RTR_SEEK_FIRST_PIPE
RTR_FOUND_P1:
	INC	HL

RTR_CELL_LOOP:
	; Skip leading spaces in cell
RTR_SKIP_LEAD:
	LD	A,(HL)
	CP	' '
	JR	NZ,RTR_LEAD_OK
	INC	HL
	JR	RTR_SKIP_LEAD

RTR_LEAD_OK:
	LD	E,L
	LD	D,H			; DE = cell text start
RTR_SCAN_END:
	LD	A,(HL)
	OR	A
	JR	Z,RTR_END_FOUND
	CP	13
	JR	Z,RTR_END_FOUND
	CP	10
	JR	Z,RTR_END_FOUND
	CP	'|'
	JR	Z,RTR_END_FOUND
	INC	HL
	JR	RTR_SCAN_END

RTR_END_FOUND:
	PUSH	HL			; Save scan position

	; Trim trailing spaces backwards from HL
RTR_TRIM_TRAILING:
	LD	A,H
	CP	D
	JR	NZ,RTR_CHECK_TRAIL
	LD	A,L
	CP	E
	JR	Z,RTR_TRIM_DONE
RTR_CHECK_TRAIL:
	DEC	HL
	LD	A,(HL)
	CP	' '
	JR	Z,RTR_TRIM_TRAILING
	INC	HL
RTR_TRIM_DONE:
	LD	A,L
	SUB	E
	LD	B,A			; B = trimmed character count

	; Allocated cell width W = *(TABLE_WIDTH_PTR)
	PUSH	BC
	LD	HL,(TABLE_WIDTH_PTR)
	LD	A,(HL)
	INC	HL
	LD	(TABLE_WIDTH_PTR),HL
	SUB	2			; A = C_max (width - 2)
	LD	H,A			; H = C_max
	POP	BC

	; Determine printed text length B and padding spaces L
	LD	A,B
	CP	H
	JR	C,RTR_TEXT_FITS
	; Text >= C_max: clamp to C_max, padding = 0
	LD	B,H
	LD	L,0
	JR	RTR_DO_EMIT_CELL
RTR_TEXT_FITS:
	LD	A,H
	SUB	B
	LD	L,A			; L = padding spaces count

RTR_DO_EMIT_CELL:
	LD	A,'|'
	CALL	CALL_HOST_PUTC
	LD	A,' '
	CALL	CALL_HOST_PUTC

	LD	A,(IS_TABLE_HEADER)
	OR	A
	JR	Z,RTR_NO_HEADER_BOLD
	PUSH	DE
	PUSH	HL
	LD	DE,STR_ANSI_BOLD
	CALL	CALL_HOST_PRINT
	POP	HL
	POP	DE

RTR_NO_HEADER_BOLD:
	; Emit B text characters from DE
	LD	A,B
	OR	A
	JR	Z,RTR_TEXT_EMITTED
RTR_EMIT_TEXT_LOOP:
	LD	A,(DE)
	CALL	CALL_HOST_PUTC
	INC	DE
	DJNZ	RTR_EMIT_TEXT_LOOP

RTR_TEXT_EMITTED:
	LD	A,(IS_TABLE_HEADER)
	OR	A
	JR	Z,RTR_NO_HEADER_RESET
	PUSH	DE
	PUSH	HL
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	POP	HL
	POP	DE

RTR_NO_HEADER_RESET:
	; Emit L padding spaces
	PUSH	HL
	LD	B,L
	CALL	EMIT_N_SPACES
	POP	HL

	LD	A,' '
	CALL	CALL_HOST_PUTC

	POP	HL			; Restore scan position
	LD	A,(HL)
	CP	'|'
	JR	NZ,RTR_NO_ADV_PIPE
	INC	HL
RTR_NO_ADV_PIPE:
	LD	A,(TABLE_COL_REMAIN)
	DEC	A
	LD	(TABLE_COL_REMAIN),A
	JP	NZ,RTR_CELL_LOOP

	; Final closing pipe
	LD	A,'|'
	CALL	CALL_HOST_PUTC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

PRINT_RAW_LINE:
	XOR	A
	LD	(LAST_LINE_WAS_TABLE),A
	CALL	PRINT_STRING_BC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

PRINT_ACTIVE_LINE_SAFE:
	LD	HL,(HOST_LINE_BUF_PTR)
	CALL	PRINT_STRING_BC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

;------------------------------------------------------------------------------
; Dynamic Horizontal Rule Renderers (adapts to HOST_COLS)
;------------------------------------------------------------------------------
RENDER_HRULE:
	LD	A,(HOST_COLS)
	DEC	A
	LD	B,A
RHR_LOOP:
	PUSH	BC
	LD	A,'-'
	CALL	CALL_HOST_PUTC
	POP	BC
	DJNZ	RHR_LOOP
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

RENDER_CODE_FENCE_RULE:
	LD	DE,STR_CODE_FENCE_LABEL
	CALL	CALL_HOST_PRINT
	LD	A,(HOST_COLS)
	SUB	21			; Subtract label length + margin
	JR	C,RCF_DONE
	JR	Z,RCF_DONE
	LD	B,A
RCF_LOOP:
	PUSH	BC
	LD	A,'-'
	CALL	CALL_HOST_PUTC
	POP	BC
	DJNZ	RCF_LOOP
RCF_DONE:
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

;------------------------------------------------------------------------------
; EMIT_PREFIX_STR: Output null-terminated prefix string through PUTC windowing
; Preserves: BC, DE, HL
;------------------------------------------------------------------------------
EMIT_PREFIX_STR:
	PUSH	HL
	PUSH	DE
	EX	DE,HL
EPS_LOOP:
	LD	A,(HL)
	OR	A
	JR	Z,EPS_DONE
	CALL	CALL_HOST_PUTC
	INC	HL
	JR	EPS_LOOP
EPS_DONE:
	POP	DE
	POP	HL
	RET

;------------------------------------------------------------------------------
; PRINT_STRING_BC: Print BC characters from buffer at HL
; Parses inline markdown formatting:
;   **bold** or __bold__     -> ANSI Bold (\x1b[1m)
;   *italic* or _italic_     -> ANSI Underline (\x1b[4m)
;   `code`                   -> ANSI Inverse (\x1b[7m)
; If IN_CODE_BLOCK == 1, characters are printed verbatim without parsing.
; Output is windowed to VIEW_LEFT_COL .. VIEW_LEFT_COL + MAX_LINE_COLS in PUTC.
; Preserves HL, BC, DE across character output calls.
;------------------------------------------------------------------------------
PRINT_STRING_BC:
	LD	A,B
	OR	C
	RET	Z

	; Save start pointer for intraword underscore boundary checks
	LD	(PSBC_START_PTR),HL

	; Reset inline formatting states for line
	XOR	A
	LD	(IN_BOLD_STATE),A
	LD	(IN_ITALIC_STATE),A
	LD	(IN_INLINE_CODE),A
	LD	(IN_LINK_STATE),A

PSBC_LOOP:
	; Check if characters remaining
	LD	A,B
	OR	C
	JP	Z,PSBC_LINE_END

	; Fetch current character
	LD	A,(HL)
	OR	A
	JP	Z,PSBC_LINE_END
	CP	13			; CR
	JP	Z,PSBC_LINE_END
	CP	10			; LF
	JP	Z,PSBC_LINE_END

	; If inside code block, print raw
	LD	A,(IN_CODE_BLOCK)
	OR	A
	JR	NZ,PSBC_EMIT_RAW

	; Check for backtick (inline code): `
	LD	A,(HL)
	CP	'`'
	JP	Z,PSBC_CHECK_CODE

	; If already inside inline code, print character literally
	LD	A,(IN_INLINE_CODE)
	OR	A
	JR	NZ,PSBC_EMIT_RAW

	; Reload character
	LD	A,(HL)

	; Check for markdown link: '[' or ']'
	CP	'['
	JP	Z,PSBC_CHECK_LINK_OPEN
	CP	']'
	JP	Z,PSBC_CHECK_LINK_CLOSE

	; Check for bold or italic: '*' or '_'
	CP	'*'
	JP	Z,PSBC_CHECK_STAR

	; If inside link, treat '_' as literal character (e.g. filenames)
	LD	A,(IN_LINK_STATE)
	OR	A
	JR	NZ,PSBC_EMIT_RAW

	LD	A,(HL)
	CP	'_'
	JP	Z,PSBC_CHECK_UNDERSCORE

PSBC_EMIT_RAW:
	LD	A,(HL)
	CALL	CALL_HOST_PUTC
	INC	HL
	DEC	BC
	JP	PSBC_LOOP

PSBC_CHECK_LINK_OPEN:
	; Check if we are already inside a link
	LD	A,(IN_LINK_STATE)
	OR	A
	JP	NZ,PSBC_EMIT_RAW

	; Scan ahead to verify valid [text](url) structure
	CALL	SCAN_MARKDOWN_LINK
	JP	NC,PSBC_EMIT_RAW	; Not a valid link -> emit literal '['

	; Valid link! Engage underline for anchor text
	PUSH	DE
	LD	DE,STR_ANSI_UNDERLINE
	CALL	CALL_HOST_PRINT
	POP	DE
	LD	A,1
	LD	(IN_LINK_STATE),A
	; Skip opening '['
	INC	HL
	DEC	BC
	JP	PSBC_LOOP

PSBC_CHECK_LINK_CLOSE:
	; Check if we are inside a link
	LD	A,(IN_LINK_STATE)
	OR	A
	JP	Z,PSBC_EMIT_RAW

	; Inside link: check if next character is '('
	LD	A,B
	OR	A
	JR	NZ,PCLC_CHECK_NEXT
	LD	A,C
	CP	2
	JP	C,PSBC_EMIT_RAW

PCLC_CHECK_NEXT:
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	'('
	JP	NZ,PSBC_EMIT_RAW

	; Closing anchor text reached!
	XOR	A
	LD	(IN_LINK_STATE),A
	CALL	RESTORE_ACTIVE_ATTRIBUTES

	; Skip ']' and '('
	INC	HL
	INC	HL
	DEC	BC
	DEC	BC

	; Skip URL contents up to ')'
PSBC_SKIP_URL_LOOP:
	LD	A,B
	OR	C
	JP	Z,PSBC_LINE_END
	LD	A,(HL)
	CP	13
	JP	Z,PSBC_LINE_END
	CP	10
	JP	Z,PSBC_LINE_END
	OR	A
	JP	Z,PSBC_LINE_END
	CP	')'
	JR	Z,PSBC_URL_FOUND_END
	INC	HL
	DEC	BC
	JR	PSBC_SKIP_URL_LOOP

PSBC_URL_FOUND_END:
	INC	HL			; Skip closing ')'
	DEC	BC
	JP	PSBC_LOOP

PSBC_CHECK_STAR:
	LD	D,'*'
	JR	PSBC_PROCESS_DELIM

PSBC_CHECK_UNDERSCORE:
	; GFM / CommonMark: intraword '_' must not trigger emphasis
	CALL	CHECK_UNDERSCORE_BOUNDARY
	JP	C,PSBC_EMIT_RAW
	LD	D,'_'

PSBC_PROCESS_DELIM:
	; Check if double delimiter (D D)
	LD	A,B
	OR	A
	JR	NZ,PPD_CAN_BE_DOUBLE
	LD	A,C
	CP	2
	JR	C,PPD_SINGLE

PPD_CAN_BE_DOUBLE:
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	D
	JR	NZ,PPD_SINGLE

	; We have double delimiter (D D) -> BOLD
	LD	A,(IN_BOLD_STATE)
	OR	A
	JR	NZ,PPD_CLOSE_BOLD

	; Check if closing pair exists on this line
	LD	A,D
	CALL	SCAN_CLOSING_DOUBLE
	JP	NC,PSBC_EMIT_RAW	; No closing pair -> emit literal char

	; Open BOLD
	PUSH	DE
	LD	DE,STR_ANSI_BOLD
	CALL	CALL_HOST_PRINT
	POP	DE
	LD	A,1
	LD	(IN_BOLD_STATE),A
	; Skip both delimiter characters
	INC	HL
	INC	HL
	DEC	BC
	DEC	BC
	JP	PSBC_LOOP

PPD_CLOSE_BOLD:
	XOR	A
	LD	(IN_BOLD_STATE),A
	CALL	RESTORE_ACTIVE_ATTRIBUTES
	INC	HL
	INC	HL
	DEC	BC
	DEC	BC
	JP	PSBC_LOOP

PPD_SINGLE:
	; Single delimiter D -> ITALIC / UNDERLINE
	LD	A,(IN_ITALIC_STATE)
	OR	A
	JR	NZ,PPD_CLOSE_ITALIC

	LD	A,D
	CALL	SCAN_CLOSING_SINGLE
	JP	NC,PSBC_EMIT_RAW

	; Open ITALIC
	PUSH	DE
	LD	DE,STR_ANSI_UNDERLINE
	CALL	CALL_HOST_PRINT
	POP	DE
	LD	A,1
	LD	(IN_ITALIC_STATE),A
	INC	HL
	DEC	BC
	JP	PSBC_LOOP

PPD_CLOSE_ITALIC:
	XOR	A
	LD	(IN_ITALIC_STATE),A
	CALL	RESTORE_ACTIVE_ATTRIBUTES
	INC	HL
	DEC	BC
	JP	PSBC_LOOP

PSBC_CHECK_CODE:
	; Inline code backtick `
	LD	A,(IN_INLINE_CODE)
	OR	A
	JR	NZ,PCC_CLOSE_CODE

	LD	A,'`'
	CALL	SCAN_CLOSING_SINGLE
	JP	NC,PSBC_EMIT_RAW	; No closing ` -> emit literal `

	PUSH	DE
	LD	DE,STR_ANSI_INVERSE
	CALL	CALL_HOST_PRINT
	POP	DE
	LD	A,1
	LD	(IN_INLINE_CODE),A
	INC	HL
	DEC	BC
	JP	PSBC_LOOP

PCC_CLOSE_CODE:
	XOR	A
	LD	(IN_INLINE_CODE),A
	CALL	RESTORE_ACTIVE_ATTRIBUTES
	INC	HL
	DEC	BC
	JP	PSBC_LOOP

PSBC_LINE_END:
	; If any attribute is still active, emit ANSI reset
	LD	A,(IN_BOLD_STATE)
	LD	D,A
	LD	A,(IN_ITALIC_STATE)
	OR	D
	LD	D,A
	LD	A,(IN_INLINE_CODE)
	OR	D
	LD	D,A
	LD	A,(IN_LINK_STATE)
	OR	D
	JR	Z,PSBC_DONE

	PUSH	DE
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	POP	DE

	XOR	A
	LD	(IN_BOLD_STATE),A
	LD	(IN_ITALIC_STATE),A
	LD	(IN_INLINE_CODE),A
	LD	(IN_LINK_STATE),A

PSBC_DONE:
	RET

;------------------------------------------------------------------------------
; CHECK_UNDERSCORE_BOUNDARY: Reject intraword '_' / '__' per CommonMark / GFM
; Input:  HL = pointer to current '_', BC = remaining length in line
; Output: CY = 1 if intraword (emit raw '_'), CY = 0 if valid emphasis delim
; Preserves: HL, BC, DE
;------------------------------------------------------------------------------
CHECK_UNDERSCORE_BOUNDARY:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	; Determine if double '__' (A = 1 if double, 0 if single)
	XOR	A
	LD	D,A
	LD	A,B
	OR	A
	JR	NZ,CUB_CHK_DBL
	LD	A,C
	CP	2
	JR	C,CUB_KIND_OK
CUB_CHK_DBL:
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	'_'
	JR	NZ,CUB_KIND_OK
	LD	D,1			; D = 1 -> double '__'
CUB_KIND_OK:
	; Determine if closing active state or opening new state
	LD	A,D
	OR	A
	JR	NZ,CUB_IS_DBL
	LD	A,(IN_ITALIC_STATE)
	OR	A
	JR	NZ,CUB_CHK_CLOSE_1
	JR	CUB_CHK_OPEN
CUB_IS_DBL:
	LD	A,(IN_BOLD_STATE)
	OR	A
	JR	NZ,CUB_CHK_CLOSE_2

CUB_CHK_OPEN:
	; Opening: reject if preceded by word char (alnum or '_')
	LD	DE,(PSBC_START_PTR)
	OR	A
	SBC	HL,DE
	JR	Z,CUB_ALLOW		; At start of line -> allowed
	ADD	HL,DE
	DEC	HL
	LD	A,(HL)
	CALL	IS_WORD_CHAR
	JR	NC,CUB_REJECT		; Preceded by word char -> raw
	JR	CUB_ALLOW

CUB_CHK_CLOSE_1:
	; Closing single '_': reject if followed by word char
	LD	A,B
	OR	A
	JR	NZ,CUB_CC1_NEXT
	LD	A,C
	CP	2
	JR	C,CUB_ALLOW		; At end of line -> allowed
CUB_CC1_NEXT:
	INC	HL
	LD	A,(HL)
	CALL	IS_WORD_CHAR
	JR	NC,CUB_REJECT
	JR	CUB_ALLOW

CUB_CHK_CLOSE_2:
	; Closing double '__': reject if char at HL+2 is word char
	LD	A,B
	OR	A
	JR	NZ,CUB_CC2_NEXT
	LD	A,C
	CP	3
	JR	C,CUB_ALLOW		; At end of line -> allowed
CUB_CC2_NEXT:
	INC	HL
	INC	HL
	LD	A,(HL)
	CALL	IS_WORD_CHAR
	JR	NC,CUB_REJECT

CUB_ALLOW:
	POP	DE
	POP	BC
	POP	HL
	OR	A			; CY = 0 (valid delimiter)
	RET

CUB_REJECT:
	POP	DE
	POP	BC
	POP	HL
	SCF				; CY = 1 (intraword -> raw '_')
	RET

; IS_WORD_CHAR: CY = 0 if A in [0-9A-Za-z_], CY = 1 otherwise
IS_WORD_CHAR:
	CP	'_'
	JR	Z,IWC_YES
	CP	'0'
	JR	C,IWC_NO
	CP	'9' + 1
	JR	C,IWC_YES
	CP	'A'
	JR	C,IWC_NO
	CP	'Z' + 1
	JR	C,IWC_YES
	CP	'a'
	JR	C,IWC_NO
	CP	'z' + 1
	JR	C,IWC_YES
IWC_NO:
	SCF
	RET
IWC_YES:
	OR	A
	RET

;------------------------------------------------------------------------------
; RESTORE_ACTIVE_ATTRIBUTES: Emit ANSI Reset and restore active line styles
; Restores BASE_STYLE_PTR, IN_BOLD_STATE, IN_ITALIC_STATE, IN_LINK_STATE
; Preserves HL, BC, DE
;------------------------------------------------------------------------------
RESTORE_ACTIVE_ATTRIBUTES:
	PUSH	DE
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	LD	DE,(BASE_STYLE_PTR)
	LD	A,D
	OR	E
	JR	Z,RAA_CHECK_BOLD
	CALL	CALL_HOST_PRINT
RAA_CHECK_BOLD:
	LD	A,(IN_BOLD_STATE)
	OR	A
	JR	Z,RAA_CHECK_ITALIC
	LD	DE,STR_ANSI_BOLD
	CALL	CALL_HOST_PRINT
RAA_CHECK_ITALIC:
	LD	A,(IN_ITALIC_STATE)
	OR	A
	JR	Z,RAA_CHECK_LINK
	LD	DE,STR_ANSI_UNDERLINE
	CALL	CALL_HOST_PRINT
RAA_CHECK_LINK:
	LD	A,(IN_LINK_STATE)
	OR	A
	JR	Z,RAA_DONE
	LD	DE,STR_ANSI_UNDERLINE
	CALL	CALL_HOST_PRINT
RAA_DONE:
	POP	DE
	RET

;------------------------------------------------------------------------------
; SCAN_CLOSING_DOUBLE: Search ahead in line for matching double delimiter (DD)
; Input: A = delimiter char ('*' or '_'), HL = current pointer, BC = remaining
; Output: CY = 1 if closing pair found, CY = 0 if not found
; Preserves: HL, BC, DE
;------------------------------------------------------------------------------
SCAN_CLOSING_DOUBLE:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	D,A			; D = target delimiter char
	; Skip current pair
	INC	HL
	INC	HL
	DEC	BC
	DEC	BC
SCD_LOOP:
	LD	A,B
	OR	A
	JR	NZ,SCD_CHECK
	LD	A,C
	CP	2
	JR	C,SCD_NOT_FOUND

SCD_CHECK:
	LD	A,(HL)
	CP	13
	JR	Z,SCD_NOT_FOUND
	CP	10
	JR	Z,SCD_NOT_FOUND
	OR	A
	JR	Z,SCD_NOT_FOUND
	CP	D
	JR	NZ,SCD_ADVANCE

	; First char matches D, check next char
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	D
	JR	Z,SCD_FOUND

SCD_ADVANCE:
	INC	HL
	DEC	BC
	JR	SCD_LOOP

SCD_FOUND:
	POP	DE
	POP	BC
	POP	HL
	SCF
	RET

SCD_NOT_FOUND:
	POP	DE
	POP	BC
	POP	HL
	OR	A
	RET

;------------------------------------------------------------------------------
; SCAN_CLOSING_SINGLE: Search ahead in line for matching single delimiter
; Input: A = delimiter char ('*', '_', or '`'), HL = pointer, BC = remaining
; Output: CY = 1 if closing delimiter found, CY = 0 if not found
; Preserves: HL, BC, DE
;------------------------------------------------------------------------------
SCAN_CLOSING_SINGLE:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	D,A			; D = target delimiter char
	INC	HL			; Skip current opening delimiter
	DEC	BC
SCS_LOOP:
	LD	A,B
	OR	C
	JR	Z,SCS_NOT_FOUND
	LD	A,(HL)
	CP	13
	JR	Z,SCS_NOT_FOUND
	CP	10
	JR	Z,SCS_NOT_FOUND
	OR	A
	JR	Z,SCS_NOT_FOUND
	CP	D
	JR	Z,SCS_CHECK_PAIR
	INC	HL
	DEC	BC
	JR	SCS_LOOP

SCS_CHECK_PAIR:
	; If target is '`', single backtick is always a match
	LD	A,D
	CP	'`'
	JR	Z,SCS_FOUND

	; For '*' or '_', verify it is NOT part of a double pair (e.g. not '**')
	LD	A,B
	OR	A
	JR	NZ,SCS_PEEK
	LD	A,C
	CP	1
	JR	Z,SCS_FOUND		; Last char on line -> single!
SCS_PEEK:
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	D
	JR	NZ,SCS_FOUND		; Next char is different -> single!
	; Next char is also D, so it's a pair! Skip both
	INC	HL
	INC	HL
	DEC	BC
	DEC	BC
	JR	SCS_LOOP

SCS_FOUND:
	POP	DE
	POP	BC
	POP	HL
	SCF
	RET

SCS_NOT_FOUND:
	POP	DE
	POP	BC
	POP	HL
	OR	A
	RET

;------------------------------------------------------------------------------
; SCAN_MARKDOWN_LINK: Verify if HL points to valid markdown link [text](url)
; Input: HL = pointer to '[', BC = remaining line length
; Output: CY = 1 if valid link structure, CY = 0 if not
; Preserves: HL, BC, DE
;------------------------------------------------------------------------------
SCAN_MARKDOWN_LINK:
	PUSH	HL
	PUSH	BC
	PUSH	DE

	; Need at least 5 chars for "[](x)"
	LD	A,B
	OR	A
	JR	NZ,SML_LEN_OK
	LD	A,C
	CP	5
	JR	C,SML_FAIL

SML_LEN_OK:
	INC	HL			; Skip '['
	DEC	BC

	; 1. Search for closing ']'
SML_FIND_CLOSE_BRACKET:
	LD	A,B
	OR	C
	JR	Z,SML_FAIL
	LD	A,(HL)
	CP	13
	JR	Z,SML_FAIL
	CP	10
	JR	Z,SML_FAIL
	OR	A
	JR	Z,SML_FAIL
	CP	']'
	JR	Z,SML_FOUND_BRACKET
	INC	HL
	DEC	BC
	JR	SML_FIND_CLOSE_BRACKET

SML_FOUND_BRACKET:
	; Next char must be '('
	; Need at least 2 chars remaining (for '(' and ')')
	LD	A,B
	OR	A
	JR	NZ,SML_BRACKET_OK
	LD	A,C
	CP	2
	JR	C,SML_FAIL

SML_BRACKET_OK:
	INC	HL
	DEC	BC
	LD	A,(HL)
	CP	'('
	JR	NZ,SML_FAIL

	; 2. Search for closing ')'
	INC	HL
	DEC	BC
SML_FIND_CLOSE_PAREN:
	LD	A,B
	OR	C
	JR	Z,SML_FAIL
	LD	A,(HL)
	CP	13
	JR	Z,SML_FAIL
	CP	10
	JR	Z,SML_FAIL
	OR	A
	JR	Z,SML_FAIL
	CP	')'
	JR	Z,SML_SUCCESS
	INC	HL
	DEC	BC
	JR	SML_FIND_CLOSE_PAREN

SML_SUCCESS:
	POP	DE
	POP	BC
	POP	HL
	SCF
	RET

SML_FAIL:
	POP	DE
	POP	BC
	POP	HL
	OR	A
	RET

;------------------------------------------------------------------------------
; RENDER_MD_STATUS_BAR: Render inverse status bar on bottom row (HOST_ROWS)
; Layout (78 enclosed chars centered on screen):
; | README.MD    |  80x24 | [READ-ONLY: MARKDOWN]   | Line    1/13  ^P:Edit |
;------------------------------------------------------------------------------
RENDER_MD_STATUS_BAR:
	; Disable visual column windowing during status bar rendering
	LD	A,1
	LD	(LINE_VIS_COL_DISABLE),A

	; Locate at bottom row: Row = HOST_ROWS, Col = 1
	LD	A,(HOST_ROWS)
	LD	H,A
	LD	L,1
	CALL	CALL_HOST_LOCATE

	; Inverse video
	LD	DE,STR_ANSI_INVERSE
	CALL	CALL_HOST_PRINT

	; Symmetrical Left Padding: (HOST_COLS - 78) / 2
	LD	A,(HOST_COLS)
	SUB	78
	SRL	A
	JR	Z,RMSB_NO_LPAD
	LD	B,A
RMSB_LPAD_LOOP:
	PUSH	BC
	LD	A,' '
	CALL	CALL_HOST_PUTC
	POP	BC
	DJNZ	RMSB_LPAD_LOOP
RMSB_NO_LPAD:

	; Build 78-character status bar into STATUS_BAR_BUF
	LD	HL,STATUS_BAR_BUF
	LD	DE,STR_SB_PREFIX	; "| " (2 chars)
	CALL	STRCPY_FAST

	; Field 1: Filename with '#' marker (14 chars) + " | " (3 chars)
	LD	DE,CURRENT_MD_NAME
	CALL	STRCPY_FAST
	LD	DE,STR_SB_DIVIDER
	CALL	STRCPY_FAST

	; Field 2: Geometry (6 chars) + " | " (3 chars) = 9 chars
	CALL	BUILD_FIELD_GEOMETRY

	; Field 3: Format ("CP/M  | ", 8 chars: 5 text + 3 " | ")
	LD	DE,STR_SB_CPM_FMT
	CALL	STRCPY_FAST
	LD	DE,STR_SB_DIVIDER
	CALL	STRCPY_FAST

	; Field 4: Help hint ("^K: Help screen | ", 18 chars)
	LD	DE,STR_SB_HELP_HINT
	CALL	STRCPY_FAST
	LD	DE,STR_SB_DIVIDER
	CALL	STRCPY_FAST

	; Field 5: "Line %4d/%-4d Col 0  " (22 chars) + " |" (2 chars)
	LD	DE,STR_SB_LINE_LBL	; "Line " (5 chars)
	CALL	STRCPY_FAST

	; Current top visible line (1-indexed, right-justified in 4 chars)
	PUSH	HL			; Save destination buffer pointer
	LD	HL,(TOP_VISIBLE_ROW)
	INC	HL
	LD	B,H
	LD	C,L			; BC = TOP_VISIBLE_ROW + 1
	CALL	FORMAT_BC_DEC_5		; Formats into TEMP_DEC_BUF
	POP	HL			; Restore destination buffer pointer

	; Copy 4 right-justified characters (TEMP_DEC_BUF+1..+4) to (HL)
	PUSH	DE
	LD	DE,TEMP_DEC_BUF+1
	LD	A,(DE)
	LD	(HL),A
	INC	DE
	INC	HL
	LD	A,(DE)
	LD	(HL),A
	INC	DE
	INC	HL
	LD	A,(DE)
	LD	(HL),A
	INC	DE
	INC	HL
	LD	A,(DE)
	LD	(HL),A
	INC	HL
	POP	DE

	; Slash (1 char)
	LD	A,'/'
	LD	(HL),A
	INC	HL

	; Total lines (left-justified in 4 chars)
	PUSH	HL			; Save destination buffer pointer
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	B,D
	LD	C,E			; BC = total lines
	CALL	FORMAT_BC_DEC_5		; Formats into TEMP_DEC_BUF
	POP	HL			; Restore destination buffer pointer

	CALL	APPEND_DEC_4_LJ		; Writes 4 chars, advances HL

	; Column field (" Col <col:3> |", 10 chars)
	LD	DE,STR_SB_COL_LBL	; " Col " (5 chars)
	CALL	STRCPY_FAST

	PUSH	HL
	LD	A,(VIEW_LEFT_COL)
	LD	C,A
	LD	B,0
	CALL	FORMAT_BC_DEC_5
	POP	HL
	CALL	APPEND_DEC_3_LJ		; Writes 3 chars (e.g. "0  ", "40 ")

	LD	DE,STR_SB_COL_END	; " |" (2 chars)
	CALL	STRCPY_FAST

	; Null terminate STATUS_BAR_BUF
	XOR	A
	LD	(HL),A

	; Print status bar buffer
	LD	DE,STATUS_BAR_BUF
	CALL	CALL_HOST_PRINT

	; Symmetrical Right Padding: (HOST_COLS - 78) / 2
	LD	A,(HOST_COLS)
	SUB	78
	SRL	A
	JR	Z,RMSB_NO_RPAD
	LD	B,A
RMSB_RPAD_LOOP:
	PUSH	BC
	LD	A,' '
	CALL	CALL_HOST_PUTC
	POP	BC
	DJNZ	RMSB_RPAD_LOOP
RMSB_NO_RPAD:

	; Reset video attributes
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT

	; Re-enable visual column windowing
	XOR	A
	LD	(LINE_VIS_COL_DISABLE),A
	RET

;------------------------------------------------------------------------------
; BUILD_FIELD_GEOMETRY: Format Field 2 (6 chars geometry + " | " = 9 chars)
; Appends to (HL), advances HL.
;------------------------------------------------------------------------------
BUILD_FIELD_GEOMETRY:
	CALL	FORMAT_COLS_3
	LD	A,'x'
	LD	(HL),A
	INC	HL
	CALL	FORMAT_ROWS_2
	LD	DE,STR_SB_DIVIDER
	CALL	STRCPY_FAST
	RET

FORMAT_COLS_3:
	LD	A,(HOST_COLS)
	CP	100
	JR	NC,FC3_HUNDREDS
	; Under 100: leading space
	LD	A,' '
	LD	(HL),A
	INC	HL
	LD	A,(HOST_COLS)
	CALL	DIV_10			; B = tens, A = units
	LD	C,A
	LD	A,B
	ADD	A,'0'
	LD	(HL),A
	INC	HL
	LD	A,C
	ADD	A,'0'
	LD	(HL),A
	INC	HL
	RET

FC3_HUNDREDS:
	SUB	100
	LD	C,A
	LD	A,'1'
	LD	(HL),A
	INC	HL
	LD	A,C
	CALL	DIV_10			; B = tens, A = units
	LD	C,A
	LD	A,B
	ADD	A,'0'
	LD	(HL),A
	INC	HL
	LD	A,C
	ADD	A,'0'
	LD	(HL),A
	INC	HL
	RET

FORMAT_ROWS_2:
	LD	A,(HOST_ROWS)
	CALL	DIV_10			; B = tens, A = units
	LD	C,A
	LD	A,B
	ADD	A,'0'
	LD	(HL),A
	INC	HL
	LD	A,C
	ADD	A,'0'
	LD	(HL),A
	INC	HL
	RET

DIV_10:
	LD	B,0
D10_LOOP:
	CP	10
	JR	C,D10_DONE
	SUB	10
	INC	B
	JR	D10_LOOP
D10_DONE:
	RET

;------------------------------------------------------------------------------
; APPEND_DEC_4_LJ: Copy left-justified number from TEMP_DEC_BUF to (HL)
; Writes exactly 4 characters into (HL) padded with spaces on the right.
; Advances HL by 4.
; Preserves: BC, DE
;------------------------------------------------------------------------------
APPEND_DEC_4_LJ:
	PUSH	DE
	PUSH	BC
	LD	DE,TEMP_DEC_BUF
ADL_FIND_NONSPACE:
	LD	A,(DE)
	CP	' '
	JR	NZ,ADL_FOUND
	INC	DE
	JR	ADL_FIND_NONSPACE

ADL_FOUND:
	LD	B,0			; Count written characters
ADL_COPY_LOOP:
	LD	A,(DE)
	OR	A
	JR	Z,ADL_PAD_SPACES
	LD	(HL),A
	INC	HL
	INC	DE
	INC	B
	LD	A,B
	CP	4
	JR	Z,ADL_DONE
	JR	ADL_COPY_LOOP

ADL_PAD_SPACES:
	LD	A,B
	CP	4
	JR	NC,ADL_DONE
	LD	A,' '
	LD	(HL),A
	INC	HL
	INC	B
	JR	ADL_PAD_SPACES

ADL_DONE:
	POP	BC
	POP	DE
	RET

;------------------------------------------------------------------------------
; APPEND_DEC_3_LJ: Copy left-justified number from TEMP_DEC_BUF to (HL)
; Writes exactly 3 characters into (HL) padded with spaces on the right.
; Advances HL by 3.
; Preserves: BC, DE
;------------------------------------------------------------------------------
APPEND_DEC_3_LJ:
	PUSH	DE
	PUSH	BC
	LD	DE,TEMP_DEC_BUF
AD3_FIND_NONSPACE:
	LD	A,(DE)
	CP	' '
	JR	NZ,AD3_FOUND
	INC	DE
	JR	AD3_FIND_NONSPACE

AD3_FOUND:
	LD	B,0			; Count written characters
AD3_COPY_LOOP:
	LD	A,(DE)
	OR	A
	JR	Z,AD3_PAD_SPACES
	LD	(HL),A
	INC	HL
	INC	DE
	INC	B
	LD	A,B
	CP	3
	JR	Z,AD3_DONE
	JR	AD3_COPY_LOOP

AD3_PAD_SPACES:
	LD	A,B
	CP	3
	JR	NC,AD3_DONE
	LD	A,' '
	LD	(HL),A
	INC	HL
	INC	B
	JR	AD3_PAD_SPACES

AD3_DONE:
	POP	BC
	POP	DE
	RET

STRCPY_FAST:
	; Copies null-terminated string at DE to (HL), advances HL
	LD	A,(DE)
	OR	A
	RET	Z
	LD	(HL),A
	INC	HL
	INC	DE
	JR	STRCPY_FAST

;------------------------------------------------------------------------------
; Action 1: Modal About Dialog
;------------------------------------------------------------------------------
DO_MD_ABOUT:
	; Verify Host API Magic "SE"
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

	PUSH	IX
	POP	HL
	LD	(HOST_API_PTR),HL

	LD	A,(IX+14)
	OR	A
	JR	NZ,ABT_COLS_OK
	LD	A,80
ABT_COLS_OK:
	LD	(HOST_COLS),A

	LD	A,(IX+16)
	OR	A
	JR	NZ,ABT_ROWS_OK
	LD	A,24
ABT_ROWS_OK:
	LD	(HOST_ROWS),A

	CALL	CALL_HOST_HIDE_CUR
	LD	HL,MD_ABOUT_TABLE
	LD	B,11			; 11 lines
	LD	C,44			; 44 columns wide
	CALL	RENDER_CENTERED_BOX
	CALL	CALL_HOST_GETKEY

	XOR	A			; A = 0: Clean return
	OR	A
	RET

;------------------------------------------------------------------------------
; Helper Functions & Box Renderer
;------------------------------------------------------------------------------
GET_DOC_TOTAL_LINES:
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	BC,10			; Offset +10: DOC_TOTAL_LINES
	ADD	HL,BC
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = pointer to DOC_TOTAL_LINES
	EX	DE,HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = DOC_TOTAL_LINES
	POP	HL
	RET

CMP_HL_DE:
	LD	A,H
	CP	D
	RET	NZ
	LD	A,L
	CP	E
	RET

CMP_DE_HL:
	LD	A,D
	CP	H
	RET	NZ
	LD	A,E
	CP	L
	RET

;------------------------------------------------------------------------------
; FORMAT_BC_DEC_5: Format 16-bit unsigned BC into TEMP_DEC_BUF (5 characters)
; Uses leading spaces for suppressed zeros (e.g. "    1", "   10", " 1066")
; Always outputs 5 characters followed by null terminator at TEMP_DEC_BUF+5.
; Preserves: HL, BC, DE
;------------------------------------------------------------------------------
FORMAT_BC_DEC_5:
	PUSH	HL
	PUSH	DE
	PUSH	BC
	LD	HL,BC			; HL = value to format
	LD	DE,TEMP_DEC_BUF
	LD	A,1
	LD	(LEAD_ZERO_FLAG),A

	LD	BC,-10000
	CALL	FMT_DIGIT_NZ
	LD	BC,-1000
	CALL	FMT_DIGIT_NZ
	LD	BC,-100
	CALL	FMT_DIGIT_NZ
	LD	BC,-10
	CALL	FMT_DIGIT_NZ

	; Units digit (1s): always output digit even if 0
	LD	A,L
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A			; Null terminator

	POP	BC
	POP	DE
	POP	HL
	RET

FMT_DIGIT_NZ:
	LD	A,'0' - 1
FDNZ_LOOP:
	INC	A
	ADD	HL,BC
	JR	C,FDNZ_LOOP
	SBC	HL,BC			; Restore remainder

	CP	'0'
	JR	Z,FDNZ_ZERO

	; Non-zero digit encountered: clear leading zero flag
	PUSH	AF
	XOR	A
	LD	(LEAD_ZERO_FLAG),A
	POP	AF
	LD	(DE),A
	INC	DE
	RET

FDNZ_ZERO:
	; Digit is '0': check if still leading zero
	LD	A,(LEAD_ZERO_FLAG)
	OR	A
	JR	Z,FDNZ_STORE_ZERO
	LD	A,' '			; Replace leading zero with space
	LD	(DE),A
	INC	DE
	RET

FDNZ_STORE_ZERO:
	LD	A,'0'
	LD	(DE),A
	INC	DE
	RET

RENDER_CENTERED_BOX:
	; B = line count, C = box width, HL = table of line string addresses
	LD	A,(HOST_ROWS)
	SUB	B
	SRL	A
	INC	A
	LD	D,A			; D = StartRow

	LD	A,(HOST_COLS)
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
	POP	BC

	INC	D			; Next row
	DJNZ	RCB_LOOP
	RET

;------------------------------------------------------------------------------
; INIT_BDOS_HOST_BUFFERS: Resolve BDOS DMA and FCB buffers in Common RAM
; Host API (+94) provides pointer to 128B DMA buffer in Common RAM (>= 0x8000).
; Host API (+96) provides pointer to 36B FCB buffer in Common RAM (>= 0x8000).
;------------------------------------------------------------------------------
INIT_BDOS_HOST_BUFFERS:
	LD	HL,(HOST_API_PTR)
	LD	DE,94			; Offset +94: Common RAM DMA buffer
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(SAVE_DMA_PTR),DE

	LD	HL,(HOST_API_PTR)
	LD	DE,96			; Offset +96: Common RAM FCB buffer
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(SAVE_FCB_PTR),DE
	RET

;------------------------------------------------------------------------------
; Full-Screen Help Screen (Ctrl+K)
; Authoritative 22-line Help layout conforming to docs/UI_UX_DESIGN.md
;------------------------------------------------------------------------------
MD_SHOW_HELP:
	; Disable visual column windowing during help screen rendering
	LD	A,1
	LD	(LINE_VIS_COL_DISABLE),A

	; Calculate vertical top padding: ((HOST_ROWS - 1) - 22) / 2
	LD	A,(HOST_ROWS)
	DEC	A			; Text rows available (23 in 80x24)
	SUB	22			; 23 - 22 = 1 (80x24)
	JR	Z,MRHS_NO_TOP_PAD
	JR	C,MRHS_NO_TOP_PAD
	SRL	A			; 0 in 80x24, 8 in 120x40
	LD	(MD_HELP_TOP_PAD),A
	JR	MRHS_TOP_PAD_DONE
MRHS_NO_TOP_PAD:
	XOR	A
	LD	(MD_HELP_TOP_PAD),A
MRHS_TOP_PAD_DONE:

	; Calculate horizontal left padding for help body:
	; ((HOST_COLS - 80) / 2)
	LD	A,(HOST_COLS)
	SUB	80
	JR	Z,MRHS_NO_LEFT_PAD
	JR	C,MRHS_NO_LEFT_PAD
	SRL	A			; 0 in 80x24, 20 in 120x40
	LD	(MD_HELP_LEFT_PAD),A
	JR	MRHS_LEFT_PAD_DONE
MRHS_NO_LEFT_PAD:
	XOR	A
	LD	(MD_HELP_LEFT_PAD),A
MRHS_LEFT_PAD_DONE:

	CALL	CALL_HOST_HIDE_CUR
	LD	DE,STR_MD_CLEAR_SCREEN
	CALL	CALL_HOST_PRINT

	; 1. Top margin blank tildes (if any)
	LD	A,(MD_HELP_TOP_PAD)
	OR	A
	JR	Z,MRHS_TOP_PADDING_DONE
	LD	B,A
MRHS_TOP_PADDING_LOOP:
	CALL	MD_PRINT_TILDE_CRLF
	DJNZ	MRHS_TOP_PADDING_LOOP
MRHS_TOP_PADDING_DONE:

	; 2. Content Block Row 1: Horizontal Rule ('=')
	CALL	MD_PRINT_HR_EQUAL

	; 3. Content Block Row 2: Centered Title
	CALL	MD_RENDER_HELP_TITLE

	; 4. Content Block Row 3: Horizontal Rule ('=')
	CALL	MD_PRINT_HR_EQUAL

	; 5. Content Block Rows 4..20: Help Key Descriptions (17 lines)
	CALL	MD_RENDER_HELP_BODY

	; 6. Content Block Row 21: Horizontal Dash Rule ('-')
	CALL	MD_PRINT_HR_DASH

	; 7. Content Block Row 22: Centered Return Prompt
	CALL	MD_RENDER_HELP_FOOTER

	; 8. Bottom margin blank tildes:
	; (HOST_ROWS - 1) - MD_HELP_TOP_PAD - 22
	LD	A,(HOST_ROWS)
	DEC	A			; Text rows available
	LD	HL,MD_HELP_TOP_PAD
	SUB	(HL)
	SUB	22
	JR	Z,MRHS_BOTTOM_DONE
	JR	C,MRHS_BOTTOM_DONE
	LD	B,A
MRHS_BOTTOM_LOOP:
	CALL	MD_PRINT_TILDE_CRLF
	DJNZ	MRHS_BOTTOM_LOOP
MRHS_BOTTOM_DONE:

	; 9. Row HOST_ROWS: Status Bar
	CALL	RENDER_MD_STATUS_BAR
	LD	DE,STR_MD_CURSOR_HOME
	CALL	CALL_HOST_PRINT
	CALL	CALL_HOST_HIDE_CUR

MD_HELP_KEY_LOOP:
	CALL	CALL_HOST_GETKEY
	CP	17			; Ctrl+Q: Exit SE Editor
	JP	Z,MD_EXIT_QUIT
	CP	27			; ESC
	JR	NZ,MD_HELP_DONE

	; Standalone ESC or escape sequence -> drain extra keys
MD_HELP_DRAIN_ESC:
	CALL	CALL_HOST_CHECK_KEY
	OR	A
	JR	Z,MD_HELP_DONE
	CALL	CALL_HOST_GETKEY
	JR	MD_HELP_DRAIN_ESC

MD_HELP_DONE:
	XOR	A
	LD	(LINE_VIS_COL_DISABLE),A
	JP	MD_VIEW_LOOP

; Helper: Print '~' followed by CRLF
MD_PRINT_TILDE_CRLF:
	LD	A,'~'
	CALL	CALL_HOST_PUTC
	LD	A,13
	CALL	CALL_HOST_PUTC
	LD	A,10
	CALL	CALL_HOST_PUTC
	RET

; Helper: Render Row 1 & 3 Horizontal Rule of '=' across HOST_COLS
MD_PRINT_HR_EQUAL:
	LD	A,'~'
	CALL	CALL_HOST_PUTC
	LD	A,(HOST_COLS)
	DEC	A
	LD	B,A
MPHE_LOOP:
	LD	A,'='
	CALL	CALL_HOST_PUTC
	DJNZ	MPHE_LOOP
	LD	A,13
	CALL	CALL_HOST_PUTC
	LD	A,10
	CALL	CALL_HOST_PUTC
	RET

; Helper: Render Row 21 Horizontal Dash Rule of '-' across HOST_COLS
MD_PRINT_HR_DASH:
	LD	A,'~'
	CALL	CALL_HOST_PUTC
	LD	A,(HOST_COLS)
	DEC	A
	LD	B,A
MPHD_LOOP:
	LD	A,'-'
	CALL	CALL_HOST_PUTC
	DJNZ	MPHD_LOOP
	LD	A,13
	CALL	CALL_HOST_PUTC
	LD	A,10
	CALL	CALL_HOST_PUTC
	RET

; Helper: Render Row 2 Centered Title
MD_RENDER_HELP_TITLE:
	LD	A,'~'
	CALL	CALL_HOST_PUTC
	LD	A,(HOST_COLS)
	SUB	20			; Title string length without CRLF
	SRL	A
	DEC	A
	LD	B,A
MRHT_PAD_LOOP:
	LD	A,' '
	CALL	CALL_HOST_PUTC
	DJNZ	MRHT_PAD_LOOP
	LD	DE,STR_MD_HELP_TITLE
	CALL	CALL_HOST_PRINT
	RET

; Helper: Render Row 22 Centered Return Prompt
MD_RENDER_HELP_FOOTER:
	LD	A,'~'
	CALL	CALL_HOST_PUTC
	LD	A,(HOST_COLS)
	SUB	25			; Return prompt length without CRLF
	SRL	A
	DEC	A
	LD	B,A
MRHF_PAD_LOOP:
	LD	A,' '
	CALL	CALL_HOST_PUTC
	DJNZ	MRHF_PAD_LOOP
	LD	DE,STR_MD_HELP_RETURN_PROMPT
	CALL	CALL_HOST_PRINT
	RET

; Helper: Render Rows 4..20 Help Key Descriptions (17 lines)
MD_RENDER_HELP_BODY:
	LD	HL,STR_MD_HELP_BODY
MRHB_LINE_START:
	LD	A,(HL)
	CP	'$'
	RET	Z			; End of help body

	; Column 0: '~'
	LD	A,'~'
	CALL	CALL_HOST_PUTC

	; Left horizontal padding spaces (if any)
	LD	A,(MD_HELP_LEFT_PAD)
	OR	A
	JR	Z,MRHB_CHAR_LOOP
	LD	B,A
MRHB_PAD_LOOP:
	LD	A,' '
	CALL	CALL_HOST_PUTC
	DJNZ	MRHB_PAD_LOOP

MRHB_CHAR_LOOP:
	LD	A,(HL)
	INC	HL
	CALL	CALL_HOST_PUTC
	CP	10			; Line Feed ends current line
	JR	NZ,MRHB_CHAR_LOOP
	JR	MRHB_LINE_START

;------------------------------------------------------------------------------
; INIT_DOCUMENT_FILENAME: Initialize CURRENT_MD_NAME and SAVE_FILENAME_BUF
; Reads WORK_FCB from HOST_API table at offset HOST_API_OFF_WORK_FCB (89).
; CURRENT_MD_NAME format: 14 chars with '#' marker, e.g. "README.MD#    "
; SAVE_FILENAME_BUF format: null-terminated default save name, e.g. "README.TXT"
;------------------------------------------------------------------------------
INIT_DOCUMENT_FILENAME:
	CALL	CHECK_DOC_IS_FAT
	JP	NZ,IDFN_FAT_DOC

	LD	HL,(HOST_API_PTR)
	LD	DE,89			; Offset +89: WORK_FCB pointer
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = WORK_FCB address
	PUSH	DE

	; 1. Format CURRENT_MD_NAME (14 chars)
	LD	HL,CURRENT_MD_NAME
	LD	C,0			; C = character count emitted (0..14)

	; Check drive byte (DE+0)
	LD	A,(DE)
	OR	A
	JR	Z,IDFN_NO_DRIVE
	ADD	A,'A' - 1
	LD	(HL),A
	INC	HL
	INC	C
	LD	A,':'
	LD	(HL),A
	INC	HL
	INC	C

IDFN_NO_DRIVE:
	; Copy name bytes (DE+1..+8) up to 8 chars
	PUSH	DE
	INC	DE			; DE points to name
	LD	B,8
IDFN_NAME_LOOP:
	LD	A,(DE)
	CP	' '
	JR	Z,IDFN_NAME_END
	OR	A
	JR	Z,IDFN_NAME_END
	LD	A,C
	CP	13			; Reserve 1 char for '#'
	JR	NC,IDFN_NAME_END
	LD	A,(DE)
	LD	(HL),A
	INC	HL
	INC	DE
	INC	C
	DJNZ	IDFN_NAME_LOOP
IDFN_NAME_END:
	POP	DE

	; Check extension bytes (DE+9..+11)
	PUSH	DE
	LD	(HL_SAVE),HL
	LD	HL,9
	ADD	HL,DE
	EX	DE,HL			; DE points to ext
	LD	HL,(HL_SAVE)
	LD	A,(DE)
	CP	' '
	JR	Z,IDFN_EXT_END
	OR	A
	JR	Z,IDFN_EXT_END

	; Extension present: emit '.'
	LD	A,C
	CP	13
	JR	NC,IDFN_EXT_END
	LD	A,'.'
	LD	(HL),A
	INC	HL
	INC	C

	LD	B,3
IDFN_EXT_LOOP:
	LD	A,(DE)
	CP	' '
	JR	Z,IDFN_EXT_END
	OR	A
	JR	Z,IDFN_EXT_END
	LD	A,C
	CP	13
	JR	NC,IDFN_EXT_END
	LD	A,(DE)
	LD	(HL),A
	INC	HL
	INC	DE
	INC	C
	DJNZ	IDFN_EXT_LOOP

IDFN_EXT_END:
	POP	DE

	; Check if any name was emitted; if not, use "README.MD"
	LD	A,C
	OR	A
	JR	NZ,IDFN_EMIT_MARKER
	LD	DE,STR_DEFAULT_NAME_BASE
	CALL	STRCPY_FAST
	LD	C,9			; "README.MD" length

IDFN_EMIT_MARKER:
	; Emit '#' rendered marker
	LD	A,'#'
	LD	(HL),A
	INC	HL
	INC	C

	; Pad remaining space up to 14 characters
IDFN_PAD_LOOP:
	LD	A,C
	CP	14
	JR	NC,IDFN_PAD_DONE
	LD	A,' '
	LD	(HL),A
	INC	HL
	INC	C
	JR	IDFN_PAD_LOOP

IDFN_PAD_DONE:
	XOR	A
	LD	(HL),A			; Null terminate CURRENT_MD_NAME

	; 2. Format default SAVE_FILENAME_BUF (<NAME>.TXT)
	POP	DE			; Restore WORK_FCB address
	LD	HL,SAVE_FILENAME_BUF

	; Drive prefix if present
	LD	A,(DE)
	OR	A
	JR	Z,IDFN_SAVE_NO_DRV
	ADD	A,'A' - 1
	LD	(HL),A
	INC	HL
	LD	A,':'
	LD	(HL),A
	INC	HL

IDFN_SAVE_NO_DRV:
	; Copy up to 8 name characters
	PUSH	DE
	INC	DE
	LD	B,8
	LD	C,0			; Name chars copied
IDFN_SAVE_NAME_LOOP:
	LD	A,(DE)
	CP	' '
	JR	Z,IDFN_SAVE_NAME_END
	OR	A
	JR	Z,IDFN_SAVE_NAME_END
	LD	(HL),A
	INC	HL
	INC	DE
	INC	C
	DJNZ	IDFN_SAVE_NAME_LOOP

IDFN_SAVE_NAME_END:
	POP	DE
	LD	A,C
	OR	A
	JR	NZ,IDFN_SAVE_APPEND_EXT
	; If name was empty, default to "OUTPUT"
	LD	DE,STR_DEFAULT_SAVE_BASE
	CALL	STRCPY_FAST

IDFN_SAVE_APPEND_EXT:
	LD	DE,STR_DEFAULT_SAVE_EXT	; ".TXT"
	CALL	STRCPY_FAST
	XOR	A
	LD	(HL),A
	RET

IDFN_FAT_DOC:
	; Document is from FAT volume
	; 1. Format CURRENT_MD_NAME (14 chars), e.g. "U2:TESTA.MD#  "
	LD	HL,CURRENT_MD_NAME
	LD	C,0			; Character count

	; Emit 'U'
	LD	A,'U'
	LD	(HL),A
	INC	HL
	INC	C

	; Emit unit digit if not 0xFF
	CALL	GET_FAT_DOC_UNIT	; A = unit (0..7, or 0xFF)
	CP	0FFH
	JR	Z,IDFN_FD_COLON
	ADD	A,'0'
	LD	(HL),A
	INC	HL
	INC	C

IDFN_FD_COLON:
	LD	A,':'
	LD	(HL),A
	INC	HL
	INC	C

	; Find filename start in FAT_EXPORT_PATH
	CALL	GET_FAT_DOC_PATH	; DE = path (e.g. "/TESTA.MD")
	; Scan forward to find start of basename (after last '/')
	PUSH	DE
IDFN_FD_FIND_NAME:
	LD	A,(DE)
	OR	A
	JR	Z,IDFN_FD_FOUND_NAME
	CP	'/'
	JR	NZ,IDFN_FD_NEXT_CH
	; Found slash: next char is start of name
	POP	AF			; Discard old saved
	INC	DE
	PUSH	DE
	JR	IDFN_FD_FIND_NAME
IDFN_FD_NEXT_CH:
	INC	DE
	JR	IDFN_FD_FIND_NAME

IDFN_FD_FOUND_NAME:
	POP	DE			; DE = pointer to basename
	PUSH	DE			; Save pointer for SAVE_FILENAME_BUF

	; Copy basename up to 13 chars (reserving 1 char for '#')
IDFN_FD_NAME_LOOP:
	LD	A,(DE)
	OR	A
	JR	Z,IDFN_FD_NAME_END
	CP	' '
	JR	Z,IDFN_FD_NAME_END
	LD	A,C
	CP	13			; Reserve 1 char for '#'
	JR	NC,IDFN_FD_NAME_END
	LD	A,(DE)
	LD	(HL),A
	INC	HL
	INC	DE
	INC	C
	JR	IDFN_FD_NAME_LOOP

IDFN_FD_NAME_END:
	; Emit '#' rendered marker
	LD	A,'#'
	LD	(HL),A
	INC	HL
	INC	C

	; Pad remaining space up to 14 characters
IDFN_FD_PAD_LOOP:
	LD	A,C
	CP	14
	JR	NC,IDFN_FD_PAD_DONE
	LD	A,' '
	LD	(HL),A
	INC	HL
	INC	C
	JR	IDFN_FD_PAD_LOOP

IDFN_FD_PAD_DONE:
	XOR	A
	LD	(HL),A			; Null terminate CURRENT_MD_NAME

	; 2. Format default SAVE_FILENAME_BUF (<U<n>:><BASE>.TXT)
	POP	DE			; DE = basename pointer
	LD	HL,SAVE_FILENAME_BUF

	; Emit 'U'
	LD	A,'U'
	LD	(HL),A
	INC	HL

	; Emit unit digit if not 0xFF
	CALL	GET_FAT_DOC_UNIT
	CP	0FFH
	JR	Z,IDFN_FD_SAVE_COLON
	ADD	A,'0'
	LD	(HL),A
	INC	HL

IDFN_FD_SAVE_COLON:
	LD	A,':'
	LD	(HL),A
	INC	HL

	; Copy basename up to '.' or end
	LD	B,8			; Max 8 chars of base name
	LD	C,0			; Chars copied
IDFN_FD_BASE_LOOP:
	LD	A,(DE)
	OR	A
	JR	Z,IDFN_FD_BASE_END
	CP	'.'
	JR	Z,IDFN_FD_BASE_END
	CP	' '
	JR	Z,IDFN_FD_BASE_END
	LD	(HL),A
	INC	HL
	INC	DE
	INC	C
	DJNZ	IDFN_FD_BASE_LOOP

IDFN_FD_BASE_END:
	LD	A,C
	OR	A
	JR	NZ,IDFN_FD_SAVE_EXT
	; If empty, use "OUTPUT"
	LD	DE,STR_DEFAULT_SAVE_BASE
	CALL	STRCPY_FAST

IDFN_FD_SAVE_EXT:
	LD	DE,STR_DEFAULT_SAVE_EXT	; ".TXT"
	CALL	STRCPY_FAST
	XOR	A
	LD	(HL),A
	RET

STR_DEFAULT_NAME_BASE:	DB	"README.MD", 0
STR_DEFAULT_SAVE_BASE:	DB	"OUTPUT", 0
STR_DEFAULT_SAVE_EXT:	DB	".TXT", 0

; Temporary storage for HL during 16-bit math
HL_SAVE:	DW	0

;------------------------------------------------------------------------------
; MD_DO_SAVE: Interactive file save via Host Tier 1 Save File UI (Ctrl+S)
; Copies default prefilled filename (SAVE_FILENAME_BUF) to Common RAM DMA,
; invokes Host API (+98), and on confirmation executes streaming render.
;------------------------------------------------------------------------------
MD_DO_SAVE:
	; Copy prefill filename (SAVE_FILENAME_BUF) to Common RAM DMA
	LD	HL,SAVE_FILENAME_BUF
	LD	DE,(SAVE_DMA_PTR)
MD_DS_CPY_LOOP:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	JR	Z,MD_DS_CPY_DONE
	INC	HL
	INC	DE
	JR	MD_DS_CPY_LOOP

MD_DS_CPY_DONE:
	; Invoke Host Tier 1 Save File UI trampoline (+98)
	CALL	CALL_HOST_SAVE_UI
	JR	C,MD_SAVE_ABORTED

	; Check if saved target is FAT filesystem or CP/M
	CALL	CHECK_DOC_IS_FAT
	JR	NZ,MD_SAVE_FAT

	; Host confirmed CP/M save: execute streaming render to (SAVE_FCB_PTR)
	CALL	EXECUTE_SAVE_FILE
	JR	MD_SAVE_ABORTED

MD_SAVE_FAT:
	; Host confirmed FAT save: execute streaming render to FAT volume
	CALL	EXECUTE_SAVE_FAT_FILE

MD_SAVE_ABORTED:
	CALL	CALL_HOST_HIDE_CUR
	JP	MD_VIEW_LOOP

;------------------------------------------------------------------------------
; EXECUTE_SAVE_FILE: Render all document lines and write to CP/M file
; Uses Host BDOS trampoline (+91) with buffers in Common RAM.
; Preserves all host screen and document state.
;------------------------------------------------------------------------------
EXECUTE_SAVE_FILE:
	; 1. Set BDOS DMA buffer to (SAVE_DMA_PTR) (BDOS call 26)
	LD	DE,(SAVE_DMA_PTR)
	LD	C,26
	CALL	CALL_HOST_BDOS

	; 2. Delete existing file if present (BDOS call 19)
	LD	DE,(SAVE_FCB_PTR)
	LD	C,19
	CALL	CALL_HOST_BDOS

	; Clear current record, extent, and allocation map in (SAVE_FCB_PTR)
	LD	HL,(SAVE_FCB_PTR)
	LD	DE,12
	ADD	HL,DE
	LD	B,24
ESF_CLEAR_FCB:
	LD	(HL),0
	INC	HL
	DJNZ	ESF_CLEAR_FCB

	; 3. Create new file (BDOS call 22)
	LD	DE,(SAVE_FCB_PTR)
	LD	C,22
	CALL	CALL_HOST_BDOS
	CP	0FFH
	JR	Z,ESF_RESTORE_DMA

	; Initialize DMA save stream state
	XOR	A
	LD	(SAVE_DMA_INDEX),A
	LD	A,1
	LD	(IS_SAVING_RENDERED),A

	; Save and reset code block tracking state for complete document render
	LD	HL,(TOP_VISIBLE_ROW)
	PUSH	HL
	LD	HL,(CACHE_FENCE_ROW)
	PUSH	HL
	LD	A,(CACHE_FENCE_STATE)
	PUSH	AF

	XOR	A
	LD	(IN_CODE_BLOCK),A

	; Iterate all document lines: LIDX = 0 .. DOC_TOTAL_LINES - 1
	LD	HL,0
	LD	(CURRENT_DOC_ROW),HL

ESF_LINE_LOOP:
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	HL,(CURRENT_DOC_ROW)
	CALL	CMP_HL_DE
	JR	NC,ESF_ALL_LINES_DONE

	; Checkout line into ACTIVE_LINE_BUF
	CALL	CALL_HOST_CHECKOUT	; BC = length

	; Parse and render line (routed through SAVE_STREAM_PUTC/PRINT)
	CALL	PARSE_AND_RENDER_MD_LINE

	; Append CRLF (0x0D, 0x0A)
	LD	A,13
	CALL	SAVE_STREAM_PUTC
	LD	A,10
	CALL	SAVE_STREAM_PUTC

	; Advance CURRENT_DOC_ROW
	LD	HL,(CURRENT_DOC_ROW)
	INC	HL
	LD	(CURRENT_DOC_ROW),HL
	JR	ESF_LINE_LOOP

ESF_ALL_LINES_DONE:
	; Flush remaining sector buffer (pad with 1AH)
	CALL	SAVE_STREAM_FLUSH

	; Restore code block tracking state
	POP	AF
	LD	(CACHE_FENCE_STATE),A
	POP	HL
	LD	(CACHE_FENCE_ROW),HL
	POP	HL
	LD	(TOP_VISIBLE_ROW),HL

	; Close output file (BDOS call 16)
	LD	DE,(SAVE_FCB_PTR)
	LD	C,16
	CALL	CALL_HOST_BDOS

	XOR	A
	LD	(IS_SAVING_RENDERED),A

ESF_RESTORE_DMA:
	; Restore standard CP/M default DMA buffer at 0x0080
	LD	DE,0080H
	LD	C,26
	CALL	CALL_HOST_BDOS
	RET

;------------------------------------------------------------------------------
; EXECUTE_SAVE_FAT_FILE: Render all document lines and stream to FAT volume
;------------------------------------------------------------------------------
EXECUTE_SAVE_FAT_FILE:
	; 1. Prepare VFS request packet for OPEN_FILE (with flags = 1 for write)
	LD	A,5			; VFS_CMD_OPEN_FILE
	LD	(VFS_PKT_CMD),A
	CALL	GET_FAT_DOC_UNIT
	LD	(VFS_PKT_UNIT),A
	XOR	A
	LD	(VFS_PKT_STATUS),A
	INC	A			; flags = 1: FA_CREATE_ALWAYS | FA_WRITE
	LD	(VFS_PKT_FLAGS),A
	CALL	GET_FAT_DOC_PATH	; DE = pointer to FAT_DOC_PATH
	LD	(VFS_PKT_PATH),DE
	LD	HL,(SAVE_DMA_PTR)
	LD	(VFS_PKT_BUFFER),HL
	LD	HL,128
	LD	(VFS_PKT_BUFSIZE),HL

	LD	DE,VFS_PKT_CMD
	CALL	CALL_HOST_VFS_EXEC
	RET	C			; Error opening file

	; Initialize DMA save stream state
	XOR	A
	LD	(SAVE_DMA_INDEX),A
	LD	A,1
	LD	(IS_SAVING_RENDERED),A

	; Save and reset code block tracking state for complete document render
	LD	HL,(TOP_VISIBLE_ROW)
	PUSH	HL
	LD	HL,(CACHE_FENCE_ROW)
	PUSH	HL
	LD	A,(CACHE_FENCE_STATE)
	PUSH	AF

	XOR	A
	LD	(IN_CODE_BLOCK),A

	; Iterate all document lines: LIDX = 0 .. DOC_TOTAL_LINES - 1
	LD	HL,0
	LD	(CURRENT_DOC_ROW),HL

ESFF_LINE_LOOP:
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	HL,(CURRENT_DOC_ROW)
	CALL	CMP_HL_DE
	JR	NC,ESFF_ALL_LINES_DONE

	; Checkout line into ACTIVE_LINE_BUF
	CALL	CALL_HOST_CHECKOUT	; BC = length

	; Parse and render line (routed through SAVE_STREAM_PUTC/PRINT)
	CALL	PARSE_AND_RENDER_MD_LINE

	; Append CRLF (0x0D, 0x0A)
	LD	A,13
	CALL	SAVE_STREAM_PUTC
	LD	A,10
	CALL	SAVE_STREAM_PUTC

	; Advance CURRENT_DOC_ROW
	LD	HL,(CURRENT_DOC_ROW)
	INC	HL
	LD	(CURRENT_DOC_ROW),HL
	JR	ESFF_LINE_LOOP

ESFF_ALL_LINES_DONE:
	; Flush remaining sector buffer to FAT
	CALL	SAVE_STREAM_FLUSH

	; Restore code block tracking state
	POP	AF
	LD	(CACHE_FENCE_STATE),A
	POP	HL
	LD	(CACHE_FENCE_ROW),HL
	POP	HL
	LD	(TOP_VISIBLE_ROW),HL

	; Close output file (VFS_CMD_CLOSE_FILE = 7)
	LD	A,7
	LD	(VFS_PKT_CMD),A
	LD	DE,VFS_PKT_CMD
	CALL	CALL_HOST_VFS_EXEC

	XOR	A
	LD	(IS_SAVING_RENDERED),A
	RET

;------------------------------------------------------------------------------
; SAVE_STREAM_PUTC: Write character to (SAVE_DMA_PTR), flushing every 128 bytes
; Input: A = character
; Preserves: HL, BC, DE
;------------------------------------------------------------------------------
SAVE_STREAM_PUTC:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	PUSH	AF

	LD	HL,(SAVE_DMA_PTR)
	LD	A,(SAVE_DMA_INDEX)
	LD	E,A
	LD	D,0
	ADD	HL,DE
	POP	AF
	LD	(HL),A

	LD	A,(SAVE_DMA_INDEX)
	INC	A
	LD	(SAVE_DMA_INDEX),A
	CP	128
	JR	C,SSP_DONE

	; Buffer full: check if saving to FAT or CP/M
	CALL	CHECK_DOC_IS_FAT
	JR	NZ,SSP_FLUSH_FAT

	; CP/M buffer full: write 128-byte sector via BDOS call 21
	LD	DE,(SAVE_FCB_PTR)
	LD	C,21
	CALL	CALL_HOST_BDOS

	XOR	A
	LD	(SAVE_DMA_INDEX),A
	JR	SSP_DONE

SSP_FLUSH_FAT:
	; FAT buffer full: write 128 bytes via VFS_CMD_WRITE_CHUNK (10)
	CALL	VFS_WRITE_CURRENT_DMA
	XOR	A
	LD	(SAVE_DMA_INDEX),A

SSP_DONE:
	POP	DE
	POP	BC
	POP	HL
	RET

;------------------------------------------------------------------------------
; SAVE_STREAM_PRINT: Write string to file, suppressing STR_CLEAR_EOL (\x1b[K)
; Input: DE = pointer to null-terminated string
; Preserves: HL, BC, DE
;------------------------------------------------------------------------------
SAVE_STREAM_PRINT:
	PUSH	HL
	PUSH	BC
	PUSH	DE

	; Check if string is STR_CLEAR_EOL (\x1b, '[', 'K', 0)
	LD	A,(DE)
	CP	27
	JR	NZ,SSP_OUTPUT_STR
	INC	DE
	LD	A,(DE)
	CP	'['
	JR	NZ,SSP_REWIND_1
	INC	DE
	LD	A,(DE)
	CP	'K'
	JR	NZ,SSP_REWIND_2
	; Matches \x1b[K: drop without writing to file
	POP	DE
	POP	BC
	POP	HL
	RET

SSP_REWIND_2:
	DEC	DE
SSP_REWIND_1:
	DEC	DE

SSP_OUTPUT_STR:
	LD	A,(DE)
	OR	A
	JR	Z,SSP_STR_DONE
	CALL	SAVE_STREAM_PUTC
	INC	DE
	JR	SSP_OUTPUT_STR

SSP_STR_DONE:
	POP	DE
	POP	BC
	POP	HL
	RET

;------------------------------------------------------------------------------
; SAVE_STREAM_FLUSH: Pad partial sector with 1AH (CP/M EOF) and write
; For FAT files, flushes remaining SAVE_DMA_INDEX bytes without 1AH padding.
;------------------------------------------------------------------------------
SAVE_STREAM_FLUSH:
	LD	A,(SAVE_DMA_INDEX)
	OR	A
	RET	Z

	CALL	CHECK_DOC_IS_FAT
	JR	NZ,SSF_FLUSH_FAT

SSF_PAD_LOOP:
	LD	A,1AH
	CALL	SAVE_STREAM_PUTC
	LD	A,(SAVE_DMA_INDEX)
	OR	A
	JR	NZ,SSF_PAD_LOOP
	RET

SSF_FLUSH_FAT:
	CALL	VFS_WRITE_CURRENT_DMA
	XOR	A
	LD	(SAVE_DMA_INDEX),A
	RET

;------------------------------------------------------------------------------
; VFS_WRITE_CURRENT_DMA: Write SAVE_DMA_INDEX bytes from (SAVE_DMA_PTR) to FAT
;------------------------------------------------------------------------------
VFS_WRITE_CURRENT_DMA:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	A,(SAVE_DMA_INDEX)
	OR	A
	JR	Z,VWCD_DONE
	LD	L,A
	LD	H,0
	LD	(VFS_PKT_BUFSIZE),HL
	LD	A,10			; VFS_CMD_WRITE_CHUNK
	LD	(VFS_PKT_CMD),A
	LD	DE,VFS_PKT_CMD
	CALL	CALL_HOST_VFS_EXEC
VWCD_DONE:
	POP	DE
	POP	BC
	POP	HL
	RET

;------------------------------------------------------------------------------
; Host API Trampoline Wrappers (Offsets defined in src/include/plugin.inc)
; All routines preserve registers.
;------------------------------------------------------------------------------
CALL_HOST_SAVE_UI:
	; Invokes Host Tier 1 Save File UI
	; Output: Carry = 0 on confirm, Carry = 1 on cancel
	; Preserves: BC, DE, HL
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	DE,98			; Offset +98: TRAMP_SAVE_PLUGIN_UI
	ADD	HL,DE
	CALL	CALL_HL_ENTRY
	POP	DE
	POP	BC
	POP	HL
	RET

CALL_HOST_VFS_EXEC:
	; Input: DE = pointer to 16-byte FatVfsRequest packet
	; Output: Carry = 0 on success, Carry = 1 on error
	; Preserves: BC, DE, HL
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,101			; Offset +101: TRAMP_VFS_EXEC
	ADD	HL,BC
	POP	DE
	PUSH	DE
	CALL	CALL_HL_ENTRY
	POP	DE
	POP	BC
	POP	HL
	RET

CHECK_DOC_IS_FAT:
	; Output: Z flag set if CP/M, NZ if FAT
	; Preserves: BC, DE, HL
	PUSH	HL
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	DE,104			; Offset +104: PTR_DOC_IS_FAT
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = pointer to DOC_IS_FAT
	LD	A,(DE)
	OR	A
	POP	DE
	POP	HL
	RET

GET_FAT_DOC_UNIT:
	; Output: A = FAT_DOC_UNIT (0..7, or 0xFF)
	; Preserves: BC, DE, HL
	PUSH	HL
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	DE,106			; Offset +106: PTR_FAT_DOC_UNIT
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = pointer to FAT_DOC_UNIT
	LD	A,(DE)
	POP	DE
	POP	HL
	RET

GET_FAT_DOC_PATH:
	; Output: DE = pointer to FAT_DOC_PATH (null-terminated DOS path)
	; Preserves: BC, HL
	PUSH	HL
	LD	HL,(HOST_API_PTR)
	LD	DE,108			; Offset +108: PTR_FAT_DOC_PATH
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = pointer to FAT_DOC_PATH
	POP	HL
	RET

CALL_HOST_BDOS:
	; Input: C = BDOS function, DE = parameter
	; Output: A = return status
	; Preserves: BC, DE, HL
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,91			; Offset +91: TRAMP_BDOS
	ADD	HL,BC
	POP	DE
	POP	BC
	CALL	CALL_HL_ENTRY		; Jump to TRAMP_BDOS
	POP	HL
	RET

CALL_HOST_CHECKOUT:
	; Input: HL = target line index (0-based)
	; Output: BC = line length, ACTIVE_LINE_BUF populated
	; Preserves: DE
	PUSH	DE
	LD	DE,(HOST_API_PTR)
	PUSH	HL
	EX	DE,HL
	LD	DE,18			; Offset +18: HOST_CHECKOUT_LINE
	ADD	HL,DE
	EX	DE,HL			; DE = target entry
	POP	HL			; HL = target doc row
	CALL	CALL_DE_ENTRY		; Returns BC = line length
	POP	DE
	RET

CALL_HOST_PUTC:
	; Input: A = character
	; Preserves: HL, BC, DE
	LD	(SAVED_PUTC_A),A
	LD	A,(IS_SAVING_RENDERED)
	OR	A
	JR	Z,CHP_NOT_SAVING
	LD	A,(SAVED_PUTC_A)
	JP	SAVE_STREAM_PUTC

CHP_NOT_SAVING:

	PUSH	HL
	PUSH	BC
	PUSH	DE

	; Check if visual column windowing is disabled (status bar / help)
	LD	A,(LINE_VIS_COL_DISABLE)
	OR	A
	JR	NZ,CHP_EMIT_DIRECT

	; Check if character is printable (A >= 32)
	LD	A,(SAVED_PUTC_A)
	CP	32
	JR	C,CHP_EMIT_DIRECT	; Control code / escape -> emit directly

	; Track visual column for this line (0-based)
	LD	A,(LINE_VIS_COL)
	INC	A
	LD	(LINE_VIS_COL),A
	DEC	A			; A = visual column index (0-based)

	; Check if column < VIEW_LEFT_COL
	LD	HL,VIEW_LEFT_COL
	SUB	(HL)
	JR	C,CHP_SKIP_RESTORE	; Col < VIEW_LEFT_COL -> skip

	; Check if column >= MAX_LINE_COLS
	LD	HL,MAX_LINE_COLS
	CP	(HL)
	JR	NC,CHP_SKIP_RESTORE	; Col >= MAX_LINE_COLS -> skip

CHP_EMIT_DIRECT:
	LD	A,(SAVED_PUTC_A)
	LD	HL,(HOST_API_PTR)
	LD	DE,24			; Offset +24: PUTC
	ADD	HL,DE
	CALL	CALL_HL_ENTRY

CHP_SKIP_RESTORE:
	POP	DE
	POP	BC
	POP	HL
	RET

CALL_HOST_PRINT:
	; Input: DE = pointer to null-terminated string
	; Preserves: HL, BC, DE
	LD	A,(IS_SAVING_RENDERED)
	OR	A
	JP	NZ,SAVE_STREAM_PRINT
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,27			; Offset +27: PRINT_STR
	ADD	HL,BC
	CALL	CALL_HL_ENTRY
	POP	DE
	POP	BC
	POP	HL
	RET

CALL_HOST_GETKEY:
	; Output: A = key code
	; Preserves: HL, BC, DE
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,30			; Offset +30: GET_KEY
	ADD	HL,BC
	CALL	CALL_HL_ENTRY
	POP	DE
	POP	BC
	POP	HL
	RET

CALL_HOST_CHECK_KEY:
	; Output: Zero flag set if no key, NZ if key ready
	; Preserves: HL, BC, DE
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,46			; Offset +46: CHECK_KEY_READY
	ADD	HL,BC
	CALL	CALL_HL_ENTRY
	POP	DE
	POP	BC
	POP	HL
	RET

CALL_HOST_LOCATE:
	; Input: H = Row (1-based), L = Col (1-based)
	; Preserves: BC, DE
	PUSH	BC
	PUSH	DE
	LD	DE,(HOST_API_PTR)
	PUSH	HL
	EX	DE,HL
	LD	DE,52			; Offset +52: LOCATE_RC
	ADD	HL,DE
	EX	DE,HL			; DE = target entry
	POP	HL			; HL = H:Row, L:Col
	CALL	CALL_DE_ENTRY
	POP	DE
	POP	BC
	RET

CALL_HOST_HIDE_CUR:
	; Preserves: HL, BC, DE
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,76			; Offset +76: TERM_HIDE_CURSOR
	ADD	HL,BC
	CALL	CALL_HL_ENTRY
	POP	DE
	POP	BC
	POP	HL
	RET

CALL_HOST_SHOW_CUR:
	; Preserves: HL, BC, DE
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,79			; Offset +79: TERM_SHOW_CURSOR
	ADD	HL,BC
	CALL	CALL_HL_ENTRY
	POP	DE
	POP	BC
	POP	HL
	RET

CALL_HL_ENTRY:
	JP	(HL)

CALL_DE_ENTRY:
	PUSH	DE
	RET

;------------------------------------------------------------------------------
; Constant Strings & Tables
;------------------------------------------------------------------------------
STR_ANSI_RESET:		DB	27, "[0m", 0
STR_ANSI_INVERSE:	DB	27, "[7m", 0
STR_ANSI_BOLD:		DB	27, "[1m", 0
STR_ANSI_BOLD_UNDER:	DB	27, "[1;4m", 0
STR_ANSI_UNDERLINE:	DB	27, "[4m", 0
STR_CLEAR_EOL:		DB	27, "[K", 0

STR_CODE_INDENT:	DB	"  ", 0
STR_CODE_FENCE_LABEL:	DB	"--- [code block] ---", 0
STR_QUOTE_PREFIX:	DB	"| ", 0
STR_BULLET_PREFIX:	DB	"  * ", 0

STR_SB_PREFIX:		DB	"| ", 0
STR_SB_DIVIDER:		DB	" | ", 0
STR_SB_CPM_FMT:		DB	"CP/M ", 0
STR_SB_HELP_HINT:	DB	"^K: Help screen", 0
STR_SB_LINE_LBL:	DB	"Line ", 0
STR_SB_COL_LBL:		DB	" Col ", 0
STR_SB_COL_END:		DB	" |", 0

; Modal About Dialog
MD_ABOUT_TABLE:
	DW	STR_ABT_L1
	DW	STR_ABT_L2
	DW	STR_ABT_L3
	DW	STR_ABT_L4
	DW	STR_ABT_L5
	DW	STR_ABT_L6
	DW	STR_ABT_L7
	DW	STR_ABT_L8
	DW	STR_ABT_L9
	DW	STR_ABT_L10
	DW	STR_ABT_L11

STR_ABT_L1:	DB	"+------------------------------------------+", 0
STR_ABT_L2:	DB	"|          About Markdown Viewer           |", 0
STR_ABT_L3:	DB	"+------------------------------------------+", 0
STR_ABT_L4:	DB	"| Plugin Name : MARKDOWN.PRL               |", 0
STR_ABT_L5:	DB	"| Version     : "
	INCLUDE	"ver_gen/ver_markdown.inc"
	DB	"                     |", 0
STR_ABT_L6:	DB	"| Mode        : Read-Only Document Reader  |", 0
STR_ABT_L7:	DB	"| Navigation  : Up/Down, PgUp/PgDn, Home   |", 0
STR_ABT_L8:	DB	"| Exit Toggle : Press Ctrl+P or ESC        |", 0
STR_ABT_L9:	DB	"| Target ABI  : SE.COM CP/M 3 Plugin ABI   |", 0
STR_ABT_L10:	DB	"+------------------------------------------+", 0
STR_ABT_L11:	DB	"|        Press any key to continue         |", 0

; Full-Screen Help Screen Data (Ctrl+K)
STR_MD_CLEAR_SCREEN:	DB	27, "[2J", 27, "[H", 0
STR_MD_CURSOR_HOME:	DB	27, "[H", 0
STR_MD_HELP_TITLE:	DB	"MARKDOWN VIEWER KEYS", 13, 10, 0
STR_MD_HELP_RETURN_PROMPT: DB	"Press any key to continue", 13, 10, 0

STR_MD_HELP_BODY:
	DB	"  FILE & SYSTEM:",13,10
	DB	"    Ctrl+S           Save rendered text file "
	DB	"Ctrl+Q          Quit to CP/M",13,10
	DB	"    Ctrl+P / ESC     Return to editor        "
	DB	"q / Q           Return to editor",13,10
	DB	"    Ctrl+K           Markdown viewer help",13,10
	DB	13,10
	DB	"  NAVIGATION & SCROLLING:",13,10
	DB	"    Up / Down Arrow  Scroll up / down 1 line "
	DB	"Enter           Scroll down 1 line",13,10
	DB	"    Ctrl+U / PgUp    Page Up                 "
	DB	"Ctrl+V / PgDn   Page Down",13,10
	DB	"    Ctrl+A / Home    Start of line           "
	DB	"Ctrl+E / End    End of line",13,10
	DB	"    Ctrl+T / ^Home   Top of file             "
	DB	"Ctrl+G / ^End   Bottom of file",13,10
	DB	"    Left / Right     Pan left / right",13,10
	DB	13,10
	DB	"  MARKDOWN RENDERING:",13,10
	DB	"    Headers (#, ##)  Bold / inverse headers  "
	DB	"Rules (---)     Horizontal rules",13,10
	DB	"    Lists (*, -, 1.) Formatted bullet lists  "
	DB	"Tables (|)      GFM boxed grid",13,10
	DB	"    Quotes (>)       Blockquote indent bar   "
	DB	"Code (```)      Code block fence",13,10
	DB	13,10,"$"

;------------------------------------------------------------------------------
; Dynamic Variable State & Buffers
;------------------------------------------------------------------------------
ORIGINAL_DOC_ROW:	DW	0	; Host document row at launch
TOP_VISIBLE_ROW:	DW	0	; Top row currently displayed on screen
CURRENT_SCREEN_ROW:	DB	1	; Screen row 1..VIEWPORT_ROWS
CURRENT_DOC_ROW:	DW	0	; Document line index
IN_CODE_BLOCK:		DB	0	; 1 if currently inside ``` code fence
CACHE_FENCE_ROW:	DW	0	; Row index matching CACHE_FENCE_STATE
CACHE_FENCE_STATE:	DB	0	; 1 if inside ``` fence at cache row
HOST_LINE_BUF_PTR:	DW	0	; Pointer to ACTIVE_LINE_BUF
HOST_API_PTR:		DW	0	; Pointer to PLUGIN_HOST_API table

HOST_COLS:		DB	80	; Screen columns (80 or 120)
HOST_ROWS:		DB	24	; Screen rows (24 or 40)
SEP_ROW:		DB	23	; Separator row (HOST_ROWS - 1)
VIEWPORT_ROWS:		DB	22	; Number of text rows (HOST_ROWS - 2)
MAX_LINE_COLS:		DB	79	; Maximum line columns (HOST_COLS - 1)

LEAD_ZERO_FLAG:		DB	0	; Leading zero suppression flag
BASE_STYLE_PTR:		DW	0	; Active line base style (e.g. heading)
IN_BOLD_STATE:		DB	0	; 1 if inside **bold**
IN_ITALIC_STATE:	DB	0	; 1 if inside *italic*
IN_INLINE_CODE:		DB	0	; 1 if inside `code`
IN_LINK_STATE:		DB	0	; 1 if inside [link]
PSBC_START_PTR:		DW	0	; Start ptr of current inline scan
SAVED_PUTC_A:		DB	0	; Preserved byte for CALL_HOST_PUTC
IS_SAVING_RENDERED:	DB	0	; 1 if streaming rendered text to disk
SAVE_DMA_INDEX:		DB	0	; Byte offset in SAVE_DMA_BUF (0..128)
CURRENT_MD_NAME:	DS	15	; 14-char name with '#' marker + null
SAVE_FILENAME_BUF:	DS	16	; Default save filename null-terminated
TEMP_DEC_BUF:		DS	8
STATUS_BAR_BUF:		DS	82
SAVE_DMA_PTR:		DW	0	; Pointer to 128B DMA buffer
SAVE_FCB_PTR:		DW	0	; Pointer to 36B FCB buffer
IS_TABLE_HEADER:	DB	0	; 1 if table row is a header row
LAST_LINE_WAS_TABLE:	DB	0	; 1 if previous line was a table row
TABLE_COL_COUNT:	DB	0	; Number of columns (1..6)
TABLE_COL_REMAIN:	DB	0	; Loop counter for remaining columns
TABLE_WIDTH_PTR:	DW	0	; Pointer to active column width
TABLE_COL_WIDTHS:	DS	8	; Width of each column (up to 8 cols)
MD_HELP_TOP_PAD:	DB	0	; Vertical top padding for help screen
MD_HELP_LEFT_PAD:	DB	0	; Left padding for full-screen help
VIEW_LEFT_COL:		DB	0	; Viewport horizontal col offset (0..80)
LINE_VIS_COL:		DB	0	; Active line visual column counter
LINE_VIS_COL_DISABLE:	DB	0	; 1 to bypass visual column windowing
VFS_PKT_CMD:		DB	0	; +0: Command opcode (VFS_CMD_*)
VFS_PKT_UNIT:		DB	0FFH	; +1: Disk unit
VFS_PKT_STATUS:		DB	0	; +2: Status
VFS_PKT_FLAGS:		DB	0	; +3: Flags
VFS_PKT_PATH:		DW	0	; +4: Path pointer
VFS_PKT_BUFFER:		DW	0	; +6: Buffer pointer
VFS_PKT_BUFSIZE:	DW	0	; +8: Buffer capacity
VFS_PKT_COUNT:		DW	0	; +10: Output count
VFS_PKT_START_LINE:	DW	0	; +12: Start line
VFS_PKT_END_LINE:	DW	0	; +14: End line
