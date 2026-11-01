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
;   A  = 2 (Signal host to force screen & status bar redraw)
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

	; Cache pointer to ACTIVE_LINE_BUF (HOST_API + 4)
	LD	L,(IX+4)
	LD	H,(IX+5)
	LD	(HOST_LINE_BUF_PTR),HL

	; Hide cursor during viewer navigation
	CALL	CALL_HOST_HIDE_CUR

	; Initialize viewport state
	LD	HL,0
	LD	(TOP_VISIBLE_ROW),HL

	; Save current document row from host (IX+8) as start position
	LD	L,(IX+8)
	LD	H,(IX+9)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = current host document row
	LD	(TOP_VISIBLE_ROW),DE

MD_VIEW_LOOP:
	; Clamp TOP_VISIBLE_ROW <= (DOC_TOTAL_LINES - 1)
	CALL	CLAMP_VIEWPORT

	; Render 22 visible rows of markdown
	CALL	RENDER_MD_VIEWPORT

	; Render custom markdown status bar on row 24
	CALL	RENDER_MD_STATUS_BAR

MD_KEY_WAIT:
	; Get key via HOST_GET_KEY (IX+30)
	CALL	CALL_HOST_GETKEY

	; 1. Ctrl+P (16 / 0x10): Toggle Exit
	CP	16
	JP	Z,MD_EXIT_VIEWER

	; 2. ESC (27 / 0x1B): Check for VT100 sequence or standalone exit
	CP	27
	JP	Z,MD_HANDLE_ESC

	; 3. 'q' or 'Q': Exit
	CP	'q'
	JP	Z,MD_EXIT_VIEWER
	CP	'Q'
	JP	Z,MD_EXIT_VIEWER

	; 4. Navigation: Down arrow / Ctrl+X (24) / Enter (13)
	CP	24
	JP	Z,MD_NAV_DOWN
	CP	13
	JP	Z,MD_NAV_DOWN
	CP	'j'
	JP	Z,MD_NAV_DOWN

	; 5. Navigation: Up arrow / Ctrl+E (5)
	CP	5
	JP	Z,MD_NAV_UP
	CP	'k'
	JP	Z,MD_NAV_UP

	; 6. Navigation: PgDn / Ctrl+C (3) / Space (32)
	CP	3
	JP	Z,MD_NAV_PGDN
	CP	32
	JP	Z,MD_NAV_PGDN

	; 7. Navigation: PgUp / Ctrl+R (18) / Backspace (8) / DEL (127)
	CP	18
	JP	Z,MD_NAV_PGUP
	CP	8
	JP	Z,MD_NAV_PGUP
	CP	127
	JP	Z,MD_NAV_PGUP

	; 8. Navigation: Top of Document / Ctrl+G (7) / Home
	CP	7
	JP	Z,MD_NAV_TOP

	; 9. Navigation: Bottom of Document / Ctrl+T (20) / End
	CP	20
	JP	Z,MD_NAV_BOTTOM

	; Unhandled key: loop back
	JP	MD_KEY_WAIT

;------------------------------------------------------------------------------
; ESC / VT100 Sequence Handler
;------------------------------------------------------------------------------
MD_HANDLE_ESC:
	; Check if next byte is immediately available (CSI)
	CALL	CALL_HOST_CHECK_KEY
	JP	Z,MD_EXIT_VIEWER	; No byte pending -> standalone ESC

	CALL	CALL_HOST_GETKEY	; Read second byte
	CP	'['
	JR	Z,MD_HANDLE_CSI
	CP	'O'
	JR	Z,MD_HANDLE_SS3
	JP	MD_EXIT_VIEWER		; Unrecognized escape -> exit

MD_HANDLE_SS3:
	CALL	CALL_HOST_GETKEY
	CP	'H'			; SS3 H = Home
	JP	Z,MD_NAV_TOP
	CP	'F'			; SS3 F = End
	JP	Z,MD_NAV_BOTTOM
	JP	MD_KEY_WAIT

MD_HANDLE_CSI:
	CALL	CALL_HOST_GETKEY
	CP	'A'			; Up Arrow
	JP	Z,MD_NAV_UP
	CP	'B'			; Down Arrow
	JP	Z,MD_NAV_DOWN
	CP	'5'			; PgUp prefix (ESC [ 5 ~)
	JR	Z,MD_READ_TILDE_PGUP
	CP	'6'			; PgDn prefix (ESC [ 6 ~)
	JR	Z,MD_READ_TILDE_PGDN
	CP	'H'			; Home
	JP	Z,MD_NAV_TOP
	CP	'F'			; End
	JP	Z,MD_NAV_BOTTOM
	CP	'1'			; Home prefix (ESC [ 1 ~)
	JR	Z,MD_READ_TILDE_TOP
	CP	'4'			; End prefix (ESC [ 4 ~)
	JR	Z,MD_READ_TILDE_BOTTOM
	JP	MD_KEY_WAIT

MD_READ_TILDE_PGUP:
	CALL	CALL_HOST_GETKEY
	JP	MD_NAV_PGUP

MD_READ_TILDE_PGDN:
	CALL	CALL_HOST_GETKEY
	JP	MD_NAV_PGDN

MD_READ_TILDE_TOP:
	CALL	CALL_HOST_GETKEY
	JP	MD_NAV_TOP

MD_READ_TILDE_BOTTOM:
	CALL	CALL_HOST_GETKEY
	JP	MD_NAV_BOTTOM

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
	LD	BC,22			; 22 visible rows
	OR	A
	SBC	HL,BC
	JR	NC,PGUP_STORE
	LD	HL,0
PGUP_STORE:
	LD	(TOP_VISIBLE_ROW),HL
	JP	MD_VIEW_LOOP

MD_NAV_PGDN:
	LD	HL,(TOP_VISIBLE_ROW)
	LD	BC,22
	ADD	HL,BC
	LD	(TOP_VISIBLE_ROW),HL
	JP	MD_VIEW_LOOP

MD_NAV_TOP:
	LD	HL,0
	LD	(TOP_VISIBLE_ROW),HL
	JP	MD_VIEW_LOOP

MD_NAV_BOTTOM:
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	A,D
	OR	E
	JP	Z,MD_NAV_TOP
	LD	HL,DE
	LD	BC,22
	OR	A
	SBC	HL,BC
	JR	NC,BOTTOM_STORE
	LD	HL,0
BOTTOM_STORE:
	LD	(TOP_VISIBLE_ROW),HL
	JP	MD_VIEW_LOOP

;------------------------------------------------------------------------------
; Clamp Viewport: Ensure TOP_VISIBLE_ROW is in valid bounds
;------------------------------------------------------------------------------
CLAMP_VIEWPORT:
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	A,D
	OR	E
	JR	NZ,CLAMP_CHECK_MAX
	LD	HL,0
	LD	(TOP_VISIBLE_ROW),HL
	RET

CLAMP_CHECK_MAX:
	; If total lines <= 22, TOP_VISIBLE_ROW must be 0
	LD	HL,22
	CALL	CMP_DE_HL		; DE < 22?
	JR	NC,CLAMP_CHECK_TOP
	LD	HL,0
	LD	(TOP_VISIBLE_ROW),HL
	RET

CLAMP_CHECK_TOP:
	; Max top row = DE - 1
	DEC	DE
	LD	HL,(TOP_VISIBLE_ROW)
	CALL	CMP_HL_DE		; HL <= DE?
	RET	C
	RET	Z
	LD	(TOP_VISIBLE_ROW),DE
	RET

;------------------------------------------------------------------------------
; Exit Viewer Mode Cleanly
;------------------------------------------------------------------------------
MD_EXIT_VIEWER:
	CALL	CALL_HOST_SHOW_CUR
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	XOR	A			; A = 0: Clean return
	RET

INIT_ERR:
	LD	A,0FFH
	SCF
	RET

;------------------------------------------------------------------------------
; RENDER_MD_VIEWPORT: Render 22 display lines (Screen Rows 1..22)
;------------------------------------------------------------------------------
RENDER_MD_VIEWPORT:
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

	; Check if CURRENT_DOC_ROW < DOC_TOTAL_LINES
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	LD	HL,(CURRENT_DOC_ROW)
	CALL	CMP_HL_DE
	JR	C,RENDER_EXISTING_ROW

	; Beyond document end: render blank row with '~' margin indicator
	LD	DE,STR_TILDE_ROW
	CALL	CALL_HOST_PRINT
	JR	VIEWPORT_NEXT_ROW

RENDER_EXISTING_ROW:
	; Checkout line into ACTIVE_LINE_BUF via HOST_CHECKOUT_LINE (IX+18)
	LD	HL,(CURRENT_DOC_ROW)
	CALL	CALL_HOST_CHECKOUT	; Returns BC = line length, HL = buffer
	CALL	PARSE_AND_RENDER_MD_LINE

VIEWPORT_NEXT_ROW:
	; Advance to next screen row
	LD	A,(CURRENT_SCREEN_ROW)
	INC	A
	LD	(CURRENT_SCREEN_ROW),A
	CP	23			; Rows 1..22 rendered?
	JR	C,VIEWPORT_ROW_LOOP

	; Clear row 23 (blank separator row)
	LD	H,23
	LD	L,1
	CALL	CALL_HOST_LOCATE
	LD	DE,STR_BLANK_ROW
	CALL	CALL_HOST_PRINT
	RET

;------------------------------------------------------------------------------
; PARSE_AND_RENDER_MD_LINE: Format and print a single markdown line
; Entry:
;   ACTIVE_LINE_BUF contains line text, BC = length
;------------------------------------------------------------------------------
PARSE_AND_RENDER_MD_LINE:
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
	LD	A,C
	CP	3
	JR	C,CHECK_HEADING
	LD	A,(HL)
	CP	'`'
	JR	NZ,CHECK_HEADING
	INC	HL
	LD	A,(HL)
	CP	'`'
	JR	NZ,CHECK_HEADING_RESET
	INC	HL
	LD	A,(HL)
	CP	'`'
	JR	NZ,CHECK_HEADING_RESET
	; Code fence detected! Toggle in_code state and render rule
	LD	A,(IN_CODE_BLOCK)
	XOR	1
	LD	(IN_CODE_BLOCK),A
	LD	DE,STR_CODE_FENCE_RULE
	CALL	CALL_HOST_PRINT
	RET

CHECK_HEADING_RESET:
	LD	HL,(HOST_LINE_BUF_PTR)

CHECK_HEADING:
	; If inside code block, print raw with dim/indented style
	LD	A,(IN_CODE_BLOCK)
	OR	A
	JR	Z,NOT_IN_CODE
	; Inside code block: indent 2 spaces and print raw
	LD	DE,STR_CODE_INDENT
	CALL	CALL_HOST_PRINT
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
	LD	DE,STR_HRULE_LINE
	CALL	CALL_HOST_PRINT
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
	LD	DE,STR_HRULE_LINE
	CALL	CALL_HOST_PRINT
	RET

NOT_HRULE_RESET:
	LD	HL,(HOST_LINE_BUF_PTR)

NOT_HRULE:
	; 3. Check for Headings: '#', '##', '###'
	LD	A,(HL)
	CP	'#'
	JR	NZ,CHECK_QUOTE

	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JP	Z,PRINT_RAW_LINE

	LD	A,(HL)
	CP	'#'
	JR	NZ,IS_H1

	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JP	Z,PRINT_RAW_LINE

	LD	A,(HL)
	CP	'#'
	JR	NZ,IS_H2

	; It's H3 (###)
	INC	HL
	DEC	BC
	; Skip optional space
	LD	A,(HL)
	CP	' '
	JR	NZ,PML_H3_PRINT
	INC	HL
	DEC	BC
PML_H3_PRINT:
	LD	DE,STR_ANSI_BOLD
	CALL	CALL_HOST_PRINT
	CALL	PRINT_STRING_BC
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

IS_H2:
	; Heading Level 2 (##)
	LD	A,(HL)
	CP	' '
	JR	NZ,PML_H2_PRINT
	INC	HL
	DEC	BC
PML_H2_PRINT:
	LD	DE,STR_ANSI_BOLD_UNDER
	CALL	CALL_HOST_PRINT
	CALL	PRINT_STRING_BC
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

IS_H1:
	; Heading Level 1 (#) - Inverse Video Full Bar
	LD	A,(HL)
	CP	' '
	JR	NZ,PML_H1_PRINT
	INC	HL
	DEC	BC
PML_H1_PRINT:
	LD	DE,STR_ANSI_INVERSE
	CALL	CALL_HOST_PRINT
	LD	A,' '
	CALL	CALL_HOST_PUTC
	CALL	PRINT_STRING_BC
	LD	A,' '
	CALL	CALL_HOST_PUTC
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
	; Print quote bar prefix
	LD	DE,STR_QUOTE_PREFIX
	CALL	CALL_HOST_PRINT
	CALL	PRINT_STRING_BC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

CHECK_LIST:
	; 5. Check for List Item: '- ' or '* ' or '+ '
	LD	A,C
	CP	2
	JR	C,PRINT_RAW_LINE
	LD	A,(HL)
	CP	'-'
	JR	Z,TEST_LIST_SPACE
	CP	'*'
	JR	Z,TEST_LIST_SPACE
	CP	'+'
	JR	Z,TEST_LIST_SPACE
	JP	PRINT_RAW_LINE

TEST_LIST_SPACE:
	INC	HL
	LD	A,(HL)
	CP	' '
	JR	NZ,PRINT_RAW_LINE_RESET
	INC	HL
	DEC	BC
	DEC	BC
	; Output clean bullet dot 'o '
	LD	DE,STR_BULLET_PREFIX
	CALL	CALL_HOST_PRINT
	CALL	PRINT_STRING_BC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

PRINT_RAW_LINE_RESET:
	LD	HL,(HOST_LINE_BUF_PTR)

PRINT_RAW_LINE:
	CALL	PRINT_ACTIVE_LINE_SAFE
	RET

PRINT_ACTIVE_LINE_SAFE:
	LD	HL,(HOST_LINE_BUF_PTR)
	CALL	PRINT_STRING_BC
	LD	DE,STR_CLEAR_EOL
	CALL	CALL_HOST_PRINT
	RET

;------------------------------------------------------------------------------
; PRINT_STRING_BC: Print BC characters from buffer at HL (up to 79 cols)
;------------------------------------------------------------------------------
PRINT_STRING_BC:
	LD	A,B
	OR	C
	RET	Z
	LD	E,79			; Maximum 79 display columns

PSBC_LOOP:
	LD	A,(HL)
	OR	A
	RET	Z
	CP	13			; CR
	RET	Z
	CP	10			; LF
	RET	Z
	CALL	CALL_HOST_PUTC
	INC	HL
	DEC	E
	RET	Z			; Reached 79 columns limit
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,PSBC_LOOP
	RET

;------------------------------------------------------------------------------
; RENDER_MD_STATUS_BAR: Render inverse status bar on Row 24
; Format:
; | README.MD        | [READ-ONLY: MARKDOWN] | Line X/Y | ^P: Return to Edit |
;------------------------------------------------------------------------------
RENDER_MD_STATUS_BAR:
	; Locate at Row 24, Col 1
	LD	H,24
	LD	L,1
	CALL	CALL_HOST_LOCATE

	; Inverse video
	LD	DE,STR_ANSI_INVERSE
	CALL	CALL_HOST_PRINT

	; Build and format status bar components into STATUS_BAR_BUF
	LD	HL,STATUS_BAR_BUF
	LD	DE,STR_SB_PREFIX	; "| "
	CALL	STRCPY_FAST

	; Insert filename or default "README.MD"
	LD	DE,STR_SB_FILE_DEFAULT
	CALL	STRCPY_FAST

	LD	DE,STR_SB_DIVIDER	; " | "
	CALL	STRCPY_FAST

	LD	DE,STR_SB_MODE_TAG	; "[READ-ONLY: MARKDOWN]"
	CALL	STRCPY_FAST

	LD	DE,STR_SB_DIVIDER	; " | "
	CALL	STRCPY_FAST

	LD	DE,STR_SB_LINE_LBL	; "Line "
	CALL	STRCPY_FAST

	; Format current line number (TOP_VISIBLE_ROW + 1)
	LD	HL,(TOP_VISIBLE_ROW)
	INC	HL
	LD	DE,LINE_NUM_STR
	CALL	FORMAT_DEC_5_TRIM

	LD	HL,STATUS_BAR_BUF
	CALL	FIND_BUF_END
	LD	DE,LINE_NUM_STR
	CALL	STRCPY_FAST

	LD	A,'/'
	LD	(HL),A
	INC	HL

	; Format total lines
	CALL	GET_DOC_TOTAL_LINES	; DE = total lines
	EX	DE,HL
	LD	DE,LINE_NUM_STR
	CALL	FORMAT_DEC_5_TRIM

	LD	HL,STATUS_BAR_BUF
	CALL	FIND_BUF_END
	LD	DE,LINE_NUM_STR
	CALL	STRCPY_FAST

	LD	DE,STR_SB_DIVIDER
	CALL	STRCPY_FAST

	LD	DE,STR_SB_HELP_TAG	; "^P: Return to Edit |"
	CALL	STRCPY_FAST

	; Pad status bar buffer with spaces up to column 79
	LD	HL,STATUS_BAR_BUF
	CALL	PAD_STATUS_BAR_79

	; Print status bar buffer
	LD	DE,STATUS_BAR_BUF
	CALL	CALL_HOST_PRINT

	; Reset video attributes
	LD	DE,STR_ANSI_RESET
	CALL	CALL_HOST_PRINT
	RET

STRCPY_FAST:
	LD	A,(DE)
	OR	A
	RET	Z
	LD	(HL),A
	INC	HL
	INC	DE
	JR	STRCPY_FAST

FIND_BUF_END:
	LD	A,(HL)
	OR	A
	RET	Z
	INC	HL
	JR	FIND_BUF_END

PAD_STATUS_BAR_79:
	; Measure length in BC
	LD	BC,0
	LD	DE,STATUS_BAR_BUF
MEASURE_SB:
	LD	A,(DE)
	OR	A
	JR	Z,START_PAD
	INC	BC
	INC	DE
	JR	MEASURE_SB

START_PAD:
	LD	HL,DE
	LD	A,79
	SUB	C
	JR	C,FINISH_PAD
	JR	Z,FINISH_PAD
	LD	B,A
PAD_SB_LOOP:
	LD	(HL),' '
	INC	HL
	DJNZ	PAD_SB_LOOP
FINISH_PAD:
	LD	(HL),0
	RET

;------------------------------------------------------------------------------
; Action 1: About Screen (Modal UI)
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

	LD	HL,MD_ABOUT_TABLE
	LD	B,11
	LD	C,44
	CALL	RENDER_CENTERED_BOX
	CALL	CALL_HOST_GETKEY

	XOR	A			; A = 0: Clean, document unmodified
	OR	A			; Clear Carry (CY=0)
	RET

;------------------------------------------------------------------------------
; Helper Functions & Box Renderer
;------------------------------------------------------------------------------
GET_DOC_TOTAL_LINES:
	; Read DOC_TOTAL_LINES pointer from IX+10
	LD	L,(IX+10)
	LD	H,(IX+11)
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = DOC_TOTAL_LINES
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

FORMAT_DEC_5_TRIM:
	; Formats HL into decimal ASCII at DE with leading spaces omitted
	PUSH	DE
	LD	DE,TEMP_DEC_BUF
	CALL	FORMAT_DEC_5
	POP	DE
	; Copy from TEMP_DEC_BUF skipping leading spaces
	LD	HL,TEMP_DEC_BUF
SKIP_SPACES:
	LD	A,(HL)
	CP	' '
	JR	NZ,COPY_DIGITS
	INC	HL
	JR	SKIP_SPACES
COPY_DIGITS:
	LD	A,(HL)
	LD	(DE),A
	INC	DE
	OR	A
	RET	Z
	INC	HL
	JR	COPY_DIGITS

FORMAT_DEC_5:
	PUSH	BC
	PUSH	DE
	PUSH	HL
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
	XOR	A
	LD	(DE),A
	POP	HL
	POP	DE
	POP	BC
	RET

FMT_DIGIT:
	LD	A,'0' - 1
FMT_LOOP:
	INC	A
	ADD	HL,BC
	JR	C,FMT_LOOP
	SBC	HL,BC
	CP	'0'
	JR	NZ,FMT_STORE
	; Leading zero: replace with space
	LD	A,' '
FMT_STORE:
	LD	(DE),A
	INC	DE
	RET

RENDER_CENTERED_BOX:
	; B = line count, C = box width, HL = table of line string addresses
	LD	A,(IX+16)		; Screen Rows
	SUB	B
	SRL	A
	INC	A
	LD	D,A			; D = StartRow

	LD	A,(IX+14)		; Screen Cols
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
; Host API Trampoline Wrappers (Offsets defined in src/include/plugin.inc)
;------------------------------------------------------------------------------
CALL_HOST_CHECKOUT:
	PUSH	IX
	POP	BC
	PUSH	HL
	LD	HL,18			; Offset +18: HOST_CHECKOUT_LINE
	ADD	HL,BC
	EX	(SP),HL
	RET

CALL_HOST_PUTC:
	PUSH	IX
	POP	HL
	LD	BC,24			; Offset +24: PUTC
	ADD	HL,BC
	JP	(HL)

CALL_HOST_PRINT:
	PUSH	IX
	POP	HL
	LD	BC,27			; Offset +27: PRINT_STR
	ADD	HL,BC
	JP	(HL)

CALL_HOST_GETKEY:
	PUSH	IX
	POP	HL
	LD	BC,30			; Offset +30: GET_KEY
	ADD	HL,BC
	JP	(HL)

CALL_HOST_CHECK_KEY:
	PUSH	IX
	POP	HL
	LD	BC,46			; Offset +46: CHECK_KEY_READY
	ADD	HL,BC
	JP	(HL)

CALL_HOST_LOCATE:
	PUSH	IX
	EX	(SP),HL
	PUSH	BC
	LD	BC,52			; Offset +52: LOCATE_RC (H=Row, L=Col)
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

CALL_HOST_HIDE_CUR:
	PUSH	IX
	POP	HL
	LD	BC,76			; Offset +76: TERM_HIDE_CURSOR
	ADD	HL,BC
	JP	(HL)

CALL_HOST_SHOW_CUR:
	PUSH	IX
	POP	HL
	LD	BC,79			; Offset +79: TERM_SHOW_CURSOR
	ADD	HL,BC
	JP	(HL)

;------------------------------------------------------------------------------
; Constant Strings & Tables
;------------------------------------------------------------------------------
STR_ANSI_RESET:		DB	27, "[0m", 0
STR_ANSI_INVERSE:	DB	27, "[7m", 0
STR_ANSI_BOLD:		DB	27, "[1m", 0
STR_ANSI_BOLD_UNDER:	DB	27, "[1;4m", 0
STR_CLEAR_EOL:		DB	27, "[K", 0

STR_TILDE_ROW:		DB	"~", 27, "[K", 0
STR_BLANK_ROW:		DB	27, "[K", 0
STR_CODE_INDENT:	DB	"  ", 0
STR_CODE_FENCE_RULE:
	DB	"--- [code block] --------------------------------"
	DB	"-------------", 27, "[K", 0
STR_HRULE_LINE:
	DB	"-------------------------------------------------"
	DB	"-------------", 27, "[K", 0
STR_QUOTE_PREFIX:	DB	"| ", 0
STR_BULLET_PREFIX:	DB	"  * ", 0

STR_SB_PREFIX:		DB	"| ", 0
STR_SB_FILE_DEFAULT:	DB	"README.MD", 0
STR_SB_DIVIDER:		DB	" | ", 0
STR_SB_MODE_TAG:	DB	"[READ-ONLY: MARKDOWN]", 0
STR_SB_LINE_LBL:	DB	"Line ", 0
STR_SB_HELP_TAG:	DB	"^P: Return to Edit |", 0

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
STR_ABT_L5:	DB	"| Version     : 1.0.0                      |", 0
STR_ABT_L6:	DB	"| Mode        : Read-Only Document Reader  |", 0
STR_ABT_L7:	DB	"| Navigation  : Up/Down, PgUp/PgDn, Home   |", 0
STR_ABT_L8:	DB	"| Exit Toggle : Press Ctrl+P or ESC        |", 0
STR_ABT_L9:	DB	"| Target ABI  : SE.COM CP/M 3 Plugin ABI   |", 0
STR_ABT_L10:	DB	"+------------------------------------------+", 0
STR_ABT_L11:	DB	"|        Press any key to continue         |", 0

;------------------------------------------------------------------------------
; Dynamic Variable State & Buffers
;------------------------------------------------------------------------------
TOP_VISIBLE_ROW:	DW	0	; Top row currently displayed on screen
CURRENT_SCREEN_ROW:	DB	1	; Screen row 1..22
CURRENT_DOC_ROW:	DW	0	; Document line index
IN_CODE_BLOCK:		DB	0	; 1 if currently inside ``` code fence
HOST_LINE_BUF_PTR:	DW	0	; Pointer to ACTIVE_LINE_BUF

TEMP_DEC_BUF:		DS	8
LINE_NUM_STR:		DS	8
STATUS_BAR_BUF:		DS	82

